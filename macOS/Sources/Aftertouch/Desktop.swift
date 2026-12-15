import AppKit
import BarCore
import CoreGraphics
import Foundation
import ImageIO
import ScreenCaptureKit
import Shortcuts
import UniformTypeIdentifiers

struct Header: Encodable {
  let v = 1
  let seq: Int
  let window: String
  let ns: UInt64
  let fence: Int
  let focused: Bool
  let controls: [Field]
  let pointer: [Int]
  let state: String
  let receipt: InputReceipt?
  let coherent: Bool
  var teaching_labels: Bool? = nil
  var local_sliders: Bool? = nil
  var render_hash: String? = nil
}

struct Capture {
  let sequence: Int
  let window: String
  let fence: Int
  let after: Int

  init(_ data: [String: Any]) throws {
    guard let sequence = data["seq"] as? Int, let id = data["window"] as? String,
      let fence = data["fence"] as? Int, let after = data["after"] as? Int
    else { throw FlowError.invalid }
    self.sequence = sequence
    window = id
    self.fence = fence
    self.after = after
  }
}

/// Only the explicitly selected SCWindow is captured. The parent's own
/// application, annotations and other windows are outside the filter.
actor Desktop {
  private let selected: [String: Choice]
  private let inspect: [String: Inspection]
  private let gate: Interlock
  private var views: [Int: (String, Tree)] = [:]
  private var lastInput = 0
  private var receipts: [Int: InputReceipt] = [:]
  private var lastFrame = 0
  private var closed = false

  init(choices: [Choice], allowText: Bool, gate: Interlock) {
    let map = Dictionary(uniqueKeysWithValues: choices.map { ($0.id, $0) })
    selected = map
    inspect = map.mapValues { Inspection(choice: $0, allowText: allowText) }
    self.gate = gate
  }

  // Keep media work outside the desktop actor. The screenshot and the
  // second inspection are still both mandatory before publishing a frame.
  private static func encode(_ image: CGImage) throws -> Data {
    let encoded = NSMutableData()
    guard
      let destination = CGImageDestinationCreateWithData(
        encoded, UTType.jpeg.identifier as CFString, 1, nil)
    else { throw FlowError.unavailable }
    CGImageDestinationAddImage(
      destination, image,
      [
        kCGImageDestinationLossyCompressionQuality: 0.86
      ] as CFDictionary)
    guard CGImageDestinationFinalize(destination) else { throw FlowError.unavailable }
    return encoded as Data
  }

  func capture(_ request: Capture, link: Link) async throws {
    guard !closed, let choice = selected[request.window], !choice.builtIn,
      let inspector = inspect[request.window],
      request.sequence == lastFrame + 1, request.fence <= gate.fence,
      request.after <= lastInput
    else { throw FlowError.stale }
    lastFrame = request.sequence
    let receipt = receipts[request.after]
    guard request.after == 0 || receipt != nil else { throw FlowError.stale }
    if choice.labelsOnly {
      // A different contract on both sides of the wire. No SCContentFilter,
      // cursor lookup, image bytes, saved dispatch tree or receipt.
      guard selected.count == 1, request.after == 0, !gate.active else {
        throw FlowError.refused
      }
      let started = DispatchTime.now().uptimeNanoseconds
      let (before, after) = try Inspection.teachingPair(
        stillTeaching: { !closed && !gate.active && !gate.paused && gate.fence == request.fence },
        read: { try inspector.inspect() })
      guard CFEqual(before.window, after.window), before.document == after.document,
        !after.fields.contains(where: {
          $0.content != nil || $0.caret != nil || $0.selection != nil
        })
      else { throw FlowError.stale }
      let header = Header(
        seq: request.sequence, window: choice.id, ns: started, fence: request.fence,
        focused: before.focused && after.focused, controls: after.fields, pointer: [-1, -1],
        state: after.identity, receipt: nil,
        coherent: before.fields == after.fields && before.focused == after.focused,
        teaching_labels: true)
      link.frame(header: try JSONEncoder().encode(header), jpeg: Data(), labelsOnly: true)
      return
    }
    let began = ContinuousClock.now
    var retry = ObservationRetry(sequence: request.sequence)
    while true {
      do {
        try await screen(
          request, choice: choice, inspector: inspector, receipt: receipt, link: link)
        return
      } catch let failure as Inspection.ReadFailure {
        // Discard the whole failed sample, even if the screenshot was ready.
        // A new session can find TextEdit busy returning its window list.
        // The delay suspends this task, never the interlock or the main actor.
        guard canObserveAgain(failure, request),
          let wait = retry.delay(
            windowList: failure.attribute == "AXWindows", elapsed: began.duration(to: .now))
        else { throw failure }
        if wait > .zero { try await Task.sleep(for: wait) }
        try Task.checkCancellation()
        guard retry.mayStart(elapsed: began.duration(to: .now)),
          canObserveAgain(failure, request)
        else { throw failure }
      }
    }
  }

  private func canObserveAgain(_ failure: Inspection.ReadFailure, _ request: Capture) -> Bool {
    failure.mayRepeatObservation(
      after: request.after, submitted: lastInput,
      current: !closed && !gate.paused && !gate.isHeld && lastFrame == request.sequence
        && gate.fence == request.fence)
  }

  private func screen(
    _ request: Capture, choice: Choice, inspector: Inspection, receipt: InputReceipt?, link: Link
  ) async throws {
    guard let window = choice.window else { throw FlowError.refused }
    let initial = request.sequence == 1
    if initial { link.noteOpening(.reading) }
    // No observation allowance can cross into perform or an AX write.
    let check = receipt.flatMap {
      gate.firstTextObservation(
        $0, window: request.window, sequence: request.sequence, fence: request.fence)
    }
    let before = try inspector.inspect(during: check)
    let config = SCStreamConfiguration()
    config.width = Int(choice.bounds.width) * choice.scale
    config.height = Int(choice.bounds.height) * choice.scale
    config.showsCursor = false
    config.ignoreShadowsSingleWindow = true
    config.scalesToFit = true
    let filter = SCContentFilter(desktopIndependentWindow: window)
    if initial { link.noteOpening(.screenshot) }
    let start = DispatchTime.now().uptimeNanoseconds
    let image = try await SCScreenshotManager.captureImage(
      contentFilter: filter, configuration: config)
    let end = DispatchTime.now().uptimeNanoseconds
    guard !closed, image.width == config.width, image.height == config.height else {
      throw FlowError.stale
    }
    async let compression = Self.encode(image)
    if initial { link.noteOpening(.checking) }
    let after = try inspector.inspect(during: check)
    guard CFEqual(before.window, after.window), before.document == after.document else {
      throw FlowError.stale
    }
    let cursor =
      (CGEvent(source: nil)?.location).flatMap {
        choice.bounds.contains($0) ? $0 : nil
      } ?? CGPoint(x: -1, y: -1)
    let header = Header(
      seq: request.sequence, window: choice.id,
      ns: start + (end - start) / 2, fence: request.fence,
      focused: before.focused && after.focused,
      controls: after.fields, pointer: [Int(cursor.x), Int(cursor.y)], state: after.identity,
      receipt: receipt, coherent: before.fields == after.fields && before.focused == after.focused)
    if initial { link.noteOpening(.encoding) }
    let jpeg = try await compression
    guard !closed, lastFrame == request.sequence else { throw FlowError.stale }
    views = views.filter { $0.key + 10 > request.sequence }
    views[request.sequence] = (request.window, after)
    link.frame(header: try JSONEncoder().encode(header), jpeg: jpeg, initialImage: initial)
  }

  #if DEBUG
    func failureStage(_ window: String) -> Inspection.Preflight? { inspect[window]?.stage }
  #endif

  func perform(_ request: Submission, dock: DockSurface?) throws {
    guard !closed, selected[request.window]?.labelsOnly == false,
      selected[request.window]?.builtIn == false, request.serial == lastInput + 1,
      let inspector = inspect[request.window],
      let (id, tree) = views[request.frame], request.window == id
    else { throw FlowError.stale }
    let receipt: InputReceipt
    if let veto = gate.retireIfRevoked(request) {
      receipt = veto
    } else {
      do {
        receipt = try inspector.post(request, seen: tree, gate: gate, dock: dock)
      } catch FlowError.stale {
        guard let veto = gate.retireIfRevoked(request) else { throw FlowError.stale }
        receipt = veto
      }
    }
    lastInput = request.serial
    receipts = receipts.filter { $0.key + 2 >= request.serial }
    receipts[request.serial] = receipt
  }

  func stop() {
    closed = true
    views.removeAll()
    receipts.removeAll()
  }
}

