import XCTest

@testable import BarCore

final class PictureTests: XCTestCase {
  func testPreviewNeedsALiveObservationAndMakesNoChange() throws {
    let surface = PictureSurface(original: "original")
    let preview = try XCTUnwrap(
      PictureProposal(
        ["frame": 1, "name": "Saturation", "before": 0, "after": 3],
        edit: "Saturation  0 → 3"))
    XCTAssertFalse(surface.canPreview(preview, fence: 2))
    try surface.open()
    XCTAssertFalse(surface.canPreview(preview, fence: 2))
    func sample(_ seq: Int) throws -> PictureSurface.Reading {
      try XCTUnwrap(surface.read(window: "0", sequence: seq, after: 0, fence: 2, immediate: false))
    }
    _ = try sample(1)
    XCTAssertTrue(surface.canPreview(preview, fence: 2))
    XCTAssertFalse(surface.canPreview(preview, fence: 3))
    let wrong = try XCTUnwrap(
      PictureProposal(
        ["frame": 1, "name": "Saturation", "before": 2, "after": 3],
        edit: "Saturation  2 → 3"))
    XCTAssertFalse(surface.canPreview(wrong, fence: 2))
    let checked = try sample(2)
    XCTAssertNil(checked.receipt)
    XCTAssertEqual(checked.values[.saturation], 0)
    XCTAssertEqual(checked.digest, "original")
    XCTAssertEqual(surface.revision, 0)
    XCTAssertTrue(surface.move(.warmth, to: 1))
    XCTAssertTrue(surface.move(.warmth, to: 0))
    XCTAssertTrue(surface.publish("original", revision: surface.revision))
    _ = try sample(3)
    XCTAssertFalse(surface.canPreview(preview, fence: 2))
    surface.close()
    XCTAssertFalse(surface.canPreview(preview, fence: 2))
  }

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

