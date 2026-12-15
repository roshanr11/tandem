import BarCore
import XCTest

/// A disconnected front window lookup takes three reads. Supply the same
/// synthetic response history to the policy and an independent prediction.
private typealias TestWindow = FrontSelection.Window
private let key = TestWindow(
  pid: 56, number: 123, bounds: CGRect(x: 10, y: 30, width: 51, height: 46))
private let other = TestWindow(pid: 56, number: 124, bounds: key.bounds.offsetBy(dx: 5, dy: 0))
private enum Sim: Error { case denied, unavailable }
private enum Outcome: Int, CaseIterable {
  case ok, slow, tooLate, busy, justBefore, boundary, denied, bad, pid, id, moved, sibling, canceled
}
@MainActor private final class SimulatedMac {
  var visible: [TestWindow]
  var elapsedMS = 0
  var authorized = true
  var reads = [Int]()
  init(two: Bool) { visible = two ? [key, other] : [key] }
  func perform(_ stage: Int, _ outcome: Outcome) throws -> Int {
    reads.append(stage)
    switch outcome {
    case .ok: break
    case .slow: elapsedMS += 999
    case .tooLate: elapsedMS += 1000
    case .busy:
      elapsedMS += 120
      throw FrontSelection.Refusal.busy
    case .justBefore:
      elapsedMS += 399
      throw FrontSelection.Refusal.busy
    case .boundary:
      elapsedMS += 400
      throw FrontSelection.Refusal.busy
    case .denied:
      authorized = false
      throw FrontSelection.Refusal.busy
    case .bad: throw Sim.unavailable
    case .pid: visible = [TestWindow(pid: 57, number: 123, bounds: key.bounds)]
    case .id: visible = [TestWindow(pid: 56, number: 9, bounds: key.bounds)]
    case .moved: visible = [TestWindow(pid: 56, number: 123, bounds: other.bounds)]
    case .sibling: visible = [key, other]
    case .canceled: withUnsafeCurrentTask { $0?.cancel() }
    }
    return stage
  }
}

/// Return nil while the next reply can affect the outcome. Stop generating
/// cases as soon as the lookup has either succeeded or refused.
private func predict(_ stream: [Outcome], two: Bool) -> (accepted: Bool?, stages: [Int]) {
  var calls = [Int]()
  var age = 0
  var next = 0
  var used = false
  var multiple = two
  for outcome in stream {
    calls.append(next)
    switch outcome {
    case .ok: break
    case .slow: age += 999
    case .sibling: multiple = true
    case .busy, .justBefore:
      age += (outcome == .busy ? 120 : 399)
      if multiple || used || age >= 400 { return (false, calls) }
      used = true
      continue
    default: return (false, calls)
    }
    if (used && multiple) || age >= 1000 { return (false, calls) }
    next += 1
    if next == 3 { return (true, calls) }
  }
  return (nil, calls)
}

final class FrontSweepTests: XCTestCase {
  @MainActor func testReadOrderAndOutcomeAcrossTerminalHistories() async throws {
    var count = 0
    var accepted = 0
    var repeated = 0
    var cancelled = 0
    for two in [false, true] {
      var pending = [[Outcome]()]
      while let cases = pending.popLast() {
        let expected = predict(cases, two: two)
        guard let success = expected.accepted else {
          guard cases.count < 4 else { return XCTFail("Unbounded prediction") }
          pending.append(contentsOf: Outcome.allCases.map { cases + [$0] })
          continue
        }
        let app = SimulatedMac(two: two)
        let probe = try FrontSelection(
          visible: {
            if !app.authorized { throw Sim.denied }
            return app.visible
          }, elapsed: { .milliseconds(app.elapsedMS) })
        // Give each cancellation its own task. Never cancel the test runner.
        let child = Task { @MainActor in
          do {
            for stage in 0..<3 {
              let observed = try await probe.read {
                guard app.reads.count < cases.count else {
                  XCTFail("Extra read after \(cases)")
                  throw Sim.unavailable
                }
                return try app.perform(stage, cases[app.reads.count])
              }
              XCTAssertEqual(observed, stage)
            }
            return true
          } catch { return false }
        }
        let result = await child.value
        XCTAssertEqual(result, success, "\(two), \(cases)")
        XCTAssertEqual(app.reads, expected.stages, "\(two), \(cases)")
        count += 1
        if result { accepted += 1 }
        if Set(app.reads).count != app.reads.count { repeated += 1 }
        if cases.contains(.canceled) { cancelled += 1 }
      }
    }
    XCTAssertEqual(count, 434)
    XCTAssertEqual(accepted, 46)
    XCTAssertEqual(count - accepted, 388)
    XCTAssertEqual(repeated, 150)
    XCTAssertEqual(cancelled, 36)
  }
}
