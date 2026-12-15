import Foundation

public enum FlowError: Error {
  case unavailable, invalid, privateWindow, stale, lost, oversize, refused, covered
}

public struct Stroke: Codable, Equatable {
  public let kind: String
  public let point: [Int]?
  public let value: Double
  public let keys: [String]
  public let text: String
  public let button: Int

  public init(
    kind: String, point: [Int]? = nil, value: Double = 0, keys: [String] = [],
    text: String = "", button: Int = 1
  ) {
    self.kind = kind
    self.point = point
    self.value = value
    self.keys = keys
    self.text = text
    self.button = button
  }
}

public struct Submission: Codable, Equatable {
  public let window: String
  public let frame: Int
  public let serial: Int
  public let epoch: Int
  public let fence: Int
  public let expires_ns: UInt64
  public let ref: String
  public let stroke: Stroke
  /// Opt-in proof of non-delivery for a slider, absolute caret placement or
  /// consecutive character. The request receives no additional time to act.
  public let report_expiry: Bool?

  public init(
    window: String, frame: Int, serial: Int, epoch: Int, fence: Int,
    expires: UInt64, ref: String, stroke: Stroke, reportExpiry: Bool? = nil
  ) {
    self.window = window
    self.frame = frame
    self.serial = serial
    self.epoch = epoch
    self.fence = fence
    self.expires_ns = expires
    self.ref = ref
    self.stroke = stroke
    self.report_expiry = reportExpiry
  }
}

/// One native call or a definite refusal before any call. A posted call
/// still needs evidence from a later window image and accessibility read.
public struct InputReceipt: Codable, Equatable, Sendable {
  public enum Status: String, Codable, Sendable { case posted, refused, expired }
  public let serial: Int
  public let frame: Int
  public let window: String
  public let epoch: Int
  public let fence: Int
  public let started_ns: UInt64
  public let finished_ns: UInt64
  public let status: Status

  init(_ request: Submission, _ status: Status, start: UInt64, finish: UInt64) {
    serial = request.serial
    frame = request.frame
    window = request.window
    epoch = request.epoch
    fence = request.fence
    started_ns = start
    finished_ns = finish
    self.status = status
  }
}

public struct Authority: OptionSet {
  public let rawValue: Int
  public init(rawValue: Int) { self.rawValue = rawValue }
  public static let slider = Authority(rawValue: 1)
  public static let plainText = Authority(rawValue: 2)
  public static let focus = Authority(rawValue: 4)

  public func permits(_ stroke: Stroke) -> Bool {
    guard stroke.button == 1, stroke.point == nil, stroke.value.isFinite else { return false }
    switch stroke.kind {
    case "set": return contains(.slider) && stroke.keys.isEmpty && stroke.text.isEmpty
    case "focus": return contains(.focus) && stroke.keys.isEmpty && stroke.text.isEmpty
    case "key":
      return contains(.plainText) && stroke.keys == ["cmd", "down"] && stroke.text.isEmpty
    case "text":
      return contains(.plainText) && stroke.keys.isEmpty && stroke.text.unicodeScalars.count == 1
        && stroke.text.rangeOfCharacter(from: .controlCharacters) == nil
    default: return false
    }
  }
}

/// Held only across the final equality check and one native post. No capture,
/// network, speech recognition or accessibility tree traversal while locked.
public final class Interlock: @unchecked Sendable {
  private let lock = NSLock()
  private var authority: Authority = []
  private var windows = Set<String>()
  private var serial = 0
  /// The last successful text call. Do not store a stroke or document.
  private struct TextCall {
    let receipt: InputReceipt
    let ref: String
    var firstObservation: Int?

    func precedes(_ next: Submission) -> Bool {
      receipt.serial == next.serial - 1 && receipt.frame < next.frame
        && receipt.window == next.window
        && receipt.epoch == next.epoch && receipt.fence == next.fence && ref == next.ref
    }
  }
  private var textCall: TextCall?
  private var epoch = -1
  private var counter = 0
  private var blocked = true
  private var armed = false
  private var held = false
  private var motion: Int?
  private var working = false
  private var ink: UInt32?
  private var closed = false
  private var revoked = true
  private let now: () -> UInt64

  public init(now: @escaping () -> UInt64 = { DispatchTime.now().uptimeNanoseconds }) {
    self.now = now
  }

  private func withLock<T>(_ run: () throws -> T) rethrows -> T {
    lock.lock()
    defer { lock.unlock() }
    return try run()
  }

  public var inkWindow: UInt32? {
    get { withLock { ink } }
    set { withLock { ink = newValue } }
  }

  public var fence: Int { withLock { counter } }
  public var active: Bool { withLock { armed && !blocked && !closed } }
  public var paused: Bool { withLock { blocked } }
  public var adjusting: Bool { withLock { motion != nil } }
  public var isHeld: Bool { withLock { held } }

