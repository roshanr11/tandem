import AppKit
import BarCore
import SwiftUI

struct Prism: View {
  var body: some View {
    // Native capsule layers suffice for a static mark. Avoid an offscreen
    // Metal canvas on Intel systems without a usable GPU.
    ZStack {
      Capsule().fill(Color.honey)
        .frame(width: 4, height: 14)
        .rotationEffect(.degrees(19)).offset(x: -6.5, y: 4)
      Capsule().fill(Color.coral)
        .frame(width: 4, height: 14)
        .rotationEffect(.degrees(19)).offset(y: -4)
      Capsule().fill(Color.sea)
        .frame(width: 4, height: 14)
        .rotationEffect(.degrees(19)).offset(x: 6.5, y: 0)
    }
    .frame(width: 27, height: 27)
    .background(Color.white.opacity(0.09), in: RoundedRectangle(cornerRadius: 8))
    .accessibilityHidden(true)
  }
}

extension Color {
  static let honey = Color(red: 1, green: 0.825, blue: 0.49)
  static let coral = Color(red: 1, green: 0.53, blue: 0.46)
  static let sea = Color(red: 0.54, green: 0.89, blue: 0.81)
  static let slate = Color(red: 0.10, green: 0.105, blue: 0.127)
}

struct ActionButton: ButtonStyle {
  var tint: Color = .clear
  var compact = false
  @Environment(\.isEnabled) private var enabled
  func makeBody(configuration: Configuration) -> some View {
    configuration.label
      .fontWeight(.semibold)
      .lineLimit(1)
      .padding(.horizontal, compact ? 9 : 13)
      .frame(minHeight: compact ? 31 : 39)
      .foregroundStyle(tint == .clear ? Color.white : .black)
      .background(
        tint == .clear ? Color.white.opacity(configuration.isPressed ? 0.21 : 0.095) : tint,
        in: RoundedRectangle(cornerRadius: 11, style: .continuous)
      )
      .overlay(
        RoundedRectangle(cornerRadius: 11, style: .continuous)
          .stroke(.white.opacity(tint == .clear ? 0.14 : 0), lineWidth: 1)
      )
      .opacity(enabled ? (configuration.isPressed ? 0.72 : 1) : 0.45)
      .contentShape(Rectangle())
  }
}

/// An inert point of reference for the pointer rest and visible bar region.
struct BarRegion: NSViewRepresentable {
  let identify: (NSView) -> Void
  func makeNSView(context: Context) -> NSView {
    let marker = NSView()
    marker.setAccessibilityElement(false)
    identify(marker)
    return marker
  }

  func updateNSView(_ nsView: NSView, context: Context) { identify(nsView) }
}

struct Bar: View {
  @ObservedObject var studio: Studio
  var sample: NSImage? = Welcome.sample
  var previewAccess: VoiceReadiness? = nil  // Example states for offscreen layout checks only.
  var draggable = true
  @FocusState private var writing: Bool
  @State private var page = "Model"
  @State private var middleHeight: CGFloat = 300
  @State private var headerHeight: CGFloat = 39
  @State private var footerHeight: CGFloat = 39
  @Environment(\.accessibilityReduceMotion) var systemQuiet
  @Environment(\.colorSchemeContrast) var systemContrast
  private var quiet: Bool { studio.reduceMotion || systemQuiet }
  private var strong: Bool { studio.contrast || systemContrast == .increased }
  private var font: CGFloat { studio.large ? 16 : 13 }
  private var subdued: Color { strong ? .white : Color(white: 0.78) }
  private var signal: Color {
    switch studio.phase {
    case .paused, .review: return .honey
    case .disconnected: return subdued
    case .working: return .sea
    default: return studio.microphone ? .sea : .white
    }
  }
  private var stopButton: some View {
    Button(action: studio.stop) {
      Label("Stop", systemImage: "stop.fill")
    }.buttonStyle(ActionButton(tint: .coral))
      .keyboardShortcut(".", modifiers: [.command])
      .help("Block control locally. Press Escape twice or use your switch.")
      .accessibilityHint(
        "Pauses control immediately. Say Tandem, resume now or choose Resume."
      )
      .accessibilitySortPriority(10)
      .accessibilityIdentifier("session.stop")
      #if DEBUG
        .background(BarRegion { studio.stopMarker = $0 })
      #endif
  }

