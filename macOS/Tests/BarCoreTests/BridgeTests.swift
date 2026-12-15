import XCTest

@testable import BarCore

struct ChildFixture {
  let executable: URL
  let script: URL

  init() throws {
    let env = ProcessInfo.processInfo.environment
    guard let path = env["AFTERTOUCH_PYTHON"] else {
      throw XCTSkip("Point AFTERTOUCH_PYTHON at the installed runtime interpreter")
    }
    executable = URL(fileURLWithPath: path)
    script = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
      .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
      .appendingPathComponent("tests/native_child.py")
  }

  func jpeg(_ value: Int) throws -> Data {
    let task = Process()
    let bytes = Pipe()
    task.executableURL = executable
    task.arguments = [script.path, "--jpeg", String(value)]
    task.standardOutput = bytes
    try task.run()
    let data = bytes.fileHandleForReading.readDataToEndOfFile()
    task.waitUntilExit()
    XCTAssertEqual(task.terminationStatus, 0)
    return data
  }
}

/// Test the real stdio + media transport on either Linux or macOS.
/// This double deliberately has no OS input APIs or file access to a fixture.
final class BridgeTests: XCTestCase {
  func testOpeningTimeoutOnlyReflectsThisConnection() throws {
    let gate = Interlock()
    let first = try Link(interlock: gate, onMessage: { _ in }, onError: {})
    let second = try Link(interlock: Interlock(), onMessage: { _ in }, onError: {})
    defer {
      first.disconnect()
      second.disconnect()
    }
    let timeout: [String: Any] = [
      "kind": "scope_lost", "data": ["failure": "timeout", "text": "test-only"],
    ]
    let before = gate.fence
    first.noteOpening(.reading)
    let step = try XCTUnwrap(first.openingTimeout(timeout, connecting: true))
    XCTAssertEqual(step, .reading)
    XCTAssertTrue(step.hint.contains("finish loading"))
    XCTAssertFalse(step.hint.contains("test-only"))
    XCTAssertEqual(second.openingTimeout(timeout, connecting: true), .waiting)
    XCTAssertNil(first.openingTimeout(timeout, connecting: false))
    XCTAssertNil(
      first.openingTimeout(
        ["kind": "scope_lost", "data": ["failure": "unverified"]], connecting: true))
    XCTAssertNil(
      first.openingTimeout(["kind": "other", "data": ["failure": "timeout"]], connecting: true))
    XCTAssertNil(first.openingTimeout(["kind": "scope_lost", "data": [:]], connecting: true))
    first.noteOpening(.screenshot)
    XCTAssertEqual(first.openingTimeout(timeout, connecting: true), .screenshot)
    XCTAssertEqual(step, .reading)
    first.noteOpening(.writing)
    XCTAssertTrue(
      first.openingTimeout(timeout, connecting: true)?.hint.contains("smaller window") == true)
    XCTAssertEqual(gate.fence, before)
    XCTAssertFalse(gate.active)
  }

  func testLateWriterCannotDescribeANewerObservationOrReactivateControl() throws {
    let gate = Interlock()
    let link = try Link(interlock: gate, onMessage: { _ in }, onError: {})
    defer { link.disconnect() }
    let timeout: [String: Any] = ["kind": "scope_lost", "data": ["failure": "timeout"]]
    try gate.connect(windows: ["15"], authority: .slider)
    link.noteOpening(.writing)
    gate.invalidate()
    let fence = gate.fence
    link.noteOpening(.refreshing)
    link.noteOpening(.written)
    XCTAssertEqual(link.openingTimeout(timeout, connecting: true), .refreshing)
    XCTAssertTrue(gate.paused)
    XCTAssertEqual(gate.fence, fence)
    link.disconnect()
    link.noteOpening(.reading)
    XCTAssertNil(link.openingTimeout(timeout, connecting: true))
    XCTAssertFalse(gate.active)
  }

  func testPrivateMediaLifetimes() throws {
    func openLink() throws -> Link {
      try Link(interlock: Interlock(), onMessage: { _ in }, onError: {})
    }
    let first = try openLink()
    let second = try openLink()
    defer {
      first.disconnect()
      second.disconnect()
    }
    let fs = FileManager.default
    let path = first.mediaPath
    let folder = URL(fileURLWithPath: path).deletingLastPathComponent().path
    XCTAssertNotEqual(first.mediaPath, second.mediaPath)
    XCTAssertEqual(try fs.attributesOfItem(atPath: folder)[.posixPermissions] as? Int, 0o700)
    XCTAssertEqual(try fs.attributesOfItem(atPath: path)[.posixPermissions] as? Int, 0o600)
    first.disconnect()
    XCTAssertFalse(fs.fileExists(atPath: folder))
    XCTAssertTrue(fs.fileExists(atPath: second.mediaPath))
  }

