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

Events have `{"v":1,"event":"state","data":{...}}`. `welcome` lists the planner's capabilities and limits. `state` carries the phase, mic, teaching mode, epoch, local message and usage. `transcript` replaces an interval at an increasing revision. `review` supplies the one-use nonce, verb, destination and exact local payload. A parent must use a separate trusted confirmation surface. `onset` marks the first local sound on an armed microphone. `composing` carries only `ns`, the time of the first user edit in the bar, and works with the mic off. Either can cause a temporary `holding` event. Clearing a draft never renews movement. `pace` reports the requested pause after each verified movement step in `seconds` when a spoken or typed pace change succeeds. Update the local indicator without sending a rounded slider value back. `brake` supplies sampled and settled values. `observation` is frame metadata only. `trace` reports redacted timing events including submission, proposal, policy, dispatch and evidence. The writer drops telemetry under pressure and fails closed if reliable notifications cannot be drained. The real-time stop gate runs before asyncio work. A sender must keep the control pipe responsive. A process-local desktop stop remains necessary.

### Stop while connecting

A trusted host can receive Stop before the child acknowledges `connect`. Cancel the pending grant locally, discard that attempt’s callbacks and keep the input gate closed. A startup cancellation needs a new selection. A stale `welcome` or `resume` cannot supply one.

