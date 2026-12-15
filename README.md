<h1 align="center">
  <img src="docs/media/cover.svg" alt="Tandem — Your desktop, in your words." width="100%">
</h1>

<p align="center"><strong>An open-source desktop assistant you can interrupt.</strong><br>
Ask it to find a control, show you a change, or move a slider until you say “there.”<br>
Use voice or text. Start offline. Bring your own model when you’re ready.</p>

<p align="center">
  <a href="#quickstart"><strong>Get started</strong></a> &nbsp; · &nbsp;
  <a href="#keep-the-color-undo-the-light">Watch 33 seconds</a> &nbsp; · &nbsp;
  <a href="#model-support">Choose a model</a> &nbsp; · &nbsp;
  <a href="docs/compare.md">Compare projects</a> &nbsp; · &nbsp;
  <a href="docs/experiments.md"><strong>Inside the lab</strong></a>
</p>

> **Source alpha** for [macOS 14+](macOS/README.md) and the [Linux practice desktop](docs/try.md). The first picture needs no account, model download, microphone or permission to control other apps.

## “Help me make it warmer, then bring out the colors.”

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/media/guide.png">
  <img src="docs/media/guide.gif" width="100%" alt="Tandem highlights Warmth in a lighthouse illustration. The user approves a one-step change, requests the next suggestion and separately approves Saturation. Stop stays in reach.">
</picture>

