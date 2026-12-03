# ACCEPTANCE.md — Music Export panel prototype

Testable criteria for `prototype.html`. Every item is checkable by opening
the file from `file://` and clicking through the six states with the state
switcher (the dashed-border row in the top bar — a review aid, not a
product feature).

---

## 1. File integrity

- [ ] `prototype.html` is a single self-contained file: zero network requests
      (no `<link>`, no `@font-face`, no `src=`, no `fetch`, no `XMLHttpRequest`,
      no `import`). Verify with the browser devtools Network tab open while
      clicking every state — the log must stay empty.
- [ ] The file ends with `</html>` and the `<script>` block closes before it.
- [ ] No dangling `TODO`, `FIXME`, or `MARKER` tokens in the source.
- [ ] `data-review-only` is present on the state switcher row, and the row has
      a dashed border (visual marker that it is not product UI).

## 2. Six states reachable by clicking

Open `prototype.html` in a browser. Click each button in the switcher row.
The view content must change to the corresponding state:

- [ ] **Нет карты** — shows the empty state with the card SVG, the heading
      "Вставьте microSD-карту Snowsky ECHO", a paragraph, and the "Проверить
      тома" button.
- [ ] **Библиотека** — shows the filter bar (search, three format chips,
      year range, category select, two checkboxes, sort select) and the album
      list with rows.
- [ ] **Выбор** — same as Библиотека but six albums are pre-selected (checkboxes
      checked, rows have the blue left border and tinted background). The
      bottom bar reads "Выбрано 6 · … ГБ · свободно после: … ГБ".
- [ ] **Экспорт** — replaces the list with the export view: progress bar,
      per-album step rows (state marks `ok` / `err` / `...`), a collapsible
      "Журнал" `<details>`, "Отменить" and "Сымитировать: карта извлечена"
      buttons.
- [ ] **Готово** — shows the summary grid (скопировано / пропущено /
      ошибки / объём), the "Скопировано за 2:14…" paragraph, "Новый экспорт"
      and "Извлечь карту" buttons.
- [ ] **Ошибка** — shows the red error box with the heading "Карта извлечена
      во время экспорта", two paragraphs (what happened, what to do), and
      "Повторить" / "Вернуться к списку" buttons.

Clicking "Библиотека" after any state returns to the library with the
selection cleared.

## 3. Russian copy

- [ ] All visible UI text is Russian: title, header stats, filter labels,
      chip labels, button labels, badges, empty state, error headings,
      summary captions, log entries.
- [ ] No English UI copy anywhere in the rendered view. (Code, comments,
      `id`/`class` names, and `data-*` attributes are English — that is
      correct.)
- [ ] Russian copy uses specific names and numbers from SAMPLES.md:
      "Snowsky ECHO", "1239 альбомов", "12616 файлов", "271 ГБ", "35.8 ГБ",
      "ECHO", "/Volumes/ECHO", "2:14", "6 альбомов", "7-м альбоме".
- [ ] No lorem ipsum, no "John Doe", no placeholder emoji.

## 4. Typography and fonts

- [ ] Body text renders in the system font stack with Cyrillic coverage:
      `system-ui, "Segoe UI", -apple-system, BlinkMacSystemFont, Roboto,
      Arial, "Noto Sans", sans-serif`. No web font is loaded.
- [ ] Data cells (year, size, tracks, badges, log, stats) render in
      `ui-monospace, "SF Mono", Menlo, Consolas, "Courier New", monospace`.
- [ ] Body is 14px/1.45; header title is 20px; table rows are 13px.
- [ ] Line length in the filter bar and list rows does not exceed ~75
      characters on desktop.

## 5. Viewports

### 5.1 Desktop 1280×800

- [ ] The page fits within 1280×800 with no horizontal scroll on the body.
- [ ] The list rows use the full column grid: cover (48px), artist, title,
      year, tags, tracks, size, checkbox.
- [ ] The filter bar is one row (search on the left, chips, year inputs,
      selects, checkboxes, sort — all visible without wrapping).
- [ ] The bottom bar is one row: selection stats (left), "Извлечь карту",
      "Экспорт" (right, primary).

### 5.2 Mobile ~380px

- [ ] At 380px viewport width the page has no horizontal scroll.
- [ ] The list collapses to one card per row: cover (44px) + title block on
      the first line; artist, year, size, tracks, tags, checkbox flow into
      the second column.
