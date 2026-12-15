import Foundation

#if canImport(CoreGraphics)
  import CoreGraphics
#endif

/// Evidence supplied by the native host, never by an input request. Only the
/// system Dock's screen-sized backing layer can be considered for additional
/// verification. The Dock itself and every other visible window still block.
public struct DockSurface {
  public let pid: Int32
  public let level: Int
  public let screen: CGRect
  public let work: CGRect

  public init?(pid: Int32, level: Int, screen: CGRect, work: CGRect) {
    guard pid > 0, level > 0, !work.isEmpty, !screen.isInfinite, screen.contains(work) else {
      return nil
    }
    self.pid = pid
    self.level = level
    self.screen = screen
    self.work = work
  }
}

/// Top-left screen points, front to back. A single-window capture can
/// contain a control that the person cannot see through another window.
public struct VisibleLayer: Equatable {
  public let window: UInt32
  public let pid: Int32
  public let bounds: CGRect
  public let alpha: Double

  public let level: Int?

  public init(window: UInt32, pid: Int32, bounds: CGRect, alpha: Double, level: Int? = nil) {
    self.level = level
    self.window = window
    self.pid = pid
    self.bounds = bounds
    self.alpha = alpha
  }

  public static func visible(
    _ target: CGRect, in window: UInt32, pid: Int32, layers: [VisibleLayer],
    ink: UInt32?, host: Int32, dock: DockSurface? = nil,
    confirmWindow: () -> Bool = { false }
  ) -> Bool {
    guard !target.isEmpty, !target.isInfinite else { return false }
    var checkBacking = false
    for layer in layers {
      guard layer.alpha.isFinite, (0...1).contains(layer.alpha),
        !layer.bounds.isInfinite
      else { return false }
      if layer.window == window {
        return layer.pid == pid && layer.alpha >= 0.99 && layer.bounds.contains(target)
          && (!checkBacking || confirmWindow())
      }
      if layer.alpha == 0 || (layer.pid == host && layer.window == ink) { continue }
      if layer.bounds.intersection(target).isEmpty { continue }
      guard !checkBacking, let dock, layer.pid == dock.pid, layer.level == dock.level,
        layer.bounds == dock.screen, layer.alpha == 1, dock.work.contains(target)
      else { return false }
      checkBacking = true
    }
    return false
  }
}
