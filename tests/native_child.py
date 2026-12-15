"""A portable integration test. The Swift parent supplies synthetic media."""

import argparse
import asyncio
import sys
from pathlib import Path

from PIL import Image

from aftertouch.config import Profile
from aftertouch.ipc import serve
from aftertouch.service import Service

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--native-pipe", type=Path)
    ap.add_argument("--jpeg", type=int)
    options = ap.parse_args()
    if options.jpeg is not None:
        Image.new("RGB", (120, 120), (options.jpeg, 0, 32)).save(sys.stdout.buffer, "JPEG")
    else:
        asyncio.run(serve(lambda emit: Service(emit, Profile(), native_pipe=options.native_pipe)))
