import Foundation

/// Scope of one disconnected, read-only request for control names.
/// No connection, work ticket, or reference to a running session.
@MainActor public final class FrontSelection {
  public struct Window: Equatable {
    public let pid: Int32
    public let number: UInt32
    public let bounds: CGRect

    public init(pid: Int32, number: UInt32, bounds: CGRect) {
      self.pid = pid
      self.number = number
      self.bounds = bounds
    }
  }

  public enum Refusal: Error { case changed, ambiguous, busy }
  public let window: Window
  private let alone: Bool
  private let visible: () throws -> [Window]
  private let elapsed: () -> Duration
  private var repeated = false

  /// Visible normal windows of the original process, front to back.
  /// A tab or sheet must also pass the host's own AX identity checks.
  public init(visible: @escaping () throws -> [Window], elapsed: @escaping () -> Duration)
    throws
  {
    let rows = try visible()
    guard let first = rows.first, first.pid > 0, first.number > 0, !first.bounds.isEmpty,
      !rows.dropFirst().contains(where: { $0.bounds == first.bounds || $0.number == first.number })
    else { throw Refusal.ambiguous }
    window = first
    alone = rows.count == 1
    self.visible = visible
    self.elapsed = elapsed
  }

  private func checkTime() throws {
    try Task.checkCancellation()
    guard elapsed() < .seconds(1) else { throw Refusal.busy }
  }

  private func confirm() throws {
    // Even scheduling the first task can take longer than the lookup.
    // Do not ask the window server again on behalf of a stale click.
    try checkTime()
    let rows = try visible()
    try checkTime()
    guard rows.first == window,
      !rows.dropFirst().contains(where: { $0.bounds == window.bounds || $0.number == window.number }
      ),
      !repeated || rows.count == 1
    else { throw Refusal.changed }
  }

  /// One shared second chance across the initial focus read, document
  /// metadata and focus confirmation. Only a busy AX read can consume it.
  /// A late reply never starts another read or supplies a selection.
  public func read<T>(_ operation: () async throws -> T) async throws -> T {
    try confirm()
    let result: T
    do {
      result = try await operation()
    } catch Refusal.busy {
      guard alone, !repeated else { throw Refusal.busy }
      repeated = true
      try confirm()
      guard elapsed() < .milliseconds(400) else { throw Refusal.busy }
      result = try await operation()
    }
    try confirm()
    return result
  }
}
