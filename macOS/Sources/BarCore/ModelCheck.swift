import Foundation

/// A development child receives only its selected provider's environment.
/// The model key must never appear in an argument or an IPC packet.
enum RuntimeCommand {
  static func configure(
    _ process: Process, python: URL, arguments: [String], profile: URL?, setup: ModelSetup?,
    key: String
  ) throws {
    var args = arguments
    if let profile { args += ["--config", profile.path] }
    let id = profile?.deletingPathExtension().lastPathComponent ?? "offline"
    var env = PlannerInfo.environment(for: id, source: ProcessInfo.processInfo.environment)
    if let setup {
      args += try setup.arguments(for: id, key: key)
      if !key.isEmpty {
        guard let slot = id == "compatible" ? "TANDEM_CHAT_API_KEY" : PlannerInfo.keyName(id)
        else { throw FlowError.refused }
        env[slot] = key
      }
    } else if !key.isEmpty {
      throw FlowError.refused
    }
    process.executableURL = python
    process.arguments = args
    process.environment = env
    process.standardError = FileHandle.nullDevice
  }
}

/// Only a fixed result code reaches the interface. Never display the server's
/// reply, a Python error, a path or any of the key material.
public struct ModelCheckResult: Decodable, Sendable {
  public enum Status: String, Decodable, Sendable {
    case match, other, unreachable, setup, key, missing, rate, deadline, format, refused
  }
  public let status: Status
  public let elapsed: Int
  public let images: Bool
  private let connected: Bool

  private enum CodingKeys: String, CodingKey {
    case status, connected
    case elapsed = "elapsed_ms"
    case images = "sample_image"
  }

  public var message: String {
    switch status {
    case .match: return "Found Saturation in the sample."
    case .other: return "The reply missed Saturation. Try a different model or format."
    case .unreachable: return "Couldn’t reach the server. Check its address and that it’s running."
    case .setup: return "Check the selected model and its permissions."
    case .key: return "Check the provider key and access to the model."
    case .missing: return "Check the model ID and the full server address."
    case .rate: return "The provider reported a limit. Check usage before trying again."
    case .deadline: return "The request timed out. Try labels or a smaller model."
    case .format: return "I couldn’t read the reply. Check the model and the output format."
    case .refused: return "The server refused the request. Check model and format support."
    }
  }

  static func parse(_ data: Data, exit: Int32) -> Self? {
    guard data.count < 2048,
      let reply = try? JSONDecoder().decode(Self.self, from: data),
      reply.connected == false, (0...60_000).contains(reply.elapsed),
      exit == (reply.status == .match ? 0 : 1)
    else { return nil }
    return reply
  }
}

/// A separate, short-lived provider check has no launch arguments for a
/// host, window or microphone, and no access to the live transport.
public final class ModelCheck {
  private let process = Process()

  public init() {}

  public static func includesImage(for id: String, setup: ModelSetup) -> Bool {
    if ModelSetup.imageChoice(id) { return setup.images }
    return ["responses", "llama", "ollama"].contains(id)
  }

  public static func destination(for id: String, setup: ModelSetup) -> String? {
    switch id {
    case "compatible": return setup.endpoint
    case "openrouter": return "https://openrouter.ai/api/v1/chat/completions"
    case "anthropic": return "https://api.anthropic.com/v1/messages"
    case "responses": return "https://api.openai.com/v1/responses"
    default: return nil
    }
  }

  public func run(
    python: URL, profile: URL?, setup: ModelSetup, key: String = "", consent: String? = nil,
    completion: @escaping @Sendable (ModelCheckResult?) -> Void
  ) throws {
    let id = profile?.deletingPathExtension().lastPathComponent ?? "offline"
    let sample = Self.includesImage(for: id, setup: setup) ? "image" : "labels"
    var args = ["-I", "-m", "aftertouch", "check-model", "--expect-sample", sample]
    if let remote = Self.destination(for: id, setup: setup) {
      guard consent == remote else { throw FlowError.refused }
      args += ["--consent", remote]
    } else if PlannerInfo(id).remote != false || consent != nil {
      throw FlowError.refused
    }
    try RuntimeCommand.configure(
      process, python: python, arguments: args, profile: profile,
      setup: setup, key: key)
    let output = Pipe()
    process.standardInput = FileHandle.nullDevice
    process.standardOutput = output
    process.terminationHandler = { child in
      let report = try? output.fileHandleForReading.read(upToCount: 2048)
      completion(report.flatMap { ModelCheckResult.parse($0, exit: child.terminationStatus) })
    }
    try process.run()
  }

  public func cancel() {
    if process.isRunning { process.terminate() }
  }
}
