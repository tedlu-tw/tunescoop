"""Spotify sign-in with Authorization Code + PKCE, and the token cache.

The token cache lives outside the repo at
~/Library/Application Support/Tunescoop/spotify_token.json with mode 0600.
Each token is stamped with the client ID of the Spotify app it was granted
to, so switching to another Spotify app means signing in again.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import tempfile
import threading
import time
import webbrowser
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import spotipy
from spotipy.cache_handler import CacheHandler
from spotipy.oauth2 import SpotifyPKCE

from tunescoop import config

log = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 15
SIGN_IN_TIMEOUT_SECONDS = 300.0


class NotSignedInError(RuntimeError):
    """Raised when an API call needs a token and none is cached."""


class SignInError(RuntimeError):
    """Browser sign-in failed, was declined, or timed out."""


class SignInCancelledError(SignInError):
    pass


class SecureTokenCache(CacheHandler):
    """Stores the token JSON in a file only the current user can read.

    With `client_id` set, saved tokens are stamped with it, and a cached
    token stamped with any other client ID (or none) is ignored.
    """

    def __init__(self, path: Path = config.TOKEN_CACHE_PATH, client_id: str | None = None) -> None:
        self.path = path
        self.client_id = client_id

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
        if self.client_id is not None and token_info.get("client_id") != self.client_id:
            log.info("Cached token is for another Spotify app; ignoring it")
            return None
        if not token_info.get("access_token"):
            # spotipy decides whether to refresh only from expires_at, and
            # reads token_info["access_token"] directly when it thinks the
            # token is still valid. With the access token gone, force a
            # refresh so the refresh token is used instead of a KeyError.
            token_info["expires_at"] = 0
        return token_info

    def save_token_to_cache(self, token_info: dict[str, Any]) -> None:
        if self.client_id is not None:
            token_info = {**token_info, "client_id": self.client_id}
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


def default_cache() -> SecureTokenCache:
    """The token cache for the configured Spotify app."""
    return SecureTokenCache(client_id=config.spotify_settings().client_id)


def make_auth_manager(
    cache: SecureTokenCache | None = None, open_browser: bool = True
) -> SpotifyPKCE:
    settings = config.spotify_settings()
    return SpotifyPKCE(
        client_id=settings.client_id,
        redirect_uri=settings.redirect_uri,
        scope=" ".join(config.SPOTIFY_SCOPES),
        cache_handler=cache or default_cache(),
        open_browser=open_browser,
        requests_timeout=REQUEST_TIMEOUT_SECONDS,
    )


class _CallbackHandler(BaseHTTPRequestHandler):
    server: _CallbackServer

    def do_GET(self) -> None:  # noqa: N802 (name set by BaseHTTPRequestHandler)
        url = urlparse(self.path)
        if url.path != self.server.expected_path:
            self.send_response(404)
            self.end_headers()
            return
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.server.result = query
        ok = "code" in query
        body = (
            "Signed in to Spotify. You can close this tab."
            if ok
            else "Spotify sign-in did not finish. You can close this tab and try again."
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(f"<html><body><p>{body}</p></body></html>".encode())

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        log.debug("callback server: " + format, *args)


class _CallbackServer(HTTPServer):
    def __init__(self, address: tuple[str, int], expected_path: str) -> None:
        super().__init__(address, _CallbackHandler)
        self.expected_path = expected_path
        self.result: dict[str, str] | None = None
        self.timeout = 0.5  # handle_request() returns at least this often


def sign_in_with_browser(
    cache: SecureTokenCache | None = None,
    timeout: float = SIGN_IN_TIMEOUT_SECONDS,
    cancel: threading.Event | None = None,
    open_url: Callable[[str], Any] = webbrowser.open,
) -> spotipy.Spotify:
    """Open the Spotify consent page and wait for the redirect to 127.0.0.1.

    spotipy's own flow waits for the callback with no time limit; this one
    gives up after `timeout` seconds, stops early when `cancel` is set, and
    ignores stray requests such as /favicon.ico.
    """
    settings = config.spotify_settings()
    redirect = urlparse(settings.redirect_uri)
    if redirect.scheme != "http" or redirect.hostname not in ("127.0.0.1", "localhost"):
        raise SignInError("SPOTIFY_REDIRECT_URI must look like http://127.0.0.1:8888/callback.")
    if not redirect.port:
        raise SignInError("SPOTIFY_REDIRECT_URI needs a port, like http://127.0.0.1:8888/callback.")

    manager = make_auth_manager(cache, open_browser=False)
    state = secrets.token_urlsafe(16)
    url = manager.get_authorize_url(state=state)
    try:
        server = _CallbackServer(("127.0.0.1", redirect.port), redirect.path or "/")
    except OSError as exc:
        raise SignInError(
            f"Port {redirect.port} is in use, so the sign-in callback cannot be received."
        ) from exc
    try:
        open_url(url)
        deadline = time.monotonic() + timeout
        while server.result is None:
            if cancel is not None and cancel.is_set():
                raise SignInCancelledError("Sign-in was cancelled.")
            if time.monotonic() > deadline:
                raise SignInError("Sign-in timed out. Try again.")
            server.handle_request()
    finally:
        server.server_close()

    result = server.result
    if result.get("state") != state:
        raise SignInError("Sign-in response did not match the request. Try again.")
    if "error" in result:
        if result["error"] == "access_denied":
            raise SignInError("Spotify access was not allowed.")
        raise SignInError(f"Spotify sign-in failed: {result['error']}")
    manager.get_access_token(code=result["code"], check_cache=False)
    return spotipy.Spotify(auth_manager=manager, requests_timeout=REQUEST_TIMEOUT_SECONDS)


def sign_in(
    cache: SecureTokenCache | None = None, cancel: threading.Event | None = None
) -> spotipy.Spotify:
    """Return a client, opening the browser to sign in if no usable token is cached."""
    cache = cache or default_cache()
    if cache.has_refresh_token():
        manager = make_auth_manager(cache, open_browser=False)
        if manager.validate_token(cache.get_cached_token()) is not None:
            return spotipy.Spotify(auth_manager=manager, requests_timeout=REQUEST_TIMEOUT_SECONDS)
    return sign_in_with_browser(cache, cancel=cancel)


def get_client(cache: SecureTokenCache | None = None) -> spotipy.Spotify:
    """Return a client from the cached token; never opens a browser.

    Raises NotSignedInError if there is no cached refresh token.
    """
    cache = cache or default_cache()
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
