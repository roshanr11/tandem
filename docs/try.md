# Five ways to try Tandem

Use synthetic content. Start in teaching mode. For now the most reliable creative demo is on **Linux**, in a private 1440 × 900 desktop. The [macOS bar](../macOS/README.md) has a different, narrower host. Its hardware behavior is unverified.

## 1. Rehearse before granting control

On Mac, choose **Check voice** while disconnected. Grant Microphone and Speech Recognition separately. Use the five on-screen prompts, starting with “Tandem, show me saturation.” Changing a partial transcript should replace the line. “Disconnect” ends the check. There should be no desktop capture, planner or OS input in the rehearsal. This is a proposed hardware check.

On Linux, after [installation](testing.md#install-on-linux) try `./scripts/offline ./demo` for an unattended regression test. To direct a real session yourself, launch `./scripts/studio` in a graphical X11 or Xwayland desktop with Xephyr. Use **Connect** for teaching. Control and microphone start off. The IP filter also blocks loopback TCP.

## 2. Teach without touching the picture

Use the Linux practice editor. Press **F2**, type `Show me saturation`, then Return. Repeat with `Make the cue gold`, `Make the cue larger` and `Clear cue`. Look for one outline that changes in place. At this point no slider should have moved. Try `increase exposure` before allowing edits. Check the refusal.

On Mac, use an expendable window that exposes a named AX control. Select it, leave edit toggles off, then **Connect to teach**. Ask `Show me Document` in TextEdit if the area exposes that label. A question or refusal is appropriate when the app uses a different accessible name.

### Make two decisions, one at a time

In the Linux picture editor, choose **Connect**. Select **Allow edits** if you want to try approving a change. Choose **Guide** or press Alt G, type `make it warmer then bring out the colors`, and press Return. Check that Warmth is outlined. Nothing has changed. **Apply once** accepts exactly the displayed edit. **Next step** asks for the second suggestion. You can also work manually in teaching mode. If you take over an editing session, a fresh request is needed after Resume.

## 3. Write across two windows

The Linux runner opens two new Mousepad processes in a fresh temporary directory. From your shell run

```sh
./scripts/offline ./scripts/isolated python -m lab.ordinary --interactive
```

Submit one line at a time. Use `type "Jo, Inez, and Jules."`, `save`, `switch to the other window`, `type "Meet at the quay."`, `save` and `disconnect`. Check both printed files. On a timing failure inspect before retrying. Omit `--interactive` for the scored two-document flow. These files disappear on exit.

On Mac, try the [TextEdit steps](../macOS/README.md#first-live-document) instead. Save manually. The Mac host has no general keyboard shortcut dispatcher.

## 4. Hold a moving slider and undo one property

In Cove, use **Allow edits** or **Alt+H** after connecting. Try `turn saturation up slowly`. Hit **F2** while it is moving. The value should hold at the beginning of composition. Type `there`. If offered a correction, choose `earlier sample` or `later sample`. `Back to cue` requests the estimate. Then `raise exposure by one` and `undo just that`. Saturation should remain. Try a manual edit during the next gesture. Require an explicit resume. End with `hand it back`.

## 5. Record a 30 to 60 second take

Use **Inkscape 1.4** with a new SVG. Check that `"$HOME/TandemSun.svg"` does not exist. For the optional Linux mic, install PortAudio, make a local input device available, and provision the recognition weights once. These commands use the repository root.

```sh
uv sync --locked --python 3.12 --extra x11 --extra lab --extra voice
./scripts/provision voice
./scripts/studio --inkscape --exact-color --skip-missing \
  --new-print "$HOME/TandemSun.svg" --model "$PWD/.weights/vosk-model-small-en-us-0.15"
```

The slider shows rounded HSL values. `--exact-color` enables a verified RGBA restoration. `--skip-missing` allows a two-point step after an extra wait where one point cannot be represented reliably. Omit both voice arguments and use F2 if you prefer typing. Say **“Tandem”** before commands on either bar. Linux also recognizes the older **“Aftertouch”** wake phrase. Stop and disconnect work without the name while listening. In quiet surroundings only, select hands-free before enabling the mic to omit the name. Anyone audible can issue commands in this mode.

Start recording with the sun selected, the HSL controls visible, teaching connected and the mic deliberately armed. Wait for the response between lines.

| Time | Direction | What to look for |
| --- | --- | --- |
| 0–6 s | “Show me saturation.” | A cue points at S. The sun stays still. |
| 6–15 s | Allow edits locally. “Turn it up slowly.” “Keep going.” | Visible steps. |
| 15–23 s | “There.” | A hold. Ask for “Back to cue” only if offered and desired. |
| 23–35 s | “Raise lightness by ten.” “Restore lightness.” | Compare the sun twice. The deeper color survives. |
| 35–45 s | “Hand it back.” | A summary and a hint. Control turns off. |
| 45–55 s | Save manually with Ctrl+S in Inkscape, then “Disconnect.” | Reopen the saved SVG and check the fill. |

**For a reproducible recording** use the existing IP-blocked test. It uses a synthetic eSpeak voice, real Vosk decoding, actual editor input, then a separate test participant saves and reopens the file. It does not listen to your mic. It creates a new MP4, WebVTT file and synthetic JSON trace. Use a fresh name every time.

```sh
./scripts/film "$PWD/.weights/vosk-model-small-en-us-0.15" "$PWD/runs/sun.mp4" --inkscape
```

**Video alternative** on Linux with Kdenlive 24.12.3, English Breeze Dark, Tesseract and FFmpeg, try `./scripts/studio --video --new-cut "$HOME/TandemDawn"`. Use a new, simple folder name without spaces. Use the sequence in step 4, then save manually in Kdenlive before closing. The runner prepares a synthetic clip with neutral effects before connecting. The reader is sensitive to fonts, keyframes, layout and version. The compact reopen scorer once misread 1.15 as 1.10 despite a matching file and render. Avoid relying on the compact recording path. The independent wide tests are described in [testing](testing.md#ordinary-editors).

If you see a wrong target, a selection change or an unexplained delay, stop. Do not repeat an uncertain edit. Inspect the document, then make a fresh choice.
