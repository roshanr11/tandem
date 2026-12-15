import XCTest

@testable import BarCore

#if canImport(CoreGraphics)
  import CoreGraphics
#endif

final class BoundaryTests: XCTestCase {
  let sample = Stroke(kind: "set", value: 1)

  func request(
    _ gate: Interlock, serial: Int = 1, epoch: Int = 2, window: String = "a",
    expiry: UInt64 = 807, stroke: Stroke? = nil
  ) -> Submission {
    Submission(
      window: window, frame: 42, serial: serial, epoch: epoch, fence: gate.fence,
      expires: expiry, ref: "item", stroke: stroke ?? sample)
  }

  func testStopBeforeWelcomeRetiresThePendingConnection() throws {
    let cancelled = Interlock()
    cancelled.invalidate()
    let fence = cancelled.fence
    for grant: Authority in [.slider, .plainText, []] {
      XCTAssertThrowsError(try cancelled.connect(windows: ["a"], authority: grant))
      cancelled.runtimeEpoch(2, blocked: false)
      cancelled.arm(true)
      cancelled.resume()
      XCTAssertFalse(cancelled.active)
      XCTAssertTrue(cancelled.paused)
      XCTAssertEqual(cancelled.fence, fence)
    }
    let fresh = Interlock()
    try fresh.connect(windows: ["a"], authority: .slider)
    XCTAssertTrue(fresh.active)
  }

  func running() throws -> Interlock {
    let lock = Interlock(now: { 99 })
    try lock.connect(windows: ["a"], authority: .slider)
    lock.runtimeEpoch(2, blocked: false)
    return lock
  }

  func testPostOnce() throws {
    let gate = try running()
    let op = request(gate)
    var posts = 0
    try gate.commit(op) { posts += 1 }
    XCTAssertThrowsError(try gate.commit(op) { posts += 1 })
    XCTAssertEqual(posts, 1)
  }

  func testStale() throws {
    let gate = try running()
    for op in [
      request(gate, expiry: 99), request(gate, expiry: 400_000_000),
      request(gate, epoch: 1), request(gate, window: "x"),
      request(gate, stroke: Stroke(kind: "key", keys: ["return"])),
      request(gate, stroke: Stroke(kind: "set", button: 3)),
    ] {
      XCTAssertThrowsError(try gate.commit(op) { XCTFail() })
    }
    let queued = request(gate)
    gate.invalidate()
    gate.runtimeEpoch(3, blocked: false)
    XCTAssertThrowsError(try gate.commit(queued) { XCTFail() })
    XCTAssertTrue(gate.paused)
    gate.resume()
    XCTAssertThrowsError(try gate.commit(queued) { XCTFail() })
    gate.runtimeEpoch(4, blocked: false)
    try gate.commit(request(gate, epoch: 4)) {}
    gate.disconnect()
    gate.resume()
    XCTAssertFalse(gate.active)
    XCTAssertThrowsError(try gate.connect(windows: ["new"], authority: .slider))
  }

  func testPauseWhileHostIsInspecting() throws {
    let gate = try running()
    let queued = request(gate)
    let start = DispatchSemaphore(value: 0)
    let resume = DispatchSemaphore(value: 0)
    let ended = expectation(description: "Post rejected")
    DispatchQueue.global().async {
      start.signal()
      resume.wait()
      do {
        try gate.commit(queued) { XCTFail("Obsolete input escaped") }
      } catch { ended.fulfill() }
    }
    XCTAssertEqual(start.wait(timeout: .now() + 2), .success)
    gate.invalidate()
    resume.signal()
    wait(for: [ended], timeout: 2)
  }

  func testOneShotHoldBeatsAnOutstandingProposal() throws {
    let gate = try running()
    XCTAssertFalse(gate.holdOnVoice())
    gate.setWorking(true)
    let stroke = request(gate)
    XCTAssertTrue(gate.holdOnVoice())
    gate.setWorking(false)
    gate.explicitContinuation()
    XCTAssertThrowsError(try gate.commit(stroke) { XCTFail() })
    XCTAssertEqual(gate.retireIfRevoked(stroke)?.status, .refused)
    gate.invalidate(pause: false)
    gate.runtimeEpoch(3, blocked: false)
    try gate.commit(request(gate, serial: 2, epoch: 3)) {}
  }

