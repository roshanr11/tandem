import AppKit
import BarCore
import XCTest

@testable import Aftertouch

extension FirstRunTests {
  /// The app must launch to its disconnected panel without a permission prompt.
  /// Use only a fresh process and public practice data on a disposable Mac.
  @MainActor func testBundledAppOpensWithoutASelectedWindow() async throws {
    let env = ProcessInfo.processInfo.environment
    guard env["GITHUB_ACTIONS"] == "true", env["RUNNER_ENVIRONMENT"] == "github-hosted",
      env["RUNNER_OS"] == "macOS", env["TANDEM_TEXTEDIT_CHECK"] == "1",
      let app = env["TANDEM_HOST_APP"]
    else { throw XCTSkip("Reserved for a disposable hosted Mac") }
    _ = NSApplication.shared
    let path = URL(fileURLWithPath: app, isDirectory: true)
    let bundle = try XCTUnwrap(Bundle(url: path))
    let id = "org.tandem.computeruse"
    guard bundle.bundleIdentifier == id,
      bundle.bundleURL.standardizedFileURL.path == path.standardizedFileURL.path
    else { throw FlowError.refused }
    let prior = NSRunningApplication.runningApplications(withBundleIdentifier: id)
    let config = NSWorkspace.OpenConfiguration()
    config.createsNewApplicationInstance = true
    config.addsToRecentItems = false
    config.promptsUserIfNeeded = false
    let launched = try await NSWorkspace.shared.openApplication(at: path, configuration: config)
    guard launched.bundleIdentifier == id,
      launched.bundleURL?.resolvingSymlinksInPath().path == path.resolvingSymlinksInPath().path,
      !prior.contains(where: { $0.processIdentifier == launched.processIdentifier })
    else { throw FlowError.refused }
    defer { if !launched.isTerminated { launched.terminate() } }
    var matchedOwner = false
    defer {
      print(
        "Mac check | finished launching \(launched.isFinishedLaunching) | process ended \(launched.isTerminated) | owned a visible window \(matchedOwner)"
      )
    }
    try await until {
      guard launched.isFinishedLaunching, !launched.isTerminated,
        let rows = CGWindowListCopyWindowInfo(
          [.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID
        ) as? [[String: Any]]
      else { return false }
      return rows.contains { row in
        guard
          (row[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value == launched.processIdentifier,
          let bounds = row[kCGWindowBounds as String] as? NSDictionary,
          let frame = CGRect(dictionaryRepresentation: bounds as CFDictionary)
        else { return false }
        matchedOwner = true
        return frame.width >= 550 && frame.height >= 230
      }
    }
    print("Mac check | bundled Tandem launched with a visible control bar")
    try await checkReleaseFlow(launched, app: path)
    XCTAssertTrue(launched.terminate())
    try await until { launched.isTerminated }
  }

  #if DEBUG
    @MainActor func testStopRemainsOutsideScrollingContentOnShortScreens() async throws {
      let env = ProcessInfo.processInfo.environment
      guard env["GITHUB_ACTIONS"] == "true", env["RUNNER_ENVIRONMENT"] == "github-hosted",
        env["TANDEM_UI_CHECK"] == "1"
      else { throw XCTSkip("Disposable Mac only") }
      _ = NSApplication.shared
      let studio = Studio(runtime: nil)
      let previous = (studio.large, studio.showRest)
      let panel = Panels(studio, heightLimit: 310)
      defer {
        panel.window.orderOut(nil)
        (studio.large, studio.showRest) = previous
        studio.quit()
      }
      studio.large = true
      studio.phase = .paused
      studio.showRest = true
      studio.transcript = "Help me make it warmer, then bring out the colors."
      studio.voiceNotice = "The microphone is off. Use the text box."
      studio.detail = "Control paused. Resume when ready."
      panel.show(focus: false)
      for top in [false, true] {
        studio.dockTop = top
        try await until {
          guard let stop = studio.stopMarker, let visible = studio.viewport,
            stop.window === panel.window, visible.window === panel.window,
            let content = panel.window.contentView
          else { return false }
          let button = stop.convert(stop.bounds, to: content)
          let middle = visible.convert(visible.bounds, to: content)
          let height = panel.window.frame.height
          guard (300...311).contains(height), button.height >= 30, button.width >= 50,
            content.bounds.contains(button), content.bounds.contains(middle),
            middle.height > 90, button.intersection(middle).isEmpty
          else { return false }
          let screen = stop.convert(stop.bounds, to: nil)
          return top ? screen.midY > height / 2 : screen.midY < height / 2
        }
      }
      print("Mac check | stop visible on both edges at 310 points with large type")
    }
  #endif

  @MainActor func testLocalSampleWithNoWindowAndNoPermissions() async throws {
    guard let runtime = ProcessInfo.processInfo.environment["AFTERTOUCH_PYTHON"] else {
      throw XCTSkip("Point AFTERTOUCH_PYTHON at the installed runtime interpreter")
    }
    let studio = Studio(runtime: runtime)
    defer { studio.quit() }
    studio.screenAccess = false
    studio.readAccess = false
    studio.showingOptions = true
    studio.testModel()
    XCTAssertTrue(studio.checkingModel)
    XCTAssertTrue(studio.sharingScope.isEmpty)
    try await until { !studio.checkingModel }
    XCTAssertTrue(studio.sampleResult?.hasPrefix("Found Saturation") == true)
    XCTAssertFalse(studio.microphone)
    XCTAssertEqual(studio.phase, .disconnected)
    studio.testModel()
    studio.profile = "compatible"
    studio.setup.model = "my-choice"
    try await Task.sleep(for: .milliseconds(300))
    XCTAssertEqual(studio.setup.model, "my-choice")
    XCTAssertNotNil(studio.modelSource)
    studio.setup.endpoint = "https://other.invalid/v1/chat/completions"
    XCTAssertNil(studio.modelSource)
    studio.listModels()
    XCTAssertNil(studio.models.pending)
    XCTAssertNil(studio.models.result)
    XCTAssertEqual(studio.setup.model, "my-choice")
    XCTAssertNil(studio.sampleResult)
    XCTAssertFalse(studio.checkingModel)
    XCTAssertTrue(studio.sharingScope.isEmpty)
  }

  @MainActor func testNewSelectionRevokesOnlyThePreviousGrants() {
    let studio = Studio(runtime: nil)
    defer { studio.quit() }
    studio.selected = "a"
    studio.secondary = "b"
    studio.sliders = true
    studio.plainText = true
    studio.selected = "a"
    XCTAssertTrue(studio.sliders && studio.plainText)
    studio.selected = "b"
    XCTAssertTrue(studio.secondary.isEmpty)
    XCTAssertFalse(studio.sliders || studio.plainText)
    studio.sliders = true
    studio.plainText = true
    studio.secondary = "c"
    XCTAssertFalse(studio.sliders || studio.plainText)
    studio.sliders = true
    studio.secondary = "c"
    XCTAssertTrue(studio.sliders)
    studio.secondary = ""
    XCTAssertFalse(studio.sliders)
    studio.secondary = "c"
    studio.plainText = true
    studio.selected = "d"
    XCTAssertTrue(studio.secondary.isEmpty)
    XCTAssertFalse(studio.sliders || studio.plainText)
  }

  @MainActor func testNoPermissionStateReplacesWindowSelection() {
    let studio = Studio(runtime: nil)
    defer { studio.quit() }
    for screen in [false, true] {
      for accessibility in [false, true] {
        studio.screenAccess = screen
        studio.readAccess = accessibility
        XCTAssertFalse(studio.canStart, "No permission state can replace window selection.")
        XCTAssertTrue(studio.sharingScope.isEmpty)
        XCTAssertFalse(studio.microphone)
      }
    }
  }
}
