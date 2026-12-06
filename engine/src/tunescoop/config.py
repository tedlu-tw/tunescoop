"""Settings and file locations for the engine."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# engine/src/tunescoop/config.py -> repo root is three levels above src/.
REPO_ROOT = Path(__file__).resolve().parents[3]

APP_SUPPORT_DIR = Path.home() / "Library" / "Application Support" / "Tunescoop"
TOKEN_CACHE_PATH = APP_SUPPORT_DIR / "spotify_token.json"
LOG_DIR = APP_SUPPORT_DIR / "logs"

SPOTIFY_SCOPES = (
    "playlist-read-private",
    "playlist-modify-public",
    "playlist-modify-private",
)


class ConfigError(RuntimeError):
    """Raised when a required setting is missing."""


def load_env() -> None:
    """Load variables from .env without overriding ones already set.

    Looks at TUNESCOOP_ENV_FILE first, then the repo root .env.
    """
    explicit = os.environ.get("TUNESCOOP_ENV_FILE")
    if explicit:
        load_dotenv(explicit, override=False)
    load_dotenv(REPO_ROOT / ".env", override=False)


@dataclass(frozen=True)
class SpotifySettings:
    client_id: str
    redirect_uri: str


def spotify_settings() -> SpotifySettings:
    load_env()
    client_id = os.environ.get("SPOTIFY_CLIENT_ID", "").strip()
    redirect_uri = os.environ.get("SPOTIFY_REDIRECT_URI", "").strip()
    missing = [
        name
        for name, value in (
            ("SPOTIFY_CLIENT_ID", client_id),
            ("SPOTIFY_REDIRECT_URI", redirect_uri),
        )
        if not value
    ]
    if missing:
        raise ConfigError(
            f"Missing {', '.join(missing)}. Copy .env.example to .env in "
            f"{REPO_ROOT} and fill it in."
        )
    return SpotifySettings(client_id=client_id, redirect_uri=redirect_uri)


@dataclass(frozen=True)
class SessionSettings:
    """Timing for the listening loop.

    Shazam (through ShazamIO) accepted about 3 recognitions per minute when
    measured in December 2026; at one clip every 15 s, every 4th request got
    HTTP 429. One clip every 20 s stays at that rate.
    """

    clip_seconds: float = 10.0
    interval_seconds: float = 20.0
    dedupe_window_seconds: float = 180.0
