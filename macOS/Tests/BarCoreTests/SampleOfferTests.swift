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

extension SampleOfferTests {
  func testLocalPictureAlternativesCanBeIllustratedWithoutIssuingAChoice() throws {
    var sample = shown
    sample["picture_frame"] = 18
    sample["earlier"] = -2
    let card = try XCTUnwrap(SampleOffer(sample))
    for (index, value) in [-2, -1].enumerated() {
      let option = card.options[index]
      let comparison = try XCTUnwrap(card.preview(option))
      XCTAssertEqual(comparison.control, .exposure)
      XCTAssertEqual(comparison.frame, 18)
      XCTAssertEqual(comparison.before, 0)
      XCTAssertEqual(comparison.after, value)
      XCTAssertEqual(Set(try XCTUnwrap(card.packet(option)).keys), ["type", "token", "choice"])
    }
    XCTAssertNil(card.preview(card.options[2]))
    let plain = try XCTUnwrap(SampleOffer(shown))
    XCTAssertNil(plain.preview(plain.options[1]))
    XCTAssertNil(card.preview(plain.options[0]))
  }

  func testNoPictureComparisonWithInvalidOrOutOfRangeInputs() throws {
    for value in [0, -1, true, 2.3, "10", Double.nan, Double(Int32.max) + 1] as [Any] {
      var sample = shown
      sample["picture_frame"] = value
      XCTAssertNil(SampleOffer(sample))
    }
    for (key, value) in [
      ("name", "Contrast"), ("earlier", -2.1), ("earlier", 4),
      ("current", -4), ("earlier", 1_000_000),
    ] as [(String, Any)] {
      var sample = shown
      sample["picture_frame"] = 8
      sample[key] = value
      let card = try XCTUnwrap(SampleOffer(sample))
      XCTAssertNil(card.preview(card.options[0]))
    }
    var wide = shown
    wide["name"] = "Warmth"
    wide["picture_frame"] = 2
    wide["earlier"] = 6
    let card = try XCTUnwrap(SampleOffer(wide))
    XCTAssertNil(card.preview(card.options[0]))
  }
}
