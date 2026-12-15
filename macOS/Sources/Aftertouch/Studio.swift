import AVFoundation
import AppKit
import ApplicationServices
import BarCore
import CoreGraphics
import Foundation
import SwiftUI

struct ReviewCard {
  let nonce: String
  let verb: String
  let destination: String
  let payload: String
}

struct Destination {
  let name: String
  let location: String
  let remote: Bool
}

/// The selected document may stay in front while we work. Allow idle
/// system sleep. A disconnected lookup and a live session have separate
/// lifetimes. Neither activity grants access or can hold an input ticket.
private final class SessionActivity {
  private let token = ProcessInfo.processInfo.beginActivity(
    options: .userInitiatedAllowingIdleSystemSleep,
    reason: "Keep window selection, live guidance and interruption controls responsive")
  deinit { ProcessInfo.processInfo.endActivity(token) }
}

/// All printed content and the correction buffer stay in this in-memory model.
/// Preferences include presentation settings only.
@MainActor final class Studio: ObservableObject {
  private var activity: SessionActivity?
  @Published var phase: Phase = .disconnected {
    didSet {
      if phase == .disconnected || phase == .paused || link == nil {
        activity = nil
      } else if activity == nil {
        activity = SessionActivity()
      }
    }
  }
  @Published var detail = "Nothing is shared until you connect."
  @Published var choices: [Choice] = []
  @Published var selected = "" {
    didSet {
      guard selected != oldValue else { return }
      // Revoke old choices synchronously. A later view refresh must never
      // clear a new choice or carry edits over to a different window.
      plainText = false
      sliders = false
      secondary = ""
    }
  }
  @Published var secondary = "" {
    didSet {
      guard secondary != oldValue else { return }
      sliders = false
      plainText = false
    }
  }
  @Published var sliders = false
  @Published var plainText = false
  @Published var handsFree = false
  @Published var headsetFeedback = false
  @Published var profile = "offline" {
    didSet {
      if profile != oldValue {
        cancelFront()
        cancelModelCheck()
        clearModels()
        setup = ModelSetup()
        if profile == "chat-private" { setup.format = "schema" }
        if target?.labelsOnly == true {
          choices = []
          selected = ""
        }
        providerKey = ""
      }
    }
  }
  @Published var setup = ModelSetup() {
    didSet {
      if setup != oldValue { cancelModelCheck() }
      if setup.endpoint != oldValue.endpoint {
        clearModels()
        providerKey = ""
      }
    }
  }
  @Published var providerKey = "" {
    didSet { if providerKey != oldValue { cancelModelCheck() } }
  }
  @Published private(set) var checkingModel = false
  @Published private(set) var sampleResult: String?
  private var modelCheck: ModelCheck?
  @Published private(set) var models = ModelList()
  private var modelLookup: ModelLookup?
  private var sampleToken = UUID()
  @Published private(set) var modelID = ""
  @Published private(set) var sharesImages = false
  @Published var budget = 40
  @Published var minutes = 15
  @Published var remaining = 40
  @Published var seconds = 0
  @Published var pace: Double = 0.26
  @Published var connecting = false
  @Published var openingExample = false
  @Published private(set) var loadingPicture = false
  private var preparation: Task<Void, Never>?
  @Published var consent: String?
  @Published var destination = Destination(
    name: "Local commands", location: "On this Mac", remote: false)
  @Published var microphone = false
  @Published var level: Float = 0
  @Published var enablingVoice = false
  @Published var voiceNotice: String?
  @Published private(set) var spokenQuestion: SpokenQuestion?
  private var questionTimer: Task<Void, Never>?
  @Published private(set) var practice: VoiceCheck?
  @Published private(set) var lesson: PictureLesson?
  @Published private(set) var readiness: VoiceReadiness?
  @Published private(set) var practiceSeconds = 0
  @Published var showingOptions = false {
    didSet {
      if !showingOptions {
        cancelModelCheck()
        clearModels()
      }
      if showingOptions {
        cancelFront()
        discardQuestion()
      }
      if showingOptions && loadingPicture { cancelPicture() }
      if showingOptions && lesson != nil && gate.active { stop() }
    }
  }
  @Published var expanded = true
  @Published var dockTop = false
  @Published private(set) var unconfirmed: Inspection.WriteFailure.Operation?
  @Published var review: ReviewCard?
  @Published var guide: GuideStep? {
    didSet {
      if guide != nil { discardQuestion() }
      if oldValue?.picture != guide?.picture || oldValue?.token != guide?.token {
        lesson?.prepareComparison(guide?.picture, gate: gate)
      }
    }
  }
  @Published var guideDraft = false
  private var replying = false
  var answerMode: Bool { guide?.question == true || (replying && draft.active) }
  @Published var readAccess = AXIsProcessTrusted()
  @Published var screenAccess = CGPreflightScreenCaptureAccess()
  @Published var teaching = true
  @Published private(set) var draft = Composition()
  @Published var transcript = ""
  @Published var currentWindow = ""
  @Published private(set) var correction: SampleOffer? {
    didSet {
      if oldValue != nil && oldValue != correction { lesson?.discardComparison() }
    }
  }
  @Published var adjusting = false
  @Published var availableControl = false
  @Published var held = false
  @Published var activeScope = ""
  @Published var remoteActive = false
  @Published var microphoneMode = "name"
  @AppStorage("contrast") var contrast = false
  @AppStorage("large") var large = false
  @AppStorage("reduceMotion") var reduceMotion = false
  @AppStorage("switchKey") var keyCode = 100
  @AppStorage("useSummonKey") var useSummonKey = true
  @AppStorage("showRest") var showRest = false
  // Set by the panel for its current display. Only the middle scrolls.
  @Published var panelHeight: CGFloat?
  weak var viewport: NSView?
  weak var restMarker: NSView?
  #if DEBUG
    weak var stopMarker: NSView?
    weak var frontMarker: NSView?
    var reportingLookup: Bool { frontActivity != nil }
  #endif
  @Published private(set) var summonRegistered = false
  private let priority = Priority()
  private let speech = Voice()
  #if DEBUG
    // Optional test veto. The test can prevent a request, never supply access.
    var beforeMicrophoneRequest: (() throws -> Void)?
  #endif
  private var voiceWindow = VoiceWindow()
  private var voiceToken = UUID()
  private var practiceTimer: Timer?
  private var frontActivity: SessionActivity?
  @Published private var frontTask: Task<Void, Never>? {
    didSet { if frontTask == nil { frontActivity = nil } }
  }
  var pickingFront: Bool { frontTask != nil }
  private var choiceToken = UUID() {
    willSet {
      guard let task = frontTask else { return }
      task.cancel()
      frontTask = nil
    }
  }
  private var gate = Interlock()
  private(set) var openingTimeout: BarCore.Link.Opening?
  #if DEBUG
    // Test instrumentation deliberately has no access to the message body,
    // frame, URL, text, token, control names or any value in the document.
    enum Boundary {
      case idle, queued, completed, malformed
      case capture(FlowError?)
      case input(FlowError?)
      case readFailure(String, Int32)
      case writeFailure(String, Int32)
    }
    private(set) var boundary: Boundary = .idle
    private(set) var stage: Inspection.Preflight?
    private(set) var serial = 0
    private(set) var slackMS: (Int64, Int64) = (0, 0)
    private(set) var leastSlackMS: Int64?
    enum Handshake: String {
      case setup, launch, ready, welcome, bind, capture, observed, timedOut, scopeLost, refused,
        hostClosed, held, noFrame, observationPaused, optionRetired, optionChanged,
        optionFence, controlChanged, controlMoved, focusLost, controlUnmatched, slowPreflight,
        missingFence, changedControl, expiredTask, movedWindow
    }
    private(set) var progress = Handshake.setup
    private(set) var frameCount = 0
    private(set) var slowestMS = 0
    enum ScopeDiagnostic: String { case none, timeout, unverified }
    private(set) var scopeDiagnostic: ScopeDiagnostic = .none
    private(set) var observations = 0
    private(set) var lateObservations = 0
    private(set) var longestDelivery = Duration.zero
    private(set) var longestHandler = Duration.zero
    var viewportMeasurements = 0
    var trackUpdates = 0
    var reportingActivity: Bool { activity != nil }
    private(set) var slowestAgeMS = 0
    private(set) var verifiedPosts = 0
    private(set) var lateRenderChecks = 0
    enum TextCheck: String { case none, target, preflight, submit, verify, expiry, other }
    private(set) var textCheck: TextCheck = .none
    private(set) var expiredBeforeCall = 0
    enum BrakeDiagnostic: String { case none, uncertain, host, takeover, other }
    private(set) var brakeDiagnostic: BrakeDiagnostic = .none
    enum Checkpoint: String {
      case none, choice, interrupted, authority, expired, revision, ticket, observation, binding,
        permission, execution, other
    }
    private(set) var stoppedAt: Checkpoint = .none
    enum TopicCheck: String {
      case none, choice, intervention, revision, timeout, scene, selection, other
    }
    private(set) var topicCheck: TopicCheck = .none
    private(set) var retirement: TopicCheck = .none
    private(set) var transport: BarCore.Link.Failure?
    var armed: Bool { gate.active }
    var cueWindow: UInt32? { gate.inkWindow }
  #endif
  private var link: BarCore.Link?
  private var desktop: Desktop?
  private var lastSubmission: Task<Void, Never>?
  private var accepted: [Choice] = []
  private var interval = Revision()
  private var sealed: String?
  private var pendingLeave: String?
  private var pendingCue: String?
  private var token = UUID()
  private var timer: Timer?
  private var expiry: UInt64 = 0
  private var selectedGrant: Authority = []
  var onResize: (() -> Void)?
  var summon: (() -> Void)?
  var onCue: (([String: Any]) -> Void)?
  var obscures: ((CGPoint) -> Bool)?
  var requestTyping: (() -> Void)?
  var onClear: (() -> Void)?
  var onAnnounce: ((String) -> Void)?

