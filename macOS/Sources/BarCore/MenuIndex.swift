import Foundation

/// One local English vocabulary shared with the private X11 reader.
/// It describes command names and what they mean, never where to find them.
public struct MenuIndex: Sendable {
  public struct Match: Hashable, Sendable {
    public let parts: [String]
    public let hint: String
    public var title: String { parts.joined(separator: " → ") }
  }
  private struct Topic: Decodable, Sendable {
    let titles: [String]
    let terms: [String]
    let hint: String
    let submenus: Set<String>?
  }
  private struct Catalogue: Decodable {
    let headings: Set<String>
    let submenus: Set<String>
    let fillers: Set<String>
    let equivalents: [String: String]
    let topics: [Topic]
  }

  public let headings: Set<String>
  public let submenus: Set<String>
  private let fillers: Set<String>
  private let equivalents: [String: String]
  private let common: Set<String>
  private let subjects: Set<String> = ["layer", "image", "only", "whole", "current"]
  private let topics: [String: Topic]

  public init(data: Data) throws {
    guard data.count <= 128 * 1024 else { throw FlowError.oversize }
    let names = try JSONDecoder().decode(Catalogue.self, from: data)
    var topics = [String: Topic]()
    for topic in names.topics {
      for title in topic.titles {
        guard topics.updateValue(topic, forKey: title.lowercased()) == nil else {
          throw FlowError.invalid
        }
      }
    }
    self.headings = names.headings
    self.common = names.submenus
    self.submenus = names.topics.reduce(into: names.submenus) { union, topic in
      if let branches = topic.submenus { union.formUnion(branches) }
    }
    self.equivalents = names.equivalents
    self.fillers = names.fillers
    self.topics = topics
  }

  private func keywords(_ query: String) -> Set<String> {
    let tokens = query.lowercased().split { !$0.isASCII || (!$0.isLetter && !$0.isNumber) }
    var terms = [String]()
    let opener = tokens.starts(with: ["what", "if"]) ? 2 : 0
    for token in tokens.dropFirst(opener) {
      if token == "clockwise", terms.last == "counter" {
        terms[terms.count - 1] = "counterclockwise"
      } else {
        let word = String(token)
        terms.append(equivalents[word] ?? word)
      }
    }
    return Set(terms).subtracting(fillers)
  }

  public func valid(_ query: String) -> Bool {
    !query.isEmpty && query.utf8.count <= 160
      && query.rangeOfCharacter(from: .controlCharacters) == nil
      && !keywords(query).isEmpty
  }

  /// Avoid even reading the menu bar when none of the approved names can
  /// answer this question. A positive result still needs two live readings.
  public func matchingTitles(_ query: String) -> Set<String> {
    guard valid(query) else { return [] }
    let words = keywords(query)
    guard !words.isSubset(of: subjects) else { return [] }
    return Set(
      topics.compactMap { title, topic in
        let possible = (topic.titles + topic.terms).contains { words.isSubset(of: keywords($0)) }
        return possible ? title : nil
      })
  }

  /// A command can narrow the set of allowed branches before we inspect them.
  public func branches(for titles: Set<String>) -> Set<String> {
    titles.reduce(into: Set<String>()) { result, title in
      if let topic = topics[title] { result.formUnion(topic.submenus ?? common) }
    }
  }

  private func label(_ text: String) -> String {
    guard text.utf8.count <= 120,
      text.allSatisfy({ $0.isASCII || $0 == "…" || $0 == "°" }),
      text.rangeOfCharacter(from: .controlCharacters) == nil
    else { return "" }
    var name = text.trimmingCharacters(in: .whitespaces)
    if name.hasSuffix("…") {
      name.removeLast()
    } else if name.hasSuffix("...") {
      name.removeLast(3)
    }
    return name.trimmingCharacters(in: .whitespaces).lowercased()
  }

  private func key(_ parts: [String]) -> String {
    let name = label(parts.last ?? "")
    return name == "all" && parts.count == 2 && parts.first == "Select" ? "select all" : name
  }

  public func match(_ parts: [String]) -> Match? {
    guard parts.count == 2 || parts.count == 3, headings.contains(parts[0]),
      parts.count == 2 || submenus.contains(parts[1]),
      let last = parts.last, let topic = topics[key(parts)]
    else { return nil }
    return Match(
      parts: Array(parts.dropLast()) + [last.trimmingCharacters(in: .whitespaces)], hint: topic.hint
    )
  }

  /// Tie-break only on spelling and show equally good paths together.
  /// Every significant word must agree with the same title or phrase.
  public func find(_ query: String, in paths: [Match]) -> [Match] {
    guard valid(query) else { return [] }
    let words = keywords(query)
    guard !words.isSubset(of: subjects) else { return [] }
    var best = Int.max
    var results = Set<Match>()
    for path in paths {
      let title = key(path.parts)
      guard let heading = path.parts.first, let topic = topics[title] else { continue }
      if words.contains("layer") && heading != "Layer" && !keywords(title).contains("layer") {
        continue
      }
      if words.contains("image") && heading == "Layer" { continue }
      if words.contains("canvas") && heading != "Select" { continue }
      if words.isSuperset(of: ["whole", "image"]) && heading != "Image" { continue }
      let possible = (topic.titles + topic.terms).map(keywords).filter { words.isSubset(of: $0) }
      guard let excess = possible.map({ $0.subtracting(words).count }).min() else { continue }
      let score = label(query) == title ? -1 : excess
      if score < best {
        results.removeAll()
        best = score
      }
      if score == best { results.insert(path) }
    }
    return results.count <= 4 ? results.sorted { $0.title < $1.title } : []
  }
}
