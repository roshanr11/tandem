import XCTest

@testable import BarCore

final class SampleOfferTests: XCTestCase {
  private let shown: [String: Any] = [
    "active": true, "name": "Exposure", "token": String(repeating: "ab", count: 16),
    "earlier": -1.25, "later": -1.0, "current": 0,
  ]

  func testOnlyTheSideAndExactBindingTravelBack() throws {
    let raw = try JSONSerialization.data(withJSONObject: shown)
    let wire = try XCTUnwrap(try JSONSerialization.jsonObject(with: raw) as? [String: Any])
    let card = try XCTUnwrap(SampleOffer(wire))
    XCTAssertEqual(card.options.map(\.title), ["Earlier  -1.25", "Later  -1", "Keep  0"])
    for choice in card.options {
      let packet = try XCTUnwrap(card.packet(choice))
      XCTAssertEqual(Set(packet.keys), ["type", "token", "choice"])
      XCTAssertEqual(packet["choice"] as? String, choice.id)
      XCTAssertEqual(packet["token"] as? String, card.token)
    }
    var one = shown
    one.removeValue(forKey: "later")
    let pair = try XCTUnwrap(SampleOffer(one))
    XCTAssertEqual(pair.options.map(\.id), ["earlier", "keep"])
    XCTAssertNil(pair.packet(card.options[1]))
  }

  func testNoActionsFromCorruptedOrStaleLabels() {
    let bad: [(String, Any)] = [
      ("active", false), ("active", 1), ("name", " "), ("name", "Color\nPlace"),
      ("name", "Color\u{202e}"), ("earlier", true), ("token", "001122"),
      ("token", String(repeating: "g", count: 32)), ("current", Double.nan),
      ("later", 0.0), ("later", -1.25), ("earlier", "10"), ("later", Double.infinity),
    ]
    for (key, value) in bad {
      var invalid = shown
      invalid[key] = value
      XCTAssertNil(SampleOffer(invalid), key)
    }
    var empty = shown
    empty.removeValue(forKey: "earlier")
    empty.removeValue(forKey: "later")
    XCTAssertNil(SampleOffer(empty))
  }
}
