import Foundation

/// One isolated in-app editor. The control pipe can read the three actual
/// values while SwiftUI is busy. AppKit, rendering, encoding and pipe IO
/// always stay outside this lock. Only the UI can request an edit.
public final class PictureSurface: @unchecked Sendable {
  public struct Reading: Sendable {
    public let started: UInt64
    public let values: [PictureControl: Int]
    public let receipt: InputReceipt?
    public let identity: String
    public let coherent: Bool
    public let digest: String
  }

  private let lock = NSLock()
  private let controls = PictureControls()
  private var digest: String
  private var rendered: UInt64 = 0
  private var opened = false
  private var closed = false
  private var independent = 0

  public init(original: String) { digest = original }

  private func locked<T>(_ body: () throws -> T) rethrows -> T {
    lock.lock()
    defer { lock.unlock() }
    return try body()
  }

  public func open() throws {
    try locked {
      guard !opened && !closed else { throw FlowError.stale }
      opened = true
    }
  }

  public func close() { locked { closed = true } }

  public var complete: Bool { locked { rendered == controls.revision } }
  public var revision: UInt64 { locked { controls.revision } }
  public var independentReads: Int { locked { independent } }
  public subscript(_ key: PictureControl) -> Int { locked { controls[key] } }

  @discardableResult public func move(_ key: PictureControl, to value: Int) -> Bool {
    locked { !closed && controls.move(key, to: value) }
  }

  /// Publish only the revision whose actual render finished. A late image
  /// can never certify the values of a newer edit.
  @discardableResult public func publish(_ hash: String, revision: UInt64) -> Bool {
    locked {
      guard !closed, revision == controls.revision else { return false }
      digest = hash
      rendered = revision
      return true
    }
  }

  public func canPreview(_ proposed: PictureProposal, fence: Int) -> Bool {
    locked {
      opened && !closed && rendered == controls.revision
        && controls.canPreview(proposed, fence: fence)
    }
  }

  public func apply(_ request: Submission, gate: Interlock, visible: Bool) throws -> Bool {
    try locked {
      guard opened && !closed else { throw FlowError.lost }
      return try controls.apply(
        request, gate: gate, visible: visible && rendered == controls.revision)
    }
  }

  /// No queue on the pipe reader. If an input is still on its way to
  /// the UI, leave the sequence untouched for the normal ordered path.
  public func read(
    window: String, sequence: Int, after: Int, fence: Int, immediate: Bool
  ) throws -> Reading? {
    if immediate {
      guard lock.try() else { return nil }
    } else {
      lock.lock()
    }
    defer { lock.unlock() }
    guard opened && !closed else { throw FlowError.lost }
    if immediate && after > (controls.receipt?.serial ?? 0) { return nil }
    let started = DispatchTime.now().uptimeNanoseconds
    let coherent = rendered == controls.revision
    let receipt = try controls.observe(
      window: window, sequence: sequence, after: after, fence: fence, rendered: coherent)
    let values = Dictionary(
      uniqueKeysWithValues: PictureControl.allCases.map { ($0, controls[$0]) })
    if immediate { independent += 1 }
    return Reading(
      started: started, values: values, receipt: receipt, identity: controls.identity,
      coherent: coherent, digest: digest)
  }
}
