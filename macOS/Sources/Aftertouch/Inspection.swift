import AppKit
import ApplicationServices
import BarCore
import CoreGraphics
import Foundation
import ScreenCaptureKit

/// Only a fixed category leaves the label picker on failure. Never put the
/// application, title, document or AX payload into a diagnostic.
enum FrontProblem: String, Error, CaseIterable {
  case access, activate, excluded, busy, document, display, ambiguous, changed

  var hint: String {
    switch self {
    case .access: return "Allow Accessibility before choosing a window."
    case .activate: return "Bring the other app forward, then choose Use front window."
    case .excluded: return "Choose a regular document without private fields or dialogs."
    case .busy:
      return
        "The app didn’t answer in time. Wait for it to finish opening, then choose the window again."
    case .document: return "Open a named document and make its window larger before choosing it."
    case .display: return "Keep the whole window on one supported display, then choose it again."
    case .ambiguous:
      return
        "I couldn’t match one window. Move it away from other windows of the same size and try again."
    case .changed:
      return "The front window changed. Bring the document forward and choose it again."
    }
  }

  static func reason(for error: Error) -> Self {
    if let problem = error as? Self { return problem }
    if let read = error as? Inspection.ReadFailure, read.status == AXError.cannotComplete.rawValue {
      return .busy
    }
    return .excluded
  }
}

// No private window-number attributes. An ambiguous AX-to-window match is
// unusable. Visible duplicate titles are never resolved just by their text.
struct Choice: Identifiable {
  // A label-only choice has an AX window identity and no capturable window.
  let window: SCWindow?
  let front: AXUIElement?
  let selectionID = UUID()
  let number: CGWindowID
  var labelsOnly: Bool { window == nil && front != nil }
  var builtIn: Bool { window == nil && front == nil }
  let pid: pid_t
  let app: String
  let title: String
  let bundle: String
  let display: CGDirectDisplayID
  let scale: Int
  let bounds: CGRect
  var id: String { String(number) }
  var label: String { "\(app) · \(title)" }

  var wire: [String: Any] {
    [
      "window": id, "pid": Int(pid), "display": String(display), "app": app,
      "document": title, "bounds": bounds.logical, "scale": scale,
    ]
  }

  static func coordinateSpace(_ bounds: CGRect) throws -> (CGDirectDisplayID, Int) {
    var ids = [CGDirectDisplayID](repeating: 0, count: 8)
    var count: UInt32 = 0
    guard CGGetDisplaysWithRect(bounds, 8, &ids, &count) == .success, count == 1,
      CGDisplayBounds(ids[0]).contains(bounds),
      let mode = CGDisplayCopyDisplayMode(ids[0]), mode.width > 0,
      mode.pixelWidth % mode.width == 0
    else { throw FlowError.stale }
    return (ids[0], max(1, mode.pixelWidth / mode.width))
  }

  static func list() async throws -> [Choice] {
    guard CGPreflightScreenCaptureAccess() else { throw FlowError.unavailable }
    let shareable = try await SCShareableContent.excludingDesktopWindows(
      true, onScreenWindowsOnly: true)
    var choices = [Choice]()
    for win in shareable.windows {
      guard let owner = win.owningApplication, owner.processID != getpid(), win.windowLayer == 0,
        let title = win.title, !title.isEmpty, win.frame.width >= 160, win.frame.height >= 100,
        !Inspection.excluded(title), !Inspection.excluded(owner.applicationName),
        !Inspection.excluded(owner.bundleIdentifier),
        let (display, scale) = try? coordinateSpace(win.frame.integral),
        win.frame.width * win.frame.height * CGFloat(scale * scale) <= 24_000_000
      else { continue }
      choices.append(
        Choice(
          window: win, front: nil, number: win.windowID, pid: owner.processID,
          app: owner.applicationName,
          title: title, bundle: owner.bundleIdentifier, display: display,
          scale: scale, bounds: win.frame.integral))
    }
    return choices
  }

