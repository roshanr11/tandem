import AppKit
import ApplicationServices
import BarCore
import XCTest

@testable import Aftertouch

/// Closed list of controls in our own freshly launched app. The only edit
/// is a reversible, in-memory exercise with a built-in picture. No global
/// input, grant prompts, external document or microphone activation.
private enum ReleaseButton: String, CaseIterable {
  case preview = "voice.preview"
  case end = "voice.cancel"
  case options = "settings.open"
  case sample = "model.sample.local"
  case close = "settings.close"
  case lesson = "picture.start"
  case picture = "picture.open"
  case teach = "connect.teach"
  case tour = "tour.start"
  case next = "tour.next.1"
  case stop = "session.stop"
  case resume = "session.resume"
  case disconnect = "session.disconnect"
}

@MainActor private struct ReleasePanel {
  let app: NSRunningApplication

  func owned(_ node: AXUIElement) -> Bool {
    var pid: pid_t = 0
    return !app.isTerminated && AXUIElementGetPid(node, &pid) == .success
      && pid == app.processIdentifier
  }

  func view() -> [String: AXUIElement] {
    guard !app.isTerminated else { return [:] }
    let root = AXUIElementCreateApplication(app.processIdentifier)
    guard var stack = try? Inspection.attribute(root, "AXWindows", [AXUIElement].self)
    else { return [:] }
    var result = [String: AXUIElement]()
    var count = 0
    while let node = stack.popLast() {
      count += 1
      guard count < 300, owned(node) else { return [:] }
      if let name = try? Inspection.attribute(node, "AXIdentifier", String.self),
        !name.isEmpty
      {
        // Controls have to be unambiguous even during window transitions.
        if (ReleaseButton(rawValue: name) != nil || name == PictureControl.warmth.id)
          && result[name] != nil
        {
          return [:]
        }
        result[name] = node
      }
      if let children = try? Inspection.attribute(node, "AXChildren", [AXUIElement].self) {
        stack.append(contentsOf: children)
      }
    }
    return result
  }

  /// Restrict output to known states in Tandem’s own UI. Never log the
  /// accessible tree, status text, user instructions or window title.
  func reportWaiting(for action: ReleaseButton) {
    let nodes = view()
    let phases = Phase.allCases.map(\.rawValue) + ["connecting"]
    let phase = phases.first(where: { nodes["phase." + $0] != nil }) ?? "unknown"
    let buttons = ReleaseButton.allCases.filter { nodes[$0.rawValue] != nil }.map(\.rawValue)
    var problem = "unknown"
    if let status = nodes["session.status"],
      let value = try? Inspection.attribute(status, "AXValue", String.self)
    {
      let hints = [
        "Couldn't open the included": "image", "Run the app builder": "setup",
        "Checking the local": "opening", "Checking the selected": "binding",
        "Couldn't start": "launch", "No fresh": "timeout", "No verified": "observation",
        "Window or permission": "capture", "Too many requests": "queue",
        "Time budget": "budget", "Session ended": "runtime", "Disconnected": "closed",
        "Stopped": "stopped", "Permission changed": "permission",
      ]
      problem = hints.first { value.hasPrefix($0.key) }?.value ?? "other"
    }
    print(
      "Mac check | waiting for \(action.rawValue) | phase \(phase) | status \(problem) | available \(buttons)"
    )
  }

  /// Accept only the built-in Warmth control while its value is exactly
  /// what this exercise expects. All access stays inside the signed app.
  func warmth(at expected: Double) -> AXUIElement? {
    let nodes = view()
    guard nodes[ReleaseButton.tour.rawValue] != nil, nodes["question.start"] != nil,
      let node = nodes[PictureControl.warmth.id], owned(node),
      (try? Inspection.attribute(node, "AXRole", String.self)) == "AXSlider",
      (try? Inspection.attribute(node, "AXEnabled", Bool.self)) == true,
      let value = try? Inspection.attribute(node, "AXValue", NSNumber.self),
      value.doubleValue == expected
    else { return nil }
    return node
  }

  func button(_ action: ReleaseButton) -> AXUIElement? {
    guard let node = view()[action.rawValue], owned(node),
      (try? Inspection.attribute(node, "AXRole", String.self)) == "AXButton",
      (try? Inspection.attribute(node, "AXEnabled", Bool.self)) == true
    else { return nil }
    return node
  }
}

