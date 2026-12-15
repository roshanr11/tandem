import AppKit
import ApplicationServices
import BarCore
import CoreGraphics

extension Choice {
  typealias FrontRead = @MainActor () async throws -> Choice

  /// Bind the app and window during the click. The returned operation is
  /// read-only. There is no screen capture, connection or input authority.
  @MainActor static func frontLabels() throws -> FrontRead {
    let start = ContinuousClock.now
    guard AXIsProcessTrusted() else { throw FrontProblem.access }
    guard let owner = NSWorkspace.shared.frontmostApplication,
      owner.processIdentifier != getpid(), !owner.isTerminated,
      let app = owner.localizedName, let bundle = owner.bundleIdentifier
    else { throw FrontProblem.activate }
    guard !Inspection.excluded(app), !Inspection.excluded(bundle)
    else { throw FrontProblem.excluded }

    let pid = owner.processIdentifier
    let selection = try FrontSelection(
      visible: {
        guard AXIsProcessTrusted() else { throw FrontProblem.access }
        guard !owner.isTerminated, owner.isActive,
          NSWorkspace.shared.frontmostApplication?.processIdentifier == pid
        else { throw FrontProblem.changed }
        guard
          let rows = CGWindowListCopyWindowInfo(
            [.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]]
        else { throw FrontProblem.ambiguous }
        return try frontWindows(in: rows, pid: pid)
      }, elapsed: { start.duration(to: .now) })
    let window = selection.window
    let application = AXUIElementCreateApplication(pid)
    return {
      #if DEBUG
        let delay = start.duration(to: .now)
        defer {
          print("Mac check | front lookup before task \(delay) | total \(start.duration(to: .now))")
        }
      #endif
      let active = try await selection.read { try await focused(application, stage: .focus) }
      let title = try await selection.read { try await document(active, in: window.bounds) }
      let confirmed = try await selection.read { try await focused(application, stage: .confirm) }
      guard CFEqual(confirmed, active) else { throw FrontProblem.changed }
      let area = window.bounds
      guard let (display, scale) = try? coordinateSpace(area),
        area.width * area.height * CGFloat(scale * scale) <= 24_000_000
      else { throw FrontProblem.display }
      return Choice(
        window: nil, front: active, number: window.number, pid: pid, app: app, title: title,
        bundle: bundle, display: display, scale: scale, bounds: area)
    }
  }

  /// The public on-screen list is front to back. Ignore window names even
  /// when recording permission is available. Never skip an unreadable
  /// normal window belonging to the chosen process.
  static func frontWindows(in rows: [[String: Any]], pid: pid_t) throws -> [FrontSelection.Window] {
    var windows: [FrontSelection.Window] = []
    for row in rows where (row[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value == pid {
      guard let layer = row[kCGWindowLayer as String] as? NSNumber else {
        throw FrontProblem.ambiguous
      }
      guard layer.intValue == 0 else { continue }
      guard row[kCGWindowIsOnscreen as String] as? Bool == true,
        let number = (row[kCGWindowNumber as String] as? NSNumber)?.uint32Value, number != 0,
        let dict = row[kCGWindowBounds as String] as? NSDictionary,
        let frame = CGRect(dictionaryRepresentation: dict as CFDictionary),
        !frame.isEmpty, !frame.isInfinite, !frame.isNull
      else { throw FrontProblem.ambiguous }
      windows.append(.init(pid: pid, number: number, bounds: frame.integral))
    }
    return windows
  }

  private enum Stage: String { case focus, metadata, confirm }

  /// Keep blocking calls out of the main actor. A timeout while setting
  /// up the AX client is not a failed read and gets no second attempt.
  private static func query<T>(
    _ element: AXUIElement, _ stage: Stage, _ body: () throws -> T
  ) throws -> T {
    try Task.checkCancellation()
    let status = AXUIElementSetMessagingTimeout(element, 0.12)
    guard status == .success else {
      #if DEBUG
        print("Mac check | front timeout setup \(stage.rawValue) | status \(status.rawValue)")
      #endif
      throw FrontProblem.busy
    }
    do {
      return try body()
    } catch let failure as Inspection.ReadFailure {
      #if DEBUG
        print("Mac check | front read \(stage.rawValue) | status \(failure.status)")
      #endif
      guard failure.status == AXError.cannotComplete.rawValue else { throw failure }
      throw FrontSelection.Refusal.busy
    }
  }

  private static func focused(_ app: AXUIElement, stage: Stage) async throws -> AXUIElement {
    try query(app, stage) {
      guard let active = try Inspection.object(app, "AXFocusedWindow")
      else { throw FrontProblem.activate }
      return active
    }
  }

  private static func document(_ active: AXUIElement, in bounds: CGRect) async throws -> String {
    try query(active, .metadata) {
      let values = try Inspection.attributes(
        active, ["AXTitle", "AXSubrole", "AXModal", "AXSheets", "AXPosition", "AXSize"])
      guard let title = values["AXTitle"] as? String, !title.isEmpty
      else { throw FrontProblem.document }
      guard !Inspection.excluded(title), values["AXSubrole"] as? String == "AXStandardWindow",
        values["AXModal"].map({ CFGetTypeID($0) == CFBooleanGetTypeID() && $0 as? Bool == false })
          ?? true,
        values["AXSheets"].map({ ($0 as? [AXUIElement])?.isEmpty == true }) ?? true
      else { throw FrontProblem.excluded }
      guard let area = Inspection.shape(in: values), area.width >= 160, area.height >= 100
      else { throw FrontProblem.document }
      guard area == bounds else { throw FrontProblem.changed }
      return title
    }
  }
}
