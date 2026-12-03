
"use strict";

/* ---------- mock data: a filtered window of the real library (totals stay 1239 / 12616 / 271 GB) ---------- */

let LIBRARY_TOTALS = { albums: 0, files: 0, bytes: 0, fetched: 0 };

/* @type {Array<Album>} display_title is the cleaned readable title; raw keeps the real folder name. */
let ALBUMS = [];


function fmtBytes(n) {
  /* a missing or non-finite size must never reach the screen as "NaN" */
  if (!Number.isFinite(n) || n < 0) n = 0;
  if (n < 1024) return "0 B";
  if (n >= 1024 * 1024 * 1024) return (n / (1024 * 1024 * 1024)).toFixed(1) + " GB";
  if (n >= 1024 * 1024) return Math.round(n / (1024 * 1024)) + " MB";
  return Math.round(n / 1024) + " kB";
}
function fmtBytesRU(n) {  return fmtBytes(n).replace(" GB", " ГБ").replace(" MB", " МБ").replace(" kB", " кБ");
}

function pluralRu(n, one, few, many) {
  const m10 = n % 10, m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return one;
  if (m10 >= 2 && m10 <= 4 && (m100 < 10 || m100 >= 20)) return few;
  return many;
}
function albumsRu(n) { return n + " " + pluralRu(n, "альбом", "альбома", "альбомов"); }
function albumOrdinal(j) { return (j.copied + 1) + "-м"; }
function albumOrdinalGen(j) { return (j.copied + 1) + "-го"; }

const ERROR_CODES = ["card-removed", "no-space", "permission", "source-missing", "read-error", "unknown"];

const ERROR_MAP = {
  "card-removed": {
    tone: "danger",
    actions: ["retry", "back"],
    title: "Карта извлечена во время экспорта",
    cause: (j) => "Том ECHO исчез на " + albumOrdinal(j) + " альбоме: карту извлекли, пока копирование ещё шло.",
    card: (j) => j.copied > 0
      ? "На карте целые " + albumsRu(j.copied) + ", для них копирование и наведение порядка уже завершены. Недописанный альбом на карту не попал, частичных файлов на ней не осталось."
      : "На карту ещё ничего не записано: недописанный альбом удалён целиком, частичных файлов не осталось.",
    remedy: "Вставьте карту обратно, дождитесь, пока панель снова увидит том ECHO, и нажмите «Повторить»."
  },
  "no-space": {
    tone: "warning",
    actions: ["back"],
    title: "На карте закончилось место",
    cause: (j) => "На " + albumOrdinal(j) + " альбоме на карте не хватило места, копирование остановилось.",
    card: (j) => j.copied > 0
      ? "Уже скопированные " + albumsRu(j.copied) + " на карте целые, недописанный альбом удалён целиком, частичных файлов не осталось."
      : "На карту ещё ничего не записано: места не хватило с первого альбома.",
    remedy: "Освободите место на карте: удалите с неё несколько ненужных альбомов, затем запустите экспорт заново."
  },
  "permission": {
    tone: "danger",
    actions: ["back"],
    title: "Нет доступа к папке на NAS",
    cause: (j) => "Панель не смогла прочитать папку " + albumOrdinalGen(j) + " альбома на NAS: доступ к ней закрыт или папка пропала.",
    card: (j) => j.copied > 0
      ? "На карте целые " + albumsRu(j.copied) + ", до " + albumOrdinalGen(j) + " альбома на карту ничего нового не записано."
      : "На карту ещё ничего не записано: до пропавшей папки копирование не дошло.",
    remedy: "Откройте доступ к папке на NAS и запустите экспорт заново."
  },
  "source-missing": {
    tone: "danger",
    actions: ["skip", "back"],
    title: "Альбом пропал из библиотеки",
    cause: (j) => "Папка " + albumOrdinalGen(j) + " альбома больше не находится на NAS, её удалили или переименовали.",
    card: (j) => j.copied > 0
      ? "На карте целые " + albumsRu(j.copied) + ", пропавший альбом на карту не записывался."
      : "На карту ещё ничего не записано: пропавший альбом в экспорт не попал.",
    remedy: "Пропустите этот альбом и продолжайте экспорт остальных."
  },
  "read-error": {
    tone: "danger",
    actions: ["retry", "back"],
    title: "Ошибка чтения с NAS",
    cause: (j) => "При чтении " + albumOrdinalGen(j) + " альбома с NAS не удалось прочитать файл целиком.",
    card: (j) => j.copied > 0
      ? "Скопированные " + albumsRu(j.copied) + " на карте целые, недописанный альбом удалён, частичных файлов не осталось."
      : "На карту ещё ничего не записано: сбой случился на первом альбоме.",
    remedy: "Попробуйте ещё раз, повторное чтение часто помогает. Если ошибка повторяется, проверьте файл на NAS."
  },
  "unknown": {
    tone: "danger",
    actions: ["back"],
    title: "Экспорт остановлен",
    cause: (j) => "Экспорт остановлен на " + albumOrdinal(j) + " альбоме. Причина не распознана, журнал содержит подробности.",
    card: (j) => j.copied > 0
      ? "Скопированные " + albumsRu(j.copied) + " на карте целые, недописанный альбом не остался на ней частичными файлами."
      : "На карту ещё ничего не записано: остановилось на первом альбоме.",
    remedy: "Вернитесь к списку и запустите экспорт заново; если повторится, посмотрите журнал этой сессии."
  }
};

function qualityTag(a) {
  if (!a.lossless) return a.formats.includes(".mp3") ? "MP3 320" : "MP3";
  if (a.bits && a.samplerate) return a.bits + "/" + Math.round(a.samplerate / 1000);
  return "FLAC";
}

function cardMeta(a) {
  const parts = [
    a.year !== null ? String(a.year) : "\u2014",
    qualityTag(a),
    fmtBytesRU(a.size_bytes)
  ];
  return parts.join(" \u00b7 ");
}

const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[c]));

/* ---------- localStorage preference keys (see INTEGRATION.md) ---------- */
const STORE = {
  viewMode: "echo.viewMode",
  groupMode: "echo.groupMode"
};

function storeGet(key, fallback) {
  try { const v = localStorage.getItem(key); return v !== null ? JSON.parse(v) : fallback; } catch (e) { return fallback; }
}
function storeSet(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* storage unavailable in a blocked preview */ }
}

/* Review aids (state switcher, simulated failure, error cycling) are visible in
   the standalone mock and switched off by the Flask template in production. */
const DEV = window.MUSIC_EXPORT_DEV !== false;

/* Column widths live in CSS variables so the header and every row resize
   together; the choice is kept per browser. */
const COLUMN_VARS = { artist: "--col-artist", year: "--col-year", format: "--col-format",
                      tracks: "--col-tracks", size: "--col-size" };
const COLUMN_MIN = { artist: 80, year: 34, format: 60, tracks: 28, size: 52 };
const COLUMN_STORE = "mx.columnWidths";

const state = {
  view: "library",
  cardMounted: false,   /* unknown until /api/volumes answers */
  demo: false,
  viewMode: storeGet(STORE.viewMode, "list"),
  groupMode: storeGet(STORE.groupMode, "none"),
  /* collapse state is per grouping mode and lives in memory only: a reload starts fully collapsed */
  collapsed: { none: {}, artist: {}, year: {}, genre: {} },
  query: "",
  queryRaw: "",
  format: "all",
  yearFrom: "",
  yearTo: "",
  coverOnly: false,
  dupOnly: false,
  sort: "artist",
  sortDir: "asc",
  filtersOpen: false,
  terminalOpen: false,
  selection: new Set(),
  exportJob: null,
  confirm: null
};

const CATEGORIES = Array.from(new Set(ALBUMS.map((a) => a.category))).filter(Boolean).sort();

function filtered() {
  let rows = ALBUMS.filter((a) => {
    if (state.query) {
      const q = state.query.toLowerCase();
      if (!(a.artist.toLowerCase().includes(q) || a.display_title.toLowerCase().includes(q)
            || String(a.ost_group || "").toLowerCase().includes(q))) return false;
    }
    if (state.format === "lossless" && !a.lossless) return false;
    if (state.format === "lossy" && a.lossless) return false;
    if (state.yearFrom && String(a.year || "") < state.yearFrom) return false;
    if (state.yearTo && String(a.year || "") > state.yearTo) return false;
    if (state.coverOnly && !a.has_cover) return false;
    if (state.dupOnly && !a.dup_group) return false;
    return true;
  });
  const dir = state.sortDir === "desc" ? -1 : 1;
  rows.sort((x, y) => {
    let r = 0;
    if (state.sort === "year") r = (x.year || 0) - (y.year || 0);
    else if (state.sort === "size") r = x.size_bytes - y.size_bytes;
    else if (state.sort === "tracks") r = x.tracks - y.tracks;
    else if (state.sort === "title") r = x.display_title.localeCompare(y.display_title, "ru");
    else r = x.artist.localeCompare(y.artist, "ru") || x.display_title.localeCompare(y.display_title, "ru");
    if (!r) r = x.artist.localeCompare(y.artist, "ru") || x.display_title.localeCompare(y.display_title, "ru");
    return r * dir;
  });
  return rows;
}

function groupRows(rows) {
  if (state.groupMode === "none") {
    return [{ key: "all", label: null, count: rows.length, bytes: rows.reduce((s, a) => s + a.size_bytes, 0), rows }];
  }
  const groups = new Map();
  const labelOf = new Map();
  for (const a of rows) {
    let key, label;
    if (state.groupMode === "artist") { key = a.artist; label = a.artist; }
    else if (state.groupMode === "year") { key = String(a.year ?? ""); label = a.year !== null ? String(a.year) : "Без года"; }
    else if (state.groupMode === "genre") { key = a.genre || ""; label = a.genre || "Без жанра"; }
    else if (state.groupMode === "franchise") {
      if (a.ost_group && a.ost_game) {
        key = a.ost_group + "\u0001" + a.ost_game;
        /* the franchise prefix is repeated on every row of the group, so the
           header only needs franchise > game, not the Soundtracks level */
        label = a.ost_group + " \u203a " + a.ost_game;
      } else {
        key = a.ost_group || "";
        /* one collection per franchise: the top-level "Soundtracks" folder is
           the same for every row, so repeating it adds nothing */
        label = key || "Без франшизы";
      }
    }
    if (!groups.has(key)) { groups.set(key, []); labelOf.set(key, label); }
    groups.get(key).push(a);
  }
  let entries = Array.from(groups.entries());
  if (state.groupMode === "artist") {
    entries.sort((x, y) => x[0].localeCompare(y[0], "ru"));
  } else if (state.groupMode === "year") {
    entries.sort((x, y) => {
      if (x[0] === "") return 1;
      if (y[0] === "") return -1;
      return Number(y[0]) - Number(x[0]);
    });
  } else if (state.groupMode === "franchise") {
    entries.sort((x, y) => {
      if (x[0] === "") return 1;
      if (y[0] === "") return -1;
      return x[0].localeCompare(y[0], "ru");
    });
  } else if (state.groupMode === "genre") {
    entries.sort((x, y) => x[0].localeCompare(y[0], "ru"));
    const noGenreIdx = entries.findIndex((e) => e[0] === "");
    if (noGenreIdx !== -1) {
      const [noGenre] = entries.splice(noGenreIdx, 1);
      entries.push(noGenre);
    }
  }
  return entries.map((groupKey, i) => ({
    key: groupKey[0],
    label: labelOf.get(groupKey[0]),
    count: groupKey[1].length,
    bytes: groupKey[1].reduce((s, a) => s + a.size_bytes, 0),
    rows: groupKey[1]
  }));
}

/* The group key is also the natural sort column: grouping by year must not
   leave the list sorted by artist. */
function syncSortToGroup() {
  const map = { year: "year", artist: "artist", franchise: "artist", genre: "artist" };
  const key = map[state.groupMode];
  if (!key) return;
  if (state.sort !== key || (state.groupMode === "year" && state.sortDir !== "desc")) {
    state.sort = key;
    state.sortDir = state.groupMode === "year" ? "desc" : "asc";
  }
}

function isCollapsed(key) {
  /* without grouping there is a single pseudo-group that must never collapse */
  if (state.groupMode === "none") return false;
  const map = state.collapsed[state.groupMode] || {};
  return map[key] !== false;   /* groups start collapsed; only expanded ones are remembered */
}
function toggleCollapse(key) {
  const map = state.collapsed[state.groupMode] || (state.collapsed[state.groupMode] = {});
  map[key] = !(map[key] !== false);
  render();
}

function selectedBytes() { let n = 0; for (const p of state.selection) { const a = ALBUMS.find((x) => x.path === p); if (a) n += a.size_bytes; } return n; }

const ICON = {
  music: '<svg class="od-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M4 4v9h7"/><path d="M9 3v3l3 3"/></svg>',
  card: '<svg class="od-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><rect x="1.5" y="2.5" width="13" height="11" rx="2"/><path d="M1.5 7.5h13"/></svg>',
  search: '<svg class="od-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><circle cx="7" cy="7" r="4.5"/><path d="M10.5 10.5l3 3"/></svg>',
  filter: '<svg class="od-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M2 5h12M4 5v5M12 5v5"/><path d="M3 10l1.5 3M11 10l1.5 3"/></svg>',
  refresh: '<svg class="od-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><circle cx="8" cy="8" r="5"/><path d="M8 3v5l3 2"/></svg>',
  eject: '<svg class="od-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M3 4h10M3 4l-1.5 2M13 4l1.5 2"/><path d="M6 8v5M10 8v5"/><path d="M4 8v5"/></svg>',
  check: '<svg class="od-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M3 8.5l3.3 3.4L13 5"/></svg>',
  close: '<svg class="od-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8"/></svg>',
  alert: '<svg class="od-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M8 2.5l5 8.6H3z"/><path d="M8 11v3M8 5v1"/></svg>',
  dup: '<svg class="od-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><rect x="2" y="4" width="8" height="7" rx="1.5"/><rect x="6.5" y="1.5" width="8" height="7" rx="1.5"/></svg>',
  sort: '<svg class="od-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M3 6h10M5 3l3 3 3-3M5 13l3-3 3 3"/></svg>',
  export: '<svg class="od-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M4 10l4-4 4 4M8 4v7"/></svg>',
  disc: '<svg class="od-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><circle cx="8" cy="8" r="5"/><circle cx="8" cy="8" r="2.2"/></svg>',
  chevronDown: '<svg class="od-icon" viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M4 6.5l4 4 4-4"/></svg>',
  chevronRight: '<svg class="od-icon" viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M6.5 4l4 4-4 4"/></svg>',
  scan: '<svg class="od-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="M2 5.5V3h2.5M11.5 3H14v2.5M14 10.5V13h-2.5M4.5 13H2v-2.5"/><path d="M2 8h12"/></svg>',
  terminal: '<svg class="od-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><rect x="1.5" y="2.5" width="13" height="11" rx="2"/><path d="M4.5 6.5l2 2-2 2M8.5 10.5h3"/></svg>'
};

