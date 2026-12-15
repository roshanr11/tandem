import BarCore
import XCTest

final class VoiceCheckTests: XCTestCase {
  func testPracticeNeedsFinalCorrectedWordsAndANameToResume() {
    var check = VoiceCheck(handsFree: false)
    XCTAssertEqual(
      check.hear(id: "1", revision: 1, text: "show me saturation", final: true), .repeatStep)
    XCTAssertTrue(check.retry)
    XCTAssertEqual(
      check.hear(id: "2", revision: 1, text: "Tandem, show me saturation", final: false),
      .listening)
    XCTAssertEqual(
      check.hear(id: "2", revision: 2, text: "Tandem, show me lightness", final: true),
      .repeatStep)
    XCTAssertEqual(check.hear(id: "2", revision: 3, text: "Disconnect", final: true), .listening)
    XCTAssertEqual(check.text, "Tandem, show me lightness")
    XCTAssertEqual(
      check.hear(id: "3", revision: 1, text: "Hey tandem show me saturation.", final: true),
      .next)
    XCTAssertEqual(check.step, .there)
    XCTAssertFalse(check.retry)
    XCTAssertEqual(check.hear(id: "4", revision: 1, text: "right there", final: true), .next)
    XCTAssertEqual(check.hear(id: "5", revision: 1, text: "stop", final: true), .next)
    XCTAssertEqual(check.hear(id: "6", revision: 1, text: "resume now", final: true), .repeatStep)
    XCTAssertEqual(
      check.hear(id: "7", revision: 1, text: "Tandem resume", final: true), .repeatStep)
    XCTAssertEqual(
      check.hear(id: "8", revision: 1, text: "Tandem resume now", final: true), .next)
    XCTAssertEqual(check.hear(id: "9", revision: 1, text: "disconnect", final: true), .finished)
  }

  func testEitherPermissionCanBlockListening() {
    for speech in VoiceReadiness.Access.allCases {
      for mic in VoiceReadiness.Access.allCases {
        let status = VoiceReadiness(speech: speech, microphone: mic)
        let both = [speech, mic]
        if both.contains(.restricted) {
          XCTAssertFalse(status.canAsk)
          XCTAssertTrue(status.note.contains("restricted"))
        } else if both.contains(.denied) {
          XCTAssertFalse(status.canAsk)
          XCTAssertTrue(
            status.note.contains(speech == .denied ? "Speech Recognition" : "Microphone"))
        } else {
          XCTAssertTrue(status.canAsk)
          XCTAssertTrue(status.note.contains(both.contains(.firstUse) ? "ask" : "Start listening"))
        }
      }
    }
  }

  func testExitAtAnyTimeAndOverlappingSpeech() {
    var check = VoiceCheck(handsFree: true)
    XCTAssertEqual(check.hear(id: "1", revision: 1, text: check.phrase, final: true), .next)
    check.overlap()
    XCTAssertEqual(check.text, "")
    XCTAssertTrue(check.retry)
    XCTAssertEqual(check.step, .there)
    XCTAssertEqual(check.hear(id: "2", revision: 1, text: "disconnect", final: false), .listening)
    XCTAssertEqual(check.hear(id: "2", revision: 2, text: "disconnect", final: true), .closed)
    XCTAssertEqual(check.hear(id: "3", revision: 1, text: "mute", final: true), .closed)
  }

  func testDisplayedPhrasesCompleteBothModes() {
    for mode in [true, false] {
      var check = VoiceCheck(handsFree: mode)
      let phrases = check.phrases
      XCTAssertEqual(phrases.count, 5)
      for step in VoiceCheck.Step.allCases {
        XCTAssertEqual(phrases[step.rawValue], check.phrase)
        XCTAssertEqual(step, check.step)
        XCTAssertFalse(check.explanation.isEmpty)
        let result = check.hear(
          id: String(step.rawValue), revision: 1, text: check.phrase, final: true)
        XCTAssertEqual(result, step == .leave ? .finished : .next)
      }
    }
  }
}