  func testSlowPreviewNeverExtendsPermissionToPost() throws {
    try start()
    enable()
    func proposal(_ frame: Int) throws -> PictureProposal {
      try XCTUnwrap(
        PictureProposal(
          ["frame": frame, "name": "Warmth", "before": 0, "after": 1],
          edit: "Warmth  0 → 1"))
    }
    let first = try proposal(1)
    for sequence in 1...25 { try sample(sequence) }
    XCTAssertTrue(host.canPreview(first, fence: gate.fence))
    XCTAssertThrowsError(try host.apply(request(1), gate: gate, visible: true))
    XCTAssertFalse(host.canPreview(try proposal(26), fence: gate.fence))
    XCTAssertFalse(host.canPreview(first, fence: gate.fence + 1))
    try sample(26, ready: false)
    try sample(27)
    XCTAssertFalse(host.canPreview(try proposal(25), fence: gate.fence))
    XCTAssertFalse(host.canPreview(try proposal(26), fence: gate.fence))
    XCTAssertTrue(host.canPreview(try proposal(27), fence: gate.fence))
    _ = try host.observe(window: "0", sequence: 28, after: 0, fence: gate.fence + 1, rendered: true)
    try sample(29)
    XCTAssertFalse(host.canPreview(try proposal(27), fence: gate.fence))
    XCTAssertTrue(host.canPreview(try proposal(29), fence: gate.fence))
    XCTAssertNil(host.receipt)
    XCTAssertEqual(host.revision, 0)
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

extension PictureTests {
  func testIndependentReadsKeepReceiptOrderAndWaitForRender() throws {
    let surface = PictureSurface(original: "original")
    func read(_ seq: Int, _ serial: Int, immediate: Bool = true) throws -> PictureSurface.Reading? {
      try surface.read(
        window: "0", sequence: seq, after: serial, fence: gate.fence,
        immediate: immediate)
    }
    XCTAssertThrowsError(try read(1, 0))
    try start()
    enable()
    try surface.open()
    XCTAssertThrowsError(try surface.open())
    let before = try XCTUnwrap(read(1, 0))
    XCTAssertTrue(before.coherent)
    XCTAssertEqual(before.values[.warmth], 0)
    XCTAssertEqual(before.digest, "original")
    XCTAssertNil(try read(2, 1))
    XCTAssertThrowsError(try read(2, 1, immediate: false))
    XCTAssertTrue(try surface.apply(request(1), gate: gate, visible: true))
    let dirty = try XCTUnwrap(read(2, 1, immediate: false))
    XCTAssertEqual(dirty.receipt?.status, .posted)
    XCTAssertFalse(dirty.coherent)
    XCTAssertFalse(surface.publish("old", revision: 0))
    XCTAssertTrue(surface.publish("one", revision: 1))
    XCTAssertThrowsError(
      try surface.apply(request(2, frame: 2, serial: 2), gate: gate, visible: true))
    let seen = try XCTUnwrap(read(3, 1))
    XCTAssertTrue(seen.coherent)
    XCTAssertEqual(seen.digest, "one")
    XCTAssertEqual(seen.values[.warmth], 1)
    XCTAssertEqual(seen.identity, before.identity)
    XCTAssertEqual(before.values[.warmth], 0)
    XCTAssertEqual(surface.independentReads, 2)
    let late = request(2, frame: 3, serial: 2)
    gate.invalidate()
    XCTAssertFalse(try surface.apply(late, gate: gate, visible: true))
    XCTAssertEqual(try read(4, 2)?.receipt?.status, .refused)
    XCTAssertEqual(surface[.warmth], 1)
    surface.close()
    XCTAssertFalse(surface.move(.warmth, to: 2))
    XCTAssertFalse(surface.publish("late", revision: 1))
    XCTAssertThrowsError(try read(5, 2))
    XCTAssertThrowsError(try surface.open())
  }

  func testObserverAndManualChangesNeverMixRenderVersions() throws {
    let surface = PictureSurface(original: "0")
    try surface.open()
    let writer = DispatchGroup()
    writer.enter()
    DispatchQueue.global().async {
      defer { writer.leave() }
      for i in 1...2500 {
        let v = i % 40
        surface.move(.saturation, to: v)
        surface.publish(String(v), revision: surface.revision)
      }
    }
    var next = 1
    for _ in 0..<2000 {
      guard
        let sample = try surface.read(
          window: "0", sequence: next, after: 0, fence: 0, immediate: true
        )
      else { continue }
      next += 1
      if sample.coherent {
        XCTAssertEqual(sample.digest, String(try XCTUnwrap(sample.values[.saturation])))
      }
    }
    XCTAssertEqual(writer.wait(timeout: .now() + 2), .success)
    XCTAssertEqual(surface.revision, 2500)
    XCTAssertTrue(surface.complete)
    let last = try XCTUnwrap(
      surface.read(
        window: "0", sequence: next, after: 0, fence: 0, immediate: false))
    XCTAssertEqual(last.values[.saturation], 20)
    XCTAssertEqual(last.digest, "20")
  }
}

extension PictureTests {
  func testExpiredLocalSliderIssuesNoEditOrRender() throws {
    try start()
    enable()
    try sample()
    let old = Submission(
      window: "0", frame: 1, serial: 1, epoch: 2, fence: gate.fence,
      expires: 90, ref: PictureControl.warmth.id, stroke: Stroke(kind: "set", value: 1),
      reportExpiry: true)
    XCTAssertFalse(try host.apply(old, gate: gate, visible: true))
    XCTAssertEqual(host.revision, 0)
    XCTAssertEqual(host[.warmth], 0)
    XCTAssertEqual(try sample(2, after: 1)?.status, .expired)
    XCTAssertTrue(try host.apply(request(1, frame: 2, serial: 2), gate: gate, visible: true))
    XCTAssertEqual(host.revision, 1)
    XCTAssertEqual(host[.warmth], 1)
    XCTAssertEqual(try sample(3, after: 2)?.status, .posted)
  }
}
