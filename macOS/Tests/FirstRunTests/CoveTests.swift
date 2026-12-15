import AppKit
import ApplicationServices
import BarCore
import PictureKit
import XCTest

@testable import Aftertouch
@testable import Cove

extension FirstRunTests {
  func testCoveExportIsANewImage() throws {
    let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent()
      .appendingPathComponent("Art/Point-Reyes.png")
    let sample = try Photo(url: file)
    XCTAssertEqual(sample.original.extent.size, CGSize(width: 960, height: 600))
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
    defer { try? FileManager.default.removeItem(at: folder) }
    let output = folder.appendingPathComponent("Cove.png")
    let grade = Grade(saturation: 10, exposure: -1, warmth: 5)
    try sample.export(grade, to: output)
    let bytes = try Data(contentsOf: output)
    let reopened = try Photo(url: output)
    XCTAssertEqual(reopened.original.extent, sample.original.extent)
    XCTAssertThrowsError(try sample.export(Grade(), to: output))
    XCTAssertTrue(try Data(contentsOf: output) == bytes)
    let preview = try reopened.render(Grade())
    let original = try sample.render(Grade())
    let source = try XCTUnwrap(original.dataProvider?.data) as Data
    let edited = try XCTUnwrap(preview.dataProvider?.data) as Data
    XCTAssertFalse(source == edited)
  }

  @MainActor func testFastChangesAndOriginalComparisonKeepTheLatestPreview() async throws {
    _ = NSApplication.shared
    let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent()
      .appendingPathComponent("Art/Point-Reyes.png")
    let sample = try Photo(url: file)
    let canvas = try Canvas(sample, sample: true)
    defer { canvas.close() }
    let content = try XCTUnwrap(canvas.window?.contentView)
    var nodes = [content]
    var views = [NSView]()
    while let view = nodes.popLast() {
      views.append(view)
      nodes.append(contentsOf: view.subviews)
    }
    let sliders = views.compactMap { $0 as? NSSlider }
    let controls = views.compactMap { $0 as? NSButton }
    let slider = try XCTUnwrap(sliders.first { $0.tag == 0 })
    let compare = try XCTUnwrap(controls.first { $0.title == "Show original" })
    let export = try XCTUnwrap(controls.first { $0.title == "Export PNG…" })
    let preview = try XCTUnwrap(views.compactMap { $0 as? NSImageView }.first)
    let original = try XCTUnwrap(preview.image)
    for value in [1, 7, -5, 8, 9, 31] {
      slider.integerValue = value
      XCTAssertTrue(slider.sendAction(slider.action, to: slider.target))
      XCTAssertFalse(export.isEnabled)
    }
    try await until { export.isEnabled }
    XCTAssertEqual(slider.integerValue, 31)
    let edited = try XCTUnwrap(preview.image?.tiffRepresentation)
    let expected = NSImage(cgImage: try sample.render(Grade(saturation: 31)), size: .zero)
    XCTAssertTrue(edited == expected.tiffRepresentation)
    XCTAssertFalse(edited == original.tiffRepresentation)
    // Show the original while an edit is rendering. No stuck results
    // may overwrite the comparison, and no export is possible during it.
    canvas.back()
    compare.performClick(nil)
    XCTAssertTrue(preview.image === original)
    XCTAssertFalse(export.isEnabled)
    XCTAssertTrue(sliders.allSatisfy { !$0.isEnabled })
    XCTAssertEqual(slider.integerValue, 9)
    compare.performClick(nil)
    try await until { export.isEnabled }
    XCTAssertTrue(sliders.allSatisfy { $0.isEnabled })
    let undone = NSImage(cgImage: try sample.render(Grade(saturation: 9)), size: .zero)
    XCTAssertTrue(preview.image?.tiffRepresentation == undone.tiffRepresentation)
    canvas.forward()
    try await until { export.isEnabled }
    XCTAssertTrue(preview.image?.tiffRepresentation == edited)
    canvas.resetAll()
    XCTAssertTrue(preview.image === original)
  }

