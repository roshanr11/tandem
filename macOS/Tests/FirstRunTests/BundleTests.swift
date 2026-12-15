import AppKit
import BarCore
import XCTest

@testable import Aftertouch

extension FirstRunTests {
  /// The app must launch to its disconnected panel without a permission prompt.
  /// Inspect only ownership, dimensions and visibility of our fresh process.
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
    XCTAssertTrue(launched.terminate())
    try await until { launched.isTerminated }
  }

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
    try await Task.sleep(for: .milliseconds(300))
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
    XCTAssertTrue(studio.sliders)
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