extension FirstRunTests {
  @MainActor func checkReleaseFlow(_ launched: NSRunningApplication, app: URL) async throws {
    guard AXIsProcessTrusted() else {
      print("Mac check | no existing Accessibility grant for the release UI test")
      return
    }
    let ui = ReleasePanel(app: launched)
    @MainActor func press(_ action: ReleaseButton, line: UInt = #line) async throws {
      let start = ContinuousClock.now
      var match: AXUIElement?
      do {
        try await until(line: line) {
          match = ui.button(action)
          return match != nil
        }
      } catch {
        ui.reportWaiting(for: action)
        throw error
      }
      guard let node = match, ui.owned(node) else {
        print("Mac check | owner lost before \(action.rawValue)")
        throw FlowError.refused
      }
      let result = AXUIElementPerformAction(node, kAXPressAction as CFString)
      guard result == .success else {
        // An AX timeout does not establish that the button was never pressed.
        // Report it. Never press an action twice.
        print(
          "Mac check | press \(action.rawValue) returned \(result.rawValue) in \(start.duration(to: .now))"
        )
        ui.reportWaiting(for: action)
        throw FlowError.refused
      }
      print(
        "Mac check | release button \(action.rawValue) | wait and press \(start.duration(to: .now))"
      )
    }

    try await press(.preview)
    try await until {
      let view = ui.view()
      return view["voice.listen"] != nil || view["voice.recheck"] != nil
    }
    try await press(.end)
    try await press(.options)
    try await press(.sample)
    try await until {
      guard let label = ui.view()["model.result"],
        let answer = try? Inspection.attribute(label, "AXValue", String.self)
      else { return false }
      return answer.hasPrefix("Found Saturation")
    }
    try await press(.close)
    let before = ui.view()
    try await press(.lesson)
    for (expected, move) in [(0.0, kAXIncrementAction), (1.0, kAXDecrementAction)] {
      var slider: AXUIElement?
      try await until {
        slider = ui.warmth(at: expected)
        return slider != nil
      }
      guard let slider, ui.owned(slider),
        AXUIElementPerformAction(slider, move as CFString) == .success
      else { throw FlowError.refused }
    }
    try await until { ui.warmth(at: 0) != nil }
    print("Mac check | signed app Accessibility adjusted Warmth 0 to 1 to 0 in teaching")
    try await press(.tour)
    try await press(.next)
    try await until { ui.view()["tour.next.2"] != nil }
    XCTAssertNil(ui.view()["guide.apply"])
    try await press(.stop)
    try await press(.resume)
    try await until {
      let view = ui.view()
      return view["session.resume"] == nil && view["session.stop"] != nil
        && view["tour.next.2"] == nil
    }
    try await press(.disconnect)
    try await until { ui.button(.preview) != nil }
    let after = ui.view()
    for grant in ["permission.screen", "permission.access"] {
      XCTAssertEqual(before[grant] != nil, after[grant] != nil)
    }
    print("Mac check | signed app completed an in-app tour, stop, resume and disconnect")
    let cove = "org.tandem.computeruse.cove"
    let source = app.appendingPathComponent("Contents/Helpers/Cove.app").resolvingSymlinksInPath()
    let prior = NSRunningApplication.runningApplications(withBundleIdentifier: cove)
    var editor: NSRunningApplication?
    defer { if let editor, !editor.isTerminated { editor.terminate() } }
    try await press(.picture)
    try await until {
      let candidates = NSRunningApplication.runningApplications(withBundleIdentifier: cove).filter {
        other in
        other.isFinishedLaunching && !other.isTerminated
          && other.bundleURL?.resolvingSymlinksInPath().path == source.path
          && !prior.contains(where: { $0.processIdentifier == other.processIdentifier })
      }
      guard candidates.count == 1 else { return false }
      editor = candidates.first
      return true
    }
    let view = ui.view()
    if view["permission.screen"] != nil || view["permission.access"] != nil {
      print(
        "Mac check | release stopped without prompting | screen required \(view["permission.screen"] != nil) | accessibility required \(view["permission.access"] != nil)"
      )
      XCTAssertNil(ui.button(.teach))
      return
    }
    try await press(.teach)
    try await press(.tour)
    try await press(.next)
    try await until { ui.view()["tour.next.2"] != nil }
    XCTAssertNil(ui.view()["guide.apply"])
    try await press(.stop)
    try await press(.resume)
    try await until {
      let view = ui.view()
      return view["session.resume"] == nil && view["session.stop"] != nil
        && view["tour.next.2"] == nil
    }
    try await press(.disconnect)
    try await until { ui.button(.preview) != nil }
    XCTAssertTrue(try XCTUnwrap(editor).terminate())
    try await until { editor?.isTerminated == true }
    print("Mac check | release picture, teaching tour, stop, resume and disconnect completed")
  }
}
