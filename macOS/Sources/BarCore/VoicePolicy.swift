import Foundation

/// A quiet microphone is a working input. Missing buffers and a decoder
/// waiting indefinitely for a final revision are distinct failures.
public struct AudioContinuity {
  public enum Status: Equatable {
    case starting, receiving, finalizing, noInput, lostInput, stalled
  }
  private var latest: UInt64
  private var phase: Status = .starting

  public init(start: UInt64) { latest = start }

  public mutating func packet(at now: UInt64, last: Bool) {
    guard now >= latest, phase != .finalizing else { return }
    latest = now
    phase = last ? .finalizing : .receiving
  }

  public func status(at now: UInt64) -> Status {
    guard now >= latest else { return .lostInput }
    let age = now - latest
    switch phase {
    case .starting where age > 2_000_000_000: return .noInput
    case .receiving where age > 650_000_000: return .lostInput
    case .finalizing where age > 2_000_000_000: return .stalled
    default: return phase
    }
  }
}

/// Evaluate callback metadata before exposing any words to the host.
/// Only a requested, empty rotation on a quiet feed can end without
/// either words or a visible response. Do not inspect OS error strings.
public enum SpeechResult: Equatable {
  case wait, words, quiet, unclear, failed

  public static func decide(
    hasWords: Bool, final: Bool, error: Bool, ending: Bool, heardSound: Bool,
    revised: Bool, held: Bool
  ) -> SpeechResult {
    let active = heardSound || revised || held
    if !hasWords && !active && ending && (error || final) { return .quiet }
    if error { return .failed }
    if hasWords { return .words }
    if !final { return .wait }
    // An unexpected final might split a sentence. Do not start a fresh
    // request with just the tail of the interrupted instruction.
    return ending ? .unclear : .failed
  }
}

public enum VoiceProblem: Error, Equatable {
  case language, speechAccess, microphoneAccess, device, noInput, lostInput, stalled, recognition

  /// Failure during listening revokes pending input before device cleanup.
  /// Permission and startup errors use a separate setup path.
  package func endListening(
    gate: Interlock?, stop: () -> Void, notify: (VoiceProblem) -> Void
  ) {
    gate?.invalidate()
    stop()
    notify(self)
  }

  public var message: String {
    switch self {
    case .language: return "On-device US English recognition is unavailable. Type an instruction."
    case .speechAccess: return "Allow Speech Recognition for Tandem in Privacy & Security."
    case .microphoneAccess: return "Allow Microphone for Tandem in Privacy & Security."
    case .device:
      return "Select an input in System Settings → Sound, then try the microphone again."
    case .noInput: return "No audio arrived. Check Sound → Input or type here."
    case .lostInput: return "Audio stopped arriving. Check your microphone, then resume."
    case .stalled: return "Speech recognition stopped responding. Type or restart the microphone."
    case .recognition:
      return "Speech recognition failed. Mic off. Type or restart the microphone."
    }
  }
}

/// Gate local spoken controls here too. A typed command or switch event
/// can invalidate speech before the companion process receives its text.
public struct VoiceWindow {
  public private(set) var since: UInt64 = 0
  private var blocked: String?

  public init() {}

  public mutating func invalidate(at now: UInt64) {
    since = max(since, now)
  }

  public enum Handling: Equatable {
    case reject, hold, repeatResume, repeatPhrase, repeatAddress, accept
  }

  public mutating func forgetSequence() { blocked = nil }

  /// Do this before local resume/continuation too. A new recognizer
  /// interval is not evidence that the person finished a negative phrase.
  /// Retain only an opaque interval ID, never the speaker's words.
  public mutating func review(
    _ text: String, id: String, start: UInt64, final: Bool, cue: LocalCue, held: Bool,
    composing: Bool = false
  ) -> Handling {
    let decision = evaluate(
      text, start: start, final: final, cue: cue, held: held, composing: composing)
    if decision == .reject || [.stop, .cancel, .pause, .there, .disconnect].contains(cue) {
      return decision
    }
    let body = LocalCue.bare(text)
    let named = LocalCue.named(text)
    let fragment =
      final
      && (["tandem", "hey tandem"].contains(LocalCue.normalize(text))
        || (named && !body.contains(" ") && cue == .none
          && !["clear", "mute", "undo", "restore", "revert", "slower", "faster"].contains(body)))
    if blocked == id || fragment
      || body.range(of: #"\b(don't|never|not|no|wait|without)\b"#, options: .regularExpression)
        != nil
    {
      blocked = id
      return .repeatAddress
    }
    if blocked != nil {
      guard named else { return .repeatAddress }
      if final && body.contains(" ") && decision == .accept { blocked = nil }
    }
    return decision
  }

  public func evaluate(
    _ text: String, start: UInt64, final: Bool, cue: LocalCue, held: Bool,
    composing: Bool = false
  ) -> Handling {
    let bare = LocalCue.normalize(text)
    switch cue {
    case .stop, .cancel, .pause, .disconnect:
      return .accept
    case .there:
      if !final && held && bare != "there" { return .hold }
      return .accept
    default:
      guard !composing, start >= since else { return .reject }
      if cue == .resume && bare == "resume" { return .repeatResume }
      if !bare.contains(" ") && !["mute", "clear"].contains(bare) { return .repeatPhrase }
      return .accept
    }
  }
}

/// Keep one hardware tap for a session, even while the speech engine
/// finishes a request. A collision vetoes the old instruction. No suffix
/// of the interrupted phrase may become an independent new instruction.
public struct SpeechBoundary {
  public enum Route: Equatable {
    case append, finish, discard, interrupt
  }

  public static let silence: UInt64 = 480_000_000
  private var since: UInt64
  private var lastSound: UInt64?
  private var finalizing = false
  private var draining = false
  public private(set) var interrupted = false

  public init(start: UInt64) { since = start }

  public mutating func rotate(at now: UInt64) {
    // Discard an interrupted tail across decoder generations. Silence,
    // never arrival of a new recognition request, ends quarantine.
    finalizing = false
    interrupted = false
    if !draining { lastSound = nil }
    since = now
  }

  public mutating func sample(at now: UInt64, voiced: Bool) -> Route {
    guard now >= since, now >= (lastSound ?? 0) else { return .discard }
    if voiced { lastSound = now }
    let quiet = lastSound.map { now - $0 >= Self.silence } ?? false
    if draining {
      if quiet {
        draining = false
        lastSound = nil
        since = now
      }
      return .discard
    }
    let expired = now - since >= 15_000_000_000
    let midSentence = lastSound != nil && !quiet
    if (finalizing && voiced) || (expired && midSentence) {
      finalizing = true
      draining = true
      guard !interrupted else { return .discard }
      interrupted = true
      return .interrupt
    }
    if finalizing { return .discard }
    if quiet || expired {
      finalizing = true
      return .finish
    }
    return .append
  }
}
