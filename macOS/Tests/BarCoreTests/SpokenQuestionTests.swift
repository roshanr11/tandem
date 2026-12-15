import XCTest

@testable import BarCore

final class SpokenQuestionTests: XCTestCase {
  private func active() -> SpokenQuestion {
    var q = SpokenQuestion(window: "a", fence: 2, opened: 100)
    q.listen(at: 160)
    return q
  }

  private func hear(
    _ q: inout SpokenQuestion, _ text: String, final: Bool = true, revision: Int = 1,
    start: UInt64 = 170, end: UInt64 = 300, id: String = "u"
  ) -> SpokenQuestion.Result {
    q.hear(id: id, revision: revision, start: start, end: end, final: final, text: text)
  }

  func testOnlyReviewedWordsFromTheCurrentQuestionCanBecomeAGuide() {
    var q = active()
    XCTAssertNil(q.reviewedRequest(for: q.id))
    q.edit("enable editing")
    XCTAssertTrue(q.text.isEmpty)
    XCTAssertEqual(hear(&q, "Tandem, make it", final: false), .waiting)
    XCTAssertEqual(q.text, "make it")
    XCTAssertNil(q.reviewedRequest(for: q.id))
    XCTAssertEqual(hear(&q, "make it brighter", revision: 2), .review)
    XCTAssertEqual(q.stage, .review)
    XCTAssertNil(q.reviewedRequest(for: UUID()))
    XCTAssertEqual(q.reviewedRequest(for: q.id), "Help me make it brighter")
    q.edit("How do I make the sky less orange?")
    XCTAssertEqual(q.reviewedRequest(for: q.id), q.text)
    XCTAssertEqual(hear(&q, "click apply", revision: 3), .waiting)
    XCTAssertEqual(q.text, "How do I make the sky less orange?")
  }

  func testLocalCuesRetireTheEntireIntervalEvenOnTheFirstPartial() {
    for (words, result) in [
      ("Tandem stop", SpokenQuestion.Result.stop), ("stop now", .stop),
      ("please pause", .pause), ("disconnect", .disconnect), ("end session", .disconnect),
      ("Cancel task", .discard), ("my turn", .discard), ("mute", .discard),
      ("Tandem resume now", .discard),
    ] {
      var q = active()
      XCTAssertEqual(hear(&q, words, final: false), result, words)
      XCTAssertEqual(hear(&q, "now try again", revision: 2), .waiting)
      XCTAssertNil(q.reviewedRequest(for: q.id))
      XCTAssertTrue(q.text.isEmpty)
    }
  }

  func testRejectLateSplitAndSupersededIntervals() {
    for fault in ["stale", "overlap", "order", "negative", "deadline", "duration", "start"] {
      var q = active()
      let words = fault == "negative" ? "don't lower" : "how do I"
      XCTAssertEqual(hear(&q, words, final: false), .waiting)
      XCTAssertEqual(
        hear(
          &q, "lower the brightness", revision: fault == "order" ? 1 : 2,
          start: fault == "stale" ? 50 : fault == "start" ? 180 : 170,
          end: fault == "deadline"
            ? 160 + SpokenQuestion.duration : fault == "duration" ? 100 : 500,
          id: fault == "overlap" ? "v" : "u"),
        .discard, fault)
      XCTAssertNil(q.reviewedRequest(for: q.id))
      XCTAssertTrue(q.text.isEmpty)
    }
    let idle = active()
    XCTAssertFalse(idle.expired(at: 159 + SpokenQuestion.duration))
    XCTAssertTrue(idle.expired(at: 160 + SpokenQuestion.duration))
  }

  func testTheReviewIsAQuestionEvenForWordsThatLookLikeAnInstruction() {
    var q = active()
    XCTAssertEqual(hear(&q, "apply once"), .review)
    XCTAssertEqual(q.reviewedRequest(for: q.id), "Help me apply once")
    for text in [
      "stop", "my turn", "resume", "cancel", "mute", "\n", "two\nlines",
      String(repeating: "a", count: SpokenQuestion.limit + 1),
    ] {
      q.edit(text)
      XCTAssertNil(q.reviewedRequest(for: q.id))
    }
    q.edit("show me saturation")
    XCTAssertEqual(q.reviewedRequest(for: q.id), "Help me show me saturation")
    q.edit("please tell me how to add two numbers")
    XCTAssertEqual(q.reviewedRequest(for: q.id), q.text)
  }
}
