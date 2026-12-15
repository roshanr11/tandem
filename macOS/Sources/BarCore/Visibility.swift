import Foundation
#if canImport(CoreGraphics)
  import CoreGraphics
#endif

/// Top-left screen points, front to back. A single-window capture can
/// contain a control that the person cannot see through another window.
public struct VisibleLayer: Equatable {
  public let window: UInt32
  public let pid: Int32
  public let bounds: CGRect
  public let alpha: Double

  public init(window: UInt32, pid: Int32, bounds: CGRect, alpha: Double) {
    self.window = window
    self.pid = pid
    self.bounds = bounds
    self.alpha = alpha
  }

  public static func visible(
    _ target: CGRect, in window: UInt32, pid: Int32, layers: [VisibleLayer],
    ink: UInt32?, host: Int32
  ) -> Bool {
    guard !target.isEmpty, !target.isInfinite else { return false }
    for layer in layers {
      guard layer.alpha.isFinite, (0...1).contains(layer.alpha),
        !layer.bounds.isInfinite
      else { return false }
      if layer.window == window {
        return layer.pid == pid && layer.alpha >= 0.99 && layer.bounds.contains(target)
      }
      if layer.alpha == 0 || (layer.pid == host && layer.window == ink) { continue }
      if !layer.bounds.intersection(target).isEmpty { return false }
    }
    return false
  }
}
