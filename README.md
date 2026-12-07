# Tunescoop

A macOS menu bar tool that listens through the microphone, or to what the Mac itself is playing, for a period you choose, identifies the songs it hears, and adds each one to a Spotify playlist.

It has two parts:

- `engine/`: Python. Records audio, identifies songs, finds them on Spotify, and adds them to a playlist. Works on its own from the command line.
- `app/`: SwiftUI menu bar app (macOS 14+). Starts the engine as a subprocess and shows what it finds. It has no recognition or Spotify code of its own.

To try the packaged app, see [docs/INSTALL.md](docs/INSTALL.md).

## Requirements

- macOS 14 or later
- Python 3.10 or later
- A Spotify account, and a Spotify app you create in the Spotify developer dashboard (see below)

## 1. Create a Spotify app

1. Go to <https://developer.spotify.com/dashboard> and create an app.
2. Under Redirect URIs, add exactly `http://127.0.0.1:8888/callback`. Spotify does not accept `localhost` here; use `127.0.0.1`.
3. Under APIs used, select Web API.
4. Copy the Client ID. Tunescoop uses the PKCE flow, so it does not need the client secret.

Spotify Development Mode limits:

- The owner of the Spotify app must have an active Spotify Premium subscription. If Premium lapses, the app stops working until it is renewed.
- At most five Spotify users can sign in to the app. Add each one under User Management in the dashboard.

## 2. Configure

From the repo root:

```sh
cp .env.example .env
```

Edit `.env` and set `SPOTIFY_CLIENT_ID`. Keep `SPOTIFY_REDIRECT_URI` the same as the redirect URI in the dashboard. `.env` is ignored by git.

## 3. Set up the engine

```sh
cd engine
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

## 4. Sign in and list playlists

```sh
.venv/bin/python -m tunescoop auth
.venv/bin/python -m tunescoop playlists
```

`auth` opens your browser to the Spotify consent page. After you approve, Spotify redirects to `http://127.0.0.1:8888/callback`, where the engine is listening for one request. Port 8888 must be free while you sign in.

`playlists` prints one line per playlist: ID, track count, name, and whether you own it or it is collaborative. Add `--modifiable` to show only playlists Tunescoop can add songs to. The track count shows `?` if Spotify leaves it out of the response.

To sign out, run `.venv/bin/python -m tunescoop auth --sign-out`. This deletes the cached token.

### Your Spotify app in the menu bar app

Everyone who uses Tunescoop signs in through a Spotify app of their own (steps 1 to 4 in section 1, which need Spotify Premium). The packaged app has no client ID built in: on first launch the sign-in card shows those steps and a field for the Client ID; "Save and Sign In" stores it and opens Spotify's sign-in page. "Change Spotify app" under the sign-in button, or "Change Spotify App…" in the gear menu when signed in, enters a different one. The app keeps the ID in its preferences and passes it to the engine. A development run with no ID entered uses the one in `.env`.

Each cached token records the client ID it was granted to. After switching apps, the old token is ignored and you sign in again.

### Where the token is stored

`~/Library/Application Support/Tunescoop/spotify_token.json`, readable only by your user (mode 0600). It holds the access token and the refresh token. Nothing is stored inside the repo.

## 5. Test the microphone

```sh
.venv/bin/python scripts/m1_record_clip.py --play
```

This records 10 seconds from the default input device, saves it to `~/Library/Application Support/Tunescoop/m1_clip.wav`, and plays it back. Use `--seconds` and `--out` to change the length and location.

The engine records mono 16-bit audio at the device's own rate if that is 44.1 or 48 kHz, otherwise at whichever of the two the device accepts.

### Microphone permission

macOS asks for microphone access the first time. When you run the engine from the command line, the permission belongs to your terminal or editor (Terminal, iTerm, VS Code), not to Python. If access is denied, the engine stops with this fix: allow microphone access in System Settings, Privacy & Security, Microphone, for that app.

## 6. Identify a song

Play a song near the Mac, then:

