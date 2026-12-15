# Changelog

## v0.1.0-alpha.1 · 2026-12-15

First source alpha of Tandem. The goal is to keep the person editing in control of timing, model choice and permission to act.

* Local runtime, Python SDK, versioned child protocol, scoped capture, changing speech intervals, bounded gestures and selective restore.
* Linux practice bar, synthetic documents, Inkscape and Kdenlive workflows, two-window text editing, independent scoring and redacted failure timelines.
* Optional local Vosk, llama.cpp and Ollama. Experimental Dexter pointer worker. OpenAI Responses and Gemini Live transports tested with local stubs.
* SwiftUI and AppKit Mac reference client, local voice rehearsal, ScreenCaptureKit and Accessibility host. Native build and input behavior require verification on a Mac.

Start with [the offline demo](README.md#quickstart). Use disposable work. A stop cannot recall an input already posted. Recognition can miss or mishear commands. The scripted editor tasks cover narrow layouts. Dexter's CPU predictions expired. No general desktop safety or accessibility claim is made. See [known failures](docs/testing.md), [privacy and security](SECURITY.md) and [how to contribute](CONTRIBUTING.md).
