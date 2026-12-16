import XCTest

@testable import BarCore

final class VoiceTests: XCTestCase {
  func testListeningFailureBlocksPendingInputWhileAudioCloses() throws {
    let inputs: [(Authority, Stroke)] = [
      (.slider, Stroke(kind: "set", value: 1)),
      (.plainText, Stroke(kind: "text", text: "Z")),
      (.plainText, Stroke(kind: "key", keys: ["cmd", "down"])),
      (.focus, Stroke(kind: "focus")),
    ]
    for issue: VoiceProblem in [.lostInput, .stalled, .device, .recognition] {
      for (grant, stroke) in inputs {
        let label = "\(issue) during \(stroke.kind)"
        // Keep the clock fixed so expiry cannot make an unsafe order pass.
        let gate = Interlock(now: { 100 })
        try gate.connect(windows: ["practice"], authority: grant)
        gate.runtimeEpoch(2, blocked: false)
        func request(_ serial: Int) -> Submission {
          Submission(
            window: "practice", frame: serial, serial: serial, epoch: 2, fence: gate.fence,
            expires: 110, ref: "selected", stroke: stroke)
        }
        var initial = 0
        try gate.commit(request(1)) { initial += 1 }
        XCTAssertEqual(initial, 1, label)
        let queued = request(2)
        let closing = DispatchSemaphore(value: 0)
        let finished = DispatchSemaphore(value: 0)
        DispatchQueue.global().async {
          defer { finished.signal() }
          guard closing.wait(timeout: .now() + 2) == .success else {
            return XCTFail("Cleanup never started. \(label)")
          }
          do {
            try gate.commit(queued) { XCTFail("Writer entered. \(label)") }
            XCTFail("Pending input accepted. \(label)")
          } catch FlowError.stale {} catch { XCTFail("Unexpected refusal. \(label)") }
        }
        var closed = false
        var reports: [VoiceProblem] = []
        issue.endListening(
          gate: gate,
          stop: {
            // Closing waits on the attempted write, never on a guessed sleep.
            closing.signal()
            XCTAssertEqual(finished.wait(timeout: .now() + 2), .success, label)
            closed = true
          },
          notify: {
            XCTAssertTrue(closed, label)
            reports.append($0)
          })
        XCTAssertTrue(gate.paused, label)
        XCTAssertEqual(reports, [issue], label)
        gate.resume()
        gate.runtimeEpoch(3, blocked: false)
        XCTAssertThrowsError(try gate.commit(queued) { XCTFail(label) })
      }
    }
  }

  func testNegativeSurvivesPausesRevisionsAndEvenAnOldAddress() {
    for fragment in ["Tandem, don’t", "Tandem, never", "Wait", "no", "do not", "without"] {
      var window = VoiceWindow()
      func heard(_ text: String, id: String = "new", start: UInt64 = 100, final: Bool = true)
        -> VoiceWindow.Handling
      {
        window.review(
          text, id: id, start: start, final: final,
          cue: LocalCue.from(text, moving: true), held: false)
      }
      XCTAssertEqual(heard(fragment, id: "first", final: false), .repeatAddress)
      XCTAssertEqual(heard("Tandem, raise exposure", id: "first"), .repeatAddress)
      window.invalidate(at: 50)
      XCTAssertEqual(heard("Tandem, raise exposure", id: "old", start: 20), .reject)
      for phrase in ["stop", "right there", "cancel", "pause", "disconnect", "Tandem, stop now"] {
        XCTAssertEqual(heard(phrase, id: "brake"), .accept)
      }
      for phrase in ["resume now", "a bit more", "raise saturation", "undo just that"] {
        XCTAssertEqual(heard(phrase), .repeatAddress)
      }
      XCTAssertEqual(heard("Tandem, raise saturation", id: "fresh", final: false), .accept)
      XCTAssertEqual(heard("resume now", id: "other"), .repeatAddress)
      XCTAssertEqual(heard("Tandem, raise saturation", id: "fresh"), .accept)
      XCTAssertEqual(heard("a bit more", id: "later"), .accept)
    }
  }

  func testIncompleteNameCannotStartAnEdit() {
    for phrase in ["Tandem", "Hey Tandem", "Tandem gold"] {
      var window = VoiceWindow()
      XCTAssertEqual(
        window.review(phrase, id: "first", start: 10, final: true, cue: .none, held: false),
        .repeatAddress)
      XCTAssertEqual(
        window.review(
          "raise exposure", id: "two", start: 2_000_000_000, final: true, cue: .none, held: false),
        .repeatAddress)
      window.forgetSequence()
      XCTAssertEqual(
        window.review(
          "raise exposure", id: "three", start: 3_000_000_000, final: true, cue: .none, held: false),
        .accept)
    }
  }

