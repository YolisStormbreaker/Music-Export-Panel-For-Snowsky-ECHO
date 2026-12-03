# Music Export Panel for Snowsky ECHO

A local web panel on a Mac that shows the music library kept on a Synology NAS
and copies the albums you pick onto the microSD card of a Snowsky ECHO player.
No cloud, no account, no sync client: the Mac reads a manifest over SSH, the
audio travels over the same SSH connection, and the card is finished in place so
the player sees a sorted FAT directory, real covers and a ready library.

![The library, filtered to one artist](docs/screenshots/01-library.png)

The interface is in Russian; the code, the commit history and this document are
in English. Everything runs on `127.0.0.1` — the panel is meant for one person
at one machine, not for a network of users.

## What it does

- **Library browser** — every folder that holds audio, with artist, album, year,
  formats, bit depth, track count and size. Search across artist/album/franchise,
  filters for lossless/lossy, category, year range, "has cover" and "duplicates
  only", grouping by artist, year, genre or soundtrack franchise, list and card
  views.
- **Resizable columns** — drag the right edge of a header, double-click to reset.
  The widths are remembered per browser (`localStorage`), and the header labels
  stay exactly above their values while you drag.
- **Export as a job** — the selection is copied with a `tar` stream over SSH into
  `/Volumes/<card>`, then permissions are normalised, each album gets its FAT
  directory order fixed, macOS leftovers (`._*`, `.DS_Store`, `.Spotlight-V100`)
  are removed, and the player's own library is rebuilt. Stages, ETA, pause,
  cancel and a full log; a cancelled export removes the half-written album.
- **What is already on the card** — the panel scans the card itself, compares it
  with the library album by album (`same` / `differs` / `card-only`), and can
  re-copy a selection from the NAS or delete it from the card. The scan goes as
  deep as the library goes and normalises Unicode, because macOS writes
  decomposed names to a FAT card while the NAS reports composed ones.
- **Safety rails** — the destination must live under `/Volumes/`, free space is
  checked before the job starts, and when the selection does not fit the panel
  offers to free space or shrink the selection instead of failing halfway.

## Screenshots

Cards view — the covers are the real ones, pulled from the NAS and cached:

![Cards view](docs/screenshots/03-cards.jpg)

A soundtrack franchise — one artist folder, 27 albums, all of them already on
the card:

![Need For Speed collection](docs/screenshots/02-soundtracks.png)

The card panel — what is on the card and how it differs from the library:

![Card panel](docs/screenshots/04-card.png)

## How it works

1. **On the NAS** (`nas/manifest.py`) a script walks the music share and writes
   one record per folder that contains audio: artist, album, category, year,
   formats, bit depth, sample rate, track count, size, cover file, genre. It runs
   inside the beets container, needs only `mutagen`, and writes the JSON
   atomically, so the Mac never reads half a file.
   The album name comes from, in order: an override map
   (`album-names.json`, path → name), the album tag for the ordinary tree, the
   folder name for `Soundtracks/` (one tag covers a whole game tree there), and
   the folder name as the last resort. The year is parsed from the folder name —
   a leading year, a year behind a list counter (`01.1) 2002 - …`), or the
   parent folder for a disc folder (`…/2013 - Album/CD1`).
2. **On the Mac** the panel fetches that manifest over SSH and caches it.
   Cover thumbnails are pulled per album, downscaled with `sips` and cached by
   manifest generation, so a rebuild invalidates them.
3. **Export** streams `tar` from the NAS into the card (`--no-xattrs`, so no
   AppleDouble twins appear), then runs `chmod`, `fat-sorter.py` per album,
   `macos-volume-clean.py` over the volume, and `echo_sync.py` to rebuild
   `covers.bin`, `library.db` and the scan record on the player.

## Requirements

- macOS (the panel uses `sips`, `diskutil` and `tar`)
- Python 3.11+
- A NAS reachable over SSH with a key and a host alias — the panel only ever
  calls `ssh <alias> …` with `BatchMode=yes`
- Docker with a beets image for the manifest (any Python 3 with `mutagen` will
  do; the container already has it)
- Optional: a checkout of the player tooling that provides `echo_sync.py`

## Setup

**1. The manifest on the NAS.** Copy `nas/manifest.py` and `nas/genre_map.py`
into the directory the container mounts at `/config` (for a linuxserver/beets
container that is `/volume1/docker/music-tools/beets/config`), then run:

```sh
ssh nas-root 'docker exec -u abc beets python3 /config/manifest.py'
```

It prints the album and file counts and writes `/config/manifest.json`. Run it
after every import — a DSM scheduled task is the simplest way.

Two optional files may sit next to it:

| file | contents |
|---|---|
| `album-names.json` | `{"<path>": "<display name>"}`, wins over the tag and the folder |
| `ost-games.json` | `{"<franchise>": {"<release path>": "<game>"}}`, the second level of the soundtrack grouping; an empty map means "no second level" |

The expected layout is `<artist>/<category>/<year> - <album>/…` for the ordinary
tree and `<franchise>/<release>/<disc>` under `Soundtracks/`. The panel does not
require that shape, but the manifest's `category`, year and franchise grouping
are derived from it.

