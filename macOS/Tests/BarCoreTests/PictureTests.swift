import XCTest

@testable import BarCore

final class PictureTests: XCTestCase {
  func testAccessIsSpecificToSelectedSource() {
    var checks = [String]()
    func test(_ kind: String, _ result: Bool) -> Bool {
      checks.append(kind)
      return result
    }
    XCTAssertTrue(
      ViewAccess.inApp.available(accessibility: test("ax", false), screen: test("screen", false)))
    XCTAssertTrue(checks.isEmpty)
    for ax in [false, true] {
      for screen in [false, true] {
        checks.removeAll()
        XCTAssertEqual(
          ViewAccess.frontLabels.available(
            accessibility: test("ax", ax), screen: test("screen", screen)), ax)
        XCTAssertEqual(checks, ["ax"])
        XCTAssertEqual(ViewAccess.window.available(accessibility: ax, screen: screen), ax && screen)
      }
    }
  }

  let host = PictureControls()
  let gate = Interlock(now: { 100 })
  func start() throws {
    try gate.connect(windows: ["0"], authority: .slider, teaching: true)
    gate.runtimeEpoch(1, blocked: false)
  }
  func enable() {
    gate.arm(true)
    gate.runtimeEpoch(2, blocked: false)
  }
  func request(
    _ value: Double, kind: String = "set", frame: Int = 1, serial: Int = 1,
    name: String = PictureControl.warmth.id, expiry: UInt64 = 200
  ) -> Submission {
    Submission(
      window: "0", frame: frame, serial: serial, epoch: 2,
      fence: gate.fence, expires: expiry, ref: name, stroke: Stroke(kind: kind, value: value))
  }
  @discardableResult func sample(_ seq: Int = 1, after: Int = 0, ready: Bool = true) throws
    -> InputReceipt?
  {
    try host.observe(window: "0", sequence: seq, after: after, fence: gate.fence, rendered: ready)
  }

  func testOnlyOneVisibleEditUnderOneFreshGrant() throws {
    try start()
    try sample()
    XCTAssertFalse(gate.active)
    enable()
    XCTAssertTrue(gate.active)
    XCTAssertThrowsError(try host.apply(request(1), gate: gate, visible: true))
    try sample(2)
    let change = request(2, frame: 2)
    XCTAssertThrowsError(try host.apply(change, gate: gate, visible: false))
    XCTAssertTrue(try host.apply(change, gate: gate, visible: true))
    XCTAssertThrowsError(try host.apply(change, gate: gate, visible: true))
    XCTAssertEqual(host[.warmth], 2)
    XCTAssertEqual(host.revision, 1)
    XCTAssertEqual(try sample(3, after: 1)?.status, .posted)
    let late = request(3, frame: 3, serial: 2)
    gate.invalidate()
    XCTAssertFalse(try host.apply(late, gate: gate, visible: true))
    XCTAssertEqual(try sample(4, after: 2)?.status, .refused)
    XCTAssertEqual(host[.warmth], 2)
  }

  func testManualEditAndReturnPreventReusingObservation() throws {
    try start()
    enable()
    try sample()
    XCTAssertTrue(host.move(.saturation, to: 8))
    XCTAssertTrue(host.move(.saturation, to: 0))
    XCTAssertThrowsError(try host.apply(request(1), gate: gate, visible: true))
    try sample(2, ready: false)
    XCTAssertThrowsError(try host.apply(request(1, frame: 2), gate: gate, visible: true))
    XCTAssertNil(host.receipt)
    XCTAssertEqual(host[.warmth], 0)
  }

  func testRejectsOtherCapabilitiesAndLateInput() throws {
    try start()
    enable()
    try sample()
    for change in [
      request(1, kind: "text"), request(1, kind: "key"), request(1, kind: "focus"),
      request(2, name: "picture.other"), request(0), request(0.5), request(.nan), request(21),
      request(4, name: PictureControl.exposure.id), request(1, expiry: 100), request(1, serial: 2),
    ] {
      XCTAssertThrowsError(try host.apply(change, gate: gate, visible: true))
    }
    XCTAssertNil(host.receipt)
    XCTAssertFalse(host.move(.exposure, to: 4))
    XCTAssertEqual(host.revision, 0)
    XCTAssertThrowsError(try sample(1))
    XCTAssertThrowsError(try sample(2, after: 1))
    XCTAssertThrowsError(
      try host.observe(window: "external", sequence: 2, after: 0, fence: 0, rendered: true))
  }
}
