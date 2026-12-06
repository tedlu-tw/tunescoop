"""Command line entry point: python -m tunescoop <command>."""

from __future__ import annotations

import argparse
import logging
import sys

from tunescoop import config
from tunescoop.spotify import auth, playlist


def _cmd_auth(args: argparse.Namespace) -> int:
    if args.sign_out:
        auth.sign_out()
        print("Signed out. Removed the cached Spotify token.")
        return 0
    sp = auth.sign_in()
    print(f"Signed in to Spotify as {auth.display_name(sp)}.")
    print(f"Token cache: {config.TOKEN_CACHE_PATH}")
    return 0


def _cmd_playlists(args: argparse.Namespace) -> int:
    sp = auth.get_client()
    items = playlist.list_playlists(sp)
    if args.modifiable:
        items = [p for p in items if p.modifiable]
    if not items:
        print("No playlists found.")
        return 0
    for p in items:
        count = "?" if p.track_count is None else str(p.track_count)
        flags = ", ".join(
            flag for flag, on in (("owned", p.owned), ("collaborative", p.collaborative)) if on
        )
        print(f"{p.id}  {count:>5}  {p.name}" + (f"  ({flags})" if flags else ""))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tunescoop")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging to stderr")
    sub = parser.add_subparsers(dest="command", required=True)

    p_auth = sub.add_parser("auth", help="sign in to Spotify (opens the browser)")
    p_auth.add_argument("--sign-out", action="store_true", help="delete the cached token")
    p_auth.set_defaults(func=_cmd_auth)

    p_pl = sub.add_parser("playlists", help="list your Spotify playlists")
    p_pl.add_argument(
        "--modifiable", action="store_true", help="only playlists you own or collaborate on"
    )
    p_pl.set_defaults(func=_cmd_playlists)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    try:
        return int(args.func(args))
    except (config.ConfigError, auth.NotSignedInError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
