import Foundation

/// Check only the capabilities this particular connection actually uses.
/// In-app practice must keep working even on a Mac with no TCC grants.
public enum ViewAccess {
  case inApp, frontLabels, window

  public func available(
    accessibility: @autoclosure () -> Bool, screen: @autoclosure () -> Bool
  ) -> Bool {
    switch self {
    case .inApp: return true
    case .frontLabels: return accessibility()
    case .window: return accessibility() && screen()
    }
  }
}

/// A tiny editor owned by the app. Coordinates are local to the three
/// displayed rows, never desktop coordinates. No path to another window,
/// file, text, AX element, pointer or key exists here.
public enum PictureControl: String, CaseIterable, Sendable {
  case saturation = "Saturation"
  case exposure = "Exposure"
  case warmth = "Warmth"
  public var limit: Int { self == .exposure ? 3 : 50 }
  public static let width = 244
  public static let row = 56
  public var rect: [Int] {
    let y = self == .saturation ? 0 : self == .exposure ? 1 : 2
    return [0, y * Self.row, Self.width, Self.row]
  }

  public var id: String { "picture." + rawValue.lowercased() }
}

public final class PictureControls {
  public static let window = "0"
  public let identity = UUID().uuidString
  public private(set) var revision: UInt64 = 0
  public private(set) var receipt: InputReceipt?
  private var values = Dictionary(uniqueKeysWithValues: PictureControl.allCases.map { ($0, 0) })
  private var sequence = 0
  // A display-only proof. A busy main thread can fall behind many identical
  // reads. Keep one contiguous run without extending the ten input snapshots.
  private var illustration: (first: Int, fence: Int)?
  private var snapshots = [Int: (revision: UInt64, fence: Int)]()

  public init() {}
  public subscript(_ key: PictureControl) -> Int { values[key, default: 0] }

  // The owner serializes every call, including the observer. Any
  // manual change permanently invalidates earlier observations, including
  // a change immediately followed by its inverse.
  @discardableResult public func move(_ key: PictureControl, to value: Int) -> Bool {
    guard (-key.limit...key.limit).contains(value), value != self[key] else { return false }
    values[key] = value
    revision += 1
    illustration = nil
    snapshots.removeAll(keepingCapacity: true)
    return true
  }

  public func observe(
    window: String, sequence next: Int, after: Int, fence: Int, rendered: Bool
  ) throws -> InputReceipt? {
    guard window == Self.window, next == sequence + 1, after == (receipt?.serial ?? 0) else {
      throw FlowError.stale
    }
    sequence = next
    snapshots = snapshots.filter { $0.key + 10 > next }
    if rendered {
      snapshots[next] = (revision, fence)
      if illustration?.fence != fence { illustration = (next, fence) }
    } else {
      illustration = nil
    }
    return receipt
  }

  /// A proposed image must start from a rendered observation. Even a
  /// round trip to the same slider values retires the original snapshot.
  func canPreview(_ proposed: PictureProposal, fence: Int) -> Bool {
    guard let run = illustration else { return false }
    return run.fence == fence && (run.first...sequence).contains(proposed.frame)
      && self[proposed.control] == proposed.before
  }

  @discardableResult public func apply(_ request: Submission, gate: Interlock, visible: Bool) throws
    -> Bool
  {
    let stroke = request.stroke
    guard request.window == Self.window, request.serial == (receipt?.serial ?? 0) + 1,
      Authority.slider.permits(stroke),
      let key = PictureControl.allCases.first(where: { $0.id == request.ref }),
      let value = Int(exactly: stroke.value), (-key.limit...key.limit).contains(value)
    else { throw FlowError.refused }
    if let veto = gate.retireIfRevoked(request) {
      receipt = veto
      return false
    }
    guard let snapshot = snapshots[request.frame], snapshot.revision == revision,
      snapshot.fence == request.fence, visible,
      value != self[key], abs(value - self[key]) <= 20
    else { throw FlowError.stale }
    // No rendering, UI notification or I/O while holding the stop gate.
    receipt = try gate.commit(request) {
      guard self.move(key, to: value) else { throw FlowError.refused }
    }
    return receipt?.status == .posted
  }
}