**2. The SSH alias.**

```
Host nas-root
  HostName 192.168.1.10
  User admin
  IdentityFile ~/.ssh/id_ed25519
```

Create the alias or point `MUSIC_EXPORT_NAS_HOST` at an existing one. The panel
never prompts for a password: if the agent is locked, calls fail rather than
hang.

**3. The panel.**

```sh
git clone https://github.com/YolisStormbreaker/Music-Export-Panel-For-Snowsky-ECHO.git
cd Music-Export-Panel-For-Snowsky-ECHO
python3 -m venv .venv && .venv/bin/pip install -e .
./bin/music-export            # opens http://127.0.0.1:8777/
```

`bin/music-export` also builds the venv on first run, so the two middle lines
are optional. `./bin/music-export status` and `stop` manage the background
server; `./bin/make-app.sh` turns the icon into a `.app` in `/Applications` for
people who prefer a window.

## Configuration

| variable | default | what it does |
|---|---|---|
| `MUSIC_EXPORT_NAS_HOST` | `nas-root` | SSH alias used for the manifest, the audio and the covers |
| `MUSIC_EXPORT_NAS_MANIFEST` | `/volume1/docker/music-tools/beets/config/manifest.json` | manifest path on the NAS |
| `MUSIC_EXPORT_NAS_LIBRARY` | `/volume1/music` | music root on the NAS, for cover files |
| `EXPORT_UI_PORT` | `8777` | HTTP port |
| `EXPORT_TEST_ROOT` | — | allow a plain directory as an export target (tests, dry runs) |
| `EXPORT_DEV` | — | show the development aids (simulated failure switch) |
| `MUSIC_EXPORT_ECHO_SYNC` | `~/Developer/gnarlyr/firmware/tools/echo_sync.py` | player library and cover builder |
| `MUSIC_EXPORT_ECHO_PYTHON` | `~/Developer/gnarlyr/.venv-tools/bin/python` | interpreter for the builder |

If the builder is missing, the covers stage logs one line and the export still
finishes — the player would then build the covers itself, slowly and only while
it is left alone.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/manifest?refresh=1` | library manifest from the cache or from the NAS |
| POST | `/api/refresh` | refetch the manifest |
| GET | `/api/volumes` | removable volumes, with the card/player-internal roles |
| GET | `/api/card?volume=…` | album folders already on the card |
| GET | `/api/card/compare?volume=…` | the same, with `same` / `differs` / `card-only` and totals |
| POST | `/api/card/refresh` | `{volume, paths}` → re-copy albums from the NAS |
| POST | `/api/card/delete` | `{volume, paths}` → delete albums from the card |
| GET | `/api/cover?path=…&size=96` | cover thumbnail, cached on disk |
| POST | `/api/export` | `{volume, paths}` → `{job}` |
| GET | `/api/job/<id>` | stage, bytes, queue, error code |
| POST | `/api/job/<id>/pause` | `{paused}` — pause between albums |
| POST | `/api/job/<id>/cancel` | cancel, keeping what was already copied |
| POST | `/api/eject` | `diskutil eject` a volume under `/Volumes/` |

Copy errors arrive as codes — `card-removed`, `no-space`, `permission`,
`source-missing`, `read-error`, `unknown` — and the interface turns each into a
title, a reason and a next step.

## Project layout

```
app.py                  Flask app: manifest cache, covers, export and card jobs
templates/index.html    page shell
static/                 app.js and app.css, generated from the design source
design/                 the Open Design prototype, acceptance notes, icon sources
tools/build-template.py regenerates static/ and templates/ from design/
tools/genre_map.py      genre normalisation, shared with the NAS manifest
nas/                    the scripts that run on the NAS
tests/                  149 pytest checks
docs/screenshots/       the images above
```

`static/app.js`, `static/app.css` and `templates/index.html` are generated:

```sh
python3 tools/build-template.py
```

Edit `design/prototype-final.html`, not the generated files.

## Tests

```sh
.venv/bin/python -m pytest -q
```

149 checks: tar stream parsing, stage timing, error classification, volume and
free-space validation, copy with pause and cancel, removal of a half-written
album, cover cache and resize, manifest caching, card scan and compare, the
Unicode normalisation of card names, and the endpoints. Coverage of `app.py` is
88 %.

## Limits

- **One machine, one user.** The panel has no authentication of its own. In my
  setup it is reachable only from the LAN through a DSM reverse proxy with Basic
  Auth; do not expose the port to the internet.
- The list renders the first 600 albums after filtering; narrow the search for
  more.
- Export copies whole albums, there is no delta: re-exporting an album rewrites
  it.
- FAT sorting runs per album. A whole-card pass takes tens of minutes and is
  deliberately not part of the flow.
- Hi-Res files are copied as they are: the player handles PCM up to 24/192 and
  DSD up to DSD256, so nothing is converted.

## Status

A personal tool, published because a working example of "copy music to a
portable player properly" is hard to find. Issues and pull requests are welcome;
assume the code follows the shape of one library, one NAS and one player.
