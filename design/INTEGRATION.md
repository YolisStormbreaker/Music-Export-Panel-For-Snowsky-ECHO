# INTEGRATION.md — Music Export panel (prototype → real app)

This document maps every prototype element to the Flask endpoint or manifest
field it stands for, lists the five data additions the real app needs, and
records behaviour notes the prototype cannot show on its own.

The prototype is a **design artifact only**. It calls no endpoints, renders
mock data from `ALBUMS`, and simulates the export with a `setInterval`. No
code in it is wired to the real app.

---

## 1. Element → endpoint / field map

### Top bar

| Prototype element | Real endpoint / field | Notes |
|---|---|---|
| Title "Экспорт на Snowsky ECHO" | static copy | — |
| Header stats (1239 альбомов · 12616 файлов · 271 ГБ) | `GET /api/manifest` → `totals.albums`, `totals.files`, `totals.bytes` | `fmtBytes` in the prototype is the client-side formatter; the real app returns bytes and the client formats. |
| Volume select `#volumeSelect` | `GET /api/volumes` → array of `{ mount, label, free_bytes, total_bytes }` | One `<option>` per mounted removable volume. The prototype hard-codes `ECHO - 117.7 ГБ, свободно 35.8 ГБ`. |
| "Обновить" button `#refreshBtn` | `POST /api/refresh` then `GET /api/volumes` | Re-reads the manifest and the volume list. |
| State switcher `#switcherRow` | **none** — review aid only | Marked `data-review-only` in the prototype (dashed border). Must not ship. See §4. |

### Filter bar

| Prototype element | Real endpoint / field | Notes |
|---|---|---|
| Search input `#searchInput` | client-side filter over `artist` + `display_title` (or `title` if `display_title` is absent) | The real app sends the query to `POST /api/search` if the library is server-side; the prototype filters in-memory. |
| Format chips (Все / Lossless / Lossy) | client-side on `lossless` boolean | — |
| Year range `#yearFromInput` / `#yearToInput` | client-side on `year` (nullable) | Null years sort as 0 and are excluded by a range filter. |
| Category select `#categorySelect` | client-side on `category` (string, may be empty) | Categories come from `GET /api/manifest` → distinct non-empty `category` values. |
| "с обложкой" checkbox `#coverOnlyCheck` | client-side on `has_cover` boolean | — |
| "только дубликаты" checkbox `#dupOnlyCheck` | client-side on `dup_group` non-null | — |
| Sort select `#sortSelect` | client-side sort | `artist` (default), `year`, `size`. The real app can push sort to `POST /api/search` if the result set is large. |

### Album list

| Prototype element | Real endpoint / field | Notes |
|---|---|---|
| Row `div.row` | one entry in `GET /api/manifest` → `albums[]` | `data-path` is the album's `path` (unique key). |
| Cover tile `.cover-tile` | `has_cover` boolean → `cover_thumbnail` (proposed, see §2.1) | The prototype renders an inline SVG placeholder. The real app fetches `GET /api/covers?path=...` or reads the `cover_thumbnail` field. |
| Artist cell `.artist-cell` | `artist` | — |
| Title cell `.title-cell` | `display_title` (proposed, see §2.5) with `title` (raw folder name) in the `title` attribute tooltip | The prototype cleans the title client-side; the real app should do this server-side and return both fields. |
| Year cell `.year-cell` | `year` (nullable) | — |
| Tags cell `.tags-cell` | `on_card`, `dup_group`, `dup_of`, `best_edition`, `lossless`, `bits`, `samplerate` | Badge logic is in `badges()` — keep it identical in the real app. |
| Tracks cell `.tracks-cell` | `tracks` | — |
| Size cell `.size-cell` | `size_bytes` | Formatted with `fmtBytes`. |
| Row checkbox | `state.selection` (client Set of `path` strings) | The real app posts the selected paths to `POST /api/job`. |

### Bottom bar

| Prototype element | Real endpoint / field | Notes |
|---|---|---|
| Selection stats `#selectionStats` | client-computed from `state.selection` + `selectedBytes()` | Free-after-export = `free_bytes` from `GET /api/volumes` minus selected bytes. |
| "Извлечь карту" `#ejectBtn` | `POST /api/eject` | Confirms first (dialog). On success the volume disappears and the view goes to no-card. |
| "Экспорт" `#exportBtn` | `POST /api/job` with `{ paths: [...], volume: mount }` | Disabled when no card or no selection. |

