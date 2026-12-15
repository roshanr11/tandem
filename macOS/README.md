# Tandem for Mac

**Source alpha · macOS 14 or later.** Try a real edit on the included picture with the microphone off and no permission to see or control your desktop. To work in a separate app, start with a disposable document.

[Build](#install-and-launch) · [Try the picture](#start-inside-tandem) · [Check voice](#check-voice) · [Use TextEdit](#first-live-document) · [Choose a model](#pick-a-provider) · [Stop and recover](#stop-recover-or-remove)

The [Mac tests](../docs/testing.md#macos) run on hosted Apple silicon and Intel Macs. They cover the app, a real TextEdit process and the included editor. Human speech, physical takeover and permission dialogs still need hands-on testing.

## Install and launch

Use macOS 14+, full Xcode 16 or later with command line tools, Git and [uv](https://docs.astral.sh/uv/). Open Xcode once to finish its setup. Check `xcodebuild -version`. If you have Homebrew and need uv, run `brew install uv`. In Terminal on a new checkout run

```sh
git clone https://github.com/roshanr11/tandem.git
cd tandem
./start
```

If you received a source ZIP, unpack it, open Terminal in the folder containing `pyproject.toml`, and run `./start`. Use `./start --check` to check the tools without changing anything, or `./start --test` to build and test without opening the app.

To build and launch separately, run `UV_PYTHON=3.12 ./macOS/build` followed by `open macOS/.build/Tandem.app`. The build installs the locked Python child, runs Swift tests with a real Python interop check, builds a release app and ad-hoc signs it. It requires network access for initial provisioning. The executable references the checkout. After updating or moving it, quit Tandem and rebuild. A [runtime check](../docs/testing.md#does-a-rebuild-pick-up-the-changes) verifies that the installed Python code and menu data match this checkout. There is no notarization, installation in Applications, background service or updater.

## Start inside Tandem

Open the bar from the menu bar or press Control Shift Space. Keep **Local commands** selected. Leave the microphone and desktop permissions alone. Choose **Try it here**.

If you’re unsure where to begin, type `Help me improve this picture`. Choose **Color intensity**. Tandem points to **Saturation** and explains it. The picture stays exactly as it was. You can type a reply instead, or choose **End guide**.

<p align="center">
  <img src="../docs/media/mac-topics.png" width="500" alt="An open question with three topics. Color intensity, Light or dark, and Warm or cool.">
</p>

You can also describe a problem. Type **“The colors look washed out”**. The guide points to Saturation and explains which way to move it. This local hint cannot change the picture. Choose **Finish** before the next request.

Try the following with the guide closed.

1. Type `How do I make it warmer?` and press Return. Ask `What does this do?` and check that the guide explains the highlighted control. Move the **Warmth** slider yourself. Wait for the guide to show the change. It reads the new value without taking another step.
2. Choose **End guide**, then **Enable picture edits**. Ask `Help me bring out the colors`. Check the control name and numbers. Choose **Preview** to see a copy, then **Show current** to compare. Only **Apply once** accepts this suggestion. **Finish** closes the completed guide. Moving a slider, ending the guide, Stop or Disconnect clears the comparison. This preview is available only in **Try it here**.
3. Try `Raise exposure by one`. This is a direct command and can run immediately. Then `Undo just exposure`. The light returns to its earlier setting and the other two changes stay.
4. Move a slider yourself while editing is enabled. The bar should pause. **Resume** makes the bar ready for a new request. **Disconnect** discards this picture.

The picture, sliders and preview live in the bar. Its session can change only those three sliders. No screen images, microphone, global input monitor, window list or other application are needed. Local profiles that work from control names can also use this mode. Switch back to **Local commands** if **Try it here** is missing.

### Compare after stopping

In **Try it here** with picture edits enabled, type `Raise saturation slowly`. Choose **There** when the colors look right. If Tandem saw a nearby earlier value, the bar can ask **Which value looked right?**

* **Preview 2** shows a copy of the picture at 2 while the slider stays at its current value. Choose **Show current** to switch back.
* **Use earlier 2** requests a single new edit. Tandem checks the picture and the original stop again first.
* **Keep 3** leaves the slider at 3 even when the preview is visible.

The numbers are examples. A preview is available only for a recent reading within five steps of the current value in the built-in picture. If there’s no matching reading, the bar offers no comparison. Stop and Disconnect clear the choice.

<p align="center">
  <a href="../docs/media/mac-readings.png"><img src="../docs/media/mac-readings.png" width="48%" alt="Saturation stopped at 3. Preview 2, Use earlier 2 and Keep 3 are separate choices."></a>
  &nbsp;
  <a href="../docs/media/mac-reading-preview.png"><img src="../docs/media/mac-reading-preview.png" width="48%" alt="The picture previews Saturation 2. The live slider still reads 3, with Show current, Keep 3 and Stop available."></a>
</p>

*The [Mac test](Tests/FirstRunTests/PictureLessonTests.swift) switches views twice and checks the pixels and slider value before requesting one edit.*

### Compare before applying

Try `Help me raise exposure by one` with picture edits enabled. Below, the left view shows the current picture. The right view previews a brighter version. Look at the sun and the cliff. If the highlights look washed out, choose **Show current** and **End guide**.

<p align="center">
  <a href="../docs/media/mac-current.png"><img src="../docs/media/mac-current.png" width="48%" alt="Current picture. Saturation is plus two, Exposure is zero and Warmth is plus twelve. The suggestion awaits a decision."></a>
  &nbsp;
  <a href="../docs/media/mac-preview.png"><img src="../docs/media/mac-preview.png" width="48%" alt="A brighter preview labeled Exposure one. The live slider still reads zero and Apply once is available."></a>
</p>

The slider still reads **0** in both views. Only **Apply once** accepts this proposal. The [Mac check](Tests/FirstRunTests/PictureLessonTests.swift) compares the rendered preview with the accepted picture and checks that moving a slider yourself cancels a pending preview.

## Check voice

While disconnected choose **Check voice**. Read the five prompts and check the permission indicators. The microphone stays off. **End check** exits without asking for access. To try recognition, choose **Start listening**. Allow Microphone and Speech Recognition when macOS asks. This rehearsal runs for up to 90 seconds with no connected window, planner or desktop input.

<p align="center">
  <img src="../docs/media/mac-voice.png" width="500" alt="Voice check showing the five phrases and a separate Start listening button.">
</p>

Wait for each phrase to register. Say “Tandem, show me saturation”, “right there”, “stop”, “Tandem, resume now”, then “disconnect”. Check that the mic turns off. If US English on-device recognition is unavailable or a permission is declined, use typing. Test in a quiet place. A successful rehearsal cannot guarantee recognition in a live session.

In a session, toggle the mic separately with Shift Command M. Say “Tandem” before instructions. “Stop” and “disconnect” work without the name while listening. Hands-free mode removes the name requirement. Anyone audible could direct the session in that mode. If Tandem hears part of a sentence like “don’t …”, start over with **“Tandem”** and the full request. You can still say “stop” or “disconnect” without the name.

### Ask by voice and review the words

In **Try it here**, stay in teaching mode with the mic off. Choose **Ask by voice**. Once the bar says **Listening on this Mac**, try “How do I make the picture warmer?” You can leave out the name. Stop speaking after one question. The bar uses on-device US English recognition for up to 15 seconds and turns the mic off for review.

If you see “cooler,” edit it to “warmer.” Check the window and destination. Choose **Ask** or press Command Return for a hint. **Warmth** should light up and stay at zero until you move it. **Discard** clears the question. Ordinary Return, silence and the end of speech never choose Ask.

<p align="center">
  <img src="../docs/media/mac-question.png" width="500" alt="A question ready to edit in Mac teaching mode with Mic off, Discard and Ask visible.">
</p>

*Review in the running Mac app. The [test](Tests/FirstRunTests/QuestionFlowTests.swift) supplies a transcript and checks that a corrected question highlights the right slider once.*

You can use this in other teaching sessions too. A remote model can receive your question when you ask. The live mic button is separate and stays on for successive commands. If you prefer typing, use **Guide**.

## Connect to a window

| What you want | What to allow in macOS | What to choose in Tandem |
| --- | --- | --- |
| Find a menu command | Accessibility | Choose **Local commands**, **Use front window**, then **Find a menu command**. No connection needed. |
| A cue from local control names | Accessibility | Bring the other window forward. Choose **Use front window**, check its name, then **Connect to teach**. |
| Screen-based teaching | Accessibility and Screen Recording | **List windows**, select one and leave both edit switches off. |
| A specific kind of edit | Both of the above | Choose the window, enable only the kind of edit you need and check the scope before connecting. |
| Voice | Microphone and Speech Recognition | Turn on separately. Typing works without either. |

Desktop permissions apply system-wide. Use **Allow Accessibility** and **Allow Screen Recording** separately, only as needed. Look in System Settings → Privacy & Security → Accessibility and Screen & System Audio Recording (Screen Recording on some versions). macOS may require a quit and reopen. **Refresh windows** updates an existing list.

Local front-window teaching reads accessible names, positions and settings. It cannot use images, send edits or switch windows. Names can contain private information. Screen-based connections can capture the selected window for verification even if the planner sees only labels. [What the system shares](../SECURITY.md)

If the first window check times out, Tandem disconnects. Wait for the app to finish opening, keep the document visible and select its window again. For a slow image transfer, try resizing the window before you reconnect. A timeout alone doesn’t tell you that the app needs more permissions. [What we tested](../docs/testing.md#macos)

## Search the front app’s menus

In TextEdit, try `select everything` or `check spelling` in **Find a menu command**. Press Return or choose **Find**. Check the path in the actual menu. A command might be dimmed. Use **Close search** to clear the query and results.

This separate search can read the names of commands in closed menus. It looks for [common English commands](../aftertouch/menu_topics.json) in selected headings. It does not open the menu, run a command or send anything to a model. Apps may hide their commands until a menu opens. Choose **Use front window** again if you change documents.

## First live document

**If you see “Check the result”**, Tandem has disconnected. An app can change the text or caret even when it reports an error. Read the document yourself and check the insertion point before doing anything else.

Use TextEdit, a disposable file and one display. Keep the bar beside the document. The whole text area must be clear.

1. Make a new plain-text document with Format → Make Plain Text if needed. Type `Field notes`, save it under a new local name, close all sheets and leave the caret at the end with no selection.
2. With **Local commands** and Accessibility, select **Use front window** and verify the document. **Connect to teach**. Try `Show me Document` if that is the accessible name, or choose **Show me around**. A missing name may produce a question. Verify the text is unchanged. Disconnect with Shift Command D.
3. For a single insertion, allow Screen Recording as well. Use **List windows** or **Refresh windows**. Select only this file. Enable **Allow plain text at the caret**, then **Connect with control**. If needed, request `Go to end`.
4. Type `type " — Jo, Inez, and Jules."` once. The expected result is `Field notes — Jo, Inez, and Jules.`. If it pauses, inspect the actual text. **Never repeat an uncertain insertion.** A few characters may already have reached TextEdit. Resume does not replay them.
5. With control still active, move the mouse in the document and check that Tandem yields. Choose **Resume**, check that no more text appears, then **Disconnect** and save manually. Verify the document after reopening it.

Only eligible TextEdit and CotEditor text areas with a readable value and caret can receive plain text. TextEdit is the tested app. To try two windows, select a second one in Settings before connecting, review both names and ask `switch to the other window`.

## Edit in Cove

**Open Cove** launches a separate image editor with a fresh [Point Reyes](Art/Point-Reyes.png) picture. It uses the same rendering code as the practice picture. It exposes ordinary Accessibility sliders and has no planning connection to Tandem. Launching it grants no control.

Choose **List windows** and select **Point Reyes — Cove**. Try teaching first. To try an edit, disconnect, select it again, allow slider changes and reconnect. Ask `Help me make it warmer then bring out the colors` and review each change separately. Or try `Raise saturation slowly`, then **There**. Choose **My turn** to work manually and **Disconnect** to end the grant.

If the slider passed a value near “there”, look for **Which value looked right?** Choose **Use earlier** or **Use later** for a fresh, checked change to a value Tandem saw. **Keep** leaves the slider alone. The readings are estimates. There may be just one alternative, or no reliable reading. A manual change can dismiss the choice.

For a [visual comparison after stopping](#compare-after-stopping), try the built-in picture. External windows show the readings as numbers.

Cove’s **File → Open Image** opens a JPEG or PNG in a new window. Changes stay in memory until you choose **Export PNG** to save a new sRGB PNG. Closing discards unsaved edits. Cove accepts up to 24 megapixels and 8192 pixels per side. Exports omit source metadata. Keep personal files out of testing.

The illustrations are original. The screenshots on this page show Tandem’s own SwiftUI views rendered on hosted Macs using test content.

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

### Find your model

If you already run a server, you don’t need to memorize its model names. With **Ollama**, **llama.cpp**, **Private Chat Completions** or a [supported loopback URL](../docs/models.md#list-models-on-this-computer), choose **List models**. Select an entry under **Choose model** or type an ID. **Refresh** leaves your choice intact, even while you type. Listing does not download weights, send an example or select the first name.

Choose **Try on a sample** to check the selected setup with an imaginary set of sliders. The active provider can receive that example. Review any sharing prompt before sending. If no list is available, check the server or choose **Use local commands** to try the picture right away.

### Run a private model

Optional local setup from the checkout, after building the app, with a compatible Unix-socket build of llama.cpp installed. For example, Homebrew provides `brew install llama.cpp`. See [tested versions](../docs/models.md) before comparing results.

```sh
macOS/.build-python/bin/python scripts/provision vision --list
macOS/.build-python/bin/python scripts/provision vision
macOS/.build-python/bin/python scripts/provision vision --verify
macOS/.build-python/bin/python -I -m aftertouch.local_model
```

Keep the server terminal open. Launch the app from another terminal and select **Local guide**. The socket defaults to `~/.local/share/aftertouch/local.sock`. Stop the server with Ctrl+C. Do not remove a socket while another process is using it.

## Stop, recover or remove

* During **Connecting**, choose **Cancel** or use **Stop** in the menu bar. The attempt ends. Resume can’t start it again. Select the window again when you’re ready. The global switch becomes available after registration.
* **Stop** or Escape twice pauses control. Command period works inside the bar. Configure F8, F13 or F18 for a switch. The function key may require fn. While listening, “stop” works without the name. Escape may also reach the application. A posted edit can still appear. Inspect before using Shift Command R to resume.
* Mute with Shift Command M. Cancel retires the task. Handoff returns authority and keeps a cue. Shift Command D disconnects. Quit with **Quit Tandem** in the menu. Reopen with `open macOS/.build/Tandem.app`. The optional Control Shift Space shortcut can be disabled in Settings.
* If the app is slow to answer **Use front window**, choose **Cancel lookup** or press Escape in the panel. Changing focus or moving the window can cancel selection. Let the document finish opening and verify the name when you try again. A cancelled or failed lookup clears the previous window and text permission. You still choose whether to connect.
* If typing stops, inspect the actual text and caret. A partial insertion can remain visible even after a disconnect. Do not repeat the whole request.
* An empty picker can mean missing permission, a hidden window, private title, spanning displays or no unique match. Reopen after permission changes, uncover the document, close dialogs and reconnect. For a shortcut conflict pick another switch. For missing on-device speech check English (US) dictation assets or use typing. If the child fails after moving the checkout, rebuild from its new location. Re-signing may require fresh permission choices. Never disable Gatekeeper or system integrity protections to get it running.
* To disable completely, disconnect, quit, stop any optional model server and revoke the four permissions in Privacy & Security. To uninstall, preserve your work and delete the extracted checkout, including its hidden build directories and optional `.weights`. Remove an empty, unused `~/.local/share/aftertouch` if created. A separately installed Ollama model can be removed with `ollama rm qwen3-vl:4b-instruct` if no other project needs it. Shared Python caches, Homebrew tools and cloud provider records are separate.

For portable development tests, run `uv sync --locked` then `AFTERTOUCH_PYTHON="$PWD/.venv/bin/python" swift test --package-path macOS`. The private FIFO test uses synthetic images and requests no macOS permissions.

## What to check on hardware

* Confirm that the picker and a highlight leave a document byte-identical and the selected window excludes both panels. Check the cue and its caption after moving the bar, with a display left of the primary, with VoiceOver, with Switch Control and with large type. The app rejects windows spanning screens. Try overlapping a control with another window, including the bar. The host checks stacking immediately before each edit and disconnects if the full control is covered even in part. It exempts only the exact annotation window. Window movement or scale change requires reconnection.
* Provoke a physical takeover, a scope change, a microphone denial and a child termination mid-adjustment. Only explicit resume or reconnect can allow new input. Disconnect on sleep or session switch. A posted value can still paint after stop. Watch for the post result before trying again.
* Check stale requests arriving after a hold. The native host declines unverified input and can disconnect on a disagreement. Its final lock covers one bounded AX post. The default maximum window age is 200 ms. Freshness, callback scheduling and AX timeouts still need measurement on device.
* Current native actions are selected-window focus, named AX slider changes, selective reversal, and plain-text insertion at the caret. No generic click-through for inaccessible controls. AXRaise may fail to activate an app and is verified. No system permission automation, pasteboard bridge, raw global key synthesis or actual sends. Screen-only web views, dialogs, unnamed controls and oversized trees may be unavailable. The private Linux lab also exercises visual pointer gestures.
* The Mac speech path streams word revisions from the Apple recognizer to the local child. No microphone bytes enter a hosted adapter in the Mac client. Each final command is eligible for the configured planner. Remote profiles require consent. Local speech requires installed US English assets. Only the visible request and time limits belong to Tandem. Provider balances, retention and other applications’ behavior are outside its control.
