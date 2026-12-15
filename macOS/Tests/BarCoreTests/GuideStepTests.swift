import XCTest

@testable import BarCore

final class GuideStepTests: XCTestCase {
  let valid: [String: Any] = [
    "number": 1, "total": 2, "active": true, "advice": "Move Warmth up a little.",
    "from_model": false, "applied": false, "goal": "Make the photo warmer",
    "edit": "Warmth  6 → 7", "token": String(repeating: "a", count: 32),
  ]

  func testLocalPictureMatchesTheExactDisplayedEdit() throws {
    let fields: [String: Any] = ["frame": 4, "name": "Warmth", "before": 6, "after": 7]
    func step(_ data: [String: Any]) -> GuideStep? {
      var packet = valid
      packet["picture"] = data
      return GuideStep(packet)
    }
    let display = try XCTUnwrap(step(fields)?.picture)
    XCTAssertEqual(display.control, .warmth)
    XCTAssertEqual(display.before, 6)
    XCTAssertEqual(display.after, 7)
    XCTAssertEqual(display.frame, 4)
    XCTAssertNil(GuideStep(valid)?.picture)
    let invalid: [[String: Any]] = [
      ["name": "Exposure"], ["name": "Warmth\n"], ["frame": 0], ["frame": true],
      ["before": "6"], ["before": 6.1], ["after": 6], ["after": 8],
      ["after": Double.infinity], ["image": "ignored"],
    ]
    for problem in invalid { XCTAssertNil(step(fields.merging(problem) { _, v in v })) }
    for change in [
      ["edit": "Warmth  6 → 8"], ["edit": "", "token": ""], ["edit": "Warmth  7 → 6"],
    ] {
      var altered = valid
      altered["picture"] = fields
      XCTAssertNil(GuideStep(altered.merging(change) { _, v in v }))
    }
    XCTAssertNil(
      PictureProposal(
        ["frame": 1, "name": "Exposure", "before": 0, "after": 4], edit: "Exposure  0 → 4"))
    XCTAssertNil(
      PictureProposal(
        ["frame": 1, "name": "Warmth", "before": 0, "after": 6], edit: "Warmth  0 → 6"))
    XCTAssertNil(
      PictureProposal(
        ["frame": 1, "name": "Exposure", "before": 0, "after": true], edit: "Exposure  0 → 1"))
  }

  func testDisplaysProgressAndLiteralGoal() throws {
    let step = try XCTUnwrap(GuideStep(valid))
    XCTAssertEqual(step.heading, "Step 1 of 2")
    XCTAssertFalse(step.last)
    XCTAssertEqual(GuideStep.request("  Lift the shadows "), "Help me Lift the shadows")
    XCTAssertEqual(GuideStep.request("How do I crop this?"), "How do I crop this?")
    XCTAssertEqual(GuideStep.request("please help me edit this"), "please help me edit this")
    XCTAssertEqual(GuideStep.request(" "), "")
    for intro in [
      "Teach me how to", "What do I use to", "Which tool should I use to", "How would I",
    ] {
      let question = intro + " add captions?"
      XCTAssertEqual(GuideStep.request(question), question)
    }
  }

  func testQuestionCannotOfferAnEditAndLateRepliesKeepTheirMeaning() throws {
    let question = valid.merging(["question": true, "token": "", "edit": ""]) { _, v in v }
    let step = try XCTUnwrap(GuideStep(question))
    XCTAssertTrue(step.question)
    XCTAssertEqual(step.heading, "Your turn")
    XCTAssertEqual(
      GuideStep.reply("  make the letters larger  "), "Reply to guide make the letters larger")
    XCTAssertEqual(GuideStep.reply("I mean the margins"), "I mean the margins")
    XCTAssertEqual(GuideStep.reply("Reply to guide yes"), "Reply to guide yes")
    XCTAssertEqual(GuideStep.reply(" "), "")
    XCTAssertNil(GuideStep(valid.merging(["question": true]) { _, v in v }))
    for field in [["applied": true], ["tour": true]] {
      XCTAssertNil(GuideStep(question.merging(field) { _, v in v }))
    }
  }

