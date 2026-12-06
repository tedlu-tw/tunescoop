import socket
import threading
import urllib.request
from urllib.parse import parse_qs, urlparse

import pytest

from tunescoop.spotify import auth


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def port(monkeypatch):
    port = free_port()
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "test-client")
    monkeypatch.setenv("SPOTIFY_REDIRECT_URI", f"http://127.0.0.1:{port}/callback")
    return port


@pytest.fixture
def exchanged(monkeypatch):
    codes = []
    monkeypatch.setattr(
        auth.SpotifyPKCE,
        "get_access_token",
        lambda self, code=None, check_cache=True: codes.append(code) or "token",
    )
    return codes


def browser(port, query_for_state):
    """Fake browser: requests /favicon.ico, then the callback with a query."""

    def open_url(url):
        state = parse_qs(urlparse(url).query)["state"][0]

        def go():
            base = f"http://127.0.0.1:{port}"
            try:
                urllib.request.urlopen(base + "/favicon.ico", timeout=2)
            except Exception:
                pass
            urllib.request.urlopen(f"{base}/callback?{query_for_state(state)}", timeout=2).read()

        threading.Thread(target=go, daemon=True).start()

    return open_url


def test_successful_sign_in_exchanges_code(port, exchanged, tmp_path):
    cache = auth.SecureTokenCache(tmp_path / "t.json")
    auth.sign_in_with_browser(
        cache, timeout=5, open_url=browser(port, lambda s: f"code=abc&state={s}")
    )
    assert exchanged == ["abc"]


def test_state_mismatch_is_rejected(port, exchanged, tmp_path):
    with pytest.raises(auth.SignInError, match="did not match"):
        auth.sign_in_with_browser(
            auth.SecureTokenCache(tmp_path / "t.json"),
            timeout=5,
            open_url=browser(port, lambda s: "code=abc&state=forged"),
        )
    assert exchanged == []


def test_access_denied(port, exchanged, tmp_path):
    with pytest.raises(auth.SignInError, match="not allowed"):
        auth.sign_in_with_browser(
            auth.SecureTokenCache(tmp_path / "t.json"),
            timeout=5,
            open_url=browser(port, lambda s: f"error=access_denied&state={s}"),
        )


def test_cancel_and_timeout(port, tmp_path):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(auth.SignInCancelledError):
        auth.sign_in_with_browser(
            auth.SecureTokenCache(tmp_path / "t.json"), cancel=cancel, open_url=lambda u: None
        )
    with pytest.raises(auth.SignInError, match="timed out"):
        auth.sign_in_with_browser(
            auth.SecureTokenCache(tmp_path / "t.json"), timeout=0.6, open_url=lambda u: None
        )


def test_port_in_use(port, tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", port))
        s.listen()
        with pytest.raises(auth.SignInError, match="in use"):
            auth.sign_in_with_browser(
                auth.SecureTokenCache(tmp_path / "t.json"), open_url=lambda u: None
            )
