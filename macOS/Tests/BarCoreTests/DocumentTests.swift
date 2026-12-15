import Foundation
import XCTest

@testable import BarCore

/// Exercise the actual Swift gate, private pipe, Python service and document
/// policy. The frame and editor here are synthetic. No OS grants are needed.
private final class DocumentHost {
  typealias Message = [String: Any]
  private let inbox = NSCondition()
  private var queue: [Message] = []
  private var link: Link!
  private let jpeg: Data
  private var number = 0
  private var receipt: InputReceipt?
  private let editing: Bool
  // Only the synthetic host can fix the instant of the pre-call check.
  // The production clock and all real application tests use system uptime.
  private var preflightTime: UInt64?
  private(set) lazy var gate = Interlock(now: { [weak self] in
    self?.preflightTime ?? DispatchTime.now().uptimeNanoseconds
  })
  private(set) var text = "Field notes"
  private(set) var posts = 0
  private(set) var verifiedPosts = 0
  private(set) var cues = 0
  private(set) var attempts = 0
  private(set) var step: GuideStep?
  var selection = false
  var atEnd = true
  var takeOverNext = false
  var expireBeforeText = 0
  var duringExpiry: (() -> Void)?
  private(set) var frames: [Int] = []

  init(editing: Bool) throws {
    self.editing = editing
    let fixture = try ChildFixture()
    jpeg = try fixture.jpeg(75)
    link = try Link(
      interlock: gate, onMessage: { [weak self] in self?.accept($0) },
      onError: { [weak self] in self?.accept([:]) })
    #if os(macOS)
      let config = fixture.script.deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("configs/offline.toml")
      try link.run(python: fixture.executable, profile: config)
    #else
      // The production CLI deliberately requires macOS for --native-pipe.
      try link.run(python: fixture.executable, prefix: [fixture.script.path])
    #endif
    let welcome = try next(until: Date().addingTimeInterval(10))
    XCTAssertEqual(welcome["event"] as? String, "welcome")
    let data = try XCTUnwrap(welcome["data"] as? Message)
    XCTAssertEqual(data["phase"] as? String, "disconnected")
    XCTAssertEqual(data["local_only"] as? Bool, true)
    XCTAssertFalse(gate.active)
    try gate.connect(windows: ["15"], authority: editing ? .plainText : [])
    let window: Message = [
      "pid": 100, "display": "4", "window": "15", "app": "TextEdit",
      "document": "Practice", "bounds": [0, 0, 120, 120],
    ]
    let connected = try send([
      "type": "connect", "control": editing, "text": editing, "windows": [window],
    ])
    XCTAssertEqual(connected["teaching"] as? Bool, !editing)
    XCTAssertEqual(connected["muted"] as? Bool, true)
  }

  deinit { link?.disconnect() }

  func disconnect() {
    link.disconnect()
    XCTAssertFalse(gate.active)
    XCTAssertFalse(FileManager.default.fileExists(atPath: link.mediaPath))
  }

  private func accept(_ message: Message) {
    inbox.lock()
    queue.append(message)
    inbox.signal()
    inbox.unlock()
  }

  private func next(until end: Date) throws -> Message {
    inbox.lock()
    defer { inbox.unlock() }
    while queue.isEmpty {
      guard inbox.wait(until: end) else { throw FlowError.unavailable }
    }
    let message = queue.removeFirst()
    guard !message.isEmpty else { throw FlowError.lost }
    return message
  }

  private func capture(_ data: Message) throws {
    var field: Message = [
      "name": "Document", "ref": "e1", "role": "text", "rect": [5, 5, 110, 100],
      "focused": true, "enabled": true,
    ]
    if editing {
      field["content"] = text
      field["caret"] = atEnd ? text.unicodeScalars.count : 0
      if selection { field["selection"] = [0, 1] }
    }
    var header: Message = [
      "v": 1, "seq": data["seq"]!, "window": "15", "pointer": [-1, -1],
      "ns": DispatchTime.now().uptimeNanoseconds, "focused": true, "state": "doc",
      "fence": data["fence"]!, "controls": [field], "coherent": true,
    ]
    if let receipt, data["after"] as? Int == receipt.serial {
      header["receipt"] = try JSONSerialization.jsonObject(with: JSONEncoder().encode(receipt))
    }
    link.frame(header: try JSONSerialization.data(withJSONObject: header), jpeg: jpeg)
  }

