# OST-DESIGN.md

## Soundtracks tree presentation for the Snowsky ECHO copy panel

The library holds 221 soundtrack folders in a hand-built tree
`Soundtracks/<franchise>/<release>/[<disc>]`, depth 2–5, 17 franchises.
Metadata services match these badly, so beets leaves the tree untouched and
the panel presents it from the folder structure. The manifest exposes
`is_ost`, `ost_group` (franchise), and `ost_depth`. Six more albums are OSTs
but live inside artist folders and must not be dragged into the tree.

The owner wants to find a specific soundtrack quickly and to understand what
belongs to a franchise versus an artist's own record. He suggested showing
the folder tree. That is one option, not necessarily the best.

---

## 1. Three candidate presentations

### A. Folder tree view (the owner's suggestion)

Render the tree as a file manager: expandable nodes, one row per folder,
indentation proportional to `ost_depth`.

**How it feels.** Like Finder in list mode. You expand a franchise, scan the
releases, expand a release to see its discs. The depth is honest — the
folder structure is the structure. For a small franchise (5–9 entries) it
works: you see everything at a glance and the hierarchy is legible.

**Cost against the existing list model.** High. The existing list renders
flat rows with a fixed 48px height and a 5-column grid. A tree needs
recursive rendering, per-node expand/collapse state, and indentation that
shifts the title column. The existing `.row` component assumes a flat
`grid-template-columns: 18px 40px 170px minmax(0, 1fr) auto`. Indentation
breaks that grid — the checkbox column and cover tile stay at column 1–2,
but the title column starts at a variable offset. You either rebuild the
row as flexbox (losing the column alignment that makes the list scannable)
or accept that the title starts at a different position for every depth
level, which destroys the vertical rhythm.

The group header (`.group-header`) already has a sticky top, a toggle, and
a count. But it is a single flat divider, not a recursive node. A tree
needs N levels of sticky, not one. The existing collapse state is per-group
(a boolean in a Map). A tree needs per-path state (a Map of path → bool),
which is a different data structure and a different re-render path.

**What breaks at 390px.** Depth 5 means 5 × 24px = 120px of indentation
before any text. The row has ~270px left for the title. Real folder names
like `2021 - Arcane [Season One] (Original Score) [Volume 1]` are 52
characters. At 13px system font that is ~260px — it fits, barely, until you
add the year and format badge. Then it clips. The `.row` grid at ≤639px
already collapses to `16px 32px minmax(0, 1fr)` and the title cell wraps.
With 120px of indentation the title cell is ~150px wide and a 52-char name
wraps to 4 lines, pushing the row from 48px to 80px. The list becomes a
wall of wrapped text.

**What breaks with 50+ entries in one franchise.** Assassin's Creed has 52
folders. A fully expanded tree of 52 nodes with sub-nodes (some releases
have CD1/CD2) is ~60 rows. There is no visual grouping between releases —
every row is the same weight. The eye cannot tell where "Assassin's Creed
II (Original Score)" ends and "Assassin's Creed II (Remixes)" begins. The
sticky group header only works at the top level; inside a franchise you are
on your own. Scroll position is lost when you collapse and re-expand.

### B. Grouped flat list — franchise as a group key (recommended)

Reuse the existing grouping model. The grouping selector gets one more
option: "По франшизе". When selected, the list groups by `ost_group`.
Each franchise is a sticky group header with the franchise name, album
count, and total size. Releases are flat rows inside the group, identical
to the existing `.row` component. Multi-disc releases are a parent row
("2 диска") with disc subfolders nested one level (8px indent), not depth-5.

**How it feels.** Exactly like the existing "По исполнителю" grouping. You
scroll, you see a sticky header "Assassin's Creed · 52 альбома · 11.4 ГБ",
you scan 52 flat rows. The rows are the same rows you already know from the
artist view. The hierarchy is franchise → release → disc, and the disc
level is the only one that nests. The franchise level is the group header,
not a row. The release level is the row. The disc level is a nested row.

