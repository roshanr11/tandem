# Run the tests and interpret the results

[**Inside the Tandem lab**](experiments.md) has the short version, illustrated comparisons and a dependency-free way to check the numbers.

The committed [result sets](../results) are development measurements. They include unsuccessful trials, earlier implementations and injected faults. They are not one pooled benchmark. Use unique output directories for new runs. Account credentials, raw screens, model weights and microphone recordings are unnecessary.

## macOS

Use [the Mac instructions](../macOS/README.md). Run `UV_PYTHON=3.12 ./macOS/build` in a checkout. The command builds the development apps in place, verifies the ad-hoc signatures and runs the local tests. Interactive editor checks run separately on disposable hosted desktops. Do not enable those CI-only switches on a personal desktop.

**What failed first.** The [alpha build](https://github.com/roshanr11/tandem/actions/runs/49518342427/job/152450851548) failed on Swift geometry types. Fixing the import exposed a name collision and a SwiftUI type-checking failure. Later runs reached TextEdit. Some failed on an unsettled window, missing optional Accessibility fields or an overlapping bar. A [later Intel run](https://github.com/roshanr11/tandem/actions/runs/49564496857/job/152612859668) stopped after four characters with the correct prefix. Timing varies even on nominally identical runners. Keep the bar clear of the whole text area. Check any partial insertion manually.

**What passed.** In [one complete run on macOS 15](https://github.com/roshanr11/tandem/actions/runs/49563572071), both Apple silicon and Intel passed 78 Swift tests with no skips at `43375b3`, alongside Ubuntu. Each native session below uses synthetic content.

* A test driver interacted with the actual bundled app while it lacked both desktop grants. It entered and cancelled the voice preview with the mic off, checked the local planner on a sample, tried the picture, stepped through a tour, stopped, resumed, disconnected and opened Cove.
* [The picture test](../macOS/Tests/FirstRunTests/PictureLessonTests.swift) worked without a desktop surface. It checked the rendered pixels after a manual slider change, one approved edit, an exposure change and selective reversal.
* [TextEdit](../macOS/Tests/FirstRunTests/FirstRunTests.swift) ran as a new process. The test host had pre-existing Accessibility and screen permission. It rehearsed disconnection, checked reduced permissions, found the text area with and without images, checked unchanged live and saved text, moved the caret as needed and inserted one suffix. It invoked the takeover callback, resumed and disconnected. It checked the final live text. This test does not save the modified document. Both runs verified 24 effects including the caret.
* [Cove](../macOS/Tests/FirstRunTests/CoveTests.swift) ran as an independent editor. The test used real controls, a clarification, a declined suggestion, a covered slider, manual intervention, two independent approvals and selective reversal.

In the [Intel rerun](https://github.com/roshanr11/tandem/actions/runs/49568488625/job/152627189004) at `ada7101`, all 85 tests passed. This included injected pre-call expiries and a separate real TextEdit run with 24 verified effects. The real run did not need a pre-call retry. See [the timing decision](decisions.md#what-if-the-next-character-is-late).

The [Intel run at a5ae8d4](https://github.com/roshanr11/tandem/actions/runs/49587093664/job/152693918843) passed 94 tests with no skips. The disconnected app check and live TextEdit insertion ran again. A lookup for “select everything” found **Edit → Select All** in 0.59 s. In the built-in picture, a [delayed cue](media/mac-readings.png) offered an earlier reading. An explicit choice produced one new edit and the test checked the resulting pixels. Reusing the choice produced no more edits. Both release apps also compiled for arm64 on Intel. The native Apple silicon runner is a separate check. [Runner queues](https://github.com/actions/runner-images/issues/15291) can cancel jobs before the first test.

The [following run at 1b1e99d](https://github.com/roshanr11/tandem/actions/runs/49589058258) illustrates two intermittent failures. Intel reported a refused test action between closing Settings and confirming the picture launch. The prior trace did not distinguish ownership loss from an Accessibility error. Apple silicon lost its media connection during the independent Cove tour before any input. A capture took 1,398 ms. Both passed TextEdit and the in-app picture session. An earlier pass alone does not establish reliability.

At [d4ba01e](https://github.com/roshanr11/tandem/actions/runs/49604918490), a 2,023 ms opening capture preceded a scope failure on Apple silicon. On Intel, TextEdit stalled during teaching. The [next run](https://github.com/roshanr11/tandem/actions/runs/49609419195) passed TextEdit on both Macs. A fresh launch of Cove hit a busy Accessibility read on Apple silicon. On Intel, two approved steps verified before the third submission led to an uncertain pause. Automated tests distinguish a discarded read, a proven pre-call expiry and a posted input. The last one can never be recalled.

At [`5377ebb`](https://github.com/roshanr11/tandem/actions/runs/49612318862), [Apple silicon](https://github.com/roshanr11/tandem/actions/runs/49612318862/job/152784716811) and [Intel](https://github.com/roshanr11/tandem/actions/runs/49612318862/job/152784716903) each passed 108 tests without skips, including four verified effects in Cove, the TextEdit walkthrough and a local topic choice that explained Saturation without another model request. Ubuntu passed 1,519 tests with seven optional tests skipped. Comparing the preview with the accepted picture passed. The next preview vanished after a manual change. No live extra read was needed to confirm a slow render in this run. The [delayed-observation tests](../tests/test_ipc.py) exercise that path separately.

The two preceding Apple silicon checks also held a topic selection before the highlight appeared. One recorded a stale choice. The root cause is still open. The later pass shows that the path works under some conditions. The new diagnostic distinguishes a replaced question, a changed control counter or revision, a changed scene and expiry without logging the text or token.

These are automated checks on hosted Mac desktops. They cannot establish physical switch or mouse behavior, permission dialog choices, actual microphone quality, screen reader usability or a reliability rate. Captured UI artifacts contain only isolated test views with fixture content. The test host and bundled app have different permission identities. Inspect skip counts and job logs before drawing conclusions about a new build.

In the [following run on Apple silicon](https://github.com/roshanr11/tandem/actions/runs/49614126961/job/152791228824) TextEdit did not reach agreement on the active window before the first inspection. The picture lesson separately timed out waiting for a second comparison. At teardown the guide had a current offer, six effects had been verified and the render had been scheduled. These signals cannot distinguish a scheduling delay from a slow render. The test now requires two consecutive matches between the window and Accessibility APIs **before** selecting a document, waits for the preceding editor to exit and reports where it waited. It never changes an existing selection to get a match. The preview test records offer and render times separately. It also delays one preview to check that the picture does not change while the person waits.

In the [next check](https://github.com/roshanr11/tandem/actions/runs/49616795954), both picture comparisons passed. TextEdit hit an old caret observation on one Mac and a busy read on the other. A caret move can now be reconsidered only with proof that no input was issued, a new observation of the same document and caret, an unchanged stop gate and a fresh submission number. [The tests](../tests/test_caret.py) cover expiry, takeover and uncertain outcomes. No posted input can be recalled or automatically repeated.

[The voice review test](../macOS/Tests/FirstRunTests/QuestionFlowTests.swift) cancels before the first system request and injects a failure before the second. It then supplies a recognition result, corrects “cooler” to “warmer,” asks twice with the same review ID and checks that the guide runs once. The highlighted control must be Warmth with no picture edit. A stopped draft must do nothing. This tests the guide and review UI with a supplied transcript. On hardware, also speak the example under [Ask by voice](../macOS/README.md#ask-by-voice-and-review-the-words), decline permission, try a long silence and stop while the draft is visible.

In [one Intel run](https://github.com/roshanr11/tandem/actions/runs/49637923697/job/152876579405) the picture passed approval, a direct edit and selective undo. The first continuous step expired before changing anything. Its remaining budget fell from 159 ms on receipt to −8 ms on return. The in-app picture now performs its small local mutation in the ordered UI message instead of scheduling a second task. Visibility, deadline and gate checks are unchanged. The rendering task and the separate host for external apps keep their own scheduling.

### How far did TextEdit get?

**Two runs of the same commit disagreed.** [Both Macs passed](https://github.com/roshanr11/tandem/actions/runs/49662640847) on `7b92e9b`. We pushed that exact revision to `main` and ran the workflow again.

| Repeat | Last independent observation | Where it stopped |
| --- | --- | --- |
| [Intel](https://github.com/roshanr11/tandem/actions/runs/49663955390/job/152969822255) | The first 9 of 23 requested characters were in the file’s text area. | The next submission arrived with 131 ms left. The handler returned 66 ms past expiry with a stale result. Tandem disconnected. |
| [Apple silicon](https://github.com/roshanr11/tandem/actions/runs/49663955390/job/152969822291) | TextEdit was frontmost and had two fields. | **Use front window** returned no selection. Zero submissions. The log did not identify which check failed. |

**What can we reproduce?** In the [transport test](../tests/test_delayed_text.py) the real executor types into a test peer with a scripted clock for receipts. It confirms nine characters. Then the peer reports it declined the tenth before calling the OS, 66 ms late. This reproduces the original partial result under one possible explanation. The hosted log alone cannot establish that explanation.

The revised [native gate](../macOS/Tests/BarCoreTests/BoundaryTests.swift) can report that exact non-delivery after the earlier character has posted. A new check can finish the remaining text once. We count 24 requests, 23 simulated writes and one declined call. The test peer’s text must match exactly. A second expiry, changed pixels, selection, caret, takeover or missing receipt prevents completion. The [protocol](protocol.md#native-route) still forbids a late call or a repeat of uncertain input.

**Eleven characters appeared.** [Apple silicon on ba380d7](https://github.com/roshanr11/tandem/actions/runs/49675135012/job/153009397669) selected the window and taught successfully. An Accessibility title read then returned `cannotComplete` while verifying character eleven. TextEdit held the first 11 characters. Tandem had verified the caret and only ten characters. It disconnected. A failed first capture after a posted character now uses the same **Check the result** warning as an unanswered write. [Intel](https://github.com/roshanr11/tandem/actions/runs/49675135012/job/153009398082) verified all 23 and discarded the 14 injected late selection replies.

The [host test](../macOS/Tests/FirstRunTests/FirstRunTests.swift) injects the same read error with an in-memory writer. Only the first observation carrying a successful post receipt can read the missing title a second time, on the same element. It still needs the ordinary checks. We require exactly 23 writes for recovery and exactly eleven with no receipt check, persistent failure, a different attribute, permission loss, Stop or a window change before or after that read. [Timing and identity tests](../macOS/Tests/BarCoreTests/TextObservationTests.swift) also interrupt the reader from inside the call.

### Which window did I choose?

**Can we isolate a refusal before the first input?** Both Macs [passed on `6c6d58e`](https://github.com/roshanr11/tandem/actions/runs/49667007600). On the [Apple silicon repeat](https://github.com/roshanr11/tandem/actions/runs/49668825930/job/152996837499), the new diagnostic said `busy` while TextEdit was still active. That narrowed it to timeout setup or a blocked Accessibility read. Zero submissions. It doesn’t establish which call failed.

The [picker](../macOS/Sources/Aftertouch/FrontWindow.swift) now separates those cases. While **disconnected**, it pins the front window at the click and checks focus, document details and focus again. Only a busy read may repeat once across all three steps, with one visible normal window of that app, the same identity and bounds, and less than 400 ms elapsed. A reply at one second is too late. Nothing here can reconnect, grant access or issue input.

The [portable tests](../macOS/Tests/BarCoreTests/FrontSelectionTests.swift) force timeouts at each step, move or replace the window, withdraw permission, cancel and advance the clock to each cutoff. The [host test](../macOS/Tests/FirstRunTests/FirstRunTests.swift) checks eight refusals before a real lookup. Separately, it holds a successful and a failed response across each of seven interruptions. All 14 must leave the new state alone. These delayed replies are injected. Only the stage and numeric status of an Accessibility failure can enter that diagnostic.

**Was the window slow or did the task start late?** [On Apple silicon](https://github.com/roshanr11/tandem/actions/runs/49677763479/job/153018600204), an 80 ms wait woke **1,223 ms late** during front selection. The process used 26 ms of CPU during that wait. No Accessibility failure was logged. The lookup expired. Zero submissions. We can’t conclude why the process waited.

The hosted test now checks that the button is visible before starting its single lookup. It reports the delay until the task starts separately from the total lookup time. The portable test advances the clock by 1,302 ms before the task runs. We require zero further window lists and zero reads of the document. The cutoff is still one second.

**Test the test.** The [sequence check](../macOS/Tests/BarCoreTests/FrontSweepTests.swift) starts with one or two documents. It explores thirteen possible replies at each read until the first refusal or the third successful read. There is room for one additional busy read. Stop generating once the answer is known so unused replies don’t inflate the count. Of 434 distinct histories, 150 used a second read and 36 included cancellation. These categories can overlap.

On Linux, we ran it against eleven temporary mutations of [FrontSelection.swift](../macOS/Sources/BarCore/FrontSelection.swift). Each compiled. Each failed the test.

| Fault introduced | Detected |
| --- | ---: |
| Identify a window using only its process, number or bounds | 3/3 |
| Accept equality at 400 or 1,000 ms | 2/2 |
| Omit cancellation, omit the last check or ignore another open document during recovery | 3/3 |
| Repeat after any error, allow a second retry or disallow all recovery | 3/3 |

To see a failure, in a disposable copy change `elapsed() < .milliseconds(400)` to `elapsed() <= .milliseconds(400)` and run the last command. The case called `boundary` should expose an extra read.

```sh
./scripts/offline pytest -q tests/test_delayed_text.py
swift test --package-path macOS --filter BoundaryTests.testConsecutiveCharacter
swift test --package-path macOS --filter TextObservationTests
swift test --package-path macOS --filter FrontSelectionTests
swift test --package-path macOS --filter FrontSweepTests
```

These focused commands exercise the transport, gate and picker with synthetic data. Only the hosted check opens TextEdit. Inspect a partial edit before continuing. Never repeat uncertain text.

**Where did the read-only session stop?** [Both Macs](https://github.com/roshanr11/tandem/actions/runs/49678838469) completed the flow at `2ac7785`. On the [Apple silicon repeat](https://github.com/roshanr11/tandem/actions/runs/49680087941/job/153026744290), the control-name lesson passed. XCTest then reported `InvalidTransition` before the next teaching connection was confirmed. The last report showed zero submissions. It did not identify the failing read. We separated the simulated replies from the live test and added markers around the independent privacy check, permission states and connection. These preserve the original assertions and time limits. A passing rerun cannot tell us what caused the failure.

### Native slider access

In the signed app exercise the test driver uses the standard Accessibility **increment** and **decrement** actions on Warmth. The only acceptable readings are 0 → 1 → 0. The in-process [picture test](../macOS/Tests/FirstRunTests/PictureLessonTests.swift) delivers twelve arrow events directly to the displayed control, checks each unit and renders the result. It also tries a detached slider after disconnect. No key events go to the desktop. These checks do not exercise a physical switch.

The [first slider run](https://github.com/roshanr11/tandem/commit/f23ef49ed37551077a00eb9ec22ea479c150315d) still expected a single revision after twelve arrow presses. Each press had actually produced a revision. We fixed the assertions. On the [next run](https://github.com/roshanr11/tandem/actions/runs/49626894762), Intel passed all 117 tests. On Apple silicon, TextEdit passed but the in-app picture check took 97.705 seconds and lost an offer while the test was holding the renderer. The last observation had no outstanding preview and the picture was still at revision 12. We could not establish why it stalled. The delayed-render test now independently checks that stopping rejects a late result. The end-to-end check uses the normal renderer. Both still check the unchanged original. No expiry or input deadline was extended.

On the [next Intel job](https://github.com/roshanr11/tandem/actions/runs/49629085925/job/152844889540), both preview checks passed. The first TextEdit write after placing the caret failed at the OS call. An independent read found **one character** of the intended suffix already in the document. The session disconnected, and nothing was retried. A separate [gate test](../macOS/Tests/BarCoreTests/BoundaryTests.swift) demonstrated that a newer command *could* pass a failed gate if an explicit resume and new epoch intervened before the disconnect handler. That sequence was injected in the test. We did not observe it in TextEdit. A failure inside the write now permanently closes the gate in the same critical section. The app reports what to inspect.

### Why the picture lesson stalled

On [macOS 26](https://github.com/roshanr11/tandem/actions/runs/49637923697/job/152876579993) one test woke 39.4 seconds late. The main thread used 38.0 seconds of CPU. Nine window layouts came with 7,515 measurements of the scrollable content. The choice expired without input. On the [next run](https://github.com/roshanr11/tandem/actions/runs/49639871645/job/152883572180) the picture finished with 8,191 measurements. Its first preview took 26.2 seconds. The bar now reserves a constant width for scrolling and reports only the height the viewport can use. The lesson asserts fewer than 500 measurements across the whole session.

These runs also lost the TextEdit window list before the first submission. The observation-side Accessibility app reference now allows 240 ms for a reply. The separate preflight reference still allows 40 ms and a write 32 ms. A slow reply cannot extend a frame's validity or an input deadline. The permission, focus, identity and interruption checks still apply.

After reserving the gutter, [Intel](https://github.com/roshanr11/tandem/actions/runs/49641384681/job/152888939980) and [Apple silicon](https://github.com/roshanr11/tandem/actions/runs/49642634036/job/152893414077) each recorded **24 height measurements** and passed 120 tests. The first comparison took 0.38 and 0.34 seconds, respectively. The full lessons took 8.27 and 6.77 seconds. Each Mac verified 24 effects in TextEdit and four in Cove. These are individual runs at adjacent revisions. Other changes and runner load could also affect the timings.

In a [separate Intel run](https://github.com/roshanr11/tandem/actions/runs/49639871645/job/152883572864), TextEdit contained nine characters of the expected suffix. Eight were verified along with the caret move. The ninth was uncertain and the session paused. The [regression](../tests/test_native_read.py) reproduces the symptom by delaying fresh images for 1.09 s after one character. With a matching posted receipt and no fresh conflicting reading, one extra observation can now verify that character. The test records exactly two calls to type “AB”. Fifteen negative cases must stop after “A”. This tests a possible cause of the hosted failure.

**After “there”.** The [Intel picture test](https://github.com/roshanr11/tandem/actions/runs/49644131433/job/152898775681) showed the earlier reading twice, switched back to the original and compared the preview pixels with a separate render. The slider, picture revision and remaining requests did not change during comparison. Only the explicit choice requested an edit. [Compare the two states](../macOS/README.md#compare-after-stopping).

**A slow second approval.** In [an Intel Cove run](https://github.com/roshanr11/tandem/actions/runs/49642634036/job/152893414106), Warmth changed once and Saturation was held before a second submission. The host reported a slow preflight. In [a controlled test](../tests/test_native_read.py) we delayed five consecutive images by 104 ms each. They fit the 140 ms planning limit but missed the 88 ms limit for queuing input. For a stationary Mac slider the last read can now wait for an input-ready image within the same 1,380 ms budget and original ticket. Any observed change during that wait, even one that reverts, invalidates the attempt. The test requires a single write after recovery and zero with takeover, lost focus, a changed picture, a reverted state or lasting delay. No input is retried.

**Six characters, then silence.** On [Intel at 8e99f1c](https://github.com/roshanr11/tandem/actions/runs/49650735190/job/152922498733), an independent TextEdit read found exactly the first six of 23 requested characters. The host had verified those six and the caret move. It made no seventh character submission. We reproduced a possible cause by delaying four consecutive reads by 104 ms after the sixth character in [a seven-character test](../tests/test_native_read.py). The first read confirmed character six. None of the four left the required time to check a new write.

With an independently verified prefix, the **next** character can now use the same bounded observation wait as a stationary slider. The test requires exactly seven calls spelling ABCDEFG. Eight variations cover takeover, a state change that reverts, lost focus, moved caret, selection, changed text, changed pixels and persistent delay. Each must stop at ABCDEF. A diagnostic records only the stage that held the input. The first run lacked this diagnostic. In a [later Intel trial](https://github.com/roshanr11/tandem/actions/runs/49653073361/job/152930887934) it identified preflight as the reason typing stopped after five characters. An independent read found exactly those five. The recovery test covers one class of delay. It cannot guarantee completion. An uncertain write must never be repeated.

**A busy app at connection.** [Apple silicon at 8e99f1c](https://github.com/roshanr11/tandem/actions/runs/49650735190/job/152922498613) passed all 124 tests including the insertion that paused on Intel. [Apple silicon at 0b6c247](https://github.com/roshanr11/tandem/actions/runs/49653073361/job/152930888073) finished teaching, then TextEdit could not return its window list for the new connection. Zero frames and zero submissions. Only during the first screen capture can repeated busy window-list reads now wait 80 and 160 ms. [Timing tests](../macOS/Tests/BarCoreTests/ObservationRetryTests.swift) check the two waits, expiry while asleep and other attributes. The [host](../macOS/Sources/Aftertouch/Desktop.swift) rechecks interruption before another full sample. No write can take this path.

**No first picture.** [Intel at 256d5fe](https://github.com/roshanr11/tandem/actions/runs/49656432138/job/152942975690) passed the TextEdit test but timed out connecting to Cove with no completed frames or input submissions. [Apple silicon](https://github.com/roshanr11/tandem/actions/runs/49656432138/job/152942975845) passed all 127 checks. Neither run establishes which operation on Intel was slow. The [bridge test](../macOS/Tests/BarCoreTests/BridgeTests.swift) now withholds the first image from the Python process. It checks for a timeout report, refusal and a closed input gate with no observation or edit. The Mac bar can give a recovery hint based on the last stage reached. No extension to the three-second opening deadline or the one-second media write budget.

[The next run](https://github.com/roshanr11/tandem/actions/runs/49660090154) passed 130 tests on each architecture, including the missing-image test and the live connection. The deadline can still expire under load. The stage shown at timeout is the last one reported, without document contents.

### Does a rebuild pick up the changes?

On Linux we reproduced a stale non-editable install with the same uv command the Mac build used. Changing one Python module, changing the menu vocabulary and adding another module left all three out of the next install. The version and dependency lock had stayed the same. Our [runtime check](../scripts/verify_runtime.py) found one missing file and two whose bytes differed. Reinstalling only the local project brought all 60 files in that test into agreement. The Mac build now refreshes that package and checks it against the checkout. [Seven package tests](../tests/test_runtime_install.py) include a stale module, changed JSON, missing and extra files, an editable copy and an empty source tree.

## Install on Linux

The reference machine ran Debian 13, x86-64, CPython 3.12.14 and uv 0.13.9. It reported an AMD EPYC 9V74 with a cgroup quota equivalent to four cores, 16 GB RAM and no inference GPU. The following is for Debian-family machines. Xvfb runs headlessly. Xephyr is for interactive practice. Use a disposable user or VM if you do not trust the programs.

```sh
sudo apt-get update
sudo apt-get install -y xvfb xauth dbus-x11 at-spi2-core libxcb-cursor0 libxkbcommon-x11-0 \
  libxcb-icccm4 libxcb-keysyms1 libxcb-render-util0 libxcb-xinerama0 libxcb-shape0 \
  fonts-dejavu-core fonts-open-sans libgl1 libegl1 libseccomp2
uv sync --locked --python 3.12 --extra lab --extra x11
./scripts/offline ./demo
.venv/bin/tandem doctor
```

From a checkout, `./start --check --test` checks prerequisites for the headless lesson. `./start --test` prepares the locked environment and runs the picture exercise, including approval and a file check. For the desktop use `./start --check` and `./start` with Xephyr and a display. The launcher never runs a system package manager. On Linux it uses `.venv` in this checkout and retains extra packages already installed there.

The private desktop defaults to 1440 × 900. Run `./scripts/offline ./scripts/isolated --laptop python -m lab.guide --topics --tour --clarify` to check a 1248 × 648 window, the size used on a 1280 × 720 display. The test checks the window positions and the actual Stop button throughout the exercise. The same flag works for `python -m lab.sheet_check --keyboard` with Gnumeric. These tests use an isolated X server. A desktop manager with larger panels can leave less usable space.

For the interactive desktop, editor tests and voice paths add the following packages. Distribution versions matter. The grading lens targets Kdenlive 24.12.3, English Breeze Dark at 96 dpi. The print tests used Inkscape 1.4. For the optional public speech evaluation add `--extra corpus --extra recognition` to the sync command. Extra recognition dependencies are platform specific.

```sh
sudo apt-get install -y xserver-xephyr mousepad thunar gnumeric inkscape kdenlive melt ffmpeg tesseract-ocr-eng \
  espeak-ng libportaudio2 libsndfile1
uv sync --locked --python 3.12 --extra lab --extra x11 --extra voice
.venv/bin/ruff check
.venv/bin/ruff format --check
./scripts/offline ./scripts/isolated pytest -q -ra
./scripts/offline ./scripts/isolated python -m lab.ordinary
./scripts/offline ./scripts/isolated python -m examples.session
```

To run the model examples, activate this environment in your terminal with `source .venv/bin/activate`.

At `v0.1.0-alpha.1` the release preparation run passed **702 Python tests** and **34 portable Swift tests**. A later Linux run at `d67c359` passed **1,164 Python tests** with optional extras and **72 portable Swift tests** with Swift 6.2. Other hosts can skip unavailable desktop tests. Check the reasons. The Swift run on Linux tests the interlock and protocol with a live Python child and synthetic observations. It cannot test Apple’s frameworks.

**What ships in the package?** At [0b6c247 on Ubuntu](https://github.com/roshanr11/tandem/actions/runs/49653073361/job/152930887477) the [planner swap](../CONTRIBUTING.md#add-a-planner) passed with IP sockets blocked after provisioning. The test installs the built wheel and a separate extension, loads its entry point from outside the checkout and checks the bundled menu vocabulary. On a sample frame the planner correctly proposed two highlights. It asked for clarification in all five remaining cases. The Ubuntu job passed 1,803 tests with seven skipped. The local Linux suite with additional editors passed 1,810.

**Can an installed planner point to the right place?** Run `./scripts/check-planner --desktop` on Linux with the headless packages above. On ten layouts of the actual editor the [SDK check](../examples/marker_lesson.py) asked the installed planner to show Warmth and Saturation. A separate X11 connection checked the cue on four sides of each slider and a hole over its center. All 20 outlines let clicks through and left focus in Cove. An unknown control and an edit request both led to a question each time. No editor input or value changes appeared in the editor’s own log. The command runs layout 48. The ten seeds were 3, 18, 26, 34, 40, 47, 48, 59, 61 and 78.

**Does the guide still work in a basic terminal?** A [Freefall locale report](https://github.com/walidboulanouar/freefall/issues/515) prompted us to try a plain C locale with automatic UTF-8 mode disabled. Our CLI help and printed measurements both failed on punctuation. [Regression tests](../tests/test_terminal.py) compare every row in three output encodings. A separate Mousepad run found Word Wrap and Select All in all three, six lookups in total. The file stayed unchanged. A terminal that cannot print an arrow gets `Edit -> Select All`. The JSON output and saved study files keep their original formats.

**When CI cannot install the desktop**, check the failing step before comparing test counts. A [package update](https://github.com/roshanr11/tandem/actions/runs/49655613219/job/152940029002) failed with HTTP 403 on an unrelated vendor feed. No Ubuntu tests ran. The workflow now reads only the [runner’s Ubuntu archive](https://github.com/actions/runner-images/blob/106c7fdcaabe811e1d729457a761ca9ffe17d01e/images/ubuntu/scripts/build/configure-apt-sources.sh) for the system packages. Signature checks remain in place.

## A guide you can interrupt

```sh
./scripts/offline ./scripts/isolated python -m lab.guide
./scripts/offline ./scripts/isolated python -m lab.guide --tour --clarify
./scripts/offline ./scripts/isolated python -m lab.guide --follow
./scripts/offline ./scripts/isolated python -m lab.guide --topics --tour --clarify --seed 94
./scripts/offline ./scripts/isolated python -m lab.guide --topics --follow --seed 222
./scripts/offline ./scripts/isolated python -m lab.tools
./scripts/offline ./scripts/isolated python -m lab.tools --app thunar
```

An independent keyboard and pointer driver operates the same practice bar a person uses. The first run approves [two separate edits](../results/models/guide-take.json). The second [answers a question and declines a suggestion](../results/models/clarification.json) before those edits. The third moves the controls itself and checks that teaching reports the stable values without issuing edits. All three compare settings and rendered pixels after saving and reopening. The two tool runs check six top-level tools in real applications with the synthetic file unchanged. The [wayfinding study](models.md#finding-a-tool-in-unfamiliar-software) evaluates new language separately.

**Picking an effect.** [Three topic runs](../results/models/topics.json) covered five choices. Each led to the intended control with no new planner request, no dispatch and no shift in the Stop button. One run used a private Qwen 2B server. Each finished by verifying the reopened picture after manual changes or separately authorized edits. Before the fixes, typing in the bar could retire manual feedback, and a model could point to Exposure when asked simply to improve the picture.

### Who entered the formula?

Tandem only points. The [spreadsheet check](../lab/sheet_check.py) uses a separate X11 driver as a test participant. It opens an [invented workbook](../lab/sheet.py) in unmodified Gnumeric, types into Tandem, selects a topic, stops, resumes and asks for the total. It checks the cue against the **Sum** button and the initial file against the original bytes. Only **after disconnect**, the driver clicks the button, selects five cells, presses Return and saves.

```sh
./scripts/offline ./scripts/isolated python -m lab.sheet_check --seed 429
./scripts/offline ./scripts/isolated python -m lab.sheet_check --keyboard --seed 581
```

To save test screenshots, add `--capture runs/sheet-429` and use a new directory. This optional driver sees the isolated test desktop. The guide itself receives no screenshots or cell content. [The recorded run](../results/models/sheet.json) used Gnumeric 1.12.57 on Debian 13. The saved formula was `=SUM(B3:B7)` and `ssconvert` independently reopened the workbook and returned **102**. All 32 original cells were intact. The timing starts with the first scripted keystroke and includes typing. It is one run.

A separate [keyboard-only check](../results/models/sheet-keyboard.json) connects with Alt+H, pauses with Ctrl+period and types `resume`. F6 returns to the question box. After disconnect the test participant types `=SUM(B3:B7)` into B8, saves and uses F6 then Alt+Q to leave. The reopened total was **139**. All 32 original cells were unchanged. In both checks Tandem dispatched zero workbook inputs.

In an early trial, accepting the inserted formula without selecting the range produced zero. The exercise now explains the range and the check requires both the formula and the value. The early local planner also missed “How do I add these up?” even though the Sum button was visible. The test waits for focus in the entry field, types that question through the window system and checks the outline against the button’s actual location.

### Voice checks

* [45 synthetic topic phrases](../results/speech/topic-phrases.json) across three voice mixes produced 45 matching final transcripts. On the default addressed channel, all 33 requests with a name or unconditional stop or exit were accepted. The 12 unaddressed questions and choices were ignored.
* [42 isolated synthetic phrases](../results/speech/tour-phrases.json) exercised three voice mixes and 14 instructions with the Linux Vosk grammar. Each final transcript matched and passed the address check. A continuous session can still mishear the very same phrase. The study did not dispatch any input.
* On [4,890 Speech Commands clips](../results/speech/tour-ambient.json) Vosk recognized 393 of 411 examples of “stop”. With addressed commands and uncertainty filtering, zero single-word clips were eligible to enable movement. Removing both checks made 1,286 eligible. An onset can still hold a moving control. These are isolated public recordings scored against a policy. They cannot estimate false activations per hour or prove who is speaking.

**Does a bigger vocabulary weaken Stop?** After adding three follow-up questions, the [single pass](../results/speech/follow-up-one-pass.json) recognized 392 of 411 stop clips. The Linux Cove practice bar now also listens with a fixed general command vocabulary. Its only possible contribution is a stop. In the [two-pass replay](../results/speech/follow-up-stop-veto.json) the addressed channel recognized **402/411**. Other braking events went from 39 to 42 in 4,479 other clips. With guarded hands-free speech the count was 401/411. Neither guarded mode made an action eligible in the 4,890 examples. The bare comparison did so 1,256 times. The corpus influenced development. This is a regression check.

The second decoder costs CPU. Median CPU per clip including silence rose from 63 to 129 ms. On [51 clean synthetic phrases](../results/speech/follow-up-phrases.json), each pass configuration got all final strings and address decisions right. With both decoders a 20 ms audio block cost 11.5 ms of CPU at p95. The callback can hold a gesture on sound before either transcript arrives. Nine isolated stop clips still went unrecognized in the addressed channel. Keep a physical stop available.

With the [pinned files](../scripts/weights.json), set `VOSK_MODEL` to the extracted directory and `COMMANDS` to the test archive. These runs open no input device.

```sh
./scripts/offline python -m benchmarks.ambient "$VOSK_MODEL" "$COMMANDS" --practice --group all --output runs/one-pass
./scripts/offline python -m benchmarks.ambient "$VOSK_MODEL" "$COMMANDS" --practice --stop-guard --group all --output runs/stop-veto
```

The [Mac rehearsal](../macOS/README.md#check-voice) uses another recognizer. Local tests check failure callbacks and cancellation during startup without opening a device. Treat any recognition error or failed hardware stop as a reason to disable voice and inspect the document.

### When a pause cuts a sentence in two

In the Linux practice bar, try **“Tandem, raise saturation slowly”** on a disposable picture. **“Right there”** asks the slider to stop at a value. **“Stop”** pauses task input. Keep the physical stop nearby. Speech recognition can miss any of these words.

A previous build split “Tandem, never raise saturation” during a quiet stretch. In hands-free mode the second half could qualify on its own. We measured every interval, including any fragment **after** a refusal. These tests use the local speech and policy code with a single known slider. They never open a device or send input.

| Synthetic test | Exact final words | Negations that could act, hands-free | With name required | Requested adjustments recognized | Matching brakes |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Original probe](../results/speech/pauses-history.json) | 72/240 | 18/150 | 0/150 | 36/45 | 45/45 |
| [Same development prompts](../results/speech/pauses-development.json) | 240/240 | 0/150 | 0/150 | 45/45 | 45/45 |
| [New phrases, voices and delays](../results/speech/pauses-transfer.json) | 138/192 | 0/120 | 0/120 | 35/36 | 25/36 |

Three Kokoro mixes × 16 phrases × five delays include silences near five seconds. Re-synthesis can change the waveform. The transfer run used four eSpeak NG voices, 16 different phrases and three delays up to 10.12 seconds. Each row counts a matching kind of adjustment. The original probe counted a match anywhere and the reruns require a single adjustment. None of these counts verify target, direction or amount. The transfer scorer initially conflated `end session` with `disconnect`. The table uses the signal the parser actually returns for each phrase.

In transfer, “stop now” worked 12/12 times, “there” 3/12 and “end session” 10/12. In a [wording check](../results/speech/pauses-history.json), “right there” worked 11/12 times and “stop”, “pause” and “disconnect” each worked 12/12. This small test informed the wording on screen. It cannot predict your own voice.

On the same 4,890 recordings, [before](../results/speech/topics-ambient.json) and [after](../results/speech/pauses-ambient.json) the change, the first decision caught 402/411 stops in addressed mode and 401/411 in hands-free mode. Neither guarded mode qualified an action. Other brakes in addressed mode went from 38 to 37. These short single-word recordings do not test the split-sentence failure.

To reproduce, use the Linux speech setup above and an unused directory for each output. For the development run, put [both model files](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.1) in `KOKORO_DIR`. [The generator](../benchmarks/pause_voices.py) enforces their SHA-256 values. It uses a separate optional Python environment. Re-run `benchmarks.ambient` above with `--stop-guard` for the public clips.

```sh
./scripts/offline python -m benchmarks.pauses "$VOSK_MODEL" --output runs/pause-transfer

uv venv --python 3.12 runs/synthesis
uv pip install --python runs/synthesis/bin/python kokoro-onnx==0.4.9 onnxruntime==1.32.0
./scripts/offline runs/synthesis/bin/python -m benchmarks.pause_voices "$KOKORO_DIR" runs/clips
./scripts/offline python -m benchmarks.pauses "$VOSK_MODEL" --clips runs/clips --output runs/pause-development
```

### What if I pause after “don't”?

We spliced pairs of synthesized phrases with a gap from 40 to 2,200 ms. In [the first run](../results/speech/split-before.json), even the corrected Linux idle decoder could accept the second half of “Tandem, do not … resume now”. In hands-free mode **62 of 168** negations had an eligible action. Three of these began with a negative phrase misheard as “Tandem gold”.

The command decoder now asks for a complete, freshly addressed phrase after a negative fragment or incomplete invocation. Same-interval revisions cannot clear it. “Stop” and “disconnect” still work without a name. The Mac host checks its own voice controls, including Resume, before calling the runtime. These checks do not recognize a speaker or recover a missing word.

In [the repeat](../results/speech/split-after.json), **0 of 168** negations had an eligible action. The default addressed mode had zero in both runs. Across the two control prompts, only **19/56** adjustments qualified in hands-free mode in each run. A pause may leave the two parts in a single unrecognized sentence. “Wait … turn it up slowly” dropped from 12/28 to 0/28. The conflicting “Tandem, never … stop” still braked in 17/28. None of this uses the Mac recognizer. To inspect the speech prompts, independent intervals and signal counts, run

```sh
./scripts/offline python -m benchmarks.split_phrases "$VOSK_MODEL" --output runs/splits
```

## Compare interaction strategies

```sh
./scripts/offline ./scripts/isolated python -m benchmarks.trials --start 101 --count 20 --output runs/paired
./scripts/offline ./scripts/isolated python -m benchmarks.brake --count 32 --output runs/brake
./scripts/offline ./scripts/isolated python -m benchmarks.fence --count 24 --output runs/fence
.venv/bin/python -m benchmarks.replay results/failures/peer-initial.jsonl --within 80
```

The [paired comparison](../results/slider/paired4.json) varies placement, instructions, delays and stops across the same 20 seeds per variant. The planner and speech times are simulated. A separate GUI renders a real document and receives OS input. An independent scorer checks changes, interruption, an intervening edit, selective undo and the reopened output. Exact requires the cue-time value too. Times below condition on exact outcomes. We omit p95 for fewer than 20 observations. Percentiles use the nearest rank for p95 and median for p50.

| Variant | Exact | First cue p50 | Task p50 | Task p95 |
| --- | ---: | ---: | ---: | ---: |
| Serial screenshot, decision, post | 17/20 | 400 ms | 2.68 s | — |
| Concurrent observation | 20/20 | 348 ms | 2.64 s | 2.98 s |
| Concurrent with early cues | 19/20 | 118 ms | 2.56 s | — |
| Also reuse validated preparation | 20/20 | 113 ms | 2.55 s | 2.83 s |
| Pixel route | 20/20 | 118 ms | 2.45 s | 2.78 s |

For the [second set](../results/slider/paired-918d280.json) use the same command with `--start 2201 --count 20 --output runs/second`. At [918d280](https://github.com/roshanr11/tandem/commit/918d2809872a44d1a58a67a98426f87cdae2be7b), serial reached 18/20. Seeds 2213 and 2215 stopped without reconstructing the cue. Each other route reached 20/20. Prepared p50/p95 first cue was 157/180 ms, and completion took 2.74/3.20 s. The median of the 20 paired differences across all attempts was 261 ms. A separate test suite shared CPU during part of the run. The earlier table is unchanged to keep the measurement conditions visible.

The prepared arm captured 620 frames and sent 100 observations to the planner. It reused 20 drafts and drew 20 early cues. Its median cue preceded the scripted final by 118 ms. A typical frame was 56.8 ms old at dispatch, with p95 128 ms. Median planner delay was 109 ms, policy 0.07 ms and input post 1.95 ms. Median app rendering was 12.2 ms and measured visible feedback 38.0 ms. Stages overlap. Do not sum them. Residual movement before correction had median one step. This arm exercised an explicitly enabled **disposable-only** automatic correction 17 times and a requested correction twice. The small differences between strategies do not establish general superiority.

[Idle measurements](../results/control/idle.json) over eight seconds recorded zero disconnected frames and about 0.085% of one CPU core. Teaching took seven frames, about 2.3% of one core and zero plans. These process numbers exclude a separate model server.

### How long do I get to look?

A slow readback used to consume the pause between steps. With a 180 ms setting we measured as little as 1.77 ms from verification to the next dispatch record. The pause now starts after readback. Saying “slower” while waiting affects that pause. The movement still expires on the original schedule unless explicitly renewed.

[The timing study](../results/control/pace.json) used a separate Qt editor on X11, the scripted planner, seed 5, and 220 ms of injected recognition delay. Each row repeats 12 offsets after renewal four times. The last row deliberately moves the cue closer to a paint. Task times include all completions and the independent save and reopen check. The interval runs from the verified `step` trace event to the next `dispatch` event, recorded just after the host call. It is not a measurement of retinal exposure or display latency.

| Pause starts | Cue offset | Exact saved value | Gap min / p50 / p95 | Task p50 / p95 |
| --- | --- | ---: | ---: | ---: |
| Before readback | 110–165 ms | 48/48 | 1.77 / 140 / 159 ms | 2.56 / 2.88 s |
| After readback | 110–165 ms | 48/48 | 182 / 185 / 195 ms | 2.65 / 3.19 s |
| After readback | 165–220 ms | 45/48 | 182 / 185 / 195 ms | 2.74 / 3.22 s |

All 144 tasks completed with zero obsolete dispatches in these traces. In three cases the nearest optical sample was one step off. The editor recorded a paint within 2.3 ms of the cue. The samples disagreed each time. A scripted “back to cue” requested the estimate. No automatic correction ran on those three. These repeated runs on one layout measure sensitivity to timing.

```sh
./scripts/offline ./scripts/isolated python -m benchmarks.pace --first 110
./scripts/offline ./scripts/isolated python -m benchmarks.pace --first 165
```

### Choose a reading

Run `./scripts/offline ./scripts/isolated python -m lab.readings`. The driver sends keyboard and pointer input to the bar, runs three continuous movements and supplies a delayed cue timed between two real optical samples. This isolates the choice from speech recognition. It chooses Earlier with a click, Later with the keyboard and Keep with a click. The first two each posted one new edit. Keep posted none. The driver checks Stop’s position at the bottom, top and a manually dragged location, reopens the saved file and [compares its pixels](../results/control/readings.json). In a separate [client test](../tests/test_desktop.py), a child process receives a valid choice, an invalid token and a replay. See the [races and document changes](../tests/test_samples.py) tested independently of the UI.

## Stop is a separate measurement

* [Loaded desktop](../results/control/brake-checked.json) used a second XTEST participant, X Record and an injected two-second late planner. All 64 trials blocked new task input. Receipt-to-block median was 0.322 ms and p95 4.477 ms. Injection-to-block p95 was 5.55 ms. All 32 held drags required release. In 25, the effect appeared after acknowledgment. No physical switch hardware was tested.
* [A fresh run](../results/control/brake-refresh.json) repeated all 64 loaded-desktop cases. No obsolete task input was posted. Receipt-to-block p95 was 1.576 ms and injection-to-block p95 was 2.55 ms. All 32 held drags needed release and 31 had effects visible after acknowledgment. The gate cannot recall a posted event.
* Injecting a 68–124 ms preflight delay exposed a lock problem. [Before](../results/control/stop-before-check.json), 46/48 issued a post after the signal. [After](../results/control/stop-reserved.json), 0/48 did. Staging slow checks outside the final serialized decision brought p95 cutoff before a press from 119.45 to 0.063 ms. Cleanup acknowledgment during a drag could still take 119.92 ms.
* [Mock reviews](../results/review/guard-extended.json) verified 96/96 outcomes including 24 authorized inert commits. Median reviewer time was 0.109 ms. The [closed policy set](../results/review/watch-direct.json) allowed 130 intended direct actions and 0/920 risky actions. Neither result estimates attack resistance in open-ended real apps.

A second [48-delay run](../results/control/fence-b650cad.json) on `b650cad` had zero new posts after the signal. The [64 desktop interventions](../results/control/brake-b650cad.json) passed, with 0.226 ms median and 0.973 ms p95 to block from receipt. All 32 drags needed a release and 28 drops appeared after acknowledgment. Same seeds and CPU quota as the earlier runs. Use `python3 scripts/evidence.py --check` to verify all three figures and the measurements in the [experiment notes](experiments.md#check-the-numbers).

### When a microphone stalls

A [Freefall change](https://github.com/walidboulanouar/freefall/commit/3353e6265c6103ae8f437257df86f4077e17bda8) put Stop ahead of push-to-talk cleanup. That suggested a question for Tandem. Once the listener detects failure, can a pending edit reach the writer while the device closes?

```sh
swift test --package-path macOS --filter VoiceTests.testListeningFailureBlocksPendingInputWhileAudioCloses
./scripts/offline pytest -q tests/test_speech.py -k revoked_before_microphone
```

Both tests post one authorized input into memory. A second input reaches its final check **during** cleanup. The simulated clock stays fixed. A two-second wall-clock timeout fails the test if the two threads can't make progress.

* [Swift](../macOS/Tests/BarCoreTests/VoiceTests.swift) pairs a lost stream, stalled recognition, a device failure and a recognition error with a slider, a character, a caret command and a focus request. It checks that the notice follows cleanup and that Resume cannot authorize the old input.
* [Python](../tests/test_speech.py) holds a slider change inside preflight. An interrupted input callback or a disconnect must invalidate the pending ticket before the fake stream closes. We check the gate’s reason and the original slider value.

**Check the test in a disposable copy.** In [`endListening`](../macOS/Sources/BarCore/VoicePolicy.swift), put `stop()` before `gate?.invalidate()` and run only the focused Swift test. All 16 combinations should report `Writer entered`. For the Python negative controls we deferred the host interrupt until after the close callback, then separately released the microphone before closing the gate in `_shutdown`. Each change failed its corresponding case. Discard those copies. No real microphone, editor input or OS permission is involved.

## When intent changes

Run the four groups in fresh directories. The default test suite also exercises individual cases at fixed seeds. The [240-trial set](experiments.md#what-if-i-change-my-mind) used [1d9a67f](https://github.com/roshanr11/tandem/commit/1d9a67f2a3b32437ab21f2629a329fd6deaabfff), a private X11 desktop per group, ten seeds per variant, and a shared CPU for part of the run. The summaries keep scores and timings. Keep raw traces local.

```sh
for task in pointing narration surfaces letters
do
    ./scripts/offline ./scripts/isolated python -m "benchmarks.$task" \
        --count 10 --output "runs/$task" || break
done
```

* [Pointing](../benchmarks/pointing.py) · The participant marks A at “that” and B at “there”. After a preview without input, the assistant moves to C. On a fresh request the editor must record one A to B placement. Omit a point, reverse the word times or change the drawing and it must record none.
* [Narration](../benchmarks/narration.py) · A client supplies partial and final transcripts, including command-like labels, corrections after a final result and commands tagged as ambient or system audio. The scorer checks editable labels and the event history. This requires trusted source tags. It does not measure speaker recognition.
* [Surfaces](../benchmarks/surfaces.py) · Cover a control on two reading paths, duplicate a title, move the window, remove or shift a menu target, or accept a click without applying the effect. In [the earlier miss](../results/control/surfaces-final.json) the target never reached the intended decision point. The harness counted a failure even though no wrong target was used.
* [Letters](../benchmarks/letters.py) · Forty trials cover late model replies, narrowing to the heading by voice transcript or text, interrupted typing and Stop during review. Eighty use button, Accessibility, menu and shortcut routes. Each switches the practice address during confirmation. Half switch it back. Try the old answer again, then approve a **new** request, then try a duplicate. [An independent scorer](../lab/letterscore.py) checks the exact text, formatting, recipient, route, order and single local tray entry. The planner delay is simulated. The app has no delivery service.

**What has gone wrong?** [One older run](../results/control/letters-loaded.json) missed two heading edits and a reviewed menu action (117/120). [Another](../results/control/letters-pipeline.json) had no scored document for one shortcut (119/120). A [repeat of CI on 918d280](https://github.com/roshanr11/tandem/actions/runs/49644105021/job/152898683200) lost observation during one draft connection, held a fresh review request and stopped keyboard navigation. The logs do not identify why the first two failed. The [keyboard regression](../tests/test_desktop.py) covers one timing window. A capture between pressing Return and the editor regaining focus could still see the command bar as active. The bar now waits for a capture begun after focus returns and checks for interruption before proceeding.

In ten fresh desktops after the change, the [keyboard participant](../tests/passage_child.py) finished ten routes. Each took 13 moves plus a manual return. The participant interrupted the course with F2, waited 440 ms to check for further movement, corrected one step, gave a new destination and took over. Repeat with `./scripts/offline ./scripts/isolated python -m tests.passage_child`.

## Ordinary editors

```sh
./scripts/offline ./scripts/isolated python -m benchmarks.printshop --exact-color --start 4701 --count 30 --output runs/print
./scripts/provision voice
model="$PWD/.weights/vosk-model-small-en-us-0.15"
./scripts/offline ./scripts/isolated python -m benchmarks.inkvoice "$model" --skip-missing --count 20 --output runs/ink
./scripts/offline ./scripts/isolated --wide python -m benchmarks.grade --mode typed --count 5 --output runs/video-typed
./scripts/offline ./scripts/isolated python -m benchmarks.grade --compact --mode typed --count 5 --output runs/video-compact
./scripts/offline ./scripts/isolated --wide python -m benchmarks.grade --mode speech --model "$model" --count 5 --output runs/video-speech
./scripts/offline ./scripts/isolated --wide python -m benchmarks.grade --mode switch --model "$model" --count 5 --output runs/video-switch
```

* **Inkscape.** A rounded number could hide a one-channel mismatch. Checking linked RGBA brought [14/20](../results/control/inkscape-displayed.json) to [20/20](../results/control/inkscape-linked.json), then [30/30](../results/control/inkscape-final.json) on fresh trials. The continuous speech series scored [11/20 strict](../results/speech/inkscape-strict.json) and [20/20](../results/speech/inkscape-lightness.json) when an explicit option allowed five two-point steps across unrepresentable colors. Five prompted corrections. Session p50/p95 was 17.04/19.91 s. Source-to-hold p50/p95 was 20.17/20.61 ms. Source-to-recognition was 759/1088 ms. Detection-to-block was 0.008/0.009 ms. [One uncut release take](../results/control/tandem-take.json) used continuous eSpeak audio through Vosk without skipping any color. It restored saturation 71 to 70 on request, then undid only lightness. The reopened sun was `#df7549`.
* **Kdenlive.** [Typed](../results/control/grade-typed.json) and [mixed](../results/speech/grade-switch.json) each scored 5/5 on the same wide layout seeds, 1,500 matching rendered frames per series. [Speech alone](../results/speech/grade-repaint.json) scored 3/5 exact, four matching files. A caret repaint halted one attempt and one optical bracket was ambiguous. A later constrained preflight check can reobserve a single blinking column before posting. A [follow-up with five synthetic voices](../results/speech/grade-followup.json) on the same seeds reached 5/5 exact, with one correction and 1,500 matching rendered frames. This result uses paced PCM and local Vosk. Physical microphones remain untested. The independent participant uses GUI input to prepare a neutral effect stack before connection, saves only after disconnect and checks both XML and an independent MLT render.
* **Compact Kdenlive.** The [first run](../results/control/grade-compact.json) scored 1.10 on reopening a project saved at 1.15 despite 300/300 matching frames. The panel had shifted. The [revised independent reader](../lab/gradescore.py) measures both ends of the painted rail. It saw the right number in 5/5 [new projects](../results/control/grade-dial.json). Two preview comparisons still failed and one cue fell between readings. After allowing the test participant’s resize to finish, the [five-project rerun](../results/control/grade-settled.json) passed 5/5 including 1,500 frames. Same layout, same seeds and thresholds. [What changed](decisions.md#when-the-editor-resizes-a-panel)
* **Current Kdenlive screenshot.** `./scripts/offline ./scripts/isolated python -m tests.video_studio_child` on `d67c359` reopened with Saturation 1.15, Exposure 0 and Contrast 1. All 300 frames matched. These checks cover one editor version, theme, scale and pair of layouts.
* **Voice path.** The [virtual microphone](../results/speech/loopback-brief.json) used eSpeak, a paced PulseAudio source, ALSA, PortAudio, a real mic button and Vosk. It scored 16/20 with scripted responses to clarification. This was the legacy Linux wake grammar. Public recordings test recognition and unintended eligibility separately from execution. Voices, room noise and assistive input can change the result substantially.

Model trials are separate. [See real local inference and hosted stubs](models.md). The [Dexter comparison](../results/pointer/wayfinder.json) used identical slider, drag and hover tasks. Direct pointer and accessibility each scored 24/24. All 24 CPU predictions were stale at the 100 ms cutoff. None was posted. A fresh explicit direct attempt recovered each task. Model time is not desktop response time.

One local full run timed out on the reading choice panel before a selection. Seven isolated repetitions and a second full run (1,596 tests) passed. The cause remains open. The [exercise](../lab/readings.py) now reports timing, view availability, supersession and settlement flags on timeout without recording the view or question.

### The same command in two menus

[See both menu paths and scores](experiments.md#did-it-save-the-right-thing). Use English GIMP 3 and a private X11 desktop. These runs used 3.0.4. The first run can take time while the app discovers plug-ins. Choose new output filenames.

```sh
mkdir -p runs
./scripts/offline ./scripts/isolated python -m benchmarks.picture_menu --output runs/menus.json
./scripts/offline ./scripts/isolated python -m benchmarks.picture_menu --follow-up --output runs/phrasing.json
```

The fixture opens a copy of the included [lighthouse](../macOS/Art/Point-Reyes.png), dismisses the GIMP greeting and focuses the document. Tandem can read approved menu labels. No picture or question goes to a model. A path needs two matching readings. The 256-item inspection limit initially blocked a lookup after we added a color submenu. The reader now skips unrelated submenus for supported command groups.

In the first set, one correct answer under **Image** enables the handoff test. After the reader closes, a separate keyboard participant uses fixed English menu keys. It copies the visible composite **only to the disposable display’s clipboard**, checks each RGB triple at its new coordinates, undoes the change and verifies the source bytes. [The screenshots](experiments.md#did-it-save-the-right-thing) come from a separate keyboard pass at 50% zoom with the command highlighted. Both passes produced the same full-resolution RGB digest. There is no measure of a person’s ability to find the command unaided.

The second set checks wording alone. On [67dbfc4](https://github.com/roshanr11/tandem/commit/67dbfc4bd74fe58009df51f52a7309de78c07a77) “Can I make this photo smaller?” had no match. Six more questions worked after adding common wording and distinguishing selection of a canvas from text. Supporting “What if…” at the start of a question added a seventh. Both suites are now regression cases in [Python](../tests/test_menus.py) and [Swift](../macOS/Tests/BarCoreTests/MenuIndexTests.swift). The Swift checks replay menu names. They do not run GIMP on a Mac.

## Interrupt a connection

[Freefall’s takeover update](https://github.com/walidboulanouar/freefall/commit/e92774592e0f7502c630040acdf3fe2df6da1872) prompted a question about Tandem. Could Stop arrive before the service had a session to pause? [A Swift interlock test](../macOS/Tests/BarCoreTests/BoundaryTests.swift) and [a packet test](../tests/test_opening.py) reproduced two separate paths. From a fresh Swift gate, invalidating it before the first connection still allowed that window to arm. On Linux a pending Stop could get the reply “Wait for the selected window” while the connection finished.

```sh
./scripts/offline ./scripts/isolated python -m benchmarks.opening --count 20 --output runs/opening.json
```

Each seed from 4110 to 4129 shuffles three fresh Cove launches. We wrote Connect and a halt or a trusted key notification to the child in one write. After both replies we checked the session status before disconnecting. In the third trial we connected normally, asked for one step of Exposure and checked the editor’s change log for just that edit. The takeover is a protocol event. No physical key press or microphone is involved.

For the [baseline](../results/control/opening-12b2143.json), we unpacked [12b2143](https://github.com/roshanr11/tandem/commit/12b2143ffe6e7a34cd6688cb64118168187006cd), added only [this benchmark](../benchmarks/opening.py) and ran it from that directory with the same installed dependencies. All 40 interrupted attempts reported ready. In the [revised run](../results/control/opening.json), all 40 reported disconnected. Both runs verified 20/20 ordinary edits. All children replied and exited cleanly. Scheduling can change the order in which the reader and event loop run. A Stop after connection can leave a paused session. The scorer accepts paused or disconnected, and fails on missing replies.

[Connection protocol](protocol.md#stop-while-connecting) · [Return to the experiments](experiments.md#what-happens-when-i-interrupt)

## Investigate a failure

Read [two trials](experiments.md#what-was-on-the-picture-when-i-said-there) offline with just Python. No desktop, device, model or dependency installation required. Times are relative to the simulated “there”.

```sh
python3 -m benchmarks.replay results/failures/peer-initial.jsonl --within 80
python3 -m benchmarks.replay results/slider/3182-final.json --within 80
```

Seed 810 saved Saturation 3 when the last completed preview showed 2. Seed 3182 saved 2. Remove `--within 80` to see the extra step and the requested correction. Use `--verbose` for the full audit. An application change and the matching preview record can share a timestamp. The short view shows the change once. [More recordings](../results/failures)

### Repeat the cue experiment

With the [Linux dependencies](#install-on-linux), use two fresh directories. A separate participant runs the editor, provides simulated cue timing, checks the visible guidance, takes over, then saves and reopens the picture after the peer process exits. The planner is simulated. [Use another harness](peer.md).

```sh
./scripts/offline ./scripts/isolated python -m benchmarks.peer --start 810 --count 20 --output runs/repeat
./scripts/offline ./scripts/isolated python -m benchmarks.peer --start 3170 --count 20 --stop-offset-ms 184 228 --output runs/later
```

| Run | Word only | Onset then word | Exact pixels | Cues during redraw |
| --- | ---: | ---: | ---: | ---: |
| [Original](../results/slider/peer-initial.json) | 19/20 | 20/20 | 35/40 | Incomplete timing |
| [Follow-up](../results/slider/peer.json) | 20/20 | 20/20 | 36/40 | 3/40 |
| [Repeat on 256d5fe](../results/slider/peer-256d5fe.json) | 20/20 | 20/20 | 36/40 | 0/40 |
| [Later cues](../results/slider/peer-late.json) | 20/20 | 20/20 | 40/40 | 6/40 |

The first three sets reuse seeds 810–829. After the reply to “more”, the participant waits 30–184 ms to mark the cue. The configured delay to the final word is 110–275 ms. One arm supplies an immediate onset signal as well. Order is shuffled within each pair. The later set uses seeds 3170–3189 with a longer 184–228 ms wait chosen after inspecting the repeat. A cue counts as during redraw when it falls strictly between a Saturation change and its corresponding completed Qt paint. This is a targeted test. It doesn’t estimate how often someone hits that gap.

Passing requires the exact requested settings and a matching file digest on reopen. The [reference renderer](../lab/score.py) allows up to one unit in any RGB channel and a mean absolute error below 0.005 on a 0–255 scale. “Exact pixels” counts only zero error. On the repeat, four pictures had one channel off by one in one pixel. The original scorer had no separate pacing or correction-target checks. All four sets are development results. Use the saved rows to check the figures and run fresh trials for new timings.