  private func post(_ data: Message) throws {
    let request = try JSONDecoder().decode(
      Submission.self, from: JSONSerialization.data(withJSONObject: data))
    attempts += 1
    XCTAssertEqual(request.ref, "e1")
    if request.stroke.kind == "key" {
      XCTAssertEqual(request.stroke.keys, ["cmd", "down"])
      receipt = try gate.commit(request) {
        posts += 1
        atEnd = true
      }
      return
    }
    XCTAssertEqual(request.stroke.kind, "text")
    frames.append(request.frame)
    if expireBeforeText > 0 {
      expireBeforeText -= 1
      // Make the check occur *at* expiry even when the scheduler resumes
      // us late. Wait until then before the next capture so that receipt
      // order is also valid against the live child process's clock.
      preflightTime = request.expires_ns
      defer { preflightTime = nil }
      receipt = try gate.commit(request) { XCTFail("Expired text reached the application") }
      let deadline = DispatchTime(uptimeNanoseconds: request.expires_ns)
      _ = DispatchSemaphore(value: 0).wait(timeout: deadline)
      XCTAssertEqual(receipt?.status, .expired)
      duringExpiry?()
      return
    }
    if takeOverNext {
      takeOverNext = false
      gate.invalidate()
      XCTAssertThrowsError(try gate.commit(request) { XCTFail("Stale post") })
      receipt = try XCTUnwrap(gate.retireIfRevoked(request))
      number += 1
      link.send(["type": "physical", "event": "key", "ns": DispatchTime.now().uptimeNanoseconds])
      return
    }
    receipt = try gate.commit(request) {
      posts += 1
      text += request.stroke.text
    }
  }

  func send(_ action: Message) throws -> Message {
    number += 1
    link.send(action)
    let end = Date().addingTimeInterval(10)
    while Date() < end {
      let packet = try next(until: end)
      let data = try XCTUnwrap(packet["data"] as? Message)
      if let id = packet["reply"] as? Int {
        if id != number { continue }  // the interrupted instruction can retire later
        XCTAssertEqual(packet["ok"] as? Bool, true)
        return data
      }
      switch packet["event"] as? String {
      case "guide": step = GuideStep(data)
      case "host.capture": try capture(data)
      case "host.input": try post(data)
      case "trace" where data["kind"] as? String == "host_dispatch": verifiedPosts += 1
      case "overlay" where data["window"] as? String == "15": cues += 1
      default: break
      }
    }
    throw FlowError.unavailable
  }

  func command(_ words: String) throws -> String {
    if !gate.paused {
      gate.invalidate(pause: false)
      _ = try send(["type": "composing", "ns": DispatchTime.now().uptimeNanoseconds])
      gate.invalidate(pause: false)
    }
    return try XCTUnwrap(send(["type": "command", "text": words])["status"] as? String)
  }
}

final class DocumentTests: XCTestCase {
  func testMoveToEndBeforeInsertingInAnExistingDocument() throws {
    let host = try DocumentHost(editing: true)
    defer { host.disconnect() }
    host.atEnd = false
    XCTAssertEqual(try host.command("Go to end"), "verified")
    XCTAssertEqual(host.attempts, 1)
    XCTAssertTrue(host.atEnd)
    XCTAssertEqual(host.text, "Field notes")
    XCTAssertEqual(try host.command("type \" — More\""), "verified")
    XCTAssertEqual(host.text, "Field notes — More")
  }

  func testTeachingNeedsNoDocumentContentAndCannotEdit() throws {
    let host = try DocumentHost(editing: false)
    XCTAssertEqual(try host.command("Show me Document"), "shown")
    XCTAssertGreaterThan(host.cues, 0)
    XCTAssertEqual(try host.command("Show me Missing"), "question")
    XCTAssertNotEqual(try host.command("type X"), "verified")
    XCTAssertEqual(host.attempts, 0)
    XCTAssertEqual(host.text, "Field notes")
    host.disconnect()
  }