  func announce(_ notice: String?) {
    guard let notice,
      Feedback.allowed(mic: microphone || enablingVoice, headphones: headsetFeedback)
    else { return }
    onAnnounce?(notice)
  }

  var ready: Bool { phase != .disconnected && !connecting }
  var target: Choice? { choices.first { $0.id == selected } }
  var canTeachFromLabels: Bool {
    plannerInfo.remote == false && !ModelCheck.includesImage(for: profile, setup: setup)
  }
  var canStart: Bool {
    guard phase == .disconnected && !connecting && !openingExample && !checkingModel,
      practice == nil && link == nil, let target, setupProblem == nil
    else { return false }
    if target.builtIn {
      return lesson != nil && canTeachFromLabels && !plainText && sliders
        && secondary.isEmpty && choices.count == 1
    }
    guard readAccess, lesson == nil else { return false }
    if target.labelsOnly {
      return canTeachFromLabels && !plainText && !sliders && secondary.isEmpty && choices.count == 1
    }
    return screenAccess
  }
  var timeLeft: String { String(format: "%d:%02d", seconds / 60, seconds % 60) }
  var plannerInfo: PlannerInfo { PlannerInfo(profile) }
  /// Keep the familiar name only when the child confirms the built-in adapter.
  /// A remote session always displays the actual destination address.
  var activePlannerName: String {
    if remoteActive || destination.remote { return destination.location }
    if profile == "offline", destination.name == "rules", destination.location == "on device" {
      return plannerInfo.name
    }
    return destination.name
  }
  var sharingScope: [Choice] { accepted }
  var setupProblem: String? {
    if let message = setup.problem(for: profile, key: providerKey) { return message }
    if let name = PlannerInfo.keyName(profile), providerKey.isEmpty,
      ProcessInfo.processInfo.environment[name]?.isEmpty != false
    {
      return "Enter a one-session key in Model settings or choose Local commands."
    }
    return nil
  }
  var providers: [String] {
    var names = ["offline"]
    if let dir = Bundle.main.resourceURL?.appendingPathComponent("Profiles"),
      let items = try? FileManager.default.contentsOfDirectory(
        at: dir, includingPropertiesForKeys: nil)
    {
      for file in items.sorted(by: { $0.path < $1.path }) where file.pathExtension == "toml" {
        let name = file.deletingPathExtension().lastPathComponent
        if !["offline", "simulation", "dexter"].contains(name) { names.append(name) }
      }
    }
    return names
  }

  private let runtime: String?

  init(runtime: String? = Bundle.main.object(forInfoDictionaryKey: "TandemRuntime") as? String) {
    self.runtime = runtime
    priority.onSummon = { [weak self] in self?.summon?() }
    priority.isArmed = { [weak self] in self?.gate.active ?? false }
    priority.occludes = { [weak self] point in self?.obscures?(point) ?? false }
    priority.onSwitch = { [weak self] in self?.stop() }
    priority.onStop = { [weak self] reason, ns, point in
      self?.intervene(reason, ns: ns, point: point)
    }
    priority.onPoint = { [weak self] point, ns in
      guard let self, !self.gate.paused,
        self.accepted.contains(where: {
          !$0.builtIn && !$0.labelsOnly && $0.id == self.currentWindow && $0.bounds.contains(point)
        })
      else { return }
      self.link?.send([
        "type": "physical", "event": "button", "ns": ns,
        "point": [Int(point.x), Int(point.y)], "selected": true,
      ])
    }
    speech.onText = { [weak self] in self?.heard($0) }
    speech.onSignal = { [weak self] ns, volume, first in
      guard let self, self.microphone else { return }
      self.level = volume
      if self.practice != nil || self.spokenQuestion != nil { return }
      if first {
        if self.guide?.token.isEmpty == false { self.guide = nil }
        self.link?.send(["type": "onset", "ns": ns])
      }
    }
    speech.onOverlap = { [weak self] ns in
      guard let self else { return }
      if self.practice != nil {
        self.practice?.overlap()
        self.detail = "Two phrases overlapped. Wait for quiet and try again."
        return
      }
      let oneQuestion = self.spokenQuestion != nil
      self.intervene("pause", ns: ns)
      self.detail =
        oneQuestion
        ? "Speech overlapped. Mic off. Choose Resume to try again."
        : "Speech overlapped. Wait for quiet, then say “Tandem, resume now”."
      self.announce("Overlapping speech. Session paused.")
    }
    speech.onEmpty = { [weak self] decision in
      guard let self, self.microphone else { return }
      if self.spokenQuestion != nil {
        self.discardQuestion()
        self.voiceNotice =
          decision == .quiet
          ? "No question heard. Mic off. Try again or type."
          : "I couldn’t hear a full question. Mic off. Try again or type."
        return
      }
      if decision == .quiet {
        if self.practice != nil {
          self.detail =
            "Audio is arriving, but it's quiet. Check the input level or try speaking closer."
        }
        return
      }
      guard decision == .unclear else { return }
      if self.practice != nil {
        self.practice?.overlap()
        self.detail = "I heard sound but couldn't make out the words. Try the same phrase again."
        return
      }
      self.transcript = ""
      self.intervene("pause", ns: DispatchTime.now().uptimeNanoseconds)
      let notice = "I couldn't make out the words. Check the window before you resume."
      self.voiceNotice = notice
      self.onAnnounce?(notice)
    }
    speech.onFailure = { [weak self] issue in
      guard let self else { return }
      if self.practice != nil {
        self.endPractice(issue.message)
        return
      }
      self.mute()
      self.stop()
      self.voiceNotice = issue.message
      self.onAnnounce?(issue.message)
    }
  }

  func markInk(_ id: Int?) { gate.inkWindow = id.flatMap { UInt32(exactly: $0) } }

  func setSummonKey(_ enable: Bool) {
    useSummonKey = enable
    if enable {
      summonRegistered = priority.registerSummon()
    } else {
      priority.unregisterSummon()
      summonRegistered = false
    }
  }

  func quit() {
    priority.unregisterSummon()
    disconnect()
  }

  private var profileURL: URL? {
    Bundle.main.url(forResource: profile, withExtension: "toml", subdirectory: "Profiles")
  }

  var modelSource: ModelSource? {
    guard showingOptions, phase == .disconnected, !connecting, !openingExample, link == nil,
      practice == nil, !microphone, providerKey.isEmpty
    else { return nil }
    return ModelSource(profile: profile, setup: setup)
  }

  func clearModels() {
    modelLookup?.cancel()
    modelLookup = nil
    if models.pending != nil || models.completed != nil { models = ModelList() }
  }

  func listModels() {
    guard let source = modelSource, !checkingModel, models.pending == nil else { return }
    let request = models.begin(source)
    guard let runtime else {
      models.finish(request, nil)
      return
    }
    let query = ModelLookup()
    modelLookup = query
    do {
      try query.run(python: URL(fileURLWithPath: runtime), source: source) { [weak self] choices in
        Task { @MainActor in
          guard let self, self.models.pending == request, self.modelSource == source else { return }
          self.modelLookup = nil
          self.models.finish(request, choices)
        }
      }
      DispatchQueue.main.asyncAfter(deadline: .now() + 9) { [weak self] in
        guard let self, self.models.pending == request else { return }
        self.modelLookup?.cancel()
        self.modelLookup = nil
        self.models.finish(request, nil)
      }
    } catch {
      modelLookup = nil
      models.finish(request, nil)
    }
  }

  func chooseModel(_ name: String, from request: ModelList.Request) {
    guard let value = models.selected(name, from: request, current: modelSource) else { return }
    setup.model = value
  }

  func cancelModelCheck() {
    sampleToken = UUID()
    modelCheck?.cancel()
    modelCheck = nil
    if checkingModel { checkingModel = false }
    if sampleResult != nil { sampleResult = nil }
  }

