# Automation scripts

These are the command-line pieces that feed the panel and the library. They are
not required to run the panel; they document how albums, lyrics, playlists and
card refreshes are handled from a terminal.

Nothing here contains credentials. The scripts talk to the NAS through your
existing SSH alias, and the card path is never assumed.

## Configuration

| variable | default | used by |
|---|---|---|
| `MUSIC_EXPORT_NAS_HOST` | `nas-root` | all SSH calls |
| `MUSIC_EXPORT_CARD` | — (required for card writes) | `sync_card.py`, `build_playlist.py` |
| `MUSIC_EXPORT_PANEL` | `http://127.0.0.1:8777` | scripts that call the panel API |
| `SSH_AUTH_SOCK` | — | `sw_fetch.py`; start `ssh-agent` or 1Password first |

`lyrics_io.py` runs inside the beets container and expects the music at
`/music`; copy it to `/config/lyrics_io.py`. `split_cue_album.py` accepts the
library root in its remote script as `/volume1/music`; adjust that one constant
if your NAS mount differs.

## Release search and download

```sh
# Nicotine/Soulseek, FLAC, best bit depth then sample rate
python3 sw_fetch.py --artist "Tame Impala" --albums albums.json

# inspect candidates without queueing
python3 sw_fetch.py --artist "Tame Impala" --albums albums.json --dry

# verify album tags after the files arrive in _Incoming
python3 sw_fetch.py --artist "Tame Impala" --albums albums.json --verify
```

For playlist singles and compilations whose folder has no year, or has one
file, `playlist_album_fetch.py plan.json` uses a looser artist+title match and
allows 1–60 files. It still refuses lossy files and ranks by quality.

`albums.json` is a list of `{"album": "...", "year": 2010}`. The picker refuses
lossy files, rejects live/remix/compilation folders and tries a few users when a
transfer is refused. Quality order is bit depth first, then sample rate.

`watch_downloads.py --artist "Tame Impala" --artist "Radiohead"` prints the
status of those transfers and exits when none of them is queued or transferring.

BitTorrent is the fallback for releases Nicotine cannot deliver; use the
`qbittorrent` MCP (`qbit_search`, then `qbit_add` into `music-incoming`). Do not
add music to `music-library` directly.

## Card and playlists

```sh
MUSIC_EXPORT_CARD=/Volumes/YourCard python3 sync_card.py --dry
MUSIC_EXPORT_CARD=/Volumes/YourCard MUSIC_EXPORT_PLAN=plan.json \
  MUSIC_EXPORT_PLAYLIST="Mix" python3 build_playlist.py
```

`sync_card.py` deletes paths the library no longer has, refreshes albums whose
content differs (one job for all of them, so the player's cover cache is rebuilt
once), exports missing albums and reports failed jobs with a non-zero exit.

`build_playlist.py` resolves a Yandex-style plan through the panel's manifest.
A cue track carries `#GNARLYR-START` / `#GNARLYR-END`; the ECHO firmware reads
the start directive itself.

## Lyrics

```sh
python3 fetch_lyrics.py --limit 20 --dry
python3 fetch_lyrics.py
python3 fetch_lyrics_pass2.py --limit 50 --dry
```

The first pass asks LRCLIB with a strict title/artist/duration match and falls
back to lyrics.ovh; the second pass searches by album and free text and accepts
only a close title with a matching duration. A track is marked `found` only
after the tag write reports the whole batch. State lives in
`analysis/lyrics-state.json`.

## Cue images and Yandex

Use `yandex_watch.py sync <playlist-id>` with a logged-in Chrome reachable over
CDP (`cdp.py`, port 9222) to snapshot a playlist, including the tracks Yandex
marks unavailable. `split_cue_album.py --album "<relative path>"` turns a
single-image cue rip into numbered FLAC tracks and moves the original and cue
into `_Incoming/unsplit-cue`.
