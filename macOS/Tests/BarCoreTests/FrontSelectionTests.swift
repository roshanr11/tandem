import BarCore
import XCTest

final class FrontSelectionTests: XCTestCase {
  typealias Window = FrontSelection.Window
  typealias Refusal = FrontSelection.Refusal

  private func window(_ number: UInt32 = 42, pid: Int32 = 81, x: Int = 60) -> Window {
    .init(pid: pid, number: number, bounds: CGRect(x: x, y: 60, width: 480, height: 300))
  }

  @MainActor func testOneBusyReadAtEachStageGetsOnlyOneRepeatForTheEntireSelection() async throws {
    for failAt in 0..<3 {
      let probe = try FrontSelection(
        visible: { [self] in [window()] }, elapsed: { .milliseconds(399) })
      var calls: [Int] = []
      for stage in 0..<3 {
        let result = try await probe.read {
          calls.append(stage)
          if stage == failAt && calls.count == stage + 1 { throw Refusal.busy }
          return stage
        }
        XCTAssertEqual(result, stage)
      }
      var expected = [0, 1, 2]
      expected.insert(failAt, at: failAt)
      XCTAssertEqual(calls, expected)
      do {
        try await probe.read {
          calls.append(4)
          throw Refusal.busy
        }
        XCTFail("Second busy stage accepted")
      } catch Refusal.busy {}
      XCTAssertEqual(calls, expected + [4])
    }
  }

  @MainActor func testPersistentOrLateBusyReadCannotStartAnotherAttempt() async throws {
    let item = window()
    for (age, count) in [(0, 2), (399, 2), (400, 1), (999, 1), (1000, 0)] {
      let probe = try FrontSelection(visible: { [item] }, elapsed: { .milliseconds(age) })
      var calls = 0
      do {
        try await probe.read {
          calls += 1
          throw Refusal.busy
        }
        XCTFail("Persistent timeout accepted")
      } catch Refusal.busy {}
      XCTAssertEqual(calls, count)
    }
  }

  @MainActor func testNeverFollowAChangedOrAmbiguousWindow() async throws {
    let item = window()
    let second = window(52, x: 90)
    for replacement in [
      [], [window(43)], [window(pid: 82)], [window(x: 61)], [item, window(52)],
      [second, item], [item, second],
    ] {
      for changeDuring in [1, 2] {
        var windows = [item]
        let probe = try FrontSelection(visible: { windows }, elapsed: { .zero })
        var calls = 0
        do {
          try await probe.read {
            calls += 1
            if calls == changeDuring { windows = replacement }
            if calls == 1 { throw Refusal.busy }
          }
          XCTFail("Changed window accepted")
        } catch Refusal.changed {}
        XCTAssertEqual(calls, changeDuring)
      }
    }
    for rows in [[], [item, window(51)], [item, window(42, x: 90)], [window(0)]] {
      XCTAssertThrowsError(try FrontSelection(visible: { rows }, elapsed: { .zero }))
    }
  }

  @MainActor func testDelayedTaskCannotConsultWindowServerOrReadAControl() async throws {
    let item = window()
    var age = Duration.zero
    var lists = 0
    let probe = try FrontSelection(
      visible: {
        lists += 1
        return [item]
      }, elapsed: { age })
    XCTAssertEqual(lists, 1)
    // The 80 ms test wait on a hosted Mac woke 1,222 ms late.
    age = .milliseconds(1302)
    do {
      try await probe.read { XCTFail("Stale click reached the app") }
      XCTFail("Stale click accepted")
    } catch Refusal.busy {}
    XCTAssertEqual(lists, 1)
  }

  @MainActor func testMultipleDocumentsAllowOnlyAnUninterruptedRead() async throws {
    let rows = [window(), window(52, x: 90)]
    let probe = try FrontSelection(visible: { rows }, elapsed: { .zero })
    var calls = 0
    try await probe.read { calls += 1 }
    do {
      try await probe.read {
        calls += 1
        throw Refusal.busy
      }
      XCTFail("Retried with multiple documents")
    } catch Refusal.busy {}
    XCTAssertEqual(calls, 2)
  }

  @MainActor func testLostAccessAndOtherErrorsAreFinal() async throws {
    enum Failure: Error { case denied, invalid }
    let item = window()
    for loseAccess in [false, true] {
      var trusted = true
      let probe = try FrontSelection(
        visible: {
          guard trusted else { throw Failure.denied }
          return [item]
        }, elapsed: { .zero })
      var calls = 0
      do {
        try await probe.read {
          calls += 1
          if loseAccess {
            trusted = false
            throw Refusal.busy
          }
          throw Failure.invalid
        }
        XCTFail("Invalid read accepted")
      } catch Failure.denied { XCTAssertTrue(loseAccess) } catch Failure.invalid {
        XCTAssertFalse(loseAccess)
      }
      XCTAssertEqual(calls, 1)
    }
  }

  @MainActor func testCancellationDuringEitherAttemptAndLateResultsDiscardTheReply() async throws {
    let item = window()
    for cancelAt in [1, 2] {
      let child = Task { @MainActor in
        let probe = try FrontSelection(visible: { [item] }, elapsed: { .zero })
        var calls = 0
        do {
          try await probe.read {
            calls += 1
            if calls == cancelAt { withUnsafeCurrentTask { $0?.cancel() } }
            if calls == 1 { throw Refusal.busy }
          }
          XCTFail("Cancelled request returned a choice")
        } catch is CancellationError {}
        return calls
      }
      let count = try await child.value
      XCTAssertEqual(count, cancelAt)
    }
    var age = Duration.zero
    let probe = try FrontSelection(visible: { [item] }, elapsed: { age })
    do {
      try await probe.read { age = .seconds(1) }
      XCTFail("Stale response accepted")
    } catch Refusal.busy {}
  }
}
