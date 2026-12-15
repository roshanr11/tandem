"""Generate the fixed development set locally with Kokoro. No downloads or device."""

from __future__ import annotations

import argparse
import hashlib
import subprocess
from pathlib import Path

from .pause_cases import DEVELOP, STYLES

# thewh1teagle/kokoro-onnx model-files-v1.1, without redistributing weights.
FILES = {
    "kokoro-v1.0.onnx": "beb0d1848dee9a49da392cc3df26958d46cfa35d321edf434f52949153f0df3a",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
MIXES = (
    {"af_heart": 0.58, "af_bella": 0.22, "af_nicole": 0.20},
    {"am_michael": 0.55, "am_echo": 0.30, "am_fenrir": 0.15},
    {"af_sarah": 0.48, "af_heart": 0.37, "af_nova": 0.15},
)
SPEEDS = (0.97, 1.02, 1.01, 0.98, 1.0, 0.99, 1.0)


def generate(models: Path, output: Path):
    import numpy as np
    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    for name, expected in FILES.items():
        with (models / name).open("rb") as fh:
            if hashlib.file_digest(fh, "sha256").hexdigest() != expected:
                raise ValueError(f"Unexpected model file: {name}")
    output.mkdir(parents=True, exist_ok=False)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    model = ort.InferenceSession(
        str(models / "kokoro-v1.0.onnx"), sess_options=options, providers=["CPUExecutionProvider"]
    )
    synth = Kokoro.from_session(model, str(models / "voices-v1.0.bin"))
    for name, blend in zip(STYLES, MIXES, strict=True):
        folder = output / name
        folder.mkdir()
        voice = sum(weight * synth.get_voice_style(style) for style, weight in blend.items())
        for index, (_, prompt) in enumerate(DEVELOP):
            samples, rate = synth.create(
                prompt, voice, speed=SPEEDS[index % len(SPEEDS)], lang="en-us"
            )
            raw = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-n",
                    "-nostdin",
                    "-f",
                    "s16le",
                    "-ar",
                    str(rate),
                    "-ac",
                    "1",
                    "-i",
                    "pipe:0",
                    "-ar",
                    "16000",
                    "-f",
                    "s16le",
                    str(folder / f"{index}.pcm"),
                ],
                check=True,
                input=raw,
            )
        print(name, len(DEVELOP), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("models", type=Path)
    parser.add_argument("output", type=Path)
    generate(**vars(parser.parse_args()))
