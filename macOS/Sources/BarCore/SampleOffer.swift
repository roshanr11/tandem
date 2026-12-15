import CoreFoundation
import Foundation

/// Display-only copy of a gesture. Buttons return a side and token, never
/// a numeric target or a string a planner could interpret as an instruction.
public struct SampleOffer: Equatable, Sendable {
  public enum Side: String, Sendable { case earlier, later, keep }
  public struct Option: Equatable, Sendable, Identifiable {
    public let side: Side
    public let value: String
    public var id: String { side.rawValue }
    public var title: String { side.rawValue.capitalized + "  " + value }
  }

  public let name: String
  public let token: String
  public let options: [Option]
  private let pictureFrame: Int?

  public init?(_ data: [String: Any]) {
    func number(_ key: String) -> NSNumber? {
      guard let n = data[key] as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID(),
        n.doubleValue.isFinite, n.stringValue.count <= 18
      else { return nil }
      return n
    }
    func display(_ n: NSNumber) -> String {
      let text = n.stringValue
      return text.hasSuffix(".0") ? String(text.dropLast(2)) : text
    }
    guard let active = data["active"] as? NSNumber, CFGetTypeID(active) == CFBooleanGetTypeID(),
      active.boolValue, let label = data["name"] as? String,
      !label.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, label.count <= 128,
      !label.unicodeScalars.contains(where: {
        CharacterSet.controlCharacters.contains($0) || CharacterSet.newlines.contains($0)
      }), let binding = data["token"] as? String, binding.utf8.count == 32,
      binding.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }),
      let current = number("current")
    else { return nil }
    var seen = Set([current.doubleValue])
    var choices = [Option]()
    for side in [Side.earlier, Side.later] where data[side.rawValue] != nil {
      guard let n = number(side.rawValue), seen.insert(n.doubleValue).inserted else { return nil }
      choices.append(Option(side: side, value: display(n)))
    }
    guard !choices.isEmpty else { return nil }
    choices.append(Option(side: .keep, value: display(current)))
    if data["picture_frame"] != nil {
      guard let n = number("picture_frame"), let frame = Int(exactly: n.doubleValue),
        (1...Int(Int32.max)).contains(frame)
      else { return nil }
      pictureFrame = frame
    } else {
      pictureFrame = nil
    }
    options = choices
    name = label
    token = binding
  }

  /// A comparison has no approval token. Keep is never a new edit.
  public func preview(_ option: Option) -> PictureProposal? {
    guard let frame = pictureFrame, option.side != .keep, options.contains(option),
      let control = PictureControl(rawValue: name),
      let current = options.first(where: { $0.side == .keep }),
      let before = Int(current.value), let after = Int(option.value)
    else { return nil }
    return PictureProposal(frame: frame, control: control, before: before, after: after)
  }

  public func packet(_ option: Option) -> [String: Any]? {
    guard options.contains(option) else { return nil }
    return ["type": "choose_sample", "token": token, "choice": option.id]
  }
}
