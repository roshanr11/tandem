import AVFoundation
import BarCore
import Foundation
import Speech

struct Utterance {
  let id: String
  let revision: Int
  let start: UInt64
  let end: UInt64
  let final: Bool
  let text: String
  let stable: Bool
}

// One tap per listening session. Changing decoders never stops local energy
// detection. The audio thread has only veto authority.
private final class Feed: @unchecked Sendable {
  private let lock = NSLock()
  private var request: SFSpeechAudioBufferRecognitionRequest?
  private var onset: UInt64?
  private var ended = false
  private var first: UInt64
  private var continuity: AudioContinuity
  private var boundary: SpeechBoundary
  private var nextMeter: UInt64 = 0
  private let gate: Interlock
  private let notify: (UInt64, Float, Bool) -> Void
  private let onOverlap: (UInt64) -> Void

  init(
    gate: Interlock, notify: @escaping (UInt64, Float, Bool) -> Void,
    onOverlap: @escaping (UInt64) -> Void
  ) {
    let now = DispatchTime.now().uptimeNanoseconds
    first = now
    continuity = AudioContinuity(start: now)
    boundary = SpeechBoundary(start: now)
    self.gate = gate
    self.notify = notify
    self.onOverlap = onOverlap
  }

  var status: AudioContinuity.Status {
    lock.lock()
    defer { lock.unlock() }
    return continuity.status(at: DispatchTime.now().uptimeNanoseconds)
  }

  var snapshot: (start: UInt64, interrupted: Bool, heardSound: Bool, ending: Bool) {
    lock.lock()
    defer { lock.unlock() }
    return (onset ?? first, boundary.interrupted, onset != nil, ended)
  }

  func rotate(_ input: SFSpeechAudioBufferRecognitionRequest) {
    lock.lock()
    defer { lock.unlock() }
    if !ended { request?.endAudio() }
    first = DispatchTime.now().uptimeNanoseconds
    continuity = AudioContinuity(start: first)
    boundary.rotate(at: first)
    onset = nil
    ended = false
    request = input
  }

  func append(_ pcm: AVAudioPCMBuffer) {
    guard let channel = pcm.floatChannelData?[0], pcm.frameLength > 0,
      pcm.format.sampleRate > 0
    else { return }
    let count = Int(pcm.frameLength)
    var energy: Float = 0
    let strideLength = pcm.stride
    for i in stride(from: 0, to: count, by: 4) {
      let value = channel[i * strideLength]
      energy += value * value
    }
    let level = sqrt(energy / Float((count + 3) / 4))
    let now = DispatchTime.now().uptimeNanoseconds
    let ns = now - min(now, UInt64(Double(count) * 1e9 / pcm.format.sampleRate))
    let voiced = level > 0.009
    lock.lock()
    defer { lock.unlock() }
    guard let input = request else { return }
    let route = boundary.sample(at: now, voiced: voiced)
    let detected = voiced && onset == nil && route == .append
    if detected {
      onset = ns
      gate.holdOnVoice()
    }
    let overlap = route == .interrupt
    if overlap {
      // A new utterance arrived before a safe handoff. Never recognize
      // just its tail. Require a fresh interval and an explicit resume.
      gate.invalidate()
      onOverlap(ns)
    }
    if detected || now >= nextMeter {
      nextMeter = now + 80_000_000
      notify(ns, min(1, level * 10), detected)
    }
    let close = route == .finish || overlap
    continuity.packet(at: now, last: ended || close)
    guard !ended else { return }
    if route == .append || route == .finish { input.append(pcm) }
    if close {
      ended = true
      input.endAudio()
    }
  }

  func stop() {
    lock.lock()
    defer { lock.unlock() }
    if !ended { request?.endAudio() }
    request = nil
    ended = true
  }
}

@MainActor final class Voice {
  private let engine = AVAudioEngine()
  private var recognizer: SFSpeechRecognizer?
  private var task: SFSpeechRecognitionTask?
  private var feed: Feed?
  private var revision = 0
  private var previous = ""
  private var lastStart: UInt64?
  private var installed = false
  private var generation = 0
  private var wanted = false
  var onEmpty: ((SpeechResult) -> Void)?
  private var gate: Interlock?
  var onText: ((Utterance) -> Void)?
  var onSignal: ((UInt64, Float, Bool) -> Void)?
  var onFailure: ((VoiceProblem) -> Void)?
  var onOverlap: ((UInt64) -> Void)?
  private var interval = ""
  private var monitor: Task<Void, Never>?

  static func permissions() -> VoiceReadiness {
    let speech: VoiceReadiness.Access
    switch SFSpeechRecognizer.authorizationStatus() {
    case .authorized: speech = .allowed
    case .notDetermined: speech = .firstUse
    case .denied: speech = .denied
    default: speech = .restricted
    }
    let mic: VoiceReadiness.Access
    switch AVCaptureDevice.authorizationStatus(for: .audio) {
    case .authorized: mic = .allowed
    case .notDetermined: mic = .firstUse
    case .denied: mic = .denied
    default: mic = .restricted
    }
    return VoiceReadiness(speech: speech, microphone: mic)
  }

