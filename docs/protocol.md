# Local interface, version 1

`tandem schema` prints the packet, reply and event envelopes. The trusted parent starts one child per session. On Linux the selected windows and maximum grants are fixed on the command line. On macOS the parent is the native host and supplies a selected surface in the first packet. No listening TCP port, bearer token or plug-in path in a packet. An executable extension has normal process privileges and must be trusted.

Each UTF-8 JSON object ends with LF and fits in 65,536 bytes including LF. Versions and integer IDs are mandatory, with strictly increasing IDs in 1…2⁵³−1. A malformed request, duplicated key, duplicate request or broken stream ends the session. Up to 48 requests may be outstanding. Consume notices while waiting for replies. Use the separate halt route to interrupt a command, including during planning or review. Closing a client without reading the last reply aborts work.

```json
{"v":1,"id":1,"action":{"type":"connect","control":true,"sliders":true}}
{"v":1,"id":2,"action":{"type":"command","text":"Show me saturation."}}
{"v":1,"id":3,"action":{"type":"halt","reason":"pause"}}
{"v":1,"id":4,"action":{"type":"disconnect"}}
```

The child replies once per accepted request with `{"v":1,"reply":2,"ok":true,"data":{...}}`. Replies can arrive out of order. `ok` describes protocol handling. Inspect the operation's `status`. Only `verified` reports independent evidence of an effect. A refused proposal normally has status `held`. Malformed transport, stale reviews and unavailable capabilities can yield `ok:false`.

Events have `{"v":1,"event":"state","data":{...}}`. `welcome` lists the planner's capabilities and limits. `state` carries the phase, mic, teaching mode, epoch, local message and usage. `transcript` replaces an interval at an increasing revision. `review` supplies the one-use nonce, verb, destination and exact local payload. A parent must use a separate trusted confirmation surface. `onset` marks the first local sound on an armed microphone. `composing` carries only `ns`, the time of the first user edit in the bar, and works with the mic off. Either can cause a temporary `holding` event. Clearing a draft never renews movement. `brake` supplies sampled and settled values. `observation` is frame metadata only. `trace` reports redacted timing events including submission, proposal, policy, dispatch and evidence. The writer drops telemetry under pressure and fails closed if reliable notifications cannot be drained. The real-time stop gate runs before asyncio work. A sender must keep the control pipe responsive. A process-local desktop stop remains necessary.

## Guided tasks

Send a normal command beginning with `Help me`, `Walk me through` or `Guide me through`. The host asks for one suggestion, validates the visible target and returns status `guided`. Nothing is applied. `next step` asks for a new observation, `refresh step` checks the current one again and `end guide` dismisses it. Explicit clauses separated by “then” advance only on request. A guide ends after at most eight suggestions, with four brief context entries. The planner may see the current clause and prior suggested control names under the same sharing decision.

`guide` notices go to the trusted parent. When `active` is false, discard the card. Otherwise show `goal`, `number`, `total` (zero for an open goal) and `advice` as literal text. Mark `from_model` copy as untrusted. `applied` records a verified edit. Do not log these notices or give a model access to them.

Offer a separate **Apply once** button only for a nonempty `edit` with a nonempty `token`. Display the **entire** edit verbatim. Submit `{"type":"apply_step","token":"…"}` once, with that exact token, only on a distinct user activation. Never expose this packet as a model tool, keyboard default or speech shortcut. The approval expires in 45 seconds. It is bound to one local control snapshot, grant, epoch, native fence and literal edit. If a check fails, show the refusal. Do not retry. Reset the UI on typing, speech onset, takeover, permission changes and disconnect. A posted event cannot be recalled. Text insertion may have partially completed when interrupted.

## Native route

The parent opens a 0600 FIFO inside a fresh 0700 directory. In response to a single outstanding `host.capture` it sends two big-endian UInt32 byte lengths, a UTF-8 Snapshot header and JPEG bytes. See [native.py](../aftertouch/desktop/native.py) for exact constraints. No media in control messages. The image is for one selected window, including neither other windows nor the bar. Bounds are top-left-origin logical desktop points. Model coordinates are local image pixels. Stamps are monotonic nanoseconds shared on one machine, never wall-clock timestamps.

The parent checks its own fence immediately on user interruption. `host.epoch` also mirrors runtime invalidations. A `host.input` is a short-lived request to revalidate and post one stroke in the parent. It must match both counters, the exact surface, element, geometry, state, focus, serial and lifetime. Queueing never proves delivery. The next frame after processing a request carries a single-use receipt with the matching serial, window, frame, epoch, fence, native start and finish times and `posted` or `refused`. A known refusal defeats even a matching visual change. A post still needs evidence. A transport break or uncertain AX failure cancels the session. `host.release` is reserved for release of agent-owned buttons. The Mac host has no raw button path. `overlay` is local structured geometry, never document evidence. See the Swift tests for stale delivery, expiry and duplicate protections.

`switch` accepts locally declared aliases only. The existing profile's local-only ceiling and budgets remain in effect. A switch drops pending context and authority. A new remote destination requires its exact destination string and an explicit resume. `answer` is not a text prompt and must never be exposed as a model tool.
