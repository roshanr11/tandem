import AppKit
import PictureKit
import UniformTypeIdentifiers

/// Independent user interface. All edits flow from ordinary slider actions.
@MainActor final class Canvas: NSWindowController {
  private let photo: Photo
  private let renderer: PhotoRenderer
  private let original: NSImage
  private let compare = NSButton(checkboxWithTitle: "Show original", target: nil, action: nil)
  private let export = NSButton(title: "Export PNG…", target: nil, action: nil)
  private var rendering = false
  private var rendered: Grade? = Grade()
  private var comparing: Bool { compare.state == .on }
  private let imageView = NSImageView()
  private let message = NSTextField(labelWithString: "")
  private var grade = Grade()
  private var undoStack: [Grade] = []
  private var redoStack: [Grade] = []
  private var rows: [(NSSlider, NSTextField)] = []
  private let names = ["Saturation", "Exposure", "Warmth"]
  private let keys: [WritableKeyPath<Grade, Int>] = [\.saturation, \.exposure, \.warmth]
  private let amber = NSColor(srgbRed: 1, green: 0.78, blue: 0.54, alpha: 1)
  private let mint = NSColor(srgbRed: 0.55, green: 0.91, blue: 0.82, alpha: 1)

  init(_ picture: Photo, sample: Bool) throws {
    photo = picture
    renderer = PhotoRenderer(picture)
    original = NSImage(cgImage: try picture.render(Grade(), limit: 1920), size: .zero)
    let screen = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 750)
    let width = min(1080, screen.width - 32)
    let height = max(378, min(580, screen.height - 305))
    let frame = CGRect(
      x: (screen.midX - width / 2).rounded(), y: screen.maxY - height - 44,
      width: width, height: height)
    let window = NSWindow(
      contentRect: frame, styleMask: [.titled, .closable, .miniaturizable, .resizable],
      backing: .buffered, defer: false)
    super.init(window: window)
    window.title = sample ? "Point Reyes — Cove" : "\(picture.name) — Cove"
    window.isReleasedWhenClosed = false
    window.contentMinSize = NSSize(width: 730, height: 370)
    window.appearance = NSAppearance(named: .darkAqua)
    window.backgroundColor = NSColor(srgbRed: 0.087, green: 0.10, blue: 0.12, alpha: 1)
    let content = NSView()
    window.contentView = content
    imageView.imageScaling = .scaleProportionallyUpOrDown
    imageView.setAccessibilityLabel("Image preview")
    imageView.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
    imageView.setContentCompressionResistancePriority(.defaultLow, for: .vertical)
    let tools = NSView()
    tools.wantsLayer = true
    tools.layer?.backgroundColor =
      NSColor(srgbRed: 0.135, green: 0.15, blue: 0.18, alpha: 1).cgColor
    tools.layer?.cornerRadius = 18
    for view in [imageView, tools] {
      view.translatesAutoresizingMaskIntoConstraints = false
      content.addSubview(view)
    }
    let side = NSStackView()
    side.translatesAutoresizingMaskIntoConstraints = false
    side.orientation = .vertical
    side.alignment = .leading
    side.spacing = 9
    tools.addSubview(side)
    let title = label("Light & color", size: 19, weight: .semibold)
    side.addArrangedSubview(title)
    for (index, name) in names.enumerated() {
      let number = label("0", size: 15, weight: .medium)
      number.font = .monospacedDigitSystemFont(ofSize: 15, weight: .medium)
      number.textColor = amber
      let row = NSStackView(views: [label(name, size: 14, weight: .medium), NSView(), number])
      let limit: Double = index == 1 ? 3 : 50
      let slider = NSSlider(
        value: 0, minValue: -limit, maxValue: limit,
        target: self, action: #selector(change(_:)))
      slider.isContinuous = true
      slider.trackFillColor = amber
      slider.altIncrementValue = 1
      slider.setAccessibilityLabel(name)
      slider.setAccessibilityIdentifier("adjust-\(index)")
      slider.tag = index
      rows.append((slider, number))
      side.addArrangedSubview(row)
      side.setCustomSpacing(3, after: row)
      side.addArrangedSubview(slider)
      row.widthAnchor.constraint(equalTo: side.widthAnchor).isActive = true
      slider.widthAnchor.constraint(equalTo: side.widthAnchor).isActive = true
    }
    message.stringValue =
      sample ? "Practice image · original stays intact" : "Changes stay in memory"
    message.font = .systemFont(ofSize: 12)
    message.textColor = mint
    message.lineBreakMode = .byTruncatingTail
    message.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
    compare.target = self
    compare.action = #selector(compareOriginal)
    compare.toolTip = "Compare with the original. Uncheck to return to your edit."
    compare.setAccessibilityIdentifier("preview.original")
    side.addArrangedSubview(compare)
    side.addArrangedSubview(message)
    let undo = NSButton(title: "Undo", target: self, action: #selector(back))
    let reset = NSButton(title: "Reset", target: self, action: #selector(resetAll))
    export.target = self
    export.action = #selector(saveCopy)
    let buttons = NSStackView(views: [undo, reset, NSView(), export])
    buttons.spacing = 4
    side.addArrangedSubview(buttons)
    NSLayoutConstraint.activate([
      imageView.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 22),
      imageView.topAnchor.constraint(equalTo: content.topAnchor, constant: 20),
      imageView.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -20),
      imageView.trailingAnchor.constraint(equalTo: tools.leadingAnchor, constant: -20),
      tools.topAnchor.constraint(equalTo: content.topAnchor, constant: 18),
      tools.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -18),
      tools.widthAnchor.constraint(equalToConstant: 318),
      tools.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -18),
      side.centerYAnchor.constraint(equalTo: tools.centerYAnchor),
      side.leadingAnchor.constraint(equalTo: tools.leadingAnchor, constant: 22),
      side.trailingAnchor.constraint(equalTo: tools.trailingAnchor, constant: -22),
      buttons.widthAnchor.constraint(equalTo: side.widthAnchor),
      message.widthAnchor.constraint(lessThanOrEqualTo: side.widthAnchor),
    ])
    imageView.image = original
  }

  required init?(coder: NSCoder) { fatalError("Use an image") }

  private func label(_ text: String, size: CGFloat, weight: NSFont.Weight) -> NSTextField {
    let field = NSTextField(labelWithString: text)
    field.font = .systemFont(ofSize: size, weight: weight)
    return field
  }

  private func display(_ requested: Grade, remember: Bool) {
    defer {
      for (index, row) in rows.enumerated() {
        let value = grade[keyPath: keys[index]]
        row.0.integerValue = value
        row.1.stringValue = value > 0 ? "+\(value)" : String(value)
      }
    }
    guard requested != grade else { return }
    if remember {
      undoStack.append(grade)
      if undoStack.count > 256 { undoStack.removeFirst() }
      redoStack.removeAll()
    }
    grade = requested
    refreshPreview()
  }

  private func present(_ image: NSImage, grade ready: Grade) {
    rendered = ready
    imageView.image = image
    export.isEnabled = !comparing
    message.stringValue =
      comparing
      ? "Original · edits are still here"
      : ready == Grade() ? "Original colors" : "Edited · export to keep this version"
  }

  /// At most one render runs. Intermediate grades can disappear during a
  /// rapid drag, and an old result must never overwrite a newer preview.
  private func refreshPreview() {
    if comparing || grade == Grade() {
      present(original, grade: Grade())
      return
    }
    export.isEnabled = false
    message.stringValue = "Updating preview…"
    guard !rendering else { return }
    rendering = true
    let requested = grade
    Task { [weak self, renderer] in
      let result = await renderer.preview(requested)
      guard let self else { return }
      self.rendering = false
      guard !self.comparing, self.grade == requested else {
        self.refreshPreview()
        return
      }
      guard let result else {
        self.rendered = nil
        self.imageView.image = nil
        self.message.stringValue = "Preview unavailable. Adjust again or reset."
        return
      }
      self.present(NSImage(cgImage: result, size: .zero), grade: requested)
    }
  }

  @objc func compareOriginal() {
    for row in rows { row.0.isEnabled = !comparing }
    refreshPreview()
  }

  @objc private func change(_ slider: NSSlider) {
    var next = grade
    next[keyPath: keys[slider.tag]] = Int(slider.doubleValue.rounded())
    display(next, remember: true)
  }

  @objc func back() {
    guard let previous = undoStack.popLast() else { return }
    redoStack.append(grade)
    display(previous, remember: false)
  }

  @objc func forward() {
    guard let next = redoStack.popLast() else { return }
    undoStack.append(grade)
    display(next, remember: false)
  }

  @objc func resetAll() { display(Grade(), remember: true) }

  @objc func saveCopy() {
    guard let window, !comparing, rendered == grade, export.isEnabled else { return }
    let panel = NSSavePanel()
    panel.allowedContentTypes = [.png]
    panel.nameFieldStringValue = photo.name + " – edit.png"
    panel.title = "Export to a new PNG"
    panel.prompt = "Export"
    let pending = grade
    panel.beginSheetModal(for: window) { [weak self] response in
      guard let self, response == .OK, let url = panel.url else { return }
      do {
        try self.photo.export(pending, to: url)
        self.message.stringValue = "Exported a new PNG"
      } catch ImageProblem.existing {
        self.message.stringValue = "Choose a new name to avoid replacing a file."
      } catch {
        self.message.stringValue = "Export failed. Choose a writable folder."
      }
    }
  }
}

