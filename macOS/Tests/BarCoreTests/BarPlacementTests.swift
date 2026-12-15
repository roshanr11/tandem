import Foundation
import XCTest

@testable import BarCore

#if canImport(CoreGraphics)
  import CoreGraphics
#endif

final class BarPlacementTests: XCTestCase {
  let work = CGRect(x: -1390, y: -73, width: 1370, height: 826)

  func testGuideAndTranscriptGrowthKeepTheStopCorner() {
    for top in [true, false] {
      let initial = CGRect(
        x: -1240, y: top ? work.maxY - 236 : work.minY + 16, width: 582, height: 236)
      var frame = initial
      for height in [405.5, 299, 580, 255, 433.5, 249] {
        frame = BarPlacement.fit(
          size: CGSize(width: 582, height: height), previous: frame, work: work, top: top)
        XCTAssertEqual(frame.maxX, initial.maxX)
        XCTAssertEqual(top ? frame.maxY : frame.minY, top ? initial.maxY : initial.minY)
        XCTAssertTrue(work.contains(frame))
      }
    }
  }

  func testOnlyMoveWhenItWillUncoverTheControl() throws {
    let frame = BarPlacement.fit(
      size: CGSize(width: 582, height: 332), previous: nil, work: work, top: false)
    XCTAssertNil(BarPlacement.avoiding(work, panel: frame, work: work))
    XCTAssertNil(
      BarPlacement.avoiding(
        CGRect(x: -200, y: 511, width: 85, height: 25),
        panel: frame, work: work))
    let slider = CGRect(x: frame.maxX - 96, y: 180, width: 224, height: 48)
    let shifted = try XCTUnwrap(BarPlacement.avoiding(slider, panel: frame, work: work))
    XCTAssertTrue(shifted.intersection(slider).isEmpty)
    XCTAssertEqual(shifted.minY, frame.minY)
    XCTAssertTrue(work.contains(shifted))
    let wide = CGRect(x: work.minX, y: 40, width: work.width, height: 200)
    let flipped = try XCTUnwrap(BarPlacement.avoiding(wide, panel: frame, work: work))
    XCTAssertTrue(flipped.intersection(wide).isEmpty)
    XCTAssertEqual(flipped.maxY, work.maxY)
  }

  func testFitBesideDocumentAndKeepStopVisible() throws {
    // The hosted TextEdit layout left a 227-point strip next to the
    // field, too little room for the 263-point regular connected bar.
    for top in [false, true] {
      for strip in [166.0, 172.5, 227.0, 283.0] {
        let target = CGRect(
          x: work.minX + 287, y: top ? work.minY : work.minY + strip,
          width: work.width - 390, height: work.height - strip)
        let room = try XCTUnwrap(BarPlacement.clearHeight(beside: target, width: 582, work: work))
        XCTAssertEqual(room, strip.rounded(.down))
        let initial = CGRect(x: work.midX - 291, y: work.midY - 50, width: 582, height: room)
        let clear = try XCTUnwrap(BarPlacement.avoiding(target, panel: initial, work: work))
        XCTAssertTrue(clear.intersection(target).isEmpty)
        XCTAssertTrue(work.contains(clear))
      }
    }
    let left = CGRect(x: work.minX, y: work.minY, width: work.width - 582, height: work.height)
    XCTAssertEqual(BarPlacement.clearHeight(beside: left, width: 582, work: work), work.height)
    XCTAssertNil(BarPlacement.clearHeight(beside: left, width: 680, work: work))
    XCTAssertNil(BarPlacement.clearHeight(beside: work, width: 582, work: work))
  }

  func testSmallerDisplayCanRecoverAWindowMovedOffscreen() {
    let result = BarPlacement.fit(
      size: CGSize(width: 680, height: 810),
      previous: CGRect(x: 3400, y: 2100, width: 582, height: 300),
      work: work, top: true)
    XCTAssertTrue(work.contains(result))
    XCTAssertEqual(result.maxX, work.maxX)
    XCTAssertEqual(result.maxY, work.maxY)
  }
}