  /// AX supplies the title and actual window object. The public CG list
  /// supplies PID, geometry and a window number even without recording access.
  /// Only an explicit request for the front app takes this path.
  @MainActor static func frontLabels() throws -> Choice {
    guard AXIsProcessTrusted() else { throw FrontProblem.access }
    guard let owner = NSWorkspace.shared.frontmostApplication,
      owner.processIdentifier != getpid(), !owner.isTerminated,
      let app = owner.localizedName, let bundle = owner.bundleIdentifier
    else { throw FrontProblem.activate }
    guard !Inspection.excluded(app), !Inspection.excluded(bundle)
    else { throw FrontProblem.excluded }

    let pid = owner.processIdentifier
    let application = AXUIElementCreateApplication(pid)
    guard AXUIElementSetMessagingTimeout(application, 0.12) == .success
    else { throw FrontProblem.busy }
    guard let active = try Inspection.object(application, "AXFocusedWindow")
    else { throw FrontProblem.activate }
    guard let title = try Inspection.attribute(active, "AXTitle", String.self), !title.isEmpty
    else { throw FrontProblem.document }
    guard !Inspection.excluded(title),
      try Inspection.attribute(active, "AXSubrole", String.self) == "AXStandardWindow",
      try Inspection.attribute(active, "AXModal", Bool.self) != true
    else { throw FrontProblem.excluded }
    guard let area = try Inspection.shape(active), area.width >= 160, area.height >= 100
    else { throw FrontProblem.document }
    guard let (display, scale) = try? coordinateSpace(area),
      area.width * area.height * CGFloat(scale * scale) <= 24_000_000
    else { throw FrontProblem.display }
    guard
      let rows = CGWindowListCopyWindowInfo(
        [.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]],
      let number = uniqueWindow(in: rows, pid: pid, bounds: area)
    else { throw FrontProblem.ambiguous }
    // Never follow a different document if focus moved during the lookup.
    guard owner.isActive, let confirmed = try Inspection.object(application, "AXFocusedWindow"),
      CFEqual(confirmed, active), owner.isActive
    else { throw FrontProblem.changed }
    return Choice(
      window: nil, front: active, number: number, pid: pid, app: app, title: title, bundle: bundle,
      display: display, scale: scale, bounds: area)
  }