  func testGuideCanShowThenVerifyAnExplicitNonRepeatableEdit() throws {
    let host = try DocumentHost(editing: true)
    defer { host.disconnect() }
    XCTAssertEqual(try host.command("help me type \" — Jo\""), "guided")
    let step = try XCTUnwrap(host.step)
    XCTAssertEqual(step.edit, "Insert “ — Jo” in Document")
    XCTAssertFalse(step.token.isEmpty)
    XCTAssertEqual(host.attempts, 0)
    let button = ["type": "apply_step", "token": step.token]
    XCTAssertEqual(try host.send(button)["status"] as? String, "verified")
    XCTAssertEqual(host.text, "Field notes — Jo")
    XCTAssertTrue(try XCTUnwrap(host.step).applied)
    let previous = host.attempts
    XCTAssertEqual(try host.send(button)["status"] as? String, "held")
    XCTAssertEqual(host.attempts, previous)
    XCTAssertEqual(try host.command("next step"), "cleared")
    XCTAssertNil(host.step)
  }

  func testReviewBecomesStaleWithSelectionOrNativeFence() throws {
    for changedSelection in [true, false] {
      let host = try DocumentHost(editing: true)
      defer { host.disconnect() }
      XCTAssertEqual(try host.command("Guide me through type X"), "guided")
      let step = try XCTUnwrap(host.step)
      if changedSelection { host.selection = true } else { host.gate.invalidate(pause: false) }
      let button = ["type": "apply_step", "token": step.token]
      XCTAssertEqual(try host.send(button)["status"] as? String, "held")
      XCTAssertEqual(host.attempts, 0)
    }
  }

  func testOneExactInsertionThenTakeoverAndExplicitResume() throws {
    let host = try DocumentHost(editing: true)
    let suffix = " — Jo, Inez, and Jules."
    XCTAssertEqual(try host.command("type \"" + suffix + "\""), "verified")
    XCTAssertEqual(host.text, "Field notes" + suffix)
    XCTAssertEqual(host.posts, suffix.unicodeScalars.count)
    XCTAssertEqual(host.verifiedPosts, host.posts)
    host.takeOverNext = true
    XCTAssertEqual(try host.command("type Z"), "paused")
    XCTAssertTrue(host.gate.paused)
    XCTAssertEqual(try host.command("type X"), "paused")
    host.gate.resume()
    XCTAssertEqual(try host.send(["type": "resume"])["status"] as? String, "ready")
    XCTAssertEqual(try host.command("Show me Document"), "shown")
    XCTAssertEqual(host.attempts, host.posts + 1)
    XCTAssertEqual(host.text, "Field notes" + suffix)
    host.disconnect()
    host.gate.resume()
    XCTAssertFalse(host.gate.active)
  }

  func testSelectionRefusesReplacement() throws {
    let host = try DocumentHost(editing: true)
    host.selection = true
    XCTAssertNotEqual(try host.command("type X"), "verified")
    XCTAssertEqual(host.attempts, 0)
    host.disconnect()
  }
}

extension DocumentTests {
  func testOneMissedPreflightNeedsANewFrameAndNoDuplicateText() throws {
    let host = try DocumentHost(editing: true)
    defer { host.disconnect() }
    host.expireBeforeText = 1
    XCTAssertEqual(try host.command("type QA"), "verified")
    XCTAssertEqual(host.attempts, 3)
    XCTAssertEqual(Set(host.frames).count, 3)
    XCTAssertEqual(host.posts, 2)
    XCTAssertEqual(host.verifiedPosts, 2)
    XCTAssertEqual(host.text, "Field notesQA")
  }

  func testNoFreshCheckAfterSelectionChange() throws {
    let host = try DocumentHost(editing: true)
    defer { host.disconnect() }
    host.expireBeforeText = 1
    host.duringExpiry = { [weak host] in host?.selection = true }
    XCTAssertNotEqual(try host.command("type QA"), "verified")
    XCTAssertEqual(host.attempts, 1)
    XCTAssertEqual(host.posts, 0)
    XCTAssertEqual(host.text, "Field notes")
  }

  func testSecondMissedPreflightCannotLoopOrRenewAnApproval() throws {
    let host = try DocumentHost(editing: true)
    defer { host.disconnect() }
    XCTAssertEqual(try host.command("Help me type QA"), "guided")
    let step = try XCTUnwrap(host.step)
    let button = ["type": "apply_step", "token": step.token]
    host.expireBeforeText = 2
    XCTAssertEqual(try host.send(button)["status"] as? String, "held")
    XCTAssertEqual(try host.send(button)["status"] as? String, "held")
    XCTAssertEqual(host.attempts, 2)
    XCTAssertEqual(host.posts, 0)
    XCTAssertEqual(host.text, "Field notes")
  }
}