- [ ] The artist cell is hidden (`display: none`) below 768px.
- [ ] The filter bar wraps: the search input takes the full width
      (`flex-basis: 100%`); chips and controls wrap below.
- [ ] The header, main, and footer padding shrink to 12px.
- [ ] The summary grid collapses to two columns (`1fr 1fr`).

### 5.3 Tablet 768px boundary

- [ ] At 768px the row is still the full column grid (the 767px breakpoint
      is `max-width: 767px`, so 768px keeps the desktop layout).
- [ ] At 767px the row collapses to the card layout.

## 6. Contrast (WCAG AA)

All values are from the `:root` token block. Verify with a contrast checker
or by computed style.

- [ ] `--text: #d6d6da` on `--row: #1a1a1d` — body text, ≥ 4.5:1.
- [ ] `--muted: #8b8b91` on `--row: #1a1a1d` — secondary text, ≥ 4.5:1.
- [ ] `--accent: #4aa8ff` on `--accent-text: #0c0c0e` — primary button text,
      ≥ 4.5:1.
- [ ] `--success: #4ade80` on `--row: #1a1a1d` — summary "скопировано" number,
      ≥ 3:1 (large text, 18px).
- [ ] `--warning: #fbbf24` on `--row: #1a1a1d` — "уже на карте" warning,
      ≥ 3:1.
- [ ] `--error: #f87171` on `--row: #1a1a1d` — error heading and "не хватает"
      message, ≥ 4.5:1.
- [ ] `--on-card: #2dd4bf` on `--row: #1a1a1d` — "На карте" badge, ≥ 3:1.
- [ ] No pure black on pure white anywhere.

## 7. Mock data edge cases (all must be present in the list)

Filter or scroll through the library view and confirm each:

- [ ] **Single-file FLAC album** — "Animal ДжаZ — Animalизм", 1 track,
      448.8 MB, badge "FLAC" (16/44.1). The row shows `—` for year.
- [ ] **24/96 hi-res album** — "Red Hot Chili Peppers — The Getaway", badge
      "24/96".
- [ ] **Album with no cover art** — "Animal ДжаZ — Animalизм" and "Sault —
      Untitled (Black Is)" have the empty cover tile (music icon, no
      `has-cover` class).
- [ ] **Album already on the card** — "Gidge — New Light" has the teal "На
      карте" badge and the row is dimmed (`opacity: .55`).
- [ ] **Duplicate pair (same release, two folders)** — "Louie Zong — RAT
      TAXI" appears twice: the FLAC row has "Лучшая" + "FLAC" badges; the
      MP3 row has "MP3 дубль" + "MP3 320" badges.
- [ ] **MP3 copy of a FLAC release** — "Gorillaz — Plastic Beach" appears
      twice: FLAC row (badge "FLAC") and MP3 row (badge "MP3 дубль").
- [ ] **Cyrillic titles** — "Animal ДжаZ", "Пошлая Молли", "Марина Минаева"
      render correctly in the system font stack (no tofu, no fallback to a
      Latin-only face).
- [ ] **Cleaned title + raw folder tooltip** — hovering "Animalизм" shows
      the raw folder name `01.1) 2002 - Animalизм [KDK Records™]` in the
      tooltip. The visible title is the cleaned version.
- [ ] **Year `null`** — "Animal ДжаZ — Animalизм" and "Various — Untitled"
      show `—` in the year cell.

## 8. Interactive behaviour

- [ ] **Search** — typing in the search input filters the list in real time.
      Focus stays in the input after each keystroke (the input is not
      re-replaced).
- [ ] **Format chips** — clicking "Lossless" shows only FLAC rows; "Lossy"
      shows only MP3 rows; "Все" shows both. The active chip has the blue
      background and dark text.
- [ ] **Year range** — entering a year in "с" or "по" filters the list on
      change (blur/enter).
- [ ] **Category select** — selecting "electronic" shows only Gidge,
      Moderat, Burial, Autechre, Jlin.
- [ ] **"с обложкой" checkbox** — filters to rows with `has_cover: true`.
- [ ] **"только дубликаты" checkbox** — filters to rows with a `dup_group`.
- [ ] **Sort select** — "по артисту" (default), "по году", "по размеру"
      re-sort the list.
- [ ] **Row click** — clicking a row toggles its checkbox and the selection.
      The row gets the blue left border and tinted background when selected.