  func testTopicsAreOnlyForOneQuestionAndOnlyReturnTheirPosition() throws {
    let question = valid.merging(["question": true, "token": "", "edit": ""]) { _, v in v }
    let id = String(repeating: "f", count: 32)
    let names = ["Light or dark", "Color intensity", "Warm or cool"]
    let menu: [String: Any] = ["id": id, "titles": names]
    func check(_ data: [String: Any]) -> GuideStep? {
      var packet = question
      packet["explore"] = data
      return GuideStep(packet)
    }
    let step = try XCTUnwrap(check(menu))
    let topics = try XCTUnwrap(step.topics)
    XCTAssertEqual(step.heading, "Explore")
    XCTAssertTrue(step.token.isEmpty && step.edit.isEmpty)
    XCTAssertEqual(topics.titles, names)
    let request = try XCTUnwrap(topics.request(at: 2))
    XCTAssertEqual(request.count, 3)
    XCTAssertEqual(request["type"] as? String, "show_option")
    XCTAssertEqual(request["number"] as? Int, 3)
    XCTAssertEqual(request["id"] as? String, id)
    XCTAssertNil(topics.request(at: -1))
    XCTAssertNil(topics.request(at: 3))
    XCTAssertNil(GuideStep(valid.merging(["explore": menu]) { _, v in v }))
    let invalid: [[String: Any]] = [
      ["id": id + "\n"], ["id": "x"], ["extra": "command"], ["titles": []],
      ["titles": ["Low", "Low"]], ["titles": ["Button"]], ["titles": names + ["Too many"]],
      ["titles": ["A\nB", "Low"]], ["titles": ["One", "Two."]],
      ["titles": ["One", "Really very very long title"]], ["titles": ["Name", 7]],
    ]
    for fields in invalid { XCTAssertNil(check(menu.merging(fields) { _, v in v })) }
  }

  func testAWindowTourHasNoEditOrProviderReply() throws {
    let record = valid.merging(["tour": true, "token": "", "edit": ""]) { _, new in new }
    let step = try XCTUnwrap(GuideStep(record))
    XCTAssertTrue(step.tour)
    XCTAssertFalse(step.last)
    XCTAssertEqual(step.heading, "Control 1 of 2")
    for field in [["from_model": true], ["applied": true]] {
      XCTAssertNil(GuideStep(record.merging(field) { _, new in new }))
    }
    XCTAssertNil(GuideStep(valid.merging(["tour": true]) { _, new in new }))
    XCTAssertNil(GuideStep(record.merging(["total": 0]) { _, new in new }))
  }

  func testLocalValueReadingsCannotBecomeActions() throws {
    let line = "Warmth moved from 0 to 1."
    let manual = valid.merging(["token": "", "edit": "", "reading": line]) { _, v in v }
    let step = try XCTUnwrap(GuideStep(manual))
    XCTAssertFalse(step.applied)
    XCTAssertEqual(step.reading, line)
    XCTAssertNil(GuideStep(valid.merging(["reading": line]) { _, v in v }))
    let invalid: [[String: Any]] = [
      ["question": true], ["tour": true], ["from_model": true], ["applied": true],
      ["reading": 7], ["reading": "bad\nvalue"], ["reading": String(repeating: "a", count: 181)],
    ]
    for field in invalid { XCTAssertNil(GuideStep(manual.merging(field) { _, v in v })) }
  }

  func testNeverAcceptsEditFromUntrustedAdviceOrMalformedPacket() {
    let invalid: [[String: Any]] = [
      ["active": false], ["from_model": true], ["applied": true], ["token": ""],
      ["token": String(repeating: "A", count: 32)], ["number": 9], ["total": 9],
      ["edit": "short\nother action"], ["edit": ""], ["number": 3, "total": 2],
    ]
    for item in invalid { XCTAssertNil(GuideStep(valid.merging(item) { _, v in v })) }
    XCTAssertNil(GuideStep(["active": false]))
    let manual = valid.merging(["from_model": true, "token": "", "edit": ""]) { _, v in v }
    XCTAssertNotNil(GuideStep(manual))
  }
}
