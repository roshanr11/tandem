import XCTest
#if canImport(CoreGraphics)
  import CoreGraphics
#endif

@testable import BarCore

final class PointerRestTests: XCTestCase {
  // Secondary display to the left, above a 900-point primary. No density multiplier.
  let area = CGRect(x: -1100, y: 10, width: 1100, height: 1300)
  let clear = CGRect(x: -820, y: 45, width: 550, height: 620)

  func point(
    _ pad: CGRect = CGRect(x: -1000, y: 1090, width: 84, height: 84),
    armed: Bool = false, buttons: Int = 0, phase: Phase = .teaching,
    windows: [CGRect]? = nil
  ) -> CGPoint? {
    PointerRest.position(
      pad: pad, visibleScreen: area, mainTop: 900,
      selected: windows ?? [clear], phase: phase, active: armed, buttons: buttons)
  }

  func testLogicalCoordinates() {
    XCTAssertEqual(point(), CGPoint(x: -958, y: -232))
    XCTAssertEqual(point(phase: .paused), point())
    XCTAssertNil(point(CGRect(x: -1000, y: 1290, width: 84, height: 84)))
    XCTAssertNil(point(CGRect(x: -1000, y: 1000, width: 74, height: 80)))
    XCTAssertNil(point(.null))
  }

  func testEntireMarginMustBeClearOfEverySelection() {
    XCTAssertNil(point(windows: []))
    XCTAssertNil(point(windows: [clear, .null]))
    XCTAssertNil(point(windows: [clear, CGRect(x: -912, y: -233, width: 20, height: 20)]))
    XCTAssertNil(point(windows: [CGRect(x: -960, y: -250, width: 30, height: 30), clear]))
    XCTAssertNotNil(point(windows: [clear, CGRect(x: -904, y: -230, width: 20, height: 20)]))
  }

  func testOnlyAtRestWithAllButtonsReleased() {
    for phase in Phase.allCases where phase != .paused && phase != .teaching {
      XCTAssertNil(point(phase: phase))
    }
    XCTAssertNil(point(armed: true))
    for mask in [1, 2, 4, 5, 16] { XCTAssertNil(point(buttons: mask)) }
  }
}
