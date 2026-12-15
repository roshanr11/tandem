import BarCore
import Foundation
import XCTest

#if canImport(CoreGraphics)
  import CoreGraphics
#endif

final class VisibilityTests: XCTestCase {
  func testDockSurfaceNeedsIndependentEvidenceAndAnUnobstructedWorkArea() throws {
    let screen = CGRect(x: -1280, y: 0, width: 1280, height: 800)
    let work = screen.insetBy(dx: 0, dy: 40)
    let field = CGRect(x: -800, y: 600, width: 85, height: 22)
    let dock = try XCTUnwrap(DockSurface(pid: 42, level: 20, screen: screen, work: work))
    let target = VisibleLayer(window: 65, pid: 53, bounds: screen, alpha: 1)
    let full = VisibleLayer(window: 3, pid: 42, bounds: screen, alpha: 1, level: 20)
    let unrelated = VisibleLayer(window: 4, pid: 78, bounds: screen, alpha: 1, level: 20)
    let popup = VisibleLayer(window: 5, pid: 42, bounds: work, alpha: 1, level: 20)
    let other = VisibleLayer(window: 6, pid: 42, bounds: screen, alpha: 1, level: 21)
    func visible(_ preceding: [VisibleLayer], check: Bool = true, at rect: CGRect? = nil) -> Bool {
      VisibleLayer.visible(
        rect ?? field, in: 65, pid: 53, layers: preceding + [target], ink: nil,
        host: 14, dock: dock, confirmWindow: { check })
    }
    XCTAssertTrue(visible([full]))
    XCTAssertFalse(visible([full], check: false))
    XCTAssertFalse(visible([full], at: field.offsetBy(dx: 0, dy: 140)))
    XCTAssertFalse(visible([unrelated]))
    XCTAssertFalse(visible([popup]))
    XCTAssertFalse(visible([other]))
    XCTAssertFalse(visible([full, full]))
    XCTAssertFalse(visible([full, popup]))
    XCTAssertFalse(visible([unrelated, full]))
    XCTAssertFalse(
      VisibleLayer.visible(
        field, in: 65, pid: 53, layers: [full, target],
        ink: nil, host: 14, dock: dock))
    XCTAssertNil(DockSurface(pid: 42, level: 20, screen: screen, work: work.offsetBy(dx: 1, dy: 0)))
  }
}