  func testHoldAndUserWins() throws {
    let gate = try running()
    gate.setMotion(true, epoch: 2)
    XCTAssertTrue(gate.holdOnVoice())
    XCTAssertThrowsError(try gate.commit(request(gate)) { XCTFail() })
    gate.explicitContinuation()
    try gate.commit(request(gate)) {}
    XCTAssertTrue(gate.holdOnVoice())
    gate.invalidate()
    gate.explicitContinuation()
    XCTAssertFalse(gate.active)
  }

  func testRetireQueuedPostAndContinueAfterHold() throws {
    let gate = try running()
    let op = request(gate)
    XCTAssertNil(gate.retireIfRevoked(op))
    gate.setMotion(true, epoch: 2)
    XCTAssertTrue(gate.holdOnVoice())
    XCTAssertNil(gate.retireIfRevoked(request(gate, serial: 2)))
    XCTAssertNil(gate.retireIfRevoked(request(gate, window: "b")))
    XCTAssertNil(gate.retireIfRevoked(request(gate, epoch: 3)))
    XCTAssertNil(gate.retireIfRevoked(request(gate, stroke: Stroke(kind: "text", text: "a"))))
    let refused = try XCTUnwrap(gate.retireIfRevoked(op))
    XCTAssertEqual(refused.status, .refused)
    XCTAssertEqual(refused.started_ns, 99)
    XCTAssertNil(gate.retireIfRevoked(op))
    gate.explicitContinuation()
    XCTAssertThrowsError(try gate.commit(op) { XCTFail() })
    var posted = 0
    let receipt = try gate.commit(request(gate, serial: 2)) { posted += 1 }
    XCTAssertEqual(receipt.status, .posted)
    XCTAssertEqual(receipt.serial, 2)
    XCTAssertEqual(posted, 1)
    XCTAssertEqual(
      try JSONDecoder().decode(InputReceipt.self, from: JSONEncoder().encode(receipt)), receipt)
  }

  func testAHostFailureCannotMasqueradeAsRefusal() throws {
    let gate = try running()
    let op = request(gate)
    var calls = 0
    XCTAssertThrowsError(
      try gate.commit(op) {
        calls += 1
        throw FlowError.unavailable
      })
    XCTAssertTrue(gate.paused)
    XCTAssertNil(gate.retireIfRevoked(op))
    XCTAssertThrowsError(try gate.commit(op) { calls += 1 })
    XCTAssertEqual(calls, 1)
  }

  func testOldQueuedSerialAfterCancellation() throws {
    let gate = try running()
    let first = request(gate)
    gate.invalidate()
    gate.runtimeEpoch(3, blocked: true)
    gate.resume()
    gate.runtimeEpoch(4, blocked: false)
    XCTAssertEqual(gate.retireIfRevoked(first)?.status, .refused)
    let next = try gate.commit(request(gate, serial: 2, epoch: 4)) {}
    XCTAssertEqual(next.status, .posted)
  }

  func testOnlyOurKnownAnnotationMayCoverTheControl() {
    let doc = CGRect(x: -1000, y: 100, width: 600, height: 600)
    let field = CGRect(x: -900, y: 250, width: 200, height: 100)
    let target = VisibleLayer(window: 42, pid: 23, bounds: doc, alpha: 1)
    let ink = VisibleLayer(window: 12, pid: 99, bounds: doc, alpha: 1)
    let bar = VisibleLayer(window: 13, pid: 99, bounds: field, alpha: 1)
    let wrongOwner = VisibleLayer(window: 12, pid: 25, bounds: field, alpha: 1)
    let beside = VisibleLayer(window: 15, pid: 26, bounds: field.offsetBy(dx: 200, dy: 0), alpha: 1)
    let sliver = VisibleLayer(
      window: 15, pid: 26, bounds: field.offsetBy(dx: 199, dy: 0), alpha: 0.5)
    let gone = VisibleLayer(window: 16, pid: 26, bounds: field, alpha: 0)
    func visible(_ layers: [VisibleLayer]) -> Bool {
      VisibleLayer.visible(field, in: 42, pid: 23, layers: layers, ink: 12, host: 99)
    }
    XCTAssertTrue(visible([ink, beside, gone, target, sliver]))
    XCTAssertFalse(visible([ink, sliver, target]))
    XCTAssertFalse(visible([ink, bar, target]))
    XCTAssertFalse(visible([wrongOwner, target]))
    XCTAssertFalse(visible([ink]))
    XCTAssertFalse(visible([VisibleLayer(window: 42, pid: 12, bounds: doc, alpha: 1)]))
    XCTAssertFalse(visible([VisibleLayer(window: 42, pid: 23, bounds: doc, alpha: 0)]))
  }