  public func connect(windows ids: [String], authority granted: Authority, teaching: Bool = false)
    throws
  {
    try withLock {
      // A delayed welcome must never activate a connection cancelled earlier.
      guard !closed, counter == 0, windows.isEmpty, !ids.isEmpty, Set(ids).count == ids.count else {
        throw FlowError.invalid
      }
      windows = Set(ids)
      authority = granted
      armed = !teaching && !granted.isEmpty
      blocked = false
    }
  }

  public func runtimeEpoch(_ next: Int, blocked: Bool) {
    withLock {
      guard next > epoch else { return }
      epoch = next
      revoked = blocked
      if motion != next { motion = nil }
    }
  }

  public func setMotion(_ enabled: Bool, epoch value: Int) {
    withLock {
      if enabled && !blocked && !closed && epoch == value {
        motion = value
      } else if !enabled && motion == value {
        motion = nil
      }
    }
  }

  public func setWorking(_ active: Bool) {
    withLock { working = active && !closed }
  }

  /// Editing and sound may only subtract authority, even while a single
  /// click or key is pending. A later transcript cannot grant it back.
  @discardableResult public func holdOnVoice() -> Bool {
    withLock {
      guard armed, !blocked, !held, !closed, motion != nil || working else { return false }
      held = true
      return true
    }
  }

  public func explicitContinuation() {
    withLock {
      if motion != nil, !closed, !blocked { held = false }
    }
  }

  @discardableResult public func invalidate(pause: Bool = true) -> Int {
    withLock {
      counter += 1
      held = false
      blocked = blocked || pause
      motion = nil
      revoked = true
      return counter
    }
  }

  public func arm(_ value: Bool) {
    withLock {
      if !value || (!blocked && !authority.isEmpty && !closed) {
        counter += 1
        revoked = true
        armed = value
        held = false
        motion = nil
      }
    }
  }

  public func resume() {
    withLock {
      guard !closed, !windows.isEmpty else { return }
      counter += 1
      blocked = false
      held = false
      revoked = true
      motion = nil
    }
  }

  public func disconnect() {
    withLock { closeLocked() }
  }

  private func closeLocked() {
    guard !closed else { return }
    counter += 1
    closed = true
    windows.removeAll()
    textCall = nil
    authority = []
    armed = false
    blocked = true
    held = false
    revoked = true
    motion = nil
  }

  /// Retire a queued command only after a known local cancellation. A
  /// failed AX call already consumed its serial and cannot take this path.
  public func retireIfRevoked(_ request: Submission) -> InputReceipt? {
    withLock {
      guard !closed, request.serial == serial + 1, request.frame > 0,
        request.epoch >= 0, request.epoch <= epoch, request.fence >= 0, request.fence <= counter,
        windows.contains(request.window), authority.permits(request.stroke),
        !armed || held || blocked || revoked || request.epoch < epoch || request.fence < counter
      else { return nil }
      serial = request.serial
      let time = now()
      return InputReceipt(request, .refused, start: time, finish: time)
    }
  }

  /// Only the first capture carrying a successful character receipt can
  /// re-read a busy AX title. This grants no input and stores no text.
  public func firstTextObservation(
    _ receipt: InputReceipt, window: String, sequence: Int, fence: Int
  ) -> TextObservation? {
    withLock {
      guard let call = textCall, call.firstObservation == nil, call.receipt.serial == receipt.serial
      else {
        return nil
      }
      textCall?.firstObservation = sequence
      guard window == receipt.window, sequence > receipt.frame, fence == receipt.fence,
        stillObserving(receipt)
      else { return nil }
      return TextObservation { [weak self] in
        guard let self else { return false }
        return self.withLock { self.stillObserving(receipt) }
      }
    }
  }

  /// For the disconnect notice only. Even a revoked or delayed first
  /// observation can leave part of the requested text in the document.
  public func checkingInsertion(window: String, sequence: Int, after: Int) -> Bool {
    withLock {
      guard let call = textCall else { return false }
      return call.receipt.serial == after && after == serial && call.receipt.window == window
        && call.firstObservation == sequence
    }
  }

  /// Caller holds the gate only for these comparisons, never for a read.
  private func stillObserving(_ receipt: InputReceipt) -> Bool {
    let time = now()
    return !closed && armed && !held && !blocked && !revoked && motion == nil
      && receipt.status == .posted && receipt == textCall?.receipt
      && receipt.fence == counter && receipt.serial == serial && receipt.epoch == epoch
      && time >= receipt.finished_ns && time - receipt.finished_ns < 400_000_000
  }

