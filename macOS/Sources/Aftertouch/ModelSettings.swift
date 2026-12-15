import BarCore
import SwiftUI

/// Model selection stays available before any window or microphone grant.
struct ModelSettings: View {
  @ObservedObject var studio: Studio
  private var profile: String { studio.profile }
  private var asksKey: Bool {
    PlannerInfo.keyName(profile) != nil
      || (profile == "compatible" && studio.setup.endpoint.hasPrefix("https://"))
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
      if profile == "compatible" || profile == "openrouter" {
        Picker("Output", selection: $studio.setup.format) {
          Text("Schema").tag("schema")
          Text("JSON").tag("json")
          Text("Prompt only").tag("prompt")
        }.pickerStyle(.segmented)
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
      if profile != "offline" {
        Button("Use local commands") { studio.profile = "offline" }
          .buttonStyle(ActionButton(compact: true))
      }
    }
    .textFieldStyle(.roundedBorder)
  }
}
