import Foundation

/// Listing is intentionally narrower than the set of legal endpoints for
/// inference. A single, explicitly selected local address. No credentials.
public struct ModelSource: Equatable, Sendable {
  public let profile: String
  public let address: String
  let arguments: [String]

  public init?(profile: String, setup: ModelSetup) {
    self.profile = profile
    switch profile {
    case "ollama", "ollama-labels":
      address = "127.0.0.1:11434"
      arguments = ["ollama"]
    case "chat-private", "llama", "llama-labels":
      address = "your private socket"
      arguments = ["private"]
    case "compatible":
      guard setup.endpoint.utf8.count <= 64,
        setup.endpoint.range(
          of: #"^http://127\.0\.0\.1:[1-9][0-9]{0,4}/v1/chat/completions\z"#,
          options: .regularExpression) != nil,
        let port = URL(string: setup.endpoint)?.port, (1024...65535).contains(port)
      else { return nil }
      address = "127.0.0.1:\(port)"
      arguments = ["compatible", "--endpoint", setup.endpoint]
    default: return nil
    }
  }
}

public struct ModelChoices: Decodable, Sendable {
  enum Status: String, Decodable, Sendable {
    case ready, empty, blocked, privacy, unavailable, deadline, format
  }
  let status: Status
  public let names: [String]
  let more: Bool

  public var message: String {
    switch status {
    case .ready:
      return more
        ? "First 16 IDs. Choose one or type another."
        : "Choose a model or type an ID. Test it on a sample."
    case .empty: return "No usable IDs found. Load a model or enter its ID."
    case .blocked: return "Check the local address and private socket permissions."
    case .privacy: return "Start Ollama with OLLAMA_NO_CLOUD=1, then refresh."
    case .unavailable: return "Can’t reach the local server. Start it and try again."
    case .deadline: return "The local server took too long. Try again or type the ID."
    case .format: return "This server didn’t return a model list. Try entering an ID."
    }
  }

  static func parse(_ data: Data, exit: Int32) -> Self? {
    guard data.count < 2048, let list = try? JSONDecoder().decode(Self.self, from: data),
      (list.status == .ready) == !list.names.isEmpty, exit == (list.status == .ready ? 0 : 1),
      list.names.count <= 16, !list.more || list.names.count == 16,
      Set(list.names).count == list.names.count,
      list.names.allSatisfy({ item in
        item.range(of: #"^[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,95}\z"#, options: .regularExpression) != nil
          && !["sk-", "ghp-", "github_pat_", "bearer"].contains(where: item.lowercased().hasPrefix)
          && !["..", "//", "cloud", ":/"].contains(where: item.lowercased().contains)
          && !item.hasSuffix("/")
      })
    else { return nil }
    return list
  }
}

/// A delayed response can change the suggestions, never the typed value.
/// A menu left open across a provider change or refresh loses its identity.
public struct ModelList: Sendable {
  public struct Request: Equatable, Sendable {
    public let source: ModelSource
    public let id = UUID()
  }

  public init() {}
  public private(set) var pending: Request?
  public private(set) var completed: Request?
  public private(set) var result: ModelChoices?

  public mutating func begin(_ source: ModelSource) -> Request {
    if source != completed?.source { self = Self() }
    let request = Request(source: source)
    pending = request
    return request
  }

  public mutating func finish(_ request: Request, _ choices: ModelChoices?) {
    guard request == pending else { return }
    pending = nil
    completed = request
    result = choices ?? ModelChoices(status: .unavailable, names: [], more: false)
  }

  public func selected(_ name: String, from request: Request, current: ModelSource?) -> String? {
    guard request == completed, current == request.source, result?.names.contains(name) == true
    else { return nil }
    return name
  }
}

public final class ModelLookup {
  private let process = Process()
  public init() {}

  public func run(
    python: URL, source: ModelSource, completion: @escaping @Sendable (ModelChoices?) -> Void
  ) throws {
    // Do not inherit provider credentials, proxy settings or a model ID.
    process.environment = PlannerInfo.environment(
      for: source.profile, source: ProcessInfo.processInfo.environment)
    process.executableURL = python
    process.arguments = ["-I", "-m", "aftertouch", "list-models"] + source.arguments
    process.standardInput = FileHandle.nullDevice
    process.standardError = FileHandle.nullDevice
    let output = Pipe()
    process.standardOutput = output
    process.terminationHandler = { child in
      let report = try? output.fileHandleForReading.read(upToCount: 2048)
      completion(report.flatMap { ModelChoices.parse($0, exit: child.terminationStatus) })
    }
    try process.run()
  }

  public func cancel() { if process.isRunning { process.terminate() } }
}
