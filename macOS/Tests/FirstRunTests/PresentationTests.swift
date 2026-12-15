import AppKit
import ApplicationServices
import BarCore
import SwiftUI
import XCTest

@testable import Aftertouch

/// Render just our SwiftUI hierarchy, offscreen. No capture APIs, permission
/// prompts, real documents, live profile keys, connected runtime or recordings.
final class PresentationTests: XCTestCase {
  @MainActor private func render(
    _ studio: Studio, as name: String, to folder: URL, access: VoiceReadiness? = nil
  ) throws {
    let art = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent(
        "Art/Point-Reyes.png")
    let sample = try XCTUnwrap(NSImage(contentsOf: art))
    let host = NSHostingView(
      rootView: Bar(studio: studio, sample: sample, previewAccess: access).environment(
        \.displayScale, 2))
    let size = host.fittingSize
    XCTAssertEqual(size.width, studio.large ? 680 : 582, accuracy: 1)
    XCTAssertTrue((130...730).contains(size.height), "Keep essential controls on a laptop screen.")
    let frame = CGRect(origin: .zero, size: size)
    let window = NSWindow(
      contentRect: frame, styleMask: .borderless, backing: .buffered, defer: false)
    window.isReleasedWhenClosed = false
    window.isOpaque = false
    window.backgroundColor = .clear
    window.appearance = NSAppearance(named: .darkAqua)
    window.contentView = host
    defer { window.close() }
    host.frame = frame
    host.layoutSubtreeIfNeeded()
    host.display()
    // The virtual display can be 1×. Rasterize the text sublayers at
    // the same scale as the destination before caching our own view.
    func prepare(_ layer: CALayer) {
      layer.contentsScale = 2
      layer.setNeedsDisplay()
      for child in layer.sublayers ?? [] { prepare(child) }
      layer.displayIfNeeded()
    }
    if let root = host.layer { prepare(root) }
    let image = try XCTUnwrap(
      NSBitmapImageRep(
        bitmapDataPlanes: nil, pixelsWide: Int(size.width.rounded(.up)) * 2,
        pixelsHigh: Int(size.height.rounded(.up)) * 2, bitsPerSample: 8, samplesPerPixel: 4,
        hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0
      ))
    image.size = size
    host.cacheDisplay(in: host.bounds, to: image)
    let bytes = try XCTUnwrap(image.representation(using: .png, properties: [:]))
    XCTAssertGreaterThan(bytes.count, 4_000)
    try bytes.write(to: folder.appendingPathComponent(name + ".png"))
    #if arch(arm64)
      if ["first-run", "practice"].contains(name) {
        // Keep the native host checks above on both architectures. ImageRenderer
        // needs Metal and cannot draw the invisible AppKit window drag target.
        let view = Bar(studio: studio, sample: sample, previewAccess: access, draggable: false)
        let renderer = ImageRenderer(content: view.environment(\.displayScale, 2))
        renderer.scale = 2
        renderer.proposedSize = ProposedViewSize(size)
        if let image = renderer.cgImage,
          let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])
        {
          try png.write(to: folder.appendingPathComponent(name + "-swiftui.png"))
        }
      }
    #endif
  }

  func testFailedAccessibilityWritesKeepOnlyAnOperationAndStatus() throws {
    typealias Failure = Inspection.WriteFailure
    for operation in [Failure.Operation.insertion, .caret, .slider, .focus] {
      XCTAssertNoThrow(try Failure.check(.success, operation))
      for result in [AXError.cannotComplete, .invalidUIElement, .failure] {
        XCTAssertThrowsError(try Failure.check(result, operation)) { error in
          let failure = error as? Failure
          XCTAssertEqual(failure?.operation, operation)
          XCTAssertEqual(failure?.status, result.rawValue)
          XCTAssertFalse(operation.notice.isEmpty)
        }
      }
    }
  }

  @MainActor func testExampleStates() throws {
    let env = ProcessInfo.processInfo.environment
    guard env["GITHUB_ACTIONS"] == "true", env["RUNNER_ENVIRONMENT"] == "github-hosted",
      env["TANDEM_UI_CHECK"] == "1", let root = env["RUNNER_TEMP"]
    else {
      throw XCTSkip("Render the public examples only on the disposable runner")
    }
    _ = NSApplication.shared
    let folder = URL(fileURLWithPath: root).appendingPathComponent("tandem-ui")
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    let studio = Studio(runtime: nil)
    defer { studio.quit() }
    studio.screenAccess = false
    studio.readAccess = false
    try render(studio, as: "first-run", to: folder)
    studio.large = true
    try render(studio, as: "first-run-large", to: folder)
    studio.large = false
    studio.showingOptions = true
    try render(studio, as: "local-model", to: folder)
    studio.showingOptions = false
    studio.beginPractice()
    try render(
      studio, as: "practice", to: folder,
      access: VoiceReadiness(speech: .firstUse, microphone: .firstUse))
    studio.large = true
    try render(
      studio, as: "voice-denied", to: folder,
      access: VoiceReadiness(speech: .allowed, microphone: .denied))
    studio.large = false
    studio.endPractice()

    var announced = ""
    studio.onAnnounce = { announced = $0 }
    studio.transcript = "Placeholder"
    studio.disconnect(after: .insertion)
    XCTAssertTrue(studio.transcript.isEmpty && studio.sharingScope.isEmpty)
    XCTAssertEqual(studio.unconfirmed, .insertion)
    XCTAssertTrue(announced.contains("Some text may have appeared."))
    XCTAssertFalse(announced.contains("Placeholder"))
    try render(studio, as: "interrupted-text", to: folder)
    studio.disconnect()
    XCTAssertNil(studio.unconfirmed)
    studio.onAnnounce = nil

    studio.phase = .teaching
    studio.seconds = 846
    studio.remaining = 38
    studio.activeScope = "TextEdit · Field notes"
    studio.transcript = "Show me Document"
    studio.detail = "Highlighted. You can do it, or ask me."
    try render(studio, as: "teaching", to: folder)

    studio.phase = .ready
    studio.teaching = false
    studio.availableControl = true
    studio.activeScope = "Cove · Point Reyes"
    studio.transcript = "Show me around"
    studio.detail = "Choose Next control to look around."
    studio.guide = try XCTUnwrap(
      GuideStep([
        "number": 1, "total": 4, "active": true, "tour": true,
        "advice":
          "“Saturation” is a slider at 0. Higher makes colors richer. Lower brings them closer to gray.",
        "from_model": false, "applied": false, "goal": "Saturation", "edit": "", "token": "",
      ]))
    try render(studio, as: "tour", to: folder)
    studio.transcript = "Help me improve this picture"
    studio.detail = "Answer the guide or choose End guide. Replies never approve an edit."
    studio.guide = try XCTUnwrap(
      GuideStep([
        "number": 1, "total": 0, "active": true, "question": true,
        "advice": "Which control should I show you? I can see Saturation, Exposure, Warmth.",
        "from_model": true, "applied": false, "goal": "Improve this picture", "edit": "",
        "token": "",
      ]))
    try render(studio, as: "question", to: folder)
    studio.transcript = "Help me make it warmer then bring out the colors"
    studio.detail = "Suggestion ready. You decide what happens next."
    studio.guide = try XCTUnwrap(
      GuideStep([
        "number": 1, "total": 2, "active": true,
        "advice": "Move “Warmth” up a little and check the result.",
        "from_model": false, "applied": false, "goal": "Make it warmer",
        "edit": "Warmth  0 → 1", "token": String(repeating: "0", count: 32),
      ]))
    try render(studio, as: "guide", to: folder)
    studio.dockTop = true
    try render(studio, as: "upper-guide", to: folder)
    studio.large = true
    studio.showRest = true
    try render(studio, as: "guide-large", to: folder)
    studio.showRest = false
    studio.large = false
    studio.dockTop = false
    studio.guide = nil
    studio.phase = .paused
    studio.detail = "You have control. Resume when ready."
    try render(studio, as: "paused", to: folder)
    studio.large = true
    studio.contrast = true
    try render(studio, as: "high-contrast", to: folder)
  }
}