  func start(_ gate: Interlock) async throws {
    stop()
    let expected = generation
    guard let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "en-US")),
      recognizer.supportsOnDeviceRecognition
    else { throw VoiceProblem.language }
    let permission: SFSpeechRecognizerAuthorizationStatus = await withCheckedContinuation {
      result in
      SFSpeechRecognizer.requestAuthorization { result.resume(returning: $0) }
    }
    guard expected == generation else { throw CancellationError() }
    guard permission == .authorized else { throw VoiceProblem.speechAccess }
    let granted = await AVCaptureDevice.requestAccess(for: .audio)
    guard expected == generation else { throw CancellationError() }
    guard granted else { throw VoiceProblem.microphoneAccess }
    self.recognizer = recognizer
    self.gate = gate
    wanted = true
    do {
      let input = Feed(
        gate: gate,
        notify: { [weak self] ns, level, detected in
          DispatchQueue.main.async {
            guard let self, self.generation == expected, self.wanted else { return }
            self.onSignal?(ns, level, detected)
          }
        },
        onOverlap: { [weak self] ns in
          DispatchQueue.main.async {
            guard let self, self.generation == expected, self.wanted else { return }
            self.onOverlap?(ns)
          }
        })
      feed = input
      let node = engine.inputNode
      let format = node.outputFormat(forBus: 0)
      guard format.channelCount > 0, format.sampleRate > 0 else { throw VoiceProblem.device }
      try begin()
      node.installTap(onBus: 0, bufferSize: 768, format: format) { buffer, _ in input.append(buffer)
      }
      installed = true
      engine.prepare()
      try engine.start()
      while let feed, feed.status == .starting {
        try await Task.sleep(nanoseconds: 25_000_000)
        guard expected == generation else { throw CancellationError() }
      }
      guard wanted, expected == generation, let feed else { throw CancellationError() }
      if let issue = Self.problem(feed.status) { throw issue }
      monitor = Task { @MainActor [weak self] in
        while !Task.isCancelled {
          do { try await Task.sleep(nanoseconds: 100_000_000) } catch { return }
          guard let self, expected == self.generation, let feed = self.feed else { return }
          if let issue = Self.problem(feed.status) {
            self.fail(issue)
            return
          }
        }
      }
    } catch {
      if expected == generation { stop() }
      throw error
    }
  }

  private static func problem(_ status: AudioContinuity.Status) -> VoiceProblem? {
    switch status {
    case .noInput: return .noInput
    case .lostInput: return .lostInput
    case .stalled: return .stalled
    default: return nil
    }
  }

  private func fail(_ issue: VoiceProblem) {
    // Teardown can take time. Revoke pending native submissions first.
    gate?.invalidate()
    stop()
    onFailure?(issue)
  }

  private func begin() throws {
    guard wanted, let recognizer, let gate, let input = feed, recognizer.isAvailable,
      recognizer.supportsOnDeviceRecognition
    else { throw VoiceProblem.language }
    let request = SFSpeechAudioBufferRecognitionRequest()
    request.requiresOnDeviceRecognition = true
    request.shouldReportPartialResults = true
    request.addsPunctuation = false
    request.taskHint = .dictation
    request.contextualStrings = [
      "Tandem", "saturation", "exposure", "warmth", "stop", "right there",
      "show me around", "next control", "end tour", "next step", "check again",
      "keep going", "resume now", "restore exposure", "hand it back", "disconnect",
    ]
    let gen = generation
    let id = UUID().uuidString
    interval = id
    revision = 0
    previous = ""
    lastStart = nil
    task = recognizer.recognitionTask(with: request) { [weak self, weak input] result, error in
      let text = result?.bestTranscription.formattedString
      let final = result?.isFinal == true
      let failed = error != nil
      DispatchQueue.main.async {
        guard let self, let input, self.feed === input, self.interval == id,
          self.generation == gen, self.wanted
        else { return }
        let snap = input.snapshot
        guard !snap.interrupted else {
          if final || failed { self.rotate() }
          return
        }
        let hasWords = text?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty == false
        let decision = SpeechResult.decide(
          hasWords: hasWords, final: final, error: failed,
          ending: snap.ending, heardSound: snap.heardSound, revised: self.revision > 0,
          held: gate.isHeld)
        switch decision {
        case .wait: return
        case .failed:
          self.fail(.recognition)
          return
        case .quiet, .unclear:
          self.onEmpty?(decision)
          if self.wanted && self.generation == gen { self.rotate() }
          return
        case .words: break
        }
        if let text, text != self.previous || final {
          if self.lastStart == nil { self.lastStart = snap.start }
          self.revision += 1
          let samePrefix =
            !self.previous.isEmpty && text.lowercased().hasPrefix(self.previous.lowercased())
          self.previous = text
          self.onText?(
            Utterance(
              id: id, revision: self.revision,
              start: self.lastStart ?? snap.start, end: DispatchTime.now().uptimeNanoseconds,
              final: final, text: text, stable: samePrefix && self.revision >= 2))
        }
        if final && self.wanted && self.generation == gen { self.rotate() }
      }
    }
    input.rotate(request)
  }

  private func finish() {
    if installed {
      engine.inputNode.removeTap(onBus: 0)
      installed = false
    }
    engine.stop()
    feed?.stop()
    feed = nil
    task?.cancel()
    task = nil
    previous = ""
  }

  private func rotate() {
    guard wanted else { return }
    interval = ""
    task?.cancel()
    task = nil
    do {
      try begin()
    } catch {
      fail(error as? VoiceProblem ?? .device)
    }
  }

  func stop() {
    generation += 1
    monitor?.cancel()
    monitor = nil
    wanted = false
    finish()
    gate = nil
    recognizer = nil
  }
}
