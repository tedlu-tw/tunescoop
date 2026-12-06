import json
import stat

import pytest

from tunescoop.spotify import auth


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "test-client")
    monkeypatch.setenv("SPOTIFY_REDIRECT_URI", "http://127.0.0.1:8888/callback")


SCOPE = "playlist-read-private playlist-modify-public playlist-modify-private"


def test_save_writes_mode_0600_and_creates_dir(tmp_path):
    cache = auth.SecureTokenCache(tmp_path / "sub" / "token.json")
    cache.save_token_to_cache({"access_token": "a", "refresh_token": "r"})
    assert stat.S_IMODE(cache.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(cache.path.parent.stat().st_mode) == 0o700
    assert cache.get_cached_token()["access_token"] == "a"
    assert list(cache.path.parent.iterdir()) == [cache.path]  # no temp files left


def test_missing_file_and_bad_json_return_none(tmp_path):
    cache = auth.SecureTokenCache(tmp_path / "token.json")
    assert cache.get_cached_token() is None
    cache.path.write_text("{not json")
    assert cache.get_cached_token() is None
    assert not cache.has_refresh_token()


def test_missing_access_token_forces_expiry(tmp_path):
    cache = auth.SecureTokenCache(tmp_path / "token.json")
    cache.path.write_text(json.dumps({"refresh_token": "r", "expires_at": 9999999999}))
    assert cache.get_cached_token()["expires_at"] == 0
    assert cache.has_refresh_token()


def test_get_client_refreshes_when_access_token_removed(tmp_path, env, monkeypatch):
    cache = auth.SecureTokenCache(tmp_path / "token.json")
    cache.save_token_to_cache({"refresh_token": "r1", "scope": SCOPE, "expires_at": 9999999999})
    calls = []

    def fake_refresh(self, refresh_token):
        calls.append(refresh_token)
        info = {
            "access_token": "new",
            "refresh_token": refresh_token,
            "scope": SCOPE,
            "expires_at": 9999999999,
        }
        self.cache_handler.save_token_to_cache(info)
        return info

    monkeypatch.setattr(auth.SpotifyPKCE, "refresh_access_token", fake_refresh)
    sp = auth.get_client(cache)
    assert sp.auth_manager.get_access_token() == "new"
    assert calls and calls[0] == "r1"
    assert cache.get_cached_token()["access_token"] == "new"


def test_get_client_without_token_raises(tmp_path, env):
    with pytest.raises(auth.NotSignedInError):
        auth.get_client(auth.SecureTokenCache(tmp_path / "token.json"))


def test_get_client_with_too_few_scopes_raises(tmp_path, env):
    cache = auth.SecureTokenCache(tmp_path / "token.json")
    cache.save_token_to_cache(
        {
            "access_token": "a",
            "refresh_token": "r",
            "scope": "playlist-read-private",
            "expires_at": 9999999999,
        }
    )
    with pytest.raises(auth.NotSignedInError):
        auth.get_client(cache)


def test_token_is_stamped_with_client_id(tmp_path):
    cache = auth.SecureTokenCache(tmp_path / "token.json", client_id="app-a")
    cache.save_token_to_cache({"access_token": "a", "refresh_token": "r"})
    assert json.loads(cache.path.read_text())["client_id"] == "app-a"
    assert cache.get_cached_token()["access_token"] == "a"


def test_token_for_another_app_is_ignored(tmp_path):
    path = tmp_path / "token.json"
    auth.SecureTokenCache(path, client_id="app-a").save_token_to_cache(
        {"access_token": "a", "refresh_token": "r"}
    )
    other = auth.SecureTokenCache(path, client_id="app-b")
    assert other.get_cached_token() is None
    assert not other.has_refresh_token()


def test_unstamped_token_is_ignored_when_client_id_is_set(tmp_path):
    path = tmp_path / "token.json"
    path.write_text(json.dumps({"access_token": "a", "refresh_token": "r"}))
    assert auth.SecureTokenCache(path, client_id="app-a").get_cached_token() is None
    assert auth.SecureTokenCache(path).get_cached_token()["access_token"] == "a"


def test_default_cache_uses_configured_client_id(env):
    assert auth.default_cache().client_id == "test-client"
