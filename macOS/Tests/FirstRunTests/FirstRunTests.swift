import AVFoundation
import AppKit
import ApplicationServices
import BarCore
import CoreGraphics
import Speech
import XCTest

@testable import Aftertouch

/// The CI desktop is disposable. Never run an unattended editor check on a
/// contributor's desktop. No grant prompts, simulated human input or captures
/// of the display. Logs consist only of test milestones and permission flags.
final class FirstRunTests: XCTestCase {
  @MainActor @nonobjc func until(
    line: UInt = #line, _ predicate: @escaping @MainActor () -> Bool
  ) async throws {
    let end = ContinuousClock.now + .seconds(12)
    while !predicate() {
      guard ContinuousClock.now < end else {
        print("Mac check | deadline at test line \(line)")
        throw FlowError.unavailable
      }
      try await Task.sleep(for: .milliseconds(80))
    }
  }

  @MainActor @nonobjc func report(_ studio: Studio) {
    #if DEBUG
      let hints = [
        "Wait for a fresh window image", "Focus the window first", "Native target unavailable",
        "This step has changed or expired. Check it again.",
        "That suggestion is no longer active. Check the step again.",
        "Session ended. Recheck the window, runtime and profile.",
      ]
      let reason = hints.firstIndex(of: studio.detail) ?? -1
      print(
        "Mac check | phase \(studio.phase.rawValue) | armed \(studio.armed) | boundary \(studio.boundary) | reason \(reason)"
      )
    #endif
  }

