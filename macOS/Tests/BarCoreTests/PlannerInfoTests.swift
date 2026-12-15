import BarCore
import XCTest

final class PlannerInfoTests: XCTestCase {
  let sample = [
    "AFTERTOUCH_LLAMA_SOCKET": "/tmp/fake/private.sock",
    "OPENAI_API_KEY": "a", "GEMINI_API_KEY": "b",
    "OTHER_TOKEN": "c", "PATH": "untrusted", "HTTPS_PROXY": "http://invalid",
    "PYTHONPATH": "/untrusted", "HOME": "/fixture",
  ]

  func testLocalProfilesDoNotInheritProviderSecrets() {
    for id in ["offline", "ollama", "ollama-labels", "llama", "llama-guide", "llama-labels"] {
      let env = PlannerInfo.environment(for: id, source: sample)
      XCTAssertEqual(PlannerInfo(id).remote, false)
      XCTAssertEqual(env["HOME"], "/fixture")
      XCTAssertNotEqual(env["PATH"], "untrusted")
      XCTAssertEqual(env["AFTERTOUCH_LLAMA_SOCKET"] != nil, id.hasPrefix("llama"))
      for key in ["GEMINI_API_KEY", "OPENAI_API_KEY", "PYTHONPATH", "HTTPS_PROXY", "OTHER_TOKEN"] {
        XCTAssertNil(env[key])
      }
    }
  }

  func testOnlySelectedDestinationGetsItsKey() {
    for (id, key) in [("gemini", "GEMINI_API_KEY"), ("responses", "OPENAI_API_KEY")] {
      XCTAssertEqual(PlannerInfo(id).remote, true)
      let allowed = PlannerInfo.environment(for: id, source: sample)
      XCTAssertEqual(allowed[key], sample[key])
      XCTAssertEqual(Set(allowed.keys), Set([key, "PATH", "HOME"]))
    }
    XCTAssertNil(PlannerInfo("other").remote)
    XCTAssertEqual(
      Set(PlannerInfo.environment(for: "other", source: sample).keys), Set(["PATH", "HOME"]))
  }
}
