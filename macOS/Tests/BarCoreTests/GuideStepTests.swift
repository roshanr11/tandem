import XCTest

@testable import BarCore

final class GuideStepTests: XCTestCase {
  let valid: [String: Any] = [
    "number": 1, "total": 2, "active": true, "advice": "Move Warmth up a little.",
    "from_model": false, "applied": false, "goal": "Make the photo warmer",
    "edit": "Warmth  6 → 7", "token": String(repeating: "a", count: 32),
  ]

  func testDisplaysProgressAndLiteralGoal() throws {
    let step = try XCTUnwrap(GuideStep(valid))
    XCTAssertEqual(step.heading, "Step 1 of 2")
    XCTAssertFalse(step.last)
    XCTAssertEqual(GuideStep.request("  Lift the shadows "), "Guide me through Lift the shadows")
    XCTAssertEqual(GuideStep.request("How do I crop this?"), "How do I crop this?")
    XCTAssertEqual(GuideStep.request("please help me edit this"), "please help me edit this")
    XCTAssertEqual(GuideStep.request(" "), "")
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
