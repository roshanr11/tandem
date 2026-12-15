import AppKit
import BarCore
import PictureKit
import XCTest

@testable import Aftertouch

extension FirstRunTests {
  @MainActor func testEditedQuestionUsesTeachingOnceWithoutStartingTheMic() async throws {
    let env = ProcessInfo.processInfo.environment
    guard env["GITHUB_ACTIONS"] == "true", env["RUNNER_ENVIRONMENT"] == "github-hosted",
      env["RUNNER_OS"] == "macOS", env["TANDEM_UI_CHECK"] == "1",
      let runtime = env["AFTERTOUCH_PYTHON"]
    else { throw XCTSkip("Use a disposable Mac with a window server.") }
    _ = NSApplication.shared
    let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent(
        "Art/Point-Reyes.png")
    let lesson = try await PictureLesson(url: file)
    let studio = Studio(runtime: runtime)
    let panels = Panels(studio)
    defer {
      report(studio)
      studio.quit()
      panels.clear()
      panels.window.orderOut(nil)
    }
    let access = Voice.permissions()
    XCTAssertFalse(studio.canAskOnce)
    panels.show(focus: false)
    studio.startPicture(lesson)
    try await until { studio.canAskOnce && lesson.rows?.window != nil }
    let budget = studio.remaining
    #if DEBUG
      var starts = 0
      studio.beforeMicrophoneRequest = {
        starts += 1
        throw VoiceProblem.device
      }
      // The veto runs before asking the OS for any permission.
      studio.askOnce()
      XCTAssertTrue(studio.enablingVoice)
      studio.discardQuestion()
      try await Task.sleep(for: .milliseconds(100))
      XCTAssertEqual(starts, 0)
      XCTAssertNil(studio.spokenQuestion)
      studio.askOnce()
      try await until { !studio.enablingVoice }
      XCTAssertEqual(starts, 1)
      XCTAssertEqual(studio.voiceNotice, VoiceProblem.device.message)
      XCTAssertTrue(studio.canAskOnce)
      XCTAssertNil(studio.spokenQuestion)
    #endif

    // Only the recognizer result is supplied here. No microphone, system
    // grant, phrase or window content from the host enters the fixture.
    @MainActor func review() throws -> SpokenQuestion {
      var question = try XCTUnwrap(studio.reserveQuestion())
      let ns = DispatchTime.now().uptimeNanoseconds
      question.listen(at: ns)
      XCTAssertEqual(
        question.hear(
          id: "test", revision: 1, start: ns, end: ns + 1, final: false,
          text: "How can I make it"), .waiting)
      XCTAssertNil(question.reviewedRequest(for: question.id))
      XCTAssertEqual(
        question.hear(
          id: "test", revision: 2, start: ns, end: ns + 2, final: true,
          text: "How can I make it cooler?"), .review)
      studio.reviewQuestion(question)
      XCTAssertEqual(studio.spokenQuestion, question)
      return question
    }

    let abandoned = try review()
    studio.discardQuestion()
    let question = try review()
    studio.enable()
    studio.editQuestion("How do I make the picture warmer?", id: question.id)
    studio.submitQuestion(abandoned.id)
    try await Task.sleep(for: .milliseconds(300))
    XCTAssertEqual(studio.spokenQuestion?.text, "How do I make the picture warmer?")
    XCTAssertEqual(studio.remaining, budget)
    XCTAssertTrue(studio.teaching)
    XCTAssertFalse(studio.microphone || studio.enablingVoice || studio.draft.active)
    XCTAssertNil(studio.guide)
    XCTAssertNil(lesson.highlighted)
    XCTAssertEqual(lesson.revision, 0)
    #if DEBUG
      XCTAssertFalse(studio.armed)
      XCTAssertEqual(studio.serial, 0)
    #endif

    // Cache only our own view of the built-in practice question, before
    // sending. No desktop or third-party application images are collected.
    var preview: NSBitmapImageRep?
    if env["RUNNER_TEMP"] != nil, let view = panels.window.contentView,
      studio.lesson === lesson, studio.activeScope == "Point Reyes · In Tandem",
      studio.activePlannerName == "Local commands", !studio.remoteActive, !studio.microphone
    {
      let bitmap = try XCTUnwrap(view.bitmapImageRepForCachingDisplay(in: view.bounds))
      view.cacheDisplay(in: view.bounds, to: bitmap)
      preview = bitmap
    }
    studio.submitQuestion(question.id)
    studio.submitQuestion(question.id)
    try await until {
      studio.guide != nil && lesson.highlighted == .warmth && studio.phase == .teaching
    }
    XCTAssertNil(studio.spokenQuestion)
    XCTAssertEqual(studio.remaining, budget - 1)
    XCTAssertEqual(studio.guide?.edit, "")
    XCTAssertEqual(studio.guide?.token, "")
    XCTAssertEqual(lesson.revision, 0)
    studio.advanceGuide("end guide")
    try await until { studio.detail == "Guide closed." && studio.canAskOnce }
    let stopped = try review()
    studio.stop()
    studio.reviewQuestion(stopped)
    studio.submitQuestion(stopped.id)
    try await until { studio.phase == .paused }
    XCTAssertFalse(studio.canAskOnce)
    XCTAssertNil(studio.spokenQuestion)
    XCTAssertEqual(studio.remaining, budget - 1)
    XCTAssertEqual(lesson.revision, 0)
    studio.disconnect()
    XCTAssertEqual(Voice.permissions(), access)
    XCTAssertFalse(studio.microphone || studio.enablingVoice)
    XCTAssertNil(studio.spokenQuestion)
    if let preview, let root = env["RUNNER_TEMP"] {
      let bytes = try XCTUnwrap(preview.representation(using: .png, properties: [:]))
      let folder = URL(fileURLWithPath: root).appendingPathComponent("tandem-ui")
      try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
      try bytes.write(to: folder.appendingPathComponent("inside-question.png"))
    }
    print(
      "Mac check | edited question guided once, duplicate and stopped drafts inert, microphone off")
  }
}
