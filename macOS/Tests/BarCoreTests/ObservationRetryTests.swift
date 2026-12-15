import BarCore
import XCTest

final class ObservationRetryTests: XCTestCase {
  func testTwoBusyWindowListReadsLeaveRoomForOneWholeNewCapture() {
    var retry = ObservationRetry(sequence: 1)
    XCTAssertEqual(retry.delay(windowList: true, elapsed: .milliseconds(240)), .milliseconds(80))
    XCTAssertEqual(retry.delay(windowList: true, elapsed: .milliseconds(560)), .milliseconds(160))
    XCTAssertTrue(retry.mayStart(elapsed: .milliseconds(720)))
    XCTAssertNil(retry.delay(windowList: true, elapsed: .milliseconds(800)))
  }

  func testSlowWakeCannotStartAnotherWindowRead() {
    var retry = ObservationRetry(sequence: 1)
    XCTAssertEqual(retry.delay(windowList: true, elapsed: .milliseconds(200)), .milliseconds(80))
    XCTAssertFalse(retry.mayStart(elapsed: .milliseconds(860)))
    XCTAssertNil(retry.delay(windowList: true, elapsed: .milliseconds(700)))
  }

  func testNoExtraAttemptForOtherAttributesOrFrames() {
    for (sequence, first, second) in [(2, true, true), (1, false, true), (1, true, false)] {
      var retry = ObservationRetry(sequence: sequence)
      let wait = retry.delay(windowList: first, elapsed: .milliseconds(220))
      XCTAssertEqual(wait, sequence == 1 && first ? .milliseconds(80) : .zero)
      XCTAssertNil(retry.delay(windowList: second, elapsed: .milliseconds(560)))
    }
  }
}
