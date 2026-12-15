import Foundation
#if canImport(CoreGraphics)
  import CoreGraphics
#endif

/// Convert an on-screen bar inset from AppKit points to Quartz points.
/// Refuse the entire inset if its margin overlaps an authorized window.
public enum PointerRest {
  public static func position(
    pad: CGRect, visibleScreen: CGRect, mainTop: CGFloat, selected: [CGRect],
    phase: Phase, active: Bool, buttons: Int
  ) -> CGPoint? {
    guard phase == .teaching || phase == .paused, !active, buttons == 0,
      !selected.isEmpty, mainTop.isFinite, !pad.isEmpty, !pad.isInfinite,
      pad.width >= 76, pad.height >= 76, visibleScreen.contains(pad)
    else { return nil }
    let area = CGRect(
      x: pad.minX, y: mainTop - pad.maxY, width: pad.width, height: pad.height)
    guard
      selected.allSatisfy({
        !$0.isEmpty && !$0.isInfinite && !area.insetBy(dx: -6, dy: -6).intersects($0)
      })
    else { return nil }
    return CGPoint(x: area.midX, y: area.midY)
  }
}
