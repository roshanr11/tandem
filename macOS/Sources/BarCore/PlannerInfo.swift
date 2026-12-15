import Foundation

/// Human-readable defaults for bundled profiles. The child declares the
/// actual destination at connection time. No name here grants consent.
public struct PlannerInfo {
  public let name: String
  public let note: String
  public let remote: Bool?

  public init(_ id: String) {
    switch id {
    case "offline":
      name = "Local commands"
      note = "No model server. Name a visible control, then ask for a change."
      remote = false
    case "llama-guide":
      name = "Local guide"
      note =
        "Run scripts/llama first. A model gets slider names and questions when you need help finding a control. Edits use local commands."
      remote = false
    case "llama", "llama-labels", "ollama", "ollama-labels":
      let server = id.hasPrefix("ollama") ? "Ollama" : "llama.cpp"
      let names = id.hasSuffix("-labels")
      name = server + (names ? " · labels" : " · vision")
      note =
        "Requires \(server) on this Mac. The server gets instructions and control details"
        + (names ? " without images." : " with a picture of the selected window.")
      remote = false
    case "compatible":
      name = "Compatible server"
      note =
        "Use Chat Completions with LM Studio, vLLM or a hosted endpoint. Even a local server may forward data."
      remote = true
    case "chat-private":
      name = "Private Chat Completions"
      note = "Use a private Unix socket. Start the local server before connecting."
      remote = false
    case "responses", "gemini", "anthropic", "openrouter":
      name = [
        "responses": "OpenAI Responses", "gemini": "Gemini Live", "anthropic": "Anthropic",
        "openrouter": "OpenRouter",
      ][id]!
      note =
        "Remote service. Sharing selected windows and instructions needs a separate decision. Provider charges may apply."
      remote = true
    default:
      name = id
      note = "Custom profile. Check its code and destination before connecting."
      remote = nil
    }
  }

  public static func keyName(_ id: String) -> String? {
    switch id {
    case "responses": return "OPENAI_API_KEY"
    case "gemini": return "GEMINI_API_KEY"
    case "anthropic": return "ANTHROPIC_API_KEY"
    case "openrouter": return "OPENROUTER_API_KEY"
    default: return nil
    }
  }

  /// Keep local planners from inheriting API keys or unrelated shell state.
  public static func environment(for id: String, source: [String: String]) -> [String: String] {
    var allowed: Set<String> = ["HOME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TZ"]
    if ["llama-guide", "llama", "llama-labels", "chat-private"].contains(id) {
      allowed.insert("AFTERTOUCH_LLAMA_SOCKET")
    }
    if let key = keyName(id) { allowed.insert(key) }
    var result = source.filter { allowed.contains($0.key) }
    result["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
    return result
  }
}