  func testRealPythonEffectQuestionRoundTrip() throws {
    let child = try ChildFixture()
    let offered = expectation(description: "An unarmed question")
    let selected = expectation(description: "A fresh cue")
    let done = expectation(description: "Single explanation")
    let gate = Interlock()
    try gate.connect(windows: ["0"], authority: .slider, teaching: true)
    var link: Link!
    var choice: GuideStep.Topics?
    var marked = false
    var explained = false
    link = try Link(
      interlock: gate,
      onMessage: { message in
        guard let d = message["data"] as? [String: Any] else { return }
        do {
          switch message["event"] as? String {
          case "welcome":
            let w: [String: Any] = [
              "pid": 100, "display": "0", "window": "0", "app": "Tandem", "document": "Point Reyes",
              "bounds": [0, 0, 244, 168],
            ]
            link.send([
              "type": "connect", "control": true, "sliders": true, "local_sliders": true,
              "windows": [w],
            ])
          case "host.capture":
            let controls: [[String: Any]] = PictureControl.allCases.map { key in
              [
                "name": key.rawValue, "ref": key.id, "role": "slider", "value": 0,
                "low": -key.limit, "high": key.limit, "rect": key.rect, "step": 1, "enabled": true,
                "focused": false,
              ]
            }
            let header: [String: Any] = [
              "v": 1, "seq": d["seq"]!, "window": "0", "pointer": [-1, -1],
              "ns": DispatchTime.now().uptimeNanoseconds,
              "focused": true, "state": "same", "fence": d["fence"]!, "controls": controls,
              "local_sliders": true, "render_hash": String(repeating: "a", count: 64),
            ]
            link.frame(
              header: try JSONSerialization.data(withJSONObject: header), jpeg: Data(),
              labelsOnly: true)
          case "host.input":
            XCTFail("No input for an explanation")
          case "guide":
            if let guide = GuideStep(d) {
              if let topics = guide.topics {
                choice = topics
                XCTAssertTrue(guide.token.isEmpty)
                offered.fulfill()
              } else if guide.tour {
                XCTAssertTrue(guide.advice.contains("Saturation") && guide.token.isEmpty)
                explained = true
              }
            }
          case "overlay":
            if (d["rect"] as? [Int]) == PictureControl.saturation.rect { marked = true }
          default: break
          }
          if let reply = message["reply"] as? Int {
            if reply == 1 {
              link.send(["type": "pace", "seconds": 0.25])
              link.send(["type": "microphone", "enabled": false])
              gate.invalidate(pause: false)
              link.send(["type": "composing", "ns": DispatchTime.now().uptimeNanoseconds])
              gate.invalidate(pause: false)
              link.send(["type": "command", "text": "Help me improve this picture"])
            }
            if reply == 5 {
              XCTAssertEqual(d["status"] as? String, "guided")
              let menu = try XCTUnwrap(choice)
              let index = try XCTUnwrap(menu.titles.firstIndex(of: "Color intensity"))
              let action = try XCTUnwrap(menu.request(at: index))
              link.send(action)
              selected.fulfill()
            }
            if reply == 6 {
              XCTAssertEqual(d["status"] as? String, "guided", d["message"] as? String ?? "")
              XCTAssertTrue(marked && explained)
              XCTAssertFalse(gate.active)
              done.fulfill()
            }
          }
        } catch { XCTFail("Unexpected error \(error)") }
      }, onError: { XCTFail("Transport closed early") })
    defer {
      link.disconnect()
      link = nil
    }
    try link.run(python: child.executable, prefix: [child.script.path])
    wait(for: [offered, selected, done], timeout: 10, enforceOrder: true)
  }

