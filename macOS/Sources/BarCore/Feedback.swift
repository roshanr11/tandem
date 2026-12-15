import Foundation
#if canImport(CoreGraphics)
  import CoreGraphics
#endif

/// Automatic screen-reader output is deliberately narrower than the visible
/// status. Even a legitimate control label can be an instruction if overheard.
public enum Feedback {
  public static func allowed(mic: Bool, headphones: Bool) -> Bool {
    !mic || headphones
  }

  public static func reply(status: String, listening: Bool) -> String? {
    switch status {
    case "verified": return "Result verified."
    case "stopped": return "Movement ended."
    case "cleared": return "Marker dismissed."
    case "held" where !listening: return "Request held. Check the status."
    case "question" where !listening: return "Clarification needed."
    case "uncertain" where !listening: return "Verification incomplete."
    case "observed": return "Observation available."
    case "pace": return "Pace changed."
    default: return nil
    }
  }

  public static func transition(from: Phase, to: Phase) -> String? {
    guard from != to else { return nil }
    switch to {
    case .paused: return "Session paused."
    case .review: return "Review required."
    case .teaching where from != .working: return "You have control."
    case .disconnected: return "Session closed."
    default: return nil
    }
  }

  /// Global top-left logical coordinates on any one display.
  public static func marker(rect: CGRect, in window: CGRect, provisional: Bool) -> String? {
    guard !provisional, !window.isEmpty, !rect.isEmpty, !window.isInfinite, !rect.isInfinite,
      window.contains(rect)
    else { return nil }
    let x = 3 * ((rect.midX - window.minX) / window.width)
    let y = 3 * ((rect.midY - window.minY) / window.height)
    guard (0..<3).contains(x), (0..<3).contains(y) else { return nil }
    let names = [
      "top left", "top center", "upper right",
      "middle left", "center", "middle right",
      "lower left", "bottom middle", "lower right",
    ]
    return "Marker, \(names[3 * Int(y) + Int(x)])."
  }
}
