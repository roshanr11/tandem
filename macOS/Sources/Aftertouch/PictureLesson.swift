import AppKit
import BarCore
import PictureKit
import SwiftUI

/// An editor inside Tandem, with no desktop APIs. The same Python session
/// receives the three rows over the native bridge. It never receives a
/// picture, a pointer, a path, or the ability to act outside these rows.
@MainActor final class PictureLesson: ObservableObject {
  private let controls: PictureSurface
  private let renderer: PhotoRenderer
  private let original: NSImage
  private let originalHash: String
  private var drawing = false
  private var closed = false
  weak var rows: NSView?
  var onError: (() -> Void)?
  @Published private(set) var grade = Grade()
  @Published private(set) var image: NSImage
  @Published private(set) var highlighted: PictureControl?
  @Published private(set) var gold = false
  @Published private(set) var large = false

  var complete: Bool { controls.complete }
  var independentReads: Int { controls.independentReads }
  func open() throws { try controls.open() }
  var revision: UInt64 { controls.revision }
  var selection: Choice {
    // The app-local surface is only the slider stack, in points.
    Choice(
      window: nil, front: nil, number: 0, pid: getpid(),
      app: "Tandem", title: "Point Reyes", bundle: "org.tandem.picture",
      display: 0, scale: 1,
      bounds: CGRect(
        x: 0, y: 0, width: PictureControl.width,
        height: PictureControl.row * PictureControl.allCases.count))
  }

  init(url: URL) throws {
    let photo = try Photo(url: url)
    renderer = PhotoRenderer(photo)
    let frame = try photo.render(Grade())
    let digest = try PhotoRenderer.fingerprint(frame)
    let source = NSImage(cgImage: frame, size: .zero)
    controls = PictureSurface(original: digest)
    originalHash = digest
    original = source
    image = source
  }

  func value(_ key: PictureControl) -> Int { controls[key] }

  func mark(_ values: [String: Any]?) {
    let rect = values?["rect"] as? [Int]
    highlighted = PictureControl.allCases.first { $0.rect == rect }
    gold = values?["tint"] as? String == "gold"
    large = values?["large"] as? Bool ?? false
  }

  func move(_ key: PictureControl, to value: Int) {
    guard !closed, controls.move(key, to: value) else { return }
    updatePreview()
  }

  func reset() {
    guard !closed else { return }
    let before = revision
    for key in PictureControl.allCases { controls.move(key, to: 0) }
    if revision != before { updatePreview() }
  }

  private func updatePreview() {
    grade = Grade(
      saturation: controls[.saturation], exposure: controls[.exposure],
      warmth: controls[.warmth])
    if grade == Grade() {
      image = original
      controls.publish(originalHash, revision: revision)
      return
    }
    guard !drawing else { return }
    drawing = true
    Task { [weak self] in
      guard let self else { return }
      defer { self.drawing = false }
      while !closed && !complete {
        let target = revision
        let preview = await renderer.checked(grade)
        guard !closed else { return }
        if target != revision { continue }
        guard let preview else {
          onError?()
          return
        }
        image = NSImage(cgImage: preview.image, size: .zero)
        controls.publish(preview.fingerprint, revision: target)
      }
    }
  }

  func reader(gate: Interlock) -> BarCore.Link.PictureReader {
    let surface = controls
    return { data in
      try Self.header(Capture(data), surface: surface, gate: gate, immediate: true)
    }
  }

  func snapshot(_ request: Capture, gate: Interlock) throws -> Data {
    guard let header = try Self.header(request, surface: controls, gate: gate, immediate: false)
    else { throw FlowError.stale }
    return header
  }

  private nonisolated static func header(
    _ request: Capture, surface: PictureSurface, gate: Interlock, immediate: Bool
  ) throws -> Data? {
    guard request.fence <= gate.fence else { throw FlowError.stale }
    guard
      let reading = try surface.read(
        window: request.window, sequence: request.sequence,
        after: request.after, fence: request.fence, immediate: immediate)
    else { return nil }
    let fields = try PictureControl.allCases.map { key -> Field in
      guard let value = reading.values[key] else { throw FlowError.invalid }
      return Field(
        name: key.rawValue, role: "slider", ref: key.id, rect: key.rect,
        focused: false, enabled: true, value: Double(value), low: -Double(key.limit),
        high: Double(key.limit), step: 1)
    }
    let header = Header(
      seq: request.sequence, window: request.window, ns: reading.started,
      fence: request.fence, focused: true, controls: fields, pointer: [-1, -1],
      state: reading.identity, receipt: reading.receipt, coherent: reading.coherent,
      local_sliders: true, render_hash: reading.digest)
    return try JSONEncoder().encode(header)
  }