  func testNoTypedShortcut() {
    let allowed = Authority.plainText
    XCTAssertTrue(allowed.permits(Stroke(kind: "text", text: "é")))
    XCTAssertFalse(allowed.permits(Stroke(kind: "text", text: "\n")))
    XCTAssertFalse(allowed.permits(Stroke(kind: "text", text: "send")))
    XCTAssertFalse(allowed.permits(Stroke(kind: "key", keys: ["cmd", "return"])))
    XCTAssertFalse(allowed.permits(Stroke(kind: "press")))
    XCTAssertFalse(allowed.permits(Stroke(kind: "set", value: 0)))
  }

  func testSpeechAndSwitch() {
    XCTAssertEqual(LocalCue.from("Right there!", moving: true), .there)
    XCTAssertEqual(LocalCue.from("There.", moving: false), .none)
    XCTAssertEqual(LocalCue.from("type stop", moving: true), .none)
    XCTAssertEqual(LocalCue.from("Tandem, stop.", moving: false), .stop)
    XCTAssertEqual(LocalCue.from("Resume now.", moving: false), .resume)
    var keys = EscapeSwitch()
    XCTAssertFalse(keys.press(at: 1, repeated: false))
    XCTAssertFalse(keys.press(at: 2, repeated: true))
    XCTAssertFalse(keys.press(at: 600_000_000, repeated: false))
    XCTAssertTrue(keys.press(at: 700_000_000, repeated: false))
    var t = Revision()
    XCTAssertTrue(t.apply(id: "a", revision: 1, text: "ab", final: false))
    XCTAssertTrue(t.apply(id: "a", revision: 2, text: "xy", final: true))
    XCTAssertFalse(t.apply(id: "a", revision: 3, text: "zz", final: true))
    XCTAssertEqual(t.text, "xy")
    XCTAssertTrue(t.apply(id: "b", revision: 1, text: "u", final: false))
    XCTAssertFalse(t.apply(id: "a", revision: 4, text: "q", final: true))
  }

  func testWireSplitAndLimits() throws {
    let bytes = try Lines.packet(id: 2, fence: 31, action: ["type": "halt"])
    let packet = try XCTUnwrap(JSONSerialization.jsonObject(with: bytes) as? [String: Any])
    XCTAssertEqual(packet["fence"] as? Int, 31)
    let payload = Data("{\"v\":1,\"event\":\"state\",\"data\":{\"phase\":\"working\"}}\n".utf8)
    var reader = Lines()
    XCTAssertTrue(try reader.accept(payload.prefix(11)).isEmpty)
    let results = try reader.accept(payload.dropFirst(11) + payload)
    XCTAssertEqual(results.count, 2)
    XCTAssertThrowsError(try reader.accept(Data(repeating: 3, count: 65536)))
    XCTAssertThrowsError(try Lines.media(metadata: Data(), jpeg: Data([9])))
    XCTAssertThrowsError(try Lines.media(metadata: Data([9]), jpeg: Data()))
    XCTAssertThrowsError(try Lines.media(metadata: Data([9]), jpeg: Data([1]), labelsOnly: true))
    let labels = try Lines.media(metadata: Data([9]), jpeg: Data(), labelsOnly: true)
    XCTAssertEqual([UInt8](labels), [0, 0, 0, 1, 0, 0, 0, 0, 9])
    let media = try Lines.media(metadata: Data([9]), jpeg: Data([8, 7]))
    XCTAssertEqual([UInt8](media), [0, 0, 0, 1, 0, 0, 0, 2, 9, 8, 7])
  }
}

