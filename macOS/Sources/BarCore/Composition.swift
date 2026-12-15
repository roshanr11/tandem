import Foundation

/// Editing is a veto. The controller sees the start of a draft and the
/// submitted instruction, never the intermediate keystrokes.
public struct Composition: Equatable {
  public private(set) var text = ""
  private var original: String?

  public init() {}

  public var active: Bool { !text.isEmpty || original != nil }
  public var correcting: Bool { original != nil }

  private func clean(_ value: String) -> String {
    value.trimmingCharacters(in: .whitespacesAndNewlines)
  }

  public var unchanged: Bool {
    guard let original else { return false }
    return clean(original) == clean(text)
  }

  public var tooLong: Bool { text.unicodeScalars.count > 4096 }

  public var canSubmit: Bool { !clean(text).isEmpty && !unchanged && !tooLong }

  /// Return true exactly when starting a draft. Pasting and dictation can
  /// replace the entire field in one update.
  @discardableResult public mutating func edit(_ next: String) -> Bool {
    let wasActive = active
    text = next
    return !wasActive && active
  }

  @discardableResult public mutating func correct(_ transcript: String) -> Bool {
    guard !active, !clean(transcript).isEmpty else { return false }
    original = transcript
    text = transcript
    return true
  }

  public mutating func clear() { self = Composition() }
}
