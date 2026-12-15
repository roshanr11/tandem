import AppKit
import BarCore
import SwiftUI

/// A continuous track with whole-number edits. With a SwiftUI step of one,
/// Saturation and Warmth draw 101 tick marks in just 226 points on some Macs.
/// Keep the same one-unit moves for arrow keys and assistive input.
struct PictureSlider: NSViewRepresentable {
  let studio: Studio
  let lesson: PictureLesson
  let key: PictureControl
  let tint: Color
  let highlighted: Bool

  func makeNSView(context: Context) -> PictureTrack {
    let track = PictureTrack(frame: .zero)
    track.target = track
    track.action = #selector(PictureTrack.adjust)
    track.isContinuous = true
    track.altIncrementValue = 1
    track.setContentHuggingPriority(.defaultLow, for: .horizontal)
    track.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
    return track
  }

  func updateNSView(_ track: PictureTrack, context: Context) {
    #if DEBUG
      studio.trackUpdates += 1
    #endif
    track.studio = studio
    track.lesson = lesson
    track.refresh(key, value: lesson.value(key), tint: tint, highlighted: highlighted)
  }
}

@MainActor final class PictureTrack: NSSlider {
  weak var studio: Studio?
  weak var lesson: PictureLesson?
  private(set) var parameter = PictureControl.saturation
  private var configured = false
  private var currentTint: Color?
  private var currentHighlight: Bool?

  /// The bar updates its budget clock and status even while a slider
  /// sits still. Avoid rewriting AppKit values and accessibility metadata
  /// when only another part of the SwiftUI view has changed.
  func refresh(_ key: PictureControl, value: Int, tint: Color, highlighted: Bool) {
    if !configured || parameter != key {
      parameter = key
      minValue = -Double(key.limit)
      maxValue = Double(key.limit)
      setAccessibilityIdentifier(key.id)
      setAccessibilityLabel(key.rawValue)
      configured = true
    }
    if doubleValue != Double(value) { integerValue = value }
    if currentTint != tint {
      trackFillColor = NSColor(tint)
      currentTint = tint
    }
    if currentHighlight != highlighted {
      setAccessibilityHelp(highlighted ? "Highlighted by Tandem." : "Adjust the practice picture.")
      currentHighlight = highlighted
    }
  }

  private func takeOver() -> PictureLesson? {
    guard isEnabled, let studio, studio.ready, let lesson, studio.lesson === lesson else {
      return nil
    }
    studio.touchPicture()
    return lesson
  }

  // Touching the thumb takes over even before the first value change.
  override func mouseDown(with event: NSEvent) {
    guard takeOver() != nil else { return }
    super.mouseDown(with: event)
  }

  @objc func adjust() {
    guard let lesson = takeOver(), doubleValue.isFinite,
      abs(doubleValue) <= Double(parameter.limit)
    else { return }
    lesson.move(parameter, to: Int(doubleValue.rounded()))
    integerValue = lesson.value(parameter)
  }

  @discardableResult private func step(_ delta: Int) -> Bool {
    guard let lesson = takeOver() else { return false }
    // A fresh native change may not have reached SwiftUI's next redraw yet.
    let value = lesson.value(parameter)
    lesson.move(parameter, to: value + delta)
    integerValue = lesson.value(parameter)
    return integerValue != value
  }

  override func accessibilityPerformIncrement() -> Bool { step(1) }
  override func accessibilityPerformDecrement() -> Bool { step(-1) }

  override func keyDown(with event: NSEvent) {
    if event.modifierFlags.intersection([.command, .control, .option, .shift]).isEmpty {
      switch event.keyCode {
      case 123, 125:
        step(-1)
        return
      case 124, 126:
        step(1)
        return
      default: break
      }
    }
    super.keyDown(with: event)
  }
}
