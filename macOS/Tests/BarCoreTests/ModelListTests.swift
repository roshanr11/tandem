import Foundation
import XCTest

@testable import BarCore

final class ModelListTests: XCTestCase {
  private func choices(
    _ names: [String], status: String = "ready", more: Bool = false, exit: Int32 = 0
  ) throws -> ModelChoices? {
    let data = try JSONSerialization.data(
      withJSONObject: ["names": names, "status": status, "more": more])
    return ModelChoices.parse(data, exit: exit)
  }

  func testNoListingCanBeDirectedToAProviderOrArbitraryPath() throws {
    var setup = ModelSetup()
    for id in ["responses", "anthropic", "gemini", "offline", "llama-guide", "openrouter", "x"] {
      XCTAssertNil(ModelSource(profile: id, setup: setup))
    }
    for id in ["llama", "llama-labels", "chat-private"] {
      XCTAssertEqual(ModelSource(profile: id, setup: setup)?.arguments, ["private"])
    }
    for id in ["ollama", "ollama-labels"] {
      XCTAssertEqual(ModelSource(profile: id, setup: setup)?.arguments, ["ollama"])
    }
    XCTAssertEqual(
      ModelSource(profile: "compatible", setup: setup)?.arguments,
      ["compatible", "--endpoint", "http://127.0.0.1:1234/v1/chat/completions"])
    for bad in [
      "https://service.invalid/v1/chat/completions", "http://localhost:8080/v1/chat/completions",
      setup.endpoint + "\n", setup.endpoint + "?test", setup.endpoint + "/",
      "http://127.0.0.1:65536/v1/chat/completions", "http://127.0.0.1:443/v1/chat/completions",
      "http://127.0.0.1:01337/v1/chat/completions", "http://127.0.0.1:1337/other/chat/completions",
    ] {
      setup.endpoint = bad
      XCTAssertNil(ModelSource(profile: "compatible", setup: setup))
    }
  }

  func testRefreshNeverSelectsANameAndOldMenuCannotChangeNewSetup() throws {
    var setup = ModelSetup()
    let original = try XCTUnwrap(ModelSource(profile: "ollama", setup: setup))
    let other = try XCTUnwrap(ModelSource(profile: "ollama-labels", setup: setup))
    var list = ModelList()
    let request = list.begin(original)
    list.finish(request, try choices(["a", "b"]))
    XCTAssertTrue(setup.model.isEmpty)
    let refresh = list.begin(original)
    // A person may still select a visible entry or type during the scan.
    setup.model = try XCTUnwrap(list.selected("b", from: request, current: original))
    XCTAssertNil(list.selected("c", from: request, current: original))
    list.finish(refresh, try choices(["a", "c"]))
    XCTAssertEqual(setup.model, "b")
    XCTAssertNil(list.selected("a", from: request, current: original))
    XCTAssertNil(list.selected("a", from: refresh, current: other))
    let stale = list.begin(original)
    let newest = list.begin(original)
    setup.model = "something-else"
    list.finish(stale, try choices(["obsolete"]))
    XCTAssertEqual(list.pending, newest)
    list.finish(newest, try choices(["current"]))
    list.finish(stale, try choices(["late"]))
    XCTAssertEqual(list.result?.names, ["current"])
    XCTAssertEqual(setup.model, "something-else")
    let changed = list.begin(other)
    XCTAssertNil(list.completed)
    XCTAssertNil(list.result)
    list = ModelList()
    list.finish(changed, try choices(["late"]))
    XCTAssertNil(list.result)
    XCTAssertNil(list.selected("current", from: newest, current: original))
  }

  func testNoServerTextOrMalformedChoiceInMenu() throws {
    for value in [
      "", "--help", "sk-test", "bearer-secret", "ghp-example", "github_pat_test",
      "a/../b", "../other", "a//b", "bad/", "test\n", "x\u{202e}", "source:cloud",
      "/private", "file:/private", String(repeating: "x", count: 97),
    ] {
      XCTAssertNil(try choices([value]), value)
    }
    XCTAssertNil(try choices(["a", "a"]))
    XCTAssertNil(try choices(["a"], more: true))
    XCTAssertNil(try choices(["a"], status: "empty", exit: 1))
    XCTAssertNil(try choices(["a"], status: "ready", exit: 1))
    XCTAssertNil(try choices([], status: "unknown", exit: 1))
    XCTAssertNil(try choices((0...16).map(String.init)))
    XCTAssertNotNil(try choices([], status: "privacy", exit: 1))
    XCTAssertEqual(try choices(["qwen3-vl:4b-instruct"])?.names, ["qwen3-vl:4b-instruct"])
  }
}