**Cost against the existing list model.** Very low. The grouping selector
already exists (`.view-switch` + the group-by dropdown). Adding "По
франшизе" is one `<option>` and one case in the group-by switch. The group
header already renders value, count, and size — the same `.group-header`
component, just with `ost_group` as the key. The sticky top (52px), the
collapse toggle, the per-group collapse state in a Map — all carry over
unchanged. The row component is untouched. The only new code is: (1) the
disc-level nested row (a `.row` with `padding-left: 8px` and a `data-disc`
attribute), (2) the "2 диска" aggregate in the parent row's meta cell, (3)
the breadcrumb in the group header (franchise name is already there;
prepending "Soundtracks ›" is a string concat).

**What breaks at 390px.** Nothing new. The existing 390px rules already
handle group headers (they wrap to two lines: name + count on line 1, size
on line 2) and rows (single column, 32px cover, title wraps, meta wraps to
2 lines). The disc-level nested row inherits the same 8px rhythm. The only
addition is `padding-left: 8px` on the disc row, which at 390px is 8px of
the ~340px available — negligible.

**What breaks with 50+ entries in one franchise.** Same as any long group.
The existing design handles 1239 albums in a flat list. A 52-entry group is
a flat list with a sticky header. The header stays visible while you scroll
the 52 rows. The collapse state survives re-render (per-group Map, already
implemented). The search and filters work within the group (already
implemented for artist/year/genre groups). Nothing new breaks.

### C. Two-pane master-detail

Left pane: 17 franchises. Right pane: releases of the selected franchise.

**How it feels.** Like an email client. You click a franchise in the left
pane, the right pane shows its releases. The left pane is always visible.
The right pane is the detail.

**Cost against the existing list model.** High. The existing layout is a
single scroll region (`main.od-scroll`). A two-pane layout needs a flex
container with a fixed-width left pane and a scrollable right pane. The
left pane is a new component (franchise list). The right pane reuses the
existing `.list` and `.row`, but the group header is gone (the franchise
name is in the left pane, not the sticky header). The collapse state,
search, and filters all need to be scoped to the right pane. The URL/history
state (if any) needs to track the selected franchise.

**What breaks at 390px.** The two panes stack. The left pane becomes a
dropdown or a collapsible rail. The right pane is the full width. This is
exactly option B — a flat list with a franchise selector at the top. The
only difference is that the selector is a dropdown instead of a sticky
header. You have built option B with more code.

**What breaks with 50+ entries in one franchise.** The left pane is fine
(17 items). The right pane is the same flat list as option B. No advantage.
The only new failure mode: when you switch franchises, the scroll position
of the right pane resets. The existing group header does not have this
problem because the header stays in place and the rows scroll under it.

---

## 2. Recommendation

Option B — the grouped flat list with "По франшизе" as a new group key — is
the right choice. It reuses the existing grouping model (the selector, the
sticky group header, the collapse state, the search/filter scoping) with
one `<option>` and one case in the group-by switch; the only new component
is the disc-level nested row, which is a `.row` with 8px padding. Option A
(the tree) loses because depth-5 indentation does not fit 390px (120px of
indentation leaves ~150px for the title, and 52-char folder names wrap to 4
lines), and because 52 flat entries in a tree are a wall of identical rows
with no visual grouping between releases. Option C (two-pane) loses because
at 390px the two panes stack into exactly the flat list that option B
already is — you have built B with a dropdown instead of a sticky header,
more code, and a scroll-reset bug on franchise switch.

---

## 3. UI contract for the recommendation (option B)

**Scope switch.** The grouping selector (the `.view-switch` / group-by
dropdown in the filter bar) gets a fifth option: "По франшизе". The
existing options are "Без группировки", "По исполнителю", "По году", "По
жанру". The new option is "По франшизе". When selected, the list groups by
`ost_group`. Albums with an empty `ost_group` (the 6 artist-folder OSTs and
all non-OST albums) appear in a final group "Без франшизы" — they are not
hidden, they are just not in the tree.