*Cove on Linux, driven by a keyboard and mouse test. Two separate approvals. The test [reopened the picture and checked the pixels](results/models/guide-take.json). [Still image](docs/media/guide.png) · [Try it yourself](docs/try.md#make-two-decisions-one-at-a-time)*

[**Inside the lab →**](docs/experiments.md) We interrupted 64 gestures, reopened 30 drawings and compared 1,500 rendered video frames. See which edits survived, where the guide guessed wrong and how to check the numbers yourself.

## Quickstart

Start with the lighthouse. Try a warmer sunset, turn up the light and undo just the light. You can walk away without saving anything.

* **Mac** · Get Xcode 16 or newer with command line tools, Git and [uv](https://docs.astral.sh/uv/). Open Xcode once to finish setup.
* **Linux** · Get Git, uv and the [practice packages](docs/testing.md#install-on-linux), including Xephyr for a graphical desktop. The picture and spreadsheet fit a 1280 × 720 screen. On a headless machine use `./start --test` instead.

```sh
git clone https://github.com/roshanr11/tandem.git
cd tandem
./start
```

Use the current `main` branch for the launcher and Mac fixes. The first run can download Python and locked dependencies. `./start --check` lists missing prerequisites without installing anything. Keep the checkout in place.

### Mac

1. Choose [**Try it here**](docs/media/mac-start.png). Type `Help me improve this picture`. Choose **Color intensity**, then move the highlighted slider yourself.
2. Choose **End guide** and **Enable picture edits**. Ask `Help me bring out the colors`. Try **Preview** and **Show current**. Choose **Apply once** if you like the change.
3. **Disconnect** resets the picture. To work on a file, try the included **Cove** editor or a [disposable TextEdit document](macOS/README.md#first-live-document).

[Mac setup and recovery](macOS/README.md) · [Which permissions do I need?](macOS/README.md#connect-to-a-window) · [Build and test results](docs/testing.md#macos)

### Linux

Choose **Connect**. Ask `How do I make it warmer?` and move the highlighted slider yourself. Press **F2** to return to the bar. **Alt+G** asks for guidance, **Alt+H** enables edits and **Escape twice** stops them. [Try the other lessons](docs/try.md)

Use `./start --sheet` for the [Gnumeric exercise](#how-do-i-add-these-up). Use `./start --test` for the automated picture lesson. It runs the editor in a private X11 display, reopens the saved file and checks the pixels.

## “Help me improve this picture.”

You don’t have to know what *saturation* means. Choose **Color intensity** and Tandem points to the slider that makes colors stronger or softer. Move it yourself. If you want help making the change, enable picture edits and ask **“Help me bring out the colors.”**

<p align="center">
  <a href="docs/media/mac-topics.png"><img width="48%" src="docs/media/mac-topics.png" alt="In a Mac practice picture, the guide asks what to change. Choose Color intensity, Light or dark, or Warm or cool."></a>
  &nbsp;
  <a href="docs/media/mac-picture.png"><img width="48%" src="docs/media/mac-picture.png" alt="With edits enabled, Tandem suggests raising Saturation from zero to one. Preview and Apply once are separate controls."></a>
</p>

*Two moments in the [Mac picture lesson](macOS/README.md#start-inside-tandem), rendered by the app’s SwiftUI tests. Picking a topic only highlights a control.*

[See a preview beside the original](macOS/README.md#compare-before-applying) · [Preview what you saw at “there”](macOS/README.md#compare-after-stopping) · [Rehearse Stop with no document connected](macOS/README.md#check-voice)

<details>
<summary><strong>Prefer speaking? Review one question with the mic off</strong></summary>

In Mac teaching mode, choose **Ask by voice**. Say “How do I make the picture warmer?” When the microphone turns off, edit any misheard words. Choose **Ask** to get a hint or **Discard** to leave it there.

<p align="center">
  <a href="docs/media/mac-question.png"><img width="490" src="docs/media/mac-question.png" alt="Mac teaching mode with the microphone off. The editable question asks how to make the picture warmer. Discard and Ask are separate buttons."></a>
</p>

*The Mac test supplied a transcript. Microphone and live recognition still need testing on physical hardware.* [Voice walkthrough](macOS/README.md#ask-by-voice-and-review-the-words)

</details>

### Try it in your own words

| You say | What happens |
| --- | --- |
| **“The picture looks too dark.”** | [A hint points to Exposure](docs/media/hint.png). The slider stays put, even with edits enabled. |
| **“How do I make it warmer?”** | A cue points to Warmth. Ask “What does this do?” or move it yourself and see what changed. |
| **“Where can I select everything?”** | In TextEdit, [search by what you want to do](macOS/README.md#search-the-front-apps-menus). Tandem can show **Edit → Select All** without opening a menu or starting a session. |
| **“How do I add these up?”** | [Find ∑ in a spreadsheet](#how-do-i-add-these-up). The guide sees toolbar names and menu headings. You choose the cells and enter the formula. |
| **“Help me bring out the colors.”** | With edits enabled, you get a specific suggestion. Check the value, apply it once or do it yourself. |
| **“Raise saturation slowly.”** | A direct command moves the slider while you watch. Say “There” when it looks right. If it goes too far, [pick a reading](docs/try.md#which-value-looked-right) or keep the result. |
| **“Undo just exposure.”** | Restore a previous change to the light. Keep the color. Say “My turn” to take it from here. |

## Keep the color. Undo the light.

[![Inkscape on Linux with the selected sun’s Saturation control highlighted by Tandem. Open the 33-second video.](docs/media/inkscape.png)](https://github.com/roshanr11/tandem/raw/refs/heads/main/docs/media/Tandem-Inkscape.mp4)

[**Watch the uncut Inkscape edit**](https://github.com/roshanr11/tandem/raw/refs/heads/main/docs/media/Tandem-Inkscape.mp4) · [Captions](docs/media/Tandem-Inkscape.vtt) · [Independent checks](results/control/tandem-take.json)

The voice is synthetic. Local Vosk recognition drives an unmodified Inkscape on Linux. Listen for “there” at 11 seconds. The slider settles one step late. “Back to cue” requests a new change to the earlier value. Later the speaker restores just the lightness. The still above is from a separate keyboard run.

<details>
<summary><strong>What if “there” lands between two values?</strong></summary>

![Tandem stopped at Saturation 3. The bar offers Earlier 1, Later 2 and Keep 3.](docs/media/readings.png)

In this [Linux test](results/control/readings.json), the cue fell between two readings and the slider reached a third. **Earlier** and **Later** each request a fresh, checked edit. **Keep** leaves the slider alone. [Try the controls](docs/try.md#which-value-looked-right)

</details>

### From a drawing to a film

![A sunset scene in Kdenlive. Tandem outlines Saturation at 1.15 and reports that Exposure was restored. The bar says Your turn.](docs/media/kdenlive.png)

In Kdenlive, the figure above is where Tandem hands the clip back. A test participant saved the project. A separate check [rendered and compared 300 frames](docs/testing.md#ordinary-editors). The reader depends on this layout and version.

### “How do I add these up?”

You know what you need from the spreadsheet. You don’t know that the little **∑** means **Sum**.

[![A Gnumeric worksheet with a blank total under Baskets sold. Tandem outlines the ∑ button, labels it Sum and explains how to select the five numbers.](docs/media/sheet-sum.png)](docs/media/sheet-sum.png)

In this Linux lesson, Tandem can read toolbar names and menu headings. It has no view of the cells and no way to click the button. **Disconnect** leaves the instructions on screen so you can finish on your own.

[Try the lesson](docs/try.md#total-a-column-in-gnumeric) · [See the finished sheet](docs/media/sheet-finished.png) · [How the test verified 102 baskets](docs/testing.md#who-entered-the-formula) · [Compare 48 questions](docs/models.md#asking-for-help-in-a-real-spreadsheet)

<details>
<summary><strong>Try a different task · navigate a reef with the arrow keys</strong></summary>

![A sailboat in Night Passage with one square highlighted. The cue reads Down to A5.](docs/media/passage.png)

Run `./scripts/studio --passage` on Linux. Ask for the next move, follow the cue yourself or grant arrow keys for a course to the beacon. This original practice game uses a dedicated local planner. It tests interruptions when the app exposes its state through pixels.

</details>

## Why Tandem?

Someone editing a clip knows when the light looks right. Someone who can’t reach a slider still deserves to make that call.

[Skydive](https://openai.com/index/meet-skydive/) inspired the interaction. The [open Codex harness](https://github.com/openai/codex) inspired a way to build it. In a tandem jump, two people make the descent together. Here, the person at the computer chooses what to share, which model to involve and how much help to accept.

You can read the rules, run inference locally, replace a planner and replay a mistake. That makes it possible to study a question we care about. **When someone changes their mind, how much work does it take to get back to what they meant?**

## What is verified?

| Status | Scope |
| --- | --- |
| **Mac** | Built and tested on hosted Macs. In-app picture edits without desktop permissions, disconnected voice preview, live TextEdit teaching and insertion, independent Cove editor, takeover callback, resume and disconnect. [Evidence and failures](docs/testing.md#macos) |
| **Linux** | Guide, approve and reopen a picture in Cove. Find tools in Gnumeric, Mousepad and Thunar. [Distinguish a layer from the image in GIMP](docs/testing.md#the-same-command-in-two-menus). Write across two Mousepad windows. Adjust color in Inkscape and grade a clip in Kdenlive. Specific versions and layouts. |
| **Controlled studies** | Streaming speech from synthetic and public recordings, local model inference, interventions, selective correction, SDK and protocol tests. |
| **Experimental** | Layout-specific pixel readers, short gestures, inferred positions and approval tests with inert destinations. |
| **Open work** | Physical speech and switch testing, evaluation with people who rely on accessible input, more apps, Windows and native Wayland hosts. |

**Can I ask about any task?** Describe your goal in the selected window. A model can suggest a next step for unfamiliar software. A cue may be wrong. Automatic changes need a supported action, permission and a target Tandem can verify. The assistant can ask a question or hand the task back. [Current boundaries](SECURITY.md) · [Tandem, Freefall and Opensky](docs/compare.md)

## Model support

Start with the built-in commands, point Tandem at a compatible server, or write an adapter. A model proposes one step at a time. It gets no keyboard, pointer or approval token.

**Already running a model?** In Mac settings, choose a local server and [list its models](docs/models.md#list-models-on-this-computer). Pick one and try it on a sample before sharing a window. You can also type a model ID.

| Planner or component | What it uses | Evidence |
| --- | --- | --- |
| **Local commands** · default | English instructions and visible names. No weights | Real desktop tests |
| **llama.cpp** · Qwen3-VL 2B Q4 | Private Unix socket. Labels, JPEGs, or a small selector for teaching | CPU inference with IP disabled |
| **Ollama** · Qwen3-VL 4B Q4 | Loopback server. Labels or images | CPU inference |
| **Chat Completions** | Your model ID and full endpoint. Schema, JSON or prompt output. Images opt-in | Real local inference over a Unix socket and local protocol tests |
| **Anthropic Messages · OpenRouter** | Key, model ID, instructions and labels. Images opt-in | Local protocol tests |
| **OpenAI Responses · Gemini Live** | Key, selected images and instructions. Optional SDK audio with Gemini | Local protocol tests |
| **Speech** | On-device US English on Mac. Vosk 16 kHz mono on Linux | Vosk with synthetic and recorded audio. Live human speech unverified |
| **Dexter-1 0.8B** | Optional pointer worker with pixels and pointer history | CPU predictions missed the deadline in 24/24 trials. Off by default |

[Configure your model](docs/models.md#bring-your-own-model) · [Adapter interface](CONTRIBUTING.md#add-a-planner) · [All profiles](configs)

Hosted providers have not been tested with paid requests. A provider may charge for usage and retain submitted data. No subscription entitlement is assumed.

## How it works

```mermaid
flowchart TD
  U[Voice or text] --> S[Session and timeline]
  W[Selected window] --> O[Frames or control names]
  O --> S
  S --> P[Local or remote model adapter]
  P -->|One proposal| G[Grounding and local policy]
  G -->|Teach| C[On-screen cue]
  G -->|Preview| R[Your decision]
  R -->|Apply once| D[Dispatch gate]
  G -->|Authorized command| D
  U -->|Stop or hold| D
  W -->|User takeover| D
  D --> H[Native host]
  H --> W
  O --> V[Verify effect]
  V --> S
```

**The model-agnostic harness** lives in the `aftertouch` Python package. Implement the [planner interface](CONTRIBUTING.md#add-a-planner) to try another model while keeping the same policy, stop gate and evaluator. A new desktop host can connect through the [native protocol](docs/protocol.md).

**Try a planner swap.** Run `./scripts/check-planner` with uv on Mac or Linux. It builds Tandem, installs [a separate teaching planner](examples/marker) in a temporary environment and checks seven requests. No desktop connection, model weights or account needed.

Observation continues while the planner is busy. The host checks the grant, target, value, timing and current session before posting input. An interruption invalidates old work. An **Apply once** decision belongs to one observed state and expires. The next step needs a new decision.

On supported moving controls, sound onset can hold the gesture locally before the recognizer has a complete word. Tandem compares the samples near “there” with the settled value. Asking for an earlier value starts a new, verified edit. Automatic correction is limited to explicitly configured disposable tasks with agreeing samples.

[Architecture](docs/architecture.md) · [Wire protocol](docs/protocol.md) · [Python example](examples/session.py) · [Write an independent evaluator](docs/peer.md)

## What we measured

[![Delayed pixel checks. 46 of 48 originally posted task input after a stop signal. After the fix, none did.](docs/media/stop.svg)](docs/experiments.md#what-happens-when-i-interrupt)

**We found a bug by making the desktop slower.** While a pixel check held a lock, Stop could get stuck behind it. We moved that check outside the final decision and replayed the same 48 delays. [Read the experiment and its rerun](docs/experiments.md) · [Recompute 47 measurements and three charts](docs/experiments.md#check-the-numbers)

**Stop and cleanup are different events.** In a [64-trial Linux rerun](results/control/brake-refresh.json), the time from receiving an injected desktop intervention to blocking new task input was **1.58 ms at p95**. No stale task input was posted. All 32 drags needed a release, and 31 drops became visible after acknowledgment. Stop cannot recall an event already posted.

**Which color would you keep?** A slider reached 3 before “there”. The last completed preview showed 2. [Replay those 12 milliseconds](docs/experiments.md#what-was-on-the-picture-when-i-said-there).

**What if you change your mind?** We switched the recipient while an approval was open. In 40 of 80 trials we switched it back. Every old approval stayed invalid. A separate program checked the practice outbox. [See these and 160 other tests of intent](docs/experiments.md#what-if-i-change-my-mind).

| Measurement | Median | p95 |
| --- | ---: | ---: |
| Actionable words to first cue | 113 ms | 146 ms |
| Window capture | 25.1 ms | 51.4 ms |
| OS post | 1.95 ms | 8.50 ms |
| Verified completion | 2.55 s | 2.83 s |

These timings are for the prepared variant in [100 paired GUI trials](results/slider/paired4.json) with a delayed **simulated planner** on a Linux AMD EPYC 9V74 host with a four-core quota. The serial version finished exactly 17/20 times. Concurrent observation and draft reuse each reached 20/20 in this task. In [another 100 trials on new examples](docs/experiments.md#what-makes-a-cue-feel-immediate) the prepared path finished 20/20 again. Its median first cue took 157 ms.

* **Real inference.** The [local label guide](docs/models.md) took a median 1.39 s per model request. In a separate [40-request development set](results/models/suggestions.json), a 2B model matched 17/18 edit suggestions, 9/9 cues and 13/13 cases where it should hold back. Those are synthetic control lists. On [20 different requests](docs/models.md#finding-a-tool-in-unfamiliar-software) the model misdirected three cues and missed one. [Real editor trials](results/models/guide-review.json) also check saved pixels.
* **Speech.** In [20 synthetic speech runs](results/speech/inkscape-lightness.json), sound onset to hold was 20.6 ms at p95. Recognizing the word took 1.09 s at p95. Five edits needed correction. A [virtual microphone follow-up](results/speech/loopback-brief.json) finished exactly 16/20 times.
* **Cost.** Local runs incurred no provider charges. Hardware and electricity still cost money. [Methods, hardware and failures](docs/testing.md)

## Safety and privacy

Start disconnected. Select disposable windows and keep a second way to stop within reach. Screen access, Accessibility, editing and the microphone are separate choices. Some system permissions cover more than the selected window. Remote profiles require a sharing decision. Labels and transcripts can also contain private information.

**Stop** blocks new task input locally. An event already posted can still take effect. In the control session, press Escape twice or use the configured Mac switch. While listening, you can also say “stop”. **Disconnect** ends the grant. Check for a partial edit before you resume. Keep sensitive apps, permission dialogs and real accounts out of scope.

The runtime does not save a default archive of screens, transcripts or audio. A trusted SDK caller can receive sensitive events. Avoid logging them. [Security and disclosure](SECURITY.md)

## Build with us

**What did you want to say?** If you had to learn a control’s name before Tandem could help, [tell us the phrase you tried](https://github.com/roshanr11/tandem/issues/new?template=interaction.yml). A made-up example is enough. Leave out screenshots, recordings and private details.

[Report a reproducible problem](https://github.com/roshanr11/tandem/issues/new?template=reproduce.yml) · [Report a safety concern privately](SECURITY.md) · [Add a planner](CONTRIBUTING.md#add-a-planner)

We’re especially interested in accessible input, new adapters, faster local inference, independent effect checks and desktop hosts that preserve interruption.

Does a teaching cue help someone complete the next edit alone? How often does the system interrupt a wanted action? The harness records requests, dispatches and verified outcomes separately to support work on human intervention, multimodal grounding and model-independent safety. Open-weight activation monitoring is a research direction.

[Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md) · [Changes](CHANGELOG.md) · [Design decisions](docs/decisions.md) · [Screenshots and artwork](docs/media-kit.md)

Original work is [Apache-2.0](LICENSE). Thanks to the teams behind Skydive, Codex, Steelman Labs Dexter and the [open projects that informed Tandem](docs/credits.md). Tandem is independent of OpenAI and Steelman Labs.
