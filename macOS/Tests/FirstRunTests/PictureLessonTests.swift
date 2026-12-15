import AppKit
import ApplicationServices
import PictureKit
import XCTest

@testable import Aftertouch
@testable import BarCore

extension FirstRunTests {
  @MainActor func testDelayedPreparationAfterCancelIsInert() async throws {
    let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent(
        "Art/Point-Reyes.png")
    for disconnect in [false, true] {
      let late = try await PictureLesson(url: file)
      let studio = Studio(runtime: "/unused")
      defer { studio.quit() }
      var proceed: CheckedContinuation<Void, Never>?
      var finished = false
      studio.preparePicture {
        await withCheckedContinuation { proceed = $0 }
        finished = true
        return late
      }
      try await until { proceed != nil }
      XCTAssertTrue(studio.openingExample && studio.loadingPicture)
      XCTAssertNil(studio.lesson)
      XCTAssertFalse(studio.ready || studio.connecting || studio.microphone)
      studio.preparePicture {
        XCTFail("Duplicate preparation")
        return late
      }
      if disconnect { studio.disconnect() } else { studio.stop() }
      proceed?.resume()
      try await until { finished }
      XCTAssertNil(studio.lesson)
      XCTAssertTrue(studio.sharingScope.isEmpty)
      XCTAssertFalse(studio.ready || studio.connecting || studio.microphone)
      XCTAssertFalse(studio.openingExample || studio.loadingPicture)
      late.move(.warmth, to: 1)
      XCTAssertEqual(late.revision, 0)
    }
  }

  #if DEBUG
    /// Hold the renderer, without also holding a live, expiring consent token.
    /// The end-to-end test below uses the unmodified renderer and real approvals.
    @MainActor func testDelayedComparisonNeverChangesPictureOrSurvivesStop() async throws {
      let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent(
          "Art/Point-Reyes.png")
      for stop in [false, true] {
        let lesson = try await PictureLesson(url: file)
        let gate = Interlock()
        try lesson.open()
        defer { lesson.close() }
        try gate.connect(windows: ["0"], authority: .slider)
        gate.runtimeEpoch(1, blocked: false)
        gate.arm(true)
        gate.runtimeEpoch(2, blocked: false)
        XCTAssertTrue(gate.active)
        let capture = try Capture(["fence": gate.fence, "seq": 1, "window": "0", "after": 0])
        _ = try lesson.snapshot(capture, gate: gate)
        let proposal = try XCTUnwrap(
          PictureProposal(
            ["frame": 1, "name": "Saturation", "before": 0, "after": 1],
            edit: "Saturation  0 → 1"))
        let initial = lesson.image
        var proceed: CheckedContinuation<Void, Never>?
        var returned = false
        defer { proceed?.resume() }
        lesson.beforeComparison = {
          await withCheckedContinuation { proceed = $0 }
          returned = true
        }
        lesson.prepareComparison(proposal, gate: gate)
        try await until { proceed != nil && lesson.previewMessage == "Preparing preview…" }
        XCTAssertNil(lesson.comparison)
        XCTAssertFalse(lesson.showingPreview)
        XCTAssertTrue(lesson.displayed === initial)
        XCTAssertEqual(lesson.revision, 0)
        if stop { gate.invalidate(pause: true) }
        proceed?.resume()
        proceed = nil
        try await until { returned && lesson.previewMessage == nil }
        XCTAssertEqual(lesson.comparison?.proposal, stop ? nil : proposal)
        XCTAssertTrue(lesson.displayed === initial)
        XCTAssertEqual(lesson.grade, Grade())
        XCTAssertEqual(lesson.revision, 0)
      }
      print("Mac check | delayed preview left original intact, stop rejected a late render")
    }
  #endif