extension BoundaryTests {
  func testTextDeadlineCanOnlyRetireBeforeEnteringTheOS() throws {
    var now: UInt64 = 200_000_001
    let gate = Interlock(now: { now })
    try gate.connect(windows: ["a"], authority: .plainText)
    gate.runtimeEpoch(2, blocked: false)
    let key = Stroke(kind: "text", text: "Q")
    let old = request(gate, expiry: 200_000_000, stroke: key)
    var entered = 0
    XCTAssertThrowsError(try gate.commit(request(gate, expiry: 1, stroke: key)) { entered += 1 })
    XCTAssertThrowsError(
      try gate.commit(
        request(gate, expiry: now, stroke: Stroke(kind: "key", keys: ["cmd", "down"]))
      ) { entered += 1 })
    let expired = try gate.commit(old) { entered += 1 }
    XCTAssertEqual(expired.status, .expired)
    XCTAssertEqual(expired.started_ns, now)
    XCTAssertEqual(expired.finished_ns, now)
    XCTAssertThrowsError(try gate.commit(old) { entered += 1 })
    XCTAssertEqual(entered, 0)
    let current = request(gate, serial: 2, expiry: now + 1, stroke: key)
    let receipt = try gate.commit(current) {
      entered += 1
      now += 1_000_000
    }
    XCTAssertEqual(receipt.status, .posted)
    XCTAssertGreaterThan(receipt.finished_ns, current.expires_ns)
    XCTAssertThrowsError(try gate.commit(current) { entered += 1 })
    XCTAssertEqual(entered, 1)
    let cancelled = request(gate, serial: 3, expiry: now, stroke: key)
    gate.invalidate()
    XCTAssertThrowsError(try gate.commit(cancelled) { entered += 1 })
    XCTAssertEqual(gate.retireIfRevoked(cancelled)?.status, .refused)
    XCTAssertEqual(entered, 1)
  }

  func testPartialWriteClosesTheInterlockEvenBeforeUIDisconnect() throws {
    let gate = Interlock(now: { 100 })
    try gate.connect(windows: ["a"], authority: .plainText)
    gate.runtimeEpoch(2, blocked: false)
    let first = request(gate, stroke: Stroke(kind: "text", text: " "))
    var received = "Field notes"
    XCTAssertThrowsError(
      try gate.commit(first) {
        received += first.stroke.text
        throw FlowError.unavailable
      })
    XCTAssertTrue(gate.paused)
    XCTAssertFalse(gate.active)
    // Even if a fresh resume and a higher epoch arrive before AppKit
    // handles the error, neither a replay nor a suffix can be dispatched.
    gate.resume()
    gate.arm(true)
    gate.runtimeEpoch(3, blocked: false)
    let suffix = request(gate, serial: 2, epoch: 3, stroke: Stroke(kind: "text", text: "J"))
    for op in [first, suffix] {
      XCTAssertNil(gate.retireIfRevoked(op))
      XCTAssertThrowsError(try gate.commit(op) { received += op.stroke.text })
    }
    XCTAssertTrue(gate.paused)
    XCTAssertFalse(gate.active)
    XCTAssertEqual(received, "Field notes ")
    XCTAssertThrowsError(try gate.connect(windows: ["a"], authority: .plainText))
  }

  func testThrowAfterEnteringTextCallCannotBecomeAnExpiry() throws {
    var now: UInt64 = 2_000
    let gate = Interlock(now: { now })
    try gate.connect(windows: ["a"], authority: .plainText)
    gate.runtimeEpoch(2, blocked: false)
    let op = request(gate, expiry: now + 1, stroke: Stroke(kind: "text", text: "Q"))
    var entered = 0
    XCTAssertThrowsError(
      try gate.commit(op) {
        entered += 1
        now += 5_000_000
        throw FlowError.stale
      })
    XCTAssertTrue(gate.paused)
    XCTAssertNil(gate.retireIfRevoked(op))
    XCTAssertThrowsError(try gate.commit(op) { entered += 1 })
    XCTAssertEqual(entered, 1)
  }
}

