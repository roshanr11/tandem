import AppKit
import BarCore
import SwiftUI

final class BarWindow: NSPanel {
  override var canBecomeKey: Bool { true }
  override var canBecomeMain: Bool { false }
}

struct Grab: NSViewRepresentable {
  final class Handle: NSView {
    override func mouseDown(with event: NSEvent) { window?.performDrag(with: event) }
    override func resetCursorRects() { addCursorRect(bounds, cursor: .openHand) }
  }
  func makeNSView(context: Context) -> Handle { Handle() }
  func updateNSView(_ nsView: Handle, context: Context) {}
}

@MainActor private final class Ink: NSView {
  var target = CGRect.zero
  var caption = ""
  var provisional = false
  var tintName = "mint"
  var large = false
  var strong = false
  override var isOpaque: Bool { false }

  override func draw(_ dirtyRect: NSRect) {
    // Drop the previous outline and label when reusing the transparent panel.
    NSColor.clear.setFill()
    dirtyRect.fill(using: .copy)
    let outline = NSBezierPath(
      roundedRect: target.insetBy(dx: -4, dy: -5), xRadius: 10, yRadius: 10)
    outline.lineWidth = strong ? 8 : 6
    NSColor.black.withAlphaComponent(0.78).setStroke()
    outline.stroke()
    let tint: NSColor
    switch provisional ? "pending" : tintName {
    case "pending": tint = NSColor(calibratedRed: 0.76, green: 0.80, blue: 0.83, alpha: 1)
    case "gold": tint = NSColor(calibratedRed: 1, green: 0.82, blue: 0.50, alpha: 1)
    case "rose": tint = NSColor(calibratedRed: 1, green: 0.69, blue: 0.75, alpha: 1)
    default: tint = NSColor(calibratedRed: 0.57, green: 0.92, blue: 0.84, alpha: 1)
    }
    tint.setStroke()
    outline.lineWidth = strong ? 4 : 3
    outline.stroke()

    let style = NSMutableParagraphStyle()
    style.lineBreakMode = .byTruncatingTail
    let label = NSAttributedString(
      string: caption,
      attributes: [
        .font: NSFont.systemFont(ofSize: large ? 18 : 14, weight: .semibold),
        .foregroundColor: NSColor.black, .paragraphStyle: style,
      ])
    let w = min(max(94, label.size().width + 26), bounds.width - 24)
    let h = label.size().height.rounded(.up) + 15
    let left = max(10, min(target.midX - w / 2, bounds.width - w - 10))
    let bottom =
      target.maxY + h + 16 > bounds.height ? max(8, target.minY - h - 15) : target.maxY + 15
    let box = CGRect(x: left, y: bottom, width: w, height: h)
    let pad = NSBezierPath(roundedRect: box, xRadius: 11, yRadius: 11)
    NSColor.black.setStroke()
    pad.lineWidth = 3
    pad.stroke()
    tint.setFill()
    pad.fill()
    label.draw(in: box.insetBy(dx: 12, dy: 7))
  }
}

@MainActor final class Panels: NSObject, NSWindowDelegate {
  let window: BarWindow
  private let studio: Studio
  private let host: NSHostingView<Bar>
  private let heightLimit: CGFloat?
  private var inkWindow: NSPanel?
  private var initialized = false
  private var markedControl: CGRect?
  private var dragging = false
  private var resizing = false

  init(_ studio: Studio, heightLimit: CGFloat? = nil) {
    self.studio = studio
    self.heightLimit = heightLimit
    let panel = BarWindow(
      contentRect: NSRect(x: 0, y: 0, width: 582, height: 200),
      styleMask: [.borderless, .nonactivatingPanel],
      backing: .buffered, defer: false)
    window = panel
    panel.isFloatingPanel = true
    panel.becomesKeyOnlyIfNeeded = true
    panel.hidesOnDeactivate = false
    panel.isReleasedWhenClosed = false
    panel.isOpaque = false
    panel.level = .floating
    panel.title = "Tandem"
    panel.setAccessibilityTitle("Tandem control bar")
    panel.isMovableByWindowBackground = true
    panel.hasShadow = true
    panel.backgroundColor = .clear
    panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
    panel.sharingType = .none
    if let screen = panel.screen ?? NSScreen.main {
      let work = screen.visibleFrame.insetBy(dx: 12, dy: 12)
      studio.panelHeight = min(work.height, heightLimit ?? work.height)
    }
    host = NSHostingView(rootView: Bar(studio: studio))
    super.init()
    // Preserve SwiftUI's ideal size when measuring the panel. With no
    // sizing options a hosting view in a borderless panel can report zero.
    // Only our placement code decides where to put the window.
    host.sizingOptions = [.intrinsicContentSize]
    panel.contentView = host
    panel.delegate = self

    studio.onResize = { [weak self] in self?.scheduleSize() }
    studio.summon = { [weak self] in self?.show(focus: true) }
    studio.onClear = { [weak self] in self?.clear() }
    studio.onCue = { [weak self] values in self?.draw(values) }
    studio.obscures = { [weak self] point in
      self?.window.frame.contains(Self.cocoa(point)) ?? false
    }
    studio.onAnnounce = { [weak self] announcement in
      guard let view = self?.host else { return }
      NSAccessibility.post(
        element: view, notification: .announcementRequested,
        userInfo: [
          .announcement: announcement, .priority: NSAccessibilityPriorityLevel.high.rawValue,
        ])
    }
  }