### Export view

| Prototype element | Real endpoint / field | Notes |
|---|---|---|
| Progress bar `.progress-fill` | per-job progress: `GET /api/job/<id>` → `{ copied, total, albums: [{ state, bytes_copied }] }` | Poll every 1 s. See §2.4. |
| Album steps `.album-step` | `albums[]` in the job response | One row per selected album; `state` ∈ `pending` / `copying` / `sorting` / `done` / `error`. |
| State mark `.state-mark` | same `state` field | Text label: `ok` / `err` / `...` — pair colour with text (never colour alone). |
| Log `#logBox` | `GET /api/job/<id>` → `log[]` of `{ k, t }` | `k` ∈ `copy` / `sort` / `clean` / `error`. The prototype pushes log entries from the simulation. |
| "Отменить" `#cancelExportBtn` | `POST /api/job/<id>/cancel` | Clears the interval, returns to library, keeps selection. |
| "Сымитировать: карта извлечена" `#simulateErrorBtn` | **none** — prototype-only | Triggers the error view locally. Real equivalent: the poll returns `state: "error"` with `error: "volume_removed"`. |

### Done view

| Prototype element | Real endpoint / field | Notes |
|---|---|---|
| Summary grid `.summary-stat` | `GET /api/job/<id>` (final) → `copied`, `errors`, `total - copied - errors` (skipped, already on card), total bytes | — |
| "Скопировано за 2:14…" paragraph | `started` / `finished` epoch seconds → format `M:SS` | The prototype hard-codes the string. |
| "Новый экспорт" `#newExportBtn` | client: clear selection, `state.view = "library"` | — |
| "Извлечь карту" `#ejectAfterDoneBtn` | `POST /api/eject` | Same as bottom-bar eject. |

### Error view

| Prototype element | Real endpoint / field | Notes |
|---|---|---|
| Error box `.error-box` | `GET /api/job/<id>` → `error` string + `albums[]` states | The prototype hard-codes the "volume removed on 7th album" story. The real app renders `error` verbatim. |
| "Повторить" `#retryExportBtn` | `POST /api/job` (same paths, same volume) | Overwrites already-copied albums (albums on card are not deleted). |
| "Вернуться к списку" `#backToLibraryBtn` | client: `state.view = "library"`, keep selection | — |

### No-card view

| Prototype element | Real endpoint / field | Notes |
|---|---|---|
| Empty state `.empty` | `GET /api/volumes` returns empty array | Shown when `state.cardMounted === false`. |
| "Проверить тома" `#noCardRefreshBtn` | `POST /api/refresh` then `GET /api/volumes` | Same as the header refresh. |

### Dialog

| Prototype element | Real endpoint / field | Notes |
|---|---|---|
| `#confirmDialog` | client-only `<dialog>` | The real app uses the same confirm for overwrite and eject. No endpoint. |

---

## 2. Five proposed data additions

These are **additions to the manifest / job response**, not changes to the
existing contract (BRIEF.md §3 shapes are preserved). Each is optional in the
prototype and required in the real app.

### 2.1 `cover_thumbnail` (or `GET /api/covers`)

The real manifest has no cover URL. The prototype shows a placeholder tile.

**Option A — inline field on each album:**

```json
{
  "path": "Gidge/Gidge - New Light (2020) - WEB FLAC",
  "artist": "Gidge",
  "display_title": "New Light",
  "title": "Gidge - New Light (2020) - WEB FLAC",
  "year": 2020,
  "tracks": 9,
  "size_bytes": 402653184,
  "lossless": true,
  "bits": 16,
  "samplerate": 44100,
  "formats": [".flac"],
  "has_cover": true,
  "cover_thumbnail": "/api/covers?path=Gidge%2FGidge+-+New+Light+%282020%29+-+WEB+FLAC&w=64&h=64"
}
```

**Option B — endpoint:**

```
GET /api/covers?path=<urlencoded album path>&w=64&h=64
→ 200 image/jpeg (64×64, cropped center)
→ 404 if the album has no cover art
```

The prototype uses Option B's shape conceptually but renders an inline SVG
placeholder because the file must run with no network.

### 2.2 `GET /api/card-contents` + `albums_on_card` on `/api/volumes`

