import BarCore
import XCTest

final class PlannerInfoTests: XCTestCase {
  let sample = [
    "AFTERTOUCH_LLAMA_SOCKET": "/tmp/fake/private.sock",
    "OPENAI_API_KEY": "a", "GEMINI_API_KEY": "b",
    "ANTHROPIC_API_KEY": "d", "OPENROUTER_API_KEY": "e", "TANDEM_CHAT_API_KEY": "f",
    "OTHER_TOKEN": "c", "PATH": "untrusted", "HTTPS_PROXY": "http://invalid",
    "PYTHONPATH": "/untrusted", "HOME": "/fixture",
  ]

  func testLocalProfilesDoNotInheritProviderSecrets() {
    for id in [
      "offline", "ollama", "ollama-labels", "llama", "llama-guide", "llama-labels", "chat-private",
    ] {
      let env = PlannerInfo.environment(for: id, source: sample)
      XCTAssertEqual(PlannerInfo(id).remote, false)
      XCTAssertEqual(env["HOME"], "/fixture")
      XCTAssertNotEqual(env["PATH"], "untrusted")
      XCTAssertEqual(
        env["AFTERTOUCH_LLAMA_SOCKET"] != nil, id.hasPrefix("llama") || id == "chat-private")
      for key in [
        "GEMINI_API_KEY", "OPENAI_API_KEY", "PYTHONPATH", "HTTPS_PROXY", "OTHER_TOKEN",
        "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "TANDEM_CHAT_API_KEY",
      ] {
        XCTAssertNil(env[key])
      }
    }
  }

  func testOnlySelectedDestinationGetsItsKey() {
    for (id, key) in [
      ("gemini", "GEMINI_API_KEY"), ("responses", "OPENAI_API_KEY"),
      ("anthropic", "ANTHROPIC_API_KEY"), ("openrouter", "OPENROUTER_API_KEY"),
    ] {
      XCTAssertEqual(PlannerInfo(id).remote, true)
      let allowed = PlannerInfo.environment(for: id, source: sample)
      XCTAssertEqual(allowed[key], sample[key])
      XCTAssertEqual(Set(allowed.keys), Set([key, "PATH", "HOME"]))
    }
    XCTAssertEqual(
      Set(PlannerInfo.environment(for: "compatible", source: sample).keys), Set(["PATH", "HOME"]))
    XCTAssertNil(PlannerInfo("other").remote)
    XCTAssertEqual(
      Set(PlannerInfo.environment(for: "other", source: sample).keys), Set(["PATH", "HOME"]))
  }
}

final class ModelSetupTests: XCTestCase {
  func testCustomModelNeedsAnIDAndDoesNotReuseCredentials() throws {
    var setup = ModelSetup()
    XCTAssertNotNil(setup.problem(for: "compatible", key: ""))
    setup.model = "vendor/installed-model:latest"
    let args = try setup.arguments(for: "compatible", key: "")
    XCTAssertTrue(args.contains("--labels-only"))
    XCTAssertTrue(args.contains(setup.model))
    XCTAssertTrue(args.contains(setup.endpoint))
    XCTAssertThrowsError(try setup.arguments(for: "compatible", key: "EXAMPLE_ONLY"))
    setup.endpoint = "https://inference.example.invalid/v1/chat/completions"
    let secret = "EXAMPLE_ONLY"
    let hosted = try setup.arguments(for: "compatible", key: secret)
    XCTAssertTrue(hosted.contains("--use-chat-key"))
    XCTAssertFalse(hosted.joined().contains(secret))
    XCTAssertThrowsError(try setup.arguments(for: "offline", key: secret))
    setup.images = true
    XCTAssertTrue(try setup.arguments(for: "openrouter", key: secret).contains("--include-images"))
    XCTAssertFalse(try setup.arguments(for: "openrouter", key: secret).contains(setup.endpoint))
  }

  func testProfileLimitsMatchTheChildBeforeStarting() throws {
    var setup = ModelSetup()
    setup.model = "vendor/model"
    XCTAssertNil(setup.problem(for: "llama", key: ""))
    XCTAssertNil(setup.problem(for: "ollama-labels", key: ""))
    XCTAssertNotNil(setup.problem(for: "responses", key: ""))
    XCTAssertNotNil(setup.problem(for: "gemini", key: ""))
    XCTAssertNil(setup.problem(for: "compatible", key: ""))
    setup.model = "private-cloud"
    XCTAssertNotNil(setup.problem(for: "ollama", key: ""))
    setup.model = "local"
    setup.endpoint = "https://demo.invalid:443/v1/chat/completions"
    XCTAssertNotNil(setup.problem(for: "compatible", key: ""))
    setup.format = "schema"
    XCTAssertTrue(try setup.arguments(for: "chat-private", key: "").contains("schema"))
  }

  func testSettingsNeverConstructServerFlagsFromAnInstruction() throws {
    var setup = ModelSetup()
    for bad in ["--bad-arg", "id\nmore", "ghp-test", "sk-example", "a b"] {
      setup.model = bad
      XCTAssertThrowsError(try setup.arguments(for: "compatible", key: ""))
    }
    setup.model = "demo"
    for bad in [
      "https://user@host/chat/completions", "http://other/v1/chat/completions",
      "http://127.0.0.1:90000/chat/completions", "https://host/v1/chat/completions?token=other",
    ] {
      setup.endpoint = bad
      XCTAssertThrowsError(try setup.arguments(for: "compatible", key: ""))
    }
    XCTAssertEqual(try ModelSetup().arguments(for: "offline", key: ""), [])
  }
}
