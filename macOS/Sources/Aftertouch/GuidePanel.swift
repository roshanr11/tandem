import BarCore
import SwiftUI

/// The complete edit stays visible next to the button. Approvals have no
/// keyboard default. The trusted host can still revoke one during preflight.
struct GuidePanel: View {
  @ObservedObject var studio: Studio
  let step: GuideStep
  let answer: () -> Void
  private var busy: Bool {
    studio.phase == .working || studio.phase == .paused || studio.draft.active
  }

  @ViewBuilder private func options(_ topics: GuideStep.Topics) -> some View {
    ForEach(topics.titles.indices, id: \.self) { index in
      let number = index + 1
      let title = topics.titles[index]
      Button {
        studio.showOption(index, in: step)
      } label: {
        HStack(spacing: 6) {
          Text(String(number)).foregroundStyle(Color.sea).monospacedDigit()
          Text(verbatim: title)
        }
      }
      .fixedSize()
      .buttonStyle(ActionButton(compact: true))
      .accessibilityIdentifier("guide.option.\(number)")
      .accessibilityLabel("Show option \(number), \(title)")
      .accessibilityHint("Highlights and explains a control without editing.")
      .help("Highlight only. Or ask “Show option \(number)”.")
    }
  }

  var body: some View {
    VStack(alignment: .leading, spacing: 9) {
      HStack(spacing: 9) {
        Label(step.heading, systemImage: step.applied ? "checkmark.circle.fill" : "signpost.right")
          .foregroundStyle(Color.sea).fontWeight(.semibold)
        if step.total > 1 {
          HStack(spacing: 3) {
            ForEach(1...step.total, id: \.self) { index in
              Capsule().fill(index <= step.number ? Color.sea : Color.white.opacity(0.22))
                .frame(width: 14, height: 4)
            }
          }.accessibilityHidden(true)
        }
        Text(verbatim: step.goal).lineLimit(1).foregroundStyle(.white.opacity(0.8))
          .help(step.goal)
        Spacer(minLength: 0)
        if !step.tour || step.total != 1 {
          Button(step.tour ? "End tour" : "End guide") { studio.advanceGuide("end guide") }
            .buttonStyle(.plain).foregroundStyle(.white.opacity(0.85))
            .accessibilityHint("Closes the suggestion and clears the cue")
        }
      }
      if step.fromModel {
        Label(
          studio.profile == "offline"
            ? "Local commands" : "Model suggestion · check before following",
          systemImage: "info.circle"
        )
        .foregroundStyle(Color.honey).fontWeight(.medium)
      }
      if step.reading.isEmpty {
        Text(verbatim: step.advice).fixedSize(horizontal: false, vertical: true)
      } else {
        Label {
          Text(verbatim: step.reading).fixedSize(horizontal: false, vertical: true)
            .monospacedDigit()
        } icon: {
          Image(systemName: "slider.horizontal.3").foregroundStyle(Color.sea)
        }
        .accessibilityIdentifier("guide.reading")
      }
      if let topics = step.topics {
        ViewThatFits(in: .horizontal) {
          HStack(spacing: 8) { options(topics) }
          VStack(alignment: .leading, spacing: 6) { options(topics) }
        }
        .id(topics.id)
        .disabled(busy)
      }
      if !step.edit.isEmpty && !studio.teaching {
        HStack(spacing: 10) {
          Text(verbatim: step.edit)
            .fontWeight(.semibold).monospacedDigit().fixedSize(horizontal: false, vertical: true)
          Spacer(minLength: 0)
          Button("Apply once") { studio.applyStep(step) }
            .buttonStyle(ActionButton(tint: .sea))
            .accessibilityLabel("Apply once, " + step.edit)
            .accessibilityIdentifier("guide.apply")
            .help("Check this control again and apply only this edit.")
            .disabled(busy)
        }
        .padding(9)
        .background(.black.opacity(0.2), in: RoundedRectangle(cornerRadius: 11))
      }
      HStack(spacing: 8) {
        if step.question {
          Text(
            step.topics == nil
              ? (studio.microphone
                ? "Or say “Tandem, I mean…”" : "Replies only refine a suggestion.")
              : (studio.microphone
                ? "Or say “Tandem, show option two”." : "Topics only highlight a control.")
          )
          .foregroundStyle(.white.opacity(0.8))
        } else if !step.applied {
          Button("Check again") { studio.advanceGuide("refresh step") }
          if !step.tour && step.reading.isEmpty {
            Text(studio.teaching ? "Try it yourself." : "Or do it yourself.")
              .foregroundStyle(.white.opacity(0.8))
          }
        } else {
          Label("Checked in your window", systemImage: "checkmark").foregroundStyle(Color.sea)
        }
        Spacer(minLength: 4)
        if step.question {
          Button("Type an answer", action: answer)
            .accessibilityIdentifier("guide.reply")
            .buttonStyle(ActionButton(tint: .sea, compact: true))
        } else {
          Button {
            studio.advanceGuide("next step")
          } label: {
            Label(
              step.last ? "Finish" : step.tour ? "Next control" : "Next step",
              systemImage: step.last ? "checkmark" : "arrow.right"
            )
          }
          .accessibilityIdentifier((step.tour ? "tour.next." : "guide.next.") + String(step.number))
          .accessibilityHint(
            step.last ? "Closes this guide." : "Continues without applying a change.")
        }
      }.buttonStyle(ActionButton(compact: true)).disabled(busy)
    }
    .padding(13)
    .background(Color.sea.opacity(0.066), in: RoundedRectangle(cornerRadius: 15))
    .overlay(RoundedRectangle(cornerRadius: 15).stroke(Color.sea.opacity(0.26)))
  }
}

