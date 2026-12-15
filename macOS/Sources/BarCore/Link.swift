import Foundation

#if canImport(Darwin)
  import Darwin
#else
  import Glibc
#endif

/// IPC is private to the app and its child. Launch once per session. Native
/// stop and permission checks never wait for the writer queue.
public final class Link: @unchecked Sendable {
  public typealias Callback = ([String: Any]) -> Void
  private let process = Process()
  private let input = Pipe()
  private let output = Pipe()
  private let reader = DispatchQueue(label: "aftertouch.read", qos: .userInitiated)
  private let writer = DispatchQueue(label: "aftertouch.control", qos: .userInteractive)
  private let mediaWriter = DispatchQueue(label: "aftertouch.video", qos: .userInitiated)
  private let lock = NSLock()
  private let queueLimit = DispatchSemaphore(value: 40)
  private let folder: URL
  private let media: FileHandle
  private var count = 0
  private var ended = false
  public enum Failure: String, Sendable {
    case runtime, malformed, queue, request, media
    public var hint: String {
      switch self {
      case .media: return "Couldn’t send the window image. Check the window size and reconnect."
      case .queue: return "Too many requests were waiting. Check the window before reconnecting."
      case .request, .malformed, .runtime:
        return "Session ended. Check the window and the installed runtime."
      }
    }
  }
  /// Per-connection progress only. Never use timing or this value to authorize an edit.
  /// The reader can inspect this even while the desktop actor waits on the target app.
  public enum Opening: String, Sendable {
    case waiting, reading, screenshot, checking, encoding, queued, writing, written, refreshing

    public var hint: String {
      switch self {
      case .reading, .checking:
        return
          "Timed out checking the app. Wait for it to finish loading, then choose its window again."
      case .screenshot:
        return "The window image took too long. Keep the window visible and choose it again."
      case .encoding, .queued, .writing:
        return "Timed out preparing the window image. Try a smaller window and choose it again."
      case .waiting, .written, .refreshing:
        return
          "The window check timed out. Wait for the app to settle, then choose the window again."
      }
    }
  }

  private var opening = Opening.waiting

  public func noteOpening(_ step: Opening) {
    lock.lock()
    defer { lock.unlock() }
    // A second request can arrive just as the writer finishes its final byte.
    if !ended && opening != .refreshing { opening = step }
  }

  public func openingTimeout(_ event: [String: Any], connecting: Bool) -> Opening? {
    guard connecting, event["kind"] as? String == "scope_lost",
      let data = event["data"] as? [String: Any], data["failure"] as? String == "timeout"
    else { return nil }
    lock.lock()
    defer { lock.unlock() }
    return ended ? nil : opening
  }

  private var cause: Failure?
  public var failure: Failure? {
    lock.lock()
    defer { lock.unlock() }
    return cause
  }
  private let onError: () -> Void
  public typealias PictureReader = @Sendable ([String: Any]) throws -> Data?
  private let readPicture: PictureReader?
  private let onMessage: Callback
  private let interlock: Interlock
  public var mediaPath: String { folder.appendingPathComponent("window").path }

  public init(
    interlock: Interlock, readPicture: PictureReader? = nil, onMessage: @escaping Callback,
    onError: @escaping () -> Void
  )
    throws
  {
    self.interlock = interlock
    self.readPicture = readPicture
    self.onMessage = onMessage
    self.onError = onError
    let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    // Set a restrictive mode at creation, independent of the CLI, a
    // pre-existing shared directory or an unusually permissive umask.
    guard mkdir(url.path, 0o700) == 0 else { throw FlowError.unavailable }
    self.folder = url
    let path = url.appendingPathComponent("window").path
    guard mkfifo(path, 0o600) == 0 else {
      try? FileManager.default.removeItem(at: url)
      throw FlowError.unavailable
    }
    let fd = open(path, O_RDWR | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK)
    guard fd >= 0 else {
      try? FileManager.default.removeItem(at: url)
      throw FlowError.unavailable
    }
    media = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
  }

  deinit { try? FileManager.default.removeItem(at: folder) }