  static func uniqueWindow(in rows: [[String: Any]], pid: pid_t, bounds: CGRect) -> CGWindowID? {
    let matches = rows.filter { row in
      guard (row[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value == pid,
        (row[kCGWindowLayer as String] as? NSNumber)?.intValue == 0,
        row[kCGWindowIsOnscreen as String] as? Bool == true,
        let dict = row[kCGWindowBounds as String] as? NSDictionary,
        let frame = CGRect(dictionaryRepresentation: dict as CFDictionary)
      else { return false }
      return bounds == frame.integral
    }
    guard matches.count == 1,
      let number = (matches[0][kCGWindowNumber as String] as? NSNumber)?.uint32Value, number != 0
    else { return nil }
    return number
  }

  @MainActor var dockSurface: DockSurface? {
    let dock = NSRunningApplication.runningApplications(withBundleIdentifier: "com.apple.dock")
    guard dock.count == 1, let process = dock.first, !process.isTerminated,
      process.bundleURL?.standardizedFileURL.path == "/System/Library/CoreServices/Dock.app",
      let primary = NSScreen.screens.first,
      let screen = NSScreen.screens.first(where: {
        ($0.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value
          == display
      })
    else { return nil }
    let frame = screen.visibleFrame
    return DockSurface(
      pid: process.processIdentifier, level: Int(CGWindowLevelForKey(.dockWindow)),
      screen: CGDisplayBounds(display),
      work: CGRect(
        x: frame.minX, y: primary.frame.maxY - frame.maxY,
        width: frame.width, height: frame.height))
  }

  private func overlapping(_ region: CGRect) throws -> [VisibleLayer] {
    guard
      let rows = CGWindowListCopyWindowInfo(
        [.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID
      ) as? [[String: Any]]
    else { throw FlowError.covered }
    var layers: [VisibleLayer] = []
    for row in rows {
      guard let id = row[kCGWindowNumber as String] as? NSNumber,
        let owner = row[kCGWindowOwnerPID as String] as? NSNumber,
        let alpha = row[kCGWindowAlpha as String] as? NSNumber,
        let dict = row[kCGWindowBounds as String] as? NSDictionary,
        let frame = CGRect(dictionaryRepresentation: dict as CFDictionary)
      else { throw FlowError.covered }
      if id.uint32Value == number || !frame.intersection(region).isEmpty {
        layers.append(
          VisibleLayer(
            window: id.uint32Value, pid: owner.int32Value,
            bounds: frame, alpha: alpha.doubleValue,
            level: (row[kCGWindowLayer as String] as? NSNumber)?.intValue))
      }
      if id.uint32Value == number { break }
    }
    return layers
  }

  /// Some systems expose the Dock backing surface as a full-display window
  /// even when the Dock is idle. Confirm the bound window independently at
  /// nine points in the control. Never read another owner's AX attributes.
  func hitsWindow(_ region: CGRect, bound: AXUIElement) -> Bool {
    let desktop = AXUIElementCreateSystemWide()
    let xInset = min(4, region.width / 4)
    let yInset = min(4, region.height / 4)
    for x in [region.midX, region.minX + xInset, region.maxX - xInset] {
      for y in [region.midY, region.minY + yInset, region.maxY - yInset] {
        var hit: AXUIElement?
        var owner: pid_t = 0
        guard AXUIElementCopyElementAtPosition(desktop, Float(x), Float(y), &hit) == .success,
          let hit, AXUIElementGetPid(hit, &owner) == .success, owner == pid
        else { return false }
        if CFEqual(hit, bound) { continue }
        guard AXUIElementSetMessagingTimeout(hit, 0.032) == .success,
          let root = try? Inspection.object(hit, "AXWindow"), CFEqual(root, bound)
        else { return false }
      }
    }
    return true
  }

  func requireVisible(_ rect: [Int], ink: UInt32?, dock: DockSurface?, bound: AXUIElement) throws {
    guard rect.count == 4 else { throw FlowError.covered }
    let region = CGRect(x: rect[0], y: rect[1], width: rect[2], height: rect[3])
    let layers = try overlapping(region)
    guard
      VisibleLayer.visible(
        region, in: number, pid: pid, layers: layers,
        ink: ink, host: getpid(), dock: dock,
        confirmWindow: {
          hitsWindow(region, bound: bound) && (try? overlapping(region)) == layers
        })
    else { throw FlowError.covered }
  }

  func current() throws {
    guard AXIsProcessTrusted(), labelsOnly || CGPreflightScreenCaptureAccess() else {
      throw FlowError.unavailable
    }
    // Resolve only the exact captured window number among visible windows.
    guard
      let info = CGWindowListCopyWindowInfo(
        [.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
        as? [[String: Any]],
      let row = info.first(where: {
        ($0[kCGWindowNumber as String] as? NSNumber)?.uint32Value == number
      })
    else { throw FlowError.stale }
    guard (row[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value == pid else {
      throw FlowError.stale
    }
    if labelsOnly {
      guard front != nil, Self.uniqueWindow(in: info, pid: pid, bounds: bounds) == number else {
        throw FlowError.stale
      }
    } else if row[kCGWindowName as String] as? String != title {
      throw FlowError.stale
    }
    guard row[kCGWindowIsOnscreen as String] as? Bool == true else { throw FlowError.stale }
    guard let dict = row[kCGWindowBounds as String] as? NSDictionary,
      let frame = CGRect(dictionaryRepresentation: dict as CFDictionary),
      frame.integral == bounds
    else { throw FlowError.stale }
    let (d, s) = try Choice.coordinateSpace(frame.integral)
    guard d == display, s == scale else { throw FlowError.stale }
  }
}

extension CGRect {
  var logical: [Int] { [Int(minX), Int(minY), Int(width), Int(height)] }
}

struct Field: Encodable, Equatable {
  let name: String
  let role: String
  let ref: String
  let rect: [Int]
  let focused: Bool
  let enabled: Bool
  var checked: Bool?
  var value: Double?
  var low: Double?
  var high: Double?
  var step: Double?
  var content: String?
  var caret: Int?
  var selection: [Int]?
}

struct Tree {
  let window: AXUIElement
  let fields: [Field]
  let elements: [String: AXUIElement]
  let focused: Bool
  let document: String
  let identity: String
}

/// All methods run on the host actor, separate from UI and IPC.
final class Inspection {
  private let target: Choice
  private let text: Bool
  private let observationApp: AXUIElement
  private let preflightApp: AXUIElement
  private var bound: AXUIElement?
  private var document: String?
  private var identifier = UUID().uuidString
  private var known: [String: AXUIElement] = [:]
  private var next = 0

  // This is a conservative denylist, not a secret detector. The parent also
  // checks protected fields and modal sheets before and after capture.
  static func excluded(_ string: String) -> Bool {
    let normalized = string.lowercased().replacingOccurrences(of: "_", with: " ")
      .replacingOccurrences(of: "-", with: " ")
    let words = [
      "password", "keychain", "security code", "1password", "keepass", "bitwarden",
      "private browsing", "incognito", "private window", "authentication", "passcode",
      "sign in", "system settings", "permission", "authorize", "terminal", "iterm",
      "private key", "one time code", "loginwindow", "accessibility settings",
      "credential", "api key", "access token", "auth token", "refresh token",
      "security token", "recovery code",
    ]
    return words.contains(where: { normalized.contains($0) })
  }

  init(choice: Choice, allowText: Bool) {
    target = choice
    // Plain insertion is restricted to named, local document editors.
    text =
      !choice.builtIn && !choice.labelsOnly && allowText && Self.textApps.contains(choice.bundle)
    // Two references to the same process. The AX timeout belongs to the
    // local object. TextEdit can take more than 120 ms to reply to
    // AXWindows after activation. Only the observation-side app handle
    // gets this allowance. A late observation cannot authorize input.
    observationApp = AXUIElementCreateApplication(choice.pid)
    preflightApp = AXUIElementCreateApplication(choice.pid)
    AXUIElementSetMessagingTimeout(observationApp, 0.24)
    AXUIElementSetMessagingTimeout(preflightApp, 0.04)
  }

  static let textApps: Set<String> = ["com.apple.TextEdit", "com.coteditor.CotEditor"]

  /// A write was attempted. Never turn a failed reply into a retry or
  /// emit an app name, field value, document path or requested text.
  struct WriteFailure: Error {
    enum Operation: String, Sendable {
      case insertion, caret, slider, focus

      var notice: String {
        switch self {
        case .insertion:
          return "Some text may have appeared. Check the document and caret before typing more."
        case .caret: return "The caret may have moved. Check its position before typing."
        case .slider: return "The slider may have moved. Check its value before another change."
        case .focus: return "The active window may have changed. Check which window is in front."
        }
      }
    }
    let operation: Operation
    let status: Int32

    static func check(_ result: AXError, _ operation: Operation) throws {
      guard result == .success else {
        throw WriteFailure(operation: operation, status: result.rawValue)
      }
    }
  }

  /// Only public AX attribute constants and error numbers, never values.
  struct ReadFailure: Error {
    let attribute: String
    let status: Int32

    /// Applies only to capturing a view before the first input. Never
    /// repeat OS calls, visibility checks at dispatch, or edits.
    func mayRepeatObservation(after: Int, submitted: Int, current: Bool) -> Bool {
      status == AXError.cannotComplete.rawValue && after == 0 && submitted == 0 && current
    }
  }

  /// A busy app can time out on either read. Only the disarmed teaching
  /// path may discard that entire pair and start once more. Never combine
  /// two sides of a failed read or use this helper around input.
  static func teachingPair<T>(stillTeaching: () -> Bool, read: () throws -> T) throws -> (T, T) {
    do {
      return (try read(), try read())
    } catch let failure as ReadFailure
      where failure.status == AXError.cannotComplete.rawValue && stillTeaching()
    {
      return (try read(), try read())
    }
  }

  static func read(_ element: AXUIElement, _ key: String) throws -> CFTypeRef? {
    var value: CFTypeRef?
    let status = AXUIElementCopyAttributeValue(element, key as CFString, &value)
    switch status {
    case .success: return value
    case .attributeUnsupported, .noValue: return nil
    default: throw ReadFailure(attribute: key, status: status.rawValue)
    }
  }

  /// Read related attributes in one round trip. This is never a cache.
  /// A missing attribute and a failed read have different meanings, just
  /// like the single-read path. Fall back only for an unsupported batch
  /// API or an ambiguous null, never to paper over a transport failure.
  static func attributes(_ node: AXUIElement, _ names: [String]) throws -> [String: CFTypeRef] {
    var raw: CFArray?
    let status = AXUIElementCopyMultipleAttributeValues(
      node, names as CFArray, AXCopyMultipleAttributeOptions(rawValue: 0), &raw)
    var result = [String: CFTypeRef]()
    if status == .notImplemented {
      for key in names { result[key] = try read(node, key) }
      return result
    }
    guard status == .success, let values = raw as? [AnyObject], values.count == names.count else {
      throw ReadFailure(attribute: "attributes", status: status.rawValue)
    }
    for (key, value) in zip(names, values) {
      if CFGetTypeID(value) == CFNullGetTypeID() {
        result[key] = try read(node, key)
      } else if CFGetTypeID(value) == AXValueGetTypeID(),
        AXValueGetType(value as! AXValue) == .axError
      {
        var error = AXError.failure
        guard AXValueGetValue(value as! AXValue, .axError, &error) else {
          throw FlowError.invalid
        }
        guard error == .noValue || error == .attributeUnsupported else {
          throw ReadFailure(attribute: key, status: error.rawValue)
        }
      } else {
        result[key] = value
      }
    }
    return result
  }

  static func attribute<T>(_ element: AXUIElement, _ key: String, _ type: T.Type) throws -> T? {
    try read(element, key) as? T
  }

  static func object(_ element: AXUIElement, _ key: String) throws -> AXUIElement? {
    guard let raw = try read(element, key), CFGetTypeID(raw) == AXUIElementGetTypeID() else {
      return nil
    }
    return (raw as! AXUIElement)
  }

  static func shape(_ element: AXUIElement) throws -> CGRect? {
    try shape(in: attributes(element, ["AXPosition", "AXSize"]))
  }

  private static func shape(in values: [String: CFTypeRef]) -> CGRect? {
    guard let p = values["AXPosition"], let s = values["AXSize"],
      CFGetTypeID(p) == AXValueGetTypeID(), CFGetTypeID(s) == AXValueGetTypeID()
    else { return nil }
    var pt = CGPoint.zero
    var sz = CGSize.zero
    guard AXValueGetValue(p as! AXValue, .cgPoint, &pt),
      AXValueGetValue(s as! AXValue, .cgSize, &sz),
      pt.x.isFinite, pt.y.isFinite, sz.width.isFinite, sz.height.isFinite,
      sz.width > 0, sz.height > 0
    else { return nil }
    return CGRect(origin: pt, size: sz).integral
  }

  static func settable(_ element: AXUIElement, _ key: String) -> Bool {
    var settable = DarwinBoolean(false)
    return AXUIElementIsAttributeSettable(element, key as CFString, &settable) == .success
      && settable.boolValue
  }

  private func bind(_ app: AXUIElement) throws -> (AXUIElement, String) {
    try target.current()
    let roots = try Self.attribute(app, "AXWindows", [AXUIElement].self) ?? []
    guard roots.count <= 128 else { throw FlowError.unavailable }
    let candidates = try roots.filter {
      guard try Self.attribute($0, "AXTitle", String.self) == target.title else { return false }
      return try Self.shape($0) == target.bounds
    }
    guard candidates.count == 1, let window = candidates.first else {
      throw FlowError.privateWindow
    }
    let safety = try Self.attributes(window, ["AXSubrole", "AXModal", "AXSheets"])
    guard safety["AXSubrole"] as? String == "AXStandardWindow",
      safety["AXModal"].map({ CFGetTypeID($0) == CFBooleanGetTypeID() && $0 as? Bool == false })
        ?? true,
      safety["AXSheets"].map({ ($0 as? [AXUIElement])?.isEmpty == true }) ?? true
    else { throw FlowError.privateWindow }
    let path = try Self.attribute(window, "AXDocument", String.self) ?? ""
    guard !Self.excluded(path), target.front.map({ CFEqual($0, window) }) ?? true,
      bound.map({ CFEqual($0, window) }) ?? true,
      document.map({ $0 == path }) ?? true
    else { throw FlowError.stale }
    bound = window
    document = path
    return (window, path)
  }

  private func token(for element: AXUIElement) -> String {
    if let existing = known.first(where: { CFEqual($0.value, element) }) { return existing.key }
    next += 1
    return "e\(next)"
  }

  private func field(_ element: AXUIElement, role: String) throws -> Field? {
    let map = [
      "AXSlider": "slider", "AXButton": "button", "AXTextArea": "text",
      "AXTextField": "text", "AXLink": "link", "AXMenuButton": "menu",
      "AXCheckBox": "button", "AXRadioButton": "button", "AXPopUpButton": "menu",
    ]
    guard let kind = map[role] else { return nil }
    // Keep metadata from the same read, including focus. Never batch a
    // value or selection here. Those need their own role and grant checks.
    let flags = try Self.attributes(element, ["AXPosition", "AXSize", "AXEnabled", "AXFocused"])
    guard let r = Self.shape(in: flags), target.bounds.contains(r) else { return nil }
    // A popup's title can be the selected content rather than a stable
    // label. Use a description or a linked title for these controls.
    var label =
      role == "AXPopUpButton" ? "" : try Self.attribute(element, "AXTitle", String.self) ?? ""
    if label.isEmpty {
      do {
        label = try Self.attribute(element, "AXDescription", String.self) ?? ""
        if label.isEmpty, let titleElement = try Self.object(element, "AXTitleUIElement") {
          label = try Self.attribute(titleElement, "AXValue", String.self) ?? ""
        }
      } catch let failure as ReadFailure
        where failure.attribute == "AXDescription"
        && failure.status == AXError.failure.rawValue && Self.textApps.contains(target.bundle)
      {
        // TextEdit can return kAXErrorFailure instead of noValue when a
        // control lacks this optional description. Omit unnamed buttons.
        // Only the existing text-area fallback may still be used. These
        // reads cannot override required identity, privacy or focus checks.
        if role != "AXTextArea" { return nil }
      }
    }
    guard !Self.excluded(label) else { throw FlowError.privateWindow }
    if label.isEmpty {
      if role == "AXTextArea" { label = "Document" } else { return nil }
    }
    let rawEnabled = flags["AXEnabled"]
    if let rawEnabled, CFGetTypeID(rawEnabled) != CFBooleanGetTypeID() {
      throw FlowError.invalid
    }
    let declared = rawEnabled as? Bool
    let focus = flags["AXFocused"] as? Bool ?? false
    // Some NSTextViews omit AXEnabled. Require positive support for *both*
    // editing operations on a focused local document in that case. An
    // explicit disabled value is final. Capability metadata is the same
    // in teaching and control. Checking it reads no selection or text.
    // Reading and writing the document both independently require text.
    let enabled =
      declared
      ?? (role == "AXTextArea" && Self.textApps.contains(target.bundle) && focus
        && Self.settable(element, "AXSelectedText")
        && Self.settable(element, "AXSelectedTextRange"))
    var result = Field(
      name: String(label.prefix(128)), role: kind, ref: token(for: element),
      rect: r.logical, focused: focus, enabled: enabled)
    // Represent a checkbox only when the state is explicit. Mixed
    // or missing values are not "off". No press method is exposed.
    if role == "AXCheckBox" {
      guard let raw = try Self.attribute(element, "AXValue", NSNumber.self),
        raw.doubleValue == 0 || raw.doubleValue == 1
      else { return nil }
      result.checked = raw.boolValue
    }
    if role == "AXSlider" {
      let range = try Self.attributes(
        element, ["AXValue", "AXMinValue", "AXMaxValue", "AXValueIncrement"])
      result.value = (range["AXValue"] as? NSNumber)?.doubleValue
      result.low = (range["AXMinValue"] as? NSNumber)?.doubleValue
      result.high = (range["AXMaxValue"] as? NSNumber)?.doubleValue
      let increment = (range["AXValueIncrement"] as? NSNumber)?.doubleValue
      result.step = increment.flatMap { $0 > 0 ? $0 : nil } ?? 1
    }
    if role == "AXTextArea", focus, text {
      let info = try Self.attributes(element, ["AXNumberOfCharacters", "AXSelectedTextRange"])
      guard let size = (info["AXNumberOfCharacters"] as? NSNumber)?.intValue,
        (0...8192).contains(size),
        let raw = info["AXSelectedTextRange"],
        CFGetTypeID(raw) == AXValueGetTypeID(),
        let string = try Self.attribute(element, "AXValue", String.self), string.utf16.count == size
      else { return result }
      var range = CFRange()
      guard AXValueGetValue(raw as! AXValue, .cfRange, &range),
        let caret = DocumentPosition.caret(in: string, start: range.location, length: range.length)
      else { return result }
      if range.length > 0 { result.selection = [range.location, range.length] }
      result.caret = caret
      result.content = string
    }
    return result
  }

  func inspect() throws -> Tree { try inspect(using: observationApp) }

  private func inspect(using app: AXUIElement) throws -> Tree {
    let (window, path) = try bind(app)
    let focus = try Self.attributes(app, ["AXFocusedWindow", "AXFrontmost"])
    let focused =
      focus["AXFrontmost"] as? Bool == true
      && (focus["AXFocusedWindow"].map({
        CFGetTypeID($0) == AXUIElementGetTypeID() && CFEqual($0, window)
      }) ?? false)
    var stack = [window]
    var fields = [Field]()
    var nodes: [String: AXUIElement] = [:]
    var visited = 0
    while let node = stack.popLast() {
      visited += 1
      guard visited <= 400 else { throw FlowError.unavailable }
      let kind = try Self.attributes(node, ["AXRole", "AXSubrole"])
      guard let role = kind["AXRole"] as? String else {
        throw FlowError.stale
      }
      let sub = kind["AXSubrole"] as? String ?? ""
      if ["AXSheet", "AXDialog", "AXWebArea", "AXPopover", "AXMenu"].contains(role)
        || ["AXSecureTextField", "AXDialog", "AXSystemDialog"].contains(sub)
      {
        throw FlowError.privateWindow
      }
      if let visible = try field(node, role: role) {
        fields.append(visible)
        nodes[visible.ref] = node
      }
      if ["AXStaticText", "AXTextArea", "AXImage", "AXTextField", "AXSlider"].contains(role) {
        continue
      }
      let kids = try Self.attribute(node, "AXChildren", [AXUIElement].self) ?? []
      if kids.count + stack.count > 400 { throw FlowError.unavailable }
      stack.append(contentsOf: kids.reversed())
    }
    known = nodes
    return Tree(
      window: window, fields: fields, elements: nodes, focused: focused, document: path,
      identity: identifier)
  }

  #if DEBUG
    enum Preflight: String, Sendable { case window, focus, field, visibility, commit }
    private(set) var stage = Preflight.window
  #endif

  func post(_ request: Submission, seen: Tree, gate: Interlock, dock: DockSurface?) throws
    -> InputReceipt
  {
    #if DEBUG
      stage = .window
    #endif
    guard !target.builtIn, !target.labelsOnly else { throw FlowError.refused }
    let fresh = try inspect(using: preflightApp)
    guard CFEqual(seen.window, fresh.window), seen.document == fresh.document,
      seen.identity == fresh.identity
    else { throw FlowError.stale }
    let stroke = request.stroke
    if stroke.kind == "focus" {
      let window = fresh.window
      AXUIElementSetMessagingTimeout(window, 0.032)
      return try gate.commit(request) {
        try WriteFailure.check(AXUIElementPerformAction(window, "AXRaise" as CFString), .focus)
      }
    }
    #if DEBUG
      stage = .focus
    #endif
    guard fresh.focused, seen.focused else { throw FlowError.stale }
    #if DEBUG
      stage = .field
    #endif
    guard let expected = seen.fields.first(where: { $0.ref == request.ref }),
      let field = fresh.fields.first(where: { $0.ref == request.ref }), field == expected,
      let node = fresh.elements[request.ref], let old = seen.elements[request.ref],
      CFEqual(old, node), field.enabled
    else { throw FlowError.stale }
    let key: String
    let value: CFTypeRef
    let operation: WriteFailure.Operation
    switch stroke.kind {
    case "set":
      guard field.role == "slider", let lo = field.low, let hi = field.high,
        lo <= stroke.value, stroke.value <= hi, let current = field.value,
        abs(current - stroke.value) <= 20
      else { throw FlowError.refused }
      operation = .slider
      key = "AXValue"
      value = NSNumber(value: stroke.value)
    case "text":
      guard text, field.role == "text", field.focused, field.content != nil,
        field.caret != nil, field.selection == nil
      else { throw FlowError.refused }
      operation = .insertion
      key = "AXSelectedText"
      value = stroke.text as CFString
    case "key":
      guard text, field.role == "text", field.focused, let source = field.content,
        field.selection == nil, stroke.keys == ["cmd", "down"]
      else { throw FlowError.refused }
      var range = CFRange(location: source.utf16.count, length: 0)
      guard let position = AXValueCreate(.cfRange, &range) else { throw FlowError.invalid }
      operation = .caret
      key = "AXSelectedTextRange"
      value = position
    default: throw FlowError.refused
    }
    guard Self.settable(node, key), AXUIElementSetMessagingTimeout(node, 0.032) == .success else {
      throw FlowError.refused
    }
    #if DEBUG
      stage = .visibility
    #endif
    try target.requireVisible(field.rect, ink: gate.inkWindow, dock: dock, bound: fresh.window)
    #if DEBUG
      stage = .commit
    #endif
    return try gate.commit(request) {
      try WriteFailure.check(AXUIElementSetAttributeValue(node, key as CFString, value), operation)
    }
  }
}