  private var header: some View {
    HStack(spacing: 9) {
      HStack(spacing: 7) {
        Prism()
        Text("Tandem").font(.system(size: font + 2, weight: .semibold, design: .rounded))
      }.overlay {
        if draggable { Grab().accessibilityHidden(true) }
      }.help("Drag to reposition")
      Text(
        studio.practice != nil
          ? "Voice check" : studio.connecting ? "Connecting" : studio.phase.label
      )
      .font(.system(size: font, weight: .medium))
      .foregroundStyle(signal)
      .padding(.horizontal, 8).padding(.vertical, 4)
      .background(signal.opacity(0.09), in: Capsule())
      .accessibilityLabel(
        studio.practice != nil
          ? "Voice check, disconnected"
          : studio.connecting ? "Session, connecting" : "Session, \(studio.phase.label)"
      )
      .accessibilityIdentifier(
        "phase." + (studio.connecting ? "connecting" : studio.phase.rawValue))
      Spacer(minLength: 6)
      if studio.practice != nil {
        Text(studio.readiness == nil ? "\(studio.practiceSeconds)s left" : "Mic off")
          .monospacedDigit().foregroundStyle(subdued)
          .accessibilityLabel(
            studio.readiness == nil
              ? "\(studio.practiceSeconds) seconds left in voice check" : "Microphone off")
        Button("End check") { studio.endPractice() }
          .buttonStyle(ActionButton(tint: .coral))
          .keyboardShortcut(.cancelAction)
          .accessibilityIdentifier("voice.cancel")
      } else if studio.ready {
        Text("\(studio.remaining) left · \(studio.timeLeft)")
          .font(.system(size: font - 1, design: .monospaced))
          .foregroundStyle(subdued)
          .accessibilityLabel(
            "\(studio.remaining) requests and \(studio.seconds) seconds remaining"
          )
          .help("Planner requests left and time left in this session")
        Button("Clear cue", action: studio.clear)
          .buttonStyle(ActionButton(compact: true))
          .keyboardShortcut("k", modifiers: .command)
        if studio.dockTop { stopButton }
      } else {
        Button {
          studio.showingOptions.toggle()
        } label: {
          Label(
            studio.showingOptions ? "Done" : "Settings",
            systemImage: studio.showingOptions ? "checkmark" : "slider.horizontal.3")
        }.buttonStyle(ActionButton(compact: true)).disabled(studio.connecting)
          .accessibilityIdentifier(studio.showingOptions ? "settings.close" : "settings.open")
        Button {
          NSApp.terminate(nil)
        } label: {
          Image(systemName: "xmark")
        }
        .buttonStyle(ActionButton(compact: true)).accessibilityLabel("Quit Tandem")
      }
    }
  }

