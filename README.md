<p align="center"><img alt="" width="72" src="docs/media/tandem.svg"></p>
<h1 align="center">Tandem</h1>
<p align="center"><strong>Any model. Your computer. You steer.</strong></p>
<p align="center">An open-source, model-agnostic harness for real-time computer use.</p>
<p align="center"><a href="#quickstart">Quickstart</a> · <a href="macOS/README.md">Mac</a> · <a href="docs/try.md">Five demos</a> · <a href="docs/models.md">Models</a> · <a href="docs/testing.md">Results</a> · <a href="CONTRIBUTING.md">Contribute</a></p>

> **Experimental alpha · v0.1.0-alpha.1**
> The Linux lab has driven real applications on private displays. The native Mac client needs its first build and permission tests on a Mac. Start with disposable work. Keep another way to stop available.

“Show me saturation.” A cue appears over the control. “Turn it up slowly.” Watch the picture change. “There.” Try a little more light, then undo just the light. The color stays.

**[Watch the uncut 33-second demo](https://github.com/roshanr11/tandem/raw/refs/heads/main/docs/media/Tandem-Inkscape.mp4)** · [Captions](docs/media/Tandem-Inkscape.vtt) · [What the scorer saw](results/control/tandem-take.json)

The clip uses synthetic speech with real local Vosk recognition and an unmodified Inkscape. The slider settles one step late. Listen for “back to cue.”

![Tandem teaching in an unmodified Inkscape window. A mint outline points to the selected sun’s saturation field. The control bar below the art offers Allow edits and Stop.](docs/media/inkscape.png)

*An actual keyboard-driven run in Inkscape 1.4 on Linux. The artwork is generated locally. The cue lives outside the document. [Try this edit](docs/try.md#record-a-30-to-60-second-take).*

## Why Tandem?

Trying something and changing your mind is how a lot of creative work gets done. A person who cannot reach a slider should still get to decide when the light looks right.

OpenAI’s Skydive demonstration inspired the interaction. The open Codex harness inspired the architecture. In a tandem jump, two people take the same journey. Here the person at the computer chooses the destination, the model and how much help to accept.

The layer that sees a window, interprets a request and can move a pointer deserves scrutiny. You can read the rules, keep inference local, replace one component, or replay a failure. Accessibility and agency are design goals. Tests with synthetic speech cannot tell us how well this works for people who rely on assistive input.

## What works today?

| Status | Scope |
| --- | --- |
| **Verified on Linux** | Private X11 sessions, teaching cues, typed input, a local stop path, bounded changes, selective restore, user takeover, handoff, save and reopen checks. Two Mousepad windows, Inkscape color edits and Kdenlive clip grading were exercised in ordinary applications. |
| **Verified under test conditions** | Vosk streaming recognition with synthetic and public recordings, keyboard/voice transitions, local model inference, a Python SDK, a child-process protocol and independent scoring. No human microphone or accessibility validation. |
| **Experimental** | Numeric and pixel readers for specific layouts, short gestures, speech timing, local pointer predictions and inert review fixtures. A wrong or ambiguous reading can stop the session. |
| **Implemented, awaiting hardware or service tests** | macOS 14+ bar, ScreenCaptureKit, Apple Speech, Accessibility and global shortcuts. OpenAI Responses and Gemini Live passed local transport tests only. |
| **Future** | Broader application coverage, an evaluated accessible workflow on physical devices, Windows and native Wayland hosts. |

## Quickstart

**Mac users** need macOS 14 or newer, Xcode 16+ selected with its command line tools, and [uv](https://docs.astral.sh/uv/). Start with **Local commands**. No API key, model download or subscription is needed. The build runs tests and creates an ad-hoc signed development app. Keep the checkout in place.

```sh
git clone https://github.com/roshanr11/tandem.git
cd tandem
UV_PYTHON=3.12 ./macOS/build
open macOS/.build/Tandem.app
```

If using a source archive, start in its extracted directory and run the last two commands. Try **Check voice** before sharing a window. [Mac setup, permissions, recovery and removal](macOS/README.md).

**Linux users** can run the most tested path headlessly. With Python 3.12, uv and [these system packages](docs/testing.md#install-on-linux), run in the checkout root

```sh
uv sync --locked --python 3.12 --extra x11 --extra lab
./scripts/offline ./demo
```

The editor, OS events and file checks are real. The demo simulates the planner and speech timing. The IP filter denies new IPv4/IPv6 sockets. On a graphical desktop with Xephyr, run `./scripts/studio`. Connect to teach, press F2 to type, use Alt+H to allow edits, and press Escape twice to stop. [Practice with real editors and optional local speech](docs/try.md).

## How it works

```mermaid
flowchart LR
  U[Voice or text] --> S[Session and timeline]
  W[Selected window] --> O[Frames and accessibility]
  O --> S
  S --> P[Planner adapter]
  P -->|One proposal| G[Grounding and local policy]
  G -->|Teach| C[Click-through cue]
  G -->|Needs review| R[Local decision]
  R -->|Bound to this effect| D
  G -->|Allowed| D[Dispatch gate]
  U -->|Stop or hold| D
  W -->|User takeover| D
  D --> H[Trusted OS host]
  H --> W
  O --> V[Verify effect]
  V --> S
```

A local session keeps observing while the model is busy. A stable partial phrase can produce a hint. Committed edits require a complete proposal, a matching grant and a fresh target. Movement has limits on rate, range, steps and duration. Every input is checked against the current control epoch. A late reply cannot renew an old epoch.

For “there”, the runtime holds on local sound before transcription finishes. It compares samples near the cue with the settled value. If the two sides disagree, you can choose an earlier or later sample. A user-requested correction is a fresh action. Automatic correction is reserved for explicitly enabled disposable tasks with agreeing samples.

[Architecture and trust boundaries](docs/architecture.md) · [Protocol v1](docs/protocol.md) · [Headless SDK example](examples/session.py) · [Add a planner](CONTRIBUTING.md#add-a-planner)

## Model support

The model proposes one action. It receives no input handle. The same session can use a local rule, a specialist or a multimodal provider. Each adapter declares its data destination, inputs, timing and cancellation behavior. “Any model” describes the goal of an open interface. Each new backend still needs a compatible adapter.

| Path | Input and setup | Evidence |
| --- | --- | --- |
| Local commands · default | English commands and observed control names. No weights | Real desktop tests |
| Vosk small en-US 0.15 | Local 16 kHz mono audio. Optional Linux voice extra | Continuous synthetic speech through real recognition and GUI input |
| llama.cpp · Qwen3-VL 2B Q4 | Private Unix socket. Labels, JPEG, or guide for questions only | Real CPU inference, IP disabled |
| Ollama · Qwen3-VL 4B Q4 | Loopback server. JPEG and/or labels | Real local CPU inference |
| OpenAI Responses | HTTPS, optional API key, image and tool schema | Local stub only |
| Gemini Live | TLS WebSocket, optional API key, images, text and opt-in SDK audio | Local stub only. No verified hosted audio/video session |
| Steelman Labs Dexter-1 0.8B | Separate local pointer worker. Pixels, pointer history and a bounded subgoal | Real CPU predictions. All 24 trials missed the deadline. Disabled by default |

[Profiles, commands, model revisions and limitations](docs/models.md). Remote inference may incur charges. Local runs had no provider bill. Hardware and electricity still cost money.

## What we measured

On a Linux x86-64 CPU host with an AMD EPYC 9V74 and a four-core quota, [100 paired GUI runs](results/slider/paired4.json) used a delayed simulated planner. The serial version finished exactly **17/20** times. Concurrent observation finished **20/20**. Adding early cues alone gave **19/20**. Reusing a validated draft gave **20/20**. These are small samples in one controlled task.

| Prepared variant | Median | p95 |
| --- | ---: | ---: |
| Actionable words to first cue | 113 ms | 146 ms |
| Capture | 25.1 ms | 51.4 ms |
| OS post | 1.95 ms | 8.50 ms |
| Verified task completion | 2.55 s | 2.83 s |

In [64 loaded stop trials](results/control/brake-checked.json), injected pointer or keyboard input blocked dispatch in **4.48 ms at p95** from receipt. Zero obsolete task posts were recorded. Cleanup committed 32 drops, 25 visible after acknowledgment. Blocking new input cannot recall a delivered event.

In [20 Inkscape runs](results/speech/inkscape-lightness.json) with optional two-point gaps, synthetic speech onset to local hold was **20.6 ms at p95**. Recognizing the stop took **1.09 s at p95**. Five edits needed an explicit correction. A separate [virtual microphone test](results/speech/loopback-brief.json) finished exactly **16/20** times. Real model inference was much slower than the simulated planner. Even the selective local guide took a median **1.39 s per model request**.

[Methods, denominators, failures and replay](docs/testing.md) · [Compare another harness](docs/peer.md)

## Safety and privacy

Start disconnected. Select disposable windows. Teaching can draw a cue without permission to edit. The microphone is separate. Remote profiles require explicit sharing decisions. The SDK can deliver transcripts and review payloads to its trusted caller. Avoid saving those events. The default runtime does not keep an archive of your screen, microphone or transcripts.

**Stop** pauses locally. Escape twice, the configured Mac switch key and spoken “stop” while listening are alternatives. Physical intervention requires explicit recovery. **Disconnect** ends the grant. A dropped object or half-entered number can still change the document. Check the result before retrying. Keep sensitive applications, permission dialogs and real accounts out of scope. Consequential approvals are tested only in inert examples. [Read the security boundaries](SECURITY.md).

## Research and contributions

How early can a cue help without misleading someone? How often does a brake prevent an unwanted action, and how often does it interrupt an intended one? Does guidance help someone learn the application? The test runner separates requests, real inputs and persistent effects. This makes it possible to study intervention, multimodal grounding, monitorability and model-independent safeguards. Open-weight activation probes remain a research direction.

[Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md) · [Changes](CHANGELOG.md) · [Source review](docs/decisions.md)

Tandem is independent of OpenAI and Steelman Labs. We thank the teams behind Skydive, Codex, Dexter and the [open projects that informed this work](docs/credits.md). Original work is [Apache-2.0](LICENSE).
