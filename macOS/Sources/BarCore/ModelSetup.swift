import Foundation

/// Operator choices are supplied when launching a fresh child. No packet from
/// a model or a selected window can change the provider, host, key or modality.
public struct ModelSetup: Equatable {
  public var model = ""
  public var endpoint = "http://127.0.0.1:1234/v1/chat/completions"
  public var format = "json"
  public var images = false

  public init() {}

  public static func acceptsModel(_ id: String) -> Bool {
    [
      "compatible", "chat-private", "anthropic", "openrouter", "gemini", "responses",
      "ollama", "ollama-labels", "llama", "llama-labels",
    ].contains(id)
  }

  public static func imageChoice(_ id: String) -> Bool {
    ["compatible", "openrouter", "anthropic", "chat-private"].contains(id)
  }

  public static func example(_ id: String) -> String {
    switch id {
    case "compatible": return "ID of your loaded model"
    case "openrouter": return "openai/gpt-4.1-mini"
    case "anthropic": return "claude-sonnet-4-5"
    case "responses": return "gpt-4.1-mini"
    case "gemini": return "gemini-4-live"
    case "ollama", "ollama-labels": return "qwen3-vl:4b-instruct"
    default: return "qwen3-vl-2b"
    }
  }

  public func problem(for id: String, key: String) -> String? {
    if !model.isEmpty {
      guard Self.acceptsModel(id),
        model.range(of: #"^[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,179}\z"#, options: .regularExpression)
          != nil,
        !model.contains("//"), !model.contains(".."), !model.lowercased().hasPrefix("sk-"),
        !model.lowercased().hasPrefix("ghp-")
      else { return "Enter a public model ID. Use the private field for a key." }
      if id == "gemini",
        model.range(of: #"^[a-z0-9.-]{3,100}\z"#, options: .regularExpression) == nil
      {
        return "Use a Gemini model ID without the models/ prefix."
      }
      if id == "responses",
        model.count > 128 || model.contains("/")
      {
        return "Use the short model ID for this profile or choose Compatible server."
      }
      if PlannerInfo(id).remote == false && model.lowercased().contains("cloud") {
        return "Choose an on-device model for this local connection."
      }
    } else if id == "compatible" {
      return "Enter the model ID shown by your server."
    }
    if id == "compatible" {
      guard endpoint.utf8.count <= 512,
        endpoint.range(
          of:
            #"^(?:https://[a-z0-9.-]+(?::[0-9]{1,5})?|http://127\.0\.0\.1:[0-9]{1,5})(?:/[a-zA-Z0-9._~-]+)*/chat/completions\z"#,
          options: .regularExpression) != nil,
        !endpoint.contains("/../"), !endpoint.contains("/./"),
        let url = URL(string: endpoint), let host = url.host, !host.isEmpty,
        (1...65535).contains(url.port ?? 443)
      else { return "Use a full HTTPS or 127.0.0.1 Chat Completions URL without credentials." }
      if url.port == 443 && url.scheme == "https" { return "Remove the default :443 port." }
      if url.port == 80 && url.scheme == "http" { return "Choose a local port other than 80." }
      if !key.isEmpty && !endpoint.hasPrefix("https://") { return "A server key requires HTTPS." }
    }
    if !key.isEmpty {
      guard PlannerInfo.keyName(id) != nil || id == "compatible",
        key.range(of: #"^[!-~]{1,4096}\z"#, options: .regularExpression) != nil
      else { return "Check the key and remove spaces or line breaks." }
    }
    if !["json", "prompt", "schema"].contains(format) { return "Choose a response format." }
    return nil
  }

  public func arguments(for id: String, key: String) throws -> [String] {
    guard problem(for: id, key: key) == nil else { throw FlowError.refused }
    var args: [String] = []
    if !model.isEmpty { args += ["--model", model] }
    if id == "compatible" {
      args += ["--endpoint", endpoint]
      if !key.isEmpty { args.append("--use-chat-key") }
    }
    if ["compatible", "openrouter", "chat-private"].contains(id) {
      args += ["--output-format", format]
    }
    if Self.imageChoice(id) { args.append(images ? "--include-images" : "--labels-only") }
    return args
  }
}