  func testEditingMustBeIntentional() {
    var draft = Composition()
    XCTAssertFalse(draft.canSubmit)
    XCTAssertTrue(draft.correct("Type: Lake"))
    XCTAssertTrue(draft.unchanged)
    XCTAssertFalse(draft.canSubmit)
    XCTAssertFalse(draft.edit(""))
    XCTAssertFalse(draft.correct("something else"))
    XCTAssertFalse(draft.edit("Type: Lake  "))
    XCTAssertFalse(draft.canSubmit)
    XCTAssertFalse(draft.edit("Type: lake"))
    XCTAssertTrue(draft.canSubmit)
    draft.clear()
    XCTAssertFalse(draft.active)
    XCTAssertTrue(draft.edit("There"))
    XCTAssertTrue(draft.canSubmit)
    XCTAssertFalse(draft.edit(String(repeating: "é", count: 4097)))
    XCTAssertFalse(draft.canSubmit)
    XCTAssertTrue(draft.tooLong)
    XCTAssertFalse(draft.edit(""))
    XCTAssertFalse(draft.active)
    XCTAssertTrue(draft.edit("There"))
  }

  func testOnlyBrakesWhileTyping() {
    let window = VoiceWindow()
    for phrase in ["disconnect", "there", "stop now", "cancel", "pause"] {
      XCTAssertEqual(
        window.evaluate(
          phrase, start: 1, final: true,
          cue: LocalCue.from(phrase, moving: true), held: true, composing: true), .accept)
    }
    for phrase in ["resume now", "a bit more", "Tandem raise exposure", "go faster"] {
      XCTAssertEqual(
        window.evaluate(
          phrase, start: 1, final: true,
          cue: LocalCue.from(phrase, moving: true), held: true, composing: true), .reject)
    }
  }

  func testWakePhraseKeepsExactPayload() {
    let line = " Hey  TANDEM,  Type: Jane, Jo, and Héloïse."
    XCTAssertTrue(LocalCue.named(line))
    XCTAssertFalse(LocalCue.named("tandems on the line"))
    XCTAssertEqual(LocalCue.canonicalName(line), "Tandem Type: Jane, Jo, and Héloïse.")
    XCTAssertEqual(LocalCue.from("hey tandem, please stop", moving: true), .stop)
    XCTAssertEqual(LocalCue.from("hey tandem, type stop", moving: true), .none)
    XCTAssertEqual(LocalCue.from("Tandem,Resume now", moving: false), .resume)
  }

  func testVetoDuringFinalAndNeverForwardTheTail() {
    for delay: UInt64 in [1, 20_000_000, 300_000_000, 1_900_000_000] {
      var b = SpeechBoundary(start: 0)
      XCTAssertEqual(b.sample(at: 20_000_000, voiced: true), .append)
      XCTAssertEqual(b.sample(at: 499_999_999, voiced: false), .append)
      XCTAssertEqual(b.sample(at: 500_000_000, voiced: false), .finish)
      let collision = 500_000_000 + delay
      XCTAssertEqual(b.sample(at: collision, voiced: true), .interrupt)
      XCTAssertTrue(b.interrupted)
      XCTAssertEqual(b.sample(at: collision + 2, voiced: true), .discard)
      b.rotate(at: collision + 3)
      XCTAssertFalse(b.interrupted)
      XCTAssertEqual(b.sample(at: collision + 100_000_000, voiced: true), .discard)
      XCTAssertEqual(b.sample(at: collision + 560_000_000, voiced: false), .discard)
      XCTAssertEqual(b.sample(at: collision + 640_000_000, voiced: true), .discard)
      XCTAssertEqual(b.sample(at: collision + 1_120_000_000, voiced: false), .discard)
      XCTAssertEqual(b.sample(at: collision + 1_140_000_000, voiced: true), .append)
    }
  }

  func testNoStallingOnSilenceOrUnboundedUtterances() {
    var b = SpeechBoundary(start: 0)
    XCTAssertEqual(b.sample(at: 15_000_000_000, voiced: false), .finish)
    XCTAssertEqual(b.sample(at: 15_020_000_000, voiced: false), .discard)
    b.rotate(at: 15_040_000_000)
    XCTAssertEqual(b.sample(at: 15_060_000_000, voiced: true), .append)
    XCTAssertEqual(b.sample(at: 15_540_000_000, voiced: false), .finish)
    b.rotate(at: 15_640_000_000)
    XCTAssertEqual(b.sample(at: 30_600_000_000, voiced: true), .append)
    XCTAssertEqual(b.sample(at: 30_640_000_000, voiced: false), .interrupt)
    XCTAssertTrue(b.interrupted)
  }