  func testMissingOpeningImageTimesOutWithoutDispatch() throws {
    let child = try ChildFixture()
    let requested = expectation(description: "First frame requested")
    let timeout = expectation(description: "Private media read reached its deadline")
    let refused = expectation(description: "Connection was not granted")
    let gate = Interlock()
    try gate.connect(windows: ["15"], authority: .slider)
    var link: Link!
    link = try Link(
      interlock: gate,
      onMessage: { message in
        guard let d = message["data"] as? [String: Any] else { return }
        switch message["event"] as? String {
        case "welcome":
          let window: [String: Any] = [
            "pid": 100, "display": "4", "window": "15", "app": "Test",
            "document": "Still", "bounds": [0, 0, 120, 120],
          ]
          link.send(["type": "connect", "control": true, "sliders": true, "windows": [window]])
        case "host.capture":
          // Deliberately send no bytes. Exercise the real reader's deadline.
          XCTAssertEqual(d["seq"] as? Int, 1)
          link.noteOpening(.screenshot)
          requested.fulfill()
        case "host.input", "observation":
          XCTFail("An absent image cannot provide an observation or authorize input")
        case "trace":
          if let step = link.openingTimeout(d, connecting: true) {
            XCTAssertEqual(step, .screenshot)
            XCTAssertTrue(step.hint.contains("visible"))
            timeout.fulfill()
          }
        default:
          if message["reply"] as? Int == 1 {
            XCTAssertEqual(message["ok"] as? Bool, false)
            XCTAssertFalse(gate.active)
            refused.fulfill()
          }
        }
      }, onError: { XCTFail("Transport closed before reporting a result") })
    defer {
      link.disconnect()
      link = nil
    }
    try link.run(python: child.executable, prefix: [child.script.path])
    wait(for: [requested, timeout, refused], timeout: 12, enforceOrder: true)
  }

  func testPythonRoundTrip() throws {
    let child = try ChildFixture()
    let images = try [child.jpeg(0), child.jpeg(200)]
    let posted = expectation(description: "Host got a gated input")
    let confirmed = expectation(description: "Runtime accepted host receipt")
    let verified = expectation(description: "Fresh frame verified")
    let done = expectation(description: "Paused")
    let gate = Interlock()
    try gate.connect(windows: ["15"], authority: .slider)
    var value = 0
    var receipt: InputReceipt?
    var link: Link!
    link = try Link(
      interlock: gate,
      onMessage: { message in
        guard let d = message["data"] as? [String: Any] else { return }
        do {
          if let kind = message["event"] as? String {
            switch kind {
            case "welcome":
              let w: [String: Any] = [
                "pid": 100, "display": "4", "window": "15", "app": "Test",
                "document": "Still", "bounds": [0, 0, 120, 120],
              ]
              link.send(["type": "connect", "control": true, "sliders": true, "windows": [w]])
            case "host.capture":
              let el: [String: Any] = [
                "name": "Exposure", "ref": "one", "role": "slider", "low": 0,
                "high": 10, "value": value, "rect": [10, 10, 100, 24],
              ]
              var header: [String: Any] = [
                "v": 1, "seq": d["seq"]!, "window": "15", "pointer": [0, 0],
                "ns": DispatchTime.now().uptimeNanoseconds, "focused": true, "state": "one",
                "fence": gate.fence, "controls": [el],
              ]
              if let receipt, d["after"] as? Int == receipt.serial {
                header["receipt"] = try JSONSerialization.jsonObject(
                  with: JSONEncoder().encode(receipt))
              }
              link.frame(
                header: try JSONSerialization.data(withJSONObject: header), jpeg: images[value],
                initialImage: d["seq"] as? Int == 1)
            case "host.input":
              let post = try JSONDecoder().decode(
                Submission.self, from: JSONSerialization.data(withJSONObject: d))
              receipt = try gate.commit(post) { value = Int(post.stroke.value) }
              XCTAssertEqual(value, 1)
              posted.fulfill()
            case "trace":
              if d["kind"] as? String == "host_dispatch" { confirmed.fulfill() }
            default: break
            }
          }
          if let reply = message["reply"] as? Int {
            XCTAssertEqual(message["ok"] as? Bool, true)
            if reply == 1 { link.send(["type": "command", "text": "raise exposure by one"]) }
            if reply == 2 {
              XCTAssertEqual(d["status"] as? String, "verified")
              verified.fulfill()
              gate.invalidate()
              link.send(["type": "halt"])
            }
            if reply == 3 {
              XCTAssertEqual(d["status"] as? String, "paused")
              done.fulfill()
            }
          }
        } catch { XCTFail("Unexpected error \(error)") }
      }, onError: { XCTFail("Transport closed early") })
    defer {
      link.disconnect()
      link = nil
    }
    try link.run(python: child.executable, prefix: [child.script.path])
    wait(for: [posted, confirmed, verified, done], timeout: 10, enforceOrder: true)
    let timedOut: [String: Any] = ["kind": "scope_lost", "data": ["failure": "timeout"]]
    XCTAssertEqual(link.openingTimeout(timedOut, connecting: true), .written)
  }
}
