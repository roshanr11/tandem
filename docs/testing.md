# Run the tests and interpret the results

The committed [result sets](../results) are development measurements. They include unsuccessful trials, earlier implementations and injected faults. They are not one pooled benchmark. Use unique output directories for new runs. Account credentials, raw screens, model weights and microphone recordings are unnecessary.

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

For the interactive desktop, editor tests and voice paths add the following packages. Distribution versions matter. The grading lens targets Kdenlive 24.12.3, English Breeze Dark at 96 dpi. The print tests used Inkscape 1.4. For the optional public speech evaluation add `--extra corpus --extra recognition` to the sync command. Extra recognition dependencies are platform specific.

```sh
sudo apt-get install -y xserver-xephyr mousepad inkscape kdenlive melt ffmpeg tesseract-ocr-eng \
  espeak-ng libportaudio2 libsndfile1
uv sync --locked --python 3.12 --extra lab --extra x11 --extra voice
.venv/bin/ruff check
.venv/bin/ruff format --check
./scripts/offline ./scripts/isolated pytest -q -ra
./scripts/offline ./scripts/isolated python -m lab.ordinary
./scripts/offline ./scripts/isolated python -m examples.session
```

The release preparation run on Linux passed **702 Python tests** with the optional extras installed and **34 portable Swift tests** with Swift 6.2. A different host can skip unavailable desktop tests. Check the skip reasons. Native UI source parsed on Linux. See the [Mac checklist](../macOS/README.md) before drawing conclusions about macOS.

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

The prepared arm captured 620 frames and sent 100 observations to the planner. It reused 20 drafts and drew 20 early cues. Its median cue preceded the scripted final by 118 ms. A typical frame was 56.8 ms old at dispatch, with p95 128 ms. Median planner delay was 109 ms, policy 0.07 ms and input post 1.95 ms. Median app rendering was 12.2 ms and measured visible feedback 38.0 ms. Stages overlap. Do not sum them. Residual movement before correction had median one step. This arm exercised an explicitly enabled **disposable-only** automatic correction 17 times and a requested correction twice. The small differences between strategies do not establish general superiority.

[Idle measurements](../results/control/idle.json) over eight seconds recorded zero disconnected frames and about 0.085% of one CPU core. Teaching took seven frames, about 2.3% of one core and zero plans. These process numbers exclude a separate model server.

## Stop is a separate measurement

* [Loaded desktop](../results/control/brake-checked.json) used a second XTEST participant, X Record and an injected two-second late planner. All 64 trials blocked new task input. Receipt-to-block median was 0.322 ms and p95 4.477 ms. Injection-to-block p95 was 5.55 ms. All 32 held drags required release. In 25, the effect appeared after acknowledgment. No physical switch hardware was tested.
* [A fresh run](../results/control/brake-refresh.json) repeated all 64 loaded-desktop cases. No obsolete task input was posted. Receipt-to-block p95 was 1.576 ms and injection-to-block p95 was 2.55 ms. All 32 held drags needed release and 31 had effects visible after acknowledgment. The gate cannot recall a posted event.
* Injecting a 68–124 ms preflight delay exposed a lock problem. [Before](../results/control/stop-before-check.json), 46/48 issued a post after the signal. [After](../results/control/stop-reserved.json), 0/48 did. Staging slow checks outside the final serialized decision brought p95 cutoff before a press from 119.45 to 0.063 ms. Cleanup acknowledgment during a drag could still take 119.92 ms.
* [Mock reviews](../results/review/guard-extended.json) verified 96/96 outcomes including 24 authorized inert commits. Median reviewer time was 0.109 ms. The [closed policy set](../results/review/watch-direct.json) allowed 130 intended direct actions and 0/920 risky actions. Neither result estimates attack resistance in open-ended real apps.

## Ordinary editors

```sh
./scripts/offline ./scripts/isolated python -m benchmarks.printshop --exact-color --start 4701 --count 30 --output runs/print
./scripts/provision voice
model="$PWD/.weights/vosk-model-small-en-us-0.15"
./scripts/offline ./scripts/isolated python -m benchmarks.inkvoice "$model" --skip-missing --count 20 --output runs/ink
./scripts/offline ./scripts/isolated --wide python -m benchmarks.grade --mode typed --count 5 --output runs/video-typed
./scripts/offline ./scripts/isolated --wide python -m benchmarks.grade --mode switch --model "$model" --count 5 --output runs/video-switch
```

* **Inkscape.** A rounded number could hide a one-channel mismatch. Checking linked RGBA brought [14/20](../results/control/inkscape-displayed.json) to [20/20](../results/control/inkscape-linked.json), then [30/30](../results/control/inkscape-final.json) on fresh trials. The continuous speech series scored [11/20 strict](../results/speech/inkscape-strict.json) and [20/20](../results/speech/inkscape-lightness.json) when an explicit option allowed five two-point steps across unrepresentable colors. Five prompted corrections. Session p50/p95 was 17.04/19.91 s. Source-to-hold p50/p95 was 20.17/20.61 ms. Source-to-recognition was 759/1088 ms. Detection-to-block was 0.008/0.009 ms. [One uncut release take](../results/control/tandem-take.json) used continuous eSpeak audio through Vosk without skipping any color. It restored saturation 71 to 70 on request, then undid only lightness. The reopened sun was `#df7549`.
* **Kdenlive.** [Typed](../results/control/grade-typed.json) and [mixed](../results/speech/grade-switch.json) each scored 5/5 on the same wide layout seeds, 1,500 matching rendered frames per series. [Speech alone](../results/speech/grade-repaint.json) scored 3/5 exact, four matching files. A caret repaint halted one attempt and one optical bracket was ambiguous. A later constrained preflight check can reobserve a single blinking column before posting. Its repeat was interrupted by the release freeze, so there is no completed replacement speech series. The [compact run](../results/control/grade-compact.json) failed the reopen reading despite 300/300 matching frames. This remains unresolved. The independent participant uses GUI input to prepare a neutral effect stack before connection, saves only after disconnect and checks both XML and an independent MLT render.
* **Voice path.** The [virtual microphone](../results/speech/loopback-brief.json) used eSpeak, a paced PulseAudio source, ALSA, PortAudio, a real mic button and Vosk. It scored 16/20 with scripted responses to clarification. This was the legacy Linux wake grammar. Public recordings test recognition and unintended eligibility separately from execution. Voices, room noise and assistive input can change the result substantially.

Model trials are separate. [See real local inference and hosted stubs](models.md). The [Dexter comparison](../results/pointer/wayfinder.json) used identical slider, drag and hover tasks. Direct pointer and accessibility each scored 24/24. All 24 CPU predictions were stale at the 100 ms cutoff. None was posted. A fresh explicit direct attempt recovered each task. Model time is not desktop response time.

## Investigate a failure

The replay command above reads the first [peer timeline](../results/failures/peer-initial.jsonl). Seed 810 sampled 2 at the cue but saved 3. Compare the application change, the participant’s cue and the following paint. This is a trace inspection, without replaying input on your desktop. See [the participant contract](peer.md) to evaluate another harness. [Other failures](../results/failures) contain synthetic or redacted trial events. Old results describe earlier builds. Use current scripts to rerun the conditions, not to expect identical timings.