  func testWaitForRealInput() {
    var timing = AudioContinuity(start: 42)
    XCTAssertEqual(timing.status(at: 1_900_000_042), .starting)
    XCTAssertEqual(timing.status(at: 2_000_000_043), .noInput)
    timing.packet(at: 175, last: false)
    XCTAssertEqual(timing.status(at: 175), .receiving)
    XCTAssertEqual(timing.status(at: 650_000_176), .lostInput)
    XCTAssertEqual(timing.status(at: 12), .lostInput)
  }

  func testSilenceAndBlockedFinalRecognition() {
    var timing = AudioContinuity(start: 0)
    for i in 1...150 {
      let now = UInt64(i) * 100_000_000
      timing.packet(at: now, last: false)
      XCTAssertEqual(timing.status(at: now + 5), .receiving)
    }
    timing.packet(at: 15_010_000_000, last: true)
    XCTAssertEqual(timing.status(at: 16_910_000_000), .finalizing)
    timing.packet(at: 17_000_000_000, last: false)
    XCTAssertEqual(timing.status(at: 17_011_000_000), .stalled)
  }

  func testFreshAndAddressedResume() {
    var window = VoiceWindow()
    window.invalidate(at: 100)
    window.invalidate(at: 80)
    func evaluate(_ words: String, _ time: UInt64, final: Bool = true, held: Bool = false)
      -> VoiceWindow.Handling
    {
      window.evaluate(
        words, start: time, final: final,
        cue: LocalCue.from(words, moving: true), held: held)
    }
    XCTAssertEqual(evaluate("resume now", 80), .reject)
    XCTAssertEqual(evaluate("keep going", 80), .reject)
    XCTAssertEqual(evaluate("stop", 80), .accept)
    XCTAssertEqual(evaluate("resume", 101), .repeatResume)
    for token in ["up", "less", "more", "undo", "down", "lower", "faster"] {
      XCTAssertEqual(evaluate(token, 101), .repeatPhrase)
      XCTAssertEqual(evaluate("Tandem, " + token, 101), .accept)
    }
    for phrase in ["disconnect", "mute", "pause", "cancel", "go faster", "a bit more"] {
      XCTAssertEqual(evaluate(phrase, 101), .accept)
    }
    XCTAssertEqual(evaluate("Tandem, resume", 101), .accept)
    XCTAssertEqual(evaluate("resume now", 101), .accept)
    XCTAssertEqual(evaluate("right there", 101, final: false, held: true), .hold)
    XCTAssertEqual(evaluate("right there", 101, final: false), .accept)
    XCTAssertEqual(evaluate("right there", 101, held: true), .accept)
    XCTAssertEqual(evaluate("there", 101, final: false, held: true), .accept)
  }
}

extension VoiceTests {
  func testSpeechErrorCanNeverForwardTextOrPromoteAnEarlierRevision() {
    for final in [false, true] {
      for ending in [false, true] {
        for sound in [false, true] {
          for revised in [false, true] {
            for held in [false, true] {
              for words in [false, true] {
                let result = SpeechResult.decide(
                  hasWords: words, final: final, error: true, ending: ending, heardSound: sound,
                  revised: revised, held: held)
                let quiet = ending && !sound && !words && !revised && !held
                XCTAssertEqual(result, quiet ? .quiet : .failed)
              }
            }
          }
        }
      }
    }
  }

  func testQuietMicrophoneAndUnclearSpeechAreDifferentFromADecoderFailure() {
    func classify(
      _ words: Bool = false, final: Bool = true, closing: Bool = true,
      heard: Bool = false, revised: Bool = false, held: Bool = false
    ) -> SpeechResult {
      SpeechResult.decide(
        hasWords: words, final: final, error: false, ending: closing,
        heardSound: heard, revised: revised, held: held)
    }
    XCTAssertEqual(classify(), .quiet)
    XCTAssertEqual(classify(heard: true), .unclear)
    XCTAssertEqual(classify(revised: true), .unclear)
    XCTAssertEqual(classify(held: true), .unclear)
    XCTAssertEqual(classify(closing: false, heard: true), .failed)
    XCTAssertEqual(classify(final: false, closing: false, heard: true), .wait)
    XCTAssertEqual(classify(true, final: false), .words)
    XCTAssertEqual(classify(true, revised: true), .words)
    XCTAssertNotEqual(VoiceProblem.recognition.message, VoiceProblem.lostInput.message)
    XCTAssertNotEqual(VoiceProblem.recognition.message, VoiceProblem.noInput.message)
  }
}
