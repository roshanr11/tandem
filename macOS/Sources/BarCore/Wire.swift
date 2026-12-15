import Foundation

public struct Lines {
  private var pending = Data()
  public init() {}

  public mutating func accept(_ more: Data) throws -> [[String: Any]] {
    var messages: [[String: Any]] = []
    pending.append(more)
    while let lf = pending.firstIndex(of: 10) {
      let packet = pending[pending.startIndex..<lf]
      guard packet.count < 65_536,
        let object = try JSONSerialization.jsonObject(with: packet) as? [String: Any],
        object["v"] as? Int == 1,
        (object["event"] as? String != nil) != (object["reply"] as? Int != nil),
        object["data"] as? [String: Any] != nil
      else { throw FlowError.invalid }
      pending.removeSubrange(...lf)
      messages.append(object)
    }
    if pending.count >= 65_536 { throw FlowError.oversize }
    return messages
  }

  public static func packet(id: Int, fence: Int, action: [String: Any]) throws -> Data {
    guard id > 0, fence >= 0, action["type"] is String else { throw FlowError.invalid }
    var data = try JSONSerialization.data(withJSONObject: [
      "v": 1, "id": id, "fence": fence, "action": action,
    ])
    if data.count >= 65_536 { throw FlowError.oversize }
    data.append(10)
    return data
  }

  public static func media(metadata: Data, jpeg: Data, labelsOnly: Bool = false) throws -> Data {
    guard !metadata.isEmpty, metadata.count <= 256 * 1024,
      jpeg.isEmpty == labelsOnly, jpeg.count <= 12 * 1024 * 1024
    else { throw FlowError.oversize }
    var data = Data()
    for size in [metadata.count, jpeg.count] {
      var length = UInt32(size).bigEndian
      withUnsafeBytes(of: &length) { data.append(contentsOf: $0) }
    }
    data.append(metadata)
    data.append(jpeg)
    return data
  }
}

public enum Phase: String, Codable, CaseIterable {
  case disconnected, teaching, ready, listening, working, paused, review

  public var label: String {
    switch self {
    case .disconnected: return "Disconnected"
    case .teaching: return "Your turn"
    case .ready: return "Ready"
    case .listening: return "Listening"
    case .working: return "Working"
    case .paused: return "Paused"
    case .review: return "Review"
    }
  }
}

public struct Revision {
  public private(set) var interval: String?
  public private(set) var number = 0
  public private(set) var final = false
  public private(set) var text = ""
  private var retired = [String]()
  public init() {}

  @discardableResult public mutating func apply(
    id: String, revision: Int, text: String, final: Bool
  ) -> Bool {
    guard !id.isEmpty, revision > 0, !retired.contains(id) else { return false }
    if id == interval {
      guard !self.final, revision > number else { return false }
    } else if let prior = interval {
      retired.append(prior)
      if retired.count > 128 { retired.removeFirst() }
    }
    interval = id
    number = revision
    self.final = final
    self.text = text
    return true
  }
}
