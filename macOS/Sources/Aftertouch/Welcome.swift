import AppKit
import SwiftUI

/// The only image on arrival is a bundled resource. Neither option asks
/// the desktop host for an image, connects a model or authorizes an edit.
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
        Text("Find a control or try a change on a local copy in Cove.")
          .foregroundStyle(secondary).fixedSize(horizontal: false, vertical: true)
        Button(action: studio.openExample) {
          Label(studio.openingExample ? "Opening…" : "Try a picture", systemImage: "photo")
        }.buttonStyle(ActionButton(tint: .sea, compact: true))
          .disabled(studio.openingExample)
          .accessibilityIdentifier("picture.open")
          .accessibilityHint("Opens the sample editor without connecting to a window.")
      }
      Spacer(minLength: 0)
    }
    .padding(12)
    .background(Color.sea.opacity(0.07), in: RoundedRectangle(cornerRadius: 16))
    .overlay(RoundedRectangle(cornerRadius: 16).stroke(Color.sea.opacity(strong ? 1 : 0.23)))
  }
}
