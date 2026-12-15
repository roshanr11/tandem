# Five ways to try Tandem

Start in teaching mode with the included pictures. On a Mac, try [a picture inside Tandem](../macOS/README.md#start-inside-tandem) without any desktop permissions. On Linux, [install the lab](testing.md#install-on-linux) for a private practice desktop. The picture and spreadsheet fit a 1280 × 720 display.

## 1. Rehearse before granting control

On Mac, choose **Check voice** while disconnected. Check the phrases with the mic off. Only **Start listening** should ask for missing Microphone and Speech Recognition permissions. Use the five on-screen prompts, starting with “Tandem, show me saturation.” Changing a partial transcript should replace the line. “Disconnect” ends the check. There should be no desktop capture, planner or OS input in the rehearsal. The preview and cancel path has an [automated app test](testing.md#macos). Live recognition needs a hardware test.

On Linux, after [installation](testing.md#install-on-linux) try `./scripts/offline ./demo` for an unattended regression test. To direct a real session yourself, launch `./start` in a graphical X11 or Xwayland desktop with Xephyr. Use **Connect** for teaching. Control and microphone start off. The IP filter also blocks loopback TCP.

**On a small screen** the picture and spreadsheet adapt to the display. The launcher reserves 32 pixels across and 72 vertically for window edges and desktop panels. Leave enough room on each monitor for the practice window and its Stop button. If you have unusually large panels, move or hide them before granting control. The minimum display size is 1232 × 720. The other exercises use a fixed 1440 × 900 window and require 1472 × 972. Use `./start --test` for the picture check without a display.

## 2. Teach without touching the picture

Start with the picture in **Try it here** on Mac or the Linux practice editor. Ask **“Help me improve this picture.”** What looks wrong to you? If the light feels flat, choose **Light or dark**. If the water looks washed out, choose **Color intensity**. You can also say **“Tandem, show option two”** for the second title. The numbers follow the layout, so read the current choices. Only a hint appears. You can give your own answer instead.

**Try describing the problem.** Type `The picture looks too dark`, `The colors look washed out` or `This photo looks too blue`. Tandem looks for one visible slider by name, checks it again and gives you a direction to try. These phrases work locally with no model request. A hint has no Apply button, even with edits enabled. If two sliders could fit, ask “Show me around.” Other wording can take a different route. Start with **How do I** to ask for guidance.

[![Tandem points to Exposure and suggests checking the shadows and the brightest areas. The picture stays at zero.](media/hint.png)](media/hint.png)

*Real Linux practice session at 1248 × 648. The [test driver](../lab/guide.py) typed the description, checked the highlight and verified that no input was dispatched to the editor.*

Use the Linux practice editor. Press **F2**, type `Show me saturation`, then Return. Repeat with `Make the cue gold`, `Make the cue larger` and `Clear cue`. Look for one outline that changes in place. At this point no slider should have moved. Try `increase exposure` before allowing edits. Check the refusal.

On Mac, choose **Try it here**. Ask `How do I make it warmer?` Move the highlighted Warmth slider and pause. The guide can report a stable value without running another model request. **End guide** clears the step. Ask `Show me around` for a tour. Advance one control at a time. While a control is highlighted, ask “What does this do?” Tandem uses the current cue and two fresh readings. It keeps your place without approving anything. If you were reviewing an edit, choose **Check again** for a new suggestion. During a tour, “What else is here?” moves to the next control. You can also [use a separate window](../macOS/README.md#connect-to-a-window).

### Total a column in Gnumeric

On Linux, install `gnumeric` and `xserver-xephyr` with the [practice packages](testing.md#install-on-linux). Open the disposable market workbook in a desktop session.

```sh
./start --sheet
```

1. **Connect** shares the visible menu headings and toolbar names. The practice bar has no microphone or editing controls. After **Connect** or **Alt+H**, type **How do I add these up?** and press Return.
2. Find the green outline around **∑**. Click **Disconnect**. From the keyboard, use **F6** to return to the bar and **Alt+H** to disconnect. Tandem releases the window and keeps a short instruction for this example on screen. It knows the exercise because it created the practice workbook. It never inspects cell values.
3. In the empty total under **Baskets sold**, choose **∑**, drag across just the five counts above it and press Enter. To use the keyboard after clicking **∑**, press ↑ once, hold Shift and press ↑ four more times, then press Return. For keyboard only, type `=SUM(B3:B7)` in the empty cell **B8** and press Enter. Either way, check that the formula covers **B3 through B7**.
4. Click the total to inspect your formula. **End practice** or **F6** followed by **Alt+Q** discards the workbook. Each new run can have different counts.

Try another question before disconnecting. **“Help me format these numbers”** offers **Money**, **Percent** or **Group digits**. Choose one to see the matching button. **Stop** pauses the guide. **Resume** can only return to teaching.

[See the cue](media/sheet-sum.png) · [See one saved result](media/sheet-finished.png) · [Compare local planners](models.md#asking-for-help-in-a-real-spreadsheet)

### Find a tool in another program

Linux can read visible top-level menus and toolbar controls in tested versions of Mousepad and Thunar. Add the `mousepad` and `thunar` packages and run

```sh
./scripts/offline ./scripts/isolated python -m lab.tools
./scripts/offline ./scripts/isolated python -m lab.tools --app thunar
```

Use `--interactive` to type requests in the terminal. The isolated display is headless. The runner checks the selected control and leaves the synthetic file unchanged. These lessons do not open menus, change files or select arbitrary destinations.

### Look inside a menu without opening it

Choose **Local commands** on Mac. Keep a disposable TextEdit document in front, choose **Use front window** and check its name. **Find a menu command** takes a short description such as `select everything`. Choose **Find**. The search stays on your Mac and needs only Accessibility. It works before you connect.

Try the same lookup in a private Linux window. The first example in Mousepad found **Document → Word Wrap**. In Thunar the tested version exposed no commands under View. Tandem can still point to a visible heading.

```sh
./scripts/offline ./scripts/isolated python -m lab.tools --menu "How do I wrap long lines?"
./scripts/offline ./scripts/isolated python -m lab.tools --app thunar --menu "word wrap"
```

In an existing isolated X11 lab, run `tandem windows`, then `tandem find-menu --window ID` and type your query at the prompt. No planner, screen capture or interaction with the menu is involved. A verified title tells you where to look. An item can be dimmed until you change the selection.

### Make two decisions, one at a time

In the Linux picture editor, choose **Connect**. Select **Allow edits** if you want to try approving a change. Choose **Guide** or press Alt G, type `make it warmer then bring out the colors`, and press Return. Check that Warmth is outlined. Nothing has changed. **Apply once** accepts exactly the displayed edit. **Next step** asks for the second suggestion. You can also work manually in teaching mode. If you take over an editing session, a fresh request is needed after Resume.

A question may need a reply. Try `Help me improve this picture`. If the guide asks, type `I mean raise exposure by one`. A reply can refine the proposed step. Only **Apply once** accepts it. For a [tested example](../results/models/clarification.json) that declines the first edit and chooses two others, run `./scripts/offline ./scripts/isolated python -m lab.guide --tour --clarify`.

## 3. Write across two windows

The Linux runner opens two new Mousepad processes in a fresh temporary directory. From your shell run

```sh
./scripts/offline ./scripts/isolated python -m lab.ordinary --interactive
```

Submit one line at a time. Use `type "Jo, Inez, and Jules."`, `save`, `switch to the other window`, `type "Meet at the quay."`, `save` and `disconnect`. Check both printed files. On a timing failure inspect before retrying. Omit `--interactive` for the scored two-document flow. These files disappear on exit.

On Mac, try the [TextEdit steps](../macOS/README.md#first-live-document) instead. Save manually. The Mac host has no general keyboard shortcut dispatcher.

## 4. Hold a moving slider and undo one property

In Cove, use **Allow edits** or **Alt+H** after connecting. Try `turn saturation up slowly`. Hit **F2** while it is moving. The value should hold at the beginning of composition. Type `there`. If offered a correction, choose `earlier sample` or `later sample`. `Back to cue` requests the estimate. Then `raise exposure by one` and `undo just that`. Saturation should remain. Try a manual edit during the next gesture. Require an explicit resume. End with `hand it back`.

### Which value looked right?

![Cove with a choice between an earlier reading of 1, a later reading of 2 and a settled value of 3](media/readings.png)

A cue can land between changes. Tandem can show two readings around that cue. **Earlier** and **Later** refer to time, even when the numbers are going down. **Keep** dismisses the choice without touching the slider. When two readings are identical or already match the current value, expect fewer buttons.

In the Linux practice bar, press **F2**, then **Alt+R** to focus the first choice. Press **Tab** to move between them and **Space** to choose. Focusing a button makes no edit. The choice lasts up to 45 seconds. Stopping, starting another edit, taking over or changing the slider can clear it sooner. On Mac, use the buttons in the bar. You can also ask for the `earlier sample`, `later sample` or `back to cue` while the readings are current.

This is a [real editor check with a timed cue](testing.md#choose-a-reading). People can take longer to decide or speak. No sensor knows precisely when a picture looked right to you.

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