extension BoundaryTests {
  func testBoundedExpiryReportConsumesTheSliderSerialAndCannotEnterTheWriter() throws {
    var now: UInt64 = 400_000_000
    let gate = Interlock(now: { now })
    try gate.connect(windows: ["a"], authority: .slider)
    gate.runtimeEpoch(2, blocked: false)
    var calls = 0
    func set(_ serial: Int, _ expiry: UInt64, proof: Bool? = true, ref: String = "slider")
      -> Submission
    {
      Submission(
        window: "a", frame: serial, serial: serial, epoch: 2, fence: gate.fence,
        expires: expiry, ref: ref, stroke: sample, reportExpiry: proof)
    }
    for invalid in [
      set(1, now - 150_000_001), set(1, now, proof: nil), set(1, now, proof: false),
      set(1, now, ref: ""),
    ] {
      XCTAssertThrowsError(try gate.commit(invalid) { calls += 1 })
    }
    let expired = set(1, now - 150_000_000)
    let receipt = try gate.commit(expired) { calls += 1 }
    XCTAssertEqual(receipt.status, .expired)
    XCTAssertEqual(receipt.started_ns, now)
    XCTAssertEqual(receipt.finished_ns, now)
    XCTAssertThrowsError(try gate.commit(expired) { calls += 1 })
    XCTAssertEqual(calls, 0)
    let second = set(2, now + 1)
    let posted = try gate.commit(second) {
      calls += 1
      now += 100_000_000
    }
    XCTAssertEqual(posted.status, .posted)
    XCTAssertThrowsError(try gate.commit(second) { calls += 1 })
    XCTAssertEqual(calls, 1)
    let stopped = set(3, now + 1)
    gate.invalidate()
    XCTAssertThrowsError(try gate.commit(stopped) { calls += 1 })
    XCTAssertEqual(gate.retireIfRevoked(stopped)?.status, .refused)
    XCTAssertEqual(calls, 1)
  }

  func testAThrowInsideTheSliderWriterCanNeverProduceNonDeliveryProof() throws {
    var now: UInt64 = 100_000_000
    let gate = Interlock(now: { now })
    try gate.connect(windows: ["a"], authority: .slider)
    gate.runtimeEpoch(2, blocked: false)
    let op = Submission(
      window: "a", frame: 1, serial: 1, epoch: 2, fence: gate.fence, expires: now + 1,
      ref: "slider", stroke: sample, reportExpiry: true)
    var posts = 0
    XCTAssertThrowsError(
      try gate.commit(op) {
        posts += 1
        now += 10_000_000
        throw FlowError.stale
      })
    XCTAssertTrue(gate.paused)
    XCTAssertNil(gate.retireIfRevoked(op))
    XCTAssertThrowsError(try gate.commit(op) { posts += 1 })
    XCTAssertEqual(posts, 1)
  }
}

