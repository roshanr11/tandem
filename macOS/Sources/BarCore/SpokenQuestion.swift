import Foundation

/// A single interval for an editable question. Recognition has no send
/// decision. Only an explicit review action can read a guide request.
public struct SpokenQuestion: Equatable, Identifiable {
  public enum Stage: Equatable { case opening, listening, review }
  public enum Result: Equatable { case waiting, discard, stop, pause, disconnect, review }
  public let id = UUID()
  public let window: String
  public let fence: Int
  public private(set) var stage = Stage.opening
  public private(set) var text = ""
  public static let limit = 512
  public static let duration: UInt64 = 15_000_000_000
  private let opened: UInt64
  private var listeningSince: UInt64?
  private var interval: String?
  private var revision = 0
  private var firstWord: UInt64?
  private var negative = false
  private var retired = false

  public init(window: String, fence: Int, opened: UInt64) {
    self.window = window
    self.fence = fence
    self.opened = opened
  }

  public mutating func listen(at now: UInt64) {
    guard stage == .opening, now >= opened else { return }
    listeningSince = now
    stage = .listening
  }

  public func expired(at now: UInt64) -> Bool {
    guard stage == .listening, let listeningSince else { return false }
    return now < listeningSince || now - listeningSince >= Self.duration
  }

  public mutating func hear(
    id: String, revision next: Int, start: UInt64, end: UInt64, final: Bool, text words: String
  ) -> Result {
    guard !retired, stage != .review else { return .waiting }
    let result = evaluate(id: id, revision: next, start: start, end: end, final: final, text: words)
    if result != .waiting && result != .review {
      retired = true
      text = ""
    }
    return result
  }

  private mutating func evaluate(
    id: String, revision next: Int, start: UInt64, end: UInt64, final: Bool, text words: String
  ) -> Result {
    // Never turn a safety cue into text to be reviewed or sent.
    switch LocalCue.from(words, moving: false) {
    case .stop: return .stop
    case .disconnect: return .disconnect
    case .pause: return .pause
    case .cancel, .resume, .handBack, .there, .more: return .discard
    case .none: break
    }
    if LocalCue.bare(words) == "mute" { return .discard }
    guard stage == .listening, start >= opened, end >= start, !expired(at: end),
      !id.isEmpty, interval == nil || interval == id,
      firstWord == nil || firstWord == start, next > revision
    else { return .discard }
    firstWord = start
    interval = id
    revision = next
    let canonical = LocalCue.canonicalName(words)
    let body = canonical.hasPrefix("Tandem ") ? String(canonical.dropFirst(7)) : words
    let cleaned = body.trimmingCharacters(in: .whitespacesAndNewlines)
    let refusal =
      LocalCue.normalize(cleaned).range(
        of: #"\b(don't|never|not|no|wait|without)\b"#, options: .regularExpression) != nil
    if final && negative && !refusal { return .discard }
    negative = negative || refusal
    guard !cleaned.isEmpty, cleaned.unicodeScalars.count <= Self.limit,
      cleaned.rangeOfCharacter(from: .controlCharacters) == nil
    else { return .discard }
    text = cleaned
    if !final { return .waiting }
    guard !["tandem", "hey tandem"].contains(LocalCue.normalize(text)) else { return .discard }
    stage = .review
    return .review
  }

  public mutating func edit(_ replacement: String) {
    guard stage == .review else { return }
    text = replacement
  }

  public var tooLong: Bool { text.unicodeScalars.count > Self.limit }

  /// Only this accessor builds a request. The host must also check the
  /// session, current question, window, fence, teaching mode and stop gate.
  public func reviewedRequest(for id: UUID) -> String? {
    let clean = text.trimmingCharacters(in: .whitespacesAndNewlines)
    guard stage == .review, self.id == id, !tooLong, !clean.isEmpty,
      clean.rangeOfCharacter(from: .controlCharacters) == nil,
      LocalCue.from(clean, moving: false) == .none, LocalCue.bare(clean) != "mute"
    else { return nil }
    return GuideStep.request(clean)
  }
}