  /// This child has a single demo question and no desktop connection.
  /// Consent here never carries into a session, even for the same model.
  func testModel(consent: String? = nil) {
    guard showingOptions, phase == .disconnected, !connecting, !openingExample, !checkingModel,
      practice == nil, link == nil, !microphone, models.pending == nil, profile != "gemini",
      setupProblem == nil
    else { return }
    guard let executable = runtime, profileURL != nil || profile == "offline" else {
      sampleResult = "The test runtime is missing. Rebuild Tandem."
      return
    }
    let attempt = UUID()
    sampleToken = attempt
    let test = ModelCheck()
    modelCheck = test
    sampleResult = nil
    checkingModel = true
    do {
      try test.run(
        python: URL(fileURLWithPath: executable), profile: profileURL,
        setup: setup, key: providerKey, consent: consent
      ) { [weak self] outcome in
        Task { @MainActor in
          guard let self, self.sampleToken == attempt else { return }
          self.checkingModel = false
          self.modelCheck = nil
          if let outcome {
            self.sampleResult = "\(outcome.message)  ·  \(outcome.elapsed) ms"
          } else {
            self.sampleResult = "Couldn’t check this setup. Verify the provider settings."
          }
        }
      }
      DispatchQueue.main.asyncAfter(deadline: .now() + 55) { [weak self] in
        guard let self, self.sampleToken == attempt, self.checkingModel else { return }
        self.cancelModelCheck()
        self.sampleResult = "No response. Check the model server before trying again."
      }
    } catch {
      cancelModelCheck()
      sampleResult = "Couldn’t start the check. Verify your model settings."
    }
  }

  func checkAccess() {
    readAccess = AXIsProcessTrusted()
    screenAccess = CGPreflightScreenCaptureAccess()
  }

  func inspectPermission() {
    let k = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
    readAccess = AXIsProcessTrustedWithOptions([k: true] as CFDictionary)
    if !readAccess { detail = "Allow Accessibility for window checks. Then come back here." }
  }

  func startPicture() {
    let url = Bundle.main.bundleURL.appendingPathComponent(
      "Contents/Helpers/Cove.app/Contents/Resources/Point-Reyes.png")
    preparePicture { try await PictureLesson(url: url) }
  }

  func preparePicture(_ load: @escaping @MainActor () async throws -> PictureLesson) {
    guard phase == .disconnected, !connecting, practice == nil, !openingExample,
      !checkingModel, !showingOptions, !microphone, !enablingVoice, canTeachFromLabels,
      lesson == nil, link == nil, setupProblem == nil, runtime != nil
    else {
      if phase == .disconnected, !openingExample {
        detail = setupProblem ?? "Check the local setup and try again."
      }
      return
    }
    let id = UUID()
    choiceToken = id
    loadingPicture = true
    openingExample = true
    detail = "Opening the practice picture on this Mac."
    preparation = Task { [weak self] in
      guard !Task.isCancelled else { return }
      let picture = try? await load()
      guard let self, self.choiceToken == id, self.loadingPicture, !Task.isCancelled else {
        picture?.close()
        return
      }
      self.loadingPicture = false
      self.openingExample = false
      self.preparation = nil
      guard let picture else {
        self.detail = "Couldn't open the included picture. Rebuild the app."
        return
      }
      self.startPicture(picture)
    }
  }

  func cancelPicture() {
    guard loadingPicture else { return }
    choiceToken = UUID()
    preparation?.cancel()
    preparation = nil
    loadingPicture = false
    openingExample = false
    detail = "Cancelled. No picture connected."
  }

  func startPicture(_ picture: PictureLesson) {
    guard phase == .disconnected, !connecting, practice == nil, !openingExample,
      canTeachFromLabels, link == nil, lesson == nil, !checkingModel
    else { return }
    guard setupProblem == nil, runtime != nil else {
      detail = setupProblem ?? "Run the app builder again."
      return
    }
    lesson = picture
    picture.onError = { [weak self] in self?.disconnect("The picture couldn't be rendered.") }
    let item = picture.selection
    choices = [item]
    selected = item.id
    secondary = ""
    plainText = false
    sliders = true
    connect()
  }

  func touchPicture() {
    guard lesson != nil, gate.active else { return }
    intervene("takeover", ns: DispatchTime.now().uptimeNanoseconds)
  }

  /// Launch only the bundled, separate editor with its original illustration.
  /// Never connect, enable input, request permission or read a previous image.
  func openExample() {
    guard !ready, !connecting, !openingExample, practice == nil else { return }
    let url = Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/Cove.app")
    guard Bundle(url: url)?.bundleIdentifier == "org.tandem.computeruse.cove" else {
      detail = "The practice editor is missing. Rebuild the app."
      return
    }
    openingExample = true
    let ticket = UUID()
    choiceToken = ticket
    choices = []
    selected = ""
    secondary = ""
    sliders = false
    plainText = false
    detail = "Opening a fresh copy of Point Reyes…"
    Task {
      defer { openingExample = false }
      do {
        let config = NSWorkspace.OpenConfiguration()
        config.createsNewApplicationInstance = true
        config.addsToRecentItems = false
        let editor = try await NSWorkspace.shared.openApplication(at: url, configuration: config)
        guard choiceToken == ticket, !ready, !connecting, practice == nil else { return }
        checkAccess()
        guard screenAccess else {
          if canTeachFromLabels {
            detail =
              readAccess
              ? "Point Reyes is open. Choose Use front window to learn the controls."
              : "Point Reyes is open. Allow Accessibility to learn the controls."
          } else {
            detail = "Point Reyes is open. Choose Local commands to teach without screen capture."
          }
          return
        }
        var last: Choice?
        for _ in 0..<18 {
          let windows = try await Choice.list().filter {
            $0.pid == editor.processIdentifier && $0.bundle == "org.tandem.computeruse.cove"
              && $0.title == "Point Reyes — Cove"
          }
          guard choiceToken == ticket, !ready, !connecting, practice == nil else { return }
          if windows.count == 1, let choice = windows.first, let candidate = last,
            candidate.id == choice.id, candidate.bounds == choice.bounds
          {
            choices = windows
            selected = choice.id
            detail =
              readAccess
              ? "Connect to teach, then try “Show me saturation”."
              : "Allow Accessibility to check the slider names before connecting."
            return
          }
          last = windows.count == 1 ? windows.first : nil
          try await Task.sleep(for: .milliseconds(240))
        }
        if choiceToken == ticket { detail = "Refresh windows, then choose Point Reyes." }
      } catch {
        if choiceToken == ticket { detail = "Check Cove and refresh the window list." }
      }
    }
  }

  #if DEBUG
    private(set) var frontProblem: FrontProblem?
  #endif

  func chooseLabels() {
    chooseFrontWindow(Choice.frontLabels)
  }

  func cancelFront() {
    guard pickingFront else { return }
    choiceToken = UUID()
    detail = "Cancelled. No window selected."
  }

  private func frontFailed(_ error: Error) {
    let problem = FrontProblem.reason(for: error)
    #if DEBUG
      frontProblem = problem
    #endif
    detail = problem.hint
  }

  func chooseFrontWindow(_ prepare: () throws -> Choice.FrontRead) {
    guard !ready, !connecting, !openingExample, !showingOptions, practice == nil,
      canTeachFromLabels, link == nil, lesson == nil
    else { return }
    let ticket = UUID()
    choiceToken = ticket
    choices = []
    selected = ""
    secondary = ""
    sliders = false
    plainText = false
    checkAccess()
    #if DEBUG
      frontProblem = nil
    #endif
    do {
      guard readAccess else { throw FrontProblem.access }
      frontActivity = SessionActivity()
      let read = try prepare()
      detail = "Checking the front window…"
      frontTask = Task(priority: .userInitiated) { [weak self] in
        let result: Result<Choice, Error>
        do {
          try Task.checkCancellation()
          result = .success(try await read())
        } catch { result = .failure(error) }
        guard let self, choiceToken == ticket, !Task.isCancelled else { return }
        frontTask = nil
        guard !ready, !connecting, !openingExample, !showingOptions, practice == nil,
          link == nil, lesson == nil, canTeachFromLabels
        else { return }
        do {
          let choice = try result.get()
          guard choice.labelsOnly else { throw FrontProblem.excluded }
          choices = [choice]
          selected = choice.id
          detail = "Check the window name before connecting."
        } catch { frontFailed(error) }
      }
    } catch {
      frontActivity = nil
      frontFailed(error)
    }
  }

  func choose() {
    guard !ready, !connecting, !openingExample, practice == nil else { return }
    let ticket = UUID()
    choiceToken = ticket
    if !CGPreflightScreenCaptureAccess() {
      screenAccess = CGRequestScreenCaptureAccess()
    }
    checkAccess()
    guard screenAccess else {
      detail = "Screen Recording is off. You may need to reopen Tandem."
      return
    }
    detail = "Finding visible windows…"
    Task {
      do {
        let list = try await Choice.list()
        guard !ready, !connecting, practice == nil, ticket == choiceToken else { return }
        // Window numbers can be reused between refreshes. Re-select the pair.
        selected = ""
        secondary = ""
        choices = list
        detail =
          list.isEmpty
          ? "No eligible windows. Open a local document."
          : "Pick a visible window. Keep private content out of view."
      } catch {
        if ticket == choiceToken {
          detail = "Couldn't list windows. Check Screen Recording access."
        }
      }
    }
  }