function confirmDialog(title, body, okLabel, onOk, onCancel, cancelLabel, destructive) {
  const dlg = $("#confirmDialog");
  $("#confirmTitle").textContent = title;
  $("#confirmBody").textContent = body;
  $("#confirmOk").textContent = okLabel || "OK";
  const cancelBtn = $("#confirmCancel");
  cancelBtn.textContent = cancelLabel || "Отмена";
  const okBtn = $("#confirmOk");
  okBtn.classList.toggle("btn-danger", !!destructive);
  okBtn.classList.toggle("btn-primary", !destructive);
  dlg.showModal();
  okBtn.focus();
  const close = () => { dlg.close(); okBtn.blur(); };
  let settled = false;
  const finish = (fn) => { if (settled) return; settled = true; close(); if (fn) fn(); };
  cancelBtn.onclick = () => finish(onCancel);
  okBtn.onclick = () => finish(onOk);
  dlg.oncancel = (ev) => { ev.preventDefault(); finish(onCancel); };
  dlg.onclose = () => { if (!settled) { settled = true; if (onCancel) onCancel(); } };
}

function updateHeader() {
  const stats = LIBRARY_TOTALS;
  $("#headerStats").innerHTML =
    stats.albums.toLocaleString("ru-RU") + " " + pluralRu(stats.albums, "альбом", "альбома", "альбомов") + " &middot; " +
    stats.files.toLocaleString("ru-RU") + " файлов &middot; " +
    fmtBytesRU(stats.bytes) + " &middot; обновлено 30.11.2026";
}

function updateBottomBar() {
  const n = state.selection.size;
  const el = $("#selectionStats");
  if (n === 0) { el.textContent = "Ничего не выбрано"; }
  else {
    const bytes = selectedBytes();
    const free = (state.volumeFree || 0) - bytes;
    const onCard = ALBUMS.filter((a) => state.selection.has(a.path) && a.on_card).length;
    let html = "Выбрано " + n + " &middot; " + fmtBytesRU(bytes);
    if (onCard) html += ' &middot; <span class="warn">' + onCard + " уже на карте, будут перезаписаны</span>";
    if (free < 0) html += ' &middot; <span class="err">не хватает ' + fmtBytesRU(-free) + "</span>";
    else html += ' &middot; <span class="ok">свободно после: ' + fmtBytesRU(free) + "</span>";
    el.innerHTML = html;
  }
  const busy = state.view === "exporting" || state.view === "preparing" || state.view === "scanning";
  const over = state.cardMounted && state.volumeFree > 0 && n > 0 && selectedBytes() > state.volumeFree;
  let why = "";
  if (!state.cardMounted) why = "карта не найдена";
  else if (n === 0) why = "ничего не выбрано";
  else if (busy) why = "экспорт уже идёт";
  else if (over) why = "не хватает места: нужно " + fmtBytesRU(selectedBytes()) + ", свободно " + fmtBytesRU(state.volumeFree);
  $("#exportBtn").disabled = !!why;
  $("#exportBtn").title = why;
  const hint = document.getElementById("exportHint");
  if (hint) hint.textContent = why && n > 0 ? "Экспорт недоступен: " + why : "";
  $("#exportBtn").textContent = state.view === "exporting" ? "Экспорт идёт" : "Экспорт";
  $("#ejectBtn").disabled = !state.cardMounted;
  const logToggle = $("#logToggle");
  const logLabel = $("#logToggleLabel");
  if (logToggle && logLabel) {
    const exporting = state.view === "exporting";
    logToggle.hidden = !exporting;
    if (exporting) {
      logToggle.setAttribute("aria-expanded", state.terminalOpen ? "true" : "false");
      logLabel.textContent = state.terminalOpen ? "Скрыть журнал" : "Показать журнал";
    }
  }
  updateVolumeSelect();
}

function updateVolumeSelect() {
  /* the only place that renders the volume picker: it reads the state the
     data layer fills in and never invents a size of its own */
  const sel = $("#volumeSelect");
  if (!sel) return;
  if (!state.volume) {
    sel.innerHTML = '<option value="">' +
      (state.view === "preparing" ? "Определяю карту…" : "Карта не найдена — вставьте microSD") +
      "</option>";
    sel.disabled = true;
    return;
  }
  const name = state.volumeName || String(state.volume).split("/").pop();
  sel.innerHTML = '<option value="' + esc(state.volume) + '">' + esc(name) + " · " +
    fmtBytesRU(state.volumeFree) + " свободно</option>";
  sel.disabled = false;
}

function artistInitials(artist, title) {
  const m = String(artist).trim().match(/[^\W\d_]/u);
  if (m) return m[0].toUpperCase();
  const ch = String(artist).trim()[0] || String(title).trim()[0] || "";
  return ch ? ch.toUpperCase() : "";
}

function coverTile(a) {
  const cls = a.has_cover ? "cover-tile has-cover" : "cover-tile";
  const art = a.has_cover
    ? '<img src="/api/cover?path=' + encodeURIComponent(a.path) + '&size=96" alt="" loading="lazy" onerror="this.remove()">'
    : "";
  return '<div class="' + cls + '" aria-hidden="true">' + art + ICON.disc + "</div>";
}

function cardCover(a) {
  if (a.has_cover) {
    const cls = "card-cover has-cover";
    const art = '<img src="/api/cover?path=' + encodeURIComponent(a.path) + '&size=320" alt="" loading="lazy" onerror="this.remove()">';
    return '<div class="' + cls + '" aria-hidden="true">' + art +
      '<span class="ph-init">' + esc(artistInitials(a.artist, a.display_title)) + "</span></div>";
  }
  return ('<div class="card-cover placeholder" aria-hidden="true">'
    + '<span class="ph-glyph">' + ICON.disc + "</span>"
    + '<span class="ph-init">' + esc(artistInitials(a.artist, a.display_title)) + "</span></div>");
}

function badges(a) {
  const out = [];
  if (a.on_card) out.push('<span class="badge badge-teal">На карте</span>');
  if (a.dup_group && a.best_edition) out.push('<span class="badge badge-accent">Лучшая</span>');
  if (a.dup_group && !a.best_edition && !a.lossless) out.push('<span class="badge badge-warn">MP3 дубль</span>');
  else if (a.dup_group) out.push('<span class="badge badge-warn">Дубль</span>');
  out.push('<span class="badge ' + (a.lossless ? "badge-flac" : "badge-mp3") + '">' + esc(qualityTag(a)) + "</span>");
  return out.join("");
}

function cornerMarks(a) {
  const out = [];
  if (a.on_card) out.push('<span class="corner-mark on-card">На карте</span>');
  if (a.dup_group && !a.best_edition && !a.lossless) out.push('<span class="corner-mark mp3-dup">MP3 дубль</span>');
  else if (a.dup_group && !a.best_edition) out.push('<span class="corner-mark mp3-dup">Дубль</span>');
  return out.join("");
}

function paintSelection() {
  /* toggling a row must not rebuild the list: covers would reload and the
     scroll position would jump, so only the marks are repainted */
  for (const node of document.querySelectorAll(".row[data-path], .card[data-path]")) {
    const on = state.selection.has(node.dataset.path);
    node.classList.toggle("selected", on);
    const box = node.querySelector('input[type="checkbox"]');
    if (box) box.checked = on;
  }
  for (const cb of document.querySelectorAll("[data-group-check]")) {
    const group = (lastGroups || []).find((g) => g.key === cb.dataset.groupCheck);
    if (!group) continue;
    const sel = groupSelection(group);
    cb.checked = sel.all;
    cb.indeterminate = !sel.all && sel.picked > 0;
  }
  updateBottomBar();
  const note = document.getElementById("visibleSelectedNote");
  if (note) {
    const visible = document.querySelectorAll(".row[data-path], .card[data-path]");
    const picked = [...visible].filter((n) => state.selection.has(n.dataset.path)).length;
    note.textContent = picked ? "выбрано " + picked + " из " + visible.length : "";
  }
}

function groupSelection(g) {
  const rows = g.rows || [];
  const picked = rows.filter((a) => state.selection.has(a.path)).length;
  return { total: rows.length, picked, all: rows.length > 0 && picked === rows.length };
}

function groupCheckHtml(g) {
  const sel = groupSelection(g);
  return (
    '<input type="checkbox" class="group-check" data-group-check="' + esc(g.key) + '"' +
      (sel.all ? " checked" : "") +
      ' aria-label="Выбрать всю группу ' + esc(g.label) + '"' +
      (sel.picked && !sel.all ? ' data-indeterminate="1"' : "") + ">"
  );
}

function groupHeaderHtml(g) {
  const collapsed = isCollapsed(g.key);
  const sel = groupSelection(g);
  const note = sel.picked ? '<span class="group-selected">выбрано ' + sel.picked + "</span>" : "";
  return (
    '<div class="group-header" data-group="' + esc(g.key) + '">' +
      groupCheckHtml(g) +
      '<button class="group-toggle" aria-label="' + (collapsed ? "Развернуть группу" : "Свернуть группу") + '" aria-expanded="' + (collapsed ? "false" : "true") + '">' + (collapsed ? ICON.chevronRight : ICON.chevronDown) + "</button>" +
      '<span class="group-name od-truncate">' + esc(g.label) + "</span>" +
      note +
      '<span class="group-count">' + albumsRu(g.count) + " &middot; " + fmtBytesRU(g.bytes) + "</span>" +
    "</div>"
  );
}

function cardGroupHeaderHtml(g) {
  const collapsed = isCollapsed(g.key);
  const sel = groupSelection(g);
  const note = sel.picked ? '<span class="group-selected">выбрано ' + sel.picked + "</span>" : "";
  return (
    '<div class="card-group-header" data-group="' + esc(g.key) + '">' +
      groupCheckHtml(g) +
      '<button class="group-toggle" aria-label="' + (collapsed ? "Развернуть группу" : "Свернуть группу") + '" aria-expanded="' + (collapsed ? "false" : "true") + '">' + (collapsed ? ICON.chevronRight : ICON.chevronDown) + "</button>" +
      '<span class="group-name od-truncate">' + esc(g.label) + "</span>" +
      note +
      '<span class="group-count">' + albumsRu(g.count) + " &middot; " + fmtBytesRU(g.bytes) + "</span>" +
    "</div>"
  );
}

function rowHtml(a, i) {
  const sel = state.selection.has(a.path) ? " selected" : "";
  const dim = a.on_card ? " dimmed" : "";
  return (
    '<div class="row' + sel + dim + '" tabindex="0" role="listitem" data-path="' + esc(a.path) + '" data-i="' + i + '">' +
      '<input type="checkbox" aria-label="Выбрать ' + esc(a.artist + " - " + a.display_title) + '"' + (sel ? " checked" : "") + ">" +
      coverTile(a) +
      '<div class="artist-cell">' + esc(a.subtitle || a.artist) + "</div>" +
      '<div class="title-cell" title="' + esc(a.raw) + '">' + esc(a.display_title) + "</div>" +
      '<div class="meta-cell">' +
        '<div class="year-cell">' + (a.year !== null ? a.year : "\u2014") + "</div>" +
        '<div class="tags-cell">' + badges(a) + "</div>" +
        '<div class="tracks-cell">' + a.tracks + "</div>" +
        '<div class="size-cell">' + esc(fmtBytesRU(a.size_bytes)) + "</div>" +
      "</div>" +
    "</div>"
  );
}

function cardHtml(a) {
  const sel = state.selection.has(a.path) ? " selected" : "";
  const dim = a.on_card ? " dimmed" : "";
  return (
    '<div class="card' + sel + dim + '" tabindex="0" role="listitem" data-path="' + esc(a.path) + '">' +
      '<div class="card-cover-wrap">' +
        cardCover(a) +
        '<input type="checkbox" class="card-check" aria-label="Выбрать ' + esc(a.artist + " - " + a.display_title) + '"' + (sel ? " checked" : "") + ">" +
        cornerMarks(a) +
      "</div>" +
      '<div class="card-body">' +
        '<div class="card-artist od-truncate">' + esc(a.subtitle || a.artist) + "</div>" +
        '<div class="card-title od-truncate" title="' + esc(a.raw) + '">' + esc(a.display_title) + "</div>" +
        '<div class="card-meta od-truncate">' + esc(cardMeta(a)) + "</div>" +
      "</div>" +
    "</div>"
  );
}

function viewNoCard() {
  return (
    '<div class="empty od-stack" role="status">' +
      ICON.card +
      '<h2>Вставьте microSD-карту Snowsky ECHO</h2>' +
      '<p>Съёмный том не смонтирован. Экспорт невозможен, пока diskutil не покажет том ECHO. Вставьте карту и нажмите «Обновить».</p>' +
      '<button class="btn btn-primary" type="button" id="noCardRefreshBtn">Проверить тома</button>' +
    "</div>"
  );
}

