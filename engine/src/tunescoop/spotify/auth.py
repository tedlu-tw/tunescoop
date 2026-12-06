"""Spotify sign-in with Authorization Code + PKCE, and the token cache.

The token cache lives outside the repo at
~/Library/Application Support/Tunescoop/spotify_token.json with mode 0600.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

import spotipy
from spotipy.cache_handler import CacheHandler
from spotipy.oauth2 import SpotifyPKCE

from tunescoop import config

log = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 15


class NotSignedInError(RuntimeError):
    """Raised when an API call needs a token and none is cached."""


class SecureTokenCache(CacheHandler):
    """Stores the token JSON in a file only the current user can read."""

    def __init__(self, path: Path = config.TOKEN_CACHE_PATH) -> None:
        self.path = path

    def get_cached_token(self) -> dict[str, Any] | None:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as exc:
            log.warning("Could not read token cache %s: %s", self.path, exc)
            return None
        try:
            token_info = json.loads(raw)
        except json.JSONDecodeError:
            log.warning("Token cache %s is not valid JSON; ignoring it", self.path)
            return None
        if not isinstance(token_info, dict):
            return None
        if not token_info.get("access_token"):
            # spotipy decides whether to refresh only from expires_at, and
            # reads token_info["access_token"] directly when it thinks the
            # token is still valid. With the access token gone, force a
            # refresh so the refresh token is used instead of a KeyError.
            token_info["expires_at"] = 0
        return token_info

    def save_token_to_cache(self, token_info: dict[str, Any]) -> None:
        directory = self.path.parent
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=directory, prefix=".token-", suffix=".tmp")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(token_info, fh)
            os.replace(tmp_name, self.path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
        os.chmod(self.path, 0o600)

    def has_refresh_token(self) -> bool:
        token_info = self.get_cached_token()
        return bool(token_info and token_info.get("refresh_token"))

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)


def make_auth_manager(
    cache: SecureTokenCache | None = None, open_browser: bool = True
) -> SpotifyPKCE:
    settings = config.spotify_settings()
    return SpotifyPKCE(
        client_id=settings.client_id,
        redirect_uri=settings.redirect_uri,
        scope=" ".join(config.SPOTIFY_SCOPES),
        cache_handler=cache or SecureTokenCache(),
        open_browser=open_browser,
        requests_timeout=REQUEST_TIMEOUT_SECONDS,
    )


def sign_in(cache: SecureTokenCache | None = None) -> spotipy.Spotify:
    """Return a client, opening the browser to sign in if no usable token is cached.

    With a loopback redirect URI that has a port (http://127.0.0.1:8888/...),
    spotipy runs a one-shot local HTTP server to receive the callback, so no
    URL pasting is needed.
    """
    manager = make_auth_manager(cache)
    manager.get_access_token()
    return spotipy.Spotify(auth_manager=manager, requests_timeout=REQUEST_TIMEOUT_SECONDS)


def get_client(cache: SecureTokenCache | None = None) -> spotipy.Spotify:
    """Return a client from the cached token; never opens a browser.

    Raises NotSignedInError if there is no cached refresh token.
    """
    cache = cache or SecureTokenCache()
    if not cache.has_refresh_token():
        raise NotSignedInError("Not signed in to Spotify. Run: python -m tunescoop auth")
    manager = make_auth_manager(cache, open_browser=False)
    if manager.validate_token(cache.get_cached_token()) is None:
        # Cached token was granted for fewer scopes than we need now.
        raise NotSignedInError(
            "Cached Spotify token is missing required scopes. Run: python -m tunescoop auth"
        )
    return spotipy.Spotify(auth_manager=manager, requests_timeout=REQUEST_TIMEOUT_SECONDS)


def sign_out(cache: SecureTokenCache | None = None) -> None:
    (cache or SecureTokenCache()).clear()


def display_name(sp: spotipy.Spotify) -> str:
    me = sp.me()
    return str(me.get("display_name") or me.get("id") or "unknown user")