/// The preview and the decision have separate, stable button positions.
/// A second click on a preview can never land on an edit button.
private struct ReadingPreviews: View {
  @ObservedObject var studio: Studio
  @ObservedObject var lesson: PictureLesson
  let offer: SampleOffer

  var body: some View {
    let readings = offer.options.filter { offer.preview($0) != nil }
    if !readings.isEmpty {
      HStack(spacing: 8) {
        ForEach(readings) { option in
          let showing = lesson.showingPreview && lesson.comparison?.reading == option
          Button {
            studio.previewReading(option, in: offer)
          } label: {
            Label(
              showing ? "Show current" : "Preview \(option.value)",
              systemImage: showing ? "eye.slash" : "eye"
            ).frame(minWidth: 118)
          }
          .buttonStyle(ActionButton(tint: showing ? .honey : .clear, compact: true))
          .fixedSize()
          .accessibilityIdentifier("sample.preview." + option.id)
          .accessibilityLabel(
            showing ? "Show current picture" : "Preview \(offer.name) at \(option.value)"
          )
          .help("Compare the picture without changing a slider.")
        }
      }
    }
  }
}

struct SamplePanel: View {
  @ObservedObject var studio: Studio
  let offer: SampleOffer

  private var choices: some View {
    ForEach(offer.options) { option in
      Button {
        studio.choose(option, in: offer)
      } label: {
        Text(
          verbatim: option.side == .keep ? option.title : "Use " + option.id + "  " + option.value
        ).monospacedDigit()
      }
      .buttonStyle(ActionButton(compact: true))
      .fixedSize()
      .accessibilityIdentifier("sample." + option.id)
      .accessibilityLabel(
        option.side == .keep
          ? "Keep \(offer.name) at \(option.value)"
          : "Use the \(option.id) reading, \(option.value), for \(offer.name)"
      )
      .help(
        option.side == .keep
          ? "Leave the slider alone." : "Check this slider and request a new edit.")
    }
  }

  var body: some View {
    VStack(alignment: .leading, spacing: 9) {
      Text(verbatim: offer.name + " · Which value looked right?")
        .fontWeight(.semibold).foregroundStyle(Color.honey)
        .fixedSize(horizontal: false, vertical: true)
      if let lesson = studio.lesson {
        ReadingPreviews(studio: studio, lesson: lesson, offer: offer)
      }
      ViewThatFits(in: .horizontal) {
        HStack(spacing: 8) { choices }
        VStack(alignment: .leading, spacing: 6) { choices }
      }
    }
    .id(offer.token)
    .disabled(studio.draft.active || (studio.phase != .ready && studio.phase != .listening))
    .frame(maxWidth: .infinity, alignment: .leading)
    .padding(12)
    .background(Color.honey.opacity(0.075), in: RoundedRectangle(cornerRadius: 12))
  }
}