function sortHeader(key, label, cls) {
  const active = state.sort === key;
  const dir = state.sortDir === "asc" ? "ascending" : "descending";
  const arrow = active ? '<span class="arrow">' + (state.sortDir === "asc" ? "\u25B2" : "\u25BC") + "</span>" : "";
  const grip = COLUMN_VARS[key]
    ? '<span class="col-grip" data-col="' + key + '" title="Потяните, чтобы изменить ширину. Двойной клик — сброс"></span>'
    : "";
  return (
    '<button class="hdr-sort ' + cls + '" type="button" data-sort="' + key + '"' +
      (active ? ' data-active="true"' : "") + ' aria-sort="' + (active ? dir : "none") + '">' +
      label + arrow + grip +
    "</button>"
  );
}

function viewLibrary(rows) {
  const total = rows.length;
  const groups = groupRows(rows);
  lastGroups = groups;
  const filtersActive =
    (state.format !== "all" ? 1 : 0) +
    (state.yearFrom || state.yearTo ? 1 : 0) +
    (state.category ? 1 : 0) +
    (state.coverOnly ? 1 : 0) +
    (state.dupOnly ? 1 : 0) +
    (state.groupMode !== "none" ? 1 : 0);
  const visibleSelected = rows.filter((a) => state.selection.has(a.path)).length;
  const allVisible = rows.length > 0 && visibleSelected === rows.length;

  const over = state.cardMounted && state.volumeFree > 0 && selectedBytes() > state.volumeFree;
  let html =
    '<div class="od-stack">' +
      (over
        ? '<div class="space-warn" role="status"><strong>Не хватит места на карте.</strong> ' +
          "Нужно " + fmtBytesRU(selectedBytes()) + ", свободно " + fmtBytesRU(state.volumeFree) +
          ". Уменьшите выборку или освободите место на карте.</div>"
        : "") +
      '<div class="list-tools">' +
        '<div class="tools-main">' +
          '<div class="search-wrap od-field">' +
            '<label for="searchInput">Поиск</label>' +
            '<input type="search" id="searchInput" placeholder="артист или альбом" autocomplete="off" value="' + esc(state.queryRaw || state.query) + '">' +
          "</div>" +
          '<button class="btn filters-toggle" id="filtersToggle" type="button" aria-expanded="' + (state.filtersOpen ? "true" : "false") + '">' +
            ICON.filter + "Фильтры" + (filtersActive ? '<span class="count">' + filtersActive + "</span>" : "") +
          "</button>" +
        "</div>" +
        '<div class="filters-panel' + (state.filtersOpen ? " open" : "") + '" id="filtersPanel">' +
          '<div class="sheet-head"><span>Фильтры и вид</span><button class="btn btn-ghost-mini" id="filtersClose" type="button">Готово</button></div>' +
          '<div class="sheet-section">' +
            '<p class="sheet-section-title">Вид</p>' +
            '<div class="view-switch" role="group" aria-label="Режим просмотра">' +
              '<button type="button" data-view="list" aria-pressed="' + (state.viewMode === "list" ? "true" : "false") + '">Список</button>' +
              '<button type="button" data-view="cards" aria-pressed="' + (state.viewMode === "cards" ? "true" : "false") + '">Карточки</button>' +
              '<button type="button" data-view="card" aria-pressed="false" title="Что уже лежит на карте">Карта</button>' +
            "</div>" +
            '<select class="select-compact" id="groupSelect" aria-label="Группировка" style="max-width:170px">' +
              '<option value="none"' + (state.groupMode === "none" ? " selected" : "") + '>Без группировки</option>' +
              '<option value="artist"' + (state.groupMode === "artist" ? " selected" : "") + '>По исполнителю</option>' +
              '<option value="year"' + (state.groupMode === "year" ? " selected" : "") + '>По году</option>' +
              '<option value="genre"' + (state.groupMode === "genre" ? " selected" : "") + '>По жанру</option>' +
            '<option value="franchise"' + (state.groupMode === "franchise" ? " selected" : "") + '>По франшизе</option>' +
            "</select>" +
          "</div>" +
          '<div class="sheet-section">' +
            '<p class="sheet-section-title">Формат</p>' +
            '<div class="od-rail chip-rail" style="flex:1 1 auto; --od-rail-pad:0" role="group" aria-label="Формат">' +
              '<button class="chip" data-chip="all" aria-pressed="' + (state.format === "all" ? "true" : "false") + '">Все</button>' +
              '<button class="chip" data-chip="lossless" aria-pressed="' + (state.format === "lossless" ? "true" : "false") + '">Lossless</button>' +
              '<button class="chip" data-chip="lossy" aria-pressed="' + (state.format === "lossy" ? "true" : "false") + '">Lossy</button>' +
            "</div>" +
          "</div>" +
          '<div class="sheet-section">' +
            '<p class="sheet-section-title">Год</p>' +
            '<div class="year-range od-row">' +
              '<label><span>с</span><input type="number" id="yearFromInput" min="1980" max="2030" placeholder="1980" value="' + esc(state.yearFrom) + '"></label>' +
              '<label><span>по</span><input type="number" id="yearToInput" min="1980" max="2030" placeholder="2030" value="' + esc(state.yearTo) + '"></label>' +
            "</div>" +
          "</div>" +
          '<div class="sheet-section">' +
            '<p class="sheet-section-title">Прочее</p>' +
            '<select class="select-compact" id="categorySelect" style="max-width:170px"><option value="">Любая категория</option>' +
              CATEGORIES.map((c) => '<option value="' + esc(c) + '"' + (state.category === c ? " selected" : "") + ">" + esc(c) + "</option>").join("") +
            "</select>" +
            '<label class="checkbox-label"><input type="checkbox" id="coverOnlyCheck"' + (state.coverOnly ? " checked" : "") + '> с обложкой</label>' +
            '<label class="checkbox-label"><input type="checkbox" id="dupOnlyCheck"' + (state.dupOnly ? " checked" : "") + '> только дубликаты</label>' +
            '<select class="select-compact sort-only-narrow" id="sortSelect" aria-label="Сортировка" style="max-width:160px">' +
              '<option value="artist"' + (state.sort === "artist" ? " selected" : "") + '>по артисту</option>' +
              '<option value="title"' + (state.sort === "title" ? " selected" : "") + '>по альбому</option>' +
              '<option value="year"' + (state.sort === "year" ? " selected" : "") + '>по году</option>' +
              '<option value="size"' + (state.sort === "size" ? " selected" : "") + '>по размеру</option>' +
              '<option value="tracks"' + (state.sort === "tracks" ? " selected" : "") + '>по числу треков</option>' +
            "</select>" +
            '<label class="checkbox-label" id="selectVisibleWrap"><input type="checkbox" id="selectVisibleCheck"' + (allVisible ? " checked" : "") + '> выбрать видимые' + (rows.length ? " (" + rows.length + ")" : "") + "</label>" +
            (visibleSelected ? '<span class="progress-sub" id="visibleSelectedNote">выбрано ' + visibleSelected + " из " + rows.length + "</span>" : "") +
          "</div>" +
          '<div class="sheet-actions">' +
            '<button class="btn btn-ghost-mini" id="filtersResetBtn" type="button">Сбросить</button>' +
            '<button class="btn btn-primary" id="filtersApplyBtn" type="button">Применить</button>' +
          "</div>" +
        "</div>" +
      "</div>" +
      (state.filtersOpen ? '<div class="sheet-backdrop open" id="sheetBackdrop"></div>' : "");

  if (state.viewMode === "cards") {
    html += '<div class="cards-grid od-grid" role="list" aria-label="Альбомы" style="--od-gap:10px">';
    for (const g of groups) {
      if (g.label !== null) html += cardGroupHeaderHtml(g);
      if (!isCollapsed(g.key)) {
        html += g.rows.map(cardHtml).join("");
      }
    }
    html += "</div>";
  } else {
    html += '<div class="list od-stack" role="list" aria-label="Альбомы">' +
      '<div class="list-header">' +
        '<span class="hdr-check"></span>' +
        '<span class="hdr-cover"></span>' +
        sortHeader("artist", state.groupMode === "franchise" ? "Коллекция" : "Артист", "hdr-artist") +
        sortHeader("title", "Альбом", "hdr-title") +
        '<span class="hdr-meta">' +
          sortHeader("year", "Год", "hdr-year") +
          '<span class="hdr-format">Формат<span class="col-grip" data-col="format"' +
            ' title="Потяните, чтобы изменить ширину. Двойной клик — сброс"></span></span>' +
          sortHeader("tracks", "Тр.", "hdr-tracks") +
          sortHeader("size", "Размер", "hdr-size") +
        "</span>" +
      "</div>";
    for (const g of groups) {
      if (g.label !== null) html += groupHeaderHtml(g);
      if (!isCollapsed(g.key)) {
        html += g.rows.map(rowHtml).join("");
      }
    }
    html += "</div>";
  }

  if (total >= 600) {
    html += '<p class="od-field" style="font-size:12px;color:var(--text-3)">Показаны первые 600 из ' + total + ' видимых. Сузьте фильтры, чтобы увидеть остальное.</p>';
  }
  if (total === 0) {
    html += '<div class="empty od-stack" role="status"><h2>Ничего не найдено</h2><p>Сбросьте фильтры или измените запрос.</p></div>';
  }
  html += "</div>";
  return html;
}

const STAGE_LABEL = { checking: "Проверка карты", copying: "Копирование", chmod: "Права", fat: "FAT-порядок", covers: "Обложки", cleanup: "Очистка" };

function clockOf(epochSeconds) {
  return new Date(epochSeconds * 1000).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
}

/* Countdown for the whole job: copy plus the fix-ups that follow it. */
function etaLine(job) {
  if (!job) return "";
  const stage = job.stage || "copying";
  const totalBytes = job.total_bytes || 0;
  const doneBytes = job.done_bytes || 0;
  if (totalBytes > 0 && doneBytes >= totalBytes && (stage === "chmod" || stage === "fat" || stage === "covers" || stage === "cleanup")) {
    const at = job.eta_at ? " · готово к " + clockOf(job.eta_at) : "";
    return STAGE_LABEL[stage] + at;
  }
  if (!job.eta_at) return "считаю…";
  const left = Math.max(0, Math.round(job.eta_at - Date.now() / 1000));
  const clock = clockOf(job.eta_at);
  if (left <= 0) return "завершаю · около " + clock;
  const h = Math.floor(left / 3600), m = Math.floor((left % 3600) / 60), sec = left % 60;
  const parts = h ? h + " ч " + m + " мин" : m ? m + " мин " + sec + " с" : sec + " с";
  return "осталось ~" + parts + " · готово к " + clock;
}

let etaTimer = null;
function startEtaTicker() {
  if (etaTimer) return;
  etaTimer = setInterval(() => {
    const el = document.getElementById("etaText");
    if (!el) { stopEtaTicker(); return; }
    el.textContent = etaLine(state.exportJob);
  }, 1000);
}
function stopEtaTicker() {
  if (etaTimer) { clearInterval(etaTimer); etaTimer = null; }
}

function stageChips(labels, activeIdx) {
  return (
    '<div class="stage-list" role="list">' +
    labels.map((l, i) => {
      const cls = i < activeIdx ? "stage-chip done" : i === activeIdx ? "stage-chip active" : "stage-chip";
      return (i > 0 ? '<span class="stage-conn' + (i <= activeIdx ? " done" : "") + '" aria-hidden="true"></span>' : "") +
        '<span class="' + cls + '" role="listitem"><span class="dot"></span>' + l + "</span>";
    }).join("") +
    "</div>"
  );
}

function viewPreparing() {
  const pct = 62;
  return (
    '<div class="od-stack">' +
      '<h2 style="font-size:20px;font-weight:600;margin:0">Готовлю библиотеку</h2>' +
      '<p class="progress-sub" style="margin:0">Читаю манифест с NAS, сверяю с картой и строю индексы для поиска. Займёт пару секунд.</p>' +
      stageChips(["Чтение манифеста", "Сверка с картой", "Индексы"], 1) +
      '<div class="progress-head">' +
        '<div class="progress-big">' + pct + "%</div>" +
        '<div class="eta">осталось ~2 с</div>' +
      "</div>" +
      '<div class="progress-track"><div class="progress-fill" style="width:' + pct + '%"></div></div>' +
      '<div class="current-item">' +
        '<div class="ci-title">12 616 файлов, 1 239 альбомов</div>' +
        '<div class="ci-sub">манифест от 30.11.2026, 18:02 &middot; 271 ГБ &middot; читаю блок 39 из 63</div>' +
      "</div>" +
      '<div class="od-row">' +
        '<button class="btn" type="button" id="backToLibraryBtn">Остановить</button>' +
      "</div>" +
    "</div>"
  );
}

function viewScanning() {
  const pct = 42;
  return (
    '<div class="od-stack">' +
      '<h2 style="font-size:20px;font-weight:600;margin:0">Сканирую карту ECHO</h2>' +
      '<p class="progress-sub" style="margin:0">Читаю каталоги на карте и сопоставляю их с библиотекой, чтобы не копировать лишний раз.</p>' +
      stageChips(["Каталоги карты", "Сопоставление", "Проверка имён"], 1) +
      '<div class="progress-head">' +
        '<div class="progress-big">1 780 <span style="font-size:14px;color:var(--text-2)">из 4 260 файлов</span></div>' +
        '<div class="eta">осталось ~3 с</div>' +
      "</div>" +
      '<div class="progress-track"><div class="progress-fill" style="width:' + pct + '%"></div></div>' +
      '<div class="current-item">' +
        '<div class="ci-title">Gidge / New Light (2020)</div>' +
        '<div class="ci-sub">51 альбом сопоставлен &middot; 3 нет в библиотеке &middot; 86 ГБ занято</div>' +
      "</div>" +
      '<div class="od-row">' +
        '<button class="btn" type="button" id="backToLibraryBtn">Остановить</button>' +
      "</div>" +
    "</div>"
  );
}

