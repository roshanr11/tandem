import Foundation

#if canImport(CoreGraphics)
  import CoreGraphics
#endif

/// AppKit coordinates increase upwards. Keep the stop end of the panel
/// stationary as a suggestion, a longer transcript or a notice appears.
public enum BarPlacement {
  public static func fit(
    size: CGSize, previous: CGRect?, work: CGRect, top: Bool
  ) -> CGRect {
    let w = min(work.width, size.width.rounded(.up))
    let h = min(work.height, size.height.rounded(.up))
    let x = previous.map { $0.midX - w / 2 } ?? (work.midX - w / 2)
    let y = previous.map { top ? $0.maxY - h : $0.minY } ?? (work.minY + 18)
    return CGRect(
      x: max(work.minX, min(x.rounded(), work.maxX - w)),
      y: max(work.minY, min(y.rounded(), work.maxY - h)),
      width: w, height: h)
  }

  /// Maximum available panel height without covering this target. When
  /// neither a side nor a usable vertical strip fits, leave the controls
  /// visible and let the host refuse any occluded operation.
  public static func clearHeight(
    beside target: CGRect, width: CGFloat, work: CGRect
  ) -> CGFloat? {
    if target.intersection(work).isEmpty { return work.height }
    let horizontal = max(target.minX - work.minX, work.maxX - target.maxX)
    if horizontal >= width.rounded(.up) { return work.height }
    let vertical = max(target.minY - work.minY, work.maxY - target.maxY).rounded(.down)
    return vertical >= 166 ? vertical : nil
  }

  /// Move only if the user will see the whole control in the new position.
  /// Prefer the smallest displacement on the same edge. A separate check
  /// at the native input boundary still requires actual visibility.
  public static func avoiding(_ control: CGRect, panel: CGRect, work: CGRect) -> CGRect? {
    guard !control.isEmpty, panel.intersects(control), !panel.isEmpty else { return nil }
    let candidates = [
      CGRect(
        x: control.minX - panel.width, y: panel.minY, width: panel.width, height: panel.height),
      CGRect(x: control.maxX, y: panel.minY, width: panel.width, height: panel.height),
      CGRect(x: panel.minX, y: work.maxY - panel.height, width: panel.width, height: panel.height),
      CGRect(x: panel.minX, y: work.minY, width: panel.width, height: panel.height),
    ].filter { work.contains($0) && $0.intersection(control).isEmpty }
    return candidates.min {
      abs($0.minX - panel.minX) + abs($0.minY - panel.minY)
        < abs($1.minX - panel.minX) + abs($1.minY - panel.minY)
    }
  }
}
