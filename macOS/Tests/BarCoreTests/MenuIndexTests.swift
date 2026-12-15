import XCTest

@testable import BarCore

final class MenuIndexTests: XCTestCase {
  private func index() throws -> MenuIndex {
    let here = URL(fileURLWithPath: #filePath)
    let repo = (0..<4).reduce(here) { path, _ in path.deletingLastPathComponent() }
    return try MenuIndex(
      data: Data(contentsOf: repo.appendingPathComponent("aftertouch/menu_topics.json")))
  }

  func testEveryPathNeedsFreshEvidence() throws {
    let menu = try index()
    for (query, observed) in [
      ("How do I look for a word?", ["Edit", "Find", "Find…"]),
      (
        "How do I check my spelling?",
        ["Edit", "Spelling and Grammar", "Show Spelling and Grammar…"]
      ),
      ("Which menu lets me turn on word wrap?", ["Document", "Word Wrap     "]),
      ("Make the letters bigger", ["Format", "Font", "Bigger"]),
      ("How do I make the colors pop?", ["Tools", "Adjust Color…"]),
      ("Where are line numbers?", ["View", "Line Numbers"]),
    ] {
      XCTAssertFalse(menu.matchingTitles(query).isEmpty)
      let expected = try XCTUnwrap(menu.match(observed))
      let other = try XCTUnwrap(menu.match(["Edit", "Select All"]))
      XCTAssertTrue(menu.find(query, in: [other]).isEmpty)
      XCTAssertEqual(menu.find(query, in: [other, expected, expected]), [expected])
      XCTAssertEqual(
        expected.title, observed.joined(separator: " → ").trimmingCharacters(in: .whitespaces))
    }
  }

  func testOnlyKnownNamesAndBranches() throws {
    let menu = try index()
    for parts in [
      [], ["File", "Find"], ["Edit", "Recent Documents", "Find…"], ["Edit", "Delete"],
      ["Format", "Font", "Document.txt"], ["View", "Zoom In\n"], ["Edit", "Find \u{202E}"],
      ["Window", "Find"], ["View", "Unknown", "Show Ruler"], ["Edit", "Paste"],
      ["Edit", "Find", "Find", "Find"], ["Edit", "Find", "Click me"], ["View", "Bold\t"],
    ] { XCTAssertNil(menu.match(parts)) }
    for words in ["", "\n", "what do I?", String(repeating: "a", count: 161)] {
      XCTAssertFalse(menu.valid(words))
    }
  }

  func testNoLookupForUnknownTasks() throws {
    let menu = try index()
    for query in ["show recent files", "rotate and send", "change my password", "", "find\n"] {
      XCTAssertTrue(menu.matchingTitles(query).isEmpty)
    }
  }

  func testNoGuessedDirection() throws {
    let menu = try index()
    XCTAssertEqual(menu.matchingTitles("select everything"), ["select all"])
    XCTAssertTrue(menu.matchingTitles("rotate").isSuperset(of: ["rotate left", "rotate right"]))
    let left = try XCTUnwrap(menu.match(["Tools", "Rotate Left"]))
    let right = try XCTUnwrap(menu.match(["Tools", "Rotate Right"]))
    XCTAssertTrue(menu.find("turn picture left", in: [right]).isEmpty)
    XCTAssertEqual(menu.find("turn picture right", in: [left, right]), [right])
    XCTAssertEqual(menu.find("rotate", in: [left, right]), [left, right])
    XCTAssertTrue(menu.find("rotate and send", in: [left, right]).isEmpty)
  }
}