function viewExporting() {
  const job = state.exportJob;
  const totalBytes = job.albums.reduce((a, x) => a + x.size_bytes, 0);
  const doneBytes = job.albums.reduce(
    (a, x) => a + (x.state === "done" ? x.size_bytes : Math.min(x.bytes_copied || 0, x.size_bytes)), 0);
  const pct = totalBytes ? Math.min(100, Math.round((doneBytes / totalBytes) * 100)) : 0;
  const speed = job.speed_bps || 0;
  const etaSec = speed > 0 ? Math.max(0, Math.round((totalBytes - doneBytes) / speed)) : null;
  const eta = doneBytes >= totalBytes && totalBytes > 0 ? "обрабатываю карту…"
    : etaSec === null ? "считаю…"
    : etaSec >= 60 ? Math.floor(etaSec / 60) + " мин " + (etaSec % 60) + " с" : etaSec + " с";
  const active = job.albums.find((x) => x.state === "copying" || x.state === "sorting") ||
                 job.albums.find((x) => x.state === "pending");
  const activeIdx = active ? job.albums.indexOf(active) : job.albums.length;
  const STAGE_INDEX = { checking: 0, copying: 1, chmod: 2, fat: 3, covers: 4, cleanup: 5, done: 6 };
  const stageIdx = STAGE_INDEX[job.stage] !== undefined ? Math.min(5, STAGE_INDEX[job.stage])
    : (active && active.state === "sorting" ? 3 : 1);

  let current = "";
  if (active) {
    const part = active.size_bytes ? Math.min(1, (active.bytes_copied || 0) / active.size_bytes) : 0;
    const track = Math.max(1, Math.min(active.tracks, Math.ceil(part * active.tracks)));
    current =
      '<div class="current-item">' +
        '<div class="ci-title">' + esc(active.artist + " \u2014 " + active.display_title) + "</div>" +
        '<div class="ci-sub">' +
          (active.state === "sorting"
            ? "FAT-порядок и очистка от macOS-мусора"
            : "трек " + track + " из " + active.tracks + " &middot; " + fmtBytesRU(active.bytes_copied || 0) + " из " + fmtBytesRU(active.size_bytes)) +
        "</div>" +
        (active.file ? '<div class="ci-file od-truncate" title="' + esc(active.file) + '">' + esc(active.file) + "</div>" : "") +
        '<div class="ci-track"><div class="progress-fill" style="width:' + Math.round(part * 100) + '%"></div></div>' +
      "</div>";
  }

  const labels = { pending: "ожидает", copying: "копируется", sorting: "FAT-порядок", done: "готово", skipped: "пропущен", error: "ошибка" };
  let rowsHtml = "";
  for (const x of job.albums) {
    const stepCls = "album-step od-row" + (x.state === "done" ? " done" : "") + (x === active ? " active" : "");
    rowsHtml +=
      '<div class="' + stepCls + '">' +
        '<span class="state-mark ' + x.state + '"></span>' +
        '<span class="od-truncate">' + esc(x.artist + " - " + x.display_title) + "</span>" +
        '<span class="od-nowrap" style="font:12px var(--mono);color:var(--text-2)">' + esc(fmtBytesRU(x.state === "done" ? x.size_bytes : x.bytes_copied || 0)) + "</span>" +
        '<span class="od-nowrap" style="font:12px var(--mono);color:var(--text-2);text-align:right">' + labels[x.state] + "</span>" +
      "</div>";
  }

  let logHtml = "";
  if (state.terminalOpen && job.log) {
    for (const l of job.log) logHtml += esc(l.t) + "\n";
  }

  const statusText = job.copied + " из " + job.total + " альбомов · " + fmtBytesRU(doneBytes) + " из " + fmtBytesRU(totalBytes);

  return (
    '<div class="export-action-row">' +
      '<span class="export-status-line">' + statusText + '</span>' +
      '<span class="export-actions">' +
        (DEV ? '<button class="btn btn-ghost-mini" type="button" id="simulateErrorBtn">' +
          ICON.terminal + '<span class="simulate-wide">Сымитировать ошибку</span>' +
          '<span class="simulate-narrow">Ошибка</span>' +
        '</button>' : "") +
        '<button class="btn btn-danger" type="button" id="cancelExportBtn">' +
          '<span class="cancel-wide">Отменить экспорт</span>' +
          '<span class="cancel-narrow">Отменить</span>' +
        '</button>' +
      '</span>' +
    '</div>' +
    '<div class="od-stack export-view-body">' +
      '<h2 style="font-size:20px;font-weight:600;margin:0">Экспорт на карту ECHO</h2>' +
      stageChips(["Проверка карты", "Копирование", "Права", "FAT-порядок", "Обложки", "Очистка"], stageIdx) +
      '<div class="progress-head">' +
        '<div class="progress-big">' + job.copied + ' <span style="font-size:14px;color:var(--text-2)">из ' + job.total + " альбомов</span></div>" +
        '<div class="eta">' + fmtBytesRU(doneBytes) + " из " + fmtBytesRU(totalBytes) +
          (speed > 0 ? " &middot; " + fmtBytesRU(speed) + "/с" : "") +
          " &middot; <span id=\"etaText\">" + etaLine(job) + "</span></div>" +
      "</div>" +
      '<div class="progress-track"><div class="progress-fill" style="width:' + pct + '%"></div></div>' +
      current +
      '<div class="od-stack queue">' + rowsHtml + "</div>" +
      (state.terminalOpen ? '<div class="terminal" id="logBox">' + logHtml + "</div>" : "") +
    "</div>"
  );
}

function viewDone() {
  const job = state.exportJob;
  const copied = job.copied || 0;
  const total = job.total || 0;
  const errors = job.errors || 0;
  const bytes = job.done_bytes || job.albums.reduce((a, x) => a + (x.size_bytes || 0), 0);
  const errColor = errors ? "var(--danger)" : "var(--text)";
  const seconds = job.started && job.finished ? Math.max(1, Math.round(job.finished - job.started)) : null;
  const duration = seconds === null ? "—"
    : seconds >= 60 ? Math.floor(seconds / 60) + " мин " + (seconds % 60) + " с" : seconds + " с";
  const onCard = job.albums.filter((x) => x.on_card).length;
  return (
    '<div class="od-stack">' +
      '<h2 style="font-size:20px;font-weight:600;margin:0">Экспорт завершён</h2>' +
      '<div class="summary-grid od-grid" style="--od-cols:auto">' +
        '<div class="summary-stat"><div class="num" style="color:var(--success)">' + copied + "</div><div class=\"cap\">скопировано из " + total + "</div></div>" +
        '<div class="summary-stat"><div class="num" style="color:' + errColor + '">' + errors + '</div><div class="cap">' + pluralRu(errors, "ошибка", "ошибки", "ошибок") + "</div></div>" +
        '<div class="summary-stat"><div class="num">' + fmtBytesRU(bytes) + "</div><div class=\"cap\">объём</div></div>" +
        '<div class="summary-stat"><div class="num">' + duration + "</div><div class=\"cap\">заняло</div></div>" +
      "</div>" +
      '<p style="font-size:13px;color:var(--text-2)">FAT-порядок исправлен, macOS-мусор удалён.' +
        (onCard ? " " + onCard + " альбомов уже были на карте и перезаписаны." : "") +
        " Ничего не удалено.</p>" +
      '<div class="od-row">' +
        '<button class="btn" type="button" id="newExportBtn">Новый экспорт</button>' +
        '<button class="btn btn-primary" type="button" id="ejectAfterDoneBtn">Извлечь карту</button>' +
      "</div>" +
    "</div>"
  );
}

function viewError() {
  const job = state.exportJob || { copied: 0, total: 0, albums: [], errorCode: "unknown" };
  const code = ERROR_CODES.indexOf(job.errorCode) !== -1 ? job.errorCode : "unknown";
  const e = ERROR_MAP[code];

  const actionButtons = e.actions.map(function (a) {
    if (a === "retry") return '<button class="btn btn-primary" type="button" id="retryExportBtn">Повторить</button>';
    if (a === "skip") return '<button class="btn" type="button" id="skipAlbumBtn">Пропустить и продолжить</button>';
    return '<button class="btn" type="button" id="backToLibraryBtn">Вернуться к списку</button>';
  }).join("");

  return (
    '<div class="od-stack">' +
      '<div class="error-box' + (e.tone === "warning" ? " warn" : "") + '">' +
        '<h3>' + esc(e.title) + '</h3>' +
        '<p class="error-cause">' + esc(e.cause(job)) + '</p>' +
        '<p class="error-label">Что с картой</p>' +
        '<p class="error-card">' + esc(e.card(job)) + '</p>' +
        '<p class="error-label">Что делать</p>' +
        '<p class="error-remedy">' + esc(typeof e.remedy === "function" ? e.remedy(job) : e.remedy) + '</p>' +
      '</div>' +
      '<div class="od-row error-actions">' + actionButtons + '</div>' +
      (DEV ? '<div class="od-row error-review" data-review-only>' +
        '<span class="switcher-hint">обзор прототипа</span>' +
        '<button class="btn btn-ghost-mini" type="button" id="cycleErrorBtn">Показать другую ошибку</button>' +
      '</div>' : "") +
    '</div>'
  );
}

let lastRenderedView = null;
let lastGroups = [];

function render() {
  const viewEl = $("#view");
  const active = document.activeElement;
  const focusInfo = active && active.id && (active.tagName === "INPUT" || active.tagName === "SELECT")
    ? { id: active.id, start: active.selectionStart, end: active.selectionEnd }
    : null;
  const rows = filtered();
  const scroller = document.querySelector("main.od-scroll");
  const logEl = document.querySelector("#logBox");
  if (logEl) {
    state.logScroll = logEl.scrollTop;
    state.logAtBottom = logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 12;
  }
  const keepScroll = scroller && lastRenderedView === state.view ? scroller.scrollTop : 0;

  /* drop only paths that left the library; a filter must not eat the selection */
  const knownPaths = new Set(ALBUMS.map((a) => a.path));
  for (const p of Array.from(state.selection)) if (!knownPaths.has(p)) state.selection.delete(p);

  switch (state.view) {
    case "no-card": viewEl.innerHTML = viewNoCard(); break;
    case "preparing": viewEl.innerHTML = viewPreparing(); break;
    case "scanning": viewEl.innerHTML = viewScanning(); break;
    case "exporting": viewEl.innerHTML = viewExporting(); break;
    case "done": viewEl.innerHTML = viewDone(); break;
    case "error": viewEl.innerHTML = viewError(); break;
    default: viewEl.innerHTML = viewLibrary(rows);
  }
  updateBottomBar();
  bindView(viewEl);
  if (state.view === "exporting") startEtaTicker(); else stopEtaTicker();
  if (scroller) scroller.scrollTop = keepScroll;
  const logNew = document.querySelector("#logBox");
  if (logNew) {
    logNew.scrollTop = state.logAtBottom === false ? (state.logScroll || 0) : logNew.scrollHeight;
    logNew.addEventListener("scroll", () => {
      state.logScroll = logNew.scrollTop;
      state.logAtBottom = logNew.scrollHeight - logNew.scrollTop - logNew.clientHeight < 12;
    });
  }
  lastRenderedView = state.view;
  const sv = document.getElementById("selectVisibleCheck");
  if (sv) {
    const rows = filtered();
    const picked = rows.filter((a) => state.selection.has(a.path)).length;
    sv.indeterminate = picked > 0 && picked < rows.length;
  }
  if (!render._sorted) { syncSortToGroup(); render._sorted = true; }
  storeSet(STORE.viewMode, state.viewMode);
  storeSet(STORE.groupMode, state.groupMode);

  if (focusInfo) {
    const el = document.getElementById(focusInfo.id);
    if (el && (el.tagName === "INPUT" || el.tagName === "SELECT")) {
      el.focus({ preventScroll: true });
      /* a fresh input selects its whole value on focus; put the caret back */
      if (el.setSelectionRange && focusInfo.start !== null && focusInfo.start !== undefined) {
        try { el.setSelectionRange(focusInfo.start, focusInfo.end); } catch (e) {}
      }
    }
  }
}

