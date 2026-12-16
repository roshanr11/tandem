# Which desktop assistant fits?

**Try Tandem for an edit you want to steer by eye.** For broader task delegation on Mac, look at [Freefall](https://github.com/walidboulanouar/freefall). For a packaged command bar on several operating systems, see [Opensky](https://github.com/saadkamal/opensky).

Both Tandem and Freefall can point things out without acting. Freefall also offers background actions, a command line and an MCP server. Tandem puts particular emphasis on the moment you change your mind and on independently checking what actually changed.

Here’s how that difference plays out. You have a picture open. You like the light on the water but the colors feel washed out. You have no idea what the slider is called.

1. Ask Tandem **“How do I make the colors pop?”** A cue points to Saturation in the practice editor. Move it yourself or leave the file untouched.
2. With slider control enabled, **“Help me bring out the colors”** shows a proposed value. **Apply once** accepts that one change. You can also give a supported direct command.
3. Try a little more light. If you prefer the original light, ask **“Undo just exposure.”** Tandem checks the earlier setting and the current control before it attempts a new change. The color stays.

[Try it inside the Mac bar](../macOS/README.md#start-inside-tandem) · [Try it in Cove](try.md#make-two-decisions-one-at-a-time) · [Watch an Inkscape correction](../README.md#keep-the-color-undo-the-light)

## Three different starting points

| Decision | Tandem | Freefall | Opensky |
| --- | --- | --- | --- |
| How do I start? | Build a Mac app from source or open a private Linux practice desktop. Includes a local picture. | Mac app, command line and an MCP server for other agents. Windows and Linux previews. | Packaged Mac, Windows and Linux downloads. |
| Who steers? | Start with teaching. Ask open questions, advance a guide, make changes yourself or grant specific edits. | Its Mac app defaults to background actions. Guide can explain aloud, point, circle or draw an arrow. Drive and dry-run modes are also available. | A command bar supports typed or spoken tasks. Built-in commands cover common desktop shortcuts. |
| What does the assistant see? | Specific selected windows. Local teaching can use control names without any screen images. Other modes can capture a selected window for verification even when a planner gets labels only. | Documents whole-display sharing by default and a private mode for one app. Live can stream screen and audio. | Depends on the connection. The local shortcut path can skip a model. An already active stream must be stopped separately. |
| Which models? | Built-in commands with no weights, local models, compatible Chat Completions, named provider adapters and a Python interface. [Tested paths](models.md) | Real-time models, local servers, separate decision models and optional on-device transcription with Parakeet, Canary or Whisper. | Offers a ChatGPT connection, provider keys and local servers, among other options. |
| When does it ask? | A guide waits. Direct commands can act within an active grant. A [choice after “there”](try.md#which-value-looked-right) can request a fresh, verified correction. Consequential actions such as payments have no general-purpose execution path. | Documents confirmation for specific high-risk actions, with configurable safety settings. | Check the selected mode and connection before sharing a window or granting control. |
| Best fit | Learning, incremental creative work and independently checking the effect of a model’s proposals. | General task delegation and integration into an agent toolchain. | People who want an installer, a command bar and cross-platform access. |

**If you don’t know the tool name**, try “Help me improve this picture.” On a supported layout Tandem offers a few plain-language choices such as “Light or dark.” Choose one for a local explanation and highlight. The choice takes no further model request and cannot approve an edit.

**On Windows or Linux**, [Freefall 0.2.0](https://github.com/walidboulanouar/freefall/blob/a6bd2ef7f8ec3f9546e16b10a73d0e1864678286/README.md) now offers previews via an unsigned Windows MSI and a Linux AppImage for X11 and Wayland. Its [Rust clients](https://github.com/walidboulanouar/freefall/blob/a6bd2ef7f8ec3f9546e16b10a73d0e1864678286/clients/README.md) document dry-run as the default. The project requests more testing on real machines. [Opensky](https://github.com/saadkamal/opensky/blob/a838a07d1c24d1f1a445f79e7a1f7fa44fb6ddb8/README.md) has installers for three platforms and a local Ollama and Whisper setup. Tandem’s Linux practice desktop requires X11 or Xwayland.

Tandem’s main tradeoff is coverage. The Mac host supports a narrow set of verifiable edits. It can withhold a step even when a person could easily make the change. A name, pixel match or successful provider call does not prove that a document changed. **Stop blocks future task input. A posted event can still take effect.** Inspect the result before resuming.

**During setup**, [Freefall’s three steps](https://github.com/walidboulanouar/freefall/commit/3353e6265c6103ae8f437257df86f4077e17bda8) start with an existing agent sign-in, resume permissions and install speech models. Its [optional provider check](https://github.com/walidboulanouar/freefall/blob/3353e6265c6103ae8f437257df86f4077e17bda8/README.md) sends a short text request. That can reveal a broken connection before starting a task. Tandem’s `./start --check` checks prerequisites locally. The practice picture works before choosing a provider. The separate [model check](models.md) uses a sample request and can incur a charge if you select a paid service.

**For voice control**, consider how long you can comfortably hold a switch. Freefall’s Mac push-to-talk can keep the microphone closed between clips. Its on-device option needs a separate speech model download. Tandem offers [one question with an editable review](../macOS/README.md#ask-by-voice-and-review-the-words) without holding a key. It can also listen while you watch a change and offers a [disconnected rehearsal](../macOS/README.md#check-voice). While listening, nearby speech can interrupt or be mistaken for a command. Keep the dedicated stop control within reach.

**When something goes wrong**, [Freefall 0.2.0](https://github.com/walidboulanouar/freefall/commit/38935eb473e61f1976d1522080972f3a8f081107) describes releasing a mouse button where it went down and accounting for held keys. It also skips the risk model for some low-risk controls. Avoiding a second model call can save time. A control’s role alone can’t establish the result. In a Tandem [TextEdit test](testing.md#macos) a write reported failure although a character actually appeared. Tandem checks the text and caret between characters and disconnects after an uncertain native write. That limits what can follow an error and adds latency.

**Before the first action**, [Freefall](https://github.com/walidboulanouar/freefall/commit/e92774592e0f7502c630040acdf3fe2df6da1872) can interrupt planning on mouse or keyboard input. Its assistive setting lets people tolerate pointer drift. Tandem can pause on detected pointer motion in a selected window. That can interrupt an intended edit. A [separate connection test](testing.md#interrupt-a-connection) checks whether the session stays ready after Stop during setup.

**With a small model**, even a well-formed instruction can come from an unfinished response. [Opensky’s local adapter work](https://github.com/saadkamal/opensky/pull/66) highlighted this failure. [Its gateway work](https://github.com/saadkamal/opensky/pull/69) also keeps unfinished text out of answers and history. [Tandem’s test](../tests/test_adapters.py) sends the same proposed edit in twelve replies. It allows the two marked complete and pauses on the other ten. These are local protocol tests.

## What the comparison establishes

Reviewed on 16 December 2026 against [Freefall at 3353e62](https://github.com/walidboulanouar/freefall/tree/3353e6265c6103ae8f437257df86f4077e17bda8) and [Opensky at 02b34a4](https://github.com/saadkamal/opensky/tree/02b34a43c2823c25ea7e3ffc92b19bca15911d7c). These are published features and defaults. Versions and platform support change. Follow each project’s installation and security guidance.

We have no equivalent end-to-end speed, safety or user preference study across the three. A time to first token, a time to first visible hint and a time to verified completion measure different things. Tandem publishes its [own measurements and misses](testing.md) and a [contract for independent evaluations](peer.md).

[Design decisions and source review](decisions.md) · [Tandem security model](../SECURITY.md) · [Back to Tandem](../README.md)
