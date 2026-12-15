# Credits and dependencies

Tandem is an independent project. OpenAI and Steelman Labs do not sponsor or endorse it. Names and marks remain with their owners. The logo, practice documents, artwork, harness and editor fixtures are original work. See [LICENSE](../LICENSE) and [NOTICE](../NOTICE).

[Skydive](https://openai.com/index/meet-skydive/) motivated steerable computer use. [Codex](https://github.com/openai/codex) helped frame the value of an open harness. Richard Bolt’s [Put-That-There](https://www.media.mit.edu/speech/papers/1980/bolt_SIGGRAPH80_put-that-there.pdf) influenced timed reference binding. We studied OPENDIVE, OpenRealtime, Opensky, Freefall and others. [The source review](decisions.md) records revisions, tradeoffs and gaps in what could be accessed. We did not copy their implementations or assume access to private product infrastructure.

## Installed separately

* The [locked Python environment](../uv.lock) includes Pillow, Pydantic, HTTPX, websockets and msgpack. Optional Linux components include NumPy, python-xlib, Jeepney, PySide6 Essentials, Vosk, PortAudio bindings, SoundFile and sherpa-onnx. Dependencies retain their respective licenses. Qt for Python offers LGPLv3, GPLv3 and commercial terms. Review linked dependencies and applicable redistribution terms before bundling any binaries.
* X.Org, D-Bus, AT-SPI, Mousepad, Inkscape, KDE’s Kdenlive, MLT, Tesseract, eSpeak NG and FFmpeg are separately installed tools. The README screenshot shows Inkscape’s UI around an original SVG. No editor executable or proprietary desktop client is bundled.
* The optional [Dexter installer](../extras/dexter/install-linux-cpu) installs Steelman Labs’ Apache-2.0 interfaces and server at `959f53a545d23359ad28ee374ba9b7fcd1718692` into a separate environment. We consume proposals. No upstream desktop player is run. Check [the model card](https://huggingface.co/SteelmanLabs/Dexter-1-0.8B) before use.
* Optional model and evaluation downloads have [pinned sizes and hashes](../scripts/weights.json). They are not distributed here. Check their individual terms, including Qwen, SmolVLM, Vosk, [LibriSpeech](https://www.openslr.org/12/) and [Speech Commands](https://www.tensorflow.org/datasets/catalog/speech_commands). Results report measurements and synthetic or redacted events. No public speech recordings are repackaged.