function bindView(root) {
  root.querySelectorAll(".row, .card").forEach((el) => {
    const path = el.dataset.path;
    const cb = el.querySelector('input[type="checkbox"]');
    const toggle = () => {
      if (state.selection.has(path)) state.selection.delete(path);
      else state.selection.add(path);
      paintSelection();
    };
    el.addEventListener("click", () => toggle());
    el.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); toggle(); }
    });
  });

  root.querySelectorAll("[data-group]").forEach((h) => {
    if (h._bound) return;
    h._bound = true;
    h.addEventListener("click", (ev) => {
      if (ev.target.closest(".group-check")) return;   /* selection, not collapse */
      toggleCollapse(h.dataset.group);
    });
  });

  /* tri-state checkbox in a group header: select or clear the whole group */
  root.querySelectorAll("[data-group-check]").forEach((cb) => {
    const key = cb.dataset.groupCheck;
    if (cb.dataset.indeterminate === "1") cb.indeterminate = true;
    if (cb._bound) return;
    cb._bound = true;
    cb.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const group = (lastGroups || []).find((g) => g.key === key);
      if (!group) return;
      const sel = groupSelection(group);
      if (sel.all) group.rows.forEach((a) => state.selection.delete(a.path));
      else group.rows.forEach((a) => state.selection.add(a.path));
      render();
    });
  });

  const searchIn = root.querySelector("#searchInput");
  if (searchIn && !searchIn._bound) {
    searchIn._bound = true;
    let timer = null;
    searchIn.addEventListener("input", (e) => {
      state.queryRaw = e.target.value;
      state.query = e.target.value.trim();
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => { timer = null; render(); }, 70);
    });
  }
  root.querySelectorAll("[data-chip]").forEach((b) => {
    if (!b._bound) { b._bound = true; b.addEventListener("click", () => { state.format = b.dataset.chip; render(); }); }
  });
  root.querySelectorAll("[data-view]").forEach((b) => {
    /* «Карта» opens the card overlay, it is not a view mode */
    if (b.dataset.view === "card") return;
    if (!b._bound) { b._bound = true; b.addEventListener("click", () => { state.viewMode = b.dataset.view; render(); }); }
  });
  const grp = root.querySelector("#groupSelect");
  if (grp && !grp._bound) {
    grp._bound = true;
    grp.addEventListener("change", (e) => {
      state.groupMode = e.target.value;
      syncSortToGroup();
      render();
    });
  }
  const yf = root.querySelector("#yearFromInput");
  if (yf && !yf._bound) { yf._bound = true; yf.addEventListener("change", (e) => { state.yearFrom = e.target.value.trim(); render(); }); }
  const yt = root.querySelector("#yearToInput");
  if (yt && !yt._bound) { yt._bound = true; yt.addEventListener("change", (e) => { state.yearTo = e.target.value.trim(); render(); }); }
  const cat = root.querySelector("#categorySelect");
  if (cat && !cat._bound) { cat._bound = true; cat.addEventListener("change", (e) => { state.category = e.target.value; render(); }); }
  const cov = root.querySelector("#coverOnlyCheck");
  if (cov && !cov._bound) { cov._bound = true; cov.addEventListener("change", (e) => { state.coverOnly = e.target.checked; render(); }); }
  const dup = root.querySelector("#dupOnlyCheck");
  if (dup && !dup._bound) { dup._bound = true; dup.addEventListener("change", (e) => { state.dupOnly = e.target.checked; render(); }); }
  const sortSel = root.querySelector("#sortSelect");
  if (sortSel && !sortSel._bound) { sortSel._bound = true; sortSel.addEventListener("change", (e) => { state.sort = e.target.value; render(); }); }
  const vis = root.querySelector("#selectVisibleCheck");
  if (vis && !vis._bound) { vis._bound = true; vis.addEventListener("change", (e) => { selectVisible(e.target.checked); }); }

  const exportBtn = $("#exportBtn");
  if (exportBtn && !exportBtn._bound) { exportBtn._bound = true; exportBtn.addEventListener("click", startExport); }
  const cancelBtn = root.querySelector("#cancelExportBtn");
  if (cancelBtn && !cancelBtn._bound) { cancelBtn._bound = true; cancelBtn.addEventListener("click", cancelExport); }
  const errBtn = root.querySelector("#simulateErrorBtn");
  if (errBtn && !errBtn._bound) { errBtn._bound = true; errBtn.addEventListener("click", () => { const job = state.exportJob; if (job) { job.errorCode = job.errorCode || "card-removed"; pauseJob(); } state.view = "error"; render(); }); }
  const retryBtn = root.querySelector("#retryExportBtn");
  if (retryBtn && !retryBtn._bound) { retryBtn._bound = true; retryBtn.addEventListener("click", startExport); }
  const skipBtn = root.querySelector("#skipAlbumBtn");
  if (skipBtn && !skipBtn._bound) { skipBtn._bound = true; skipBtn.addEventListener("click", skipFailedAlbum); }
  const cycleBtn = root.querySelector("#cycleErrorBtn");
  if (cycleBtn && !cycleBtn._bound) { cycleBtn._bound = true; cycleBtn.addEventListener("click", () => { const job = state.exportJob; if (!job) return; const idx = ERROR_CODES.indexOf(job.errorCode || "unknown"); job.errorCode = ERROR_CODES[(idx + 1) % ERROR_CODES.length]; render(); }); }
  const backBtn = root.querySelector("#backToLibraryBtn");
  if (backBtn && !backBtn._bound) { backBtn._bound = true; backBtn.addEventListener("click", () => { state.view = "library"; state.exportJob = null; render(); }); }
  const newBtn = root.querySelector("#newExportBtn");
  if (newBtn && !newBtn._bound) { newBtn._bound = true; newBtn.addEventListener("click", () => { state.view = "library"; state.exportJob = null; state.selection.clear(); render(); }); }
  const ejectDone = root.querySelector("#ejectAfterDoneBtn");
  if (ejectDone && !ejectDone._bound) { ejectDone._bound = true; ejectDone.addEventListener("click", ejectCard); }
  const noCardBtn = root.querySelector("#noCardRefreshBtn");
  if (noCardBtn && !noCardBtn._bound) { noCardBtn._bound = true; noCardBtn.addEventListener("click", refreshVolumes); }

  const ft = root.querySelector("#filtersToggle");
  if (ft && !ft._bound) { ft._bound = true; ft.addEventListener("click", () => { state.filtersOpen = !state.filtersOpen; render(); }); }
  const fc = root.querySelector("#filtersClose");
  if (fc && !fc._bound) { fc._bound = true; fc.addEventListener("click", () => { state.filtersOpen = false; render(); }); }
  const fr = root.querySelector("#filtersResetBtn");
  if (fr && !fr._bound) { fr._bound = true; fr.addEventListener("click", resetFilters); }
  const fa = root.querySelector("#filtersApplyBtn");
  if (fa && !fa._bound) { fa._bound = true; fa.addEventListener("click", applyFilters); }
  const bd = root.querySelector("#sheetBackdrop");
  if (bd && !bd._bound) { bd._bound = true; bd.addEventListener("click", () => { state.filtersOpen = false; render(); }); }

  root.querySelectorAll(".hdr-sort").forEach((b) => {
    if (!b._bound) {
      b._bound = true;
      b.addEventListener("click", (event) => {
        if (event.target.closest(".col-grip")) return;
        const key = b.dataset.sort;
        if (state.sort === key) state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
        else { state.sort = key; state.sortDir = (key === "size" || key === "year" || key === "tracks") ? "desc" : "asc"; }
        render();
      });
    }
  });

  const lt = $("#logToggle");
  if (lt && !lt._bound) { lt._bound = true; lt.addEventListener("click", () => { state.terminalOpen = !state.terminalOpen; render(); }); }
}

function columnWidth(name) {
  const value = getComputedStyle(document.documentElement).getPropertyValue(COLUMN_VARS[name]);
  return parseFloat(value) || 0;
}

function applyColumnWidths() {
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(COLUMN_STORE) || "{}"); } catch (error) { saved = {}; }
  for (const name of Object.keys(COLUMN_VARS)) {
    const width = Number(saved[name]);
    if (width >= COLUMN_MIN[name]) document.documentElement.style.setProperty(COLUMN_VARS[name], width + "px");
  }
}

function saveColumnWidths() {
  const saved = {};
  for (const name of Object.keys(COLUMN_VARS)) saved[name] = Math.round(columnWidth(name));
  localStorage.setItem(COLUMN_STORE, JSON.stringify(saved));
}

document.addEventListener("pointerdown", (event) => {
  const grip = event.target.closest(".col-grip");
  if (!grip || !COLUMN_VARS[grip.dataset.col]) return;
  event.preventDefault();
  const name = grip.dataset.col;
  const startX = event.clientX;
  const startWidth = columnWidth(name);
  grip.classList.add("dragging");
  const move = (moveEvent) => {
    const width = Math.max(COLUMN_MIN[name], Math.round(startWidth + moveEvent.clientX - startX));
    document.documentElement.style.setProperty(COLUMN_VARS[name], width + "px");
  };
  const stop = () => {
    grip.classList.remove("dragging");
    document.removeEventListener("pointermove", move);
    document.removeEventListener("pointerup", stop);
    document.removeEventListener("pointercancel", stop);
    saveColumnWidths();
  };
  document.addEventListener("pointermove", move);
  document.addEventListener("pointerup", stop);
  document.addEventListener("pointercancel", stop);
});

document.addEventListener("dblclick", (event) => {
  const grip = event.target.closest(".col-grip");
  if (!grip || !COLUMN_VARS[grip.dataset.col]) return;
  document.documentElement.style.removeProperty(COLUMN_VARS[grip.dataset.col]);
  saveColumnWidths();
});

applyColumnWidths();

function selectVisible(checked) {
  const rows = filtered();
  if (checked) { for (const a of rows) state.selection.add(a.path); }
  else { for (const a of rows) state.selection.delete(a.path); }
  render();
}

function resetFilters() {
  state.query = "";
  state.format = "all";
  state.yearFrom = "";
  state.yearTo = "";
  state.category = "";
  state.coverOnly = false;
  state.dupOnly = false;
  render();
}

function applyFilters() {
  state.filtersOpen = false;
  render();
}

function startExport() {
  const paths = Array.from(state.selection);
  if (!paths.length) return;
  if (state.demo) { beginJob(paths); return; }
  const onCard = ALBUMS.filter((a) => state.selection.has(a.path) && a.on_card);
  if (onCard.length) {
    confirmDialog(
      "Перезапись на карте",
      onCard.length + " выбранных альбомов уже на карте и будут перезаписаны (альбомы на карте не удаляются). Продолжить?",
      "Перезаписать",
      () => beginJob(paths)
    );
    return;
  }
  beginJob(paths);
}

function beginJob(paths) {
  if (state.exportJob && state.exportJob._timer) {
    clearInterval(state.exportJob._timer);
    state.exportJob._timer = null;
  }
  state.exportJob = {
    id: "job-" + Date.now(),
    state: "running",
    total: paths.length,
    copied: 0,
    errors: 0,
    started: Math.floor(Date.now() / 1000),
    log: [{ k: "copy", t: "job " + paths.length + " albums, volume /Volumes/ECHO" }],
    albums: paths.map((p) => { const a = ALBUMS.find((x) => x.path === p); return { path: p, artist: a.artist, display_title: a.display_title, tracks: a.tracks, state: "pending", bytes_copied: 0, size_bytes: a.size_bytes }; })
  };
  state.view = "exporting";
  render();
  startJobTimer(state.exportJob);
}

function startJobTimer(job) {
  if (!job || job._timer) return;
  job.paused = false;
  job._timer = setInterval(() => {
    if (job.paused) return;
    const step = job.albums.find((x) => x.state !== "done" && x.state !== "error" && x.state !== "skipped");
    if (!step) { finishJob(job); return; }
    if (step.state === "pending") { step.state = "copying"; step.bytes_copied = 0; job.log.push({ k: "copy", t: "copy  " + step.artist + " - " + step.display_title }); }
    else if (step.state === "copying") {
      step.bytes_copied += Math.ceil(step.size_bytes / 3);
      if (step.bytes_copied >= step.size_bytes) { step.state = "sorting"; job.log.push({ k: "sort", t: "fat-sorter " + step.display_title }); }
    } else if (step.state === "sorting") {
      step.state = "done";
      job.copied += 1;
      job.log.push({ k: "clean", t: "volume-clean ok, " + step.display_title });
    }
    render();
  }, 380);
}

function pauseJob() {
  const job = state.exportJob;
  if (!job) return;
  job.paused = true;
  if (job._timer) { clearInterval(job._timer); job._timer = null; }
}

function resumeJob() {
  const job = state.exportJob;
  if (!job || job.state === "done") return;
  startJobTimer(job);
}

function skipFailedAlbum() {
  const job = state.exportJob;
  if (!job) return;
  const failed = job.albums[job.copied];
  if (failed) { failed.state = "skipped"; job.log.push({ k: "skip", t: "пропуск " + failed.display_title }); }
  state.view = "exporting";
  resumeJob();
  render();
}

function finishJob(target) {
  const job = target || state.exportJob;
  if (!job) return;
  if (job._timer) { clearInterval(job._timer); job._timer = null; }
  job.state = "done";
  job.finished = Math.floor(Date.now() / 1000);
  if (job !== state.exportJob) return;
  state.view = "done";
  render();
}

function cancelExport() {
  const job = state.exportJob;
  if (!job) return;
  pauseJob();
  const done = job.copied;
  const total = job.total;
  const rest = Math.max(0, total - done);
  confirmDialog(
    "Отменить экспорт?",
    "Скопировано " + done + " из " + total + " альбомов. " +
      (done
        ? "Эти альбомы останутся на карте целиком: копирование, FAT-порядок и очистка для них уже завершены, плеер их увидит. "
        : "На карту пока ничего не записано. ") +
      (rest ? "Остальные " + rest + " скопированы не будут. " : "") +
      "Недописанных файлов на карте не останется — частичный альбом удаляется. Журнал этой сессии пропадёт.",
    "Отменить экспорт",
    () => { state.exportJob = null; state.view = "library"; render(); },
    () => { resumeJob(); },
    "Продолжить экспорт",
    true
  );
}

function refreshVolumes() {
  $("#volumeSelect").value = "/Volumes/ECHO";
  state.cardMounted = true;
  if (state.view === "no-card") state.view = "library";
  render();
}

function ejectCard() {
  const job = state.exportJob;
  const finishEject = () => {
    if (state.exportJob) { pauseJob(); state.exportJob = null; }
    state.cardMounted = false;
    state.view = "no-card";
    state.selection.clear();
    render();
  };

  if (state.view === "exporting" && job) {
    pauseJob();
    confirmDialog(
      "Остановить экспорт и извлечь карту?",
      "Копирование идёт: " + job.copied + " из " + job.total + " альбомов готовы. " +
        "Если извлечь карту сейчас, копирование прервётся: уже записанные альбомы останутся целыми и с правильным FAT-порядком, " +
        "недописанный будет удалён, остальные не попадут на карту. " +
        "Обычно правильнее дождаться конца и извлечь после.",
      "Всё равно извлечь",
      finishEject,
      () => { resumeJob(); },
      "Продолжить экспорт",
      true
    );
    return;
  }

  if (state.view === "done" && job) {
    confirmDialog(
      "Извлечь карту ECHO?",
      "Экспорт завершён: " + job.copied + " альбомов записаны, FAT-порядок исправлен, macOS-мусор удалён. " +
        "Карту можно забирать: панель перестанет видеть том до следующей вставки.",
      "Извлечь",
      finishEject
    );
    return;
  }

  if (!state.cardMounted) return;
  confirmDialog(
    "Извлечь карту ECHO?",
    "На карте сейчас " + (state.selection.size ? "есть неэкспортированный выбор" : "нет незавершённых операций") +
      ". Извлечение только отмонтирует том: файлы на карте не меняются. Панель перестанет видеть карту до следующей вставки.",
    "Извлечь",
    finishEject
  );
}

