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
  struct Comparison {
    let id: UUID
    let proposal: PictureProposal
    let image: NSImage
    let revision: UInt64
    let fence: Int
  }
  @Published private(set) var comparison: Comparison?
  @Published private(set) var showingPreview = false
  @Published private(set) var previewMessage: String?
  private var pending: Task<Void, Never>?
  private var candidate = UUID()
  #if DEBUG
    enum PreviewCheck: String {
      case idle, blocked, observation, scheduled, rendering, unavailable, superseded, displayed,
        discarded
    }
    private(set) var previewCheck = PreviewCheck.idle
    private(set) var previewTime: Duration?
    var beforeComparison: (() async -> Void)?
  #endif
  var displayed: NSImage { showingPreview ? comparison?.image ?? image : image }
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

  init(url: URL) async throws {
    // Reading and decoding, warming Core Image, the first render and the
    // digest all stay off the button's actor. Only NSImage needs AppKit.
    let worker = try await Task.detached(priority: .userInitiated) {
      PhotoRenderer(try Photo(url: url))
    }.value
    try Task.checkCancellation()
    guard let sample = await worker.checked(Grade()) else { throw ImageProblem.unreadable }
    try Task.checkCancellation()
    let source = NSImage(cgImage: sample.image, size: .zero)
    renderer = worker
    controls = PictureSurface(original: sample.fingerprint)
    originalHash = sample.fingerprint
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

  /// A local illustration of a proposed change. No call to move, apply,
  /// publish, or the session. The observed picture is always the real one.
  func prepareComparison(_ proposal: PictureProposal?, gate: Interlock) {
    discardComparison()
    guard let proposal else { return }
    let fence = gate.fence
    guard !closed, gate.active, !gate.isHeld, !gate.adjusting else {
      #if DEBUG
        previewCheck = .blocked
      #endif
      return
    }
    guard controls.canPreview(proposal, fence: fence) else {
      #if DEBUG
        previewCheck = .observation
      #endif
      return
    }
    #if DEBUG
      previewCheck = .scheduled
      previewTime = nil
      let started = ContinuousClock.now
      let beforeComparison = self.beforeComparison
    #endif
    var target = grade
    switch proposal.control {
    case .saturation: target.saturation = proposal.after
    case .exposure: target.exposure = proposal.after
    case .warmth: target.warmth = proposal.after
    }
    let version = revision
    let id = candidate
    let renderer = self.renderer
    pending = Task(priority: .userInitiated) { [weak self, target] in
      guard !Task.isCancelled else { return }
      let notice = Task { @MainActor [weak self] in
        try await Task.sleep(for: .milliseconds(300))
        guard !Task.isCancelled, let self, !self.closed, self.candidate == id,
          self.comparison == nil, gate.fence == fence, gate.active, !gate.isHeld,
          !gate.adjusting
        else { return }
        self.previewMessage = "Preparing preview…"
      }
      defer { notice.cancel() }
      #if DEBUG
        await beforeComparison?()
        guard !Task.isCancelled else { return }
        self?.previewCheck = .rendering
      #endif
      // A comparison is never an observation. Do not draw and hash a
      // second copy. A real edit still renders and fingerprints fresh pixels.
      let sample = await renderer.preview(target)
      guard !Task.isCancelled, let self, !self.closed, self.candidate == id else { return }
      #if DEBUG
        self.previewTime = started.duration(to: .now)
      #endif
      if self.previewMessage != nil { self.previewMessage = nil }
      guard self.revision == version, self.complete,
        gate.fence == fence, gate.active, !gate.isHeld, !gate.adjusting
      else {
        #if DEBUG
          self.previewCheck = .superseded
        #endif
        return
      }
      guard let sample else {
        #if DEBUG
          self.previewCheck = .unavailable
        #endif
        self.previewMessage = "Preview unavailable. No change made."
        return
      }
      #if DEBUG
        self.previewCheck = .displayed
      #endif
      self.comparison = Comparison(
        id: id, proposal: proposal,
        image: NSImage(cgImage: sample, size: .zero),
        revision: version, fence: fence)
    }
  }

  func discardComparison() {
    #if DEBUG
      if pending != nil { previewCheck = .discarded }
    #endif
    pending?.cancel()
    pending = nil
    candidate = UUID()
    if previewMessage != nil { previewMessage = nil }
    if showingPreview { showingPreview = false }
    if comparison != nil { comparison = nil }
  }

  func compare(_ sample: Comparison, gate: Interlock) {
    guard comparison?.id == sample.id else { return }
    guard !closed, gate.active, !gate.isHeld, !gate.adjusting, gate.fence == sample.fence,
      revision == sample.revision, complete
    else {
      discardComparison()
      return
    }
    showingPreview.toggle()
  }

  private func updatePreview() {
    discardComparison()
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
    discardComparison()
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
        Image(nsImage: lesson.displayed).resizable().aspectRatio(contentMode: .fit)
          .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
          .overlay(alignment: .topLeading) {
            if lesson.showingPreview, let sample = lesson.comparison {
              Text("Preview · \(sample.proposal.control.rawValue) \(sample.proposal.after)")
                .font(.callout.bold()).monospacedDigit()
                .foregroundStyle(Color.honey)
                .padding(.horizontal, 9).padding(.vertical, 5)
                .background(.black.opacity(0.85), in: Capsule())
                .padding(7).allowsHitTesting(false)
            }
          }
          .accessibilityLabel(
            lesson.showingPreview
              ? "Preview of Point Reyes. The original is unchanged."
              : "Point Reyes at sunset, a practice copy.")
        VStack(spacing: 0) {
          ForEach(PictureControl.allCases, id: \.self) { key in slider(key) }
        }.background(BarRegion { lesson.rows = $0 })
      }
      HStack(spacing: 8) {
        Image(systemName: "lock.shield").foregroundStyle(Color.sea)
        Text(
          lesson.showingPreview
            ? "Preview only. No edit applied."
            : (lesson.previewMessage ?? "Only this picture. Resets on disconnect.")
        )
        .foregroundStyle(.white.opacity(studio.contrast ? 1 : 0.8))
        .fixedSize(horizontal: false, vertical: true)
        Spacer(minLength: 0)
        if let sample = lesson.comparison {
          Button {
            studio.comparePicture(sample)
          } label: {
            Label(
              lesson.showingPreview ? "Show current" : "Preview",
              systemImage: lesson.showingPreview ? "eye.slash" : "eye")
          }
          .id(sample.id)
          .buttonStyle(ActionButton(tint: lesson.showingPreview ? .honey : .clear, compact: true))
          .fixedSize()
          .accessibilityIdentifier("picture.compare")
          .accessibilityLabel(
            lesson.showingPreview
              ? "Show current picture"
              : "Preview \(sample.proposal.control.rawValue) at \(sample.proposal.after)"
          )
          .help("Switch views without applying the suggestion.")
          .disabled(studio.draft.active || (studio.phase != .ready && studio.phase != .listening))
        }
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