  static func cocoa(_ point: CGPoint) -> CGPoint {
    CGPoint(x: point.x, y: (NSScreen.screens.first?.frame.maxY ?? 0) - point.y)
  }

  private func scheduleSize() {
    guard !resizing else { return }
    resizing = true
    DispatchQueue.main.async { [weak self] in
      guard let self else { return }
      self.resizing = false
      self.resize()
    }
  }

  #if DEBUG
    private(set) var longestLayout = Duration.zero
    private(set) var layoutCount = 0
  #endif

  private func resize() {
    #if DEBUG
      layoutCount += 1
      let started = ContinuousClock.now
      defer { longestLayout = max(longestLayout, started.duration(to: .now)) }
    #endif
    let size = host.intrinsicContentSize
    guard size.width > 100, size.height > 40, let screen = window.screen ?? NSScreen.main else {
      return
    }
    let work = screen.visibleFrame.insetBy(dx: 12, dy: 12)
    var limit = min(work.height, heightLimit ?? work.height)
    var box = BarPlacement.fit(
      size: size, previous: initialized ? window.frame : nil, work: work, top: studio.dockTop)
    initialized = true
    // A direct text command need not produce a teaching marker. Prefer
    // a clear strip beside the document while the bar is still settling.
    var avoid = markedControl
    if studio.ready, studio.plainText,
      let choice = studio.sharingScope.first(where: { $0.id == studio.currentWindow })
    {
      let rect = choice.bounds
      let top = Self.cocoa(rect.origin)
      avoid = CGRect(x: top.x, y: top.y - rect.height, width: rect.width, height: rect.height)
    }
    if let avoid, let room = BarPlacement.clearHeight(beside: avoid, width: box.width, work: work) {
      limit = min(limit, room)
    }
    if studio.panelHeight != limit { studio.panelHeight = limit }
    if let mark = avoid, let next = BarPlacement.avoiding(mark, panel: box, work: work) {
      box = next
      if next.minY == work.minY || next.maxY == work.maxY {
        studio.dockTop = next.maxY == work.maxY
      }
    }
    if window.frame != box { window.setFrame(box, display: true) }
  }

  func windowDidChangeScreen(_ notification: Notification) { scheduleSize() }

  func windowWillMove(_ notification: Notification) { dragging = true }

  func windowDidMove(_ notification: Notification) {
    guard dragging, let screen = window.screen else { return }
    if NSEvent.pressedMouseButtons == 0 { dragging = false }
    let high = window.frame.midY > screen.visibleFrame.midY
    if studio.dockTop != high { studio.dockTop = high }
  }

  func show(focus: Bool) {
    resize()
    if focus {
      window.makeKeyAndOrderFront(nil)
      studio.requestTyping?()
    } else {
      window.orderFrontRegardless()
    }
    scheduleSize()
  }

  func moveToOtherEdge() {
    guard let screen = window.screen else { return }
    let bounds = screen.visibleFrame.insetBy(dx: 22, dy: 22)
    studio.dockTop = window.frame.midY <= bounds.midY
    let y = studio.dockTop ? bounds.maxY - window.frame.height : bounds.minY
    window.setFrameOrigin(CGPoint(x: window.frame.minX, y: y))
  }

  func clear() {
    if markedControl != nil { scheduleSize() }
    markedControl = nil
    inkWindow?.orderOut(nil)
    inkWindow = nil
    studio.markInk(nil)
  }

