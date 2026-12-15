import Foundation

/// Copy for an in-memory suggestion. The approve button accepts only a
/// locally bound token. Text from a provider is always displayed separately.
public struct GuideStep: Equatable {
  public let number: Int
  public let total: Int
  public let goal: String
  public let advice: String
  public let fromModel: Bool
  public let tour: Bool
  public let question: Bool
  public let applied: Bool
  public let reading: String
  public let edit: String
  public let token: String
  public let picture: PictureProposal?
  public let topics: Topics?

  /// Only the question identifier and one-based position may cross back.
  /// Display copy never becomes an instruction, an edit or an approval.
  public struct Topics: Equatable {
    public let id: String
    public let titles: [String]

    init?(_ fields: [String: Any]) {
      guard fields.count == 2,
        let id = fields["id"] as? String,
        id.range(of: #"^[a-f0-9]{32}\z"#, options: .regularExpression) != nil,
        let titles = fields["titles"] as? [String], (2...3).contains(titles.count),
        Set(titles.map { $0.lowercased() }).count == titles.count,
        titles.allSatisfy({
          $0.utf8.count <= 24
            && $0.range(of: #"^[A-Z][a-z]+(?: [a-z]+)*\z"#, options: .regularExpression) != nil
        })
      else { return nil }
      self.id = id
      self.titles = titles
    }

    public func request(at index: Int) -> [String: Any]? {
      guard titles.indices.contains(index) else { return nil }
      return ["type": "show_option", "id": id, "number": index + 1]
    }
  }

  public init?(_ data: [String: Any]) {
    guard data["active"] as? Bool == true,
      let number = data["number"] as? Int, (1...8).contains(number),
      let total = data["total"] as? Int, total == 0 || (number...8).contains(total),
      let goal = data["goal"] as? String, goal.count <= 180,
      let advice = data["advice"] as? String, !advice.isEmpty, advice.count <= 240,
      let fromModel = data["from_model"] as? Bool, let applied = data["applied"] as? Bool,
      let edit = data["edit"] as? String, edit.count <= 188,
      let token = data["token"] as? String, token.isEmpty == edit.isEmpty
    else { return nil }
    let isTour = data["tour"] as? Bool ?? false
    let asking = data["question"] as? Bool ?? false
    let reading = data["reading"] as? String ?? ""
    guard data["reading"] == nil || data["reading"] is String,
      reading.isEmpty
        || (reading.count <= 180 && !isTour && !asking && !fromModel
          && !applied && edit.isEmpty
          && !reading.unicodeScalars.contains(where: {
            CharacterSet.controlCharacters.contains($0) || CharacterSet.newlines.contains($0)
          }))
    else { return nil }
    self.reading = reading
    guard !asking || (!isTour && edit.isEmpty && !applied) else { return nil }
    guard !isTour || (edit.isEmpty && !applied && !fromModel && total > 0) else { return nil }
    if !edit.isEmpty {
      guard !applied, !fromModel,
        !edit.unicodeScalars.contains(where: {
          CharacterSet.controlCharacters.contains($0) || CharacterSet.newlines.contains($0)
        }), token.range(of: #"^[0-9a-f]{32}\z"#, options: .regularExpression) != nil
      else {
        return nil
      }
    }
    if let raw = data["picture"] {
      guard !token.isEmpty,
        let fields = raw as? [String: Any],
        let picture = PictureProposal(fields, edit: edit)
      else { return nil }
      self.picture = picture
    } else {
      picture = nil
    }
    if let raw = data["explore"] {
      guard asking, let fields = raw as? [String: Any], let topics = Topics(fields) else {
        return nil
      }
      self.topics = topics
    } else {
      topics = nil
    }
    self.number = number
    self.total = total
    self.goal = goal
    self.advice = advice
    self.fromModel = fromModel
    self.tour = isTour
    self.question = asking
    self.applied = applied
    self.edit = edit
    self.token = token
  }

  public var heading: String {
    if question { return topics == nil ? "Your turn" : "Explore" }
    if tour && total == 1 { return "Highlighted" }
    if tour { return "Control \(number) of \(total)" }
    return total == 0 ? "Step \(number)" : "Step \(number) of \(total)"
  }
  public var last: Bool { total == 0 ? applied || number == 8 : total == number }

  /// Preserve that an answer was composed for a question even if that
  /// question closes before the user presses Return.
  public static func reply(_ draft: String) -> String {
    let body = draft.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !body.isEmpty else { return "" }
    if body.range(
      of: #"^(?:i mean|reply to guide|my answer is)(?:[\s,:]+|$)"#,
      options: [.caseInsensitive, .regularExpression]) != nil
    {
      return body
    }
    return "Reply to guide " + body
  }

  public static func request(_ draft: String) -> String {
    let body = draft.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !body.isEmpty else { return "" }
    if body.range(
      of:
        #"^(?:(?:please|can you|could you|would you)\s+){0,2}(?:guide me|help me|walk me through|how (?:can|do|would|should) i|(?:show|teach|tell) me how to|what do i use to|which (?:tool|button|control) (?:can|should|do) i use to)\b"#,
      options: [.caseInsensitive, .regularExpression]) != nil
    {
      return body
    }
    return "Help me " + body
  }
}