The prototype needs to know which albums are already on the card (the "На
карте" badge and the overwrite confirm). The real app has no such endpoint.

```json
GET /api/card-contents?volume=/Volumes/ECHO
→ 200 { "paths": ["Gidge/Gidge - New Light (2020) - WEB FLAC", ...] }

GET /api/volumes
→ 200 [
  {
    "mount": "/Volumes/ECHO",
    "label": "ECHO",
    "total_bytes": 126379294720,
    "free_bytes": 38437351424,
    "albums_on_card": ["Gidge/Gidge - New Light (2020) - WEB FLAC"]
  }
]
```

`albums_on_card` is the field the prototype's `on_card` boolean is derived
from. The prototype hard-codes it in `ALBUMS`.

### 2.3 Duplicate group fields

The prototype already carries `dup_group`, `dup_of`, `best_edition` in mock
data. The real manifest must add them.

```json
{
  "path": "Louie Zong/RAT TAXI",
  "artist": "Louie Zong",
  "display_title": "RAT TAXI",
  "title": "RAT TAXI",
  "year": 2019,
  "tracks": 8,
  "size_bytes": 220000000,
  "lossless": true,
  "bits": 16,
  "samplerate": 44100,
  "formats": [".flac"],
  "has_cover": true,
  "dup_group": "rat-taxi",
  "dup_of": null,
  "best_edition": true
}
```

```json
{
  "path": "Louie Zong/RAT TAXI (MP3 320)",
  "artist": "Louie Zong",
  "display_title": "RAT TAXI",
  "title": "RAT TAXI (MP3 320)",
  "year": 2019,
  "tracks": 8,
  "size_bytes": 55000000,
  "lossless": false,
  "bits": null,
  "samplerate": 44100,
  "formats": [".mp3"],
  "has_cover": true,
  "dup_group": "rat-taxi",
  "dup_of": "Louie Zong/RAT TAXI",
  "best_edition": false
}
```

`best_edition` is `true` for the FLAC (or higher-bitrate) copy; `false` for
the MP3 copy. The badge logic in `badges()` reads these three fields.

### 2.4 Per-album job progress array

The existing job shape (BRIEF.md §3) has `copied`, `total`, `errors` at the
job level. The prototype needs per-album state for the export view's step
list. Proposed addition to `POST /api/job` response and `GET /api/job/<id>`:

```json
{
  "id": "job-1700000000",
  "state": "running",
  "total": 6,
  "copied": 2,
  "errors": 0,
  "started": 1700000000,
  "albums": [
    {
      "path": "Louie Zong/RAT TAXI",
      "artist": "Louie Zong",
      "display_title": "RAT TAXI",
      "state": "done",
      "bytes_copied": 220000000,
      "size_bytes": 220000000
    },
    {
      "path": "Gidge/Gidge - New Light (2020) - WEB FLAC",
      "artist": "Gidge",
      "display_title": "New Light",
      "state": "copying",
      "bytes_copied": 134217728,
      "size_bytes": 402653184
    }
  ],
  "log": [
    { "k": "copy", "t": "copy  Louie Zong - RAT TAXI" },
    { "k": "sort", "t": "fat-sorter RAT TAXI" },
    { "k": "clean", "t": "volume-clean ok, RAT TAXI" }
  ]
}
```

`state` ∈ `pending` / `copying` / `sorting` / `done` / `error`.
`bytes_copied` is `0` for `pending`, `size_bytes` for `done`, partial for
`copying`.

### 2.5 Optional `display_title` on the manifest

The prototype cleans titles client-side (strips index prefixes `01.1)`,
year prefixes, `[KDK Records™]` / `[FLAC]` / `WEB FLAC` / `(24bit-…)`
suffixes). The real app should do this server-side and return both fields:

```json
{
  "path": "Animal ДжаZ/1) Электрические альбомы (номерные)/01.1) 2002 - Animalизм [KDK Records™]",
  "artist": "Animal ДжаZ",
  "display_title": "Animalизм",
  "title": "01.1) 2002 - Animalизм [KDK Records™]"
}
```

`display_title` is what the list shows; `title` (raw folder name) goes in
the `title` tooltip attribute. If the field is absent, the client falls back
to `title`.

---

## 3. Behaviour notes

### 3.1 Poll cadence

The prototype's `setInterval` at 380 ms is a demo speed. The real app polls
`GET /api/job/<id>` every **1 s** while `state === "running"`. Stop polling
when `state` becomes `done` or `error`.

### 3.2 Cancel

`POST /api/job/<id>/cancel` stops the copy loop. The client clears its
interval, sets `state.view = "library"`, and keeps `state.selection` so the
user can retry without re-selecting. The prototype does exactly this in
`cancelExport()`.

### 3.3 Overwrite confirmation

When any selected album has `on_card === true` (derived from
`albums_on_card` on the volume), the export button opens a confirm dialog
before `POST /api/job`. The dialog copy is in the prototype: "N выбранных
альбомов уже на карте и будут перезаписаны (альбомы на карте не
удаляются). Продолжить?" — "Перезаписать" / "Отмена".

### 3.4 Eject

`POST /api/eject` with `{ volume: "/Volumes/ECHO" }`. On success the volume
select empties, `state.cardMounted` becomes `false`, and the view goes to
no-card. The prototype's `ejectCard()` is the client-side shape.

### 3.5 Keyboard + focus restoration

After `render()` replaces `#view` innerHTML, focus is lost. The prototype
re-focuses the previously active `INPUT`/`SELECT` by id (see `render()`).
The real app must do the same, or better: render the list rows without
replacing the filter bar's DOM nodes (virtualize the list, not the chrome).

### 3.6 Virtualization note

The real library is 1239 albums. The prototype renders all rows at once
(`rows.map(rowHtml).join("")`). At 1239 rows this is fine for a desktop
web view (the browser virtualizes painting), but the real app should cap
the visible window at 600 rows (the prototype already shows the "Показаны
первые 600" message) and virtualize the scroll if the list exceeds it.

### 3.7 State switcher is a review aid

The `#switcherRow` buttons and `switchTo()` are **not** part of the real
UI. They exist so a reviewer can click through all six states in one file.
`INTEGRATION.md` marks them as `data-review-only` (dashed border in the
prototype). Remove them before shipping.

---

## 4. Endpoints the prototype implies but does not call

| Method + path | Request | Response | Used by |
|---|---|---|---|
| `GET /api/manifest` | — | `{ totals: { albums, files, bytes }, albums: [...] }` | Header stats, list rows |
| `GET /api/volumes` | — | `[{ mount, label, free_bytes, total_bytes, albums_on_card }]` | Volume select, free-after-export, on-card badges |
| `POST /api/refresh` | — | `200` | Re-read manifest + volumes |
| `POST /api/search` | `{ query, format, year_from, year_to, category, cover_only, dup_only, sort }` | `{ albums: [...] }` | Filter bar (if server-side) |
| `GET /api/covers?path=...&w=64&h=64` | — | `200 image/jpeg` or `404` | Cover tiles (Option B) |
| `POST /api/job` | `{ paths: [...], volume: mount }` | `{ id, state, total, copied, errors, started, albums: [...], log: [...] }` | Export button |
| `GET /api/job/<id>` | — | same shape as above | Progress poll (1 s) |
| `POST /api/job/<id>/cancel` | — | `200` | Cancel button |
| `POST /api/eject` | `{ volume: mount }` | `200` | Eject button (bottom bar + done view) |

The existing BRIEF.md §4 endpoints (`/api/manifest`, `/api/volumes`,
`/api/job`, `/api/refresh`) are preserved unchanged. The additions above
are additive: `/api/covers`, `/api/card-contents` (or the
`albums_on_card` field on `/api/volumes`), the per-album `albums[]` array
on the job response, and the `display_title` field on the manifest.

---

## 5. Prototype → real-app gaps

- **No auth / no CSRF.** The prototype is a local file. The real app must
  add CSRF tokens to `POST /api/job`, `POST /api/eject`, `POST /api/refresh`.
- **No error taxonomy.** The prototype has one hard-coded error ("volume
  removed"). The real app needs at least: `volume_removed`,
  `insufficient_space`, `read_error`, `write_error`, `permission_denied`.
  Each maps to a different `.error-box` paragraph.
- **No progress persistence.** If the page reloads mid-export, the
  prototype loses the job. The real app should re-poll
  `GET /api/job/<id>` on load if a job id is in `localStorage`.
- **No drag-to-select / shift-click range.** The prototype has click and
  keyboard toggle only. Shift-click range selection is a product feature
  beyond the brief — listed here as explicitly optional.
- **No light theme.** The prototype ships dark-only. A light theme is a
  product feature beyond the brief — listed here as explicitly optional.
