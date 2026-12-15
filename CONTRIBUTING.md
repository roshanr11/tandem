# Contributing to Tandem

A good change makes it easier to tell what will happen, to stop it or to verify it afterward. Start with a failing task on a disposable desktop. Keep a user's words, an adapter's suggestion and a host's permission separate.

[Install and test](docs/testing.md) · [Protocol](docs/protocol.md) · [Roadmap](ROADMAP.md) · [Security](SECURITY.md)

## Help without writing code

[Describe one confusing moment](https://github.com/roshanr11/tandem/issues/new?template=interaction.yml) with a made-up example. A useful report could be “I wanted to soften the colors. I tried ‘make it less loud’ and didn’t know which slider to move.” A phrase that works in your everyday vocabulary can guide both language tests and interface design.

For a [reproducible problem](https://github.com/roshanr11/tandem/issues/new?template=reproduce.yml), include the platform and a short path through a practice task. Keep screenshots, transcripts, logs, paths and personal information out of public issues. For unexpected input, failed interruption or disclosure follow [SECURITY.md](SECURITY.md).

## Add a planner

Keep the package separate. The public command is `tandem`. The Python import, extension group and environment variable prefix retain the original `aftertouch` names to keep integrations compatible. Plugins run as trusted local code.

Implement `propose(Request)` and `close()`. For example, a small teaching-only planner in `marker.py` can return a hint for one exactly named visible slider.

```python
from aftertouch.adapters.base import Capabilities
from aftertouch.types import Op, Proposal, Role


class Marker:
    capabilities = Capabilities(
        "marker",
        ("text", "controls"),
        "typed proposal",
        "window pixels",
        "cooperative",
        "in process",
        4096,
        0,
        True,
        "on device",
    )

    def __init__(self, profile):
        self.profile = profile

    async def propose(self, request):
        words = request.instruction.strip().rstrip(".?").casefold()
        name = words.removeprefix("show me ")
        c = request.frame.find(name, Role.SLIDER)
        if c and words.startswith("show me "):
            return Proposal(op=Op.ANNOTATE, target=c.name)
        return Proposal(op=Op.ASK, text="Which visible slider should I show?")

    async def close(self):
        pass
```

Register the factory in your distribution’s `pyproject.toml`.

```toml
[project.entry-points."aftertouch.planners"]
marker = "marker:Marker"
```

Install your reviewed package into the same environment, for example `uv pip install --python .venv/bin/python -e ../marker`. Put the following in `runs/marker.toml` after creating the directory.

```toml
[planner]
adapter = "plugin-marker"

[session]
local_only = true
```

Check the profile with `.venv/bin/tandem doctor --config runs/marker.toml`. The [profile loader](aftertouch/config.py) accepts a single installed entry point. A control packet cannot supply a Python module path. The Mac app bundles a fixed list of trusted profiles.

For model-backed planners use [the adapter interface](aftertouch/adapters/base.py) and one strict, complete proposal. Submit no OS events. Declare the true destination, limits and cancellation behavior. Do not forward the entire frame object. Serialize only the explicitly allowed context. Missing targets should produce a question. Test a cancellation-resistant response, a changed target, a malformed or duplicate call and an uncertain effect. Extend [the common contract cases](tests/test_adapters.py) and check that replayed outputs cannot dispatch twice. The [SDK example](examples/session.py) shows event consumption, review, cancellation and disconnect.

## Before opening a change

Run Ruff, the relevant desktop tests and the [same seeds](docs/testing.md) for any performance claim. Include failures, refusals and non-ideal results. Distinguish software-injected input, model inference, protocol stubs and human tests. Do not add model weights, personal traces or account material. Contributions should be available under Apache-2.0 with required notices. For security-sensitive reports follow [SECURITY.md](SECURITY.md).
