"""M1 smoke test: record a clip from the microphone and save it as WAV.

Run from engine/:  .venv/bin/python scripts/m1_record_clip.py [--seconds 10] [--out PATH] [--play]

The default output is ~/Library/Application Support/Tunescoop/m1_clip.wav,
outside the repo.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import sounddevice as sd

from tunescoop import config
from tunescoop.audio.base import AudioError
from tunescoop.audio.mic import MicrophoneSource, encode_wav


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=10.0)
    parser.add_argument("--out", type=Path, default=config.APP_SUPPORT_DIR / "m1_clip.wav")
    parser.add_argument("--play", action="store_true", help="play the clip back with afplay")
    args = parser.parse_args()

    source = MicrophoneSource()
    device = sd.query_devices(kind="input")
    print(f"Input device: {device['name']}")
    print(f"Sample rate: {source.samplerate} Hz, mono, 16-bit")
    print(f"Recording {args.seconds:g} s...")

    started = time.monotonic()
    try:
        samples = source.record_samples(args.seconds)
    except AudioError as exc:
        print(f"FAIL ({exc.code}): {exc}", file=sys.stderr)
        return 1
    elapsed = time.monotonic() - started
    wav = encode_wav(samples, source.samplerate)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(wav)

    peak = int(np.abs(samples.astype(np.int32)).max())
    rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
    rms_dbfs = 20 * np.log10(max(rms, 1e-9) / 32768)
    duration = len(samples) / source.samplerate
    print(f"Recorded {duration:.2f} s of audio in {elapsed:.2f} s wall time")
    print(f"Peak {peak} / 32767, RMS {rms_dbfs:.1f} dBFS")
    print(f"Saved {len(wav)} bytes to {args.out}")
    print(f'Play it with: afplay "{args.out}"')
    if args.play:
        subprocess.run(["afplay", str(args.out)], check=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
