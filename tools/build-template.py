#!/usr/bin/env python3
"""Turn the Open Design prototype into the Flask template + static assets."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "design" / "prototype-final.html"
OUT = ROOT
STATIC = OUT / "static"
STATIC.mkdir(exist_ok=True)
(OUT / "templates").mkdir(exist_ok=True)

s = SRC.read_text(encoding="utf-8")

# ---------- CSS ----------
css = re.search(r"<style>(.*?)</style>", s, re.S).group(1)
css = re.sub(r"^\s*/\* bamboo[^\n]*\n", "", css)
(STATIC / "app.css").write_text(css.strip() + "\n", encoding="utf-8")

# ---------- JS ----------
js = re.search(r"<script>(.*?)</script>", s, re.S).group(1)

# mock data -> empty collections
js = re.sub(r"const LIBRARY_TOTALS = \{[^}]*\};",
            "let LIBRARY_TOTALS = { albums: 0, files: 0, bytes: 0, fetched: 0 };", js, count=1)
start = js.index("const ALBUMS = [")
end = js.index("\n];", start) + 3
js = js[:start] + "let ALBUMS = [];\n" + js[end:]

# drop the prototype's demo wiring at the tail
tail_marker = '$("#switcherRow").hidden = false;'
assert tail_marker in js
js = js[:js.index(tail_marker)]

# ---------- live data layer ----------
APP_JS = r'''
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
'''

js = js.rstrip() + "\n" + APP_JS
(STATIC / "app.js").write_text(js, encoding="utf-8")

# ---------- template ----------
html = s
html = re.sub(r"<style>.*?</style>", '<link rel="stylesheet" href="/static/app.css?v=PLACEHOLDER">', html, count=1, flags=re.S)
import hashlib as _h
_css_v = _h.sha1((STATIC / "app.css").read_bytes()).hexdigest()[:10]
_js_v = _h.sha1((STATIC / "app.js").read_bytes()).hexdigest()[:10]
html = re.sub(r"<script>.*?</script>", '<script src="/static/app.js?v=' + _js_v + '" defer></script>', html, count=1, flags=re.S)
html = re.sub(r'<link rel="icon"[^>]*>', '<link rel="icon" type="image/svg+xml" href="/static/icon.svg">', html)
html = re.sub(r'<svg viewBox="0 0 2048 2048" width="20".*?</svg>',
              '<img src="/static/icon.svg" width="20" height="20" alt="" style="margin-right:8px;flex:none">',
              html, count=1, flags=re.S)

start = html.index('<div class="od-row header-right" id="switcherRow"')
end = html.index("</header>", start)
html = html[:start] + html[end:]

html = html.replace("app.css?v=PLACEHOLDER", "app.css?v=" + _css_v)

# the app is production by default: dev-only review aids are switched off here
html = html.replace('<script src="/static/app.js" defer></script>',
                    '<script>window.MUSIC_EXPORT_DEV = {{ "true" if dev else "false" }};</script>\n'
                    '<script src="/static/app.js" defer></script>')
html = re.sub(r"app\.js\?v=[a-f0-9]+", "app.js?v=" + _js_v, html)

(OUT / "templates" / "index.html").write_text(html, encoding="utf-8")

print("css:", len(css), "js:", len(js), "html:", len(html))
