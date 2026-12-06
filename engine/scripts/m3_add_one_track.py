"""M3 smoke test: match a recognized track on Spotify and add it to a playlist.

Run from engine/:
  .venv/bin/python scripts/m3_add_one_track.py --playlist <id>
  .venv/bin/python scripts/m3_add_one_track.py --playlist <id> --from-mic
  .venv/bin/python scripts/m3_add_one_track.py --dry-run

Steps:
1. A deliberately wrong title must give "no match".
2. The track (default: the one recognized during M2, or --from-mic) is
   matched on Spotify.
3. It is added to the playlist, then added again; the second add must be
   skipped as a duplicate. Skipped with --dry-run.

Use a test playlist you own; get its ID from `python -m tunescoop playlists --modifiable`.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from tunescoop import config
from tunescoop.audio.base import AudioError
from tunescoop.audio.mic import MicrophoneSource
from tunescoop.recognition.base import RecognitionError
from tunescoop.recognition.models import Track
from tunescoop.recognition.shazamio_impl import ShazamioRecognizer
from tunescoop.spotify import auth, matcher, playlist


async def recognize_from_mic(seconds: float) -> Track | None:
    print(f"Recording {seconds:g} s...")
    wav = await asyncio.to_thread(MicrophoneSource().record_clip, seconds)
    recognizer = ShazamioRecognizer()
    try:
        return await recognizer.recognize(wav)
    finally:
        await recognizer.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--playlist", help="ID of a playlist you own or collaborate on")
    parser.add_argument("--dry-run", action="store_true", help="match only; do not add")
    parser.add_argument("--from-mic", action="store_true", help="recognize the track first")
    parser.add_argument("--title", default="Fall Apart")
    parser.add_argument("--artist", default="Discovery Zone")
    parser.add_argument("--isrc", default="DEYA31900039")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()
    if not args.dry_run and not args.playlist:
        parser.error("--playlist is required unless --dry-run is given")
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    for name in ("spotipy", "urllib3", "aiohttp", "shazamio"):
        logging.getLogger(name).setLevel(logging.WARNING)

    sp = auth.get_client()
    ok = True

    print("1. Wrong title check...")
    wrong = Track("Zzqx Nonexistent Xylophone Song", args.artist, None, "0", None)
    result = matcher.find_track(sp, wrong)
    if result.matched:
        print(f"   FAIL: matched {result.candidate}")
        ok = False
    else:
        print(f"   no match, as expected: {result.reason}")

    if args.from_mic:
        try:
            track = asyncio.run(recognize_from_mic(10))
        except (AudioError, RecognitionError) as exc:
            print(f"FAIL ({exc.code}): {exc}", file=sys.stderr)
            return 1
        if track is None:
            print("FAIL: Shazam found no match; play a song and try again", file=sys.stderr)
            return 1
    else:
        track = Track(args.title, args.artist, args.isrc or None, "0", None)
    print(f"2. Matching {track.title!r} by {track.artist} (ISRC {track.isrc or 'none'})...")
    result = matcher.find_track(sp, track)
    if not result.matched:
        print(f"   FAIL: {result.reason}")
        return 1
    cand = result.candidate
    print(f"   {cand.name} by {', '.join(cand.artists)} -> {cand.uri}")
    print(f"   reason: {result.reason} (query: {result.query})")

    if args.dry_run:
        print("3. Skipped (dry run)")
    else:
        print(f"3. Adding to playlist {args.playlist}...")
        mine = {p.id: p for p in playlist.list_playlists(sp)}
        target = mine.get(args.playlist)
        if target is None or not target.modifiable:
            print("   FAIL: that playlist is not one you own or collaborate on")
            return 1
        contents = playlist.load_contents(sp, args.playlist)
        print(f"   playlist {target.name!r} has {len(contents.uris)} tracks")
        first = playlist.add_track(sp, contents, cand.uri, cand.isrc)
        print(f"   first add: {first.reason}")
        reread = playlist.load_contents(sp, args.playlist)
        if cand.uri not in reread.uris:
            print("   FAIL: track is not in the playlist after adding")
            ok = False
        second = playlist.add_track(sp, reread, cand.uri, cand.isrc)
        print(f"   second add: {second.reason}")
        if second.added:
            print("   FAIL: second add was not skipped")
            ok = False

    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (config.ConfigError, auth.NotSignedInError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(2)
