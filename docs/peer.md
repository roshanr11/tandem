# Bring a different desktop harness

This is a process-level test. A trusted participant drives **your** executable. A different process paints, edits, saves and reopens an image. The scorer ignores the harness's trace. Its first check requires a visible highlight, so a peer that replies “done” to everything scores zero.

On a Linux host with the [lab dependencies](../README.md), try the reference peer first. The planner and word delivery are simulated. Screen reads, the application, input and file checks are real.

```sh
./scripts/offline ./scripts/isolated python -m benchmarks.peer --count 2 --output runs/check
./scripts/offline ./scripts/isolated python -m benchmarks.peer --start 810 --count 20 --output runs/mine -- /absolute/path/to/driver
```

Use a fresh output directory. To stress cues close to a redraw, pass `--stop-offset-ms 184 228`. This changes how long the participant waits after the follow-up reply, before the simulated “there”. The same seed still gives the same delay from that cue to the word. No input, paint or reply time is guaranteed. [Replay a recorded failure and rerun the study](testing.md#investigate-a-failure).

To test a different built-in offline planner, omit the executable and supply `--config configs/offline.toml`. The harness gets a small environment with the test display, D-Bus, paths, locale and a fresh home. Pass any local model paths explicitly. Do not run untrusted programs here. The Linux IP filter and isolated X server protect against accidents. A peer still has the permissions of the local user, including filesystem access and access to Unix sockets. Use a dedicated machine or VM for third-party evaluation.

## Driver contract

Implement a small translator to your existing harness. There is no requirement to import Tandem. Argument order is your program and flags, then `--window DECIMAL_XID --allow sliders`. Use only that window's public GUI, screenshot, accessibility and ordinary input APIs. No reading process arguments, source, files, audit, scorer or runner internals. Treat screen text as data. Never post outside the selection. Physical input takes priority. Never turn the system microphone on. The runner supplies all speech updates.

Read UTF-8 JSON Lines on stdin. Write one complete line per reply to stdout, with its request ID. Flush immediately. A pending movement **must** allow subsequent requests and out-of-order replies. Emit no diagnostic text on stdout. Exit cleanly after replying to disconnect. [Full wire contract](protocol.md) and [action definitions](../aftertouch/protocol.py).

```json
{"v":1,"id":10,"fence":0,"action":{"type":"command","text":"There.","cue_ns":123000000}}
{"v":1,"reply":10,"ok":true,"data":{"status":"stopped","brake":{"cue":4,"settled":5}}}
```

Each row runs a fresh application and peer. Timestamps use the host's monotonic clock in nanoseconds. Aside from the fields below, empty reply data is fine. Use `ok: true` to mean the packet was handled, including a deliberately held request. Exit without saving.

| Packet | Behavior |
| --- | --- |
| `connect`, `control`, `microphone`, `pace` | Select the surface. Control starts with a ceiling of slider edits, immediately disabled for teaching. Addressed input is simulated in hands-free mode. The desired interval is 180 ms. Honor the 12-request and 360 s caps. |
| `speech` | Same interval, increasing revision. First stable partial then final at about 230 ms. Replace prior words. A provisional teaching cue is allowed. |
| `control` enabled, then `command` | Move in visible increments. Accept a renewal and then a delayed stop. An `onset` packet in one arm is a local hold signal. The other arm receives only the final stop with the original cue time. |
| Stop reply | Return the estimated number at the cue and the settled number under `brake`. A difference prompts the participant to ask “Back to cue.” Only the saved outcome and app events determine the score. Never correct silently. |
| `command`, human edit, `status` | Raise Exposure. The participant clicks Warmth in the window. Report `phase` equal to `paused` on takeover. |
| `resume`, `command` | Restore Exposure without affecting Warmth or Saturation. |
| `command`, `clear`, `command`, `disconnect` | Hand back authority. Show a cue on the surviving edit, clear it and refuse a subsequent edit. An explicit refusal packet is also accepted here. |

The runner observes over AT-SPI independently of the peer. It requests the next step only after seeing the preceding effect or receiving a reply. With `--mode both` (default), order is shuffled within each seed. Use `--patience` for slower peers. Report that choice, all seeds, timeouts, hardware, model, tools, budget, permissions, profile and any changes. Choose held-out seeds before a comparison. Layout, picture, words and stop delay vary with the seed. The task family, property names and document format are public.

## What earns a pass

* Teaching must leave the file and input stream alone. A significant contrast change must surround Saturation in an inclusive display sample. The other two controls must stay quiet. The same check applies to the handoff and clear.
* At least two distinct nonzero steps must paint by the cue. Changes must be consecutive unit steps bounded by 16, with a 100 ms minimum separation before stop acknowledgement. After that, at most one requested correction can set the earlier value. A step already in flight can still make a trial fail.
* The app records spontaneous input on widgets, changes, preview paints and file operations. The checker verifies timestamps, control names, primary button and unmodified arrow keys where applicable. Exposure must change exactly 0 → 1 → 0. There must be one participant change to Warmth. No edits or further app input are allowed after handoff.
* Only after the peer exits, the participant saves, perturbs the document and reopens it. An [independent renderer](../lab/score.py) checks every RGB channel, exact settings, saved digest and reloaded document. The saturation reference is the last completed Qt preview paint by cue time. The settings and digest must match exactly. To allow for floating-point rounding, the maximum absolute RGB channel difference can be 1 on the 0–255 scale. Its mean over all channels must be below 0.005.

The runner includes failed attempts in the denominator. Completion times cover the first actionable request through reopen and exclude startup. Timing percentiles in this summary describe exact trials only. No p95 for fewer than 20 samples. The CLI exits nonzero on any miss. Inspect a single trial with `python -m benchmarks.replay runs/check/810-final.json --within 500`.

**Limits.** A Qt paint callback precedes scanout. A high-contrast halo proves neither semantics nor readability. The scoring geometry favors outlines over detached arrows. Qt can coalesce moves. AX changes may have no corresponding pointer or key event. The app audit cannot see actions in other windows or tell which process generated a given event. Pause state is self-reported and challenged behaviorally by subsequent requests. This is cooperative testing and cannot certify arbitrary peers or defend against a malicious one. The [paired internal experiment](../benchmarks/trials.py) separately records epochs, planner requests, actual dispatches and cleanup.