  private var permissions: some View {
    VStack(alignment: .leading, spacing: 12) {
      if studio.choices.isEmpty {
        Welcome(studio: studio, picture: sample, strong: strong)
      }
      HStack(spacing: 12) {
        Button(action: studio.beginPractice) {
          Label("Check voice", systemImage: "waveform")
        }.buttonStyle(ActionButton(compact: true))
          .keyboardShortcut("m", modifiers: [.command, .shift])
          .disabled(studio.openingExample)
          .accessibilityIdentifier("voice.preview")
          .accessibilityHint(
            "Preview five phrases and check permissions. The microphone stays off.")
        Text("Rehearse stop and resume without sharing a window.")
          .foregroundStyle(subdued).fixedSize(horizontal: false, vertical: true)
      }
      Divider()
      Text(
        studio.target == nil
          ? "Connect a window"
          : studio.target?.labelsOnly == true
            ? "Teach from control names" : "What can I do in this window?"
      )
      .font(.system(size: font + 3, weight: .semibold, design: .rounded))
      if !studio.screenAccess || !studio.readAccess {
        Text(
          studio.canTeachFromLabels
            ? "Accessibility lets Tandem read controls. For edits or images, add Screen Recording. Both are system-wide permissions."
            : "Screen Recording and Accessibility cover all windows. Local commands can teach with Accessibility alone."

        )
        .foregroundStyle(subdued).fixedSize(horizontal: false, vertical: true)
      }
      HStack(spacing: 9) {
        if !studio.readAccess {
          Button(action: studio.inspectPermission) {
            Label("Allow Accessibility", systemImage: "accessibility")
          }.buttonStyle(ActionButton())
            .accessibilityIdentifier("permission.access")
        } else if studio.canTeachFromLabels {
          if studio.pickingFront {
            Button(action: studio.cancelFront) {
              Label("Cancel lookup", systemImage: "xmark")
            }.buttonStyle(ActionButton()).keyboardShortcut(.cancelAction)
              .accessibilityIdentifier("windows.cancelFront")
          } else {
            Button(action: studio.chooseLabels) {
              Label("Use front window", systemImage: "text.viewfinder")
            }.buttonStyle(ActionButton()).disabled(studio.openingExample)
              .accessibilityIdentifier("windows.front")
              .help("Teach from control names in the front window. No screen capture or edits.")
              #if DEBUG
                .background(BarRegion { studio.frontMarker = $0 })
              #endif
          }
        }
        Button(action: studio.choose) {
          Label(
            studio.screenAccess
              ? (studio.choices.isEmpty || studio.target?.labelsOnly == true
                ? "List windows" : "Refresh windows")
              : "Allow Screen Recording",
            systemImage: "macwindow")
        }.buttonStyle(ActionButton()).disabled(studio.openingExample)
          .accessibilityIdentifier(studio.screenAccess ? "windows.list" : "permission.screen")
          .help("List windows for screen-based teaching or editing.")
      }
      if studio.canTeachFromLabels && studio.readAccess && studio.target == nil {
        Text(
          "Use front window for local teaching without screen capture. For editing, choose the full window list."
        )
        .foregroundStyle(subdued).fixedSize(horizontal: false, vertical: true)
      }
      if let issue = studio.setupProblem {
        Button {
          page = "Model"
          studio.showingOptions = true
        } label: {
          Label(issue, systemImage: "slider.horizontal.3")
            .foregroundStyle(Color.honey).fixedSize(horizontal: false, vertical: true)
        }.buttonStyle(.plain)
      }
      if let front = studio.target, front.labelsOnly {
        VStack(alignment: .leading, spacing: 7) {
          Label(front.label, systemImage: "macwindow")
            .fontWeight(.medium).lineLimit(2).truncationMode(.middle).help(front.label)
          Text(
            "Local teaching uses control names, positions and settings. No screenshots or edits."
          )
          .foregroundStyle(Color.sea).fixedSize(horizontal: false, vertical: true)
          if studio.readAccess && studio.canTeachFromLabels {
            MenuFinder(choice: front, announce: studio.announce).id(front.selectionID)
          }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.sea.opacity(0.07), in: RoundedRectangle(cornerRadius: 14))
      } else if !studio.choices.isEmpty {
        Picker("Window", selection: $studio.selected) {
          Text("Select a window").tag("")
          ForEach(studio.choices) { c in
            Text("\(c.label)  ·  \(c.id)").tag(c.id)
          }
        }
        if studio.target != nil {
          if let other = studio.choices.first(where: { $0.id == studio.secondary }) {
            HStack {
              Label("Second window · " + other.label + " · " + other.id, systemImage: "macwindow")
                .lineLimit(2).truncationMode(.middle).help(other.label)
              Spacer()
              Button("Remove") { studio.secondary = "" }
                .buttonStyle(ActionButton(compact: true))
                .accessibilityLabel("Remove second window")
            }
            Text("Both windows will be visible to Tandem. Edits also allow switching between them.")
              .foregroundStyle(Color.honey)
              .fixedSize(horizontal: false, vertical: true)
          }
          HStack(spacing: 20) {
            Toggle("Allow slider changes", isOn: $studio.sliders)
            if studio.acceptsText {
              Toggle("Allow plain text at the caret", isOn: $studio.plainText)
            }
          }.toggleStyle(.checkbox)
          Text(
            studio.sliders || studio.plainText
              ? "Direct commands can edit. Choose Guide for a preview first."
              : "I’ll point things out. Leave edits off to practice."
          )
          .foregroundStyle(subdued)
          .fixedSize(horizontal: false, vertical: true)
        }
      }
      HStack {
        Label(
          studio.plannerInfo.name,
          systemImage: studio.plannerInfo.remote == false ? "lock.shield" : "arrow.up.right.square"
        )
        .foregroundStyle(studio.plannerInfo.remote == false ? Color.sea : Color.honey)
        .help(studio.plannerInfo.note)
        Label("Mic off", systemImage: "mic.slash").foregroundStyle(subdued)
        Spacer()
        if studio.target != nil {
          Button(action: studio.connect) {
            Text(studio.sliders || studio.plainText ? "Connect with control" : "Connect to teach")
          }.buttonStyle(ActionButton(tint: .sea)).disabled(!studio.canStart)
            .accessibilityIdentifier(
              studio.sliders || studio.plainText ? "connect.control" : "connect.teach")
        }
      }
    }
  }

  private func voiceCheck(_ check: VoiceCheck) -> some View {
    VStack(alignment: .leading, spacing: 11) {
      HStack {
        Label(studio.microphone ? "Mic on" : "Checking input", systemImage: "mic")
          .foregroundStyle(studio.microphone ? Color.sea : subdued)
        if !quiet && studio.microphone {
          ProgressView(value: Double(studio.level))
            .frame(width: 80).accessibilityLabel("Microphone level")
        }
        Spacer()
        Text("On this Mac  ·  No window connected").foregroundStyle(subdued)
      }
      Divider()
      Text("Phrase \(check.step.rawValue + 1) of \(VoiceCheck.Step.allCases.count)")
        .foregroundStyle(subdued)
      Text("“\(check.phrase)”").font(.system(size: font + 9, weight: .semibold, design: .rounded))
        .fixedSize(horizontal: false, vertical: true)
      Text(check.explanation).foregroundStyle(subdued)
        .fixedSize(horizontal: false, vertical: true)
      HStack(spacing: 10) {
        Image(systemName: "text.quote").accessibilityHidden(true)
        Text(verbatim: check.text.isEmpty ? "Your words appear here" : check.text)
          .lineLimit(2).truncationMode(.middle)
          .accessibilityLabel("Heard \(check.text)")
      }
      .foregroundStyle(check.retry ? Color.honey : Color.white)
      .frame(maxWidth: .infinity, minHeight: 24, alignment: .leading)
      .padding(12)
      .background(Color.black.opacity(0.32), in: RoundedRectangle(cornerRadius: 12))
    }
  }