  /// Used synchronously on the desktop actor, shared by the two inspections
  /// around one image. Never call from preflight or from a writer.
  public final class TextObservation {
    private let current: () -> Bool
    private var used = false

    fileprivate init(current: @escaping () -> Bool) { self.current = current }

    public func rereadBusyTitle(_ read: () throws -> String?) throws -> String? {
      guard !used, !Task.isCancelled, current() else { throw FlowError.stale }
      used = true
      let title = try read()
      guard !Task.isCancelled, current() else { throw FlowError.stale }
      return title
    }
  }

  @discardableResult public func commit(_ request: Submission, post: () throws -> Void) throws
    -> InputReceipt
  {
    try withLock {
      let time = now()
      guard !closed, armed, !held, !blocked, !revoked,
        request.fence == counter, request.epoch == epoch,
        request.serial == serial + 1, request.frame > 0,
        windows.contains(request.window), authority.permits(request.stroke)
      else { throw FlowError.stale }
      // Evidence of non-delivery is created only inside the same lock
      // and strictly BEFORE calling the OS. Consume this serial forever.
      // No post failure, cancellation or stale identity can arrive here.
      if time >= request.expires_ns {
        let limit: UInt64
        switch request.stroke.kind {
        case "text":
          // Only after a posted character on this exact field may the
          // caller request the same refusal window as an absolute slider.
          // An expired serial is consumed here without calling the writer.
          let consecutive = request.report_expiry == true && textCall?.precedes(request) == true
          limit = consecutive ? 150_000_000 : 50_000_000
        case "key" where request.report_expiry == true && request.stroke.keys == ["cmd", "down"]:
          // Inspection assigns an absolute AXSelectedTextRange. It never
          // posts a key event for this exact operation.
          limit = 50_000_000
        case "set" where request.report_expiry == true: limit = 150_000_000
        default: throw FlowError.stale
        }
        guard !request.ref.isEmpty,
          request.expires_ns > 0, time - request.expires_ns <= limit
        else { throw FlowError.stale }
        serial = request.serial
        return InputReceipt(request, .expired, start: time, finish: time)
      }
      guard request.expires_ns - time <= 200_000_000 else { throw FlowError.stale }
      serial = request.serial
      do { try post() } catch {
        // An app can apply a write even if its reply never reaches us.
        // Resume must never reopen this gate, even before the UI catches up.
        closeLocked()
        throw error
      }
      let finished = now()
      let receipt = InputReceipt(request, .posted, start: time, finish: finished)
      textCall = request.stroke.kind == "text" ? TextCall(receipt: receipt, ref: request.ref) : nil
      return receipt
    }
  }
}

/// Conservative matching of local controls. Speech without the wake phrase
/// is inert in addressed mode except for unconditional ways out.
public enum LocalCue: Equatable {
  case stop, pause, cancel, disconnect, there, resume, more, handBack, none

  public static func normalize(_ text: String) -> String {
    text.lowercased().replacingOccurrences(of: "’", with: "'")
      .trimmingCharacters(in: .whitespacesAndNewlines.union(CharacterSet(charactersIn: ".!?, ")))
      .split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
  }

  public static func canonicalName(_ text: String) -> String {
    text.replacingOccurrences(
      of: #"(?i)^\s*(?:hey\s+)?tandem[\s,]+(?=\S)"#,
      with: "Tandem ", options: .regularExpression)
  }

  public static func named(_ text: String) -> Bool {
    canonicalName(text).hasPrefix("Tandem ")
  }

  public static func bare(_ text: String) -> String {
    let canonical = canonicalName(text)
    if canonical.hasPrefix("Tandem ") {
      return normalize(String(canonical.dropFirst("Tandem ".count)))
    }
    return normalize(text)
  }

  public static func from(_ text: String, moving: Bool) -> LocalCue {
    var value = bare(text)
    if value.hasPrefix("please ") { value.removeFirst("please ".count) }
    switch value {
    case "stop", "stop now", "hold it", "that's enough", "that is enough", "halt", "freeze":
      return .stop
    case "pause": return .pause
    case "cancel", "cancel task": return .cancel
    case "end session", "disconnect": return .disconnect
    case "there", "right there", "that's it", "that will do", "enough", "perfect", "keep it there":
      return moving ? .there : .none
    case "keep going", "more", "a little more", "a bit more", "keep it going":
      return moving ? .more : .none
    case "resume", "resume now", "resume control": return .resume
    case "my turn", "hand it back", "hand back control": return .handBack
    default: return .none
    }
  }
}

public struct EscapeSwitch {
  private var first: UInt64?
  public init() {}
  public mutating func press(at time: UInt64, repeated: Bool) -> Bool {
    guard !repeated else { return false }
    if let previous = first, time >= previous, time - previous < 500_000_000 {
      first = nil
      return true
    }
    first = time
    return false
  }
}
