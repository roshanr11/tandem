import Foundation

/// Only for a busy accessibility read before the first submission.
/// Never use while checking or performing an input.
public struct ObservationRetry {
  private let opening: Bool
  private var failures = 0
  private var onlyWindowList = true
  // Reserve the last 240 ms of a normal 1.1 s capture for one AX response.
  private static let lastStart = Duration.milliseconds(860)

  public init(sequence: Int) {
    opening = sequence == 1
  }

  /// A second failure can qualify only when both were opening AXWindows reads.
  /// All other busy reads keep their single, immediate full-sample restart.
  public mutating func delay(windowList: Bool, elapsed: Duration) -> Duration? {
    onlyWindowList = onlyWindowList && windowList
    failures += 1
    guard opening, onlyWindowList else { return failures == 1 ? .zero : nil }
    guard failures <= 2 else { return nil }
    let wait = Duration.milliseconds(failures == 1 ? 80 : 160)
    return mayStart(elapsed: elapsed + wait) ? wait : nil
  }

  public func mayStart(elapsed: Duration) -> Bool {
    !opening || !onlyWindowList || elapsed < Self.lastStart
  }
}