- [ ] **Row keyboard** — Enter or Space on a focused row toggles selection.
      Focus is visible (blue outline) on the row.
- [ ] **Checkbox click** — clicking the checkbox itself does not double-toggle
      (the row click handler excludes the checkbox target).
- [ ] **Export button** — disabled when nothing is selected or no card is
      mounted. Enabled when 6 albums are selected and the card is mounted.
- [ ] **Export flow** — clicking "Экспорт" starts the simulation: progress
      bar advances, step rows change state (`pending` → `copying` →
      `sorting` → `done`), the log fills. After the last album the view
      changes to "Готово".
- [ ] **Cancel** — "Отменить" stops the interval and returns to the library.
      The selection is preserved.
- [ ] **Simulate error** — "Сымитировать: карта извлечена" jumps to the
      error view immediately.
- [ ] **Retry** — "Повторить" restarts the export with the same selection.
- [ ] **Back to list** — "Вернуться к списку" returns to the library, keeps
      the selection.
- [ ] **New export** — "Новый экспорт" clears the selection and returns to
      the library.
- [ ] **Eject** — "Извлечь карту" (bottom bar and done view) opens the
      confirm dialog. "Извлечь" sets the view to no-card and clears the
      selection. "Отмена" closes the dialog and returns focus to the
      refresh button.
- [ ] **No-card → library** — clicking "Проверить тома" in the no-card view
      sets the volume select to ECHO and returns to the library.
- [ ] **Overwrite confirm** — selecting the "Gidge — New Light" row (on-card)
      and clicking "Экспорт" opens the confirm dialog with the count. "Пере-
      писать" starts the job; "Отмена" returns to the library.

## 9. Accessibility

- [ ] Every interactive element has a visible focus ring (`outline: 0 0 0 2px
      var(--accent)`).
- [ ] The search input, year inputs, selects, checkboxes, chips, buttons,
      and rows are all keyboard-focusable.
- [ ] Row checkboxes have `aria-label` ("Выбрать <artist> - <title>").
- [ ] The empty state and no-card state have `role="status"`.
- [ ] The list has `role="list"` and `aria-label="Альбомы"`.
- [ ] The dialog has `aria-labelledby="confirmTitle"`.
- [ ] `prefers-reduced-motion: reduce` disables the view fade-in and all
      transitions (the `@media` block at the end of the CSS).
- [ ] No colour-only state: "На карте" has text + teal badge; "Лучшая" has
      text + blue badge; "MP3 дубль" has text + amber badge; error state has
      a red heading + red box.

## 10. Layout mechanics

- [ ] The page uses the OD-LAYOUT-PRIMITIVES `@layer od-layout` as the first
      style block (verbatim from `.od-frames/layout.css`).
- [ ] The screen is a grid: `grid-template-rows: auto minmax(0, 1fr) auto` —
      header, scrollable main, footer.
- [ ] The main content scrolls (`overflow-y: auto`); the header and footer
      are fixed-height.
- [ ] No absolute positioning on content regions. No stacked siblings.
- [ ] The progress bar fill uses `transition: width 300ms ease-out` (state
      feedback, ≤ 400ms — within the motion budget).
- [ ] Row hover is `background-color` only (150ms) — no decorative motion.

## 11. INTEGRATION.md and ACCEPTANCE.md

- [ ] `INTEGRATION.md` exists in the project root and contains: the
      element→endpoint/field map (§1), the five proposed data additions with
      exact JSON shapes (§2), behaviour notes (§3), the implied endpoints
      table (§4), and the prototype→real-app gaps (§5).
- [ ] `ACCEPTANCE.md` exists in the project root and contains the criteria
      above.
- [ ] Both files are in English (code/docs rule). The prototype's UI copy is
      Russian.

## 12. Explicitly optional (listed, not built)

These are product features beyond the brief. They are recorded in
INTEGRATION.md §5 and not implemented in the prototype:

- [ ] Light theme.
- [ ] Shift-click range selection / drag-to-select.
- [ ] Virtualized scrolling for the full 1239-row list (the prototype caps
      at 600 visible rows with a message).
- [ ] Server-side search (`POST /api/search`) — the prototype filters
      client-side.

## F. Second-pass checks (2026-11-30)

Narrow layout

29. At 380 px `document.documentElement.scrollWidth` equals the viewport width;
    no element has `getBoundingClientRect().right` greater than the viewport.
