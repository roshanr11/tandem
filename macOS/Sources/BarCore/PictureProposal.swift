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
      let frame = integer("frame"),
      let name = data["name"] as? String,
      let control = PictureControl(rawValue: name),
      let before = integer("before"), let after = integer("after"),
      edit == "\(name)  \(before) → \(after)"
    else { return nil }
    self.init(frame: frame, control: control, before: before, after: after)
  }

  init?(frame: Int, control: PictureControl, before: Int, after: Int) {
    guard (1...Int(Int32.max)).contains(frame),
      (-control.limit...control.limit).contains(before),
      (-control.limit...control.limit).contains(after),
      (1...5).contains(abs(after - before))
    else { return nil }
    self.frame = frame
    self.control = control
    self.before = before
    self.after = after
  }
}
