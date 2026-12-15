# Contributing to Tandem

A good change makes it easier to tell what will happen, to stop it or to verify it afterward. Start with a failing task on a disposable desktop. Keep a user's words, an adapter's suggestion and a host's permission separate.

[Install and test](docs/testing.md) · [Protocol](docs/protocol.md) · [Roadmap](ROADMAP.md) · [Security](SECURITY.md)

## Help without writing code

[Describe one confusing moment](https://github.com/roshanr11/tandem/issues/new?template=interaction.yml) with a made-up example. A useful report could be “I wanted to soften the colors. I tried ‘make it less loud’ and didn’t know which slider to move.” A phrase that works in your everyday vocabulary can guide both language tests and interface design.

For a [reproducible problem](https://github.com/roshanr11/tandem/issues/new?template=reproduce.yml), include the platform and a short path through a practice task. Keep screenshots, transcripts, logs, paths and personal information out of public issues. For unexpected input, failed interruption or disclosure follow [SECURITY.md](SECURITY.md).

## Add a planner

The [Marker example](examples/marker) is a small, separately installable planner. It can point to a slider by name or ask a question. It has no instructions for editing. From the repository root, with [uv](https://docs.astral.sh/uv/) installed, try

```sh
./scripts/check-planner
```

This builds Tandem as a wheel, installs both packages into a temporary environment and loads the planner through its installed entry point. The [check](examples/check_marker.py) runs outside the checkout with Python's isolated mode. Expect two correct hints and five questions. No desktop, model or key is needed. Initial dependency and build tool downloads need network access. Your current environment and profile stay unchanged.

With the [Linux headless packages](docs/testing.md#install-on-linux), add `--desktop` to run a [real SDK session](examples/marker_lesson.py) in a private X11 display. Check where the outline appears, whether clicks can pass through it and what the editor received. The plugin has no grant to change the picture.

To write a planner, copy [the three files](examples/marker) to a separate directory. Choose a unique distribution, module and entry point name.

1. In [the planner](examples/marker/tandem_marker.py), declare `capabilities`, implement `async propose(self, request)` and release resources in `async close(self)`. A proposal can request a cue or ask for clarification.
2. In [pyproject.toml](examples/marker/pyproject.toml), register your factory under `aftertouch.planners`. The entry named `marker` points to `tandem_marker:Marker`. The factory receives the operator's [provider configuration](aftertouch/config.py).
3. Set `adapter = "plugin-marker"` in [the local profile](examples/marker/profile.toml) or use your new name after `plugin-`. Keep `local_only = true` for on-device use.

To experiment with this example in a development checkout, use a dedicated environment.

```sh
UV_PROJECT_ENVIRONMENT=.venv-marker uv sync --locked --no-dev --python 3.12
uv pip install --python .venv-marker/bin/python -e examples/marker
.venv-marker/bin/tandem doctor --config examples/marker/profile.toml
.venv-marker/bin/python -I examples/check_marker.py examples/marker/profile.toml
```

**Review a plugin before installing it.** It runs as trusted Python code with access to the request, including its frame. Even `doctor` constructs the planner. The declared modalities and local-only setting cannot sandbox an extension. The separate `check-model` probe only supports built-in request and response adapters.

The public command is `tandem`. The import, entry point group and environment prefix retain the original `aftertouch` names. The profile loader requires exactly one matching entry point. A control packet cannot supply a module name. The Mac app bundles a fixed list of trusted profiles.

For model-backed planners use [the adapter interface](aftertouch/adapters/base.py) and one strict, complete proposal. Submit no OS events. Declare the true destination, limits and cancellation behavior. Do not forward the entire frame object. Serialize only the explicitly allowed context. Missing targets should produce a question. Test a cancellation-resistant response, a changed target, a malformed or duplicate call and an uncertain effect. Extend [the common contract cases](tests/test_adapters.py) and check that replayed outputs cannot dispatch twice. The [SDK example](examples/session.py) shows event consumption, review, cancellation and disconnect.

## Before opening a change

Run Ruff, the relevant desktop tests and the [same seeds](docs/testing.md) for any performance claim. Include failures, refusals and non-ideal results. Distinguish software-injected input, model inference, protocol stubs and human tests. Do not add model weights, personal traces or account material. Contributions should be available under Apache-2.0 with required notices. For security-sensitive reports follow [SECURITY.md](SECURITY.md).
