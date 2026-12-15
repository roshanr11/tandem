# Changelog

## Unreleased

* Cancel a pending connection on Stop or takeover. A late welcome cannot clear an earlier stop. [Compare the service checks](docs/testing.md#interrupt-a-connection).
* [Replay two cues during a redraw](docs/experiments.md#what-was-on-the-picture-when-i-said-there) without installing dependencies. Compare 160 editor trials or move the simulated cue in your own run.
* Give a recovery hint after a Mac opening image timeout. Exercise the real transport with a missing first image before any input.
* Refresh and check the Mac helper after a source update. Give TextEdit time to answer a busy window-list request on the first screen capture.
* Test an installed planner against Cove with `./scripts/check-planner --desktop` on Linux. Check the position and click-through region of actual cues.
* Read menu hints, command help and the experiment table on terminals that cannot print arrows or typographic punctuation.
* Install and test [an independent teaching planner](CONTRIBUTING.md#add-a-planner) in a temporary environment with `./scripts/check-planner`.
* Wait for a fresh view before the next character in a verified Mac insertion. Stop on a changed selection or document. [Reproducing a partial insertion](docs/testing.md#why-the-picture-lesson-stalled).
* Ask for a menu command on the whole image or just one layer. Compare [the GIMP experiment](docs/testing.md#the-same-command-in-two-menus) and [240 tests of changing intent](docs/experiments.md#what-if-i-change-my-mind).
* Wait for a fresh editor view after typing in the Linux bar. For a slow Mac slider, keep the same deadline and reject a picture that changed during the final check.
* Compare a nearby value after “there” in the Mac practice picture. See a local preview and keep the current value or choose the earlier look in a separate step.
* Inspect [two hundred paired GUI trials and the interruption studies](docs/experiments.md). Recompute the charts and table with Python.
* Describe a problem such as “the picture looks too dark” for a local suggestion. One unambiguous visible slider is required. There is no model call or edit for these hints.
* Start the Mac app or Linux practice desktop with `./start`. Check prerequisites with `./start --check`. Try the [Gnumeric exercise](docs/try.md#total-a-column-in-gnumeric) by keyboard or pointer. The assistant sees only toolbar and menu labels.
* Ask one question by voice on Mac, review the words with the mic off and decide whether to ask. Move a practice slider one unit with the arrow keys or Accessibility actions.
* List model IDs on one local server from Mac settings or the CLI. Choose a model explicitly and keep it selected through a refresh. Reject replies that contain a proposal alongside a failure or refusal.
* Keep the bar and Stop in view during Linux picture and spreadsheet lessons on smaller displays. Keep desktop services separate from the verification report.
* Try the included picture inside the Mac bar without granting desktop access. Open Cove separately to edit and export an image. Rehearse voice commands with the mic off before requesting access.
* Ask for help without knowing a tool's name. Pick an effect by button, number or speech to learn about one control. No extra model call or edit. Keep manual feedback while typing a follow-up in the Linux bar.
* Compare a suggested change to the current Mac picture before approval. Cancel picture startup during loading. Check Kdenlive’s reopened slider and rendered output on two layouts.
* Explore control names, ask a question in your own words, see a manual slider change or approve a specific edit once. The guide waits for you. Direct commands can act under an existing grant.
* Find a menu path in TextEdit or Mousepad without opening the menu. Choose an earlier or later reading after “there”, or keep the result. Wait for the previous adjustment to be verified before starting the viewing pause.
* Use a private Chat Completions socket, a compatible URL, OpenRouter or Anthropic Messages. Check a model on a disconnected sample. Compare schema, JSON and prompt formats. Local commands remain the default.
* Close a Mac session at the input gate when an attempted write throws, then show and announce what to check. No automatic replay.
* Fix the native build, verify the bundled app, monitor fresh Accessibility state on Mac and exercise disposable TextEdit and Cove sessions in CI. Show partial progress after an interruption. Preserve stop and do not replay uncertain input.
* Add [model and speech measurements](docs/testing.md), [app walkthroughs](docs/try.md) and a [comparison](docs/compare.md).

## v0.1.0-alpha.1 · 2026-12-15

First source alpha of Tandem. The goal is to keep the person editing in control of timing, model choice and permission to act.

* Local runtime, Python SDK, versioned child protocol, scoped capture, changing speech intervals, bounded gestures and selective restore.
* Linux practice bar, synthetic documents, Inkscape and Kdenlive workflows, two-window text editing, independent scoring and redacted failure timelines.
* Optional local Vosk, llama.cpp and Ollama. Experimental Dexter pointer worker. OpenAI Responses and Gemini Live transports tested with local stubs.
* SwiftUI and AppKit Mac reference client, local voice rehearsal, ScreenCaptureKit and Accessibility host. Native build and input behavior require verification on a Mac.

Start with [the offline demo](README.md#quickstart). Use disposable work. A stop cannot recall an input already posted. Recognition can miss or mishear commands. The scripted editor tasks cover narrow layouts. Dexter's CPU predictions expired. No general desktop safety or accessibility claim is made. See [known failures](docs/testing.md), [privacy and security](SECURITY.md) and [how to contribute](CONTRIBUTING.md).
