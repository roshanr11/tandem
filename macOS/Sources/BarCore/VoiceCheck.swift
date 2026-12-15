import Foundation

/// A rehearsal has no session, host, planner or dispatch callback. It can
/// only advance a prompt or finish. The owning panel drops it on exit.
public struct VoiceCheck {
  public enum Step: Int, CaseIterable {
    case address, there, stop, resume, leave
  }
  public enum Result: Equatable {
    case listening, repeatStep, next, finished, closed
  }

  public private(set) var step: Step = .address
  public private(set) var text = ""
  public private(set) var retry = false
  private var interval = Revision()
  private let handsFree: Bool

  public init(handsFree: Bool) { self.handsFree = handsFree }

  public var phrase: String { prompt(for: step) }
  public var phrases: [String] { Step.allCases.map { prompt(for: $0) } }

  private func prompt(for step: Step) -> String {
    switch step {
    case .address: return handsFree ? "Show me saturation" : "Tandem, show me saturation"
    case .there: return "Right there"
    case .stop: return "Stop"
    case .resume: return handsFree ? "Resume now" : "Tandem, resume now"
    case .leave: return "Disconnect"
    }
  }

  public var explanation: String {
    switch step {
    case .address: return handsFree ? "A request without my name." : "Start a request with my name."
    case .there: return "Hold the setting you see as it changes."
    case .stop: return "Pause all control. The mic stays on."
    case .resume: return "Continue listening for a new request. Old edits stay stopped."
    case .leave: return "End the session and turn off the mic."
    }
  }

  public mutating func overlap() {
    text = ""
    retry = true
  }

  public mutating func hear(id: String, revision: Int, text words: String, final: Bool) -> Result {
    guard interval.apply(id: id, revision: revision, text: words, final: final) else {
      return .listening
    }
    text = String(words.prefix(220))
    guard final else { return .listening }
    let cue = LocalCue.from(words, moving: true)
    let bare = LocalCue.bare(words)
    if cue == .disconnect { return step == .leave ? .finished : .closed }
    if bare == "mute" || cue == .cancel { return .closed }
    let addressed = handsFree || LocalCue.named(words)
    let matched: Bool
    switch step {
    case .address: matched = addressed && bare == "show me saturation"
    case .there: matched = cue == .there
    case .stop: matched = cue == .stop || cue == .pause
    case .resume: matched = addressed && cue == .resume && bare != "resume"
    case .leave: matched = false
    }
    retry = !matched
    guard matched, let next = Step(rawValue: step.rawValue + 1) else { return .repeatStep }
    step = next
    return .next
  }
}

/// A read-only explanation of macOS permissions. It is never sufficient
/// to start recording. The voice engine still requests each permission.
public struct VoiceReadiness: Equatable {
  public enum Access: String, Equatable, CaseIterable {
    case allowed = "Allowed"
    case firstUse = "Ask when you start"
    case denied = "Off in System Settings"
    case restricted = "Restricted on this Mac"

    var available: Bool { self == .allowed || self == .firstUse }
  }
  public let speech: Access
  public let microphone: Access

  public init(speech: Access, microphone: Access) {
    self.speech = speech
    self.microphone = microphone
  }

  public var canAsk: Bool { speech.available && microphone.available }

  public var note: String {
    if speech == .restricted || microphone == .restricted {
      return "Voice is restricted on this Mac. You can still use the keyboard."
    }
    if !canAsk {
      let section = speech == .denied ? "Speech Recognition" : "Microphone"
      return "Allow Tandem in System Settings → Privacy & Security → \(section), then check again."
    }
    if speech == .firstUse || microphone == .firstUse {
      return "macOS will ask for any missing permissions. You can decline and keep typing."
    }
    return "The mic stays off until you choose Start listening."
  }
}