function seedSelectionForDemo() {
  state.selection.clear();
  ["Louie Zong/RAT TAXI", "Gidge/Gidge - New Light (2020) - WEB FLAC", "Red Hot Chili Peppers/Red Hot Chili Peppers - The Getaway (2016) [FLAC24]",
   "Autechre/2013 - Exai [FLAC24]", "Khruangbin/2015 - The Universe Smiles Upon You [FLAC]", "Sault/2020 - Untitled (Black Is) [FLAC]"].forEach((p) => state.selection.add(p));
}

function seedCompletedJob() {
  const paths = Array.from(state.selection);
  state.exportJob = {
    id: "job-demo-done",
    state: "done",
    total: paths.length,
    copied: paths.length,
    errors: 0,
    started: Math.floor(Date.now() / 1000) - 134,
    finished: Math.floor(Date.now() / 1000),
    log: [{ k: "copy", t: "job " + paths.length + " albums, volume /Volumes/ECHO" }],
    albums: paths.map((p) => { const a = ALBUMS.find((x) => x.path === p); return { path: p, artist: a.artist, display_title: a.display_title, state: "done", bytes_copied: a.size_bytes, size_bytes: a.size_bytes }; })
  };
}

function switchTo(view) {
  document.querySelector("dialog[open]")?.close();
  state.demo = true;
  try {
    if (view === "selecting") { seedSelectionForDemo(); state.view = "library"; }
    else if (view === "exporting") { seedSelectionForDemo(); beginJob(Array.from(state.selection)); }
    else if (view === "done") { seedSelectionForDemo(); seedCompletedJob(); state.view = "done"; }
    else if (view === "error") { seedSelectionForDemo(); beginJob(Array.from(state.selection)); const job = state.exportJob; if (job) { job.errorCode = job.errorCode || "card-removed"; pauseJob(); } state.view = "error"; }
    else { state.view = view; state.selection.clear(); state.exportJob = null; if (view === "no-card") state.cardMounted = false; else state.cardMounted = true; }
  } finally {
    state.demo = false;
  }
  render();
}

/* ================= live data layer ================= */
state.demo = false;

async function api(url, opts) {
  const res = await fetch(url, Object.assign({ headers: { "Content-Type": "application/json" } }, opts));
  let data = {};
  try { data = await res.json(); } catch (e) { data = {}; }
  if (!res.ok) throw new Error(data.error || res.status + " " + res.statusText);
  return data;
}

function cleanTitle(title, artist, isOst) {
  let t = String(title || "").trim();
  if (isOst) {
    /* soundtracks keep their edition markers: [Volume 2], (Original Score), CD1 */
    t = t.replace(/^\d+(\.\d+)*\)\s*/, "");
    t = t.replace(/^\d{4}\s*[-–]\s*/, "");
    return t.replace(/\s{2,}/g, " ").trim() || String(title || "").trim();
  }
  t = t.replace(/^\d+(\.\d+)*\)\s*/, "");
  t = t.replace(/^\d{4}\s*[-–]\s*/, "");
  t = t.replace(/\s*\[[^\]]*\]/g, "");
  t = t.replace(/\s*\((?:\d+bit|[^)]*FLAC[^)]*|WEB[^)]*)\)/gi, "");
  t = t.replace(/\s*[-–]?\s*WEB\s*FLAC\s*$/i, "");
  t = t.replace(/^\s*[-–]\s*/, "");
  t = t.replace(/\s{2,}/g, " ");
  t = t.trim();
  if (artist) {
    const prefix = artist + " - ";
    if (t.toLowerCase().startsWith(prefix.toLowerCase())) t = t.slice(prefix.length).trim();
  }
  return t || String(title || "").trim();
}

function toAlbum(raw) {
  const path = raw.path || "";
  const parts = path.split("/");
  const folder = parts[parts.length - 1] || path;
  const artist = raw.artist || parts[0] || "";
  const rawTitle = raw.album || folder;
  const isOst = !!raw.is_ost;
  return {
    path,
    artist,
    display_title: cleanTitle(rawTitle, artist, isOst),
    subtitle: isOst ? (parts.slice(0, -1).pop() || "") : "",
    raw: rawTitle,
    year: raw.year || null,
    tracks: raw.tracks || 0,
    size_bytes: raw.size_bytes || 0,
    lossless: !!raw.lossless,
    bits: raw.bits || null,
    samplerate: raw.samplerate || null,
    formats: raw.formats || [],
    has_cover: !!raw.has_cover,
    category: raw.category || "",
    genre: raw.genre || "",
    is_ost: !!raw.is_ost,
    ost_group: raw.ost_group || "",
    ost_game: raw.ost_game || "",
    on_card: false,
    dup_group: null,
    dup_of: null,
    best_edition: true
  };
}

function applyVolumes(payload) {
  /* the volumes endpoint reports the card and the player's own memory together */
  const list = Array.isArray(payload) ? payload : (payload && payload.volumes) || [];
  state.player = (payload && payload.player) || { present: false, card: null, internal: null };
  const card = list.find((v) => v.path === state.player.card) ||
               list.find((v) => v.role !== "internal") || list[0];
  const vol = card;
  state.volumes = list;
  state.cardMounted = !!vol;
  updateEjectLabel();
  state.volume = vol ? vol.path : "";
  state.volumeFree = vol ? vol.free_bytes : 0;
  state.volumeTotal = vol ? vol.total_bytes : 0;
  state.volumeName = vol ? vol.name : "";
  updateVolumeSelect();
}

function selectedVolume() {
  return {
    path: state.volume,
    free_bytes: state.volumeFree,
    total_bytes: state.volumeTotal
  };
}

async function loadCard() {
  if (!state.cardMounted || !state.volume) return;
  try {
    const data = await api("/api/card?volume=" + encodeURIComponent(state.volume));
    const onCard = new Set(data.albums || []);
    for (const a of ALBUMS) a.on_card = onCard.has(a.path);
    state.cardContents = data;
    render();
  } catch (e) { /* card scan is advisory */ }
}

async function loadManifest(refresh) {
  const man = await api("/api/manifest" + (refresh ? "?refresh=1" : ""));
  LIBRARY_TOTALS = {
    albums: man.albums_total || (man.albums || []).length,
    files: man.files_total || 0,
    bytes: (man.albums || []).reduce((s2, a) => s2 + (a.size_bytes || 0), 0),
    fetched: man.cached_at || 0
  };
  ALBUMS = (man.albums || [])
    .filter((a) => a.path && a.path !== "." && a.path.indexOf("/") !== -1)
    .map(toAlbum);
}

function updateHeader() {
  const st = LIBRARY_TOTALS;
  const when = st.fetched
    ? new Date(st.fetched * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })
    : "—";
  $("#headerStats").innerHTML =
    st.albums.toLocaleString("ru-RU") + " " + pluralRu(st.albums, "альбом", "альбома", "альбомов") + " &middot; " +
    st.files.toLocaleString("ru-RU") + " файлов &middot; " +
    fmtBytesRU(st.bytes) + " &middot; манифест от " + when;
}

function updateEjectLabel() {
  const button = $("#ejectBtn");
  if (!button) return;
  button.textContent = state.player && state.player.present ? "Извлечь плеер" : "Извлечь карту";
}


async function refreshVolumes() {
  try {
    const data = await api("/api/volumes");
    applyVolumes(data);
    state.view = state.cardMounted ? "library" : "no-card";
    render();
    if (state.cardMounted) loadCard();
  } catch (e) {
    state.cardMounted = false;
    state.view = "no-card";
    render();
  }
}