  @MainActor func testInterruptionBeforeWelcomeEndsTheAttempt() async throws {
    let env = ProcessInfo.processInfo.environment
    guard env["GITHUB_ACTIONS"] == "true", env["RUNNER_ENVIRONMENT"] == "github-hosted",
      env["RUNNER_OS"] == "macOS", env["TANDEM_UI_CHECK"] == "1",
      let runtime = env["AFTERTOUCH_PYTHON"]
    else { throw XCTSkip("Use a disposable Mac with a window server.") }
    _ = NSApplication.shared
    let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent(
        "Art/Point-Reyes.png")
    let studio = Studio(runtime: runtime)
    defer { studio.disconnect() }
    for takeover in [false, true] {
      let lesson = try await PictureLesson(url: file)
      studio.startPicture(lesson)
      XCTAssertTrue(studio.connecting)
      // No suspension on the main actor between launch and intervention.
      // The child has no opportunity to process a user grant.
      if takeover {
        studio.intervene("takeover", ns: DispatchTime.now().uptimeNanoseconds)
      } else {
        studio.stop()
      }
      XCTAssertFalse(studio.ready || studio.connecting || studio.microphone)
      XCTAssertTrue(studio.detail.contains("cancelled"))
      XCTAssertTrue(studio.sharingScope.isEmpty)
      XCTAssertNil(studio.lesson)
      studio.resume()
      studio.begin()
      try await waitForUI(for: .milliseconds(220))
      XCTAssertEqual(studio.phase, .disconnected)
      XCTAssertNil(studio.consent)
      XCTAssertFalse(studio.ready || studio.connecting)
      #if DEBUG
        XCTAssertFalse(studio.armed)
        XCTAssertEqual(studio.serial, 0)
        XCTAssertEqual(studio.frameCount, 0)
      #endif
    }
    print("Mac check | Stop and takeover before welcome retired both launches")
  }