  @MainActor func testDisposableTextEdit() async throws {
    let env = ProcessInfo.processInfo.environment
    guard env["GITHUB_ACTIONS"] == "true", env["RUNNER_ENVIRONMENT"] == "github-hosted",
      env["RUNNER_OS"] == "macOS", env["TANDEM_TEXTEDIT_CHECK"] == "1",
      let runtime = env["AFTERTOUCH_PYTHON"]
    else { throw XCTSkip("Reserved for a disposable GitHub-hosted Mac") }

    _ = NSApplication.shared
    let studio = Studio(runtime: runtime)
    defer { studio.quit() }
    XCTAssertEqual(studio.phase, .disconnected)
    XCTAssertFalse(studio.microphone)
    XCTAssertFalse(studio.canStart)
    XCTAssertTrue(studio.sharingScope.isEmpty)
    let speech = SFSpeechRecognizer.authorizationStatus() == .authorized
    let audio = AVCaptureDevice.authorizationStatus(for: .audio) == .authorized
    print(
      "Mac preflight | screen \(studio.screenAccess) | accessibility \(studio.readAccess) | mic \(audio) | speech \(speech)"
    )

    // Cancel synchronously before the recognition task can request access.
    studio.beginPractice()
    XCTAssertNotNil(studio.practice)
    XCTAssertTrue(studio.sharingScope.isEmpty)
    XCTAssertFalse(studio.canStart)
    studio.endPractice()
    await Task.yield()
    XCTAssertNil(studio.practice)
    XCTAssertFalse(studio.enablingVoice)
    XCTAssertFalse(studio.microphone)
    XCTAssertEqual(studio.phase, .disconnected)
    print("Mac check | entered and cancelled disconnected practice without recording")

    let workspace = NSWorkspace.shared
    let bundle = "com.apple.TextEdit"
    let app = try XCTUnwrap(workspace.urlForApplication(withBundleIdentifier: bundle))
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
    defer { try? FileManager.default.removeItem(at: folder) }
    let name = "Tandem-\(UUID().uuidString)"
    let file = folder.appendingPathComponent(name + ".txt")
    let original = Data("Field notes".utf8)
    try original.write(to: file)
    let config = NSWorkspace.OpenConfiguration()
    config.createsNewApplicationInstance = true
    config.addsToRecentItems = false
    config.promptsUserIfNeeded = false
    let prior = Set(
      NSRunningApplication.runningApplications(withBundleIdentifier: bundle).map(
        \.processIdentifier))
    let editor = try await workspace.open([file], withApplicationAt: app, configuration: config)
    guard !prior.contains(editor.processIdentifier), editor.bundleIdentifier == bundle else {
      throw FlowError.refused
    }
    defer { editor.terminate() }
    try await until { editor.isFinishedLaunching && !editor.isTerminated }
    print("Mac check | disposable document opened in a new TextEdit process")
    studio.checkAccess()
    guard studio.screenAccess && studio.readAccess else {
      if !studio.screenAccess {
        do {
          _ = try await Choice.list()
          XCTFail("Window enumeration should need Screen Recording")
        } catch FlowError.unavailable {}
      }
      XCTAssertFalse(studio.canStart)
      XCTAssertEqual(try Data(contentsOf: file), original)
      XCTAssertTrue(studio.sharingScope.isEmpty)
      studio.disconnect()
      throw XCTSkip("No existing Screen Recording and Accessibility grants. Verified denial only.")
    }

    // Require a unique match to our exact editor process and synthetic name.
    var candidates: [Choice] = []
    // Initial animation can still change size after isFinishedLaunching.
    // Require two consecutive stable observations before selecting a window.
    var previous: Choice?
    for _ in 0..<24 {
      let poll = try await Choice.list().filter {
        $0.pid == editor.processIdentifier && $0.bundle == bundle
          && [$0.title, $0.title + ".txt"].contains(file.lastPathComponent)
      }
      if poll.count == 1, let found = poll.first, let last = previous,
        last.id == found.id, last.bounds == found.bounds, last.title == found.title
      {
        candidates = poll
        break
      }
      previous = poll.count == 1 ? poll.first : nil
      try await Task.sleep(for: .milliseconds(350))
    }
    guard candidates.count == 1, let target = candidates.first else { throw FlowError.lost }
    let inspection = Inspection(choice: target, allowText: true)
    // Print only comparisons to the known test fixture, never screen data.
    let rows =
      CGWindowListCopyWindowInfo(
        [.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]]
    let hit = rows?.first {
      ($0[kCGWindowNumber as String] as? NSNumber)?.uint32Value == target.window.windowID
    }
    let owner = (hit?[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value == target.pid
    let title = hit?[kCGWindowName as String] as? String
    let visible = hit?[kCGWindowIsOnscreen as String] as? Bool == true
    let rect = (hit?[kCGWindowBounds as String] as? NSDictionary).flatMap {
      CGRect(dictionaryRepresentation: $0 as CFDictionary)
    }
    print(
      "Mac window | owner \(owner) | named \(title != nil) | title match \(title == target.title) | visible \(visible) | bounds \(rect?.integral == target.bounds)"
    )
    try target.current()
    let ax = AXUIElementCreateApplication(target.pid)
    let roots = try Inspection.attribute(ax, "AXWindows", [AXUIElement].self) ?? []
    for w in roots.prefix(3) {
      let axTitle = try Inspection.attribute(w, "AXTitle", String.self) == target.title
      let axBounds = try Inspection.shape(w) == target.bounds
      print("Mac check | AX title match \(axTitle) | bounds match \(axBounds)")
    }
    let first = try inspection.inspect()
    print("Mac check | inspected TextEdit | front \(first.focused) | fields \(first.fields.count)")
    guard let field = first.fields.first(where: { $0.role == "text" && $0.focused }),
      field.content == "Field notes", field.selection == nil
    else { throw FlowError.lost }

    func selectWindow() {
      studio.choices = [target]
      studio.selected = target.id
    }
    print("Mac check | testing read-only connection")
    selectWindow()
    studio.connect()
    try await until { studio.ready && studio.teaching }
    print("Mac check | teaching connected")
    var shown = false
    studio.onCue = { _ in shown = true }
    studio.editDraft("Show me " + field.name)
    studio.typeCommand()
    try await until { shown }
    XCTAssertEqual(try Data(contentsOf: file), original)
    XCTAssertEqual(
      try inspection.inspect().fields.first(where: { $0.ref == field.ref })?.content, field.content)
    studio.disconnect()
    print("Mac check | teaching left the file and live text unchanged")

    selectWindow()
    studio.plainText = true
    studio.connect()
    try await until { studio.ready && !studio.teaching }
    print("Mac check | plain text connected")
    defer {
      report(studio)
      if let reading = try? inspection.inspect().fields.first(where: { $0.ref == field.ref }) {
        print(
          "Mac check | text unchanged \(reading.content == field.content) | at end \(reading.caret == reading.content?.count)"
        )
      }
    }
    do {
      try target.requireVisible(field.rect, ink: nil)
      print("Mac check | text area fully visible")
    } catch {
      print("Mac check | text area visibility could not be established")
    }
    if field.caret != "Field notes".count {
      studio.editDraft("Go to end")
      studio.typeCommand()
      try await until { studio.detail == "Caret at the end" }
    }
    print("Mac check | caret at end")
    studio.editDraft("type \" — Jo, Inez, and Jules.\"")
    studio.typeCommand()
    try await until { studio.detail == "Inserted the exact text" }
    let expected = "Field notes — Jo, Inez, and Jules."
    XCTAssertEqual(
      try inspection.inspect().fields.first(where: { $0.ref == field.ref })?.content, expected)
    // Drive the takeover callback, never claim a physical device event.
    studio.intervene("takeover", ns: DispatchTime.now().uptimeNanoseconds)
    try await until { studio.detail.contains("Resume explicitly") }
    XCTAssertEqual(studio.phase, .paused)
    studio.resume()
    try await until { studio.phase == .ready }
    studio.disconnect()
    XCTAssertFalse(studio.microphone)
    XCTAssertTrue(studio.sharingScope.isEmpty)
    XCTAssertEqual(studio.phase, .disconnected)
    XCTAssertEqual(
      try inspection.inspect().fields.first(where: { $0.ref == field.ref })?.content, expected)
    print("Mac check | one verified insertion, takeover callback, explicit resume, disconnect")
  }
}

extension FirstRunTests {
  @MainActor func testProfileAndAddressChangesForgetTheTypedKey() {
    let studio = Studio()
    studio.profile = "compatible"
    studio.setup.model = "test"
    studio.setup.endpoint = "https://first.example.invalid/v1/chat/completions"
    studio.providerKey = "example-only"
    XCTAssertNil(studio.setupProblem)
    studio.setup.endpoint = "https://other.example.invalid/v1/chat/completions"
    XCTAssertTrue(studio.providerKey.isEmpty)
    studio.providerKey = "example-only"
    studio.profile = "offline"
    XCTAssertTrue(studio.providerKey.isEmpty)
    XCTAssertTrue(studio.setup.model.isEmpty)
    XCTAssertFalse(studio.setup.images)
    XCTAssertFalse(studio.canStart)
    XCTAssertEqual(studio.phase, .disconnected)
  }
}