@MainActor final class Priority {
  private var summonRegistration: OpaquePointer?
  private var stopRegistration: OpaquePointer?
  private var global: Any?
  private var local: Any?
  private var escape = EscapeSwitch()
  var switchKey: UInt16 = 100
  var scope: [Choice] = []
  var onStop: ((String, UInt64, CGPoint?) -> Void)?
  var onSummon: (() -> Void)?
  var onPoint: ((CGPoint, UInt64) -> Void)?
  var onSwitch: (() -> Void)?
  var occludes: ((CGPoint) -> Bool)?
  var isArmed: (() -> Bool)?

  func registerSummon() -> Bool {
    if summonRegistration != nil { return true }
    summonRegistration = ATRegisterSummon(Unmanaged.passUnretained(self).toOpaque()) { context in
      guard let context else { return }
      MainActor.assumeIsolated {
        Unmanaged<Priority>.fromOpaque(context).takeUnretainedValue().onSummon?()
      }
    }
    return summonRegistration != nil
  }

  func start(keysOnly: Bool = false, insideApp: Bool = false) throws {
    end()
    stopRegistration = ATRegisterStop(UInt32(switchKey), Unmanaged.passUnretained(self).toOpaque())
    {
      context in
      guard let context else { return }
      MainActor.assumeIsolated {
        Unmanaged<Priority>.fromOpaque(context).takeUnretainedValue().onSwitch?()
      }
    }
    guard stopRegistration != nil else { throw FlowError.refused }
    let mask: NSEvent.EventTypeMask =
      keysOnly
      ? [.keyDown]
      : [
        .keyDown, .leftMouseDown, .rightMouseDown, .otherMouseDown,
        .leftMouseDragged, .rightMouseDragged, .scrollWheel, .mouseMoved,
      ]
    if !insideApp {
      global = NSEvent.addGlobalMonitorForEvents(matching: mask) { [weak self] event in
        MainActor.assumeIsolated { _ = self?.receive(event, external: true) }
      }
    }
    local = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
      let handled = MainActor.assumeIsolated {
        self?.receive(event, external: false) ?? false
      }
      return handled ? nil : event
    }
    guard insideApp || global != nil, local != nil else {
      end()
      throw FlowError.unavailable
    }
  }

  private func receive(_ event: NSEvent, external: Bool) -> Bool {
    let ns = DispatchTime.now().uptimeNanoseconds
    if event.type == .keyDown {
      if event.keyCode == 53, escape.press(at: ns, repeated: event.isARepeat) {
        onStop?("escape", ns, nil)
        return true
      }
      guard external, isArmed?() == true,
        let front = NSWorkspace.shared.frontmostApplication?.processIdentifier,
        scope.contains(where: { $0.pid == front })
      else { return false }
      onStop?("takeover", ns, nil)
    } else if external, let p = event.cgEvent?.location,
      scope.contains(where: { $0.bounds.contains(p) }), occludes?(p) != true
    {
      if isArmed?() == true {
        onStop?("takeover", ns, p)
      } else if event.type == .leftMouseDown {
        onPoint?(p, ns)
      }
    }
    return false
  }

  func unregisterSummon() {
    ATUnregister(summonRegistration)
    summonRegistration = nil
  }

  func end() {
    ATUnregister(stopRegistration)
    stopRegistration = nil
    escape = EscapeSwitch()
    if let global { NSEvent.removeMonitor(global) }
    if let local { NSEvent.removeMonitor(local) }
    global = nil
    local = nil
  }
}
