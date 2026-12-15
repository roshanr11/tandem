# Tandem in pictures

**Tandem is an open-source desktop assistant you steer by voice or text.** Ask where a control is, preview a change or take over while a slider is moving. Start with built-in commands or connect a model you choose.

[Try Tandem](../README.md#quickstart) · [What works today](../README.md#what-is-verified) · [How we tested it](testing.md) · [Project license](../LICENSE)

## Artwork

[![Tandem. Your desktop, in your words. A sailboat turns toward a lighthouse and a voice asks how to make the scene warmer.](media/social-preview.png)](media/social-preview.png)

[Social image · 1280 × 640](media/social-preview.png) · [Editable SVG](media/social-preview.svg) · [Wide banner](media/cover.svg) · [Three-stroke mark](media/tandem.svg)

The lighthouse artwork illustrates the idea. The screens below show the software. The social image uses Open Sans. The PNG has the type already rendered.

## A question, a choice, a change

**“Can you help me improve this picture?”** Choose what looks off to you. The guide explains a control. Choosing a topic leaves the picture alone.

<p align="center">
  <a href="media/mac-question.png"><img width="47%" src="media/mac-question.png" alt="A Mac question ready to check with the microphone off."></a>
  &nbsp;
  <a href="media/mac-topics.png"><img width="47%" src="media/mac-topics.png" alt="The Mac picture guide offers Color intensity, Light or dark, and Warm or cool."></a>
</p>

**“Help me raise exposure by one.”** Compare the current practice image and a proposed change. The slider still reads zero in both views. The person decides whether to apply it.

<p align="center">
  <a href="media/mac-current.png"><img width="47%" src="media/mac-current.png" alt="Current lighthouse picture with Exposure at 0 and a proposed increase to 1."></a>
  &nbsp;
  <a href="media/mac-preview.png"><img width="47%" src="media/mac-preview.png" alt="A brighter preview labeled Exposure 1. The control remains at 0 until the person approves."></a>
</p>

These images are separate states from the running SwiftUI tests on a hosted Mac. The [voice test](../macOS/Tests/FirstRunTests/QuestionFlowTests.swift) supplies a transcript. The [picture test](../macOS/Tests/FirstRunTests/PictureLessonTests.swift) checks an approved comparison against the rendered result.

## A choice after “there”

<p align="center">
  <a href="media/mac-readings.png"><img src="media/mac-readings.png" width="48%" alt="Saturation stopped at 3. Preview 2, Use earlier 2 and Keep 3 are separate choices."></a>
  &nbsp;
  <a href="media/mac-reading-preview.png"><img src="media/mac-reading-preview.png" width="48%" alt="The picture previews Saturation 2. The live slider still reads 3, with Show current, Keep 3 and Stop available."></a>
</p>

*The [Mac test](../macOS/Tests/FirstRunTests/PictureLessonTests.swift) switches views twice and checks the pixels and slider value before requesting one edit.*

These [two Mac views](../macOS/README.md#compare-after-stopping) come from the same session. The marker in the upper left shows when the user is looking at a copy. Compare the setting on the right, which stays at 3.

## A real spreadsheet, one hint

[![The Gnumeric toolbar with a green cue around Sum.](media/sheet-sum.png)](media/sheet-sum.png)

**“How do I add these up?”** In this disposable Linux exercise Tandem sees the toolbar and menu headings. It knows the layout because the exercise generated the worksheet. A separate test participant entered the formula after disconnecting. [Finished workbook](media/sheet-finished.png) · [Reopened results](testing.md#who-entered-the-formula)

## Footage

[Watch the 33-second Inkscape edit](https://github.com/roshanr11/tandem/raw/refs/heads/main/docs/media/Tandem-Inkscape.mp4) · [Captions](media/Tandem-Inkscape.vtt) · [Still](media/inkscape.png) · [Comparison of saved colors](../results/control/tandem-take.json)

This is a real Linux session with scripted input. The voice is synthetic. The local recognizer hears the audio in real time. Tandem changes the color of the sun, adjusts the light and restores just the light. The recording does not measure recognition from a human speaker.

## Project details

* **Platforms** · Source alpha for macOS 14+ and a Linux practice desktop. [Current limits](../SECURITY.md)
* **Models** · No model download for the first lesson. [Local inference, compatible endpoints and other adapters](models.md)
* **Attribution** · [Tandem on GitHub](https://github.com/roshanr11/tandem). Original work under Apache 2.0. [Credits and dependencies](credits.md)

Tandem is independent of OpenAI and Steelman Labs. Please retain the context about scripted input, supplied speech and the application shown when sharing results.