  @MainActor func testInsideTandem() async throws {
    let env = ProcessInfo.processInfo.environment
    guard env["GITHUB_ACTIONS"] == "true", env["RUNNER_ENVIRONMENT"] == "github-hosted",
      env["RUNNER_OS"] == "macOS", env["TANDEM_UI_CHECK"] == "1",
      let runtime = env["AFTERTOUCH_PYTHON"]
    else { throw XCTSkip("Use a disposable Mac with a window server.") }
    _ = NSApplication.shared
    let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent(
        "Art/Point-Reyes.png")
    let began = ContinuousClock.now
    let sample = try Photo(url: file)
    let lesson = try await PictureLesson(url: file)
    let studio = Studio(runtime: runtime)
    let panels = Panels(studio)
    let before = (AXIsProcessTrusted(), CGPreflightScreenCaptureAccess())
    defer {
      print("Mac check | lesson elapsed \(began.duration(to: .now))")
      report(studio)
      #if DEBUG
        // A full lesson needs tens of measurements. Regressions on
        // macOS 26 produced over 7,500 and blocked the main thread.
        XCTAssertLessThan(studio.viewportMeasurements, 500)
        print(
          "Mac check | layouts \(panels.layoutCount) | longest \(panels.longestLayout) | height measurements \(studio.viewportMeasurements) | track updates \(studio.trackUpdates)"
        )
        print(
          "Mac check | preview \(lesson.previewCheck.rawValue) | offer \(studio.guide?.picture != nil) | retirement \(studio.retirement.rawValue) | draft \(studio.draft.active) | revision \(lesson.revision)"
        )
      #endif
      print("Mac check | picture reads off UI thread \(lesson.independentReads)")
      studio.quit()
      panels.clear()
      panels.window.orderOut(nil)
    }
    // Save only the pixels drawn by our own view in this disposable test.
    // The source, planner, headings and all commands here are fixed examples.
    func example() throws -> NSBitmapImageRep? {
      guard env["RUNNER_TEMP"] != nil, let view = panels.window.contentView,
        studio.profile == "offline", studio.lesson === lesson,
        studio.activeScope == "Point Reyes · In Tandem", !studio.microphone, !studio.remoteActive
      else { return nil }
      let start = ContinuousClock.now
      let area = view.bounds
      let bitmap = try XCTUnwrap(view.bitmapImageRepForCachingDisplay(in: area))
      view.cacheDisplay(in: area, to: bitmap)
      print("Mac check | view read \(start.duration(to: .now))")
      return bitmap
    }
    func save(_ bitmap: NSBitmapImageRep?, name: String) throws {
      guard let bitmap, let root = env["RUNNER_TEMP"] else { return }
      let bytes = try XCTUnwrap(bitmap.representation(using: .png, properties: [:]))
      let folder = URL(fileURLWithPath: root).appendingPathComponent("tandem-ui")
      try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
      try bytes.write(to: folder.appendingPathComponent(name + ".png"))
    }
    panels.show(focus: false)
    // These are presentation flags. No system grant is changed.
    studio.screenAccess = false
    studio.readAccess = false
    studio.startPicture(lesson)
    try await until { studio.ready && studio.teaching && lesson.rows?.window != nil }
    XCTAssertEqual(studio.sharingScope.count, 1)
    XCTAssertEqual(studio.activePlannerName, "Local commands")
    XCTAssertTrue(try XCTUnwrap(studio.sharingScope.first).builtIn)
    XCTAssertFalse(studio.microphone || studio.canPark || studio.remoteActive)
    XCTAssertFalse(studio.readAccess || studio.screenAccess)
    print("Mac check | local picture connected in teaching without desktop permissions")
    #if DEBUG
      XCTAssertTrue(studio.reportingActivity)
      var starts = 0
      studio.beforeMicrophoneRequest = {
        starts += 1
        throw VoiceProblem.device
      }
      studio.toggleMic()
      XCTAssertTrue(studio.enablingVoice)
      studio.toggleMic()
      XCTAssertFalse(studio.enablingVoice || studio.microphone)
      try await waitForUI(for: .milliseconds(80))
      XCTAssertEqual(starts, 0)
      studio.toggleMic()
      try await until { !studio.enablingVoice }
      XCTAssertEqual(starts, 1)
      XCTAssertFalse(studio.microphone)
      XCTAssertEqual(studio.voiceNotice, VoiceProblem.device.message)
      studio.voiceNotice = nil
    #endif
    func ask(_ command: String) {
      studio.editDraft(command)
      studio.typeCommand()
    }
    func checkImage(_ grade: Grade) throws {
      XCTAssertEqual(lesson.grade, grade)
      let expected = NSImage(cgImage: try sample.render(grade), size: .zero)
      let bytes = try XCTUnwrap(lesson.image.tiffRepresentation)
      XCTAssertTrue(try bytes == XCTUnwrap(expected.tiffRepresentation))
    }
    ask("Help me improve this picture")
    try await until { studio.guide?.topics != nil && studio.phase == .teaching }
    let question = try XCTUnwrap(studio.guide)
    let choices = try XCTUnwrap(question.topics)
    let index = try XCTUnwrap(choices.titles.firstIndex(of: "Color intensity"))
    XCTAssertTrue(question.edit.isEmpty && question.token.isEmpty)
    let budget = studio.remaining
    try await waitForUI(for: .milliseconds(240))
    let topicsImage = try example()
    studio.showOption(index, in: question)
    try await until {
      studio.guide?.tour == true && studio.phase == .teaching && lesson.highlighted == .saturation
    }
    let explanation = try XCTUnwrap(studio.guide)
    XCTAssertEqual(explanation.total, 1)
    XCTAssertTrue(explanation.advice.contains("Saturation") && explanation.token.isEmpty)
    XCTAssertNil(lesson.comparison)
    studio.showOption(index, in: question)
    XCTAssertEqual(studio.guide, explanation)
    XCTAssertEqual(lesson.revision, 0)
    XCTAssertEqual(studio.remaining, budget)
    studio.advanceGuide("end guide")
    try await until { studio.detail == "Guide closed." }
    print(
      "Mac check | local effect choice explained Saturation without input or another planner call")
    ask("The colors look washed out")
    try await until {
      studio.guide?.tour == true && studio.phase == .teaching && lesson.highlighted == .saturation
    }
    let hint = try XCTUnwrap(studio.guide)
    XCTAssertTrue(hint.advice.contains("raising") && hint.advice.contains("Saturation"))
    XCTAssertTrue(hint.edit.isEmpty && hint.token.isEmpty)
    XCTAssertNil(lesson.comparison)
    XCTAssertEqual(lesson.revision, 0)
    XCTAssertEqual(studio.remaining, budget)
    studio.advanceGuide("end guide")
    try await until { studio.detail == "Guide closed." }
    print("Mac check | plain description pointed to Saturation, no edit or model request")
    let initialPace = studio.pace
    ask("slower")
    try await until { abs(studio.pace - min(0.70, initialPace * 1.35)) < 0.000_001 }
    studio.changePace(initialPace)
    ask("How do I make it warmer?")
    try await until { studio.guide != nil && lesson.highlighted == .warmth }
    XCTAssertEqual(studio.guide?.token, "")
    XCTAssertEqual(lesson.revision, 0)
    ask("What does this do?")
    try await until { studio.guide?.advice.contains("gold tones") == true }
    XCTAssertEqual(studio.guide?.token, "")
    XCTAssertEqual(lesson.highlighted, .warmth)
    XCTAssertEqual(lesson.revision, 0)
    // Drive only the real view instance. Never post a global key event.
    @MainActor func track(_ view: NSView, _ key: PictureControl) -> PictureTrack? {
      if let found = view as? PictureTrack, found.parameter == key { return found }
      for child in view.subviews {
        if let found = track(child, key) { return found }
      }
      return nil
    }
    let surface = try XCTUnwrap(panels.window.contentView)
    let heat = try XCTUnwrap(track(surface, .warmth))
    let arrow = try XCTUnwrap(
      NSEvent.keyEvent(
        with: .keyDown, location: .zero, modifierFlags: [.numericPad, .function],
        timestamp: ProcessInfo.processInfo.systemUptime,
        windowNumber: panels.window.windowNumber, context: nil, characters: "\u{f703}",
        charactersIgnoringModifiers: "\u{f703}", isARepeat: false, keyCode: 124))
    for step in 1...12 {
      heat.keyDown(with: arrow)
      XCTAssertEqual(lesson.value(.warmth), step)
      XCTAssertEqual(lesson.revision, UInt64(step))
    }
    let manualRevisions = lesson.revision
    print("Mac check | 12 arrow presses in the picture moved Warmth one unit each")
    try await until { studio.guide?.reading.contains("0 to 12") == true && lesson.complete }
    try checkImage(Grade(warmth: 12))
    print("Mac check | local picture taught Warmth and rendered a manual change")
    studio.advanceGuide("end guide")
    try await until { studio.detail == "Guide closed." }
    studio.enable()
    try await until { studio.phase == .ready && !studio.teaching }
    let proposedAt = ContinuousClock.now
    ask("Help me bring out the colors")
    try await until { studio.guide?.edit == "Saturation  0 → 1" && studio.phase == .ready }
    print("Mac check | saturation offer after \(proposedAt.duration(to: .now))")
    let preview = try XCTUnwrap(studio.guide)
    try await waitForUI(for: .milliseconds(250))
    XCTAssertEqual(lesson.revision, manualRevisions)
    try await until { lesson.comparison != nil }
    #if DEBUG
      print("Mac check | saturation preview task \(try XCTUnwrap(lesson.previewTime))")
    #endif
    XCTAssertNil(lesson.previewMessage)
    print("Mac check | saturation comparison ready after \(proposedAt.duration(to: .now))")
    let proof = try XCTUnwrap(lesson.comparison)
    XCTAssertEqual(proof.proposal.control, .saturation)
    let illustration = try example()
    studio.comparePicture(proof)
    XCTAssertTrue(lesson.showingPreview)
    try checkImage(Grade(warmth: 12))
    XCTAssertEqual(lesson.revision, manualRevisions)
    XCTAssertEqual(studio.guide, preview)
    let expectedProof = NSImage(
      cgImage: try sample.render(Grade(saturation: 1, warmth: 12)), size: .zero)
    let seen = try XCTUnwrap(lesson.displayed.tiffRepresentation)
    XCTAssertTrue(try seen == XCTUnwrap(expectedProof.tiffRepresentation))
    studio.comparePicture(proof)
    XCTAssertFalse(lesson.showingPreview)
    XCTAssertTrue(lesson.displayed === lesson.image)
    studio.comparePicture(proof)
    studio.applyStep(preview)
    XCTAssertNil(lesson.comparison)
    XCTAssertFalse(lesson.showingPreview)
    try await until { studio.guide?.applied == true && lesson.complete }
    XCTAssertTrue(try seen == XCTUnwrap(lesson.displayed.tiffRepresentation))
    studio.comparePicture(proof)
    XCTAssertFalse(lesson.showingPreview)
    try checkImage(Grade(saturation: 1, warmth: 12))
    XCTAssertEqual(lesson.revision, manualRevisions + 1)
    studio.applyStep(preview)
    studio.advanceGuide("next step")
    try await until { studio.guide == nil && studio.detail.hasPrefix("End of the guide") }
    ask("raise exposure by one")
    try await until { studio.detail.contains("Exposure 0") && lesson.complete }
    try checkImage(Grade(saturation: 1, exposure: 1, warmth: 12))
    ask("undo just exposure")
    try await until { studio.detail.contains("back to") && lesson.complete }
    try checkImage(Grade(saturation: 1, warmth: 12))
    print(
      "Mac check | local picture approval, direct edit and selective undo match rendered pixels")
    // Reproduce a delayed "there". The cue is the local monotonic time at
    // the first painted change, the command arrives after another step.
    // No microphone, extra permission or fabricated observation is involved.
    studio.changePace(0.48)
    ask("raise saturation slowly")
    try await until { lesson.value(.saturation) == 2 && lesson.complete }
    try await waitForUI(for: .milliseconds(120))
    let cue = DispatchTime.now().uptimeNanoseconds
    try await until { lesson.value(.saturation) >= 3 && lesson.complete }
    studio.intervene("there", ns: cue)
    try await until { studio.correction != nil && studio.phase == .ready }
    let offer = try XCTUnwrap(studio.correction)
    let choice = try XCTUnwrap(offer.options.first { $0.side == .earlier })
    XCTAssertEqual(choice.value, "2")
    let settled = lesson.revision
    try await waitForUI(for: .milliseconds(250))
    XCTAssertEqual(lesson.revision, settled)
    let readings = try example()
    let heldValue = lesson.value(.saturation)
    let heldImage = lesson.image
    let remaining = studio.remaining
    let reading = try XCTUnwrap(offer.preview(choice))
    XCTAssertEqual(reading.before, heldValue)
    XCTAssertEqual(reading.after, 2)
    studio.previewReading(choice, in: offer)
    try await until { lesson.showingPreview }
    XCTAssertEqual(lesson.comparison?.reading, choice)
    XCTAssertEqual(lesson.value(.saturation), heldValue)
    XCTAssertEqual(lesson.revision, settled)
    XCTAssertTrue(lesson.image === heldImage)
    XCTAssertEqual(studio.correction, offer)
    XCTAssertEqual(studio.remaining, remaining)
    let shown = try XCTUnwrap(lesson.displayed.tiffRepresentation)
    let expectedReading = NSImage(
      cgImage: try sample.render(Grade(saturation: 2, warmth: 12)), size: .zero)
    XCTAssertTrue(try shown == XCTUnwrap(expectedReading.tiffRepresentation))
    try await waitForUI(for: .milliseconds(180))
    let readingPreview = try example()
    studio.previewReading(choice, in: offer)
    XCTAssertFalse(lesson.showingPreview)
    XCTAssertTrue(lesson.displayed === heldImage)
    XCTAssertEqual(lesson.revision, settled)
    studio.previewReading(choice, in: offer)
    try await until { lesson.showingPreview }
    XCTAssertEqual(studio.remaining, remaining)
    studio.choose(choice, in: offer)
    XCTAssertNil(lesson.comparison)
    XCTAssertFalse(lesson.showingPreview)
    try await until {
      studio.correction == nil && studio.phase == .ready
        && lesson.value(.saturation) == 2 && lesson.complete
    }
    try checkImage(Grade(saturation: 2, warmth: 12))
    XCTAssertTrue(try shown == XCTUnwrap(lesson.image.tiffRepresentation))
    studio.previewReading(choice, in: offer)
    XCTAssertNil(lesson.comparison)
    print("Mac check | two local previews, no mutation, one chosen image matched pixels")
    studio.choose(choice, in: offer)
    try await waitForUI(for: .milliseconds(150))
    XCTAssertEqual(lesson.revision, settled + 1)
    print("Mac check | delayed cue, one fresh correction, stale choice ignored")
    studio.changePace(initialPace)
    let asked = ContinuousClock.now
    ask("Help me raise exposure by one")
    try await until { studio.guide?.picture?.control == .exposure && studio.phase == .ready }
    print("Mac check | exposure offer after \(asked.duration(to: .now))")
    try await until { lesson.comparison != nil && studio.phase == .ready }
    #if DEBUG
      print("Mac check | exposure comparison after \(try XCTUnwrap(lesson.previewTime))")
    #endif
    XCTAssertNil(lesson.previewMessage)
    let light = try XCTUnwrap(lesson.comparison)
    XCTAssertEqual(light.proposal.control, .exposure)
    let skipped = try XCTUnwrap(studio.guide)
    try await waitForUI(for: .milliseconds(250))
    XCTAssertFalse(lesson.showingPreview)
    let currentLight = try example()
    studio.comparePicture(light)
    try await waitForUI(for: .milliseconds(250))
    XCTAssertTrue(lesson.showingPreview)
    let proposedLight = try example()
    try checkImage(Grade(saturation: 2, warmth: 12))
    XCTAssertEqual(lesson.revision, settled + 1)
    let color = try XCTUnwrap(track(surface, .saturation))
    color.doubleValue = 4.8
    color.adjust()
    studio.comparePicture(light)
    studio.applyStep(skipped)
    XCTAssertNil(lesson.comparison)
    XCTAssertFalse(lesson.showingPreview)
    print("Mac check | preview matched approval, manual takeover retired the next preview")
    try await until { studio.phase == .paused && lesson.complete }
    try checkImage(Grade(saturation: 5, warmth: 12))
    XCTAssertEqual(lesson.revision, settled + 2)
    try await waitForUI(for: .milliseconds(240))
    #if DEBUG
      XCTAssertFalse(studio.reportingActivity)
    #endif
    studio.resume()
    try await until { studio.phase == .ready }
    #if DEBUG
      XCTAssertTrue(studio.reportingActivity)
    #endif
    studio.stop()
    try await until { studio.phase == .paused }
    #if DEBUG
      studio.toggleMic()
      XCTAssertTrue(studio.enablingVoice)
    #endif
    studio.disconnect()
    #if DEBUG
      XCTAssertFalse(studio.reportingActivity)
      try await waitForUI(for: .milliseconds(80))
      XCTAssertEqual(starts, 1)
      XCTAssertFalse(studio.microphone || studio.enablingVoice)
      studio.beforeMicrophoneRequest = nil
      print("Mac check | microphone requests abandoned before start on mute and disconnect")
    #endif
    // PNG compression and disk IO stay out of the live session.
    try save(topicsImage, name: "inside-topics")
    try save(illustration, name: "inside-tandem")
    try save(readings, name: "inside-readings")
    try save(readingPreview, name: "inside-reading-preview")
    try save(currentLight, name: "inside-current")
    try save(proposedLight, name: "inside-preview")
    XCTAssertGreaterThan(lesson.independentReads, 0)
    XCTAssertTrue(studio.sharingScope.isEmpty)
    XCTAssertNil(studio.lesson)
    lesson.move(.exposure, to: 1)
    XCTAssertFalse(heat.accessibilityPerformIncrement())
    heat.keyDown(with: arrow)
    XCTAssertEqual(lesson.revision, settled + 2)
    XCTAssertEqual(before.0, AXIsProcessTrusted())
    XCTAssertEqual(before.1, CGPreflightScreenCaptureAccess())
    print("Mac check | local picture takeover, resume, stop and disconnect with grants unchanged")
  }
}
