# Security and privacy in the alpha

Tandem can issue real input. Use disposable files and a dedicated session. Keep a separate stop option available. Do not use it for payments, messages, credentials, private browsing, security prompts or irreversible work. Accessibility tools and system screen permissions can grant broader access than the window you select.

## What the host sees

* Start disconnected. Selecting a window involves window metadata. The native host uses ScreenCaptureKit and Accessibility for the selected window. A second window is an additional grant. The Linux practice lab uses a separate X server with its own display authorization. Only run it with trusted programs. An X client on that display or another process running as you can have powerful access.
* The host checks identity, focus, geometry and observed state. Protected controls, known sensitive titles and uncertain surfaces are grounds for refusal. These checks can miss secrets in pictures or ordinary text. A selected plain-text area may be read for caret and content verification. Never rely on automatic redaction of a chosen document.
* Voice is optional. The Mac path requests microphone and on-device speech separately. The Linux lab can use local Vosk. There is no speaker authentication. Music, nearby people, a screen reader or a recording can interrupt or issue an addressed command. Keep the microphone off when appropriate. Hands-free mode increases this risk. Use headphones.
* Default local commands run in process. A local model receives the inputs described in [models](docs/models.md). A model server or Python plugin is trusted software with ordinary process privileges. The Linux `scripts/offline` filter denies new IP sockets. It permits Unix sockets and is not a security sandbox. Installation, provisioning and hosted testing are separate network operations.
* Remote adapters can share the selected view, control details, text and task context with a named provider. A live SDK client can separately opt into audio. The Mac bar does not stream microphone bytes to those providers. Consent and request or session budgets cannot enforce provider billing, retention or deletion. Changing destinations requires a new decision.
* A compatible URL is a separate trust decision. A loopback server can relay traffic off-device. Check the full URL and the provider's routing policy. Custom bearer tokens require HTTPS and explicit selection. The new chat adapters do not follow redirects or inherit a proxy from the environment. The Mac app passes a typed key to the selected runtime through its process environment. Other software with access to your process could read it. A public model ID and endpoint can appear in diagnostics. Never paste secrets in those fields.
* Recent images, words and actions are bounded in memory. The default host writes no raw audio, screenshot or transcript archive. A trusted SDK parent receives text, notices and sometimes a full review payload. Do not log the whole event stream. Editors can save recovery files and operating systems may retain diagnostics. Tests, replay output, explicit film captures and user-requested saves are different. Keep personal data out of them.

## Intervention and consequences

**Stop** is local. Escape twice can also reach the application. The Mac client offers a configurable switch key. Say “stop” while listening. No speech path guarantees detection. Physical takeover invalidates control. Resume explicitly with fresh intent. Cancel retires work, mute ends listening and disconnect releases the session. If the app stops responding, quit it and inspect the selected window before taking further action.

A veto blocks new authorized work. Events already accepted by the OS may still paint. Releasing an agent-held mouse button can drop an object. Focus loss can commit an interrupted draft in an editor. No global undo or automatic replay repairs these safely.

Teaching cannot edit. Screen data, pasted content and provider output cannot grant consent. The one-use review path is exercised on an inert draft surface. Unsupported effects should lead to a refusal or handoff. No system here establishes the safety of arbitrary GUI actions. The policy uses observable context and optional vetoes. It cannot inspect the private activations of a hosted model.

A guide is advisory. Treat model suggestions as untrusted, including their descriptions of visible controls. A separate local button can approve only a specific bounded slider edit or the user's literal text at a checked caret with the corresponding existing grant. The trusted parent must show the full edit and keep its short-lived token private. Once text entry begins, a stop can leave a prefix in the document. See the [guide protocol](docs/protocol.md#guided-tasks).

## Reporting

Use the repository’s private vulnerability reporting channel if enabled or contact the maintainer privately through a verified channel. If neither is available, ask for a private contact without disclosing details. Send only a minimal synthetic reproducer, OS/app versions and redacted event order. Never attach tokens, private instructions, account data or personal desktop content. There is no supported production release yet.