  private func draw(_ info: [String: Any]) {
    guard let numbers = info["rect"] as? [Int], numbers.count == 4,
      let caption = info["caption"] as? String
    else {
      clear()
      return
    }
    let top = Self.cocoa(CGPoint(x: numbers[0], y: numbers[1]))
    let rect = CGRect(
      x: top.x, y: top.y - CGFloat(numbers[3]), width: CGFloat(numbers[2]),
      height: CGFloat(numbers[3]))
    guard let screen = NSScreen.screens.first(where: { $0.frame.contains(rect) }) else {
      clear()
      return
    }
    let area = screen.frame
    let canvas: Ink
    let panel: NSPanel
    if let live = inkWindow, live.frame == area, let view = live.contentView as? Ink {
      canvas = view
      panel = live
    } else {
      clear()
      canvas = Ink(frame: CGRect(origin: .zero, size: area.size))
      canvas.setAccessibilityElement(false)
      panel = NSPanel(
        contentRect: area, styleMask: [.nonactivatingPanel, .borderless],
        backing: .buffered, defer: false)
      panel.contentView = canvas
      panel.level = NSWindow.Level(rawValue: NSWindow.Level.floating.rawValue - 1)
      panel.isOpaque = false
      panel.backgroundColor = .clear
      panel.ignoresMouseEvents = true
      panel.isReleasedWhenClosed = false
      panel.hasShadow = false
      panel.hidesOnDeactivate = false
      panel.sharingType = .none
      panel.collectionBehavior = [
        .canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle, .stationary,
      ]
      inkWindow = panel
    }
    canvas.target = rect.offsetBy(dx: -area.minX, dy: -area.minY)
    canvas.caption = caption
    canvas.strong = studio.contrast
    canvas.large = studio.large || (info["large"] as? Bool ?? false)
    canvas.tintName = info["tint"] as? String ?? "mint"
    canvas.provisional = info["provisional"] as? Bool ?? false
    canvas.needsDisplay = true
    panel.orderFrontRegardless()
    studio.markInk(panel.windowNumber)
    markedControl = rect.insetBy(dx: -12, dy: -12)
    // Include the guide's new dimensions before deciding whether to move.
    scheduleSize()
    let marker = CGRect(x: numbers[0], y: numbers[1], width: numbers[2], height: numbers[3])
    if let window = studio.sharingScope.first(where: { $0.id == studio.currentWindow }),
      let location = Feedback.marker(
        rect: marker, in: window.bounds, provisional: canvas.provisional)
    {
      studio.announce(location)
    }
  }
}

@MainActor final class Delegate: NSObject, NSApplicationDelegate {
  private let studio = Studio()
  private var panels: Panels?
  private var item: NSStatusItem?

  func applicationDidFinishLaunching(_ notification: Notification) {
    signal(SIGPIPE, SIG_IGN)
    NSApp.setActivationPolicy(.accessory)
    let panels = Panels(studio)
    self.panels = panels
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    self.item = item
    let mark = NSImage(size: NSSize(width: 20, height: 18), flipped: true) { _ in
      let strokes = NSBezierPath()
      for p in [CGPoint(x: 3, y: 15), CGPoint(x: 8.5, y: 10), CGPoint(x: 14, y: 12)] {
        strokes.move(to: p)
        strokes.line(to: CGPoint(x: p.x + 2.5, y: p.y - 7.5))
      }
      strokes.lineCapStyle = .round
      strokes.lineWidth = 3
      NSColor.black.setStroke()
      strokes.stroke()
      return true
    }
    mark.isTemplate = true
    item.button?.image = mark
    item.button?.toolTip = "Tandem"
    item.button?.setAccessibilityLabel("Tandem controls")
    let menu = NSMenu(title: "Tandem")
    for (name, action, key) in [
      ("Show Tandem", #selector(summon), "l"),
      ("Move to other edge", #selector(move), ""),
      ("Stop", #selector(pause), "."),
      ("Disconnect", #selector(leave), ""),
      ("Quit Tandem", #selector(quit), "q"),
    ] {
      let row = menu.addItem(withTitle: name, action: action, keyEquivalent: key)
      row.target = self
    }
    item.menu = menu
    let main = NSMenu()
    let app = NSMenuItem()
    main.addItem(app)
    main.setSubmenu((menu.copy() as! NSMenu), for: app)
    let edit = NSMenuItem()
    main.addItem(edit)
    let editing = NSMenu(title: "Edit")
    for (name, action, key) in [
      ("Cut", "cut:", "x"), ("Copy", "copy:", "c"),
      ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a"),
    ] {
      editing.addItem(withTitle: name, action: Selector(action), keyEquivalent: key)
    }
    main.setSubmenu(editing, for: edit)
    NSApp.mainMenu = main
    NSWorkspace.shared.notificationCenter.addObserver(
      self, selector: #selector(leave),
      name: NSWorkspace.willSleepNotification, object: nil)
    NSWorkspace.shared.notificationCenter.addObserver(
      self, selector: #selector(leave),
      name: NSWorkspace.sessionDidResignActiveNotification, object: nil)
    studio.setSummonKey(studio.useSummonKey)
    panels.show(focus: false)
  }

  func applicationDidBecomeActive(_ notification: Notification) { studio.checkAccess() }
  func applicationWillTerminate(_ notification: Notification) { studio.quit() }
  @objc private func summon() { panels?.show(focus: true) }
  @objc private func move() { panels?.moveToOtherEdge() }
  @objc private func pause() { studio.stop() }
  @objc private func leave() { studio.disconnect() }
  @objc private func quit() { NSApp.terminate(nil) }
}

@main struct Tandem {
  @MainActor static func main() {
    let app = NSApplication.shared
    let delegate = Delegate()
    app.delegate = delegate
    withExtendedLifetime(delegate) { app.run() }
  }
}