```sh
.venv/bin/python scripts/m2_recognize_once.py
```

It records 10 seconds and prints the title, artist, ISRC, and cover art URL, or `no match`. `--songs 3` repeats three times and waits for Enter between songs. `--file clip.wav` identifies a saved file instead of recording. `-v` logs Shazam's match details to stderr.

## 7. Match a song on Spotify and add it

Create a playlist you own for testing, find its ID with `python -m tunescoop playlists --modifiable`, then:

```sh
.venv/bin/python scripts/m3_add_one_track.py --playlist <id>
```

It checks that a made-up title finds nothing, matches a known track, adds it, and adds it again to confirm the duplicate is skipped. `--from-mic` identifies whatever is playing first. `--dry-run` matches without adding.

How matching works: search Spotify by ISRC first, then by title and artist, then by plain text. A result is used only if its title and artist roughly match what Shazam heard, and it is not a different version (instrumental, remix, live, and so on) unless Shazam's title says so. If the ISRC is the same, either the title or the artist matching is enough. A song is skipped if the playlist already has the same Spotify track or the same ISRC.

When nothing matches, names written in another script get a second chance: Shazam may say 田馥甄 where Spotify says Hebe Tien, or "A Little Happiness" where Spotify says 小幸運. Shazam gives the song's Apple Music track ID, and Apple's public lookup service (`itunes.apple.com/lookup`) returns the song's length and its names as the US, Japanese and Korean stores spell them. A Spotify track is then accepted if its length is within 3 seconds of Apple's and either its title matches and it came from Spotify's own artist-filtered search (so Spotify links the two artist names), or it matches the title and artist as one of Apple's stores spells them. Different versions (live, remix, and so on) are still rejected. The same recording differs by milliseconds between the services; releases of one song (single, album, remaster) by up to a few seconds.

## 8. Run a listening session

```sh
.venv/bin/python -m tunescoop run --minutes 30 --playlist <id>
```

The engine listens through the microphone, identifies songs, and adds each new one to the playlist. It stops when the time is up, or after the current clip when you press Ctrl-C (press it twice to quit at once). Leave out `--minutes` to listen with no time limit, until you press Ctrl-C.

Each line shows what happened: `added`, `skipped` (already in the playlist, already added this session, or not found on Spotify), `no match` (Shazam did not recognize the audio), or `error`. Hearing the same song again within 3 minutes is not reported, because a song is recognized again on every clip while it plays.

Leave out `--playlist` to only list the songs: nothing is sent to Spotify and no sign-in is needed. Each new song is printed as `found`.

Options: `--source` (`mic`, the default, or `system`; see below), `--clip-seconds` (default 10), `--interval-seconds` (time between clip starts, default 20), `--dedupe-window` (default 180).

### The Mac's own audio

`--source system` identifies what the Mac is playing (a browser, a video, a music app) instead of what the microphone hears. It needs macOS 14.2 or later. The recording is done by `TunescoopSystemAudio`, a small Swift program in `app/Sources/TunescoopSystemAudio`: it taps the output of every app with Core Audio, without muting it, and writes mono 16-bit samples to the engine. Build it with `swift build` in `app/`; the engine finds the debug build there, or the path in `TUNESCOOP_SYSTEM_AUDIO_HELPER`.

macOS asks once whether the app may record the Mac's audio, and lists it under System Settings, Privacy & Security, Screen & System Audio Recording. From the command line the permission belongs to your terminal or editor. When nothing is playing, or access is not allowed, the audio is exact silence: such a clip is reported as `silence` and not sent to Shazam.

The recording keeps going when you switch the Mac's output, for example from the speakers to headphones, or when a device's sample rate changes: the tap receives the mix of every app in its own fixed format. This was tested by making a new output device the default, removing it while it was in use, and changing the speakers from 48 kHz to 44.1 kHz during a recording, on macOS 26.4. If the tap's format ever does change, the helper exits with status 6 and the engine starts it again, reading the new sample rate from its header.

