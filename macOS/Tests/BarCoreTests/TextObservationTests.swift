import XCTest

@testable import BarCore

final class TextObservationTests: XCTestCase {
  final class Editor {
    var time: UInt64 = 10
    var writes = 0
    lazy var gate = Interlock { [unowned self] in self.time }

    init() throws {
      try gate.connect(windows: ["doc", "notes"], authority: [.plainText, .slider])
      gate.runtimeEpoch(3, blocked: false)
    }

    func type(_ serial: Int = 1, kind: String = "text", expired: Bool = false) throws
      -> InputReceipt
    {
      let request = Submission(
        window: "doc", frame: serial + 1, serial: serial, epoch: 3, fence: 0,
        expires: expired ? time : time + 500, ref: "field",
        stroke: kind == "set"
          ? Stroke(kind: "set", value: 1)
          : kind == "key"
            ? Stroke(kind: "key", keys: ["cmd", "down"])
            : Stroke(kind: "text", text: "x"))
      return try gate.commit(request) { writes += 1 }
    }

    func check(_ receipt: InputReceipt, window: String = "doc", sequence: Int = 3, fence: Int = 0)
      -> Interlock.TextObservation?
    {
      gate.firstTextObservation(receipt, window: window, sequence: sequence, fence: fence)
    }
  }

  func testOnlyLossOfTheFirstCharacterObservationNeedsThePartialInsertionNotice() throws {
    let editor = try Editor()
    let post = try editor.type()
    let gate = editor.gate
    XCTAssertFalse(gate.checkingInsertion(window: "doc", sequence: 3, after: 1))
    // A revoked grant rules out a new read, but cannot rule out a partial edit.
    gate.invalidate()
    XCTAssertNil(editor.check(post))
    XCTAssertTrue(gate.checkingInsertion(window: "doc", sequence: 3, after: 1))
    XCTAssertFalse(gate.checkingInsertion(window: "notes", sequence: 3, after: 1))
    XCTAssertFalse(gate.checkingInsertion(window: "doc", sequence: 4, after: 1))
    XCTAssertFalse(gate.checkingInsertion(window: "doc", sequence: 3, after: 2))
    XCTAssertEqual(editor.writes, 1)
    gate.disconnect()
    XCTAssertFalse(gate.checkingInsertion(window: "doc", sequence: 3, after: 1))
  }

  func testOnlyTheFirstLaterImageMayRecheckATitle() throws {
    let editor = try Editor()
    let post = try editor.type()
    let check = try XCTUnwrap(editor.check(post))
    XCTAssertNil(editor.check(post, sequence: 4))
    var reads = 0
    editor.time += 399_999_999
    let name = try check.rereadBusyTitle {
      reads += 1
      return "Document"
    }
    XCTAssertEqual(name, "Document")
    XCTAssertThrowsError(
      try check.rereadBusyTitle {
        reads += 1
        return "Document"
      })
    XCTAssertEqual(reads, 1)
    XCTAssertEqual(editor.writes, 1)
    // The reader is unable to reissue even the original serial.
    XCTAssertThrowsError(try editor.type())
    XCTAssertEqual(editor.writes, 1)
  }

  func testAReceiptFromAnotherActionOrViewCannotAuthorizeATitleRead() throws {
    for kind in ["set", "key"] {
      let editor = try Editor()
      XCTAssertNil(try editor.check(editor.type(kind: kind)))
    }
    let expired = try Editor()
    XCTAssertNil(try expired.check(expired.type(expired: true)))
    XCTAssertEqual(expired.writes, 0)
    for fault in ["time", "serial", "epoch", "window", "frame", "fence", "status"] {
      let editor = try Editor()
      let post = try editor.type()
      let fake = Submission(
        window: "doc", frame: 2, serial: fault == "serial" ? 2 : 1,
        epoch: fault == "epoch" ? 4 : 3, fence: 0, expires: 510, ref: "field",
        stroke: Stroke(kind: "text", text: "q"))
      let receipt = InputReceipt(
        fake, fault == "status" ? .refused : .posted, start: 10,
        finish: fault == "time" ? 11 : 10)
      XCTAssertNil(
        editor.check(
          receipt, window: fault == "window" ? "notes" : "doc",
          sequence: fault == "frame" ? 2 : 3, fence: fault == "fence" ? 1 : 0), fault)
      if fault != "serial" { XCTAssertNil(editor.check(post), fault) }
      XCTAssertEqual(editor.writes, 1)
    }
  }

  func testAnInterruptionBeforeOrDuringTheReadMakesItsResultUseless() throws {
    for fault in [
      "Stop", "resume", "hold", "disconnect", "epoch", "handoff", "motion", "time", "clock",
      "other",
    ] {
      for during in [false, true] {
        let editor = try Editor()
        let post = try editor.type()
        let check = try XCTUnwrap(editor.check(post))
        func interrupt() throws {
          switch fault {
          case "Stop": editor.gate.invalidate()
          case "resume":
            editor.gate.invalidate()
            editor.gate.resume()
          case "hold":
            editor.gate.setWorking(true)
            XCTAssertTrue(editor.gate.holdOnVoice())
          case "disconnect": editor.gate.disconnect()
          case "epoch": editor.gate.runtimeEpoch(4, blocked: false)
          case "handoff": editor.gate.arm(false)
          case "motion": editor.gate.setMotion(true, epoch: 3)
          case "time": editor.time += 400_000_000
          case "clock": editor.time = 9
          default: _ = try editor.type(2)
          }
        }
        if !during { try interrupt() }
        var reads = 0
        XCTAssertThrowsError(
          try check.rereadBusyTitle {
            reads += 1
            if during { try interrupt() }  // Re-enters the gate. Must not hold its lock.
            return "Document"
          }, fault)
        XCTAssertEqual(reads, during ? 1 : 0, fault)
        XCTAssertEqual(editor.writes, fault == "other" ? 2 : 1, fault)
      }
    }
  }

  func testFailedAdditionalReadIsFinalAndNeverCallsTheWriter() throws {
    let editor = try Editor()
    let post = try editor.type()
    let check = try XCTUnwrap(editor.check(post))
    XCTAssertThrowsError(try check.rereadBusyTitle { throw FlowError.unavailable })
    XCTAssertThrowsError(
      try check.rereadBusyTitle {
        XCTFail("Third read")
        return nil
      })
    XCTAssertEqual(editor.writes, 1)
  }
}