**Breadcrumb / group header.** The sticky group header (`.group-header`)
shows `Soundtracks › {franchise}` on the left and `{count} альбома ·
{size}` on the right. "Soundtracks ›" is always present when the group key
is `ost_group`; it is not a link — it is a label. The franchise name is the
group name. Clicking the group header toggles collapse (already
implemented). When collapsed, the group shows only the header; the rows are
hidden. The collapse state is per-group, stored in a Map, and survives
re-render (already implemented).

For the "Без франшизы" group, the header shows "Без франшизы" (no
"Soundtracks ›" prefix) — these are artist-folder OSTs and non-OST albums
that have no franchise.

**Search.** Search matches against the cleaned release title (`display_title`)
and the raw folder name (`raw`). When grouped by franchise, search also
matches the franchise name. A franchise with no matching releases collapses
to just the header (the count in the header updates to "0 альбома"). The
search input itself does not change — it is the same `<input type="search">`
in the filter bar.

**Filters.** The existing format/year/category filters apply within each
group. They do not change. The `is_ost` flag is not a separate filter chip —
the franchise grouping already scopes to OSTs. The 6 artist-folder OSTs
appear in the "Без франшизы" group and are not filtered out.

**Row content in franchise scope.** The row is the existing `.row` with
five columns: checkbox, cover tile, title, meta, size. In franchise scope:
- The title cell shows the cleaned release name (`display_title`), not the
  raw folder name. The raw folder name is in the `title` attribute
  (tooltip on hover).
- The meta cell shows: year (if available, `—` if missing), format badge
  (FLAC/MP3, existing `.badge-flac` / `.badge-mp3`), track count, and a
  disc count if the release has multiple discs ("2 диска").
- The size cell shows the total size of the release (all discs summed).
- The cover tile is the existing 40px placeholder (flat tinted tile, 44px
  artist initials — no cover art for OSTs).
- The checkbox is the existing row checkbox.

**"Уже на карте" mark.** The existing `.corner-mark.on-card` badge (10px,
no fill, muted border, top-right corner of the card; in list view it is a
status column text "На карте"). In franchise scope it reads the same: the
album is already on the card. The badge uses the existing `--on-card`
teal (`rgba(45,212,191,0.4)` border, `rgba(45,212,191,0.75)` text). No new
colour.

**Duplicate mark.** The existing `.corner-mark.mp3-dup` badge ("MP3 дубль").
In franchise scope, a duplicate means the same release exists in two
folders within the same franchise (one better). The mark reads the same:
the album is an MP3 copy of a FLAC release already in the tree. The badge
uses the existing `--warning` amber (`rgba(251,191,36,0.4)` border,
`rgba(251,191,36,0.75)` text). No new colour.

**Multi-disc release.** A release with disc subfolders (CD1/CD2) is shown
as a parent row. The parent row's meta cell shows the aggregate: total
tracks, total size, and "2 диска" (or "3 диска" etc.). The disc subfolders
are nested rows: same `.row` component, `padding-left: 8px`, a
`data-disc` attribute, and the disc name ("CD1", "CD2") in the title cell
instead of the release name. The nested rows are indented one level (8px),
not depth-5. The parent row is not expandable — the disc rows are always
visible. This is a flat list with one level of nesting, not a tree.

---

## 4. Artist-owned OSTs

The six albums that are OSTs but live inside artist folders stay in the
artist's own group when grouped by artist, and in the "Без франшизы" group
when grouped by franchise. They carry a small "OST" badge in the meta cell
— the existing `.badge` with the existing `--warning` amber tint
(`rgba(251,191,36,0.35)` border, `#e5c76b` text), no new colour — so the
user can see "this is a soundtrack, but it is the artist's own record, not
part of the tree." They never appear in a franchise group: `ost_group` is
empty for these six, and the franchise grouping only reads `ost_group`.

When grouped by artist, the "OST" badge is the only thing that
distinguishes them from the artist's non-OST albums. When grouped by
franchise, the "Без франшизы" group header tells the user these are not in
the tree, and the "OST" badge tells the user why.