  func connect() {
    if lesson == nil { checkAccess() }
    guard canStart, let primary = target,
      let executable = runtime
    else {
      detail = setupProblem ?? "Choose a window and check the requested permissions."
      return
    }
    choiceToken = UUID()
    var scope = [primary]
    if let other = choices.first(where: { $0.id == secondary && $0.id != primary.id }) {
      scope.append(other)
    }
    let ticket = UUID()
    token = ticket
    accepted = scope
    currentWindow = primary.id
    activeScope =
      primary.builtIn
      ? "Point Reyes · In Tandem"
      : primary.app + " · " + primary.title + (primary.labelsOnly ? " · Labels only" : "")
    selectedGrant = []
    if sliders { selectedGrant.insert(.slider) }
    if plainText && scope.allSatisfy({ Inspection.textApps.contains($0.bundle) }) {
      selectedGrant.insert(.plainText)
    }
    if scope.count > 1 && !selectedGrant.isEmpty { selectedGrant.insert(.focus) }
    gate = Interlock()
    unconfirmed = nil
    openingTimeout = nil
    connecting = true
    showingOptions = false
    remaining = budget
    detail = "Checking the local runtime…"
    #if DEBUG
      progress = .launch
      frameCount = 0
      slowestMS = 0
      scopeDiagnostic = .none
      observations = 0
      lateObservations = 0
      longestDelivery = .zero
      longestHandler = .zero
      slowestAgeMS = 0
      verifiedPosts = 0
      lateRenderChecks = 0
      textCheck = .none
      expiredBeforeCall = 0
      brakeDiagnostic = .none
      stoppedAt = .none
      serial = 0
      slackMS = (0, 0)
      leastSlackMS = nil
      boundary = .idle
      stage = nil
      transport = nil
    #endif
    do {
      let pipe = try BarCore.Link(
        interlock: gate, readPicture: lesson?.reader(gate: gate),
        onMessage: { [weak self] message in
          #if DEBUG
            let arrived = ContinuousClock.now
          #endif
          DispatchQueue.main.async {
            guard let self, self.token == ticket else { return }
            #if DEBUG
              let handling = ContinuousClock.now
              self.longestDelivery = max(self.longestDelivery, arrived.duration(to: handling))
            #endif
            self.receive(message)
            #if DEBUG
              self.longestHandler = max(self.longestHandler, handling.duration(to: .now))
            #endif
          }
        },
        onError: { [weak self] in
          DispatchQueue.main.async {
            if let self, self.token == ticket {
              #if DEBUG
                self.progress = .hostClosed
                self.transport = self.link?.failure
              #endif
              self.disconnect(
                self.link?.failure?.hint
                  ?? "Session ended. Recheck the window, runtime and profile.")
            }
          }
        })
      link = pipe
      let config = profileURL
      guard config != nil || profile == "offline" else { throw FlowError.unavailable }
      try pipe.run(
        python: URL(fileURLWithPath: executable), profile: config, setup: setup, key: providerKey)
      providerKey = ""
      DispatchQueue.main.asyncAfter(deadline: .now() + 8) { [weak self] in
        if let self, self.token == ticket && self.connecting && self.consent == nil {
          #if DEBUG
            self.progress = .timedOut
          #endif
          self.disconnect("No fresh window arrived. Check that the document is visible.")
        }
      }
    } catch { disconnect("Couldn't start the runtime. Run the local app builder again.") }
  }

  func begin(_ confirmed: String? = nil) {
    guard let link, connecting, !accepted.isEmpty else { return }
    if destination.remote
      && (confirmed == nil || consent != confirmed || confirmed != destination.location)
    {
      return
    }
    do {
      let internalOnly = lesson != nil
      if internalOnly {
        guard accepted.count == 1, accepted[0].builtIn, selectedGrant == .slider,
          !destination.remote, !sharesImages, canTeachFromLabels
        else { throw FlowError.invalid }
      } else if accepted.contains(where: { $0.builtIn }) {
        throw FlowError.invalid
      }
      try gate.connect(
        windows: accepted.map(\.id), authority: selectedGrant, teaching: internalOnly)
      try lesson?.open()
      priority.scope = internalOnly ? [] : accepted
      priority.switchKey = UInt16(exactly: keyCode) ?? 100
      try priority.start(keysOnly: accepted.first?.labelsOnly == true, insideApp: internalOnly)
      availableControl = !selectedGrant.isEmpty
      teaching = internalOnly || !availableControl
      consent = nil
      remoteActive = destination.remote
      desktop =
        internalOnly
        ? nil
        : Desktop(
          choices: accepted, allowText: selectedGrant.contains(.plainText), gate: gate)
      var action: [String: Any] = [
        "type": "connect", "windows": accepted.map(\.wire), "control": availableControl,
        "sliders": selectedGrant.contains(.slider), "text": selectedGrant.contains(.plainText),
        "focus": selectedGrant.contains(.focus), "request_budget": remaining,
        "session_seconds": seconds,
      ]
      if internalOnly { action["local_sliders"] = true }
      if accepted.contains(where: { $0.labelsOnly }) {
        guard accepted.count == 1, selectedGrant.isEmpty, !destination.remote,
          !sharesImages, canTeachFromLabels
        else { throw FlowError.invalid }
        action["teaching_labels"] = true
      }
      if let confirmed { action["consent"] = confirmed }
      #if DEBUG
        progress = .bind
      #endif
      link.send(action)
      detail = "Checking the selected window…"
    } catch FlowError.refused {
      disconnect("Stop key unavailable. Choose a different switch in Settings.")
      showingOptions = true
    } catch { disconnect("Couldn't enable local interruption. Check Accessibility access.") }
  }

  private func completedInput(_ req: Submission, current: UUID) {
    #if DEBUG
      if current == token {
        boundary = .completed
        slackMS.1 =
          Int64(req.expires_ns / 1_000_000)
          - Int64(DispatchTime.now().uptimeNanoseconds / 1_000_000)
        leastSlackMS = min(leastSlackMS ?? Int64.max, slackMS.1)
      }
    #endif
  }

  private func failedInput(_ req: Submission, current: UUID, error: Error) {
    guard current == token else { return }
    #if DEBUG
      if let failure = error as? Inspection.ReadFailure {
        boundary = .readFailure(failure.attribute, failure.status)
      } else if let failure = error as? Inspection.WriteFailure {
        boundary = .writeFailure(failure.operation.rawValue, failure.status)
      } else {
        boundary = .input(error as? FlowError)
      }
      slackMS.1 =
        Int64(req.expires_ns / 1_000_000)
        - Int64(DispatchTime.now().uptimeNanoseconds / 1_000_000)
      // Never wait for instrumentation before disarming the host.
      let failedHost = desktop
      Task { [weak self] in
        let failedAt = await failedHost?.failureStage(req.window)
        if self?.serial == req.serial && self?.desktop == nil { self?.stage = failedAt }
      }
    #endif
    switch error {
    case let failure as Inspection.WriteFailure:
      disconnect(after: failure.operation)
    case FlowError.covered:
      disconnect("The control was covered. Uncover it and choose the window again.")
    case FlowError.stale where req.stroke.kind == "text":
      disconnect(
        "Typing stopped. Check the text and caret before continuing. Don’t repeat the whole request."
      )
    case FlowError.stale:
      disconnect("The window or control changed. Check the result before reconnecting.")
    case FlowError.refused:
      disconnect("The app didn’t allow this edit. Check the control and permissions.")
    default:
      disconnect("Stopped at the input boundary. Inspect the document before reconnecting.")
    }
  }