async function refreshAll() {
  const btn = $("#refreshBtn");
  if (btn) btn.disabled = true;
  state.view = "preparing";
  render();
  try {
    await loadManifest(true);
    const data = await api("/api/volumes");
    applyVolumes(data);
    volumesSignature = volumesKey(data);
    updateHeader();
    state.view = "library";
    render();
    if (state.cardMounted) loadCard();
  } catch (e) {
    state.view = "error";
    state.exportJob = { copied: 0, total: 0, albums: [], errorCode: "unknown", errorText: String(e.message || e) };
    render();
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* ---------- export ---------- */
let pollTimer = null;

function mapJob(server) {
  const albums = (server.albums || []).map((a) => ({
    path: a.path,
    artist: a.artist,
    display_title: a.display_title,
    tracks: a.tracks,
    size_bytes: a.size_bytes,
    state: a.state === "done" ? "done" : a.state === "error" ? "error" : a.state === "copying" ? "copying" : "pending",
    bytes_copied: a.bytes_copied || 0
  }));
  const log = (server.log || []).map((t) => ({ k: "copy", t }));
  // the album being written only exists in server.current; fold its live bytes
  // into the queue so the per-album bar moves too
  if (server.current && server.current.path) {
    const mid = albums.find((a) => a.path === server.current.path);
    if (mid) {
      mid.state = "copying";
      mid.bytes_copied = server.current.bytes_copied || 0;
    }
  }
  const now = Date.now();
  const bytesNow = server.done_bytes || 0;
  let speed = 0;
  if (state._speedSample && now - state._speedSample.t > 300) {
    const dt = (now - state._speedSample.t) / 1000;
    const db = bytesNow - state._speedSample.b;
    if (dt > 0 && db > 0) speed = Math.round(db / dt);
  }
  if (!state._speedSample || now - state._speedSample.t > 300) state._speedSample = { t: now, b: bytesNow };
  return {
    id: server.id,
    total: server.total,
    copied: server.copied,
    errors: server.errors || 0,
    total_bytes: server.total_bytes,
    done_bytes: server.done_bytes,
    speed_bps: speed,
    eta_at: server.eta_at || null,
    eta_seconds: server.eta_seconds,
    albums,
    log,
    state: server.state,
    stage: server.stage,
    current: server.current
      ? {
          path: server.current.path,
          artist: server.current.artist,
          display_title: server.current.display_title,
          tracks: server.current.tracks,
          size_bytes: server.current.size_bytes,
          bytes_copied: server.current.bytes_copied || 0,
          file: server.current.file || "",
          state: server.current.state || "copying"
        }
      : null,
    started: server.started,
    finished: server.finished,
    errorCode: server.error_code || (server.state === "error" ? "unknown" : null),
    errorText: server.error_detail || server.error || ""
  };
}

async function beginJob(paths) {
  if (state.exportJob && pollTimer) return;
  const vol = state.volume;
  if (!vol || !paths.length) return;

  /* not enough room: let the user free space instead of failing the export */
  const need = paths.reduce((sum, path) => {
    const album = ALBUMS.find((a) => a.path === path);
    return sum + (album ? album.size_bytes : 0);
  }, 0);
  if (need > (state.volumeFree || 0) && window.__cardSpacePicker) {
    window.__cardSpacePicker(need, async () => {
      await refreshVolumes();
      beginJob(paths);
    });
    return;
  }

  try {
    const res = await api("/api/export", { method: "POST", body: JSON.stringify({ volume: vol, paths }) });
    state.exportJob = { id: res.job, total: paths.length, copied: 0, albums: [], log: [], state: "running" };
    state.view = "exporting";
    state.terminalOpen = false;
    render();
    startPolling(res.job);
  } catch (e) {
    state.view = "error";
    state.exportJob = { copied: 0, total: paths.length, albums: [], errorCode: "unknown", errorText: String(e.message || e) };
    render();
  }
}

function clearExported(job) {
  /* everything that landed on the card leaves the selection; failures stay */
  const albums = (job && job.albums) || [];
  let cleared = 0;
  for (const a of albums) {
    if (a.state === "done" && state.selection.has(a.path)) {
      state.selection.delete(a.path);
      cleared += 1;
    }
  }
  return cleared;
}

function startPolling(jobId) {
  if (pollTimer) clearInterval(pollTimer);
  const tick = async () => {
    try {
      const server = await api("/api/job/" + jobId);
      server.id = jobId;
      state.exportJob = mapJob(server);
      if (server.state === "running") { render(); return; }
      clearInterval(pollTimer); pollTimer = null;
      if (server.state === "done") {
        clearExported(server);
        state.view = "done";
        render();
        /* the card has less free space now: refresh the numbers the footer uses */
        api("/api/volumes").then((data) => { applyVolumes(data); render(); }).catch(() => {});
        loadCard();
        return;
      }
      if (server.state === "cancelled") {
        clearExported(server);
        state.view = "library";
        state.exportJob = null;
        render();
        return;
      }
      state.view = "error";
      render();
    } catch (e) {
      clearInterval(pollTimer); pollTimer = null;
      state.view = "error";
      state.exportJob = Object.assign({}, state.exportJob, { errorCode: "read-error", errorText: String(e.message || e) });
      render();
    }
  };
  pollTimer = setInterval(tick, 900);
  tick();
}

async function setPaused(paused) {
  const job = state.exportJob;
  if (!job || !job.id) return;
  try { await api("/api/job/" + job.id + "/pause", { method: "POST", body: JSON.stringify({ paused }) }); } catch (e) {}
}

function cancelExport() {
  const job = state.exportJob;
  if (!job || !job.id) { state.view = "library"; render(); return; }
  setPaused(true);
  confirmDialog(
    "Отменить экспорт?",
    "Скопировано " + job.copied + " из " + job.total + " альбомов. " +
      (job.copied
        ? "Эти альбомы останутся на карте целиком: копирование, FAT-порядок и очистка для них уже завершены. "
        : "На карту пока ничего не записано. ") +
      "Остальные скопированы не будут. Недописанных файлов на карте не останется — частичный альбом удаляется.",
    "Отменить экспорт",
    async () => {
      try { await api("/api/job/" + job.id + "/cancel", { method: "POST" }); } catch (e) {}
      if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
      state.exportJob = null; state.view = "library"; render();
    },
    () => { setPaused(false); },
    "Продолжить экспорт",
    true
  );
}

function ejectCard() {
  const job = state.exportJob;
  const vol = state.volume;
  const doEject = async () => {
    if (job && job.id) {
      setPaused(true);
      try { await api("/api/job/" + job.id + "/cancel", { method: "POST" }); } catch (e) {}
      if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
      state.exportJob = null;
    }
    try { await api("/api/eject", { method: "POST", body: JSON.stringify({ volume: vol }) }); } catch (e) {}
    state.cardMounted = false; state.view = "no-card"; state.selection.clear();
    render();
  };

  if (state.view === "exporting" && job) {
    setPaused(true);
    confirmDialog("Остановить экспорт и извлечь карту?",
      "Копирование идёт: " + job.copied + " из " + job.total + " альбомов готовы. Если извлечь карту сейчас, копирование прервётся: записанные альбомы останутся целыми, недописанный будет удалён, остальные не попадут на карту. Обычно правильнее дождаться конца.",
      "Всё равно извлечь", doEject, () => { setPaused(false); }, "Продолжить экспорт", true);
    return;
  }
  if (state.view === "done" && job) {
    confirmDialog(state.player && state.player.present ? "Извлечь плеер ECHO?" : "Извлечь карту ECHO?",
      "Экспорт завершён: " + job.copied + " альбомов записаны, FAT-порядок исправлен, macOS-мусор удалён. Карту можно забирать.",
      "Извлечь", doEject);
    return;
  }
  if (!state.cardMounted) return;
  const both = state.player && state.player.present;
  confirmDialog(both ? "Извлечь плеер ECHO?" : "Извлечь карту ECHO?",
    both
      ? "Плеер подключён двумя томами: карта и внутренняя память. Извлекутся оба, чтобы устройство отключилось целиком. Файлы не меняются."
      : "Извлечение только отмонтирует том: файлы на карте не меняются. Панель перестанет видеть карту до следующей вставки.",
    both ? "Извлечь плеер" : "Извлечь", doEject);
}

/* ---------- watching the reader ---------- */
let volumesSignature = "";

function volumesKey(data) {
  return JSON.stringify((data.volumes || []).map((v) => [v.path, v.role || ""]));
}

async function watchVolumes() {
  try {
    const data = await api("/api/volumes");
    const key = volumesKey(data);
    if (key === volumesSignature) return;
    const known = volumesSignature !== "";
    volumesSignature = key;
    applyVolumes(data);
    updateHeader();
    if (!known) return;                     /* the first read happens in boot */
    if (!state.cardMounted) {
      state.view = "no-card";
    } else if (state.view === "no-card") {
      state.view = "library";
    }
    render();
    if (state.cardMounted) loadCard();
  } catch (error) { /* the reader is allowed to be missing */ }
}

setInterval(watchVolumes, 3000);

/* ---------- boot ---------- */
$("#refreshBtn")?.addEventListener("click", refreshAll);
$("#ejectBtn")?.addEventListener("click", ejectCard);

(async function boot() {
  state.view = "preparing";
  render();
  try {
    await loadManifest(false);
    const data = await api("/api/volumes");
    applyVolumes(data);
    volumesSignature = volumesKey(data);
    updateHeader();
    state.view = state.cardMounted ? "library" : "no-card";
    render();
    if (state.cardMounted) loadCard();
  } catch (e) {
    state.view = "error";
    state.exportJob = { copied: 0, total: 0, albums: [], errorCode: "unknown", errorText: String(e.message || e) };
    render();
  }
})();


















/* ---------- card panel: what is already on the card ---------- */
(function cardPanel() {
  let rows = [], totals = null, filter = "all", selected = new Set();
  let note = "", jobId = null, jobState = null, pollTimer = null;
  let loading = false;
  let space = null;          // { needed, free, onFreed } — the export is waiting
  let spacePicked = new Set();
  let jobKind = null;

  const CSS = [
    '.cp-overlay{position:fixed;inset:0;z-index:300;display:none;background:rgba(8,10,14,.72)}',
    '.cp-overlay[data-open="1"]{display:flex;align-items:center;justify-content:center;padding:24px}',
    '.cp-sheet{width:min(1060px,100%);max-height:min(88vh,940px);background:var(--surface);color:var(--text);',
    'border:1px solid rgba(255,255,255,.09);border-radius:14px;display:flex;flex-direction:column;overflow:hidden}',
    '.cp-head{display:flex;align-items:center;gap:12px;padding:16px 20px;border-bottom:1px solid rgba(255,255,255,.07)}',
    '.cp-head h2{margin:0;font-size:16px;font-weight:600}',
    '.cp-sub{color:var(--text-3);font-size:12.5px}',
    '.cp-head-actions{margin-left:auto;display:flex;gap:8px}',
    '.cp-close{background:none;border:1px solid rgba(255,255,255,.12);color:var(--text-2);',
    'border-radius:8px;padding:4px 10px;cursor:pointer;font:inherit;font-size:13px}',
    '.cp-filters{display:flex;gap:8px;padding:12px 20px 6px;flex-wrap:wrap}',
    '.cp-chip{font:inherit;font-size:13px;padding:5px 11px;border-radius:999px;cursor:pointer;',
    'border:1px solid rgba(255,255,255,.12);background:transparent;color:var(--text-2)}',
    '.cp-chip[aria-pressed="true"]{background:var(--accent-soft);border-color:var(--accent);color:var(--accent)}',
    '.cp-table{flex:1 1 auto;min-height:0;overflow:auto;padding:0 8px 8px}',
    '.cp-row{display:grid;grid-template-columns:28px minmax(0,1fr) 92px 64px 132px;gap:10px;align-items:center;',
    'padding:8px 12px;border-radius:8px;cursor:pointer}',
    '.cp-row:hover{background:rgba(255,255,255,.03)}',
    '.cp-row:focus-visible{outline:var(--focus);outline-offset:-2px}',
    '.cp-row.sel{background:var(--accent-soft);box-shadow:inset 3px 0 0 var(--accent)}',
    '.cp-row[data-head="1"]{position:sticky;top:0;background:var(--surface);z-index:1;cursor:default;',
    'color:var(--text-3);font-size:12px;text-transform:uppercase;letter-spacing:.04em}',
    '.cp-name{min-width:0}',
    '.cp-artist{color:var(--text-3);font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '.cp-album{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '.cp-num{text-align:right;color:var(--text-2);font-variant-numeric:tabular-nums}',
    '.cp-status{justify-self:start;font-size:12px;padding:3px 9px;border-radius:999px;white-space:nowrap}',
    '.cp-same{background:rgba(255,255,255,.06);color:var(--text-2)}',
    '.cp-differs{background:rgba(251,191,36,.14);color:var(--warning)}',
    '.cp-only{background:rgba(255,255,255,.04);color:var(--text-3)}',
    '.cp-detail{font-size:11px;color:var(--text-3);margin-top:2px}',
    '.cp-actions{flex:none;display:flex;gap:10px;align-items:center;padding:12px 20px;border-top:1px solid rgba(255,255,255,.07);',
    'background:var(--surface-2)}',
    '.cp-actions[hidden]{display:none}',
    '.cp-count{color:var(--text-2);font-size:13px;margin-right:auto}',
    '.cp-btn{font:inherit;font-size:13px;padding:7px 14px;border-radius:8px;cursor:pointer;border:1px solid rgba(255,255,255,.12);',
    'background:var(--surface-3);color:var(--text)}',
    '.cp-btn[disabled]{opacity:.5;cursor:default}',
    '.cp-btn-primary{background:var(--accent);border-color:var(--accent);color:#0b1017;font-weight:600}',
    '.cp-btn-danger{border-color:rgba(248,113,113,.5);color:var(--danger);background:transparent}',
    '.cp-empty{padding:48px 20px;text-align:center;color:var(--text-3)}',
'.cp-skel{padding:8px 12px;display:grid;gap:10px}',
'.cp-skel-row{display:grid;grid-template-columns:28px minmax(0,1fr) 92px 64px 132px;gap:10px;align-items:center}',
'.cp-skel-bar{height:10px;border-radius:5px;background:var(--surface-3);animation:cp-pulse 1.2s ease-in-out infinite}',
'.cp-skel-row:nth-child(2n) .cp-skel-bar{opacity:.7}',
'@keyframes cp-pulse{0%,100%{opacity:.45}50%{opacity:.9}}',
'.cp-loading-note{padding:2px 20px 8px;color:var(--text-3);font-size:12.5px}',
    '.cp-note{padding:0 20px 12px;color:var(--warning);font-size:12.5px}',
    '.cp-check{width:15px;height:15px;accent-color:var(--accent)}',
    '.cp-progress{padding:20px 24px;display:grid;gap:14px}',
    '.cp-bar{height:10px;border-radius:999px;background:var(--surface-3);overflow:hidden}',
    '.cp-bar-fill{height:100%;background:var(--accent);transition:width .2s ease}',
    '.cp-big{font-size:22px;font-weight:600}',
    '.cp-current{color:var(--text-2);font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '.cp-log{font:12px/1.6 ui-monospace,monospace;color:var(--text-3);max-height:180px;overflow:auto;white-space:pre-wrap}'
  ].join("");

  function ensure() {
    if (document.getElementById("cp-overlay")) return;
    const style = document.createElement("style");
    style.textContent = CSS;
    document.head.appendChild(style);
    const overlay = document.createElement("div");
    overlay.className = "cp-overlay";
    overlay.id = "cp-overlay";
    overlay.innerHTML =
      '<div class="cp-sheet" role="dialog" aria-modal="true" aria-label="Что на карте">' +
        '<div class="cp-head"><h2>Что на карте</h2><span class="cp-sub" id="cp-sub"></span>' +
          '<div class="cp-head-actions">' +
            '<button class="cp-btn" id="cp-update-all" hidden>Обновить расхождения</button>' +
            '<button class="cp-close" id="cp-close">Закрыть</button>' +
          '</div></div>' +
        '<div class="cp-filters" id="cp-filters"></div>' +
        '<div class="cp-note" id="cp-note" hidden></div>' +
        '<div class="cp-table" id="cp-table"></div>' +
        '<div class="cp-actions" id="cp-actions" hidden>' +
          '<span class="cp-count" id="cp-count"></span>' +
          '<button class="cp-btn cp-btn-primary" id="cp-refresh">Перезаписать с NAS</button>' +
          '<button class="cp-btn cp-btn-danger" id="cp-delete">Удалить с карты</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(overlay);
    overlay.addEventListener("click", (event) => { if (event.target === overlay) close(); });
    document.getElementById("cp-close").onclick = close;
    document.getElementById("cp-refresh").onclick = () => act("refresh");
    document.getElementById("cp-delete").onclick = () => act("delete");
    document.getElementById("cp-update-all").onclick = () => {
      const outdated = rows.filter((row) => row.status === "differs").map((row) => row.path);
      if (!outdated.length) return;
      selected = new Set(outdated);
      act("refresh");
    };
    document.getElementById("cp-filters").addEventListener("click", (event) => {
      const chip = event.target.closest("[data-filter]");
      if (!chip) return;
      filter = chip.dataset.filter;
      paint();
    });
    document.getElementById("cp-table").addEventListener("click", (event) => {
      const head = event.target.closest('[data-head="1"]');
      if (head) { toggleAll(); return; }
      const spaceRow = event.target.closest("[data-space]");
      if (spaceRow) {
        const path = spaceRow.dataset.space;
        if (spacePicked.has(path)) spacePicked.delete(path); else spacePicked.add(path);
        syncSpace();
        return;
      }
      const row = event.target.closest("[data-path]");
      if (!row) return;
      if (event.target.closest(".cp-num") || event.target.closest(".cp-status")) return;
      const path = row.dataset.path;
      if (selected.has(path)) selected.delete(path); else selected.add(path);
      syncSelection();
    });
  }

  const visible = () => rows.filter((row) => filter === "all" ||
    (filter === "differs" && row.status === "differs") ||
    (filter === "card-only" && row.status === "card-only"));

  function toggleAll() {
    const list = visible();
    const all = list.every((row) => selected.has(row.path));
    for (const row of list) { if (all) selected.delete(row.path); else selected.add(row.path); }
    syncSelection();
  }

  function albumLabel(path) {
    const parts = path.split("/");
    return { album: parts[parts.length - 1], artist: parts.slice(0, -1).join(" › ") };
  }

  function albumRow(row) {
    const label = albumLabel(row.path);
    const on = selected.has(row.path);
    return '<div class="cp-row' + (on ? " sel" : "") + '" data-path="' + esc(row.path) + '">' +
      '<input type="checkbox" class="cp-check" ' + (on ? "checked" : "") + ">" +
      '<div class="cp-name"><div class="cp-artist">' + esc(label.artist) + "</div>" +
      '<div class="cp-album">' + esc(label.album) + "</div></div>" +
      '<div class="cp-num">' + fmtBytesRU(row.card_size_bytes) + "</div>" +
      '<div class="cp-num">' + row.card_tracks + "</div>" +
      "<div>" + statusCell(row) + "</div></div>";
  }

  function tableMarkup(list) {
    const allSelected = list.every((row) => selected.has(row.path));
    return '<div class="cp-row" data-head="1"><input type="checkbox" class="cp-check" ' +
      (allSelected ? "checked" : "") + ">" +
      '<span>Альбом</span><span class="cp-num">Размер</span>' +
      '<span class="cp-num">Треков</span><span>Статус</span></div>' +
      list.map(albumRow).join("");
  }

  function statusCell(row) {
    if (row.status === "same") return '<span class="cp-status cp-same">совпадает</span>';
    if (row.status === "differs") {
      const detail = row.source_size_bytes
        ? '<div class="cp-detail">на NAS ' + fmtBytesRU(row.source_size_bytes) + '</div>' : "";
      return '<span class="cp-status cp-differs">отличается</span>' + detail;
    }
    return '<span class="cp-status cp-only">только на карте</span>';
  }

  function syncSelection() {
    const list = visible();
    for (const row of document.querySelectorAll("#cp-table .cp-row[data-path]")) {
      const box = row.querySelector("input");
      const on = selected.has(row.dataset.path);
      if (box) box.checked = on;
      row.classList.toggle("sel", on);
    }
    const head = document.querySelector('#cp-table .cp-row[data-head="1"] input');
    if (head) head.checked = list.length > 0 && list.every((row) => selected.has(row.path));
    const actions = document.getElementById("cp-actions");
    if (actions) {
      actions.hidden = selected.size === 0 || jobId !== null;
      document.getElementById("cp-count").textContent = "Выбрано " + selected.size;
    }
  }

  function paint() {
    const table = document.getElementById("cp-table");
    const chips = document.getElementById("cp-filters");
    const noteEl = document.getElementById("cp-note");
    if (!table) return;
    if (jobId !== null) { paintJob(); return; }
    // the skeleton comes before every other mode: the space picker and the list
    // share the same loading state
    if (loading && !rows.length) { paintSkeleton(); return; }
    if (space !== null) { paintSpace(); return; }

    chips.hidden = false;
    document.getElementById("cp-update-all").hidden = !(totals && totals.differs);
    chips.innerHTML = [
      ["all", "Все", totals ? totals.all : 0],
      ["differs", "Расхождения", totals ? totals.differs : 0],
      ["card-only", "Только на карте", totals ? totals.card_only : 0],
    ].map(([key, label, count]) =>
      '<button class="cp-chip" data-filter="' + key + '" aria-pressed="' + (filter === key) + '">' +
      label + " · " + count + "</button>").join("");

    document.getElementById("cp-sub").textContent = totals
      ? "на карте " + totals.all + " " + pluralRu(totals.all, "альбом", "альбома", "альбомов") +
        " · " + totals.same + " совпадает · " + totals.differs + " отличаются · " + totals.card_only + " только на карте"
      : "";
    noteEl.hidden = !note;
    noteEl.textContent = note;

    const list = visible();
    if (!rows.length) {
      table.innerHTML = '<div class="cp-empty">На карте нет альбомов.<br>Они появятся здесь после экспорта.</div>';
    } else if (!list.length) {
      table.innerHTML = '<div class="cp-empty">В этом фильтре ничего нет.<br>' +
        '<button class="cp-chip" data-filter="all" style="margin-top:10px">Показать все</button></div>';
    } else {
      table.innerHTML = tableMarkup(list);
    }
    document.getElementById("cp-actions").hidden = selected.size === 0;
    document.getElementById("cp-count").textContent = "Выбрано " + selected.size;
  }

  function spaceRows() {
    return rows.slice().sort((a, b) => b.card_size_bytes - a.card_size_bytes);
  }

  function freeNow() {
    if (!space) return 0;
    let freed = 0;
    for (const row of rows) if (spacePicked.has(row.path)) freed += row.card_size_bytes;
    return space.free + freed;
  }

  function syncSpace() {
    if (!space) return;
    for (const row of document.querySelectorAll("[data-space]")) {
      const on = spacePicked.has(row.dataset.space);
      const box = row.querySelector("input");
      if (box) box.checked = on;
      row.classList.toggle("sel", on);
    }
    let freed = 0;
    for (const row of rows) if (spacePicked.has(row.path)) freed += row.card_size_bytes;
    const short = Math.max(0, space.needed - (space.free + freed));
    const count = document.getElementById("cp-count");
    if (count) count.textContent = "Выбрано " + spacePicked.size + " · освободится " + fmtBytesRU(freed);
    const rest = document.getElementById("cp-space-rest");
    if (rest) {
      rest.textContent = short ? "нужно ещё " + fmtBytesRU(short) : "хватает";
      rest.style.color = short ? "var(--warning)" : "var(--accent)";
    }
    const go = document.getElementById("cp-space-go");
    if (go) go.disabled = short > 0;
    const fill = document.querySelector(".cp-bar-fill");
    if (fill) fill.style.width = Math.min(100, Math.round((space.free + freed) * 100 / Math.max(space.needed, 1))) + "%";
  }

  function paintSpace() {
    const need = space.needed;
    const free = freeNow();
    const short = Math.max(0, need - free);
    const freed = free - space.free;
    document.getElementById("cp-filters").hidden = true;
    document.getElementById("cp-update-all").hidden = true;
    document.getElementById("cp-actions").hidden = true;
    document.getElementById("cp-sub").textContent = "";
    const noteEl = document.getElementById("cp-note");
    noteEl.hidden = false;
    noteEl.style.color = short ? "var(--warning)" : "var(--accent)";
    noteEl.textContent = short
      ? "Не хватает " + fmtBytesRU(short) + ": отметьте, что удалить с карты"
      : "Места достаточно — можно продолжать";
    document.getElementById("cp-note").hidden = false;

    const list = spaceRows();
    const selectedBytes = freed;
    document.getElementById("cp-table").innerHTML =
      '<div class="cp-progress" style="padding-bottom:0">' +
        '<div class="cp-big">Нужно ' + fmtBytesRU(need) + ' · свободно ' + fmtBytesRU(space.free) + '</div>' +
        '<div class="cp-bar"><div class="cp-bar-fill" style="width:' +
          Math.min(100, Math.round((space.free + selectedBytes) * 100 / Math.max(need, 1))) + '%;' +
          (short ? 'background:var(--warning)' : '') + '"></div></div>' +
        '<div class="cp-current">' + (short
          ? "нужно освободить ещё " + fmtBytesRU(short)
          : "выбрано " + fmtBytesRU(selectedBytes) + ", хватает") + '</div>' +
      '</div>' +
      '<div class="cp-row" data-head="1"><span></span><span>Альбом на карте</span>' +
        '<span class="cp-num">Размер</span><span></span><span></span></div>' +
      list.map((row) => {
        const parts = row.path.split("/");
        const album = parts[parts.length - 1];
        const artist = parts.slice(0, -1).join(" › ");
        return '<div class="cp-row' + (spacePicked.has(row.path) ? " sel" : "") + '" data-space="' + esc(row.path) + '">' +
          '<input type="checkbox" class="cp-check" ' + (spacePicked.has(row.path) ? "checked" : "") + '>' +
          '<div class="cp-name"><div class="cp-artist">' + esc(artist) + '</div>' +
          '<div class="cp-album">' + esc(album) + '</div></div>' +
          '<div class="cp-num">' + fmtBytesRU(row.card_size_bytes) + '</div>' +
          '<div class="cp-status ' + (row.status === "card-only" ? "cp-only" : "cp-same") + '">' +
          (row.status === "card-only" ? "только на карте" : "совпадает с NAS") + '</div><div></div></div>';
      }).join("");

    const bar = document.createElement("div");
    // reuse the sticky actions row for the space summary
    const actions = document.getElementById("cp-actions");
    actions.hidden = false;
    actions.innerHTML =
      '<span class="cp-count" id="cp-count">Выбрано ' + spacePicked.size + ' · освободится ' + fmtBytesRU(selectedBytes) + '</span>' +
      '<span class="cp-count" id="cp-space-rest" style="margin-right:0;color:' + (short ? "var(--warning)" : "var(--accent)") + '">' +
        (short ? "нужно ещё " + fmtBytesRU(short) : "хватает") + '</span>' +
      '<button class="cp-btn cp-btn-primary" id="cp-space-go" ' + (short ? "disabled" : "") + '>' +
        (short ? "Удалить и продолжить" : "Продолжить экспорт") + '</button>' +
      '<button class="cp-btn" id="cp-space-cancel">Отмена</button>';
    document.getElementById("cp-space-cancel").onclick = () => { space = null; spacePicked.clear(); paint(); };
    document.getElementById("cp-space-go").onclick = () => {
      if (short || !space) return;
      const paths = [...spacePicked];
      const after = space.onFreed;
      space = null; spacePicked.clear();
      jobKind = "delete";
      runJob("delete", paths, after);
    };
  }

  function openSpace(needed, onFreed) {
    ensure();
    space = { needed, free: state.volumeFree || 0, onFreed };
    spacePicked = new Set();
    document.getElementById("cp-overlay").dataset.open = "1";
    document.getElementById("cp-actions").innerHTML =
      '<span class="cp-count" id="cp-count"></span>' +
      '<button class="cp-btn cp-btn-primary" id="cp-refresh">Перезаписать с NAS</button>' +
      '<button class="cp-btn cp-btn-danger" id="cp-delete">Удалить с карты</button>';
    load();
  }

  function paintSkeleton() {
    document.getElementById("cp-filters").hidden = true;
    document.getElementById("cp-update-all").hidden = true;
    document.getElementById("cp-actions").hidden = true;
    document.getElementById("cp-note").hidden = true;
    document.getElementById("cp-sub").textContent = "";
    const rowsMarkup = Array.from({ length: 7 }, () =>
      '<div class="cp-skel-row">' +
        '<span class="cp-skel-bar" style="width:15px;height:15px;border-radius:4px"></span>' +
        '<span class="cp-skel-bar" style="width:' + (52 + Math.round(Math.random() * 34)) + '%"></span>' +
        '<span class="cp-skel-bar"></span><span class="cp-skel-bar" style="width:28px;justify-self:end"></span>' +
        '<span class="cp-skel-bar" style="width:96px"></span>' +
      '</div>').join("");
    document.getElementById("cp-table").innerHTML =
      '<div class="cp-loading-note">Читаю каталоги на карте и сверяю с библиотекой…</div>' +
      '<div class="cp-skel">' + rowsMarkup + '</div>';
  }

  function paintJob() {
    const job = jobState || { copied: 0, total: 0, done_bytes: 0, total_bytes: 0, log: [] };
    const finishing = job.stage === "fat" || job.stage === "cleanup" || job.stage === "covers";
    const pct = finishing ? 100
      : (job.total_bytes ? Math.min(100, Math.round(job.done_bytes * 100 / job.total_bytes))
                         : (job.total ? Math.round(job.copied * 100 / job.total) : 0));
    const running = job.state === "running";
    const stageLabel = { fat: "Сортирую каталоги…", cleanup: "Чищу macOS-мусор…",
                        covers: "Собираю обложки на карте…" }[job.stage];
    document.getElementById("cp-filters").hidden = true;
    document.getElementById("cp-actions").hidden = true;
    document.getElementById("cp-update-all").hidden = true;
    document.getElementById("cp-sub").textContent = "";
    document.getElementById("cp-note").hidden = true;
    const lines = (job.log || []).slice(-6).join("\n");
    document.getElementById("cp-table").innerHTML =
      '<div class="cp-progress">' +
        '<div class="cp-big">' + (finishing ? "финал" : pct + "%") + '</div>' +
        '<div class="cp-bar"><div class="cp-bar-fill" style="width:' + pct + '%"></div></div>' +
        '<div class="cp-current">' + (running
          ? (stageLabel || "обрабатываю " + esc((job.current && job.current.path) || "…") + " · " + job.copied + " из " + job.total)
          : (job.error_code ? "завершено с ошибками" : "готово") + " · " + job.copied + " из " + job.total) + '</div>' +
        '<div class="cp-log">' + esc(lines || "…") + '</div>' +
        (running ? '<div><button class="cp-btn" id="cp-cancel-job">Остановить</button></div>' : "") +
      '</div>';
    const cancel = document.getElementById("cp-cancel-job");
    if (cancel) cancel.onclick = () => api("/api/job/" + jobId + "/cancel", { method: "POST" });
  }

  function stopPolling() {
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = null;
  }

  async function pollJob(after) {
    try {
      const job = await api("/api/job/" + jobId);
      jobState = job;
      paint();
      if (job.state !== "running") {
        stopPolling();
        jobId = null;
        note = job.error_code
          ? "Готово с ошибками: " + job.errors + " — смотрите журнал"
          : "Готово: " + job.copied + " " + pluralRu(job.copied, "альбом", "альбома", "альбомов");
        selected.clear();
        await load();
        if (after) after();
      }
    } catch (error) {
      stopPolling();
      jobId = null;
      note = "Ошибка: " + (error.message || error);
      paint();
    }
  }

  async function load() {
    loading = true;
    if (!rows.length) paint();
    try {
      const data = await api("/api/card/compare?volume=" + encodeURIComponent(state.volume));
      rows = data.albums || [];
      totals = data.totals || null;
      for (const path of [...selected]) {
        if (!rows.some((row) => row.path === path)) selected.delete(path);
      }
    } catch (error) {
      rows = [];
      totals = null;
      note = "Не удалось прочитать карту: " + (error.message || error);
    }
    loading = false;
    paint();
  }

  function open() {
    ensure();
    note = "";
    document.getElementById("cp-overlay").dataset.open = "1";
    load();
  }

  function close() {
    stopPolling();
    const overlay = document.getElementById("cp-overlay");
    if (overlay) overlay.dataset.open = "0";
  }

  function runJob(kind, paths, after) {
    return api("/api/card/" + kind, {
      method: "POST",
      body: JSON.stringify({ volume: state.volume, paths }),
    }).then((result) => {
      jobId = result.job;
      jobKind = kind;
      jobState = { state: "running", copied: 0, total: paths.length, done_bytes: 0, total_bytes: 0, log: [] };
      paint();
      stopPolling();
      pollTimer = setInterval(() => pollJob(after), 600);
    }).catch((error) => {
      note = "Ошибка запуска: " + (error.message || error);
      paint();
    });
  }

  function act(kind) {
    if (!selected.size || jobId) return;
    const paths = [...selected];
    const label = kind === "delete"
      ? "Удалить с карты " + paths.length + " " + pluralRu(paths.length, "альбом", "альбома", "альбомов") + "?"
      : "Перезаписать с NAS " + paths.length + " " + pluralRu(paths.length, "альбом", "альбома", "альбомов") + "?";
    const body = kind === "delete"
      ? "Файлы исчезнут с карты, в библиотеке на NAS они остаются. Обложки пересоберутся при следующем экспорте."
      : "Текущие папки на карте будут заменены копиями из библиотеки.";
    confirmDialog(label, body, kind === "delete" ? "Удалить" : "Перезаписать",
      () => runJob(kind, paths, null), null, "Отмена", kind === "delete");
  }

  window.__cardSpacePicker = openSpace;

  /* The button is rendered by the app itself, so it no longer disappears while
     the list re-renders. A delegated listener survives every rebuild. */
  document.addEventListener("click", (event) => {
    if (!event.target.closest('[data-view="card"]')) return;
    event.preventDefault();
    open();
  });
})();
