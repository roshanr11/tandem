import ApplicationServices
import BarCore
import Foundation

/// A single explicit search in the front app. This reader has no interaction
/// with the planner, document contents, input gate, microphone or clipboard.
enum MenuLookup {
  static var catalogueURL: URL {
    Bundle.main.bundleURL.appendingPathComponent("Contents/Resources/menu_topics.json")
  }

  // Nonisolated. Throw away both observations when the query or window changes.
  static func find(_ words: String, in target: Choice, catalogue: URL = catalogueURL) async throws
    -> [MenuIndex.Match]
  {
    guard target.labelsOnly else { throw FlowError.refused }
    let index = try MenuIndex(data: Data(contentsOf: catalogue))
    guard index.valid(words) else { throw FlowError.invalid }
    let titles = index.matchingTitles(words)
    guard !titles.isEmpty else { return [] }
    let search = Reader(target: target, index: index)
    let branches = index.branches(for: titles)
    func verified() throws -> [MenuIndex.Match] {
      let first = try search.lookFor(words, uniqueTitle: titles.count == 1, branches: branches)
      if !first.isEmpty {
        guard
          first == (try search.lookFor(words, uniqueTitle: titles.count == 1, branches: branches))
        else {
          throw FlowError.stale
        }
      }
      try Task.checkCancellation()
      return first
    }
    do {
      return try verified()
    } catch let failure as Inspection.ReadFailure
      where failure.status == AXError.cannotComplete.rawValue
    {
      // Some apps build the closed menu lazily. Discard *both* readings
      // on a transport timeout. Only a new agreeing pair on the original
      // window, within the original deadline, can yield a path.
      try await Task.sleep(for: .milliseconds(55))
      return try verified()
    }
  }

  private struct Reader {
    let target: Choice
    let index: MenuIndex
    private let deadline = ContinuousClock.now + .milliseconds(2500)

    init(target: Choice, index: MenuIndex) {
      self.target = target
      self.index = index
    }

    private func check() throws {
      try Task.checkCancellation()
      guard ContinuousClock.now < deadline, AXIsProcessTrusted() else { throw FlowError.stale }
    }

    private func owned(_ node: AXUIElement) throws -> Bool {
      try check()
      var pid: pid_t = 0
      return AXUIElementGetPid(node, &pid) == .success && pid == target.pid
        && AXUIElementSetMessagingTimeout(node, 0.16) == .success
    }

    private func verify(_ app: AXUIElement) throws {
      try check()
      try target.current()
      guard let selected = target.front, try owned(app),
        try Inspection.attribute(app, "AXFrontmost", Bool.self) == true,
        let focused = try Inspection.object(app, "AXFocusedWindow"),
        try owned(focused), CFEqual(selected, focused)
      else { throw FlowError.stale }
      let fields = try Inspection.attributes(
        focused, ["AXTitle", "AXSubrole", "AXModal", "AXSheets"])
      guard fields["AXTitle"] as? String == target.title,
        fields["AXSubrole"] as? String == "AXStandardWindow",
        fields["AXModal"].map({ $0 as? Bool == false }) ?? true,
        fields["AXSheets"].map({ ($0 as? [AXUIElement])?.isEmpty == true }) ?? true,
        !Inspection.excluded(target.title)
      else { throw FlowError.privateWindow }
      if let element = try Inspection.object(app, "AXFocusedUIElement") {
        guard try owned(element),
          try Inspection.attribute(element, "AXSubrole", String.self) != "AXSecureTextField"
        else { throw FlowError.privateWindow }
      }
    }

    private func children(_ node: AXUIElement, limit: Int) throws -> [AXUIElement] {
      try check()
      var entries: CFArray?
      let result = AXUIElementCopyAttributeValues(
        node, "AXChildren" as CFString, 0, limit + 1, &entries)
      if result == .attributeUnsupported || result == .noValue { return [] }
      guard result == .success else {
        throw Inspection.ReadFailure(attribute: "AXChildren", status: result.rawValue)
      }
      guard let items = entries as? [AXUIElement] else { throw FlowError.invalid }
      guard items.count <= limit else { throw FlowError.oversize }
      return items
    }

    private func name(_ node: AXUIElement, role: String) throws -> String? {
      guard try owned(node) else { return nil }
      let fields = try Inspection.attributes(node, ["AXRole", "AXTitle"])
      guard fields["AXRole"] as? String == role, let name = fields["AXTitle"] as? String,
        !name.isEmpty, name.utf8.count <= 120
      else { return nil }
      return name
    }

    private func contents(of item: AXUIElement) throws -> [AXUIElement] {
      let nested = try children(item, limit: 1)
      guard let container = nested.first, try owned(container),
        try Inspection.attribute(container, "AXRole", String.self) == "AXMenu"
      else { return [] }
      return try children(container, limit: 80)
    }

    func lookFor(_ query: String, uniqueTitle: Bool, branches: Set<String>) throws -> [MenuIndex
      .Match]
    {
      let app = AXUIElementCreateApplication(target.pid)
      try verify(app)
      guard let bar = try Inspection.object(app, "AXMenuBar"), try owned(bar),
        try Inspection.attribute(bar, "AXRole", String.self) == "AXMenuBar"
      else { return [] }
      var matches = [MenuIndex.Match]()
      var remaining = 256
      // For an unambiguous command name one real path is sufficient.
      // Avoid reading the rest of the app's menus after finding it.
      headings: for item in try children(bar, limit: 32) {
        guard let heading = try name(item, role: "AXMenuBarItem"), index.headings.contains(heading)
        else {
          continue
        }
        for command in try contents(of: item) {
          remaining -= 1
          guard remaining >= 0 else { throw FlowError.oversize }
          guard let label = try name(command, role: "AXMenuItem") else { continue }
          if index.submenus.contains(label) {
            guard branches.contains(label) else { continue }
            let entries = try contents(of: command)
            remaining -= entries.count
            guard remaining >= 0 else { throw FlowError.oversize }
            for entry in entries {
              if let child = try name(entry, role: "AXMenuItem"),
                let match = index.match([heading, label, child])
              {
                matches.append(match)
                if uniqueTitle && !index.find(query, in: [match]).isEmpty { break headings }
              }
            }
            if !entries.isEmpty { continue }
          }
          if let match = index.match([heading, label]) {
            matches.append(match)
            if uniqueTitle && !index.find(query, in: [match]).isEmpty { break headings }
          }
        }
      }
      try verify(app)
      let results = index.find(query, in: matches)
      try check()
      return results
    }
  }
}
