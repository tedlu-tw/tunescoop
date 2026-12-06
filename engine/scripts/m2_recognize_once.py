"""M2 smoke test: record from the microphone and identify the song.

Run from engine/:
  .venv/bin/python scripts/m2_recognize_once.py [--songs 3] [--seconds 10]
  .venv/bin/python scripts/m2_recognize_once.py --file clip.wav

With --songs N it records N times and waits for Enter between songs, so you
can change what is playing. Add -v to log Shazam's match skew and any
missing fields to stderr.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import time
from pathlib import Path

from tunescoop.audio.base import AudioError
from tunescoop.audio.mic import MicrophoneSource
from tunescoop.recognition.base import RecognitionError
from tunescoop.recognition.shazamio_impl import ShazamioRecognizer


async def identify(recognizer: ShazamioRecognizer, wav: bytes) -> None:
    started = time.monotonic()
    try:
        track = await recognizer.recognize(wav)
    except RecognitionError as exc:
        print(f"   ERROR ({exc.code}): {exc}")
        return
    took = time.monotonic() - started
    if track is None:
        print(f"   no match ({took:.1f} s)")
        return
    print(f"   title:  {track.title}")
    print(f"   artist: {track.artist}")
    print(f"   ISRC:   {track.isrc or '(none)'}")
    print(f"   cover:  {track.cover_url or '(none)'}")
    print(f"   shazam key {track.shazam_key}, answered in {took:.1f} s")


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--songs", type=int, default=1)
    parser.add_argument("--seconds", type=float, default=10.0)
    parser.add_argument("--file", type=Path, help="identify this audio file instead")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    if args.verbose:
        # aiohttp and shazamio are noisy at DEBUG; keep our own logs only.
        for name in ("aiohttp", "aiohttp_retry", "shazamio"):
            logging.getLogger(name).setLevel(logging.WARNING)

    recognizer = ShazamioRecognizer()
    try:
        if args.file:
            print(f"Identifying {args.file}...")
            await identify(recognizer, args.file.read_bytes())
            return 0
        source = MicrophoneSource()
        for i in range(1, args.songs + 1):
            if i > 1:
                await asyncio.to_thread(input, "Press Enter when the next song is playing... ")
            print(f"{i}/{args.songs} recording {args.seconds:g} s...")
            try:
                wav = await asyncio.to_thread(source.record_clip, args.seconds)
            except AudioError as exc:
                print(f"FAIL ({exc.code}): {exc}", file=sys.stderr)
                return 1
            await identify(recognizer, wav)
    finally:
        await recognizer.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