extension BoundaryTests {
  func testOnlyTheAbsoluteCaretRequestCanProveAnUnenteredTextRangeWrite() throws {
    var now: UInt64 = 450_000_000
    let gate = Interlock(now: { now })
    try gate.connect(windows: ["a"], authority: .plainText)
    gate.runtimeEpoch(2, blocked: false)
    func placement(
      _ serial: Int, _ expiry: UInt64, report: Bool? = true,
      keys: [String] = ["cmd", "down"], ref: String = "field"
    ) -> Submission {
      Submission(
        window: "a", frame: 100 + serial, serial: serial, epoch: 2,
        fence: gate.fence, expires: expiry, ref: ref,
        stroke: Stroke(kind: "key", keys: keys), reportExpiry: report)
    }
    var calls = 0
    for wrong in [
      placement(1, now, report: nil), placement(1, now, report: false),
      placement(1, now, keys: ["cmd", "s"]), placement(1, now, ref: ""),
      placement(1, now - 50_000_001),
    ] {
      XCTAssertThrowsError(try gate.commit(wrong) { calls += 1 })
    }
    let old = placement(1, now - 50_000_000)
    let proof = try gate.commit(old) { calls += 1 }
    XCTAssertEqual(proof.status, .expired)
    XCTAssertEqual(proof.started_ns, now)
    XCTAssertEqual(proof.finished_ns, now)
    XCTAssertThrowsError(try gate.commit(old) { calls += 1 })
    XCTAssertEqual(calls, 0)
    let fresh = placement(2, now + 1)
    let result = try gate.commit(fresh) {
      calls += 1
      now += 3_000_000
    }
    XCTAssertEqual(result.status, .posted)
    XCTAssertGreaterThan(result.finished_ns, fresh.expires_ns)
    XCTAssertThrowsError(try gate.commit(fresh) { calls += 1 })
    XCTAssertEqual(calls, 1)
    let interrupted = placement(3, now)
    gate.invalidate()
    XCTAssertThrowsError(try gate.commit(interrupted) { calls += 1 })
    XCTAssertEqual(calls, 1)
  }
}

extension BoundaryTests {
  func testConsecutiveCharacterCanOnlyReportNonDeliveryForTheSameTarget() throws {
    // The Intel submission returned 66 ms past expiry. Reporting its
    // refusal must never turn into permission to enter the writer late.
    for issue in [
      "observed", "limit", "after", "first", "optOut", "epoch", "window", "ref",
      "fence", "sameFrame", "previousExpiry", "stop", "hold", "noField", "invalidStroke",
    ] {
      var now: UInt64 = 1_000_000_000
      let gate = Interlock(now: { now })
      try gate.connect(windows: ["a", "b"], authority: .plainText)
      gate.runtimeEpoch(2, blocked: false)
      var writes = ""
      let lead = request(
        gate, expiry: issue == "previousExpiry" ? now : now + 1,
        stroke: Stroke(kind: "text", text: "A"))
      if issue != "first" {
        let result = try gate.commit(lead) { writes += "A" }
        XCTAssertEqual(result.status, issue == "previousExpiry" ? .expired : .posted)
      }
      let before = writes
      now += 400_000_000
      let lag: UInt64 = issue == "after" ? 150_000_001 : issue == "limit" ? 150_000_000 : 66_000_000
      if issue == "fence" { gate.invalidate(pause: false) }
      let epoch = ["epoch", "fence"].contains(issue) ? 3 : 2
      gate.runtimeEpoch(epoch, blocked: false)
      if issue == "stop" { gate.invalidate() }
      if issue == "hold" {
        gate.setWorking(true)
        XCTAssertTrue(gate.holdOnVoice())
      }
      let next = Submission(
        window: issue == "window" ? "b" : "a", frame: issue == "sameFrame" ? 42 : 43,
        serial: issue == "first" ? 1 : 2, epoch: epoch, fence: gate.fence, expires: now - lag,
        ref: issue == "ref" ? "other" : issue == "noField" ? "" : "item",
        stroke: Stroke(kind: "text", text: issue == "invalidStroke" ? "BC" : "B"),
        reportExpiry: issue != "optOut")
      if ["observed", "limit"].contains(issue) {
        let proof = try gate.commit(next) { writes += "B" }
        XCTAssertEqual(proof.status, .expired)
        XCTAssertEqual(proof.started_ns, now)
        XCTAssertEqual(proof.finished_ns, now)
        XCTAssertThrowsError(try gate.commit(next) { writes += "B" })
        let again = Submission(
          window: "a", frame: 44, serial: 3, epoch: 2, fence: 0,
          expires: now - lag, ref: "item", stroke: next.stroke, reportExpiry: true)
        XCTAssertThrowsError(try gate.commit(again) { writes += "B" })
      } else {
        XCTAssertThrowsError(try gate.commit(next) { writes += "B" }, issue)
      }
      XCTAssertEqual(writes, before, issue)
    }
  }
}