  private func receive(_ message: [String: Any]) {
    guard let values = message["data"] as? [String: Any], let link else { return }
    guard let kind = message["event"] as? String else {
      if message["ok"] as? Bool == false {
        #if DEBUG
          progress = .refused
        #endif
        let why = values["message"] as? String ?? "Request held"
        if connecting {
          disconnect(openingTimeout?.hint ?? why)
        } else if !gate.paused {
          detail = why
        }
      } else if let status = values["status"] as? String, status != "ignored",
        status != "listening",
        let text = values["message"] as? String, text != "Superseded"
      {
        #if DEBUG
          if status == "held" {
            // Only a fixed category can reach the test report.
            switch text {
            case "No recent frame",
              "I couldn't get a current view. Check the window before giving another instruction.":
              progress = .noFrame
            case "The window is updating slowly. Check the result before continuing.":
              progress = .slowPreflight
            case "Wait for a fresh window image": progress = .missingFence
            case "The target changed. Please point it out again.": progress = .changedControl
            case "Stopped or expired": progress = .expiredTask
            case "Window changed. Select it again.": progress = .movedWindow
            case "Observation paused": progress = .observationPaused
            case "Choose a current topic or ask for a new guide.": progress = .optionRetired
            case "This choice changed or expired. Ask for a new guide.": progress = .optionChanged
            case "This choice changed. Ask for a new guide.": progress = .optionFence
            case "That control changed. Ask me to show you around again.":
              progress = .controlChanged
            case "The highlighted control changed. Start a fresh tour.": progress = .controlMoved
            case "Focus your selected window and ask again.": progress = .focusLost
            case "The suggested control didn't match your request": progress = .controlUnmatched
            default: progress = .held
            }
          }
        #endif
        if !gate.paused || status == "paused" {
          detail = text
          announce(Feedback.reply(status: status, listening: microphone))
        }
      }
      if connecting, values["window"] as? String != nil {
        #if DEBUG
          progress = .ready
        #endif
        connecting = false
        expanded = false
        expiry = DispatchTime.now().uptimeNanoseconds + UInt64(seconds) * 1_000_000_000
        timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
          Task { @MainActor in self?.tick() }
        }
        link.send(["type": "pace", "seconds": pace])
        onResize?()
      }
      return
    }
    // Snapshot an opening timeout for the disconnect message. A trace can
    // never change the grant, reconnect a window or retire a user stop.
    if connecting, kind == "trace", openingTimeout == nil, desktop != nil,
      accepted.first?.labelsOnly == false
    {
      openingTimeout = link.openingTimeout(values, connecting: connecting)
    }
    switch kind {
    case "welcome":
      #if DEBUG
        progress = .welcome
      #endif
      guard let p = values["provider"] as? [String: Any], let local = p["local"] as? Bool,
        let name = p["name"] as? String, let location = p["destination"] as? String
      else {
        disconnect("Unsupported runtime")
        return
      }
      if let expected = plannerInfo.remote, expected != !local {
        disconnect(
          "This profile’s data destination changed. Check the runtime before reconnecting.")
        return
      }
      modelID = values["model"] as? String ?? ""
      sharesImages =
        (p["modalities"] as? [String])?.contains(where: { $0.hasPrefix("image") }) ?? true
      if accepted.contains(where: { $0.builtIn || $0.labelsOnly }) && (!local || sharesImages) {
        disconnect("This window supports only local teaching from control names.")
        return
      }
      if profile == "compatible" && (setup.endpoint != location || local) {
        disconnect("The server address changed. Check Model settings.")
        return
      }
      if ModelSetup.imageChoice(profile) && setup.images != sharesImages {
        disconnect("The selected image setting changed. Check Model settings.")
        return
      }
      destination = Destination(name: name, location: location, remote: !local)
      remaining = min(budget, values["limit"] as? Int ?? budget)
      seconds = min(minutes * 60, values["seconds"] as? Int ?? minutes * 60)
      if local {
        begin()
      } else {
        consent = location
        detail = "Review what leaves this Mac."
      }
    case "state":
      guard let raw = values["phase"] as? String, let next = Phase(rawValue: raw) else { return }
      if next == .disconnected {
        if connecting {
          disconnect(
            openingTimeout?.hint
              ?? "No verified window arrived. Bring it forward, check permissions and reconnect.")
        } else {
          disconnect()
        }
        return
      }
      if next != .paused && gate.paused { return }
      let prior = phase
      phase = next
      if next != .review { review = nil }
      if next == .paused {
        guide = nil
        guideDraft = false
        if prior != .paused { voiceWindow.invalidate(at: DispatchTime.now().uptimeNanoseconds) }
        held = false
        adjusting = false
        clearPresentation()
      }
      if let mode = values["teaching"] as? Bool {
        teaching = mode
        if mode && gate.active { gate.arm(false) }
      }
      if spokenQuestion != nil && (next != .teaching || !teaching) { discardQuestion() }
      if let isMuted = values["muted"] as? Bool, isMuted, microphone, spokenQuestion == nil {
        speech.stop()
        microphone = false
        level = 0
      }
      detail = values["message"] as? String ?? next.label
      if let usage = values["usage"] as? [String: Any], let count = usage["requests"] as? Int,
        let max = usage["limit"] as? Int
      {
        remaining = max - count
      }
      announce(Feedback.transition(from: prior, to: next))
    case "host.capture":
      guard (desktop != nil) != (lesson != nil), let req = try? Capture(values) else {
        disconnect()
        return
      }
      if let choice = accepted.first(where: { $0.id == req.window }) {
        if currentWindow != req.window {
          activeScope = choice.label
          discardQuestion()
          currentWindow = req.window
        }
      }
      let current = token
      if connecting && req.sequence > 1 { link.noteOpening(.refreshing) }
      // Preserve input → capture ordering without ever waiting on this task
      // on the main actor or in the stop path.
      let barrier = lastSubmission
      lastSubmission = nil
      Task {
        await barrier?.value
        guard current == token else { return }
        do {
          #if DEBUG
            let start = DispatchTime.now().uptimeNanoseconds
            if connecting { progress = .capture }
          #endif
          if let lesson {
            let header = try lesson.snapshot(req, gate: gate)
            link.frame(header: header, jpeg: Data(), labelsOnly: true)
          } else if let desktop {
            try await desktop.capture(req, link: link)
          } else {
            throw FlowError.lost
          }
          #if DEBUG
            if current == token {
              frameCount += 1
              slowestMS = max(
                slowestMS, Int((DispatchTime.now().uptimeNanoseconds - start) / 1_000_000))
            }
          #endif
        } catch {
          guard current == token else { return }
          #if DEBUG
            if let failure = error as? Inspection.ReadFailure {
              boundary = .readFailure(failure.attribute, failure.status)
            } else {
              boundary = .capture(error as? FlowError)
            }
          #endif
          if gate.checkingInsertion(window: req.window, sequence: req.sequence, after: req.after) {
            disconnect("Disconnected. Don’t repeat the whole request.", after: .insertion)
          } else if let busy = error as? Inspection.ReadFailure,
            busy.status == AXError.cannotComplete.rawValue
          {
            disconnect("The app didn’t answer. Check for a partial edit before reconnecting.")
          } else {
            disconnect("Window or permission changed. Choose it again.")
          }
        }
      }
    case "host.input":
      #if DEBUG
        boundary = .malformed
      #endif
      guard !accepted.contains(where: { $0.labelsOnly }),
        (desktop != nil) != (lesson != nil),
        let raw = try? JSONSerialization.data(withJSONObject: values),
        let req = try? JSONDecoder().decode(Submission.self, from: raw)
      else {
        disconnect()
        return
      }
      let current = token
      let barrier = lastSubmission
      #if DEBUG
        boundary = .queued
        serial = req.serial
        stage = nil
        let arrived =
          Int64(req.expires_ns / 1_000_000)
          - Int64(DispatchTime.now().uptimeNanoseconds / 1_000_000)
        slackMS = (arrived, arrived)
      #endif
      if let lesson {
        // An in-app lesson is isolated from external windows. Handle the
        // small synchronous mutation in this ordered main-queue message.
        // A second task could wait behind an entire SwiftUI layout pass.
        // The same visible-row, frame, fence and deadline checks still
        // run at commit. Rendering and independent reads stay asynchronous.
        guard barrier == nil else {
          disconnect()
          return
        }
        do {
          try lesson.perform(req, gate: gate)
          completedInput(req, current: current)
        } catch {
          failedInput(req, current: current, error: error)
        }
        return
      }
      lastSubmission = Task {
        await barrier?.value
        guard current == token else { return }
        do {
          guard let desktop else { throw FlowError.lost }
          let dock = accepted.first(where: { $0.id == req.window })?.dockSurface
          try await desktop.perform(req, dock: dock)
          completedInput(req, current: current)
        } catch {
          failedInput(req, current: current, error: error)
        }
      }
    case "overlay":
      if values["clear"] as? Bool == true {
        clearPresentation()
      } else if !gate.paused && (values["window"] as? String) == currentWindow {
        if let lesson { lesson.mark(values) } else { onCue?(values) }
      }
    case "holding":
      held = true
      detail =
        draft.active ? "Holding for your correction." : "Holding here. Say “there” or “keep going”."
    case "pace":
      if let seconds = values["seconds"] as? Double, (0.08...0.70).contains(seconds) {
        pace = seconds
      }
    case "motion":
      adjusting = gate.adjusting
      if adjusting { detail = "Moving slowly. Say “there” to settle." } else { held = false }
    case "brake":
      correction = nil
    case "sample_offer":
      correction = gate.paused || !gate.active ? nil : SampleOffer(values)
      if correction != nil { announce("Choose a reading or keep the current value.") }
    case "transcript":
      if let id = values["interval"] as? String, let r = values["revision"] as? Int,
        let t = values["text"] as? String, let f = values["final"] as? Bool,
        interval.apply(id: id, revision: r, text: t, final: f)
      {
        transcript = t
      }
    case "guide":
      guard !gate.paused else { return }
      guide = GuideStep(values)
      if let guide {
        if guide.question {
          if let topics = guide.topics {
            announce(
              "Choose a topic to highlight a control. \(topics.titles.joined(separator: ", ")). Or type an answer."
            )
          } else {
            announce("The guide has a question. Answer or choose End guide.")
          }
        } else if !guide.reading.isEmpty {
          announce("Slider value changed. Review it before the next step.")
        } else if guide.tour {
          announce(guide.heading + ". Control highlighted.")
        } else {
          announce(guide.applied ? "Step verified." : guide.heading + ". Suggestion ready.")
        }
      }
    case "review":
      if let n = values["nonce"] as? String, let v = values["verb"] as? String,
        let d = values["destination"] as? String, let p = values["payload"] as? String
      {
        review = ReviewCard(nonce: n, verb: v, destination: d, payload: p)
      }
    #if DEBUG
      case "trace":
        switch values["kind"] as? String {
        case "scope_lost":
          progress = .scopeLost
          let fields = values["data"] as? [String: Any]
          scopeDiagnostic =
            ScopeDiagnostic(rawValue: fields?["failure"] as? String ?? "") ?? .unverified
        case "topic_retired":
          let fields = values["data"] as? [String: Any]
          topicCheck = TopicCheck(rawValue: fields?["stage"] as? String ?? "") ?? .other
        case "suggestion_retired":
          let fields = values["data"] as? [String: Any]
          retirement = TopicCheck(rawValue: fields?["stage"] as? String ?? "") ?? .other
        case "suggestion_held":
          let fields = values["data"] as? [String: Any]
          stoppedAt = Checkpoint(rawValue: fields?["stage"] as? String ?? "") ?? .other
        case "effect": verifiedPosts += 1
        case "text_held":
          let fields = values["data"] as? [String: Any]
          textCheck = TextCheck(rawValue: fields?["stage"] as? String ?? "") ?? .other
        case "await_render": lateRenderChecks += 1
        case "host_expired": expiredBeforeCall += 1
        case "brake":
          let fields = values["data"] as? [String: Any]
          brakeDiagnostic = BrakeDiagnostic(rawValue: fields?["reason"] as? String ?? "") ?? .other
        default: break
        }
      case "observation":
        if connecting { progress = .observed }
        if let observed = values["ns"] as? UInt64, let sampled = values["captured_ns"] as? UInt64,
          sampled <= observed
        {
          observations += 1
          let age = observed - sampled
          if age > 140_000_000 { lateObservations += 1 }
          slowestAgeMS = max(slowestAgeMS, Int(age / 1_000_000))
        }
    #endif
    case "microphone":
      if values["muted"] as? Bool == true && microphone { mute() }
    default: break
    }
  }

  private func tick() {
    let ns = DispatchTime.now().uptimeNanoseconds
    guard ns < expiry else {
      disconnect("Time budget reached.")
      return
    }
    seconds = Int((expiry - ns + 999_999_999) / 1_000_000_000)
    if let question = spokenQuestion, !matchesQuestion(question) { discardQuestion() }
    let access: ViewAccess =
      lesson != nil ? .inApp : accepted.first?.labelsOnly == true ? .frontLabels : .window
    if !access.available(
      accessibility: AXIsProcessTrusted(), screen: CGPreflightScreenCaptureAccess())
    {
      disconnect("Permission changed.")
    }
  }

  private func didAddress(_ value: String) -> Bool {
    return microphoneMode != "name" || LocalCue.named(value)
  }

  // Never start a runtime or attach to an editor in this mode. Even the
  // acoustic veto points at a separate, disconnected interlock.
  func beginPractice() {
    guard phase == .disconnected, !connecting, !openingExample, !checkingModel,
      link == nil, practice == nil, !microphone, !enablingVoice
    else { return }
    choiceToken = UUID()
    showingOptions = false
    practice = VoiceCheck(handsFree: handsFree)
    practiceSeconds = 0
    readiness = Voice.permissions()
    detail = "Mic off. No window or model connected."
  }

  func checkPracticeAccess() {
    guard practice != nil, readiness != nil else { return }
    readiness = Voice.permissions()
  }

  func listenForPractice() {
    guard phase == .disconnected, !connecting, !checkingModel, link == nil,
      practice != nil, readiness != nil, !microphone, !enablingVoice
    else { return }
    checkPracticeAccess()
    guard readiness?.canAsk == true else { return }
    readiness = nil
    let attempt = UUID()
    voiceToken = attempt
    enablingVoice = true
    practiceSeconds = 90
    detail = "Checking your microphone and on-device speech recognition…"
    let until = DispatchTime.now().uptimeNanoseconds + 90_000_000_000
    practiceTimer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
      Task { @MainActor in
        guard let self, self.voiceToken == attempt else { return }
        let now = DispatchTime.now().uptimeNanoseconds
        if now >= until {
          self.endPractice("Voice check ended. Try again at any time.")
        } else {
          self.practiceSeconds = Int((until - now + 999_999_999) / 1_000_000_000)
        }
      }
    }
    Task {
      guard voiceToken == attempt, practice != nil else { return }
      do {
        #if DEBUG
          try beforeMicrophoneRequest?()
        #endif
        try await speech.start(Interlock())
        guard voiceToken == attempt, practice != nil else { return }
        microphone = true
        enablingVoice = false
        detail = "Try each phrase. Say “mute” to end this check at any time."
        announce("Voice check. Microphone on.")
      } catch {
        if voiceToken == attempt {
          endPractice((error as? VoiceProblem ?? .device).message)
        }
      }
    }
  }

  func endPractice(_ note: String = "Voice check closed.") {
    guard practice != nil else { return }
    practiceTimer?.invalidate()
    practiceTimer = nil
    voiceToken = UUID()
    speech.stop()
    microphone = false
    enablingVoice = false
    practice = nil
    readiness = nil
    practiceSeconds = 0
    level = 0
    detail = note + " Mic off."
    onAnnounce?(detail)
  }

  private func heard(_ words: Utterance) {
    if spokenQuestion != nil {
      receiveQuestion(words)
      return
    }
    if practice != nil {
      guard microphone, link == nil,
        let result = practice?.hear(
          id: words.id, revision: words.revision, text: words.text, final: words.final
        )
      else { return }
      switch result {
      case .next:
        detail = "Heard that. Try the next phrase."
        announce("Next phrase")
      case .repeatStep: detail = "That sounded different. Try once more after a short pause."
      case .finished: endPractice("Heard all five phrases. No windows were controlled.")
      case .closed: endPractice()
      case .listening: break
      }
      return
    }
    guard microphone, let link, sealed != words.id else { return }
    if words.final && LocalCue.bare(words.text) == "mute" {
      sealed = words.id
      mute()
      return
    }
    let cue = LocalCue.from(words.text, moving: gate.adjusting)
    if !(pendingLeave == words.id && cue == .disconnect) {
      switch voiceWindow.review(
        words.text, id: words.id, start: words.start, final: words.final, cue: cue,
        held: gate.isHeld,
        composing: draft.active)
      {
      case .reject:
        if words.final {
          sealed = words.id
          if didAddress(words.text) {
            if draft.active {
              detail = "Send or clear your draft first. Voice stop still works."
            } else if gate.paused {
              detail = "Paused during speech. Say “Tandem, resume now” again."
            } else {
              detail = "Speech began before your last change. Please repeat."
            }
            announce("Please check the status.")
          }
        }
        return
      case .repeatResume:
        if didAddress(words.text) && words.final && gate.paused {
          detail = "Say “Tandem, resume now” or choose Resume to continue."
          announce("Session paused.")
        }
        return
      case .repeatAddress:
        if words.final {
          sealed = words.id
          if gate.isHeld { stop() }
          if didAddress(words.text) {
            detail =
              gate.paused
              ? "Paused. Say “Tandem, resume now” when you’re ready."
              : "I may have heard part of a sentence. Start again with “Tandem”."
            announce("Please start again with Tandem.")
          }
        }
        return
      case .repeatPhrase:
        if words.final {
          sealed = words.id
          if gate.isHeld { stop() }
          if didAddress(words.text) {
            detail =
              gate.paused
              ? "Paused. Say “Tandem, resume now” for a fresh command."
              : "Try a phrase like “a bit more” or start with “Tandem”."
            announce("Please check the status.")
          }
        }
        return
      case .hold:
        pendingCue = words.id
        detail = "Holding while I listen."
        return
      case .accept: break
      }
    }
    if cue == .disconnect && !words.final {
      pendingLeave = words.id
      intervene("pause", ns: words.start)
      return
    }
    if pendingLeave == words.id && cue != .disconnect {
      if words.final {
        sealed = words.id
        detail = "Still connected. Resume with a fresh instruction."
      }
      return
    }
    if [.there, .pause, .stop, .cancel, .disconnect].contains(cue) {
      sealed = words.id
      transcript = words.text
      if cue == .disconnect {
        disconnect()
        return
      }
      let reason =
        cue == .there ? "there" : cue == .cancel ? "cancel" : cue == .pause ? "pause" : "stop"
      intervene(reason, ns: words.start)
      return
    }
    if pendingCue == words.id {
      if words.final {
        sealed = words.id
        stop()
        detail = "I heard a change to “there”. Say “Tandem, resume now” for a fresh command."
        announce("Speech revised. Session paused.")
      }
      return
    }
    guard didAddress(words.text) else {
      if words.final && gate.isHeld {
        stop()
        detail = "Held for speech. Resume when you're ready."
      }
      return
    }
    if words.final {
      sealed = words.id
      switch cue {
      case .resume:
        resume()
        return
      case .more:
        held = false
        gate.explicitContinuation()
      case .handBack:
        handoff()
        return
      default:
        if !gate.paused && !isLocalOnly(words.text) { gate.invalidate(pause: false) }
      }
    }
    let text = LocalCue.canonicalName(words.text)
    link.send([
      "type": "speech", "interval": words.id, "revision": words.revision,
      "start_ns": words.start, "end_ns": words.end, "text": text,
      "final": words.final, "stable": words.stable,
    ])
  }

  private func isLocalOnly(_ value: String) -> Bool {
    let bare = LocalCue.bare(value)
    return [
      "slower", "faster", "go slower", "go faster", "a bit slower", "a bit faster",
      "clear", "clear cue", "clear overlay", "mute", "unmute",
      "back to cue", "correct to cue", "restore the cue", "earlier sample", "later sample",
    ].contains(bare)
  }

  private func beginComposition() {
    lesson?.discardComparison()
    replying = guide?.question == true
    let ns = DispatchTime.now().uptimeNanoseconds
    voiceWindow.invalidate(at: ns)
    if gate.adjusting {
      gate.holdOnVoice()
    } else if phase == .review || phase == .working {
      intervene("cancel", ns: ns)
      review = nil
    } else if !gate.paused {
      // Retire an earlier send even if the working notice is still in transit.
      gate.invalidate(pause: false)
    }
    link?.send(["type": "composing", "ns": ns])
  }

  func editDraft(_ text: String) {
    guard ready else { return }
    discardQuestion()
    if draft.edit(text) { beginComposition() }
    if !draft.active { voiceWindow.invalidate(at: DispatchTime.now().uptimeNanoseconds) }
  }

  func editLine() {
    discardQuestion()
    if ready && draft.correct(transcript) { beginComposition() }
  }

  func clearDraft() {
    draft.clear()
    voiceWindow.invalidate(at: DispatchTime.now().uptimeNanoseconds)
    if gate.isHeld { detail = "Holding here. Say “there” or “keep going”." }
  }

  func comparePicture(_ sample: PictureLesson.Comparison) {
    guard let lesson, ready, !teaching, !draft.active, review == nil,
      phase == .ready || phase == .listening,
      sample.reading == nil, guide?.picture == sample.proposal, let current = lesson.comparison,
      current.id == sample.id
    else { return }
    lesson.compare(current, gate: gate)
    announce(lesson.showingPreview ? "Preview only. No edit applied." : "Current picture.")
  }

  func showOption(_ index: Int, in step: GuideStep) {
    guard ready, guide == step, step.question, step.token.isEmpty, !adjusting,
      !draft.active, !gate.paused, review == nil,
      phase == .ready || phase == .teaching || phase == .listening,
      let request = step.topics?.request(at: index)
    else { return }
    guide = nil
    voiceWindow.invalidate(at: DispatchTime.now().uptimeNanoseconds)
    link?.send(request)
  }

  func applyStep(_ step: GuideStep) {
    guard ready, !teaching, guide == step, !step.token.isEmpty, gate.active,
      !draft.active, phase != .working, !gate.paused, review == nil
    else { return }
    guide = nil
    voiceWindow.invalidate(at: DispatchTime.now().uptimeNanoseconds)
    // This is the only UI path that can accept a guide token. The runtime
    // checks the same native fence and fresh state before every submission.
    link?.send(["type": "apply_step", "token": step.token])
  }

  func tour() {
    guard spokenQuestion == nil, ready, !draft.active, !adjusting, !gate.paused,
      !microphone, !enablingVoice, review == nil, guide == nil,
      phase == .ready || phase == .teaching
    else { return }
    guideDraft = false
    editDraft("Show me around")
    typeCommand()
  }

  func advanceGuide(_ command: String) {
    guard ready, guide != nil, !gate.paused,
      ["next step", "refresh step", "end guide"].contains(command),
      command == "end guide" || !draft.active
    else { return }
    guide = nil
    guideDraft = false
    voiceWindow.invalidate(at: DispatchTime.now().uptimeNanoseconds)
    gate.invalidate(pause: false)
    link?.send(["type": "command", "text": command])
  }

  func typeCommand() {
    guard ready, draft.canSubmit else { return }
    let cue = LocalCue.from(draft.text, moving: gate.adjusting)
    let value: String
    if answerMode && cue == .none && !isLocalOnly(draft.text) {
      value = GuideStep.reply(draft.text)
    } else {
      value = guideDraft && cue == .none ? GuideStep.request(draft.text) : draft.text
    }
    guard value.unicodeScalars.count <= 4096 else {
      detail = "Shorten the instruction a little. Your draft is still here."
      return
    }
    if gate.paused && ![.resume, .disconnect, .stop].contains(cue) {
      detail = "Resume before sending. Your words are still here."
      return
    }
    voiceWindow.invalidate(at: DispatchTime.now().uptimeNanoseconds)
    draft.clear()
    guideDraft = false
    transcript = value
    switch cue {
    case .stop, .pause: stop()
    case .disconnect: disconnect()
    case .there: settle()
    case .cancel: cancel()
    case .resume: resume()
    case .handBack: handoff()
    case .more:
      held = false
      gate.explicitContinuation()
      link?.send(["type": "command", "text": value])
    case .none:
      if !isLocalOnly(value) {
        correction = nil
        gate.invalidate(pause: false)
      }
      link?.send(["type": "command", "text": value])
    }
  }

  func toggleMic() {
    guard ready else { return }
    if spokenQuestion != nil {
      discardQuestion()
      return
    }
    if microphone || enablingVoice {
      mute()
      return
    }
    let current = token
    let attempt = UUID()
    voiceToken = attempt
    voiceNotice = nil
    enablingVoice = true
    Task {
      guard ready, token == current, voiceToken == attempt, enablingVoice else { return }
      do {
        #if DEBUG
          try beforeMicrophoneRequest?()
        #endif
        try await speech.start(gate)
        guard token == current, voiceToken == attempt, enablingVoice else { return }
        voiceWindow.invalidate(at: DispatchTime.now().uptimeNanoseconds)
        microphone = true
        enablingVoice = false
        microphoneMode = handsFree ? "hands_free" : "name"
        link?.send(["type": "microphone", "enabled": true, "address": microphoneMode])
      } catch {
        if current == token && voiceToken == attempt {
          mute()
          let notice = (error as? VoiceProblem ?? .device).message
          voiceNotice = notice
          onAnnounce?(notice)
        }
      }
    }
  }

  func mute() {
    if spokenQuestion != nil {
      discardQuestion()
      return
    }
    voiceToken = UUID()
    voiceWindow.forgetSequence()
    voiceWindow.invalidate(at: DispatchTime.now().uptimeNanoseconds)
    enablingVoice = false
    speech.stop()
    microphone = false
    level = 0
    transcript = ""
    interval = Revision()
    link?.send(["type": "microphone", "enabled": false])
  }

  func intervene(_ reason: String, ns: UInt64, point: CGPoint? = nil) {
    cancelFront()
    guard link != nil else { return }
    if connecting {
      // There is no running task to resume. Close the interlock and retire
      // this connection's callbacks before a late welcome or image can arrive.
      disconnect("Connection cancelled. Choose the window again when you’re ready.")
      return
    }
    let pause = !["there", "cancel"].contains(reason)
    voiceWindow.invalidate(at: DispatchTime.now().uptimeNanoseconds)
    gate.invalidate(pause: pause)
    discardQuestion()
    guide = nil
    guideDraft = false
    correction = nil
    held = false
    adjusting = false
    if pause {
      phase = .paused
      review = nil
      detail =
        reason == "takeover" ? "You have control. Resume when ready." : "Paused. Resume when ready."
      announce("Session paused.")
    } else {
      detail = "Stopped."
    }
    clearPresentation()
    if reason == "takeover" {
      var event: [String: Any] = [
        "type": "physical", "event": point == nil ? "key" : "motion", "ns": ns,
      ]
      if let point,
        accepted.contains(where: { $0.id == currentWindow && $0.bounds.contains(point) })
      {
        event["point"] = [Int(point.x), Int(point.y)]
      }
      link?.send(event)
    } else {
      link?.send(["type": "halt", "reason": reason, "cue_ns": ns])
    }
  }

  func stop() {
    if loadingPicture {
      cancelPicture()
    } else if practice != nil {
      endPractice()
    } else {
      intervene("stop", ns: DispatchTime.now().uptimeNanoseconds)
    }
  }
  func cancel() { intervene("cancel", ns: DispatchTime.now().uptimeNanoseconds) }
  func settle() { intervene("there", ns: DispatchTime.now().uptimeNanoseconds) }
  func resume() {
    guard ready, phase == .paused else { return }
    voiceWindow.invalidate(at: DispatchTime.now().uptimeNanoseconds)
    gate.resume()
    correction = nil
    link?.send(["type": "resume"])
  }
  /// Inspect a past reading locally. This path cannot send a choice.
  func previewReading(_ option: SampleOffer.Option, in offer: SampleOffer) {
    guard let lesson, ready, !teaching, correction == offer, review == nil, guide == nil,
      phase == .ready || phase == .listening, !draft.active, gate.active,
      !gate.paused, !gate.isHeld, !gate.adjusting, let proposal = offer.preview(option)
    else { return }
    if lesson.showingPreview, lesson.comparison?.reading == option {
      lesson.discardComparison()
      announce("Current picture. \(offer.name) is \(proposal.before).")
      return
    }
    lesson.prepareComparison(proposal, gate: gate, reading: option) { [weak self] in
      self?.announce(
        "Preview of \(offer.name) at \(option.value). The slider is still at \(proposal.before).")
    }
  }

  func choose(_ option: SampleOffer.Option, in offer: SampleOffer) {
    guard ready, !teaching, correction == offer, review == nil, guide == nil,
      phase == .ready || phase == .listening, !draft.active,
      gate.active, !gate.paused, !gate.isHeld, !gate.adjusting, let packet = offer.packet(option)
    else { return }
    correction = nil
    voiceWindow.invalidate(at: DispatchTime.now().uptimeNanoseconds)
    link?.send(packet)
  }
  func changePace(_ value: Double) {
    pace = min(0.70, max(0.08, value))
    link?.send(["type": "pace", "seconds": pace])
  }
  var canPark: Bool {
    ready && lesson == nil && showRest && !gate.active && (phase == .teaching || phase == .paused)
  }

  /// Only the local button or its shortcut reaches this method. There is no
  /// corresponding packet, speech command, model tool or automatic repark.
  func parkPointer() {
    guard canPark, let marker = restMarker, let window = marker.window,
      window.isVisible, !marker.isHiddenOrHasHiddenAncestor,
      let screen = window.screen, let top = NSScreen.screens.first?.frame.maxY
    else { return }
    guard let viewport, viewport.window === window, !marker.bounds.isEmpty,
      marker.visibleRect.contains(marker.bounds),
      viewport.bounds.contains(marker.convert(marker.bounds, to: viewport))
    else {
      detail = "Scroll until the whole circle is visible before parking the pointer."
      return
    }
    let pad = window.convertToScreen(marker.convert(marker.bounds, to: nil))
    guard
      let position = PointerRest.position(
        pad: pad, visibleScreen: screen.visibleFrame, mainTop: top,
        selected: accepted.map(\.bounds),
        phase: phase, active: gate.active, buttons: NSEvent.pressedMouseButtons),
      NSWindow.windowNumber(at: CGPoint(x: pad.midX, y: pad.midY), belowWindowWithWindowNumber: 0)
        == window.windowNumber
    else {
      detail = "Release the pointer and place the circle clear of the selected windows."
      announce("Pointer unchanged.")
      return
    }
    guard NSEvent.pressedMouseButtons == 0, !gate.active,
      CGWarpMouseCursorPosition(position) == .success,
      pad.contains(NSEvent.mouseLocation)
    else {
      detail = "Couldn’t verify the pointer position. You can rest it inside the circle yourself."
      announce("Pointer unchanged.")
      return
    }
    detail = "Pointer parked once. Moving into the editor still pauses changes."
    announce("Pointer parked.")
  }

  func handoff() {
    voiceWindow.invalidate(at: DispatchTime.now().uptimeNanoseconds)
    gate.arm(false)
    teaching = true
    link?.send(["type": "handoff"])
  }
  func enable() {
    guard availableControl, !gate.paused, spokenQuestion == nil else { return }
    voiceWindow.invalidate(at: DispatchTime.now().uptimeNanoseconds)
    gate.arm(true)
    link?.send(["type": "control", "enabled": true])
  }
  private func clearPresentation() {
    lesson?.mark(nil)
    onClear?()
  }
  func clear() {
    clearPresentation()
    link?.send(["type": "clear"])
  }
  func answer(_ card: ReviewCard, _ accept: Bool) {
    guard card.nonce == review?.nonce else { return }
    review = nil
    link?.send(["type": "answer", "nonce": card.nonce, "accept": accept])
  }
  func disconnect(
    _ message: String = "Disconnected. No capture or control.",
    after attempted: Inspection.WriteFailure.Operation? = nil
  ) {
    gate.disconnect()
    discardQuestion()
    cancelPicture()
    guide = nil
    guideDraft = false
    choiceToken = UUID()
    practiceTimer?.invalidate()
    practiceTimer = nil
    practice = nil
    readiness = nil
    practiceSeconds = 0
    lastSubmission?.cancel()
    lastSubmission = nil
    token = UUID()
    voiceNotice = nil
    voiceToken = UUID()
    voiceWindow = VoiceWindow()
    priority.end()
    priority.scope.removeAll()
    timer?.invalidate()
    timer = nil
    speech.stop()
    clearPresentation()
    if let desktop { Task { await desktop.stop() } }
    desktop = nil
    lesson?.close()
    lesson = nil
    link?.disconnect()
    link = nil
    enablingVoice = false
    microphone = false
    level = 0
    showingOptions = false
    expanded = true
    held = false
    adjusting = false
    teaching = true
    connecting = false
    remoteActive = false
    providerKey = ""
    modelID = ""
    sharesImages = false
    consent = nil
    review = nil
    choices = []
    accepted = []
    sliders = false
    plainText = false
    selected = ""
    secondary = ""
    selectedGrant = []
    currentWindow = ""
    transcript = ""
    draft.clear()
    activeScope = ""
    interval = Revision()
    sealed = nil
    pendingLeave = nil
    pendingCue = nil
    correction = nil
    phase = .disconnected
    unconfirmed = attempted
    detail = message
    headsetFeedback = false
    onAnnounce?(attempted.map { "Session closed. " + $0.notice } ?? "Session closed.")
    onResize?()
  }
}