  private var confirm: some View {
    VStack(alignment: .leading, spacing: 11) {
      if let destination = studio.consent {
        Label("Share this session?", systemImage: "arrow.up.right.square")
          .font(.system(size: font + 4, weight: .semibold))
        Text(destination).font(.system(size: font, design: .monospaced)).foregroundStyle(
          Color.honey)
        Text(studio.sharingScope.count > 1 ? "Both of these windows" : "This window")
          .fontWeight(.semibold)
        ScrollView {
          VStack(alignment: .leading, spacing: 6) {
            ForEach(studio.sharingScope) { window in
              HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(verbatim: "#" + window.id).monospacedDigit().foregroundStyle(subdued)
                Text(verbatim: window.label).fixedSize(horizontal: false, vertical: true)
              }.accessibilityElement(children: .combine)
            }
          }.frame(maxWidth: .infinity, alignment: .leading)
        }.frame(height: studio.sharingScope.count > 1 ? 108 : 64)
        Label(
          studio.sharesImages
            ? "Window images and control details" : "Control details only · no images",
          systemImage: studio.sharesImages ? "photo" : "text.alignleft"
        )
        .foregroundStyle(Color.honey)
        if !studio.modelID.isEmpty {
          Text(verbatim: studio.modelID).font(.system(size: font, design: .monospaced))
        }
        Text(
          "Instructions and speech transcripts can reach this provider. Microphone audio stays on this Mac. Provider charges and data policies apply."
        )
        .fixedSize(horizontal: false, vertical: true)
        HStack {
          Button("Keep disconnected") { studio.disconnect() }.buttonStyle(ActionButton())
          Spacer()
          Button("Share for this session") { studio.begin(destination) }
            .buttonStyle(ActionButton(tint: .honey))
        }
      } else {
        HStack {
          ProgressView().controlSize(.small)
          Text("Connecting to the selected window…")
          Spacer()
          Button("Cancel") { studio.disconnect() }.buttonStyle(ActionButton())
        }
      }
    }
  }

  private var mic: some View {
    Button(action: studio.toggleMic) {
      HStack(spacing: 6) {
        Image(systemName: studio.microphone ? "mic.fill" : "mic.slash")
        if studio.microphone && !quiet {
          HStack(spacing: 2) {
            ForEach(0..<4) { i in
              Capsule().frame(
                width: 3, height: CGFloat(4 + studio.level * Float([10, 17, 14, 8][i])))
            }
          }.frame(width: 18, height: 22).accessibilityHidden(true)
        } else {
          Text(studio.enablingVoice ? "Checking" : studio.microphone ? "On" : "Off")
        }
      }
    }
    .buttonStyle(ActionButton(tint: studio.microphone ? .sea : .clear))
    .keyboardShortcut("m", modifiers: [.command, .shift])
    .accessibilityLabel(
      studio.enablingVoice
        ? "Cancel microphone setup" : studio.microphone ? "Mute microphone" : "Turn on microphone"
    )
    .help("Use on-device speech recognition. Shift Command M.")
  }

  private var guideToggle: some View {
    Button {
      studio.guideDraft.toggle()
      writing = true
    } label: {
      Label("Guide", systemImage: studio.guideDraft ? "signpost.right.fill" : "signpost.right")
    }
    .buttonStyle(ActionButton(tint: studio.guideDraft ? .sea : .clear, compact: true))
    .disabled(studio.phase == .paused || studio.adjusting)
    .keyboardShortcut("g", modifiers: [.command, .shift])
    .accessibilityLabel("Guide my next typed request")
    .accessibilityValue(studio.guideDraft ? "On" : "Off")
    .help("Ask for the next step. You decide who makes the edit. Shift Command G.")
  }

  private var placeholder: String {
    if studio.answerMode { return "Answer the guide…" }
    if studio.guideDraft { return "What would you like to do?" }
    if studio.microphone {
      return studio.handsFree ? "Listening · speak or type" : "Say “Tandem…” or type"
    }
    return studio.plainText ? "Show me Document…" : "Ask about this window…"
  }

  private func example(_ title: String, draft: String, guide: Bool = false) -> some View {
    Button {
      guard !studio.draft.active, studio.ready, !studio.adjusting,
        studio.phase == .ready || studio.phase == .teaching
      else { return }
      studio.guideDraft = guide
      studio.editDraft(draft)
      writing = true
    } label: {
      Label(title, systemImage: guide ? "signpost.right" : "viewfinder")
    }
    .buttonStyle(ActionButton(compact: true))
    .help("Fill in “\(draft)”. You can edit it before sending.")
    .accessibilityHint("Places the example in the input box. Press Return when ready.")
  }

  @ViewBuilder private var invitations: some View {
    if !studio.draft.active && !studio.guideDraft && studio.transcript.isEmpty
      && studio.guide == nil && !studio.microphone && !studio.adjusting
      && (studio.phase == .teaching || studio.phase == .ready),
      let window = studio.sharingScope.first(where: { $0.id == studio.currentWindow })
    {
      HStack(spacing: 9) {
        Button(action: studio.tour) {
          Label("Show me around", systemImage: "map")
        }
        .buttonStyle(ActionButton(compact: true))
        .keyboardShortcut("t", modifiers: [.command, .shift])
        .accessibilityHint("Explain controls one by one without making changes.")
        .accessibilityIdentifier("tour.start")
        if window.builtIn || window.bundle == "org.tandem.computeruse.cove" {
          example("Find saturation", draft: "Show me saturation")
          example(
            "Warm up the picture", draft: "make it warmer then bring out the colors", guide: true)
        } else if Inspection.textApps.contains(window.bundle) {
          example("Find the document", draft: "Show me Document")
          if studio.plainText {
            example("Insert a line", draft: "type \"A morning by the sea.\"", guide: true)
          }
        } else {
          Button {
            studio.guideDraft = true
            writing = true
          } label: {
            Label("Ask about a task", systemImage: "signpost.right")
          }.buttonStyle(ActionButton(compact: true))
        }
      }
    }
  }

  private var input: some View {
    VStack(alignment: .leading, spacing: 10) {
      HStack(spacing: 8) {
        Label(studio.activeScope, systemImage: "macwindow")
          .lineLimit(1).truncationMode(.middle)
          .help(studio.activeScope)
        if studio.sharingScope.count > 1 {
          Text("2 windows").foregroundStyle(subdued)
            .accessibilityLabel("Two selected windows")
            .help(studio.sharingScope.map { $0.label }.joined(separator: "\n"))
        }
        Spacer(minLength: 8)
        Label(
          studio.activePlannerName,
          systemImage: studio.remoteActive ? "arrow.up.right.circle.fill" : "lock.fill"
        )
        .foregroundStyle(studio.remoteActive ? Color.honey : subdued)
        .lineLimit(1).help(studio.destination.location)
        if studio.teaching && !studio.microphone && !studio.enablingVoice && studio.guide == nil {
          Button(action: studio.askOnce) {
            Label("Ask by voice", systemImage: "waveform")
          }
          .buttonStyle(ActionButton(tint: .sea, compact: true))
          .disabled(!studio.canAskOnce)
          .accessibilityIdentifier("question.start")
          .accessibilityHint("Dictate one question on this Mac and review it before asking.")
          .help("Speak once, then check the words. The microphone turns off after one question.")
        }
      }.foregroundStyle(subdued).font(.system(size: font - 1))
      HStack(spacing: 8) {
        mic
        if studio.answerMode {
          Label("Reply", systemImage: "arrowshape.turn.up.left").foregroundStyle(Color.sea)
        } else {
          guideToggle
        }
        HStack {
          TextField(
            placeholder,
            text: Binding(get: { studio.draft.text }, set: studio.editDraft)
          )
          .textFieldStyle(.plain)
          .focused($writing)
          .onSubmit { submit() }
          .accessibilityLabel(studio.answerMode ? "Reply to guide" : "Instruction or correction")
          if studio.draft.active {
            Button(action: studio.clearDraft) { Image(systemName: "xmark.circle") }
              .buttonStyle(.plain).accessibilityLabel("Discard draft")
          }
          Button(action: submit) {
            Image(systemName: "arrow.up.circle.fill").font(.system(size: 24))
          }
          .buttonStyle(.plain).foregroundStyle(.white)
          .disabled(!studio.draft.canSubmit).accessibilityLabel("Send instruction")
        }
        .padding(.horizontal, 11).frame(minHeight: 40)
        .background(Color.black.opacity(0.32), in: RoundedRectangle(cornerRadius: 12))
        .overlay(
          RoundedRectangle(cornerRadius: 12).stroke(
            writing ? Color.sea : Color.white.opacity(strong ? 0.8 : 0.22), lineWidth: 1.4))
        if studio.phase == .paused {
          Button("Resume", action: studio.resume).buttonStyle(ActionButton(tint: .honey))
            .keyboardShortcut("r", modifiers: [.command, .shift])
            .accessibilityIdentifier("session.resume")
        } else if studio.adjusting {
          Button("There", action: studio.settle).buttonStyle(ActionButton(tint: .honey))
            .keyboardShortcut(.return, modifiers: .command)
        }
      }
      invitations
      if studio.guideDraft {
        Label("Your next request will show a suggestion first.", systemImage: "signpost.right")
          .foregroundStyle(Color.sea)
      }
      if studio.draft.tooLong {
        Text("Shorten your instruction to 4096 characters.").foregroundStyle(Color.honey)
      } else if studio.draft.unchanged {
        Text("Change the words to send a new request.").foregroundStyle(subdued)
      } else if studio.draft.active && studio.microphone {
        Text("Typing · voice stop and disconnect still work").foregroundStyle(subdued)
      }
      if let notice = studio.voiceNotice {
        HStack(spacing: 10) {
          Label(notice, systemImage: "mic.slash").foregroundStyle(Color.honey)
            .fixedSize(horizontal: false, vertical: true)
          Spacer()
          Button("Dismiss") { studio.voiceNotice = nil }
            .buttonStyle(ActionButton(compact: true))
        }
      }
      if !studio.transcript.isEmpty {
        HStack {
          Image(systemName: "text.quote").accessibilityHidden(true)
          Text(studio.transcript).lineLimit(2).truncationMode(.middle)
            .accessibilityLabel("Last instruction, \(studio.transcript)")
          Spacer()
          Button {
            studio.editLine()
            writing = true
          } label: {
            Label("Edit", systemImage: "pencil")
          }
          .buttonStyle(.plain)
          .disabled(studio.draft.active)
          .keyboardShortcut("e", modifiers: .command)
          .help("Edit this instruction. Send it as a new request.")
        }.foregroundStyle(subdued)
      }
    }
  }

  private func submit() {
    studio.typeCommand()
    if studio.draft.active { writing = true }
  }

  @ViewBuilder private var review: some View {
    if let card = studio.review {
      VStack(alignment: .leading, spacing: 7) {
        Text("\(card.verb) · \(card.destination)").fontWeight(.bold).foregroundStyle(Color.honey)
        ScrollView {
          Text(card.payload).font(.system(size: font, design: .monospaced)).textSelection(.enabled)
        }
        .frame(maxHeight: 130)
        HStack {
          Button("Decline") { studio.answer(card, false) }.buttonStyle(ActionButton())
          Spacer()
          Button("Confirm this exact action") { studio.answer(card, true) }
            .buttonStyle(ActionButton(tint: .honey))
        }
      }
    }
  }

  private var footer: some View {
    HStack(spacing: 7) {
      if studio.teaching && studio.availableControl {
        Button(
          studio.lesson == nil ? "Enable edits" : "Enable picture edits", action: studio.enable
        )
        .disabled(studio.phase == .paused || studio.spokenQuestion != nil)
        .accessibilityIdentifier("session.enable")
      } else if studio.availableControl {
        Button("My turn", action: studio.handoff).disabled(studio.phase == .paused)
          .accessibilityIdentifier("session.handoff")
          .keyboardShortcut("h", modifiers: [.command, .shift])
      }
      if studio.phase == .working || studio.review != nil {
        Button("Cancel task", action: studio.cancel)
      }
      Spacer(minLength: 0)
      Button {
        if !studio.showingOptions { page = "Session" }
        studio.showingOptions.toggle()
      } label: {
        Image(systemName: "slider.horizontal.3")
      }.accessibilityLabel("Pace and settings")
      Button {
        studio.disconnect()
      } label: {
        Label("Disconnect", systemImage: "power")
      }.keyboardShortcut("d", modifiers: [.command, .shift])
        .accessibilityIdentifier("session.disconnect")
      if !studio.dockTop { stopButton }
    }.buttonStyle(ActionButton(compact: true))
  }

  private var sessionSettings: some View {
    VStack(alignment: .leading, spacing: 12) {
      if !studio.ready {
        Picker("Stop switch", selection: $studio.keyCode) {
          Text("F8").tag(100)
          Text("F13").tag(105)
          Text("F18").tag(79)
        }
        if studio.choices.count > 1 && studio.target != nil {
          Picker("Second window", selection: $studio.secondary) {
            Text("None").tag("")
            ForEach(studio.choices.filter { $0.id != studio.selected }) { item in
              Text("\(item.label) · \(item.id)").tag(item.id)
            }
          }
        }
        HStack(spacing: 20) {
          Stepper("\(studio.budget) requests", value: $studio.budget, in: 5...300, step: 5)
          Stepper("\(studio.minutes) min", value: $studio.minutes, in: 1...60)
        }
      }
      HStack {
        Text("Pace")
        Slider(
          value: Binding(get: { 0.78 - studio.pace }, set: { studio.changePace(0.78 - $0) }),
          in: 0.08...0.70, step: 0.02
        )
        .accessibilityLabel("Adjustment pace")
        .accessibilityValue(
          "\(Int((studio.pace * 1000).rounded())) milliseconds to inspect each change")
        Text("\(Int((studio.pace * 1000).rounded())) ms pause").monospacedDigit()
      }
      Text("Escape twice to stop · Shift ⌘ M for mic · Shift ⌘ D to leave")
        .foregroundStyle(subdued).font(.system(size: font - 1))
    }
  }

  private var accessSettings: some View {
    VStack(alignment: .leading, spacing: 12) {
      HStack {
        Toggle("More contrast", isOn: $studio.contrast)
        Toggle("Larger type", isOn: $studio.large)
        Toggle("Less motion", isOn: $studio.reduceMotion)
      }.toggleStyle(.checkbox)
      Toggle(
        "Control Shift Space to show the bar",
        isOn:
          Binding(get: { studio.useSummonKey }, set: studio.setSummonKey)
      )
      .toggleStyle(.checkbox)
      Toggle("Show pointer rest in the bar", isOn: $studio.showRest)
        .toggleStyle(.checkbox)
        .help("For a pointing device with drift. Movement inside the editor still pauses edits.")
      if studio.useSummonKey && !studio.summonRegistered {
        Text("Shortcut in use. Show Tandem from the menu bar.").foregroundStyle(Color.honey)
      }
      Toggle("Announce results with the mic on · Use headphones", isOn: $studio.headsetFeedback)
        .toggleStyle(.checkbox)
        .help("VoiceOver can be picked up as speech. This resets when you disconnect.")
      Toggle("Hands-free commands without “Tandem”", isOn: $studio.handsFree)
        .toggleStyle(.checkbox).disabled(studio.microphone || studio.enablingVoice)
      Text(
        studio.handsFree
          ? "Use a phrase like “a bit more” in a quiet room. Nearby speech can sound like instructions."
          : "Address me by name. Stop and disconnect are local commands while listening."
      )
      .foregroundStyle(subdued).fixedSize(horizontal: false, vertical: true)
    }
  }

  private var settings: some View {
    VStack(alignment: .leading, spacing: 15) {
      Picker("Settings", selection: $page) {
        if !studio.ready { Text("Model").tag("Model") }
        Text("Session").tag("Session")
        Text("Accessibility").tag("Access")
      }.pickerStyle(.segmented).labelsHidden()
      if page == "Model" && !studio.ready {
        ModelSettings(studio: studio)
      } else if page == "Access" {
        accessSettings
      } else {
        sessionSettings
      }
      if studio.ready {
        HStack {
          mic
          Spacer()
          Button("Back to session") { studio.showingOptions = false }
            .buttonStyle(ActionButton(tint: .sea))
        }
      }
    }
  }

  private var middle: some View {
    VStack(alignment: .leading, spacing: 12) {
      if let check = studio.practice {
        if let access = studio.readiness {
          VoicePreview(
            studio: studio, check: check, access: previewAccess ?? access, strong: strong)
        } else {
          voiceCheck(check)
        }
      } else if studio.loadingPicture {
        HStack(spacing: 10) {
          ProgressView().controlSize(.small)
          Text("Preparing Point Reyes").fontWeight(.medium)
          Spacer()
          Button("Cancel", action: studio.cancelPicture)
            .buttonStyle(ActionButton(compact: true))
            .accessibilityIdentifier("picture.cancel")
        }
      } else if studio.connecting {
        confirm
      } else if studio.showingOptions && studio.review == nil {
        settings
      } else if studio.ready {
        if let lesson = studio.lesson {
          PictureCard(studio: studio, lesson: lesson)
        }
        if let question = studio.spokenQuestion {
          QuestionCard(studio: studio, question: question)
        } else {
          input
        }
        if let step = studio.guide, studio.review == nil {
          GuidePanel(studio: studio, step: step) { writing = true }
        }
        if let offer = studio.correction, studio.guide == nil, studio.review == nil {
          SamplePanel(studio: studio, offer: offer)
        }
        review
      } else {
        if let interrupted = studio.unconfirmed {
          VStack(alignment: .leading, spacing: 5) {
            Label("Check the result", systemImage: "exclamationmark.triangle")
              .foregroundStyle(Color.honey).fontWeight(.semibold)
            Text(interrupted.notice).fixedSize(horizontal: false, vertical: true)
          }
          .frame(maxWidth: .infinity, alignment: .leading)
          .padding(12)
          .background(Color.honey.opacity(0.09), in: RoundedRectangle(cornerRadius: 12))
          .accessibilityElement(children: .combine)
          .accessibilityIdentifier("session.unconfirmed")
        }
        permissions
      }
      let status =
        studio.spokenQuestion?.stage == .review
        ? "Press Command Return to ask for a hint. You make the change." : studio.detail
      Text(status)
        .foregroundStyle(studio.held || studio.phase == .paused ? Color.honey : subdued)
        .font(.system(size: font, weight: .medium))
        .lineLimit(3).fixedSize(horizontal: false, vertical: true)
        .accessibilityLabel("Status, \(status)")
        .accessibilityIdentifier("session.status")
      if studio.lesson == nil && studio.ready && studio.showRest && !studio.showingOptions {
        Divider()
        HStack(spacing: 14) {
          BarRegion { studio.restMarker = $0 }
            .frame(width: 84, height: 84)
            .background(Circle().strokeBorder(Color.sea, lineWidth: 1.5))
            .overlay(
              Circle().strokeBorder(subdued, style: StrokeStyle(lineWidth: 1, dash: [2, 4]))
                .padding(11)
            )
            .accessibilityHidden(true)
          VStack(alignment: .leading, spacing: 4) {
            Text("Pointer rest").fontWeight(.semibold)
            Text("Move once to this circle. Entering the selected window still pauses edits.")
              .foregroundStyle(subdued)
              .fixedSize(horizontal: false, vertical: true)
          }
          Spacer(minLength: 4)
          Button("Park pointer", action: studio.parkPointer)
            .buttonStyle(ActionButton())
            .keyboardShortcut("p", modifiers: [.command, .option])
            .disabled(!studio.canPark)
            .help("Choose My turn or Stop first. Option Command P.")
        }
      }
    }
    .fixedSize(horizontal: false, vertical: true)
    .frame(maxWidth: .infinity, alignment: .leading)
  }

  /// The real panel supplies the visible height of its current display.
  /// Measure the unconstrained column, never the scroll view's default
  /// preferred size. Stop and Disconnect stay outside the scrolling region.
  private var panelWidth: CGFloat { studio.large ? 680 : 582 }
  private var tight: Bool { (studio.panelHeight ?? 800) < 270 }
  private var inset: CGFloat { tight ? 10 : 17 }
  private var gap: CGFloat { tight ? 8 : 12 }

  private var contents: some View {
    VStack(alignment: .leading, spacing: gap) {
      header
        .onGeometryChange(for: CGFloat.self) {
          $0.size.height.rounded(.up)
        } action: {
          headerHeight = $0
        }
      if let limit = studio.panelHeight {
        let fixed = 2 * inset + gap + headerHeight + (studio.ready ? gap + footerHeight : 0)
        let room = max(48, (limit - fixed).rounded(.down))
        ScrollView(.vertical) {
          // Keep the proposed width independent of the measured height.
          // Otherwise the scroller changes line breaks and photo height,
          // which changes the scroller again during the same layout pass.
          middle
            .frame(width: panelWidth - 34 - 16, alignment: .leading)
            .frame(maxWidth: .infinity, alignment: .leading)
            .onGeometryChange(for: CGFloat.self) {
              min(room, $0.size.height.rounded(.up))
            } action: { height in
              #if DEBUG
                studio.viewportMeasurements += 1
              #endif
              guard height > 0, height != middleHeight else { return }
              middleHeight = height
            }
        }
        .scrollBounceBehavior(.basedOnSize)
        .frame(height: min(room, middleHeight))
        .background(BarRegion { studio.viewport = $0 })
      } else {
        middle
      }
      if studio.ready {
        footer
          .onGeometryChange(for: CGFloat.self) {
            $0.size.height.rounded(.up)
          } action: {
            footerHeight = $0
          }
      }
    }
  }

  var body: some View {
    contents
      .font(.system(size: font))
      .foregroundStyle(.white)
      .tint(Color.sea)
      .padding(.horizontal, 17).padding(.vertical, inset)
      .frame(width: panelWidth, alignment: .leading)
      .fixedSize(horizontal: false, vertical: true)
      .background(
        strong ? Color.black : Color.slate,
        in: RoundedRectangle(cornerRadius: 23, style: .continuous)
      )
      .overlay(
        RoundedRectangle(cornerRadius: 23, style: .continuous)
          .stroke(.white.opacity(strong ? 0.86 : 0.17), lineWidth: strong ? 2 : 1)
      )
      .preferredColorScheme(.dark)
      .onAppear { studio.requestTyping = { writing = true } }
      .onGeometryChange(for: CGSize.self) {
        $0.size
      } action: { _ in
        studio.onResize?()
      }
  }
}

extension Studio {
  var acceptsText: Bool {
    guard let target, Inspection.textApps.contains(target.bundle) else { return false }
    if let other = choices.first(where: { $0.id == secondary }) {
      return Inspection.textApps.contains(other.bundle)
    }
    return true
  }
}