  func perform(_ request: Submission, gate: Interlock) throws {
    guard !closed else { throw FlowError.lost }
    // Keep all mutations in view. A settings change or a scrolled-away
    // target cannot edit the picture until the person can see it again.
    var visible = false
    if let rows, let window = rows.window, window.isVisible, !window.isMiniaturized,
      !rows.isHiddenOrHasHiddenAncestor, window.attachedSheet == nil,
      let key = PictureControl.allCases.first(where: { $0.id == request.ref })
    {
      let y = CGFloat(key.rect[1])
      let height = CGFloat(PictureControl.row)
      let row = CGRect(
        x: 0, y: rows.isFlipped ? y : rows.bounds.height - y - height,
        width: rows.bounds.width, height: height
      ).insetBy(dx: 2, dy: 2)
      visible = !row.isEmpty && rows.visibleRect.contains(row)
    }
    if try controls.apply(request, gate: gate, visible: visible) {
      updatePreview()
    }
  }

  func close() {
    controls.close()
    closed = true
    onError = nil
    rows = nil
  }
}

struct PictureCard: View {
  @ObservedObject var studio: Studio
  @ObservedObject var lesson: PictureLesson

  private func slider(_ key: PictureControl) -> some View {
    let selected = lesson.highlighted == key
    let accent: Color = lesson.gold ? .honey : .sea
    let value = lesson.value(key)
    return VStack(spacing: 2) {
      HStack {
        if selected { Image(systemName: "arrow.right").foregroundStyle(accent) }
        Text(key.rawValue).fontWeight(.medium)
        Spacer()
        Text(value > 0 ? "+\(value)" : String(value))
          .monospacedDigit().foregroundStyle(selected ? accent : .white)
          .accessibilityIdentifier(key.id + ".number")
      }
      .accessibilityHidden(true)
      Slider(
        value: Binding(
          get: { Double(lesson.value(key)) },
          set: { value in
            studio.touchPicture()
            lesson.move(key, to: Int(value.rounded()))
          }),
        in: -Double(key.limit)...Double(key.limit), step: 1,
        onEditingChanged: { active in if active { studio.touchPicture() } }
      )
      .accessibilityLabel(key.rawValue)
      .accessibilityValue(String(value))
      .accessibilityIdentifier(key.id)
      .accessibilityHint(selected ? "Highlighted by Tandem." : "Adjust the practice picture.")
      .tint(selected ? accent : .white.opacity(0.68))
    }
    .padding(.horizontal, 9)
    .frame(width: CGFloat(PictureControl.width), height: CGFloat(PictureControl.row))
    .background(
      selected ? accent.opacity(0.09) : Color.clear, in: RoundedRectangle(cornerRadius: 9)
    )
    .overlay(
      RoundedRectangle(cornerRadius: 9).strokeBorder(
        selected ? accent : Color.clear,
        lineWidth: lesson.large || studio.contrast ? 3 : 2
      ).allowsHitTesting(false))
  }

  var body: some View {
    VStack(spacing: 6) {
      HStack(spacing: 14) {
        Image(nsImage: lesson.image).resizable().aspectRatio(contentMode: .fit)
          .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
          .accessibilityLabel("Point Reyes at sunset, a practice copy.")
        VStack(spacing: 0) {
          ForEach(PictureControl.allCases, id: \.self) { key in slider(key) }
        }.background(BarRegion { lesson.rows = $0 })
      }
      HStack(spacing: 8) {
        Image(systemName: "lock.shield").foregroundStyle(Color.sea)
        Text("Only this picture. Resets on disconnect.")
          .foregroundStyle(.white.opacity(studio.contrast ? 1 : 0.8))
          .fixedSize(horizontal: false, vertical: true)
        Spacer(minLength: 0)
        Button("Reset") {
          studio.touchPicture()
          lesson.reset()
        }
        .buttonStyle(ActionButton(compact: true))
        .accessibilityIdentifier("picture.reset")
        .accessibilityHint("Return the practice picture to its original colors.")
        .disabled(lesson.grade == Grade())
      }
    }
  }
}
