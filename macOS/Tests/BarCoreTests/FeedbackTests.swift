import BarCore
import XCTest
#if canImport(CoreGraphics)
  import CoreGraphics
#endif

final class FeedbackTests: XCTestCase {
  func testQuietByDefaultWhileListening() {
    XCTAssertFalse(Feedback.allowed(mic: true, headphones: false))
    XCTAssertTrue(Feedback.allowed(mic: false, headphones: false))
    XCTAssertTrue(Feedback.allowed(mic: true, headphones: true))
  }

  func testAnnouncementsHaveNoReplyTextOrAutomaticClarificationLoop() {
    for status in ["Superseded", "ignored", "shown", "Tandem, resume now", "listening"] {
      XCTAssertNil(Feedback.reply(status: status, listening: false))
    }
    XCTAssertNil(Feedback.reply(status: "question", listening: true))
    XCTAssertNil(Feedback.reply(status: "held", listening: true))
    XCTAssertNil(Feedback.reply(status: "uncertain", listening: true))
    XCTAssertNotNil(Feedback.reply(status: "question", listening: false))
    XCTAssertEqual(Feedback.reply(status: "verified", listening: true), "Result verified.")
    XCTAssertNil(Feedback.transition(from: .paused, to: .paused))
    XCTAssertNil(Feedback.transition(from: .working, to: .teaching))
    XCTAssertNotNil(Feedback.transition(from: .review, to: .paused))
  }

  func testMarkerUsesOnlyWindowRelativeGeometry() {
    let window = CGRect(x: -2100, y: -400, width: 900, height: 780)
    let cue = CGRect(x: -2000, y: -390, width: 88, height: 30)
    XCTAssertEqual(
      Feedback.marker(rect: cue, in: window, provisional: false), "Marker, top left.")
    XCTAssertNil(Feedback.marker(rect: cue, in: window, provisional: true))
    XCTAssertNil(
      Feedback.marker(rect: cue.offsetBy(dx: -180, dy: 0), in: window, provisional: false))
    XCTAssertNil(Feedback.marker(rect: .zero, in: window, provisional: false))
    XCTAssertNil(Feedback.marker(rect: cue, in: .infinite, provisional: false))
    XCTAssertEqual(
      Feedback.marker(rect: cue.offsetBy(dx: 600, dy: 650), in: window, provisional: false),
      "Marker, lower right.")
  }

  func testNoLocalMotionOrAuthorityCommandsInStatus() {
    var notices: [String] = []
    for status in [
      "verified", "stopped", "cleared", "held", "question", "uncertain", "observed", "pace",
    ] {
      notices.append(Feedback.reply(status: status, listening: false)!)
    }
    for to in Phase.allCases {
      if let word = Feedback.transition(from: .ready, to: to) { notices.append(word) }
    }
    for text in notices {
      XCTAssertFalse(LocalCue.named(text))
      XCTAssertEqual(LocalCue.from(text, moving: true), .none)
    }
  }
}
