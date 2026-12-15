import Foundation
import XCTest

@testable import BarCore

final class ModelCheckTests: XCTestCase {
  func testDescribeActualSampleEvenOnFixedImageProfiles() {
    var setup = ModelSetup()
    for images in [false, true] {
      setup.images = images
      for id in ["compatible", "anthropic", "chat-private", "openrouter"] {
        XCTAssertEqual(ModelCheck.includesImage(for: id, setup: setup), images)
      }
      for id in ["responses", "llama", "ollama"] {
        XCTAssertTrue(ModelCheck.includesImage(for: id, setup: setup))
      }
      for id in ["offline", "llama-guide", "llama-labels", "ollama-labels"] {
        XCTAssertFalse(ModelCheck.includesImage(for: id, setup: setup))
      }
    }
  }

  func testSampleCannotUseAChangedOrUnconfirmedDestination() throws {
    let check = ModelCheck()
    let script = URL(fileURLWithPath: "/not-launched")
    var setup = ModelSetup()
    setup.model = "sample"
    let id = URL(fileURLWithPath: "/fixtures/compatible.toml")
    for wrong in [nil, "https://elsewhere.invalid/v1/chat/completions"] {
      XCTAssertThrowsError(
        try check.run(python: script, profile: id, setup: setup, consent: wrong) { _ in
          XCTFail("No sample was authorized.")
        }
      ) { guard case FlowError.refused = $0 else { return XCTFail("Expected a refusal") } }
    }
    XCTAssertThrowsError(
      try check.run(
        python: script, profile: URL(fileURLWithPath: "/fixtures/gemini.toml"),
        setup: setup
      ) { _ in XCTFail("Media streams require a separate session.") })
  }

  func testResultRejectsUnexpectedOrConnectedResponses() {
    func decode(_ connected: Bool, _ status: String = "match", _ exit: Int32 = 0)
      -> ModelCheckResult?
    {
      let body = """
        {"status":"\(status)","message":"private response","elapsed_ms":21,"sample_image":false,"connected":\(connected)}
        """
      return ModelCheckResult.parse(Data(body.utf8), exit: exit)
    }
    XCTAssertEqual(decode(false)?.status, .match)
    XCTAssertFalse(decode(false)?.message.contains("private response") ?? true)
    XCTAssertNil(decode(true))
    XCTAssertNil(decode(false, "new"))
    XCTAssertNil(decode(false, "match", 1))
    XCTAssertNil(decode(false, "rate", 0))
    XCTAssertEqual(decode(false, "other", 1)?.status, .other)
    XCTAssertNil(ModelCheckResult.parse(Data(repeating: 65, count: 2049), exit: 0))
  }

  func testCheckLaunchUsesOnlyTheChosenKey() throws {
    let task = Process()
    let app = URL(fileURLWithPath: "/fixtures/compatible.toml")
    var setup = ModelSetup()
    setup.endpoint = "https://model.example.invalid/v1/chat/completions"
    setup.model = "sample"
    try RuntimeCommand.configure(
      task, python: URL(fileURLWithPath: "/not-launched"),
      arguments: ["check-model"], profile: app, setup: setup, key: "private-sample-key")
    XCTAssertEqual(task.environment?["TANDEM_CHAT_API_KEY"], "private-sample-key")
    XCTAssertNil(task.environment?["OPENAI_API_KEY"])
    XCTAssertFalse((task.arguments ?? []).joined().contains("private-sample-key"))
  }

  func testRealInstalledRuntimeOnLocalSample() throws {
    let child = try ChildFixture()
    let check = ModelCheck()
    let result = expectation(description: "Local sample, no desktop")
    try check.run(python: child.executable, profile: nil, setup: ModelSetup()) { report in
      XCTAssertEqual(report?.status, .match)
      XCTAssertEqual(report?.images, false)
      result.fulfill()
    }
    wait(for: [result], timeout: 10)
  }
}
