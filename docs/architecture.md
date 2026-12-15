# Follow one instruction

1. A trusted client chooses a destination and a ceiling on what can be observed and edited. [Service](../aftertouch/service.py) and [Session](../aftertouch/session.py) own that authority. The [v1 interface](protocol.md) serves native and headless clients. A trusted in-process host can use Session directly.
2. [Perception](../aftertouch/perception.py) samples independently of planning. The [timeline](../aftertouch/timing.py) keeps a newest image and bounded facts about earlier values, input and speech. A user point is distinct from agent motion. Provider observations have their own count. A live transport can drop superseded frames.
3. [Speech](../aftertouch/speech.py) and [steering](../aftertouch/steering.py) bind revisions to intervals. A local onset can hold work before recognition completes. A stable partial instruction can start a proposal or highlight. A changed clause retires it. A final instruction still needs fresh evidence.
4. A [planner](../aftertouch/adapters/base.py) proposes one operation. [Grounding](../aftertouch/pointing.py) locates the referent. [Policy](../aftertouch/policy.py) checks the instruction, role, grant and consequences. An independent reviewer or optional probe can narrow permissions. Physical takeover, changed scope and newer intent retire outstanding work.
5. [Executor](../aftertouch/executor.py) splits a gesture into small operations with postconditions. [Gate](../aftertouch/gate.py) serializes the last validity check with dispatch. Slow preparation happens outside that lock. A gesture has a three-second initial lease, a six-second ceiling and a step limit. A separately bound correction is never an implicit continuation.
6. The [Linux host](../aftertouch/desktop/x11.py) uses window captures, AT-SPI or pixel readers and bounded OS input. The [Mac parent](../macOS/Sources/Aftertouch) checks its own fence and performs a narrow set of Accessibility actions. A receipt is useful for causal ordering. An independent observed change is needed to claim success. A potentially delivered action must not be replayed on timeout.
7. Selective restore remembers the property and verified previous value. Identity, current value and precision must agree. Simple history cannot recover arbitrary document state. [The scorer](../lab) operates separately from the providers. It can save and inspect synthetic files after the session ends. Those checks and paths are unavailable to the task agent.

### Three ways to help

* A [tour](../aftertouch/tour.py) enumerates visible controls locally. Teaching can [track a manual change](../aftertouch/guidance.py) without enabling input or advancing the task.
* A [guide](../aftertouch/guidance.py) accepts a goal in the user’s own words. A question can narrow it. A step can show a cue, advice or one literal edit. Only the trusted client sees an approval token. It expires, belongs to a checked state and is consumed once.
* Direct instructions can act within a grant. A [native interlock](../macOS/Sources/BarCore/Control.swift) checks the host’s own authority at the last moment. A successful receipt still needs a separate readback. [Protocol details](protocol.md#native-route) distinguish pre-call expiry from a possibly delivered event.

The [Mac picture lesson](../macOS/Sources/Aftertouch/PictureLesson.swift) and [Cove](../macOS/Sources/Cove) share an image renderer. The first exposes only the bar’s three sliders and a digest of its preview. The second is an ordinary separate app, reached through the same inspection and intervention code as other windows.

### Where to extend

Use [provider profiles](models.md) for planner selection, [the contributor example](../CONTRIBUTING.md) for a new planner, [pointer constraints](../aftertouch/pointer.py) for a specialist and [the peer runner](peer.md) for a completely different harness. OS hosts and plugins are trusted code. Schema validation alone cannot sandbox a plugin.
