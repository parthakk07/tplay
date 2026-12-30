# tplay

Terminal music player. Search for a song, or paste a YouTube or Spotify playlist, and it plays in the terminal. Audio streams from YouTube. Nothing is saved to disk.

A Spotify playlist plays those songs from YouTube (up to 50). A YouTube playlist plays up to 100 songs.

## Install

One command installs what is missing and opens the player. Run the same command again to update tplay when pipx manages the `tplay` command. Settings in `~/.config/tplay` stay as they are.

If `tplay` is already on your PATH and pipx does not manage that copy, the installer leaves it alone and prints what it found.

If mpv is missing, tplay still opens. The screen shows the command that installs it, and nothing crashes. Audio starts after mpv is installed.

### Linux and macOS

The first time, it may ask for your password. On a Mac, [Homebrew](https://brew.sh) has to be installed first.

```bash
curl -fsSL https://raw.githubusercontent.com/parthakk07/tplay/main/install | bash
```

### Windows

Open PowerShell and run:

```powershell
irm https://raw.githubusercontent.com/parthakk07/tplay/main/install.ps1 | iex
```

The first time, Windows may ask you to approve the installers.

After that, start it from any terminal with:

```bash
tplay
```

Quit with `ctrl+c`.

## Use

Type a song or artist and press **Ctrl+Enter** or click **Quick play** to play
the first match as a single-track queue. If your terminal sends Enter for
both keys, use the clickable control. Regular Enter still lists matches.
Pasted links keep their normal queue behavior.

Live search sends ordinary search text to YouTube after you pause typing
for 350 ms, starting at three characters. You can keep typing while results
appear. Links wait for Enter. To search only on submission, launch with
`TPLAY_LIVE_SEARCH=0 tplay`.

tplay prepares stream URLs for the first two matches, songs you hover over
or highlight, and the next two queued tracks. It keeps up to 24 URLs in
memory for up to 15 minutes. Audio only streams when you play a track.
Opening a new song still depends on YouTube and your connection.

| Key | Action |
| --- | --- |
| `/` | focus search |
| enter | search or play the highlighted song |
| ctrl+enter | quick play the first match |
| down | move from search to the list |
| paste a link | queue a YouTube or Spotify playlist or video |
| `a` | add the highlighted song to the queue |
| space | play or pause |
| `n` / `p` | next / previous |
| `s` | shuffle |
| `r` | repeat the queue, then the current song |
| left / right | seek 10 seconds |
| shift+arrows | seek 30 seconds |
| `+` / `-` | volume |
| `m` | mute |
| `1` / `2` / `3` | search / queue / now playing |
| `j` / `k` | move through the list |
| `?` | shortcuts |
| ctrl+c | quit |

Click a row to play it. Click the progress bar to seek. Scroll or click the volume bar to change volume. Shuffle is the `⇄` button. Repeat is `↻`. Both turn green while they are on. Press repeat again and the button shows `1`, which replays the current song.

## Run without installing the command

From the project folder, `./play` creates a local virtualenv on the first run and opens the player. That does not add the `tplay` command.