  public func run(
    python: URL, prefix: [String] = ["-I", "-m", "aftertouch", "serve"],
    profile: URL? = nil, setup: ModelSetup? = nil, key: String = ""
  ) throws {
    try RuntimeCommand.configure(
      process, python: python, arguments: prefix + ["--native-pipe", mediaPath], profile: profile,
      setup: setup, key: key)
    process.standardInput = input
    process.standardOutput = output
    try process.run()
    reader.async { [weak self] in self?.listen() }
  }

  private var closed: Bool {
    lock.lock()
    defer { lock.unlock() }
    return ended
  }

  private func listen() {
    var lines = Lines()
    do {
      while !closed {
        let data = output.fileHandleForReading.availableData
        guard !data.isEmpty else { break }
        for message in try lines.accept(data) {
          if closed { return }
          if let event = message["event"] as? String,
            let values = message["data"] as? [String: Any]
          {
            if event == "host.capture", let readPicture, let header = try readPicture(values) {
              frame(header: header, jpeg: Data(), labelsOnly: true)
              continue
            }
            if event == "host.epoch", let epoch = values["epoch"] as? Int,
              let blocked = values["blocked"] as? Bool
            {
              interlock.runtimeEpoch(epoch, blocked: blocked)
            } else if event == "motion", let active = values["active"] as? Bool,
              let epoch = values["epoch"] as? Int
            {
              interlock.setMotion(active, epoch: epoch)
            } else if event == "state", let phase = values["phase"] as? String {
              interlock.setWorking(phase == "working" || phase == "review")
              if phase == "paused" && !interlock.paused { interlock.invalidate() }
            }
          }
          onMessage(message)
        }
      }
    } catch { return fail(.malformed) }
    fail(.runtime)
  }

  public func send(_ action: [String: Any]) {
    guard !closed else { return }
    let fence = interlock.fence
    guard queueLimit.wait(timeout: .now()) == .success else {
      fail(.queue)
      return
    }
    writer.async { [weak self] in
      guard let self else { return }
      defer { self.queueLimit.signal() }
      if self.closed { return }
      self.count += 1
      do {
        let packet = try Lines.packet(id: self.count, fence: fence, action: action)
        try self.input.fileHandleForWriting.write(contentsOf: packet)
      } catch { self.fail(.request) }
    }
  }

  public func frame(header: Data, jpeg: Data, labelsOnly: Bool = false, initialImage: Bool = false)
  {
    if initialImage { noteOpening(.queued) }
    mediaWriter.async { [weak self] in
      guard let self, !self.closed else { return }
      do {
        if initialImage { self.noteOpening(.writing) }
        let data = try Lines.media(metadata: header, jpeg: jpeg, labelsOnly: labelsOnly)
        try data.withUnsafeBytes { bytes in
          guard let start = bytes.baseAddress else { throw FlowError.invalid }
          var offset = 0
          let fd = self.media.fileDescriptor
          let deadline = DispatchTime.now() + .seconds(1)
          while offset < bytes.count {
            guard !self.closed else { return }
            guard DispatchTime.now() < deadline else { throw FlowError.lost }
            var p = pollfd(fd: fd, events: Int16(POLLOUT), revents: 0)
            let ready = poll(&p, 1, 50)
            if ready == 0 || ready < 0 && errno == EINTR { continue }
            if ready < 0 { throw FlowError.lost }
            let n = write(fd, start.advanced(by: offset), bytes.count - offset)
            if n < 0 && (errno == EAGAIN || errno == EINTR) { continue }
            guard n > 0 else { throw FlowError.lost }
            offset += n
          }
        }
        if initialImage { self.noteOpening(.written) }
      } catch { self.fail(.media) }
    }
  }

  private func finish(_ failure: Failure? = nil) -> Bool {
    lock.lock()
    if ended {
      lock.unlock()
      return false
    }
    ended = true
    cause = failure
    lock.unlock()
    interlock.disconnect()
    let child = process
    writer.async { [input] in try? input.fileHandleForWriting.close() }
    mediaWriter.async { [media] in try? media.close() }
    DispatchQueue.global().asyncAfter(deadline: .now() + .seconds(3)) {
      if child.isRunning { child.terminate() }
    }
    try? FileManager.default.removeItem(at: folder)
    return true
  }

  private func fail(_ failure: Failure) { if finish(failure) { onError() } }

  public func disconnect() {
    interlock.disconnect()
    // EOF is also an unconditional disconnect. No waiting on a model.
    _ = finish()
  }
}
