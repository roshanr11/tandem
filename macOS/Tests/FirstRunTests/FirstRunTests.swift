import AVFoundation
import AppKit
import ApplicationServices
import BarCore
import CoreGraphics
import Darwin
import Speech
import XCTest

@testable import Aftertouch

/// The CI desktop is disposable. Never run an unattended editor check on a
/// contributor's desktop. No grant prompts, simulated human input or captures
/// of the display. Logs consist only of test milestones and permission flags.
final class FirstRunTests: XCTestCase {
  // Measure existing sleeps. Adding a separate timer or message pump
  // could itself change scheduling on a background Mac test process.
  @MainActor @nonobjc func waitForUI(for duration: Duration, line: UInt = #line) async throws {
    let started = ContinuousClock.now
    let mainCPU = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID)
    let appCPU = clock_gettime_nsec_np(CLOCK_PROCESS_CPUTIME_ID)
    try await Task.sleep(for: duration)
    let extra = started.duration(to: .now) - duration
    if extra > .milliseconds(500) {
      let mainMS = (clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID) &- mainCPU) / 1_000_000
      let appMS = (clock_gettime_nsec_np(CLOCK_PROCESS_CPUTIME_ID) &- appCPU) / 1_000_000
      print(
        "Mac check | UI wake late by \(extra) at test line \(line) | main CPU ms \(mainMS) | process CPU ms \(appMS)"
      )
    }
  }

  @MainActor @nonobjc func until(
    line: UInt = #line, _ predicate: @escaping @MainActor () -> Bool
  ) async throws {
    let end = ContinuousClock.now + .seconds(12)
    while !predicate() {
      guard ContinuousClock.now < end else {
        print("Mac check | deadline at test line \(line)")
        throw FlowError.unavailable
      }
      try await waitForUI(for: .milliseconds(80), line: line)
    }
  }

  @MainActor @nonobjc func report(_ studio: Studio) {
    #if DEBUG
      print(
        "Mac check | longest main delivery \(studio.longestDelivery) | handler \(studio.longestHandler)"
      )
      if let stage = studio.openingTimeout {
        print("Mac check | opening timeout at \(stage.rawValue)")
      }
      print(
        "Mac check | handshake \(studio.progress.rawValue) | completed captures \(studio.frameCount) | slowest ms \(studio.slowestMS) | transport \(studio.transport?.rawValue ?? "ok") | scope \(studio.scopeDiagnostic.rawValue)"
      )
      print(
        "Mac check | submission \(studio.serial) | stage \(studio.stage?.rawValue ?? "none") | remaining ms at receipt and return \(studio.slackMS) | minimum completed \(studio.leastSlackMS ?? 0)"
      )
      print(
        "Mac check | observations \(studio.observations) | over 140 ms \(studio.lateObservations) | max sample age ms \(studio.slowestAgeMS) | expired before OS \(studio.expiredBeforeCall) | late render checks \(studio.lateRenderChecks) | verified effects \(studio.verifiedPosts) | text check \(studio.textCheck.rawValue) | brake \(studio.brakeDiagnostic.rawValue)"
      )
      print(
        "Mac check | phase \(studio.phase.rawValue) | armed \(studio.armed) | boundary \(studio.boundary) | approval \(studio.stoppedAt.rawValue) | topic \(studio.topicCheck.rawValue)"
      )
    #endif
  }

  @MainActor func testDisplayNameRequiresTheExpectedLocalAdapter() {
    let studio = Studio(runtime: "/unused")
    studio.destination = Destination(name: "rules", location: "on device", remote: false)
    XCTAssertEqual(studio.activePlannerName, "Local commands")
    studio.destination = Destination(name: "rules", location: "in process", remote: false)
    XCTAssertEqual(studio.activePlannerName, "rules")
    studio.destination = Destination(name: "demo", location: "in process", remote: false)
    XCTAssertEqual(studio.activePlannerName, "demo")
    studio.destination = Destination(
      name: "rules", location: "https://fixture.invalid", remote: true)
    XCTAssertEqual(studio.activePlannerName, "https://fixture.invalid")
  }

  func testCredentialLabelsStayOutOfWindowSelection() {
    for title in [
      "Saved passwords", "Credentials", "api_key", "Security tokens", "One-time code",
      "Recovery codes", "access-token",
    ] {
      XCTAssertTrue(Inspection.excluded(title))
    }
    for title in ["Field notes", "Brush settings", "Open palette", "Security gradient"] {
      XCTAssertFalse(Inspection.excluded(title))
    }
  }

  func testFrontWindowRequiresOneGeometryMatchFromTheSameProcess() {
    let bounds = CGRect(x: 40, y: 80, width: 500, height: 220)
    let row: [String: Any] = [
      kCGWindowOwnerPID as String: 91,
      kCGWindowNumber as String: 21,
      kCGWindowLayer as String: 0,
      kCGWindowIsOnscreen as String: true,
      kCGWindowBounds as String: bounds.dictionaryRepresentation,
    ]
    // No CG window name. Title and identity are checked through AX.
    XCTAssertEqual(Choice.uniqueWindow(in: [row], pid: 91, bounds: bounds), 21)
    XCTAssertNil(Choice.uniqueWindow(in: [row], pid: 92, bounds: bounds))
    XCTAssertNil(Choice.uniqueWindow(in: [row], pid: 91, bounds: bounds.offsetBy(dx: 1, dy: 0)))
    var duplicate = row
    duplicate[kCGWindowNumber as String] = 22
    XCTAssertNil(Choice.uniqueWindow(in: [row, duplicate], pid: 91, bounds: bounds))
    duplicate[kCGWindowIsOnscreen as String] = false
    XCTAssertNil(Choice.uniqueWindow(in: [duplicate], pid: 91, bounds: bounds))
    XCTAssertEqual(Choice.uniqueWindow(in: [duplicate, row], pid: 91, bounds: bounds), 21)
  }

  func testFrontmostWindowMetadataPreservesOrderAndRejectsAnUnreadableWindow() throws {
    let bounds = CGRect(x: 40, y: 80, width: 500, height: 220)
    let row: [String: Any] = [
      kCGWindowOwnerPID as String: 91,
      kCGWindowNumber as String: 21,
      kCGWindowLayer as String: 0,
      kCGWindowIsOnscreen as String: true,
      kCGWindowBounds as String: bounds.dictionaryRepresentation,
    ]
    var foreign = row
    foreign[kCGWindowOwnerPID as String] = 92
    var floating = row
    floating[kCGWindowLayer as String] = 3
    var second = row
    second[kCGWindowNumber as String] = 62
    second[kCGWindowBounds as String] = bounds.offsetBy(dx: 4, dy: 6).dictionaryRepresentation
    let rows = try Choice.frontWindows(in: [foreign, floating, row, second], pid: 91)
    XCTAssertEqual(rows.map(\.number), [21, 62])
    XCTAssertEqual(rows.first?.bounds, bounds)
    for key in [kCGWindowLayer, kCGWindowNumber, kCGWindowBounds, kCGWindowIsOnscreen] {
      var malformed = row
      malformed.removeValue(forKey: key as String)
      XCTAssertThrowsError(try Choice.frontWindows(in: [malformed, second], pid: 91))
    }
  }

  /// Use this process as the opaque placeholder in fourteen simulated
  /// replies. No AX reads, window selection, live connections or edits.
  @MainActor func testDelayedFrontRepliesAfterCancellation() async throws {
    let env = ProcessInfo.processInfo.environment
    guard env["GITHUB_ACTIONS"] == "true", env["RUNNER_ENVIRONMENT"] == "github-hosted",
      env["RUNNER_OS"] == "macOS", env["TANDEM_TEXTEDIT_CHECK"] == "1",
      AXIsProcessTrusted()
    else { throw XCTSkip("Needs an existing Accessibility grant on a disposable Mac") }
    let pid = ProcessInfo.processInfo.processIdentifier
    let choice = Choice(
      window: nil, front: AXUIElementCreateApplication(pid), number: 71, pid: pid,
      app: "Example", title: "Practice", bundle: "example.invalid", display: 1, scale: 1,
      bounds: CGRect(x: 100, y: 80, width: 700, height: 480))
    let control = Studio(runtime: "/unused")
    defer { control.quit() }
    control.chooseFrontWindow { { choice } }
    try await until { !control.pickingFront }
    XCTAssertEqual(control.target?.selectionID, choice.selectionID)
    XCTAssertFalse(control.ready || control.connecting || control.plainText)
    XCTAssertTrue(control.sharingScope.isEmpty)
    control.disconnect()
    for change in 0..<7 {
      for fail in [false, true] {
        let isolated = Studio(runtime: "/unused")
        defer { isolated.quit() }
        var proceed: CheckedContinuation<Void, Never>?
        var finished = false
        isolated.chooseFrontWindow {
          return {
            await withCheckedContinuation { proceed = $0 }
            finished = true
            if fail { throw FrontProblem.document }
            return choice
          }
        }
        try await until { proceed != nil }
        XCTAssertTrue(isolated.pickingFront)
        #if DEBUG
          XCTAssertTrue(isolated.reportingLookup)
          XCTAssertFalse(isolated.reportingActivity)
        #endif
        XCTAssertFalse(isolated.canStart)
        switch change {
        case 0: isolated.cancelFront()
        case 1: isolated.stop()
        case 2: isolated.disconnect()
        case 3: isolated.showingOptions = true
        case 4: isolated.beginPractice()
        case 5: isolated.chooseFrontWindow { throw FrontProblem.changed }
        default: isolated.intervene("takeover", ns: DispatchTime.now().uptimeNanoseconds)
        }
        let notice = isolated.detail
        XCTAssertFalse(isolated.pickingFront)
        #if DEBUG
          XCTAssertFalse(isolated.reportingLookup)
        #endif
        proceed?.resume()
        try await until { finished }
        XCTAssertEqual(isolated.detail, notice)
        XCTAssertNil(isolated.target)
        XCTAssertTrue(isolated.choices.isEmpty && isolated.sharingScope.isEmpty)
        XCTAssertFalse(isolated.canStart || isolated.plainText || isolated.sliders)
        XCTAssertFalse(isolated.microphone || isolated.ready || isolated.connecting)
      }
    }
    print("Mac check | 14 late selection replies discarded across seven changes")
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

    // Exercise the disconnected preview without requesting either permission.
    studio.beginPractice()
    XCTAssertNotNil(studio.practice)
    XCTAssertEqual(studio.readiness, Voice.permissions())
    XCTAssertFalse(studio.enablingVoice || studio.microphone)
    XCTAssertEqual(studio.practiceSeconds, 0)
    await Task.yield()
    studio.checkPracticeAccess()
    XCTAssertTrue(studio.sharingScope.isEmpty)
    XCTAssertFalse(studio.canStart)
    studio.endPractice()
    await Task.yield()
    XCTAssertNil(studio.practice)
    XCTAssertNil(studio.readiness)
    XCTAssertEqual(speech, SFSpeechRecognizer.authorizationStatus() == .authorized)
    XCTAssertEqual(audio, AVCaptureDevice.authorizationStatus(for: .audio) == .authorized)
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

    // Before selecting or granting anything, require two consecutive matches
    // across both APIs. An early SCWindow can change as the app lays out its
    // first document. Never follow a new window once selection is complete.
    let application = AXUIElementCreateApplication(editor.processIdentifier)
    guard AXUIElementSetMessagingTimeout(application, 0.16) == .success
    else { throw FlowError.unavailable }
    let opening = ContinuousClock.now
    var previous: Choice?
    var selectedDocument: Choice?
    var waitingFor = "window"
    var checks = 0
    while ContinuousClock.now < opening + .seconds(20) {
      guard !editor.isTerminated else { throw FlowError.lost }
      if checks > 0 { try await Task.sleep(for: .milliseconds(350)) }
      checks += 1
      let priorMatch = previous
      previous = nil
      waitingFor = "activation"
      guard editor.isActive else { continue }
      waitingFor = "window"
      let poll = try await Choice.list().filter {
        $0.pid == editor.processIdentifier && $0.bundle == bundle
          && [$0.title, $0.title + ".txt"].contains(file.lastPathComponent)
      }
      guard poll.count == 1, let found = poll.first else { continue }
      waitingFor = "accessibility"
      guard let window = try? Inspection.object(application, "AXFocusedWindow"),
        let title = try? Inspection.attribute(window, "AXTitle", String.self),
        let shape = try? Inspection.shape(window)
      else { continue }
      waitingFor = "document"
      guard title == found.title else { continue }
      waitingFor = "geometry"
      guard shape == found.bounds, editor.isActive else { continue }
      waitingFor = "stability"
      previous = found
      if let last = priorMatch, last.id == found.id, last.bounds == found.bounds,
        last.title == found.title
      {
        selectedDocument = found
        break
      }
    }
    guard let target = selectedDocument else {
      print("Mac check | TextEdit still awaiting \(waitingFor) after \(checks) checks")
      throw FlowError.lost
    }
    print("Mac check | TextEdit agreed across APIs in \(checks) checks")
    let inspection = Inspection(choice: target, allowText: true)
    try target.current()
    let first = try inspection.inspect()
    print("Mac check | inspected TextEdit | front \(first.focused) | fields \(first.fields.count)")
    guard let field = first.fields.first(where: { $0.role == "text" && $0.focused }),
      field.content == "Field notes", field.selection == nil
    else { throw FlowError.lost }

    func selectWindow() {
      studio.choices = [target]
      studio.selected = target.id
    }
    XCTAssertTrue(field.enabled)
    // Simulate only failed lookups, before the single real selection. Even
    // a previous selection with text enabled must be retired on failure.
    for cause in FrontProblem.allCases {
      selectWindow()
      studio.plainText = true
      studio.chooseFrontWindow { throw cause }
      XCTAssertTrue(studio.choices.isEmpty)
      XCTAssertFalse(studio.plainText)
      XCTAssertTrue(studio.sharingScope.isEmpty)
      XCTAssertFalse(studio.canStart)
      XCTAssertEqual(studio.phase, .disconnected)
      XCTAssertEqual(studio.detail, cause.hint)
      #if DEBUG
        XCTAssertFalse(studio.reportingLookup)
      #endif
    }
    let busy = Inspection.ReadFailure(
      attribute: "AXFocusedWindow", status: AXError.cannotComplete.rawValue)
    XCTAssertEqual(FrontProblem.reason(for: busy), .busy)
    XCTAssertEqual(FrontProblem.reason(for: FlowError.privateWindow), .excluded)
    print("Mac check | eight selection refusals cleared the old window and text permission")
    let panel = Panels(studio)
    panel.show(focus: false)
    defer {
      panel.clear()
      panel.window.orderOut(nil)
    }
    defer { report(studio) }
    // Start the single real selection only once the button has a visible
    // hit area. Measure initial presentation separately from the lookup.
    #if DEBUG
      let showing = ContinuousClock.now
      try await until {
        guard let button = studio.frontMarker, let area = studio.viewport,
          button.window === panel.window, area.window === panel.window,
          panel.window.isVisible, !button.isHiddenOrHasHiddenAncestor,
          button.bounds.width > 60, button.bounds.height > 28
        else { return false }
        let center = CGPoint(x: button.bounds.midX, y: button.bounds.midY)
        return button.visibleRect.contains(center)
          && area.visibleRect.contains(button.convert(center, to: area))
      }
      print("Mac check | front button visible after \(showing.duration(to: .now))")
    #endif
    XCTAssertTrue(editor.isActive)
    print("Mac check | selecting the front window by Accessibility")
    studio.chooseLabels()
    try await until { !studio.pickingFront }
    #if DEBUG
      XCTAssertFalse(studio.reportingLookup || studio.reportingActivity)
      if let cause = studio.frontProblem {
        print("Mac check | front selection \(cause.rawValue) | editor active \(editor.isActive)")
      }
    #endif
    let quick = try XCTUnwrap(studio.target)
    XCTAssertEqual(quick.id, target.id)
    XCTAssertEqual(quick.pid, editor.processIdentifier)
    XCTAssertEqual(quick.bounds, target.bounds)
    XCTAssertNil(quick.window)
    XCTAssertNotNil(quick.front)
    // Search the menu of this non-private synthetic window but never open
    // the menu, supply a shortcut, share a path with a model or connect.
    let installed = try XCTUnwrap(env["TANDEM_HOST_APP"])
    let catalogue = URL(fileURLWithPath: installed).appendingPathComponent(
      "Contents/Resources/menu_topics.json")
    let start = ContinuousClock.now
    let commands: [MenuIndex.Match]
    do {
      commands = try await MenuLookup.find("select everything", in: quick, catalogue: catalogue)
    } catch let failure as Inspection.ReadFailure {
      print("Mac check | menu read \(failure.attribute) | status \(failure.status)")
      throw failure
    } catch let error as FlowError {
      print("Mac check | menu lookup \(error) | elapsed \(start.duration(to: .now))")
      throw error
    }
    let lookup = start.duration(to: .now)
    XCTAssertTrue(commands.contains { $0.parts == ["Edit", "Select All"] })
    let unsafe = try await MenuLookup.find("show recent files", in: quick, catalogue: catalogue)
    XCTAssertTrue(unsafe.isEmpty)
    XCTAssertTrue(studio.sharingScope.isEmpty)
    XCTAssertEqual(studio.phase, .disconnected)
    XCTAssertFalse(studio.microphone)
    XCTAssertTrue(editor.isActive)
    XCTAssertEqual(try Data(contentsOf: file), original)
    print("Mac check | local menu matches \(commands.count) | search time \(lookup)")
    let labels = try Inspection(choice: quick, allowText: true).inspect()
    let teachable = try XCTUnwrap(
      labels.fields.first { $0.role == "text" && $0.focused })
    XCTAssertEqual(teachable.name, field.name)
    XCTAssertTrue(teachable.enabled)
    print(
      "Mac check | document capability present \(teachable.enabled) | name unique \(labels.fields.filter { $0.name == teachable.name }.count == 1)"
    )
    XCTAssertTrue(
      labels.fields.allSatisfy {
        $0.content == nil && $0.caret == nil && $0.selection == nil
      })
    // This toggles only a view property. Don't change the runner's TCC grants.
    studio.screenAccess = false
    XCTAssertTrue(studio.canStart)
    studio.sliders = true
    XCTAssertFalse(studio.canStart)
    studio.sliders = false
    studio.plainText = true
    XCTAssertFalse(studio.canStart)
    studio.plainText = false
    studio.readAccess = false
    XCTAssertFalse(studio.canStart)
    studio.checkAccess()
    var taughtFromLabels = false
    let renderer = studio.onCue
    studio.onCue = { cue in
      renderer?(cue)
      taughtFromLabels = true
    }
    studio.connect()
    try await until { studio.ready && studio.teaching }
    XCTAssertFalse(studio.availableControl)
    studio.editDraft("Show me " + field.name)
    studio.typeCommand()
    try await until { taughtFromLabels }
    XCTAssertTrue(editor.isActive)
    #if DEBUG
      XCTAssertFalse(studio.armed)
      XCTAssertEqual(studio.serial, 0)
    #endif
    studio.disconnect()
    studio.onCue = renderer
    XCTAssertEqual(try Data(contentsOf: file), original)
    XCTAssertEqual(
      try inspection.inspect().fields.first(where: { $0.ref == field.ref })?.content, field.content)
    print("Mac check | front-window teaching used only control details and no image payload")

    // Record each boundary before deferred UI cleanup can mask a thrown
    // error in XCTest. Never record labels, content, titles, or paths.
    print("Mac check | starting independent TextEdit privacy read")
    let readOnly: Tree
    do {
      readOnly = try Inspection(choice: target, allowText: false).inspect()
    } catch let failure as Inspection.ReadFailure {
      print("Mac check | privacy read \(failure.attribute) | status \(failure.status)")
      throw failure
    } catch let failure as FlowError {
      print("Mac check | privacy read rejected \(failure)")
      throw failure
    }
    let shownField = try XCTUnwrap(readOnly.fields.first { $0.role == "text" && $0.focused })
    XCTAssertTrue(shownField.enabled)
    XCTAssertNil(shownField.content)
    XCTAssertNil(shownField.caret)
    XCTAssertNil(shownField.selection)
    print("Mac check | privacy read complete, checking permission states")
    selectWindow()
    studio.screenAccess = false
    XCTAssertFalse(studio.canStart)
    studio.screenAccess = true
    studio.readAccess = false
    XCTAssertFalse(studio.canStart)
    studio.checkAccess()
    XCTAssertTrue(studio.canStart)
    print("Mac check | starting read-only connection")
    studio.connect()
    try await until { studio.ready && studio.teaching }
    print("Mac check | teaching connected")
    var shown = false
    let draw = studio.onCue
    studio.onCue = { cue in
      draw?(cue)
      shown = true
    }
    studio.editDraft("Show me " + field.name)
    studio.typeCommand()
    try await until { shown }
    XCTAssertTrue(panel.window.isVisible)
    XCTAssertGreaterThan(panel.window.frame.height, 205)
    XCTAssertTrue(editor.isActive)
    XCTAssertEqual(try Data(contentsOf: file), original)
    // A busy TextEdit can time out during this independent read as well.
    // Both snapshots must still show the untouched document.
    let observed = try Inspection.teachingPair(
      stillTeaching: { studio.teaching && studio.phase == .teaching },
      read: { try inspection.inspect().fields.first(where: { $0.ref == field.ref })?.content })
    XCTAssertEqual(observed.0, field.content)
    XCTAssertEqual(observed.1, field.content)
    studio.disconnect()
    print("Mac check | teaching left the file and live text unchanged")

    selectWindow()
    studio.plainText = true
    studio.connect()
    try await until { studio.ready && !studio.teaching }
    print("Mac check | plain text connected")
    try await Task.sleep(for: .milliseconds(300))
    let r = field.rect
    let primary = try XCTUnwrap(NSScreen.screens.first)
    let area = CGRect(
      x: CGFloat(r[0]), y: primary.frame.maxY - CGFloat(r[1] + r[3]),
      width: CGFloat(r[2]), height: CGFloat(r[3]))
    let work = primary.visibleFrame.insetBy(dx: 12, dy: 12)
    let widest = max(area.minX - work.minX, work.maxX - area.maxX)
    let tallest = max(area.minY - work.minY, work.maxY - area.maxY)
    print(
      "Mac check | TextEdit overlap \(!area.intersection(panel.window.frame).isEmpty) | room \(Int(widest)) x or \(Int(tallest)) y | bar \(Int(panel.window.frame.height)) tall"
    )
    XCTAssertTrue(panel.window.isVisible)
    XCTAssertTrue(area.intersection(panel.window.frame).isEmpty)
    XCTAssertTrue(work.contains(panel.window.frame))
    if field.caret != "Field notes".count {
      studio.editDraft("Go to end")
      print("Mac check | caret command accepted by composer \(studio.draft.canSubmit)")
      studio.typeCommand()
      try await until { studio.detail == "Caret at the end" }
    }
    print("Mac check | caret at end")
    let expected = "Field notes — Jo, Inez, and Jules."
    studio.editDraft("type \" — Jo, Inez, and Jules.\"")
    studio.typeCommand()
    do {
      try await until { studio.detail == "Inserted the exact text" }
    } catch {
      if let text = try? inspection.inspect().fields.first(where: { $0.ref == field.ref })?.content
      {
        print(
          "Mac check | verified fixture prefix \(expected.hasPrefix(text)) | inserted count \(text.count - 11)"
        )
      }
      throw error
    }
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

extension FirstRunTests {
  /// Test reads and an in-memory writer. The real disposable editor above
  /// receives no injected AX fault and still has to verify every character.
  func testBusyTitleAfterElevenCharactersDoesNotRepeatAWrite() throws {
    let suffix = " — Jo, Inez, and Jules."
    XCTAssertEqual(suffix.count, 23)
    for fault in ["recover", "noCheck", "persistent", "other", "denied", "stop", "stale", "late"] {
      let gate = Interlock(now: { 1 })
      try gate.connect(windows: ["doc"], authority: .plainText)
      gate.runtimeEpoch(1, blocked: false)
      var written = ""
      var titleReads = 0
      var failedAt: Int?
      for (index, character) in suffix.enumerated() {
        let n = index + 1
        let stroke = Stroke(kind: "text", text: String(character))
        let command = Submission(
          window: "doc", frame: n, serial: n, epoch: 1, fence: 0, expires: 100,
          ref: "text", stroke: stroke)
        let posted = try gate.commit(command) { written.append(character) }
        let first = gate.firstTextObservation(posted, window: "doc", sequence: n + 1, fence: 0)
        var validations = 0
        do {
          let title = try Inspection.checkedTitle(
            during: fault == "noCheck" ? nil : first,
            validate: {
              validations += 1
              if fault == "stale" || (fault == "late" && validations == 2) { throw FlowError.stale }
            },
            read: {
              guard n == 11 else { return "Document" }
              titleReads += 1
              if titleReads == 1 || fault == "persistent" {
                throw Inspection.ReadFailure(
                  attribute: fault == "other" ? "AXValue" : "AXTitle",
                  status: (fault == "denied" ? AXError.apiDisabled : AXError.cannotComplete)
                    .rawValue)
              }
              if fault == "stop" { gate.invalidate() }
              return "Document"
            })
          XCTAssertEqual(title, "Document")
          XCTAssertEqual(written, String(suffix.prefix(n)))
          if n == 11 { XCTAssertEqual(validations, 2) }
        } catch {
          failedAt = n
          break
        }
      }
      XCTAssertEqual(failedAt, fault == "recover" ? nil : 11, fault)
      XCTAssertEqual(written, fault == "recover" ? suffix : String(suffix.prefix(11)), fault)
      XCTAssertEqual(
        titleReads, ["recover", "persistent", "stop", "late"].contains(fault) ? 2 : 1, fault)
    }
  }

  func testReturnedTitleOrAbsenceNeverUsesASecondRead() throws {
    let gate = Interlock(now: { 1 })
    try gate.connect(windows: ["doc"], authority: .plainText)
    gate.runtimeEpoch(1, blocked: false)
    let posted = try gate.commit(
      Submission(
        window: "doc", frame: 1, serial: 1, epoch: 1, fence: 0, expires: 10,
        ref: "text", stroke: Stroke(kind: "text", text: "x"))
    ) {}
    let first = try XCTUnwrap(
      gate.firstTextObservation(posted, window: "doc", sequence: 2, fence: 0))
    for answer: String? in [nil, "", "Different document"] {
      var calls = 0
      let value = try Inspection.checkedTitle(
        during: first, validate: { XCTFail("No failure to validate") },
        read: {
          calls += 1
          return answer
        })
      XCTAssertEqual(value, answer)
      XCTAssertEqual(calls, 1)
    }
  }

  func testOnlyAnUninterruptedViewCanRepeatAnInitialBusyRead() {
    let busy = Inspection.ReadFailure(
      attribute: "AXWindows", status: AXError.cannotComplete.rawValue)
    XCTAssertTrue(busy.mayRepeatObservation(after: 0, submitted: 0, current: true))
    XCTAssertFalse(busy.mayRepeatObservation(after: 0, submitted: 1, current: true))
    XCTAssertFalse(busy.mayRepeatObservation(after: 1, submitted: 1, current: true))
    XCTAssertFalse(busy.mayRepeatObservation(after: 0, submitted: 0, current: false))
    let denied = Inspection.ReadFailure(
      attribute: "AXWindows", status: AXError.apiDisabled.rawValue)
    XCTAssertFalse(denied.mayRepeatObservation(after: 0, submitted: 0, current: true))
  }

  func testTeachingTimeoutDiscardsBothSidesButPermissionErrorsRemainTerminal() throws {
    var calls = 0
    func fail(_ attempts: Set<Int>, status: AXError = .cannotComplete) throws -> Int {
      calls += 1
      if attempts.contains(calls) {
        throw Inspection.ReadFailure(attribute: "AXWindows", status: status.rawValue)
      }
      return calls
    }
    let pair = try Inspection.teachingPair(stillTeaching: { true }, read: { try fail([2]) })
    XCTAssertEqual(pair.0, 3)
    XCTAssertEqual(pair.1, 4)
    calls = 0
    XCTAssertThrowsError(
      try Inspection.teachingPair(stillTeaching: { true }, read: { try fail([1, 2]) }))
    XCTAssertEqual(calls, 2)
    calls = 0
    XCTAssertThrowsError(
      try Inspection.teachingPair(stillTeaching: { false }, read: { try fail([1]) }))
    XCTAssertEqual(calls, 1)
    calls = 0
    XCTAssertThrowsError(
      try Inspection.teachingPair(
        stillTeaching: { true }, read: { try fail([1], status: .apiDisabled) }))
    XCTAssertEqual(calls, 1)
  }
}
