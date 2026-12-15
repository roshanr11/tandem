import BarCore
import XCTest

final class PositionTests: XCTestCase {
  func testCountsScalarsAtBothSidesOfASurrogatePair() {
    let text = "A🌄b\u{301}"
    let expected: [Int?] = [0, 1, nil, 2, 3, 4]
    for (i, result) in expected.enumerated() {
      XCTAssertEqual(DocumentPosition.caret(in: text, start: i, length: 0), result)
    }
    XCTAssertEqual(DocumentPosition.caret(in: text, start: 1, length: 2), 1)
    XCTAssertNil(DocumentPosition.caret(in: text, start: 1, length: 1))
    XCTAssertNil(DocumentPosition.caret(in: text, start: 2, length: 1))
  }

  func testOnlyValidPositionsInCurrentContent() {
    XCTAssertEqual(DocumentPosition.caret(in: "", start: 0, length: 0), 0)
    for (start, length) in [
      (-1, 0), (2, -1), (4, 0), (0, 4), (2, 2), (Int.max, 1), (1, Int.max), (Int.min, Int.min),
    ] {
      XCTAssertNil(DocumentPosition.caret(in: "abc", start: start, length: length))
    }
  }
}
