# Tandem for Mac

**Source alpha.** The portable Swift library and Python child passed their Linux tests. The native source has had a Swift syntax check. AppKit, ScreenCaptureKit, Accessibility, Speech, the menu bar and hotkeys still need a build and hands-on checks on Apple hardware. The Linux video demonstrates a separate host.

## Install and launch

Use macOS 14+, full Xcode 16 or later with command line tools, Git and [uv](https://docs.astral.sh/uv/). Open Xcode once to finish its setup. Check `xcodebuild -version`. If you have Homebrew and need uv, run `brew install uv`. In Terminal on a new checkout run

```sh
git clone https://github.com/roshanr11/tandem.git
cd tandem
UV_PYTHON=3.12 ./macOS/build
open macOS/.build/Tandem.app
```

If you received a source ZIP, unpack it, open Terminal in the folder containing `pyproject.toml`, and run just the last two lines. The build installs the locked Python child, runs Swift tests with a real Python interop check, builds a release app and ad-hoc signs it. It requires network access for initial provisioning. The executable references the checkout. Rebuild after moving it. There is no notarization, installation in Applications, background service or updater.

## First live document

1. Start **Local commands**, the default. Look in the menu bar for the waveform or press Control Shift Space. Choose **Check voice** for a 90-second rehearsal with no window connected. Grant Microphone and Speech Recognition when asked. Use on-device US English. Try “Tandem, show me saturation”, “right there”, “stop”, “Tandem, resume now”, “disconnect”. If local recognition is unavailable use typing.
2. In TextEdit create a plain-text document with Format → Make Plain Text if needed. Type `Field notes`, save it under a new local name, and leave the caret at the end with no selection. Use only synthetic content. Keep the window visible and clear of the bar. Close any sheets. Use a single display.
3. In Tandem choose **Allow Screen Recording** and **Allow Accessibility** separately. Check System Settings → Privacy & Security → Screen & System Audio Recording (Screen Recording on some releases) and Accessibility. macOS may ask you to quit and reopen. Screen access is used for window selection and visual evidence. Accessibility lets Tandem match windows, reject protected fields and inspect controls. These system permissions are broader than Tandem’s per-session grant.
4. **Refresh windows** and select only this document. Leave edit toggles off. **Connect to teach**. Try `Show me Document` if that is the accessible label. An unrecognized label should produce a question. Confirm no text changed. Disconnect with Shift Command D.
5. Reselect the document, enable **Allow plain text at the caret**, and **Connect with control**. Try `type " — Jo, Inez, and Jules."`. Confirm exactly one insertion and no other change. If macOS refuses the operation, inspect focus and the selection before retrying. Save manually. Only TextEdit and CotEditor text areas with a readable current value and caret are eligible. For a second window use Settings before connecting and ask `switch to the other window`.
6. Toggle the mic with Shift Command M, separately from control. Use “Tandem” before an instruction. Hands-free is opt-in and removes that requirement. In a disposable editor with an explicitly named, settable Accessibility slider, connect with **Allow slider changes**. Substitute the exact visible name in “Tandem, show me saturation” and “Tandem, raise saturation slowly”. Try “there”, then “Tandem, restore saturation”. Do not expect arbitrary canvas controls, Kdenlive clip grading or Inkscape fill editing from the Mac host.

## Ask for the next step

When you are unsure where to start, select **Guide** (Shift Command G) and type your goal. Or say “Tandem, help me…” with the mic on. In an editor with the matching sliders, try “Help me make the light warmer, then bring out the colors”. In TextEdit, try `Help me type "Field notes"`.

* **Check again** looks at the selected window again. **Next step** moves the guide forward without applying anything.
* In teaching mode, follow the highlight yourself. In a session with an edit grant, you may see the exact change and **Apply once**. Review the name and values or the full text. Every further edit needs a fresh decision.
* Model suggestions may be wrong. A guide can help with tasks beyond the available edits. It may ask for the control name or ask you to do the step. It cannot operate arbitrary apps or background windows.
* **End guide** clears the suggestion. **Stop** blocks further task input. Check any partial edit in your document before resuming.

## Pick a provider

| Goal | Choice |
| --- | --- |
| First run, fastest, lowest cost or local privacy | **Local commands**. No account, GPU, server or inference charge. Uses precise names and a small English vocabulary. |
| Best evidence for described sliders | **Local guide** with Qwen3-VL 2B. It used a real model for ambiguous labels and local rules for edits. It got 24/24 in one Linux benchmark. This is not a general quality ranking. |
| Image-aware experimentation | **llama.cpp · vision** or **Ollama · vision**. Budget several GB of RAM for weights and inference. CPU delays can be tens of seconds or minutes. Mac throughput is unknown. |
| Bring your own model | **Private Chat Completions** for a Unix socket or **Compatible server** for your full Chat Completions URL. Enter the model ID your server expects. |
| Remote API evaluation | **OpenAI Responses**, **Gemini Live**, **Anthropic** or **OpenRouter**, unverified beyond local stubs. Usage fees depend on the provider and media. No subscription entitlement is assumed. No known dollar estimate. |

Disconnect first and open **Settings → Model**. Choose a provider, verify its address and check the sharing options. Prefer labels where available. Enter a key only in the private field for one session. Changing the provider or address clears a typed key. For fixed providers, a matching [environment variable](../docs/models.md#bring-your-own-model) can also be supplied at launch. Finder may omit these. Tandem does not load `.env` files. The Mac mic uses Apple’s on-device recognizer.

Optional local setup from the checkout, after building the app, with a compatible Unix-socket build of llama.cpp installed. For example, Homebrew provides `brew install llama.cpp`. See [tested versions](../docs/models.md) before comparing results.

```sh
macOS/.build-python/bin/python scripts/provision vision --list
macOS/.build-python/bin/python scripts/provision vision
macOS/.build-python/bin/python scripts/provision vision --verify
macOS/.build-python/bin/python -I -m aftertouch.local_model
```

Keep the server terminal open. Launch the app from another terminal and select **Local guide**. The socket defaults to `~/.local/share/aftertouch/local.sock`. Stop the server with Ctrl+C. Do not remove a socket while another process is using it.

## Stop, recover or remove

* **Stop** or Escape twice pauses control. Command period works inside the bar. Configure F8, F13 or F18 for a switch. The function key may require fn. While listening, “stop” works without the name. Escape may also reach the application. A posted edit can still appear. Inspect before using Shift Command R to resume.
* Mute with Shift Command M. Cancel retires the task. Handoff returns authority and keeps a cue. Shift Command D disconnects. Quit with **Quit Tandem** in the menu. Reopen with `open macOS/.build/Tandem.app`. The optional Control Shift Space shortcut can be disabled in Settings.
* An empty picker can mean missing permission, a hidden window, private title, spanning displays or no unique match. Reopen after permission changes, uncover the document, close dialogs and reconnect. For a shortcut conflict pick another switch. For missing on-device speech check English (US) dictation assets or use typing. If the child fails after moving the checkout, rebuild from its new location. Re-signing may require fresh permission choices. Never disable Gatekeeper or system integrity protections to get it running.
* To disable completely, disconnect, quit, stop any optional model server and revoke the four permissions in Privacy & Security. To uninstall, preserve your work and delete the extracted checkout, including its hidden build directories and optional `.weights`. Remove an empty, unused `~/.local/share/aftertouch` if created. A separately installed Ollama model can be removed with `ollama rm qwen3-vl:4b-instruct` if no other project needs it. Shared Python caches, Homebrew tools and cloud provider records are separate.

For portable development tests, run `uv sync --locked` then `AFTERTOUCH_PYTHON="$PWD/.venv/bin/python" swift test --package-path macOS`. The private FIFO test uses synthetic images and requests no macOS permissions.

## What to check on hardware

* Confirm that the picker and a highlight leave a document byte-identical and the selected window excludes both panels. Check the cue and its caption after moving the bar, with a display left of the primary, with VoiceOver, with Switch Control and with large type. The app rejects windows spanning screens. Try overlapping a control with another window, including the bar. The host checks stacking immediately before each edit and disconnects if the full control is covered even in part. It exempts only the exact annotation window. Window movement or scale change requires reconnection.
* Provoke a physical takeover, a scope change, a microphone denial and a child termination mid-adjustment. Only explicit resume or reconnect can allow new input. Disconnect on sleep or session switch. A posted value can still paint after stop. Watch for the post result before trying again.
* Check stale requests arriving after a hold. The native host declines unverified input and can disconnect on a disagreement. Its final lock covers one bounded AX post. The default maximum window age is 200 ms. Freshness, callback scheduling and AX timeouts still need measurement on device.
* Current native actions are selected-window focus, named AX slider changes, selective reversal, and plain-text insertion at the caret. No generic click-through for inaccessible controls. AXRaise may fail to activate an app and is verified. No system permission automation, pasteboard bridge, raw global key synthesis or actual sends. Screen-only web views, dialogs, unnamed controls and oversized trees may be unavailable. The private Linux lab also exercises visual pointer gestures.
* The Mac speech path streams word revisions from the Apple recognizer to the local child. No microphone bytes enter a hosted adapter in the Mac client. Each final command is eligible for the configured planner. Remote profiles require consent. Local speech requires installed US English assets. Only the visible request and time limits belong to Tandem. Provider balances, retention and other applications’ behavior are outside its control.
