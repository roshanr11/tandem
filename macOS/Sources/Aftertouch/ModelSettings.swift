import BarCore
import SwiftUI

/// Model selection stays available before any window or microphone grant.
struct ModelSettings: View {
  @ObservedObject var studio: Studio
  @State private var reviewing: String?
  private var profile: String { studio.profile }
  private var asksKey: Bool {
    PlannerInfo.keyName(profile) != nil
      || (profile == "compatible" && studio.setup.endpoint.hasPrefix("https://"))
  }

  @ViewBuilder private func localModels(_ source: ModelSource) -> some View {
    let list = studio.models
    VStack(alignment: .leading, spacing: 7) {
      HStack(spacing: 9) {
        if let request = list.completed, request.source == source,
          let choices = list.result, !choices.names.isEmpty
        {
          Menu("Choose model") {
            ForEach(choices.names, id: \.self) { name in
              Button {
                studio.chooseModel(name, from: request)
              } label: {
                if name == studio.setup.model {
                  Label(name, systemImage: "checkmark")
                } else {
                  Text(verbatim: name)
                }
              }
            }
          }
          .fixedSize()
          .accessibilityIdentifier("models.choose")
        }
        if list.pending != nil {
          ProgressView().controlSize(.small)
          Text("Looking for models…")
          Button("Cancel", action: studio.clearModels).buttonStyle(ActionButton(compact: true))
        } else {
          Button(list.completed == nil ? "List models" : "Refresh") {
            reviewing = nil
            studio.listModels()
          }
          .buttonStyle(ActionButton(compact: true))
          .disabled(studio.checkingModel)
          .accessibilityIdentifier("models.list")
          .accessibilityHint("Get model IDs from \(source.address). No sample is sent.")
          Text(verbatim: source.address)
            .foregroundStyle(Color.white.opacity(0.78))
        }
      }
      if list.pending == nil {
        Text(list.result?.message ?? "Read model IDs only. Your selection stays as you left it.")
          .fixedSize(horizontal: false, vertical: true)
          .accessibilityIdentifier("models.result")
      }
    }
  }

  @ViewBuilder private var check: some View {
    let destination = ModelCheck.destination(for: profile, setup: studio.setup)
    if studio.checkingModel {
      HStack {
        ProgressView().controlSize(.small)
        Text("Checking the sample. No window or mic connected.")
        Spacer()
        Button("Cancel", action: studio.cancelModelCheck)
          .buttonStyle(ActionButton(compact: true))
      }
    } else if let destination, reviewing == destination {
      VStack(alignment: .leading, spacing: 7) {
        Text("Send one sample to this address?").fontWeight(.semibold)
        Text(verbatim: destination).foregroundStyle(Color.honey)
          .font(.system(.callout, design: .monospaced)).fixedSize(horizontal: false, vertical: true)
        Text(
          (ModelCheck.includesImage(for: profile, setup: studio.setup)
            ? "An example image, slider labels and a question."
            : "Example slider labels and a question.")
            + " No desktop or voice data. Provider charges and retention policies may apply."
        ).fixedSize(horizontal: false, vertical: true)
        HStack {
          Button("Cancel") { reviewing = nil }.buttonStyle(ActionButton(compact: true))
          Button("Send sample") {
            reviewing = nil
            studio.testModel(consent: destination)
          }.buttonStyle(ActionButton(tint: .honey, compact: true))
        }
      }
    } else {
      HStack(spacing: 10) {
        Button("Try on a sample") {
          if let destination { reviewing = destination } else { studio.testModel() }
        }
        .buttonStyle(ActionButton(tint: .sea, compact: true))
        .accessibilityIdentifier(profile == "offline" ? "model.sample.local" : "model.sample")
        .accessibilityHint("Test the model with sample sliders without connecting a window.")
        Text(studio.sampleResult ?? "Ask which slider makes colors pop. No desktop or voice data.")
          .accessibilityIdentifier("model.result")
          .fixedSize(horizontal: false, vertical: true)
      }
    }
  }

  var body: some View {
    VStack(alignment: .leading, spacing: 11) {
      Picker("Model provider", selection: $studio.profile) {
        ForEach(studio.providers, id: \.self) { name in
          Text(PlannerInfo(name).name).tag(name)
        }
      }
      Text(studio.plannerInfo.note)
        .foregroundStyle(studio.plannerInfo.remote == false ? Color.sea : Color.honey)
        .fixedSize(horizontal: false, vertical: true)
      if ModelSetup.acceptsModel(profile) {
        LabeledContent("Model ID") {
          TextField(ModelSetup.example(profile), text: $studio.setup.model)
            .accessibilityLabel("Model ID")
        }
      }
      if profile == "compatible" {
        LabeledContent("Endpoint") {
          TextField("Full Chat Completions URL", text: $studio.setup.endpoint)
            .accessibilityLabel("Server address")
        }
      }
      if let source = studio.modelSource {
        localModels(source)
      }
      if ["compatible", "openrouter", "chat-private"].contains(profile) {
        Picker("Output", selection: $studio.setup.format) {
          Text("Schema").tag("schema")
          Text("JSON").tag("json")
          Text("Prompt only").tag("prompt")
        }.pickerStyle(.segmented)
          .help(
            "Prefer Schema for structured output. Use JSON or Prompt only if the server needs it.")
      }
      if asksKey {
        LabeledContent("API key") {
          SecureField(
            profile == "compatible" ? "Optional for HTTPS" : "For this session only",
            text: $studio.providerKey
          ).accessibilityLabel("Private provider key for one session")
        }
        Text("The key goes to the local runtime for this provider. Tandem doesn’t save it.")
          .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
      }
      if ModelSetup.imageChoice(profile) {
        Toggle("Include images of the selected window", isOn: $studio.setup.images)
          .toggleStyle(.checkbox)
        Text(
          studio.setup.images
            ? "Choose a model that accepts images. Anything visible in this window can be shared."
            : "Labels only. The model gets instructions and control details without screenshots."
        )
        .fixedSize(horizontal: false, vertical: true)
      }
      if let issue = studio.setupProblem {
        Label(issue, systemImage: "info.circle").foregroundStyle(Color.honey)
          .fixedSize(horizontal: false, vertical: true)
      } else if profile == "offline" {
        Label("Ready without an account or a model download.", systemImage: "checkmark.circle")
          .foregroundStyle(Color.sea)
      }
      if profile != "gemini" && studio.setupProblem == nil && studio.models.pending == nil {
        check
      }
      if profile != "offline" && !studio.checkingModel {
        Button("Use local commands") { studio.profile = "offline" }
          .buttonStyle(ActionButton(compact: true))
      }
    }
    .textFieldStyle(.roundedBorder)
    .onChange(of: profile) { _, _ in reviewing = nil }
    .onChange(of: studio.setup) { _, _ in reviewing = nil }
    .onChange(of: studio.providerKey) { _, _ in reviewing = nil }
    .onDisappear {
      studio.cancelModelCheck()
      studio.clearModels()
    }
  }
}