30. Filters, sorting and grouping live in a bottom sheet opened by «Фильтры»;
    the button shows the number of active filters. The sheet scrolls inside,
    closes on «Готово» and on a backdrop click, and never exceeds the viewport.
31. On desktop the same controls stay inline and compact; the sheet behaviour
    must not apply above 767 px.

Sorting

32. Clicking «Артист», «Альбом», «Год», «Тр.» or «Размер» sorts by that column,
    sets `aria-sort` to `ascending`/`descending`, and a second click reverses it.
33. The `#sortSelect` in the filter panel and the header arrows always agree.

Selection

34. «выбрать видимые (N)» selects exactly the current filtered set; the label
    count equals the filtered row count.
35. Selecting a subset leaves the checkbox `indeterminate`; selecting all sets
    it `checked`; the note «выбрано N из M» and the bottom bar total update.

States

36. Eight demo states are reachable from the switcher: нет карты, библиотека,
    выбор, подготовка, скан карты, экспорт, готово, ошибка.
37. Подготовка and Скан карты show a stage stepper, a primary metric, a progress
    bar and an ETA; the scan state uses the real card figures (54 album folders,
    2 932 FLAC, 1 328 MP3, 86 GB used, 51 matched, 3 unknown).
38. Экспорт shows: four stages with a connector, the active stage highlighted,
    albums copied of total, bytes copied of total, ETA, a current-album card
    with track N of M and its own bar, and a queue where done rows recede.
39. The raw log is hidden behind «Показать журнал» and renders in a monospace
    panel; the terminal is never the default view.
40. No state prints `NaN` or `undefined`, including while a job is running.

Card view

41. At 1266 px the grid holds 5–6 cards per row at ~180–200 px each; below
    640 px it collapses to one compact card per row at ~96 px.
42. An album without cover art shows the initials placeholder, not a pattern
    or a question mark; with cover art the tile stays neutral.
43. Selection is visible on the card without hover when selected; hover raises
    the surface; the selected card carries a 1 px accent border.

## G. Interaction fixes (2026-11-30, second review)

Scrollbars

44. Scrollbars are thin and use the panel palette: `scrollbar-width: thin`,
    `scrollbar-color` for Firefox and `::-webkit-scrollbar-thumb` in
    `--surface-3`, no default light scrollbar anywhere.
45. The export queue has no scroller of its own — it grows with the page.
    No element inside `#view` has `overflow-y: auto` unless it is the page
    scroller (`main.od-scroll`).

Scroll position

46. During an export, scrolling the queue and waiting for several status ticks
    keeps `main.scrollTop` unchanged (verified: 168 px before and after 1.6 s).
47. The same holds in the library: selecting a row re-renders without jumping
    to the top (verified: 400 px before and after).

Export button

48. While a job runs the footer button is disabled and reads «Экспорт идёт»;
    it returns to «Экспорт» and is enabled after the job finishes or is
    cancelled. It is also disabled while preparing or scanning.

Cancel

49. «Отменить» opens a confirmation, not an immediate abort: title «Отменить
    экспорт?», a destructive primary «Отменить экспорт» and a secondary
    «Продолжить экспорт».
50. The text states what is already saved (completed albums stay whole with FAT
    order and cleanup) and what is lost (the rest is not copied, a partial
    album is removed, the session log disappears).
51. While the dialog is open the job is paused — the copied counter does not
    move; dismissing the dialog resumes it, confirming stops it.

Eject

52. The eject dialog depends on context: during an export it pauses the job and
    warns that copying will be interrupted and what survives; after a finished
    export it states the job is complete and the card can be taken; in the idle
    library it states that ejecting only unmounts the volume.
53. Cancelling the eject dialog during an export resumes the job.

No card

54. With no mounted card the volume select shows «Карта не найдена — вставьте
    microSD», is disabled, and has an empty value; with a card it returns to
    «ECHO · 35.8 ГБ свободно» and is enabled.

Regression guard

55. A new export must clear the previous job's interval. `finishJob(target)`
    acts on the job that owns the timer and only changes the view when that job
    is the current one — otherwise a stale timer marks a fresh job as done with
    zero albums copied.

## H. Third review (2026-11-30, export controls and errors)

Inputs and controls

56. The year fields have no native spinner arrows: `appearance: textfield` plus
    `::-webkit-inner-spin-button { -webkit-appearance: none }`. Typing, `min`,
    `max` and `placeholder` still work.
