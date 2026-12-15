import AppKit
import BarCore
import SwiftUI

/// No countdown or request for permission on arrival. Closing the preview
/// has the same effect as ending an active rehearsal.
struct VoicePreview: View {
  @ObservedObject var studio: Studio
  let check: VoiceCheck
  let access: VoiceReadiness
  let strong: Bool

  private var secondary: Color { strong ? .white : Color(white: 0.81) }

  private func permission(_ label: String, _ status: VoiceReadiness.Access) -> some View {
    HStack(spacing: 7) {
      Text(label).fontWeight(.medium)
      Spacer()
      Text(status.rawValue).foregroundStyle(
        status == .allowed ? Color.sea : status == .firstUse ? secondary : Color.honey)
    }
    .accessibilityElement(children: .combine)
  }

  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      Text("Practice five phrases")
        .font(.system(size: studio.large ? 21 : 18, weight: .semibold, design: .rounded))
        .accessibilityAddTraits(.isHeader)
      Text("Up to 90 seconds. US English, on this Mac. No desktop control.")
        .foregroundStyle(secondary).fixedSize(horizontal: false, vertical: true)
      VStack(alignment: .leading, spacing: 9) {
        ForEach(check.phrases.indices, id: \.self) { index in
          HStack(spacing: 11) {
            Text(String(index + 1)).monospacedDigit().fontWeight(.semibold)
              .frame(width: 23, height: 23)
              .foregroundStyle(Color.sea)
              .background(Color.sea.opacity(0.12), in: Circle())
            Text(check.phrases[index]).fontWeight(.medium)
          }
          .accessibilityElement(children: .combine)
        }
      }
      .frame(maxWidth: .infinity, alignment: .leading)
      .padding(12)
      .background(Color.sea.opacity(0.055), in: RoundedRectangle(cornerRadius: 15))
      .overlay(RoundedRectangle(cornerRadius: 15).stroke(Color.sea.opacity(strong ? 1 : 0.2)))
      permission("Speech Recognition", access.speech)
      permission("Microphone", access.microphone)
      HStack(spacing: 14) {
        if access.canAsk {
          Button(action: studio.listenForPractice) {
            Label("Start listening", systemImage: "mic.fill")
          }.buttonStyle(ActionButton(tint: .sea))
            .accessibilityIdentifier("voice.listen")
            .accessibilityHint("Begins microphone setup and starts the 90-second timer.")
        } else {
          Button("Check again", action: studio.checkPracticeAccess)
            .buttonStyle(ActionButton()).accessibilityIdentifier("voice.recheck")
        }
        Text(access.note).foregroundStyle(secondary)
          .fixedSize(horizontal: false, vertical: true)
      }
    }
    .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification))
    { _ in
      studio.checkPracticeAccess()
    }
  }
}
