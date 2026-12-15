import AppKit
import SwiftUI

/// The only image on arrival is a bundled resource. Direct practice
/// starts a local teaching session. Opening Cove is a separate choice.
struct Welcome: View {
  @ObservedObject var studio: Studio
  let picture: NSImage?
  let strong: Bool

  static let sample = NSImage(
    contentsOf: Bundle.main.bundleURL
      .appendingPathComponent("Contents/Helpers/Cove.app/Contents/Resources/Point-Reyes.png"))

  private var secondary: Color { strong ? .white : Color(white: 0.81) }

  var body: some View {
    HStack(spacing: 15) {
      if let picture {
        Image(nsImage: picture)
          .resizable().aspectRatio(contentMode: .fill)
          .frame(width: studio.large ? 151 : 134, height: studio.large ? 100 : 90)
          .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
          .accessibilityLabel("Point Reyes, a lighthouse at sunset")
      }
      VStack(alignment: .leading, spacing: 9) {
        Text("Start with a practice picture")
          .font(.system(size: studio.large ? 21 : 18, weight: .semibold, design: .rounded))
          .fixedSize(horizontal: false, vertical: true)
        Text(
          studio.canTeachFromLabels
            ? "Try the sliders right here. No screen or Accessibility access needed."
            : "Open a copy in Cove, or choose Local commands to practice here."
        )
        .foregroundStyle(secondary).fixedSize(horizontal: false, vertical: true)
        HStack(spacing: 8) {
          if studio.canTeachFromLabels {
            Button {
              studio.startPicture()
            } label: {
              Label("Try it here", systemImage: "photo")
            }.buttonStyle(ActionButton(tint: .sea, compact: true))
              .accessibilityIdentifier("picture.start")
              .accessibilityHint("Start local teaching on the included picture. No desktop access.")
          }
          Button(action: studio.openExample) {
            Label(
              studio.openingExample ? "Opening…" : "Open Cove", systemImage: "arrow.up.forward.app")
          }.buttonStyle(
            ActionButton(tint: studio.canTeachFromLabels ? .clear : .sea, compact: true)
          )
          .accessibilityIdentifier("picture.open")
          .accessibilityHint("Opens the separate editor without connecting to its window.")
        }.disabled(studio.openingExample || studio.checkingModel)
      }
      Spacer(minLength: 0)
    }
    .padding(12)
    .background(Color.sea.opacity(0.07), in: RoundedRectangle(cornerRadius: 16))
    .overlay(RoundedRectangle(cornerRadius: 16).stroke(Color.sea.opacity(strong ? 1 : 0.23)))
  }
}
