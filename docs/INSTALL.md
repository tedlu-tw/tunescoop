# Try Tunescoop

Tunescoop sits in the menu bar, listens through your Mac's microphone or to what your Mac is playing, recognizes the songs, and adds each one to a Spotify playlist you choose. It can also just list the songs, without Spotify.

You need a Mac with macOS 14 (Sonoma) or later, Apple silicon or Intel. To add songs to Spotify you also need Spotify Premium (step 3).

## 1. Install

1. Download **Tunescoop.dmg** from the [latest release](https://github.com/tedlu-tw/tunescoop/releases/latest) and double-click it.
2. In the window that opens, drag **Tunescoop** onto **Applications**.
3. Close the window and eject **Tunescoop** from the Finder sidebar.

## 2. Open it the first time

Tunescoop is not signed by an Apple developer account, so macOS asks you to approve it once.

1. Double-click Tunescoop in Applications. macOS says it could not verify Tunescoop. Click **Done**.
2. Open **System Settings**, then **Privacy & Security**. Scroll down to the message about Tunescoop and click **Open Anyway**, then confirm with your password or Touch ID.

A waveform icon appears in the menu bar. Tunescoop has no Dock icon or window; click the menu bar icon to use it. While Tunescoop is listening, the waveform is inside a filled circle.

To try it before setting up Spotify, click **Listen without Spotify** and skip to step 4.

## 3. Connect Spotify

Tunescoop connects to Spotify through an app you create in Spotify's developer dashboard. This takes a few minutes, once. The Spotify account you create it with needs Spotify Premium.

1. Go to <https://developer.spotify.com/dashboard>, log in with your Spotify account, and click **Create app**.
2. Fill in any name and description, for example "Tunescoop".
3. Under **Redirect URIs**, add exactly `http://127.0.0.1:8888/callback` (Tunescoop has a Copy button for it) and click **Add**.
4. Under the APIs you plan to use, select **Web API**. Agree to the terms and click **Save**.
5. Copy the app's **Client ID**.
6. In Tunescoop, paste it into the Client ID field and click **Save and Sign In**. Your browser opens Spotify's page: log in if asked, and click **Agree**. When the page says you are signed in, close the tab.

Signing in lets Tunescoop read your playlists and add songs to them. It cannot play music, see your listening history, or change your account. You can sign out from the gear menu, and remove its access on your Spotify account page under Manage apps.

## 4. Listen

1. Choose how long to listen (or **No limit**) and, with Spotify, the playlist to add to. Only playlists you own or collaborate on are listed.
2. Choose what to listen to: **Microphone** for music playing around you, or **Mac Audio** for music your Mac is playing, such as in a browser or a video. Mac Audio needs macOS 14.2 or later.
3. Click the round button. The first time, macOS asks whether Tunescoop may use the microphone, or record your Mac's audio: click **Allow**.
4. Songs show up in the list as they are recognized. Click the button again to stop.

Tunescoop takes a 10-second sample every 20 seconds (Shazam allows only a few recognitions a minute), so a song can take up to about half a minute to appear. Each song is added once per session, and never twice to the same playlist.

Without Spotify, each song has a button that searches for it in Spotify, and **Copy** copies the list as text. To add the songs to a playlist afterwards, click **Sign In**, choose the playlist, and click **Add to Playlist** above the list. Each song then shows a checkmark, or why it was not added. The list stays after you quit Tunescoop and is shown as **Found last time** when you open it again. It is replaced when you start a new session; to remove it sooner, choose **Clear Found Songs** in the gear menu.

To have Tunescoop start when you log in, turn on **Open at Login** in the gear menu. You can turn it off there or in System Settings, General, Login Items.

## Updates

When a new version is out, Tunescoop shows "Tunescoop X is available" in its menu. Click **Download**, open the new disk image, and drag Tunescoop onto Applications again, choosing **Replace**. Your settings and Spotify sign-in are kept. You may need to approve it with **Open Anyway** again, and macOS may ask again for microphone or audio recording access. To check yourself, use **Check for Updates…** in the gear menu.

## If something goes wrong

- **Tunescoop asks you to allow microphone access**: click **Open System Settings** in its notice (or go to Privacy & Security, Microphone) and turn on Tunescoop.
- **"No sound from the Mac"** while listening to Mac Audio: play something, or click **Open System Settings** in the notice and turn on Tunescoop under Screen & System Audio Recording.
- **Spotify shows an error page about the client or the redirect URI**: check that the Client ID was copied whole and that the redirect URI in your Spotify app is exactly `http://127.0.0.1:8888/callback`. Use **Change Spotify app** in Tunescoop to enter the ID again.
- **"Shazam is limiting requests"**: Tunescoop waits and tries again by itself.

## Privacy

Everything runs on your Mac. Audio samples go only to Shazam for recognition and are not saved, and Tunescoop talks only to Shazam, Spotify, Apple (to look up a song's length when its name is spelled differently on Spotify; only the song's Apple Music ID is sent), and GitHub (once a day, to see whether a new version is out; you can turn this off in the gear menu). There is no analytics. Your Spotify sign-in, and the songs found without Spotify, are stored in `~/Library/Application Support/Tunescoop/`, readable only by your Mac user.

To remove Tunescoop, quit it from the gear menu, delete it from Applications, and delete the folder above.
