import CoreFoundation
import Foundation

/// Display data only. This value has no approval handle, image or input path.
/// It can describe just one small, exact edit to the local practice picture.
public struct PictureProposal: Equatable, Sendable {
  public let frame: Int
  public let control: PictureControl
  public let before: Int
  public let after: Int

  init?(_ data: [String: Any], edit: String) {
    func integer(_ name: String) -> Int? {
      guard let value = data[name] as? NSNumber,
        CFGetTypeID(value) != CFBooleanGetTypeID()
      else { return nil }
      return Int(exactly: value.doubleValue)
    }
    guard data.count == 4,
      let frame = integer("frame"), (1...Int(Int32.max)).contains(frame),
      let name = data["name"] as? String,
      let control = PictureControl(rawValue: name),
      let before = integer("before"), let after = integer("after"),
      (-control.limit...control.limit).contains(before),
      (-control.limit...control.limit).contains(after),
      (1...5).contains(abs(after - before)),
      edit == "\(name)  \(before) → \(after)"
    else { return nil }
    self.frame = frame
    self.control = control
    self.before = before
    self.after = after
  }
}