Why 20 seconds: Shazam accepted about 3 recognitions per minute when this was measured. Shorter intervals get many requests refused, which the engine reports as `rate_limited` errors and answers by waiting longer.

After a recognition or Spotify error the engine waits longer before the next clip, doubling up to 60 seconds, and keeps going. It stops on errors it cannot recover from: microphone access denied, Spotify sign-in expired, or the playlist no longer exists or cannot be changed.

### Session logs

Each session writes one CSV and one JSONL file to `~/Library/Application Support/Tunescoop/logs/`. Every clip is one row with its outcome: `added`, `found` (list only), `skipped_duplicate`, `skipped_no_spotify_match`, `no_match`, `silence` (Mac audio only), `repeat`, or `error`. The JSONL file also records the session settings at the start and the totals at the end.

## 9. Run the menu bar app

Set up the engine first (steps 1 to 4). Then, with Xcode or the Command Line Tools installed:

```sh
cd app
swift build
.build/debug/Tunescoop
```

A waveform icon appears in the menu bar; there is no Dock icon or main window. While a session runs, the waveform is shown inside a filled circle, next to the number of songs so far. Click it to choose a length and a playlist and start listening. The "No limit" chip listens until you press stop; the clock then counts up the time spent listening instead of down.

To use Tunescoop without Spotify, click "Listen without Spotify" on the sign-in card. Songs are then only listed in the popover. The button next to each one opens a Spotify search for its title and artist (in the Spotify app if it is installed, otherwise on open.spotify.com): Shazam gives a Spotify search link, not the track itself. "Copy" copies the session's songs as text, one "Title – Artist" per line. To put the songs in a playlist afterwards, sign in, choose the playlist, and click "Add to Playlist" above the list: each song goes through the same matching as during a session, and its row then shows a checkmark, "Already in playlist", "Not on Spotify", or "Not added" (an error; clicking the button again retries those). The list is kept after the app quits, in `~/Library/Application Support/Tunescoop/found-songs.json` (readable only by you), and shows as "Found last time" when Tunescoop opens again. It is replaced when the next session starts, and removed by "Clear Found Songs" in the gear menu or when a session adds songs to Spotify directly. The session log keeps every song found. Quit from the gear menu. Quitting also stops the engine.

### Open at login

In a packaged app, "Open at Login" in the gear menu makes Tunescoop a login item through `SMAppService.mainApp` (macOS 13+). macOS lists it under System Settings, General, Login Items, where it can also be turned off; the menu reads the current setting each time the popover opens. If macOS wants the login item approved, the popover says so and opens that page. Development runs are not app bundles and do not show the option.

### Updates

A packaged app checks GitHub for a newer release: at launch, and then every hour it looks whether a day has passed since the last successful check, so a Mac that was asleep or offline catches up. When the latest release is newer than the app, the popover shows "Tunescoop X is available" with a Download button that opens the release page. Dismissing the notice keeps that version from being offered again. The gear menu has "Check for Updates…", a switch for the automatic check, and the app's version. Development runs have no version to compare and do not check. The request is a plain call to `https://api.github.com/repos/<owner>/<repo>/releases/latest`; it sends nothing about you beyond what any web request does (your IP address and a "Tunescoop/<version>" user agent).

The app looks for the engine's Python in this order:

1. `TUNESCOOP_PYTHON` (and optionally `TUNESCOOP_ENGINE_DIR`) in the environment.
2. The `pythonPath` and `engineDirectory` user defaults: `defaults write Tunescoop pythonPath /path/to/engine/.venv/bin/python`.
3. The first `engine/.venv/bin/python` found in a folder above the app's executable or the current directory. Running from `app/` finds this repo's engine.

If the engine exits unexpectedly, the app restarts it (after 1 second, doubling up to 30 seconds) and shows a notice. If the app quits or crashes, the engine notices its input closing and exits.

Microphone permission belongs to the app that launched Tunescoop (your terminal or editor) until Tunescoop is packaged as a `.app`.