/// One on-device question. This route never enables the companion's
/// microphone, forwards onset or partial speech, or submits on recognition.
extension Studio {
  private var questionScope: Bool {
    ready && link != nil && teaching && phase == .teaching
      && !currentWindow.isEmpty && !gate.active && !gate.paused && !gate.isHeld
      && !adjusting && !held && !showingOptions && practice == nil
      && guide == nil && review == nil && correction == nil && !draft.active
  }

  var canAskOnce: Bool {
    questionScope && !microphone && !enablingVoice && spokenQuestion == nil
  }

  private func matchesQuestion(_ question: SpokenQuestion) -> Bool {
    questionScope && spokenQuestion?.id == question.id && currentWindow == question.window
      && gate.fence == question.fence
  }

  /// No recording, permission request or speech transmission at reservation.
  func reserveQuestion() -> SpokenQuestion? {
    guard canAskOnce else { return nil }
    let question = SpokenQuestion(
      window: currentWindow, fence: gate.fence, opened: DispatchTime.now().uptimeNanoseconds)
    spokenQuestion = question
    voiceNotice = nil
    guideDraft = false
    return question
  }

  func askOnce() {
    guard let question = reserveQuestion() else { return }
    voiceToken = question.id
    enablingVoice = true
    Task { [weak self] in
      guard let self, voiceToken == question.id else { return }
      guard matchesQuestion(question) else {
        discardQuestion()
        return
      }
      do {
        #if DEBUG
          try beforeMicrophoneRequest?()
        #endif
        try await speech.start(gate)
        guard voiceToken == question.id else { return }
        guard matchesQuestion(question) else {
          discardQuestion()
          return
        }
        microphone = true
        enablingVoice = false
        spokenQuestion?.listen(at: DispatchTime.now().uptimeNanoseconds)
        questionTimer = Task { @MainActor [weak self] in
          do { try await Task.sleep(nanoseconds: SpokenQuestion.duration) } catch { return }
          guard !Task.isCancelled, let self, self.spokenQuestion?.id == question.id,
            self.spokenQuestion?.stage == .listening
          else { return }
          self.discardQuestion()
          self.voiceNotice = "Time’s up. Mic off. Try a shorter question or type."
        }
      } catch {
        if voiceToken == question.id {
          discardQuestion()
          let message = (error as? VoiceProblem ?? .device).message
          voiceNotice = message
          onAnnounce?(message)
        }
      }
    }
  }

