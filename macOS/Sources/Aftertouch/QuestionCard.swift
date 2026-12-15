import BarCore
import SwiftUI

/// This field is separate from the command composer. Return alone, an
/// accessibility focus change and the end of speech cannot ask a question.
struct QuestionCard: View {
  @ObservedObject var studio: Studio
  let question: SpokenQuestion
  @FocusState private var editing: Bool

  private var review: Bool { question.stage == .review }

  var body: some View {
    VStack(alignment: .leading, spacing: 10) {
      HStack(spacing: 8) {
        Label(studio.activeScope, systemImage: "macwindow")
          .lineLimit(1).truncationMode(.middle).help(studio.activeScope)
        Spacer()
        Label(
          studio.activePlannerName,
          systemImage: studio.remoteActive ? "arrow.up.right.circle.fill" : "lock.fill"
        )
        .foregroundStyle(studio.remoteActive ? Color.honey : Color.white.opacity(0.8))
        .lineLimit(1).help(studio.destination.location)
      }
      HStack(spacing: 9) {
        if question.stage == .opening {
          ProgressView().controlSize(.small)
          Text("Checking access…").fontWeight(.medium)
        } else if review {
          Label("Check your question", systemImage: "text.bubble")
            .foregroundStyle(Color.sea).fontWeight(.semibold)
          Spacer()
          Label("Mic off", systemImage: "mic.slash")
        } else {
          Label("Listening on this Mac", systemImage: "waveform")
            .foregroundStyle(Color.sea).fontWeight(.semibold)
          ProgressView(value: Double(studio.level), total: 1)
            .tint(Color.sea).frame(width: 68)
            .accessibilityLabel("Microphone level")
        }
        if !review {
          Spacer()
          Button("Cancel", action: studio.discardQuestion)
            .buttonStyle(ActionButton(compact: true))
            .accessibilityIdentifier("question.cancel")
        }
      }

      if review {
        TextField(
          "What would you like to do?",
          text: Binding(
            get: {
              studio.spokenQuestion?.id == question.id ? studio.spokenQuestion?.text ?? "" : ""
            },
            set: { studio.editQuestion($0, id: question.id) }),
          axis: .vertical
        )
        .textFieldStyle(.plain)
        .focused($editing)
        .lineLimit(1...4)
        .padding(.vertical, 10).padding(.horizontal, 12)
        .background(Color.black.opacity(0.34), in: RoundedRectangle(cornerRadius: 11))
        .overlay(
          RoundedRectangle(cornerRadius: 11).stroke(
            editing ? Color.sea : .white.opacity(0.32), lineWidth: 1.5)
        )
        .accessibilityLabel("Edit your question")
        .accessibilityIdentifier("question.text")
        HStack(spacing: 10) {
          if question.tooLong {
            Text("Use up to \(SpokenQuestion.limit) characters.").foregroundStyle(Color.honey)
          } else if question.reviewedRequest(for: question.id) == nil {
            Text("Ask a short question on one line.").foregroundStyle(Color.honey)
          } else if studio.remoteActive {
            Text("Ask will send these words to \(studio.destination.location).")
              .foregroundStyle(Color.honey).fixedSize(horizontal: false, vertical: true)
          } else {
            Text("Edit the words or ask as written.")
              .fixedSize(horizontal: false, vertical: true)
          }
          Spacer(minLength: 4)
          Button("Discard", action: studio.discardQuestion)
            .buttonStyle(ActionButton(compact: true))
            .accessibilityIdentifier("question.discard")
          Button("Ask") { studio.submitQuestion(question.id) }
            .keyboardShortcut(.return, modifiers: .command)
            .buttonStyle(ActionButton(tint: .sea))
            .disabled(question.reviewedRequest(for: question.id) == nil)
            .accessibilityIdentifier("question.ask")
            .accessibilityHint("Ask the guide to point out the next step. Command Return.")
        }
      } else {
        if question.stage == .listening {
          Text(question.text.isEmpty ? "Say what you’d like to do." : question.text)
            .font(.headline).lineLimit(3).fixedSize(horizontal: false, vertical: true)
        }
        Text("One question, up to 15 seconds. You’ll review the words before asking.")
          .fixedSize(horizontal: false, vertical: true)
      }
    }
    .padding(12)
    .background(Color.sea.opacity(0.08), in: RoundedRectangle(cornerRadius: 14))
    .accessibilityElement(children: .contain)
  }
}