  @MainActor func testDisposableCove() async throws {
    let env = ProcessInfo.processInfo.environment
    guard env["GITHUB_ACTIONS"] == "true", env["RUNNER_ENVIRONMENT"] == "github-hosted",
      env["RUNNER_OS"] == "macOS", env["TANDEM_TEXTEDIT_CHECK"] == "1",
      let app = env["TANDEM_COVE_APP"], let runtime = env["AFTERTOUCH_PYTHON"]
    else { throw XCTSkip("Reserved for a disposable hosted Mac") }
    _ = NSApplication.shared
    let studio = Studio(runtime: runtime)
    defer { studio.quit() }
    guard studio.screenAccess && studio.readAccess else {
      XCTAssertFalse(studio.canStart)
      throw XCTSkip("No existing grants. Did not ask for access.")
    }
    let config = NSWorkspace.OpenConfiguration()
    config.createsNewApplicationInstance = true
    config.addsToRecentItems = false
    config.promptsUserIfNeeded = false
    let bundle = "org.tandem.computeruse.cove"
    let before = NSRunningApplication.runningApplications(withBundleIdentifier: bundle)
    let editor = try await NSWorkspace.shared.openApplication(
      at: URL(fileURLWithPath: app), configuration: config)
    guard editor.bundleIdentifier == bundle,
      !before.contains(where: { $0.processIdentifier == editor.processIdentifier })
    else { throw FlowError.refused }
    defer { if !editor.isTerminated { editor.terminate() } }
    try await until { editor.isFinishedLaunching && editor.isActive }
    print("Mac check | opened bundled Cove with the disposable illustration")
    var target: Choice?
    for _ in 0..<24 {
      let rows = try await Choice.list().filter {
        $0.bundle == bundle && $0.pid == editor.processIdentifier
          && $0.title == "Point Reyes — Cove"
      }
      if rows.count == 1, let row = rows.first, let previous = target,
        previous.id == row.id, previous.bounds == row.bounds
      {
        target = row
        break
      }
      target = rows.count == 1 ? rows.first : nil
      try await Task.sleep(for: .milliseconds(250))
    }
    let choice = try XCTUnwrap(target)
    let inspector = Inspection(choice: choice, allowText: false)
    func sliders() throws -> [String: Double] {
      let fields = try inspector.inspect().fields.filter { $0.role == "slider" }
      var readings: [String: Double] = [:]
      for item in fields {
        guard readings[item.name] == nil, let value = item.value else { throw FlowError.invalid }
        readings[item.name] = value
      }
      return readings
    }
    let initial = try sliders()
    guard initial == ["Warmth": 0, "Exposure": 0, "Saturation": 0] else {
      print("Mac check | unexpected slider set | count \(initial.count)")
      throw FlowError.lost
    }
    print("Mac check | found three named sliders, before any window image")
    let beforeCapture = try inspector.inspect()
    let comparison = try XCTUnwrap(beforeCapture.fields.first { $0.name == "Show original" })
    XCTAssertEqual(comparison.role, "button")
    XCTAssertEqual(comparison.checked, false)
    let startup = try XCTUnwrap(beforeCapture.fields.first { $0.name == "Warmth" })
    let primary = try XCTUnwrap(NSScreen.screens.first)
    let r = startup.rect
    let cover = NSPanel(
      contentRect: NSRect(
        x: CGFloat(r[0] + r[2] / 2), y: primary.frame.maxY - CGFloat(r[1] + r[3]), width: 24,
        height: 24),
      styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
    cover.level = .floating
    cover.isOpaque = true
    cover.backgroundColor = .black
    cover.orderFrontRegardless()
    defer { cover.orderOut(nil) }
    try await Task.sleep(for: .milliseconds(200))
    XCTAssertThrowsError(
      try choice.requireVisible(
        startup.rect, ink: nil, dock: choice.dockSurface, bound: beforeCapture.window)
    ) {
      guard case FlowError.covered = $0 else { return XCTFail("Expected a visibility refusal.") }
    }
    cover.orderOut(nil)
    try await Task.sleep(for: .milliseconds(200))
    print("Mac check | refused control under a real overlapping panel")
    try choice.requireVisible(
      startup.rect, ink: nil, dock: choice.dockSurface, bound: beforeCapture.window)
    let panels = Panels(studio)
    defer {
      panels.clear()
      panels.window.orderOut(nil)
    }
    panels.show(focus: false)
    defer { report(studio) }
    studio.choices = [choice]
    studio.selected = choice.id
    try await Task.sleep(for: .milliseconds(200))
    studio.sliders = true
    XCTAssertTrue(studio.canStart)
    XCTAssertTrue(studio.sliders)
    print("Mac check | Cove selected with a visible bar")
    studio.connect()
    try await until { studio.ready && !studio.teaching }
    print("Mac check | connected Cove with only slider permission")
    defer {
      print(
        "Mac check | Cove bar visible \(panels.window.isVisible) | height \(Int(panels.window.frame.height))"
      )
    }
    try await until { panels.window.isVisible && panels.window.frame.height > 205 }
    let teachingHeight = panels.window.frame.height
    let prior = studio.remaining
    studio.tour()
    var visited = Set<String>()
    for number in 1...3 {
      try await until { studio.guide?.number == number && studio.phase == .ready }
      let card = try XCTUnwrap(studio.guide)
      XCTAssertTrue(card.tour && card.token.isEmpty && card.edit.isEmpty)
      XCTAssertFalse(card.applied || card.fromModel)
      XCTAssertTrue(card.advice.contains(card.goal))
      visited.insert(card.goal)
      XCTAssertTrue(try sliders() == initial)
      XCTAssertEqual(prior, studio.remaining)
      if number < 3 { studio.advanceGuide("next step") }
    }
    XCTAssertEqual(visited, Set(initial.keys))
    studio.advanceGuide("end guide")
    try await until { studio.detail == "Guide closed." }
    print("Mac check | visible Cove tour read three controls with no changes or model requests")
    func ask(_ command: String) {
      studio.editDraft(command)
      studio.typeCommand()
    }
    ask("Help me improve this picture")
    try await until { studio.guide?.question == true && studio.phase == .ready }
    XCTAssertTrue(studio.answerMode)
    XCTAssertEqual(studio.guide?.token, "")
    let atQuestion = studio.remaining
    studio.editDraft("raise exposure by one")
    XCTAssertTrue(studio.answerMode)
    XCTAssertTrue(try sliders() == initial)
    XCTAssertEqual(studio.remaining, atQuestion)
    studio.typeCommand()
    try await until { studio.guide?.edit == "Exposure  0 → 1" && studio.phase == .ready }
    XCTAssertFalse(studio.answerMode)
    XCTAssertTrue(try sliders() == initial)
    studio.advanceGuide("end guide")
    try await until { studio.detail == "Guide closed." }
    print("Mac check | answered a question and declined a suggested edit")
    ask("Help me make it warmer then bring out the colors")
    try await until { studio.guide != nil && studio.phase == .ready }
    let first = try XCTUnwrap(studio.guide)
    XCTAssertEqual(first.edit, "Warmth  0 → 1")
    XCTAssertTrue(try sliders() == initial)
    print("Mac check | guide displayed without changing the editor")
    try await Task.sleep(for: .milliseconds(300))
    XCTAssertTrue(editor.isActive)
    XCTAssertGreaterThan(panels.window.frame.height, teachingHeight + 70)
    print("Mac check | guide resized a visible panel")
    studio.applyStep(first)
    print("Mac check | first step submitted \(studio.guide == nil)")
    try await until { studio.guide?.applied == true }
    XCTAssertTrue(try sliders() == ["Warmth": 1, "Exposure": 0, "Saturation": 0])
    studio.advanceGuide("next step")
    try await until { studio.guide?.number == 2 && studio.phase == .ready }
    let second = try XCTUnwrap(studio.guide)
    XCTAssertEqual(second.edit, "Saturation  0 → 1")
    try await Task.sleep(for: .milliseconds(300))
    XCTAssertTrue(editor.isActive)
    studio.applyStep(second)
    try await until { studio.guide?.applied == true }
    let both = try sliders()
    XCTAssertTrue(both == ["Warmth": 1, "Exposure": 0, "Saturation": 1])
    print("Mac check | two independently approved slider edits verified")
    ask("raise exposure by one")
    try await until { studio.detail.contains("Exposure 0") }
    XCTAssertEqual(try sliders()["Exposure"], 1)
    ask("restore exposure")
    try await until { studio.detail.contains("back to") }
    XCTAssertTrue(try sliders() == both)
    print("Mac check | selective exposure restore preserved both edits")
    studio.handoff()
    try await until { studio.phase == .teaching }
    ask("How do I make it warmer then bring out the colors?")
    try await until { studio.phase == .teaching && studio.guide?.number == 1 }
    XCTAssertEqual(studio.guide?.reading, "")
    XCTAssertEqual(studio.guide?.edit, "")
    let requestsLeft = studio.remaining
    #if DEBUG
      XCTAssertFalse(studio.armed)
      let submitted = studio.serial
    #endif
    // A separate test participant adjusts the owned, disposable example.
    // It does not use Tandem's dispatch path or inject global input.
    let scene = try inspector.inspect()
    let warmth = try XCTUnwrap(scene.fields.first { $0.name == "Warmth" && $0.role == "slider" })
    guard scene.focused, editor.isActive, choice.pid == editor.processIdentifier, warmth.value == 1,
      let node = scene.elements[warmth.ref]
    else { throw FlowError.lost }
    #if DEBUG
      let ink = studio.cueWindow
    #else
      let ink: UInt32? = nil
    #endif
    try choice.requireVisible(warmth.rect, ink: ink, dock: choice.dockSurface, bound: scene.window)
    guard AXUIElementSetAttributeValue(node, "AXValue" as CFString, NSNumber(value: 3)) == .success
    else { throw FlowError.unavailable }
    try await until { studio.guide?.reading.contains("from 1 to 3") == true }
    XCTAssertEqual(studio.guide?.number, 1)
    XCTAssertEqual(studio.guide?.token, "")
    XCTAssertEqual(studio.guide?.applied, false)
    XCTAssertEqual(requestsLeft, studio.remaining)
    XCTAssertTrue(try sliders() == ["Warmth": 3, "Exposure": 0, "Saturation": 1])
    #if DEBUG
      XCTAssertFalse(studio.armed)
      XCTAssertEqual(studio.serial, submitted)
    #endif
    studio.advanceGuide("next step")
    try await until { studio.phase == .teaching && studio.guide?.number == 2 }
    XCTAssertEqual(studio.guide?.reading, "")
    XCTAssertEqual(studio.guide?.edit, "")
    studio.disconnect()
    XCTAssertTrue(studio.sharingScope.isEmpty)
    print("Mac check | teaching reported an outside slider change and waited for Next step")
    // Let this disposable process finish closing before the next test
    // launches TextEdit. Its focus transition belongs to this test.
    editor.terminate()
    try await until { editor.isTerminated }
  }
}