57. The sort select is hidden at 768 px and wider — sorting lives in the column
    headers there. It stays available inside the filter sheet below 768 px,
    where the list header is hidden.

Export screen

58. A sticky action row sits under the app header inside the scroll region: the
    status line on the left («3 из 6 альбомов · 140 МБ из 4.7 ГБ»), «Отменить
    экспорт» on the right. After scrolling 400 px it is still fully visible and
    its opaque surface hides the content passing beneath it.
59. Below 420 px the button reads «Отменить», the demo error button collapses to
    «Карта извлечена», and the row stays single-line without overflow.
60. The journal toggle lives in the footer next to «Извлечь карту» and
    «Экспорт», not in the danger row. The log panel itself stays inside the
    export view and opens from that button.
61. At 390 px the footer is a grid: the selection stats span the full width on
    one or two clamped lines, and the three buttons fit in a single row with
    «Журнал» as the short label.

Errors

62. Failures are modelled as data: `ERROR_CODES` lists `card-removed`,
    `no-space`, `permission`, `source-missing`, `read-error`, `unknown`, and
    `ERROR_MAP` holds title, cause, card state, remedy and allowed actions for
    each. An unknown code falls back to `unknown`.
63. Every variant shows the same four parts: what happened (title), why (cause),
    «Что с картой» (what survived, whether a partial album remains) and «Что
    делать» (one concrete step).
64. Actions follow the cause: «Повторить» only for `card-removed` and
    `read-error`; «Пропустить и продолжить» for `source-missing`; «Вернуться к
    списку» always.
65. Copy uses correct Russian case forms: «на 3-м альбоме» for the locative,
    «папку 3-го альбома» for the genitive. Numbers come from the job, never
    invented.
66. A review-only button «Показать другую ошибку» cycles the variants so all six
    can be checked without touching code.

Publishing

67. `prototype-final.html`, `ACCEPTANCE.md` and the icon are mirrored into the
    Open Design project `Music Export panel`; scratch slice projects are
    deleted after merge.

## I. Progress and summary (2026-12-01)

68. During a copy the screen shows real byte progress: the current file name, the
    bytes written for the album being copied, the measured throughput and an ETA
    derived from it. Verified on a 1.2 GB selection: 42 to 74 MB/s, file names
    advancing inside the album.
69. `done_bytes` grows while an album is being written (finished albums plus the
    live counter), so the global bar moves continuously rather than jumping per
    album.
70. The stage chip follows `job.stage` from the server (`checking`, `copying`,
    `fat`, `cleanup`), not the position in the queue: after the last album the
    chip shows FAT-order, not copying.
71. When every byte is copied but the card is still being processed, the ETA is
    replaced with a "processing the card" label instead of guessing.
72. The summary uses values that exist: copied of total, number of errors with
    the Russian plural, total bytes, and the measured duration. No `NaN`, no
    `undefined`, no invented "skipped, already on card".

## J. Stages and log scroll (2026-12-01)

73. The export screen shows five stages: проверка карты, копирование, права,
    FAT-порядок, очистка. The active chip follows `job.stage` from the server;
    the server sets `chmod` before the permission pass, `fat` before the sorter
    and `cleanup` before the metadata sweep.
74. A stage shorter than one poll interval may not be sampled in the UI; the chip
    never shows an earlier stage than the work actually being done.
75. The log keeps the reader's position: after scrolling up, new lines do not
    move the view (verified at `scrollTop = 0` with lines arriving).
76. When the log is at the bottom it follows new output (`scrollHeight -
    scrollTop - clientHeight` stays at 0 while the job runs). A 12 px threshold
    decides "at the bottom".

## K. Estimates across the whole job (2026-12-01)

77. The estimate covers every stage, not only the copy: the copy itself is
    computed from bytes left and the measured speed, then the permission pass,
    the FAT sorter and the cleanup are added from measured history.
78. Stage durations are recorded on every stage change and averaged over the
    last eight runs; before any history exists the budget is derived from the
    job size (chmod ~1 s per 500 MB, fat ~1 s per 60 MB, cleanup ~1 s per
    300 MB).
79. The countdown ticks once a second in the browser, between polls, and shows
    the wall-clock finish time: «осталось ~17 с · готово к 03:02».
80. The finish time stays put within a few seconds while the job runs
    (03:01:40-43 across a 30 s job); the remaining seconds follow the measured
    speed instead of a constant.