Tandem’s reader retires earlier packets on a trusted halt or human intervention even before there is a session. An older `connect` can return `Superseded`. If opening was already underway the child can disconnect. If the connection completed first, Stop can leave it paused. Treat all three outcomes as requiring a deliberate user decision. The [test](testing.md#interrupt-a-connection) checks the state independently of the initial reply.

## Keep the full spoken instruction

For a trusted command channel, send `microphone` with `enabled: true` and `address: "name"` (default) or `"hands_free"` only after the user opts in. A `speech` packet carries the full local hypothesis, including the name, a unique `interval`, increasing `revision`, fixed `start_ns`, `end_ns`, `text` and `final`. Preserve negations on partial revisions. Supply a local monotonic timestamp in nanoseconds. Text from the provider, speakers, screen or other channels must never become microphone packets.

If an interval contains a negative fragment, a later revision cannot turn it into an instruction. After that or an incomplete invocation, ask the person to repeat the whole request starting with “Tandem”. A new interval alone cannot clear this check. Emergency voice controls can still reduce authority. Enforce the same rule in any host that handles Resume or continuation locally. A local decoder can still get the words wrong. Keep an independent stop mechanism available.

## Choosing a reading

`brake` is evidence. Wait for a separate `sample_offer` notice to show any buttons. The examples use a dummy all-zero token. A real offer carries a fresh, unpredictable value.

```json
{"v":1,"event":"sample_offer","data":{"active":true,"name":"Saturation","current":3,"earlier":1,"later":2,"token":"00000000000000000000000000000000"}}
```

Display the name literally, the present value and just the alternative readings supplied. Either `earlier` or `later` can be absent. They refer to time, independent of the direction of movement. No default selection. Only a distinct user decision should send this request.

```json
{"v":1,"id":12,"action":{"type":"choose_sample","choice":"earlier","token":"00000000000000000000000000000000"}}
```

`Client.choose_sample(token, choice)` accepts `earlier`, `later` or `keep`. The client supplies no value. Keep dismisses without posting task input. Other choices request a new verification and edit under the same grant. Clear the UI on a decision, replacement, local interruption, loss of session or `{"active":false}`. Never substitute a new token for one pressed earlier. Never log or share these notices with a planner. Readings expire after 45 seconds or when the stop state, host authorization or observed control changes. An offer can disappear earlier. A fresh authorization cannot revive it.

For the built-in picture only, an offer may include a positive `picture_frame` sequence. The Mac host can preview a distinct integral reading within five steps if that observation still belongs to the same uninterrupted run of rendered pixels and the same fence. Showing a copy cannot publish a frame, spend a choice or send a command. The response still carries just the side and token. Never use a client-provided value as a target. This capability does not apply to external windows.

## Guided tasks

Send a normal command beginning with `Help me`, `Walk me through` or `Guide me through`. The host asks for one suggestion, validates the visible target and returns status `guided`. Nothing is applied. `next step` asks for a new observation, `refresh step` checks the current one again and `end guide` dismisses it. Explicit clauses separated by “then” advance only on request. A guide ends after at most eight suggestions, with four brief context entries. The planner may see the current clause and prior suggested control names under the same sharing decision.

An ordinary how-to question can also start a guide. `show me around` starts a local, read-only tour of eligible controls. A tour makes no planner call and never gets an edit token. Each step checks a fresh view. Treat `tour` as the cue for next-control navigation. When the user asks “What does this do?”, a finalized, visible, locally identified control can be explained using two fresh observations. The response preserves the current guide position and invalidates a previous approval. A tentative cue, model coordinate or stale name is insufficient. A `question` asks for a reply. Send a normal command with `I mean …` or `reply to guide …`. A short answer can also work while a question is pending. It cannot approve a suggestion. Unconditional exits still take priority.

`guide` notices go to the trusted parent. When `active` is false, discard the card. Otherwise show `goal`, `number`, `total` (zero for an open goal) and `advice` as literal text. Mark `from_model` copy as untrusted. `applied` records a verified edit. `reading` can show a change observed during slider teaching. Require a stable pair of readings at least 150 ms apart for that report. It neither proves who changed the slider nor advances the guide. Do not log these notices or give a model access to them.

Offer a separate **Apply once** button only for a nonempty `edit` with a nonempty `token`. Display the **entire** edit verbatim. Submit `{"type":"apply_step","token":"…"}` once, with that exact token, only on a distinct user activation. Never expose this packet as a model tool, keyboard default or speech shortcut. The approval expires in 45 seconds. It is bound to one local control snapshot, grant, epoch, native fence and literal edit. If a check fails, show the refusal. Do not retry. Reset the UI on typing, speech onset, takeover, permission changes and disconnect. A posted event cannot be recalled. Text insertion may have partially completed when interrupted.

### Read-only topics

A question can include an optional `explore` object. Render the two or three literal headings in order, with one-based numbers. Keep the normal reply field available. Older clients can ignore the field.

```json
{"explore":{"id":"00000000000000000000000000000000","titles":["Color intensity","Light or dark","Warm or cool"]}}
```

For the second button, send `{"type":"show_option","id":"00000000000000000000000000000000","number":2}` using that question’s ID. In the Python SDK use `await client.show_option(menu["id"], 2)`. The ID is a routing key for a question. It is invalid as an edit token. A spoken or typed “Show option two” refers to the current question. If the session requires an address, say “Tandem, show option two.”

These headings come from a local vocabulary. The host binds them to distinct visible controls for up to 45 seconds. A changed observation or epoch retires them, and a stale button also fails after a native fence change. Focus can briefly move to the trusted reply field while typing. Highlighting requires two fresh, focused, matching observations. It starts a one-control tour with no model call and no edit. Discard old buttons even if a later question has the same headings. If the choices disappear, a reply can still refine the suggestion.

### In-app picture comparison

A guide for the built-in practice picture can also contain `"picture":{"frame":12,"name":"Warmth","before":0,"after":1}`. Only the local host creates this field, after validating a small integer adjustment. It identifies an observation in that host. Match the numbers to the displayed edit and check the frame, fence and current revision before rendering a separate comparison. Neither a preview nor a toggle sends a packet, changes the baseline or certifies the render as the current edit. Drop it when the guide or picture changes. Approval still requires the same **Apply once** decision. The host can illustrate an unbroken run of identical rendered observations on the same fence. The ten-observation limit for an input submission remains separate.

## Native route

The parent opens a 0600 FIFO inside a fresh 0700 directory. In response to a single outstanding `host.capture` it sends two big-endian UInt32 byte lengths, a UTF-8 Snapshot header and JPEG bytes. See [native.py](../aftertouch/desktop/native.py) for exact constraints. No media in control messages. The image is for one selected window, including neither other windows nor the bar. Bounds are top-left-origin logical desktop points. Model coordinates are local image pixels. Stamps are monotonic nanoseconds shared on one machine, never wall-clock timestamps.

In the first screen capture only, a busy macOS window-list read can wait 80 ms and then 160 ms before starting a clean observation. No such restart begins at or after 860 ms. The request, interruption counter and zero submissions must still agree after each wait. A permission failure or change of scope ends the attempt.

Before the first input on a screen-based connection, one image response may take up to 2.25 seconds to drain, or 3 seconds for startup. A response past the normal 1.1-second limit is discarded. The next image must be fresh. A native tour may wait up to 2.7 seconds per reading. Receipt checks, input deadlines, frame ages and stop processing are unchanged.

A stationary external AX slider change or a single typed character with a matching **posted** receipt can wait up to 680 ms for one more fresh observation if no usable post-call frame arrived in 950 ms. Any evaluated frame, hold, expired grant, new fence or stopped session precludes this extra wait. The check cannot issue input. An uncertain outcome requires inspection by the person.

A busy `AXTitle` read during the first capture carrying a successful character receipt may be read again once on the identical AX element. The receipt, frame order, editor, epoch, serial, fence and active grant must match. Both sides of the second read must fall within 400 ms of the post returning. Both inspections around the image share that one allowance. No complete capture, write, preflight or returned value is repeated. Any failed write still closes the gate.

For a delayed character, require the same native window, document, other controls and receipt. Only one observed transition may separate the old and current frames. The entire expected document, focus, field identity, empty selection and exact caret must match. A successful check confirms just that character. The next character still requires the original live ticket and normal preflight. A posted write is never sent again.

Before posting a new character after a verified prefix, the last observation wait can skip older images until one is at most 88 ms old. The preceding verified frame, session, target, controls, scene and input fence must agree. This shares the existing 1,380 ms read budget and does not extend the ticket or the 200 ms input deadline. On interruption, a `text_held` trace can identify `target`, `preflight`, `submit`, `verify` or `expiry`. It contains no text, error messages or selection details.

Two opt-in, mutually exclusive connections carry **zero JPEG bytes** and still require a header. Set the same flag on `connect` and every `Snapshot`. Each requires one surface, a local planner that works without images, no remote consent, no focus or text grant, pointer `[-1, -1]` and no field content, selection or caret.

* `teaching_labels: true` is read-only. Set all control grants to false. The surface represents a selected window.
* `local_sliders: true` is for the host’s isolated picture panel. Set `control` and `sliders` to true to describe the ceiling. Start in teaching mode with the native gate disarmed. Only a separate user action enables edits. Include `render_hash` for the displayed picture, unique sliders with bounded values and geometry relative to that panel. Only `set` on one of those controls is eligible. No desktop posting path exists for this surface.

The parent checks its own fence immediately on user interruption. `host.epoch` also mirrors runtime invalidations. A `host.input` is a short-lived request to revalidate and post one stroke in the parent. It must match both counters, the exact surface, element, geometry, state, focus, serial and lifetime. Queueing never proves delivery. The next frame after processing a request carries a single-use receipt with the matching serial, window, frame, epoch, fence, native start and finish times and `posted`, `refused` or `expired`. A known refusal defeats even a matching visual change. A post still needs evidence. A transport break or uncertain AX failure cancels the session. `host.release` is reserved for release of agent-owned buttons. The Mac host has no raw button path. `overlay` is local structured geometry, never document evidence. See the Swift tests for stale delivery, expiry and duplicate protections.

An `expired` receipt proves the locked preflight declined a stroke **before** calling the OS or changing the practice picture. The native gate permanently consumes the serial. Start and finish times must match. The post deadline remains 200 ms or the remaining authorization time, whichever is shorter.

* For text, the host can report a pre-call refusal up to 50 ms after expiry. Only for a consecutive character with `report_expiry: true` may it report the refusal up to 150 ms after expiry. Both sides require a preceding posted character on that field, consecutive serials, a newer frame, the same window, epoch and fence. The executor must have verified the prefix on the same revision. Only the first confirming image can request the longer reporting interval.
* A fresh check of an unentered character requires the first observation carrying the refusal to match the prior document, controls, content, caret, focus and pixels with no intervening observed scene change. It must be at most 88 ms old at the start of that check. Missing the reporting interval, losing a receipt or seeing a possible write ends the attempt. The 200 ms input limit never increases.
* For native **Go to end**, the Mac host sets an empty Accessibility selection at the end of the checked text. This exact operation can opt in with `report_expiry: true`. A refusal up to 50 ms after the deadline can qualify for one new check. The field, content, original caret and absence of a selection must still match. There is no general shortcut retry.
* An absolute slider submission can opt in to a non-delivery receipt with `report_expiry: true`. The receiver can report the refusal up to 150 ms after expiry. Only a single stationary adjustment can be checked again. The first coherent observation carrying the receipt must still be fresh, including its original timestamp, and match both the control snapshot and the rendered image. Continuous gestures, pointer events and key presses cannot take this path.

The second check uses the original ticket and a new serial. A second expiry ends the attempt. Missing or altered receipts, an attempted call and unknown delivery can never support it. Report only verified progress. Inspect the actual file before a new request.

`switch` accepts locally declared aliases only. The existing profile's local-only ceiling and budgets remain in effect. A switch drops pending context and authority. A new remote destination requires its exact destination string and an explicit resume. `answer` is not a text prompt and must never be exposed as a model tool.
