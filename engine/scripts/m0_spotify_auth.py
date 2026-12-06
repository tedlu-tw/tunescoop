"""M0 smoke test: sign in, list playlists, then check token refresh.

Run from engine/:  .venv/bin/python scripts/m0_spotify_auth.py

Steps:
1. Sign in (opens the browser only if no usable token is cached).
2. List playlists.
3. Delete the access token from the cache but keep the refresh token,
   build a fresh client, and make an API call. The call must succeed and the
   cache must hold a new access token with file mode 0600.
"""

from __future__ import annotations

import stat
import sys

from tunescoop import config
from tunescoop.spotify import auth, playlist


def main() -> int:
    cache = auth.SecureTokenCache()

    print("1. Signing in...")
    sp = auth.sign_in(cache)
    print(f"   signed in as {auth.display_name(sp)}")

    print("2. Listing playlists...")
    items = playlist.list_playlists(sp)
    modifiable = [p for p in items if p.modifiable]
    print(f"   {len(items)} playlists, {len(modifiable)} you can modify")
    for p in items[:10]:
        count = "?" if p.track_count is None else p.track_count
        print(f"   - {p.name} ({count} tracks){' [owned]' if p.owned else ''}")

    print("3. Testing refresh with the access token removed...")
    token_info = cache.get_cached_token()
    if not token_info or not token_info.get("refresh_token"):
        print("   FAIL: no refresh token in cache")
        return 1
    old_access = token_info.get("access_token")
    token_info.pop("access_token", None)
    cache.save_token_to_cache(token_info)

    sp2 = auth.get_client(cache)
    name = auth.display_name(sp2)
    refreshed = cache.get_cached_token() or {}
    new_access = refreshed.get("access_token")
    mode = stat.S_IMODE(config.TOKEN_CACHE_PATH.stat().st_mode)

    ok = True
    if not new_access:
        print("   FAIL: cache has no access token after the API call")
        ok = False
    elif new_access == old_access:
        print("   FAIL: access token did not change, so no refresh happened")
        ok = False
    else:
        print(f"   refreshed; API call as {name} succeeded")
    if mode != 0o600:
        print(f"   FAIL: token cache mode is {oct(mode)}, expected 0o600")
        ok = False
    else:
        print(f"   token cache mode 0600 at {config.TOKEN_CACHE_PATH}")

    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (config.ConfigError, auth.NotSignedInError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(2)