@main @MainActor final class Cove: NSObject, NSApplicationDelegate, NSWindowDelegate {
  private var windows: [Canvas] = []

  static func main() {
    let app = NSApplication.shared
    let delegate = Cove()
    app.setActivationPolicy(.regular)
    app.delegate = delegate
    withExtendedLifetime(delegate) { app.run() }
  }

  func applicationDidFinishLaunching(_ notification: Notification) {
    let bar = NSMenu()
    func menu(_ title: String) -> NSMenu {
      let section = NSMenu(title: title)
      let item = NSMenuItem()
      bar.addItem(item)
      bar.setSubmenu(section, for: item)
      return section
    }
    menu("Cove").addItem(
      withTitle: "Quit Cove", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    let file = menu("File")
    file.addItem(withTitle: "New Practice Image", action: #selector(sample), keyEquivalent: "n")
      .target = self
    file.addItem(withTitle: "Open Image…", action: #selector(openPhoto), keyEquivalent: "o")
      .target = self
    file.addItem(withTitle: "Export PNG…", action: #selector(Canvas.saveCopy), keyEquivalent: "s")
    file.addItem(.separator())
    file.addItem(
      withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
    let edit = menu("Edit")
    edit.addItem(withTitle: "Undo", action: #selector(Canvas.back), keyEquivalent: "z")
    edit.addItem(withTitle: "Redo", action: #selector(Canvas.forward), keyEquivalent: "Z")
    edit.addItem(withTitle: "Reset All", action: #selector(Canvas.resetAll), keyEquivalent: "")
    NSApp.mainMenu = bar
    NSApp.activate()
    sample()
  }

  private func load(_ url: URL, sample: Bool) {
    do {
      let controller = try Canvas(Photo(url: url), sample: sample)
      controller.window?.delegate = self
      windows.append(controller)
      controller.showWindow(nil)
    } catch {
      let alert = NSAlert()
      alert.messageText = "Couldn’t open that image"
      alert.informativeText =
        "Choose a single JPEG or PNG up to 24 megapixels and 8192 pixels per side."
      alert.runModal()
    }
  }

  @objc private func sample() {
    if let url = Bundle.main.url(forResource: "Point-Reyes", withExtension: "png") {
      load(url, sample: true)
    }
  }

  @objc private func openPhoto() {
    let panel = NSOpenPanel()
    panel.allowedContentTypes = [.png, .jpeg]
    panel.allowsMultipleSelection = false
    if panel.runModal() == .OK, let url = panel.url { load(url, sample: false) }
  }

  func windowWillClose(_ notification: Notification) {
    guard let closing = notification.object as? NSWindow else { return }
    windows.removeAll { $0.window === closing }
  }

  func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}
