# Tunescoop

A macOS menu bar tool that listens through the microphone for a period you
choose, identifies the songs it hears, and adds each one to a Spotify playlist.

It has two parts:

- `engine/`: Python. Records audio, identifies songs, finds them on Spotify,
  and adds them to a playlist. Works on its own from the command line.
- `app/`: SwiftUI menu bar app (macOS 14+). Starts the engine as a subprocess
  and shows what it finds. (Not built yet.)

Status: milestone M4. The engine works from the command line: it listens for
a set time and adds the songs it hears to a playlist. The menu bar app is not
built yet.

## Requirements

- macOS 14 or later
- Python 3.10 or later
- A Spotify account, and a Spotify app you create in the Spotify developer
  dashboard (see below)

## 1. Create a Spotify app

1. Go to <https://developer.spotify.com/dashboard> and create an app.
2. Under Redirect URIs, add exactly `http://127.0.0.1:8888/callback`.
   Spotify does not accept `localhost` here; use `127.0.0.1`.
3. Under APIs used, select Web API.
4. Copy the Client ID. Tunescoop uses the PKCE flow, so it does not need the
   client secret.

Spotify Development Mode limits:

- The owner of the Spotify app must have an active Spotify Premium
  subscription. If Premium lapses, the app stops working until it is renewed.
- At most five Spotify users can sign in to the app. Add each one under
  User Management in the dashboard.

## 2. Configure

From the repo root:

```sh
cp .env.example .env
```

Edit `.env` and set `SPOTIFY_CLIENT_ID`. Keep `SPOTIFY_REDIRECT_URI` the same
as the redirect URI in the dashboard. `.env` is ignored by git.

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

`auth` opens your browser to the Spotify consent page. After you approve,
Spotify redirects to `http://127.0.0.1:8888/callback`, where the engine is
listening for one request. Port 8888 must be free while you sign in.

`playlists` prints one line per playlist: ID, track count, name, and whether
you own it or it is collaborative. Add `--modifiable` to show only playlists
Tunescoop can add songs to. The track count shows `?` if Spotify leaves it
out of the response.

To sign out, run `.venv/bin/python -m tunescoop auth --sign-out`. This
deletes the cached token.

### Where the token is stored

`~/Library/Application Support/Tunescoop/spotify_token.json`, readable only
by your user (mode 0600). It holds the access token and the refresh token.
Nothing is stored inside the repo.

## 5. Test the microphone

```sh
.venv/bin/python scripts/m1_record_clip.py --play
```

This records 10 seconds from the default input device, saves it to
`~/Library/Application Support/Tunescoop/m1_clip.wav`, and plays it back.
Use `--seconds` and `--out` to change the length and location.

The engine records mono 16-bit audio at the device's own rate if that is
44.1 or 48 kHz, otherwise at whichever of the two the device accepts.

### Microphone permission

macOS asks for microphone access the first time. When you run the engine
from the command line, the permission belongs to your terminal or editor
(Terminal, iTerm, VS Code), not to Python. If access is denied, the engine
stops with this fix: allow microphone access in System Settings, Privacy &
Security, Microphone, for that app.

## 6. Identify a song

Play a song near the Mac, then:

```sh
.venv/bin/python scripts/m2_recognize_once.py
```

It records 10 seconds and prints the title, artist, ISRC, and cover art URL,
or `no match`. `--songs 3` repeats three times and waits for Enter between
songs. `--file clip.wav` identifies a saved file instead of recording. `-v`
logs Shazam's match details to stderr.

## 7. Match a song on Spotify and add it

Create a playlist you own for testing, find its ID with
`python -m tunescoop playlists --modifiable`, then:

```sh
.venv/bin/python scripts/m3_add_one_track.py --playlist <id>
```

It checks that a made-up title finds nothing, matches a known track, adds it,
and adds it again to confirm the duplicate is skipped. `--from-mic`
identifies whatever is playing first. `--dry-run` matches without adding.

How matching works: search Spotify by ISRC first, then by title and artist,
then by plain text. A result is used only if its title and artist roughly
match what Shazam heard, and it is not a different version (instrumental,
remix, live, and so on) unless Shazam's title says so. If the ISRC is the
same, either the title or the artist matching is enough. A song is skipped if
the playlist already has the same Spotify track or the same ISRC.

## 8. Run a listening session

```sh
.venv/bin/python -m tunescoop run --minutes 30 --playlist <id>
```

The engine listens through the microphone, identifies songs, and adds each
new one to the playlist. It stops when the time is up, or after the current
clip when you press Ctrl-C (press it twice to quit at once).

Each line shows what happened: `added`, `skipped` (already in the playlist,
already added this session, or not found on Spotify), `no match` (Shazam did
not recognize the audio), or `error`. Hearing the same song again within 3
minutes is not reported, because a song is recognized again on every clip
while it plays.

Options: `--clip-seconds` (default 10), `--interval-seconds` (time between
clip starts, default 20), `--dedupe-window` (default 180).

Why 20 seconds: Shazam accepted about 3 recognitions per minute when this
was measured. Shorter intervals get many requests refused, which the engine
reports as `rate_limited` errors and answers by waiting longer.

After a recognition or Spotify error the engine waits longer before the next
clip, doubling up to 60 seconds, and keeps going. It stops on errors it
cannot recover from: microphone access denied, Spotify sign-in expired, or
the playlist no longer exists or cannot be changed.

### Session logs

Each session writes one CSV and one JSONL file to
`~/Library/Application Support/Tunescoop/logs/`. Every clip is one row with
its outcome: `added`, `skipped_duplicate`, `skipped_no_spotify_match`,
`no_match`, `repeat`, or `error`. The JSONL file also records the session
settings at the start and the totals at the end.

## Development

From `engine/`:

```sh
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pytest
```

`engine/scripts/` holds smoke tests that call real services and run by hand,
one per milestone:

- `m0_spotify_auth.py`: signs in, lists playlists, then removes the cached
  access token and checks that the refresh token gets a new one.
- `m1_record_clip.py`: records a clip from the microphone and saves it as
  WAV.
- `m2_recognize_once.py`: records a clip and identifies the song.
- `m3_add_one_track.py`: matches a track on Spotify and adds it to a
  playlist.

## Known limits

- Song recognition uses ShazamIO, an unofficial client for Shazam's API. It
  can break or be rate limited without notice. Measured in December 2026,
  Shazam allowed about 3 recognitions per minute.
- Spotify Development Mode needs a Premium owner and allows five users (see
  above).
- When Shazam gives no ISRC and writes the artist in a different script than
  Spotify does (for example 田馥甄 and Hebe Tien), the song is reported as
  having no Spotify match instead of being added.

## Privacy

Everything runs on your Mac. The engine makes network calls only to Shazam
(for recognition) and the Spotify Web API. There is no analytics.