### Engine protocol

`python -m tunescoop serve` reads one JSON command per line on stdin and writes one JSON event per line on stdout. Logs go to stderr only.

Commands: `auth_status`, `sign_in`, `cancel_sign_in`, `sign_out`, `list_playlists`, `start` (`duration_seconds`, `playlist_id`, `source`: `"mic"` or `"system"`), `add_tracks` (`playlist_id`, `tracks`: up to 500 objects with `title`, `artist`, `shazam_key`, and optionally `isrc` and `apple_music_id`, as `found` events give them), `stop`. `duration_seconds` is a positive integer, or `null` for no time limit; it must be present. `playlist_id` is a playlist ID, or `null` to list songs without Spotify (no sign-in needed); it must be present too. With no limit, `state` events carry `remaining_seconds: null` while listening.

Events: `auth`, `playlists`, `state`, `scoop`, `found` (list only; also carries `isrc`, `shazam_key` and `apple_music_id`), `skipped`, `no_match`, `silence` (a silent clip of the Mac's audio), `add_result` (one per song from `add_tracks`: `outcome` is `added`, `duplicate`, `no_spotify_match` or `error`), `add_done` (with `added`, `skipped` and `failed` counts), `error`, `summary` (with `found` counting listed songs). Field names are in `engine/src/tunescoop/ipc/protocol.py`; the app's `Models.swift` mirrors them. `playlists` lists only playlists you own or collaborate on.

To try it by hand:

```sh
cd engine
printf '%s\n' '{"type":"auth_status"}' '{"type":"list_playlists"}' | .venv/bin/python -m tunescoop serve
```

## 10. Build Tunescoop.app

```sh
packaging/build_app.sh
```

This produces `dist/Tunescoop.app`: one app for Apple silicon and Intel Macs (macOS 14 or later) that needs no Python, venv, or `.env` on the Mac it runs on. The script:

1. Downloads Python 3.13 for both architectures (python-build-standalone, pinned and checked against SHA-256 sums) into `packaging/.cache/`.
2. Installs the engine and its dependencies into each, from prebuilt wheels only, and precompiles them. It runs the Intel Python under Rosetta, so building on an Apple silicon Mac needs Rosetta installed.
3. Builds the Swift app for both architectures and merges them.
4. Draws the app icon with `packaging/icon/draw_icon.swift` and turns it into `AppIcon.icns`. The icon is drawn in code, so no image files are kept in the repo; edit the script to change it.
5. Assembles the bundle with an Info.plist that holds the bundle ID (`tw.tedlu.tunescoop`, or `TUNESCOOP_BUNDLE_ID`), the microphone usage text, the Spotify redirect URI (`SPOTIFY_REDIRECT_URI`, default `http://127.0.0.1:8888/callback`), and the GitHub repository checked for updates (`TUNESCOOP_UPDATE_REPO`, default `tedlu-tw/tunescoop`; set it empty to leave the check out).

The app holds no Spotify client ID, and the script does not read `.env`. Each person, you included, enters the Client ID of their own Spotify app in the app. The packaged app also ignores any client ID or `.env` file in the environment it is started from.

The app runs its engine with `python -I -B`, so it ignores any Python setup on the Mac and never writes into its own bundle. In the packaged app, Tunescoop asks for microphone access itself, so the macOS prompt names Tunescoop. `TunescoopSystemAudio` sits next to the app's executable in `Contents/MacOS`, and the app passes its path to the engine; the Info.plist carries the text macOS shows when asking to record the Mac's audio. PyObjC is left out of the bundled engine: the app handles the permission, and PyObjC 13.1's Intel CoreMedia module cannot load.

The app is about 230 MB; the disk image is about 80 MB.

### Signing

The script signs from the inside out with the hardened runtime: every library and extension module, then each engine's Python, then `TunescoopSystemAudio`, then the app. Entitlements are in `packaging/entitlements/`:

- The app, the Python and `TunescoopSystemAudio` get `com.apple.security.device.audio-input`, which the hardened runtime requires for the microphone.
- The Python also gets `com.apple.security.cs.disable-library-validation`. Ad-hoc signatures have no Team ID, and without this entitlement the hardened runtime refuses to load the engine's modules ("different Team IDs").

Signing is ad-hoc (`-`) by default. Gatekeeper rejects ad-hoc apps that were downloaded, so each tester approves Tunescoop once: open it, click Done, then System Settings, Privacy & Security, Open Anyway. To sign with a certificate instead, set `TUNESCOOP_SIGN_IDENTITY` (the script then adds a secure timestamp); notarization is not scripted.

The script also writes `dist/Tunescoop.dmg` and its SHA-256. The disk image opens to a window with Tunescoop on the left and a link to Applications on the right, to drag it across. It is made with [dmgbuild](https://github.com/dmgbuild/dmgbuild), which writes the window layout without scripting Finder; the script installs it into `packaging/.cache` from `packaging/dmg-requirements.txt` (pinned with hashes), and the layout is in `packaging/dmg_settings.py`. The window has no background image, because Finder draws icon labels white in Dark Mode and they would not show on a light image. Before finishing, the script mounts the image and checks the app's signature, both in the image and in a copy taken out of it.

## 11. Publish a release

Releases are on GitHub, with `Tunescoop.dmg` attached and [docs/INSTALL.md](docs/INSTALL.md) as the release notes. The version is `version` in `engine/pyproject.toml`; set it, commit, and push before building.

```sh
packaging/build_app.sh
v=$(grep -m1 '^version' engine/pyproject.toml | cut -d'"' -f2)
git tag -a "v$v" -m "Tunescoop $v"
git push origin "v$v"
gh release create "v$v" dist/Tunescoop.dmg dist/Tunescoop.dmg.sha256 \
    --title "Tunescoop $v" --notes-file docs/INSTALL.md --verify-tag
```

Release notes show every line break, so keep each paragraph of `docs/INSTALL.md` on one line.

Build from the commit you tag, so the app matches the release.

## Development

From `engine/`:

```sh
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pytest
```

From `app/`: `swift build`.

`engine/scripts/` holds smoke tests that call real services and run by hand, one per milestone:

- `m0_spotify_auth.py`: signs in, lists playlists, then removes the cached access token and checks that the refresh token gets a new one.
- `m1_record_clip.py`: records a clip from the microphone and saves it as WAV.
- `m2_recognize_once.py`: records a clip and identifies the song.
- `m3_add_one_track.py`: matches a track on Spotify and adds it to a playlist.

## Known limits

- Song recognition uses ShazamIO, an unofficial client for Shazam's API. It can break or be rate limited without notice. Measured in December 2026, Shazam allowed about 3 recognitions per minute.
- Spotify Development Mode needs a Premium owner and allows five users (see above).
- Recording the Mac's audio needs macOS 14.2 or later; on older versions the app shows only the microphone.
- Names in another script are matched with Apple's lookup (see section 7). A song Apple has no record of, or that none of the US, Japanese and Korean stores sells, is still reported as having no Spotify match when its names differ from Spotify's.

## Privacy

Everything runs on your Mac. Audio is kept in memory only, whether from the microphone or the Mac. The songs found without Spotify are saved on the Mac (see section 9) until the next session or until you clear them. The engine makes network calls only to Shazam (for recognition), the Spotify Web API, and, when a song's names differ from Spotify's, Apple's lookup service (it sends only the Apple Music track ID). The app also asks GitHub once a day whether a newer release exists; you can turn that off in the gear menu. There is no analytics.

## License

Copyright (C) 2026 Hao-Tian Ted Lu

Tunescoop is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License, version 3, as published by the Free Software Foundation. It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See [LICENSE](LICENSE) for the full text.

The packaged app includes Python and third-party packages under their own licenses (MIT, BSD, Apache 2.0, MPL 2.0 and PSF), all compatible with the GPL version 3. Their license files are inside the app, next to each package.