  private func endQuestionAudio() {
    questionTimer?.cancel()
    questionTimer = nil
    voiceToken = UUID()
    voiceWindow.invalidate(at: DispatchTime.now().uptimeNanoseconds)
    if microphone || enablingVoice { speech.stop() }
    microphone = false
    enablingVoice = false
    level = 0
  }

  func discardQuestion() {
    guard spokenQuestion != nil else { return }
    endQuestionAudio()
    spokenQuestion = nil
  }

  private func receiveQuestion(_ words: Utterance) {
    guard var question = spokenQuestion, question.stage != .review else { return }
    let result = question.hear(
      id: words.id, revision: words.revision, start: words.start, end: words.end,
      final: words.final, text: words.text)
    switch result {
    case .stop: stop()
    case .pause: intervene("pause", ns: words.start)
    case .disconnect: disconnect()
    case .discard:
      discardQuestion()
      detail = "Mic off. No question sent."
    case .waiting:
      if matchesQuestion(question) { spokenQuestion = question } else { discardQuestion() }
    case .review: reviewQuestion(question)
    }
  }

  func reviewQuestion(_ question: SpokenQuestion) {
    guard spokenQuestion?.id == question.id else { return }
    guard matchesQuestion(question), question.stage == .review else {
      discardQuestion()
      return
    }
    endQuestionAudio()
    spokenQuestion = question
    announce("Mic off. Check your question before asking.")
  }

  func editQuestion(_ text: String, id: UUID) {
    guard let question = spokenQuestion, question.id == id, matchesQuestion(question) else {
      return
    }
    spokenQuestion?.edit(text)
  }

  func submitQuestion(_ id: UUID) {
    guard let question = spokenQuestion, question.id == id else { return }
    guard matchesQuestion(question) else {
      discardQuestion()
      return
    }
    guard !microphone, !enablingVoice, let value = question.reviewedRequest(for: id) else { return }
    spokenQuestion = nil
    voiceWindow.invalidate(at: DispatchTime.now().uptimeNanoseconds)
    gate.invalidate(pause: false)
    transcript = value
    link?.send(["type": "command", "text": value])
  }
}
