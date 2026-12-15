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
  }
  private struct Catalogue: Decodable {
    let headings: Set<String>
    let submenus: Set<String>
    let fillers: Set<String>
    let topics: [Topic]
  }

  public let headings: Set<String>
  public let submenus: Set<String>
  private let fillers: Set<String>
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
    self.submenus = names.submenus
    self.fillers = names.fillers
    self.topics = topics
  }

  private func keywords(_ query: String) -> Set<String> {
    Set(
      query.lowercased().split { !$0.isASCII || (!$0.isLetter && !$0.isNumber) }
        .map(String.init)
    ).subtracting(fillers)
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
    return Set(
      topics.compactMap { title, topic in
        let possible = (topic.titles + topic.terms).contains { words.isSubset(of: keywords($0)) }
        return possible ? title : nil
      })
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

  public func match(_ parts: [String]) -> Match? {
    guard parts.count == 2 || parts.count == 3, headings.contains(parts[0]),
      parts.count == 2 || submenus.contains(parts[1]),
      let last = parts.last, let topic = topics[label(last)]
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
    var best = Int.max
    var results = Set<Match>()
    for path in paths {
      guard let last = path.parts.last, let topic = topics[label(last)] else { continue }
      let possible = (topic.titles + topic.terms).map(keywords).filter { words.isSubset(of: $0) }
      guard let excess = possible.map({ $0.subtracting(words).count }).min() else { continue }
      let score = label(query) == label(last) ? -1 : excess
      if score < best {
        results.removeAll()
        best = score
      }
      if score == best { results.insert(path) }
    }
    return Array(results.sorted { $0.title < $1.title }.prefix(4))
  }
}
