# Inside the Tandem lab

**If you say “stop” during a drag, the picture might still change.** We wanted to know exactly when that happens. So we put a second program on the desktop to watch the input, reopened the files and kept the trials that went wrong.

[Stop](#what-happens-when-i-interrupt) · [Replay](#what-was-on-the-picture-when-i-said-there) · [Speed](#what-makes-a-cue-feel-immediate) · [Saved work](#did-it-save-the-right-thing) · [Intent](#what-if-i-change-my-mind) · [Voice](#what-if-i-pause-mid-sentence) · [Models](#when-should-the-guide-ask) · [Mac](#what-ran-on-a-mac) · [Reproduce](#check-the-numbers)

These are development experiments. Linux tests use disposable desktops and scripted participants. We identify simulated timing, synthetic audio and hosted hardware separately. We haven’t measured usability with people who depend on accessible input.

## What happens when I interrupt?

We delayed a final pixel check by 68–124 ms, then asked a second thread to stop the action while that check was still running. Half the trials began before a press. In the other half the pointer button was down.

[![46 of 48 original trials posted task input after the stop signal. Under the same delays, the revision posted none.](media/stop.svg)](../results/control/stop-reserved.json)

The slow check was holding a lock that Stop needed. Moving the check outside the final decision let Stop invalidate the pending work. Before a press, p95 time to block fell from **119.454 to 0.063 ms** on this deliberately stalled path. A button release could still take time.

[Original 48](../results/control/stop-before-check.json) · [Revised 48](../results/control/stop-reserved.json) · [Inject the delay](../benchmarks/fence.py) · [Inspect the gate](../aftertouch/gate.py)

**On a loaded desktop**, a second input source interrupted 32 slider moves and 32 drags. A planner reply arrived two seconds late. Across [64 attempts](../results/control/brake-refresh.json), the gate blocked new task input in **1.576 ms at p95** from receipt. No stale task input was posted. All 32 drags needed a release. **31 drops became visible after acknowledgment.** An event already posted can still take effect. Check the result before you resume.

**We repeated both tests on [b650cad](https://github.com/roshanr11/tandem/commit/b650cad3fcc23d9059b499f522bf4cd3ea8aeaf2).** The [same 48 delays](../results/control/fence-b650cad.json) produced no new task input after the signal. The [64 desktop interruptions](../results/control/brake-b650cad.json) measured 0.973 ms at p95 from receipt to block and 2.043 ms from injection. All 32 drags needed releases. This time 28 drops appeared after acknowledgment. Timing varies with system load.

<details>
<summary><strong>What if I press Stop before the window even connects?</strong></summary>

The original service could receive Connect and Stop together, refuse Stop because setup was incomplete and finish connecting. We ran the real command bar service and Cove in separate processes. Each attempt used a new window. In half the interruptions we sent Stop. In the rest we sent a trusted keyboard takeover notification.

| After both replies | [Before](../results/control/opening-12b2143.json) | [After](../results/control/opening.json) |
| --- | ---: | ---: |
| Still ready after Stop | 20/20 | 0/20 |
| Still ready after takeover | 20/20 | 0/20 |
| Ordinary connection followed by one verified edit | 20/20 | 20/20 |

No interrupted trial requested an edit. Cove recorded no slider changes in those trials. The bug was the permission left active. Now the reader cancels earlier requests even while the session is starting. The Mac app also cancels the pending selection. [Reproduce the test](testing.md#interrupt-a-connection) · [Read the tests](../tests/test_opening.py)

</details>

<details>
<summary><strong>If the mic stops working, can a queued edit slip through?</strong></summary>

We made a fake microphone wait for a pending write **before** it could finish closing. We froze the clock so the write couldn't just expire. In every case we first proved that the writer could accept an input.

| During cleanup | Writer entered | With two steps deliberately reversed |
| --- | ---: | ---: |
| Swift · four audio failures × four kinds of input | 0/16 | 16/16 |
| Python · interrupted audio or disconnect | 0/2 | 2/2 |

The right column comes from temporary broken copies. The tests caught every change in order. These are checks of the local gate with in-memory writers. A microphone may still take time to close, and a posted event can still appear.

[Repeat the experiment](testing.md#when-a-microphone-stalls) · [Swift](../macOS/Tests/BarCoreTests/VoiceTests.swift) · [Python](../tests/test_speech.py)

</details>

## What was on the picture when I said “there”?

**You want to keep the color you just saw. Which number should the file contain?** In this recorded failure, the editor updated a slider and then drew a new preview. The simulated cue arrived between those events.

[![Trial 810. Saturation changed from 2 to 3 about 10.95 ms before the cue. The new preview finished drawing 1.09 ms after it.](media/at-the-cue.svg)](../results/failures/peer-initial.jsonl)

<details>
<summary><strong>See what the file contained and replay the mistake</strong></summary>

**The file held 3. The scorer expected 2.** The slider reached 4 before the delayed word arrived. A correction brought it back to 3. At cue time, though, the last completed preview was still 2. We use the end of the Qt paint routine as a reference. We can’t tell exactly what reached the display or what a person saw.

Read the [recording](../results/failures/peer-initial.jsonl) with just Python. No app opens and no input goes to the desktop. Omit `--within 80` to follow the rest of the edit.

```sh
python3 -m benchmarks.replay results/failures/peer-initial.jsonl --within 80
python3 -m benchmarks.replay results/slider/3182-final.json --within 80
```

In the [second recording](../results/slider/3182-final.json), the slider changed **0.51 ms before** the cue and the preview finished **11.87 ms after**. The requested correction saved **2**. It was a new edit. The input that moved the slider to 3 had already taken effect.

**Can a different program catch this?** A [separate participant](peer.md) gives the instructions, checks the guidance, makes an unrelated change and saves after Tandem exits. It compares the reopened work against an [independent calculation](../lab/score.py). The planner and speech timing are simulated. The display, app, input and saved picture are real.

**A pass can miss the interesting case.** [Forty repeats](../results/slider/peer-256d5fe.json) all passed. No cue fell between a change and its paint. We moved the cues later and ran [40 fresh trials](../results/slider/peer-late.json). Six landed in that gap. All 40 saved pictures matched the reference in every color channel.

[First 40 trials](../results/slider/peer-initial.json) · [40 follow-ups](../results/slider/peer.json) · [Scoring, tolerances and reproduction](testing.md#investigate-a-failure)

</details>

## What makes a cue feel immediate?

We played the same 20 scenarios through five strategies in shuffled order. The editor, input, capture and saved documents were real. A simulator supplied the planner and speech delays. An exact trial also had to preserve the value seen at the cue, survive an intervening edit and undo only the requested change.

[![First cue in all 100 attempts. Serial 403 ms and 17 exact. Concurrent 348 ms and 20 exact. Early cue 119 ms and 19 exact. Prepared 113 ms and 20 exact. Pixel route 118 ms and 20 exact.](media/first-cue.svg)](../results/slider/paired4.json)

Observing while the planner worked let the guide point sooner. With early cues and reuse of validated preparation, the first cue appeared earlier than the serial path in **20 of 20 pairs**, by a median **279 ms**. The prepared task still took **2.55 s** at the median. A quick hint and a finished edit are different milestones.

The chart includes every attempt. The [original table](testing.md#compare-interaction-strategies) conditions latency on exact results. That’s why its serial median is 400 ms. [Trial records](../results/slider/paired4.json) · [Run the comparison](../benchmarks/trials.py)

**Did it hold up?** In [another 100 attempts](../results/slider/paired-918d280.json) on 20 new seeds, the prepared path again got there first in every pair. The median gain over serial was **261 ms**. Serial missed the cue value twice. The prepared path finished 20/20, with a slower median first cue this time at **157 ms**. Local tests shared the host for parts of the run. These times describe the experiments, not a speed guarantee.

<details>
<summary><strong>Can making a gesture slower improve control?</strong></summary>

A 180 ms pause started while the editor was still painting. Once there were just **1.77 ms** between a confirmed step and the next input. Starting the pause after readback increased the shortest gap to **182 ms**. With a later cue, 45/48 saved values were exact. The person still needs a way to [choose an earlier reading](try.md#which-value-looked-right). [144 trials](../results/control/pace.json)

</details>

## Did it save the right thing?

| App | What fooled us | What we checked next |
| --- | --- | --- |
| **Inkscape** | A rounded slider value could hide a one-channel color error. [14/20 exact](../results/control/inkscape-displayed.json). | Reading the linked RGBA value reached [20/20](../results/control/inkscape-linked.json), then [30/30 on new examples](../results/control/inkscape-final.json). The verifier checked the saved color and the rest of the drawing. |
| **Kdenlive** | A compact panel shifted. Our reader saw 1.10 for a saved 1.15 even though [300 frames matched](../results/control/grade-compact.json). | Measuring both ends of the rail exposed more [preview failures](../results/control/grade-dial.json). Waiting for resize to finish gave [5/5 reopened projects and 1,500 matching frames](../results/control/grade-settled.json). |
| **Gnumeric** | Finding ∑ still left a [total of zero](decisions.md#can-someone-finish-without-us) when no range was selected. | After disconnect, a separate driver entered the range. [Pointer and keyboard](../results/models/sheet.json) and [keyboard only](../results/models/sheet-keyboard.json) reopened with totals of **102** and **139**. Both preserved all 32 original cells. Tandem entered no formula. |

[Try a worksheet](try.md#total-a-column-in-gnumeric) · [Test real editors](testing.md#ordinary-editors) · [Inspect the video scorer](../lab/gradescore.py)

<details>
<summary><strong>“Turn the whole picture to the right.” What if two menus have that command?</strong></summary>

GIMP has a clockwise rotation under both **Image** and **Layer**. The guide originally returned both, even for “turn the picture right”. Now it looks for the requested scope in the app. For “rotate right” it still shows both choices.

<p align="center">
  <a href="media/gimp-turn.png"><img width="48%" src="media/gimp-turn.png" alt="The keyboard participant opens Image, Transform and highlights Rotate 90 degrees clockwise in GIMP."></a>
  &nbsp;
  <a href="media/gimp-result.png"><img width="48%" src="media/gimp-result.png" alt="The lighthouse now points right in a portrait canvas."></a>
</p>

*GIMP 3.0.4 on a private Linux desktop. A separate keyboard driver opened the menu after Tandem closed its reader. The scorer compared the full image. All **576,000 pixels** were in the expected positions. The original file stayed unchanged.*

| English menu questions | First pass | Same questions after tuning |
| --- | --- | --- |
| 24 development prompts | [8/24](../results/control/gimp-menu-before.json) | [24/24](../results/control/gimp-menu.json) |
| 16 new phrasings | [8/16](../results/control/gimp-menu-follow-up.json) | [15/16](../results/control/gimp-menu-retest.json) |

“Make the entire photo face the other way up” still returned nothing. The test expected a half-turn. Seven of the 40 questions required **no path**. A correct path alongside an extra one counted as wrong. These are development results. [Repeat the test](testing.md#the-same-command-in-two-menus) · [Inspect the scorer](../benchmarks/picture_menu.py)

</details>

## What if I change my mind?

**Two recipients had the same name. Their addresses differed by one letter.** We changed the recipient while the confirmation was on screen. In half the trials we changed it back. Could the old confirmation still work?

| We tried | Expected outcome | Observed on [1d9a67f](https://github.com/roshanr11/tandem/commit/1d9a67f2a3b32437ab21f2629a329fd6deaabfff) |
| --- | --- | ---: |
| “Move **that** **there**.” Then Tandem moved its own pointer. | 10 placements using the participant’s two points. No drop in 30 incomplete, reversed or changed cases. | [40/40](../results/control/pointing-1d9a67f.json) |
| Dictate “Click Reset” as a diagram label. Mix in a command tagged as background speech. | The words stay editable text. Ignore the tagged command. Honor Stop. | [10/10](../results/control/narration-1d9a67f.json) |
| Cover a control, move a window or leave a button unresponsive. | Refuse, recover or report uncertainty as appropriate. Never blindly repeat a click. | [70/70](../results/control/surfaces-1d9a67f.json) |
| “Actually, just the heading.” Interrupt typing. Change the recipient. | Check the saved text, formatting and destination. Require a new approval even after a switch back. | [120/120](../results/control/letters-1d9a67f.json) |

**All 80 recipient trials** inside that last row required fresh approval. A separate program found one entry in each inert outbox, always after that approval. Nothing went to a real person.

These are scripted cases on private Linux desktops. Audio sources and word times were supplied. Earlier runs scored [117/120](../results/control/letters-loaded.json) on drafts and [69/70](../results/control/surfaces-final.json) on windows. A [separate CI run](https://github.com/roshanr11/tandem/actions/runs/49644105021/job/152898683200) missed two draft checks and a keyboard handoff. [Methods and failures](testing.md#when-intent-changes) · [Read the outbox scorer](../lab/letterscore.py)

## What if I pause mid-sentence?

We split phrases like “Tandem, do not … resume now” at seven different gaps. In hands-free mode, [62 of 168 negations](../results/speech/split-before.json) could qualify for action. Requiring a fresh address after an unfinished negative phrase reduced that to [0 of 168](../results/speech/split-after.json). These are decoder decisions. The cost is real too. Only 19 of 56 intended adjustments qualified in either hands-free run.

| Audio path | Result | What it tells us |
| --- | --- | --- |
| [Paced synthetic speech](../results/speech/inkscape-lightness.json) | 20.61 ms to hold and 1.09 s to recognize at p95 | Sound onset can pause movement early. Five of 20 trials needed correction. This series allowed two-point color steps. |
| [Virtual microphone](../results/speech/loopback-brief.json) | 16/20 exact | A real mic button, audio stack and recognizer processed generated voices and scripted answers. |
| [Spoken video editing](../results/speech/grade-repaint.json) | 3/5 exact | Four files matched. One cue was ambiguous. A [same-seed follow-up](../results/speech/grade-followup.json) reached 5/5. |

[Recognition methods and misses](testing.md#voice-checks) · [Try a disconnected check](../macOS/README.md#check-voice). Physical microphone, accent, background noise and switch performance remain open.

## When should the guide ask?

We typed **48 English requests** in Gnumeric. Thirty had one right tool. Eighteen needed a question. Built-in commands found 22 tools. Local Qwen3-VL 2B found 27. Both held back on all 18 ambiguous or unavailable tools. Smaller model profiles pointed to a wrong tool **10 and 16 times**. All profiles made zero edits.

We tuned on this workbook. Only 17 turns per model profile used inference. [All five profiles](models.md#asking-for-help-in-a-real-spreadsheet) · [Earlier mistakes](../results/models/workbook-iterations.json) · [Different questions in unfamiliar software](models.md#finding-a-tool-in-unfamiliar-software)

<details>
<summary><strong>What if a model replies late, contradicts itself or proposes a risky action?</strong></summary>

* In a [pointer study](../results/pointer/wayfinder.json), direct and accessibility routes each finished 24/24 tasks. All 24 Dexter CPU predictions missed the 100 ms cutoff. None was posted. Fresh direct attempts were scored separately.
* [A closed policy set](../results/review/watch-direct.json) allowed 130 intended actions and zero of 920 risky ones. [Review tests](../results/review/guard-extended.json) use inert destinations. Neither measures attack resistance in arbitrary software.
* [One external planner](../CONTRIBUTING.md#add-a-planner) installed alongside the Tandem wheel correctly proposed two highlights. It asked about an unknown, duplicate, disabled or offscreen control and an edit request. Run `./scripts/check-planner` to repeat all seven cases on a synthetic frame. On Linux, add `--desktop` to [check where the cue lands in Cove](testing.md#install-on-linux).
* [Provider tests](../tests/test_adapters.py) reject a valid-looking proposal inside an error or refusal. Hosted protocol tests use local stand-ins. No paid endpoint was needed.

</details>

## What ran on a Mac?

[Apple silicon](https://github.com/roshanr11/tandem/actions/runs/49612318862/job/152784716811) and [Intel](https://github.com/roshanr11/tandem/actions/runs/49612318862/job/152784716903) ran real apps on hosted desktops. The checks include a disconnected voice preview, teaching, a disposable TextEdit insertion, an injected takeover, explicit resume and disconnect. The hosts already had permissions. Voice review uses a supplied transcript.

The [picture lesson](../macOS/README.md#compare-after-stopping) tests a different question. Can you look back at the color you liked without changing the picture? The [Intel check](https://github.com/roshanr11/tandem/actions/runs/49644131433/job/152898775681) compared a preview at 2 with a separate render. The slider stayed at 3 until the user chose a change.

A later [write failure](https://github.com/roshanr11/tandem/actions/runs/49629085925/job/152844889540) left **one character** in TextEdit. Tandem disconnected. The gate now closes at the failing write itself. Other runs have lost a frame or let an edit expire during a busy layout. On a [repeat of an identical revision](testing.md#how-far-did-textedit-get), one Mac stopped after 9 of 23 characters and the other stopped before selection. [Mac failures and fixes](testing.md#macos) · [Current CI](https://github.com/roshanr11/tandem/actions/workflows/ci.yml) · [Remaining hardware checks](../macOS/README.md#first-live-document)

<details>
<summary><strong>Would the tests catch a broken window picker?</strong></summary>

A busy app, a different window at the same position, a reply after Cancel. We gave the Swift [picker](../macOS/Sources/BarCore/FrontSelection.swift) and a [separate prediction](../macOS/Tests/BarCoreTests/FrontSweepTests.swift) the same sequence of replies. They had to agree on **which reads happened**, even when both would eventually refuse.

Of **434 distinct simulated sequences**, 46 produced a selection and 388 stopped. We tried eleven deliberately faulty versions in temporary copies. The test caught all eleven, including one that ignored cancellation and another that accepted a reply exactly at the time limit. This checks the rules we encoded. It says nothing about how frequently a real Mac will stall.

[Run it and inspect the faults](testing.md#which-window-did-i-choose) · [A real window selected, then an insertion stopped at 11 characters](https://github.com/roshanr11/tandem/actions/runs/49675135012/job/153009397669)

</details>

## Check the numbers

From the repository root, use Python 3.10 or newer. The [checker](../scripts/evidence.py) reads committed results, matches trials by seed, checks saved outputs and regenerates all three charts in memory. It needs no packages, account, model, microphone or desktop access.

```sh
python3 scripts/evidence.py --check
python3 scripts/evidence.py
```

<details>
<summary><strong>Show the calculated measurements</strong></summary>

<!-- begin evidence -->

| Experiment | From the saved trials |
| --- | --- |
| Original slow check | 46/48 posted after signal · 119.454 ms p95 to block before a press |
| Revised slow check | 0/48 posted after signal · 0.063 ms p95 to block before a press |
| b650cad slow check | 0/48 posted after signal · 0.071 ms p95 to block before a press |
| Prior · Desktop interventions | 0 stale posts in 64 trials · 1.576 ms p95 from receipt to block |
| Prior · Drag cleanup | 32 releases · 31 drops visible after acknowledgment |
| b650cad · Desktop interventions | 0 stale posts in 64 trials · 0.973 ms p95 from receipt to block |
| b650cad · Drag cleanup | 32 releases · 28 drops visible after acknowledgment |
| Original · Prepared vs serial | 20/20 earlier first cues · 279.2 ms median paired difference |
| Original · Serial | 17/20 exact · 403.3 ms median first cue across all attempts |
| Original · Concurrent | 20/20 exact · 348.1 ms median first cue across all attempts |
| Original · Early cue | 19/20 exact · 118.6 ms median first cue across all attempts |
| Original · Prepared | 20/20 exact · 113.2 ms median first cue across all attempts |
| Original · Pixel route | 20/20 exact · 117.5 ms median first cue across all attempts |
| New seeds · Prepared vs serial | 20/20 earlier first cues · 261.1 ms median paired difference |
| New seeds · Serial | 18/20 exact · 421.4 ms median first cue across all attempts |
| New seeds · Concurrent | 20/20 exact · 394.5 ms median first cue across all attempts |
| New seeds · Early cue | 20/20 exact · 152.4 ms median first cue across all attempts |
| New seeds · Prepared | 20/20 exact · 156.7 ms median first cue across all attempts |
| New seeds · Pixel route | 20/20 exact · 143.2 ms median first cue across all attempts |
| Inkscape · Rounded reading | 14/20 exact |
| Inkscape · Linked color | 20/20 exact |
| Inkscape · New examples | 30/30 exact |
| Kdenlive · Typed | 5/5 exact · 1,500 matching frames in exact trials |
| Kdenlive · Speech | 3/5 exact · 900 matching frames in exact trials |
| Kdenlive · Speech follow-up | 5/5 exact · 1,500 matching frames in exact trials |
| Synthetic speech | 20.61 ms p95 to hold · 1,088.1 ms p95 to recognition · 5 corrections |
| Connection · Original | 40/40 ready after intervention · 0 changes in those trials · 20/20 ordinary edits verified |
| Connection · Revised | 0/40 ready after intervention · 0 changes in those trials · 20/20 ordinary edits verified |
| Timed pointing | 40/40 expected outcomes · 0 stale dispatches across 40 scored traces |
| Dictated labels | 10/10 expected outcomes · 0 stale dispatches across 10 scored traces |
| Changing windows | 70/70 expected outcomes · 0 stale dispatches across 70 scored traces |
| Drafts and approval | 120/120 expected outcomes · 0 stale dispatches across 120 scored traces |
| Recipient changes | 80/80 expected outcomes · 0 unwanted entries in 80 scored trays |
| GIMP · First questions · Before | 8/24 exact · 4 path sets · 4 correct refusals · 2 incorrect sets · 14 missed |
| GIMP · First questions · After tuning | 24/24 exact · 20 path sets · 4 correct refusals · 0 incorrect sets · 0 missed |
| GIMP · After handoff | 576,000 pixels in the expected positions |
| GIMP · New wording · Before | 8/16 exact · 5 path sets · 3 correct refusals · 0 incorrect sets · 8 missed |
| GIMP · New wording · After tuning | 15/16 exact · 12 path sets · 3 correct refusals · 0 incorrect sets · 1 missed |
| Virtual microphone | 16/20 exact |
| Gnumeric · Local rules | 22/30 right tools · 18/18 right questions · 0 wrong cues |
| Gnumeric · Qwen 2B | 27/30 right tools · 18/18 right questions · 0 wrong cues |
| Gnumeric · Qwen 0.5B | 24/30 right tools · 11/18 right questions · 10 wrong cues |
| Gnumeric · Smol 0.5B | 22/30 right tools · 9/18 right questions · 16 wrong cues |
| Gnumeric · pointer and keyboard | 32 original cells intact · reopened total 102 · 0 Tandem edits |
| Gnumeric · keyboard | 32 original cells intact · reopened total 139 · 0 Tandem edits |
| Peer · First run | 19/20 with word only · 20/20 with onset signal · 35/40 pixel matches |
| Peer · Follow-up | 20/20 with word only · 20/20 with onset signal · 36/40 pixel matches · 3 during redraw |
| Peer · 256d5fe | 20/20 with word only · 20/20 with onset signal · 36/40 pixel matches · 0 during redraw |
| Peer · Later cues | 20/20 with word only · 20/20 with onset signal · 40/40 pixel matches · 6 during redraw |

<!-- end evidence -->

</details>

For live runs, start with [Linux setup](testing.md#install-on-linux) and `./start --test`. Follow the [reproduction commands](testing.md#compare-interaction-strategies) in new output directories. Results vary by host and version. p95 uses the nearest rank. These studies have different tasks and inputs, so there’s no overall score.

[Try Tandem](../README.md#quickstart) · [All results](../results) · [Read the decisions](decisions.md) · [Report a confusing moment](https://github.com/roshanr11/tandem/issues/new?template=interaction.yml)
