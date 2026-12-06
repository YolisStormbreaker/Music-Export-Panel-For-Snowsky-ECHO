/* Music panel: library from the manifest, playback through the panel's audio
   endpoint, queue and position kept on the server so a reload does not lose
   them. No framework: one file, plain DOM. */
(function () {
  "use strict";

  var rows = document.getElementById("rows");
  var libCount = document.getElementById("lib-count");
  var bar = document.getElementById("bar");
  var audio = document.getElementById("audio");
  var cover = bar.querySelector(".cover-letter");
  var coverBox = bar.querySelector(".cover");
  var title = bar.querySelector(".title");
  var sub = bar.querySelector(".sub-text");
  var curEl = bar.querySelector(".times-cur .cur");
  var totEl = bar.querySelector(".times-total .tot");
  var rail = bar.querySelector(".rail");
  var fill = bar.querySelector(".fill");
  var handle = bar.querySelector(".handle");
  var tip = bar.querySelector(".seek-tip");
  var playBtn = bar.querySelector('[data-role="play"]');
  var prevBtn = bar.querySelector('[data-role="prev"]');
  var nextBtn = bar.querySelector('[data-role="next"]');
  var vol = bar.querySelector(".vol");
  var muteBtn = bar.querySelector('[data-role="mute"]');
  var volUse = muteBtn.querySelector("use");
  var volumeBox = bar.querySelector(".volume");
  var lastVolume = Number(vol.value) / 100;   /* the level mute returns to */
  var queueBtn = bar.querySelector('[data-role="queue"]');
  var cardsBox = document.getElementById("cards");
  var libBox = document.getElementById("lib");
  var qbadge = bar.querySelector(".qbadge");
  var subTime = document.getElementById("sub-time");
  var moreBtn = document.getElementById("more-btn");
  var barMore = document.getElementById("bar-more");

  var queue = [];        /* [{path, title, artist, album, duration}] */
  var index = -1;
  var playing = false;
  var dragging = false;
  var saveTimer = 0;

  var ICON = function (name, cls) {
    return '<svg class="' + (cls || "icon") + '" aria-hidden="true" focusable="false"><use href="#i-' + name + '"></use></svg>';
  };

  function human(bytes) {
    var n = Number(bytes) || 0;
    if (n >= 1073741824) return (n / 1073741824).toFixed(1) + " ГБ";
    if (n >= 1048576) return Math.round(n / 1048576) + " МБ";
    return Math.round(n / 1024) + " КБ";
  }

  function fmtTime(sec) {
    sec = Math.max(0, Math.round(sec || 0));
    var m = Math.floor(sec / 60), s = sec % 60;
    return m + ":" + (s < 10 ? "0" : "") + s;
  }

  function seconds(text) {
    var parts = String(text || "0:0").split(":");
    return (Number(parts[0]) || 0) * 60 + (Number(parts[1]) || 0);
  }

  function coverUrl(folder, size) {
    return "/api/cover?size=" + size + "&path=" + encodeURIComponent(folder);
  }

  /* the letter stays behind the art: it is what a missing cover falls back to */
  function paintCover(box, folder, size) {
    if (!box) return;
    var img = box.querySelector(".cover-art");
    var letter = box.querySelector(".cover-letter") || box.querySelector(".letter");
    if (!img) return;
    if (!folder) {
      img.style.display = "none";
      img.removeAttribute("src");
      if (letter) letter.hidden = false;
      return;
    }
    img.style.display = "none";
    if (letter) letter.hidden = false;
    img.onload = function () {
      img.style.display = "";
      if (letter) letter.hidden = true;
    };
    img.onerror = function () {
      img.style.display = "none";
      if (letter) letter.hidden = false;
    };
    img.src = coverUrl(folder, size);
  }

  function folderOf(path) {
    return String(path || "").slice(0, String(path || "").lastIndexOf("/"));
  }

  function playIcon() {
    return ICON(playing ? "pause" : "play", "icon icon--fill");
  }

  function esc(text) {
    return String(text == null ? "" : text).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }

  /* ---------------- library ---------------- */

  var albumsData = [];
  var cardsBuilt = false;

  function albumRow(album) {
    var el = document.createElement("section");
    el.className = "album";
    el.dataset.artist = album.artist || "";
    el.dataset.albumPath = album.path;
    el.innerHTML =
      '<button class="album-row" type="button" aria-expanded="false">' +
        '<span class="pick-box" aria-hidden="true"></span>' +
        '<span class="cover-tile"><span class="tile-letter">' + esc((album.artist || "?")[0].toUpperCase()) + '</span>' +
        '<img class="tile-art" alt="" loading="lazy" decoding="async"' +
        (album.cover_file ? ' src="' + coverUrl(album.path, 80) + '"' : ' hidden') + '></span>' +
        '<span class="a-text"><span class="a-title">' + esc(album.album) + '</span>' +
          '<span class="a-meta">' + esc(album.artist) + (album.year ? " · " + album.year : "") + '</span></span>' +
        '<span class="a-count">' + album.tracks + '</span>' +
        '<span class="badge">' + esc(((album.formats || [])[0] || "—").replace(".", "").toUpperCase()) + '</span>' +
        '<span class="a-dur">' + human(album.size_bytes) + '</span>' +
        '<span class="a-caret">' + ICON("caret", "icon") + '</span>' +
      '</button>' +
      '<div class="tracks" data-tracks data-artist="' + esc(album.artist || "") + '"></div>';
    var button = el.querySelector(".album-row");
    var box = el.querySelector(".tracks");
    var tile = el.querySelector(".tile-art");
    if (tile && album.cover_file) {
      tile.addEventListener("error", function () { tile.hidden = true; });
    }
    button.addEventListener("click", function () {
      if (exportMode) { toggleSelect(album.path); return; }
      var willOpen = !el.classList.contains("is-open");
      /* the sheet and an expanded track list never share the screen */
      if (willOpen) { closeMore(false); collapseAlbums(el); }
      var open = el.classList.toggle("is-open");
      button.setAttribute("aria-expanded", open ? "true" : "false");
      if (open && !box.dataset.loaded) loadTracks(album.path, box);
    });
    return el;
  }

  function collapseAlbums(except) {
    Array.prototype.forEach.call(document.querySelectorAll(".album.is-open"), function (album) {
      if (album === except) return;
      album.classList.remove("is-open");
      var button = album.querySelector(".album-row");
      if (button) button.setAttribute("aria-expanded", "false");
    });
  }

  function loadTracks(path, box, done) {
    box.dataset.loaded = "1";
    box.innerHTML = '<div class="skeleton-row">Читаю треки…</div>';
    fetch("/api/album/tracks?path=" + encodeURIComponent(path))
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (data.error) throw new Error(data.error);
        box.innerHTML = "";
        (data.tracks || []).forEach(function (track) { box.appendChild(trackRow(path, track)); });
        if (done) done();
      })
      .catch(function (error) {
        box.innerHTML = '<div class="error-row">' + ICON("warning") + ' не удалось прочитать теги — ' +
          '<button type="button">повторить</button></div>';
        box.querySelector("button").addEventListener("click", function () {
          delete box.dataset.loaded;
          loadTracks(path, box);
        });
        console.error(error);
      });
  }

  function trackKey(path, start) {
    return path + (start == null ? "" : "#" + start);
  }

  function trackRow(folder, track) {
    var el = document.createElement("div");
    el.className = "track";
    var path = folder + "/" + track.file;
    var start = track.start == null ? null : Number(track.start);
    var end = track.end == null ? null : Number(track.end);
    el.dataset.path = path;
    el.dataset.key = trackKey(path, start);
    if (start != null) {
      el.dataset.start = String(start);
      el.dataset.end = String(end == null ? "" : end);
    }
    el.innerHTML =
      '<button class="t-play" type="button" aria-label="Слушать «' + esc(track.title) + '">' + ICON("play", "icon icon--fill") + '</button>' +
      '<span class="t-num">' + (track.number || "") + '</span>' +
      '<span class="t-name">' + esc(track.title) + '</span>' +
      '<span class="t-fmt">' + esc((track.format || "").toUpperCase()) + '</span>' +
      '<span class="t-dur">' + fmtTime(track.duration) + '</span>' +
      '<span class="t-actions">' +
        '<button class="t-act" type="button" data-act="next" aria-label="Играть следующим">' + ICON("next", "icon") + '</button>' +
        '<button class="t-act" type="button" data-act="add" aria-label="В конец очереди">' + ICON("plus", "icon") + '</button>' +
      '</span>';
    el.querySelector(".t-play").addEventListener("click", function () {
      playTrack(el.dataset.key);
    });
    return el;
  }

  /* ---------------- filters and sorting ---------------- */

  var filter = { q: "", fmt: "", sort: "artist", desc: false, cover: false,
                 yearFrom: "", yearTo: "", dup: false, group: "" };
  try {
    var savedFilters = JSON.parse(localStorage.getItem("panel.filters") || "null");
    if (savedFilters && typeof savedFilters === "object") {
      Object.keys(filter).forEach(function (key) {
        if (savedFilters[key] !== undefined) filter[key] = savedFilters[key];
      });
    }
  } catch (error) { /* first run or private mode */ }

  var qInput = document.getElementById("q");
  var qClear = document.getElementById("search-clear");
  var fmtSelect = document.getElementById("f-fmt");
  var sortSelect = document.getElementById("f-sort");
  var orderBtn = document.getElementById("f-order");
  var coverFilter = document.getElementById("f-cover");
  var yearFrom = document.getElementById("f-year-from");
  var yearTo = document.getElementById("f-year-to");
  var dupFilter = document.getElementById("f-dup");
  var groupSelect = document.getElementById("f-group");
  var filterToggle = document.getElementById("f-toggle");
  var filterSheet = document.getElementById("f-sheet");
  var filterBackdrop = document.getElementById("f-backdrop");

  function setFilterSheet(open) {
    if (!filterSheet || !filterToggle) return;
    filterSheet.classList.toggle("is-open", open);
    filterToggle.setAttribute("aria-expanded", open ? "true" : "false");
    if (filterBackdrop) filterBackdrop.hidden = !open;
  }

  if (filterToggle) {
    filterToggle.addEventListener("click", function () {
      setFilterSheet(!filterSheet.classList.contains("is-open"));
    });
    if (filterBackdrop) filterBackdrop.addEventListener("click", function () { setFilterSheet(false); });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && filterSheet.classList.contains("is-open")) {
        event.preventDefault();
        setFilterSheet(false);
        filterToggle.focus();
      }
    });
  }
  var fCount = document.getElementById("f-count");
  var fEmpty = document.getElementById("f-empty");

  function formatsOf(album) {
    return (album.formats || []).map(function (value) { return String(value).replace(".", "").toLowerCase(); });
  }

  function fold(text) {
    var value = String(text || "").toLowerCase().replace("ё", "е");
    return value.normalize ? value.normalize("NFD").replace(/[\u0300-\u036f]/g, "") : value;
  }

  /* every token has to match, wherever it sits; the first field it matches is
     what ranks an album higher */
  function matchScore(album, tokens) {
    var fields = [fold(album.artist), fold(album.album), String(album.year || ""),
                  fold(album.category)];
    var score = 0;
    for (var t = 0; t < tokens.length; t += 1) {
      var best = -1;
      for (var f = 0; f < fields.length; f += 1) {
        if (fields[f].indexOf(tokens[t]) >= 0) { best = f; break; }
      }
      if (best < 0) return -1;
      score += best;
    }
    return score;
  }

  function matchesFilters(album, tokens) {
    if (tokens && tokens.length && matchScore(album, tokens) < 0) return false;
    if (filter.fmt === "lossless" && !album.lossless) return false;
    if (filter.fmt === "lossy" && album.lossless) return false;
    if (filter.fmt && filter.fmt !== "lossless" && filter.fmt !== "lossy" &&
        formatsOf(album).indexOf(filter.fmt) < 0) return false;
    if (filter.cover && !album.has_cover) return false;
    if (filter.yearFrom && Number(album.year || 0) < Number(filter.yearFrom)) return false;
    if (filter.yearTo && Number(album.year || 0) > Number(filter.yearTo)) return false;
    if (filter.dup && !duplicateKeys.has(album.artist + "\u0000" + album.album)) return false;
    return true;
  }

  function compareAlbums(left, right) {
    var r = 0;
    if (filter.sort === "year") r = (left.year || 0) - (right.year || 0);
    else if (filter.sort === "size") r = (left.size_bytes || 0) - (right.size_bytes || 0);
    else if (filter.sort === "tracks") r = (left.tracks || 0) - (right.tracks || 0);
    else if (filter.sort === "title") r = String(left.album || "").localeCompare(String(right.album || ""), "ru");
    else r = String(left.artist || "").localeCompare(String(right.artist || ""), "ru");
    if (!r) r = String(left.artist || "").localeCompare(String(right.artist || ""), "ru") ||
                String(left.album || "").localeCompare(String(right.album || ""), "ru");
    return filter.desc ? -r : r;
  }

  /* nodes are moved, never rebuilt: 1218 cards would be far too much to redo
     on every keystroke */
  function reorderLibrary() {
    var order = new Map();
    albumsData.forEach(function (album, index) { order.set(album.path, index); });
    [rows, cardsBox].forEach(function (box) {
      var nodes = Array.prototype.filter.call(box.children, function (node) {
        return node.dataset && node.dataset.albumPath;
      });
      nodes.sort(function (a, b) {
        return (order.get(a.dataset.albumPath) || 0) - (order.get(b.dataset.albumPath) || 0);
      });
      nodes.forEach(function (node) { box.appendChild(node); });
    });
  }

  var PAGE_SIZE = 60;
  var filteredAlbums = [];
  var renderedCount = 0;
  var duplicateKeys = new Set();

  function applyFilters() {
    var tokens = fold(filter.q).split(/\s+/).filter(Boolean);
    filteredAlbums = albumsData.filter(function (album) {
      return matchesFilters(album, tokens);
    });
    filteredAlbums.sort(compareAlbums);
    if (tokens.length) {
      filteredAlbums.sort(function (left, right) {
        return matchScore(left, tokens) - matchScore(right, tokens) ||
          compareAlbums(left, right);
      });
    }
    renderSlice(PAGE_SIZE);
    paintCounts();
    try { localStorage.setItem("panel.filters", JSON.stringify(filter)); } catch (error) { /* private mode */ }
  }

  function paintCounts() {
    var total = albumsData.length;
    var shown = filteredAlbums.length;
    fCount.textContent = shown === total ? total + " альбомов" : shown + " из " + total;
    fEmpty.hidden = shown !== 0;
    updateLoadMore();
  }

  function activeBox() {
    return currentMode() === "cards" ? cardsBox : rows;
  }

  function renderSlice(count) {
    var box = activeBox();
    box.innerHTML = "";
    renderedCount = 0;
    lastGroup = null;
    appendPage(count);
  }

  function appendPage(count) {
    var box = activeBox();
    var slice = filteredAlbums.slice(renderedCount, renderedCount + (count || PAGE_SIZE));
    if (!slice.length) { updateLoadMore(); return; }
    var cards = currentMode() === "cards";
    var frag = document.createDocumentFragment();
    slice.forEach(function (album) {
      if (!cards && filter.group) {
        var key = filter.group === "letter"
          ? String(album.artist || "?").charAt(0).toUpperCase()
          : String(album.artist || "?");
        if (key !== lastGroup) {
          frag.appendChild(groupHead(key, count === undefined));
          lastGroup = key;
        }
      }
      var node = cards ? cardEl(album) : albumRow(album);
      if (selection.has(album.path)) node.classList.add("is-selected");
      frag.appendChild(node);
    });
    box.appendChild(frag);
    renderedCount += slice.length;
    if (typeof markRows === "function") markRows();
    updateLoadMore();
  }

  var lastGroup = null;

  function groupHead(label) {
    var el = document.createElement("div");
    el.className = "group-head";
    el.textContent = label;
    return el;
  }

  function updateLoadMore() {
    var more = document.getElementById("lib-more");
    if (!more) return;
    var left = filteredAlbums.length - renderedCount;
    more.hidden = left <= 0;
    more.textContent = left > 0 ? "Показано " + renderedCount + " из " + filteredAlbums.length : "";
  }

  function syncFilterControls() {
    qInput.value = filter.q;
    qClear.hidden = !filter.q;
    fmtSelect.value = filter.fmt;
    sortSelect.value = filter.sort;
    orderBtn.setAttribute("aria-pressed", filter.desc ? "true" : "false");
    orderBtn.setAttribute("aria-label", filter.desc ? "По убыванию" : "По возрастанию");
    coverFilter.checked = !!filter.cover;
    yearFrom.value = filter.yearFrom || "";
    yearTo.value = filter.yearTo || "";
    dupFilter.checked = !!filter.dup;
    groupSelect.value = filter.group || "";
  }

  var filterTimer = 0;
  qInput.addEventListener("input", function () {
    clearTimeout(filterTimer);
    filterTimer = setTimeout(function () {
      filter.q = qInput.value;
      qClear.hidden = !filter.q;
      applyFilters();
    }, 140);
  });
  qClear.addEventListener("click", function () {
    qInput.value = "";
    filter.q = "";
    qClear.hidden = true;
    applyFilters();
    qInput.focus();
  });
  fmtSelect.addEventListener("change", function () { filter.fmt = fmtSelect.value; applyFilters(); });
  sortSelect.addEventListener("change", function () { filter.sort = sortSelect.value; applyFilters(); });
  orderBtn.addEventListener("click", function () {
    filter.desc = !filter.desc;
    orderBtn.setAttribute("aria-pressed", filter.desc ? "true" : "false");
    orderBtn.setAttribute("aria-label", filter.desc ? "По убыванию" : "По возрастанию");
    applyFilters();
  });
  coverFilter.addEventListener("change", function () { filter.cover = coverFilter.checked; applyFilters(); });
  yearFrom.addEventListener("input", function () { filter.yearFrom = yearFrom.value; applyFilters(); });
  yearTo.addEventListener("input", function () { filter.yearTo = yearTo.value; applyFilters(); });
  dupFilter.addEventListener("change", function () { filter.dup = dupFilter.checked; applyFilters(); });
  groupSelect.addEventListener("change", function () { filter.group = groupSelect.value; applyFilters(); });

  function renderLibrary(manifest) {
    albumsData = (manifest.albums || []).slice();
    duplicateKeys = new Set();
    var seen = {};
    albumsData.forEach(function (album) {
      var key = album.artist + "\u0000" + album.album;
      seen[key] = (seen[key] || 0) + 1;
      if (seen[key] > 1) duplicateKeys.add(key);
    });
    rows.dataset.count = albumsData.length + " альбомов · " + (manifest.files_total || 0) + " файлов";
    if (!viewPlaylists || viewPlaylists.hidden) libCount.textContent = rows.dataset.count;
    applyFilters();
  }

  /* ---------------- library: covers ---------------- */

  function currentMode() {
    try {
      return localStorage.getItem("panel.libraryMode") === "cards" ? "cards" : "list";
    } catch (error) {
      return "list";
    }
  }

  function setMode(mode) {
    try { localStorage.setItem("panel.libraryMode", mode); } catch (error) { /* private mode */ }
    var cards = mode === "cards";
    libBox.hidden = cards;
    cardsBox.hidden = !cards;
    Array.prototype.forEach.call(document.querySelectorAll(".seg-btn"), function (btn) {
      var on = btn.getAttribute("data-mode") === mode;
      btn.classList.toggle("is-on", on);
      btn.setAttribute("aria-pressed", on ? "true" : "false");
    });
    if (!albumsData.length) return;
    litCard = null;
    renderSlice(Math.max(renderedCount, PAGE_SIZE));
    if (cards) markCards();
  }

  function cardEl(album) {
    var el = document.createElement("article");
    el.className = "card";
    el.setAttribute("role", "listitem");
    el.dataset.albumPath = album.path;
    el.dataset.artist = album.artist || "";
    var letter = ((album.artist || "?")[0] || "?").toUpperCase();
    el.innerHTML =
      '<div class="sleeve">' +
        '<span class="pick-box" aria-hidden="true"></span>' +
        '<span class="sleeve-letter" aria-hidden="true">' + esc(letter) + '</span>' +
        '<img class="sleeve-art" alt="" loading="lazy" decoding="async">' +
        '<button class="sleeve-open" type="button" aria-label="Открыть альбом «' + esc(album.album) + '»"></button>' +
        '<button class="card-play" type="button" aria-label="Слушать альбом «' + esc(album.album) + '">' +
          '<span class="dot">' + ICON("play", "icon icon--fill") + '</span></button>' +
      '</div>' +
      '<div class="card-body">' +
        '<span class="c-title">' + esc(album.album) + '</span>' +
        '<span class="c-meta"><span class="c-artist">' + esc(album.artist) + '</span>' +
          (album.year ? '<span class="c-year">· ' + album.year + '</span>' : '') + '</span>' +
      '</div>';
    var art = el.querySelector(".sleeve-art");
    if (album.cover_file) {
      art.addEventListener("error", function () { art.remove(); });
      art.src = "/api/cover?size=240&path=" + encodeURIComponent(album.path);
    }
    /* the whole card opens the album; the corner button is the only exception */
    el.addEventListener("click", function (event) {
      if (event.target.closest(".card-play")) return;
      if (exportMode) { toggleSelect(album.path); return; }
      openAlbum(album.path);
    });
    el.querySelector(".card-play").addEventListener("click", function (event) {
      event.stopPropagation();
      playAlbum(album.path);
    });
    return el;
  }

  var litCard = null;

  /* only two cards can change state, so touching 1218 of them on every pause
     would be work for nothing */
  function paintCard(card, on) {
    card.classList.toggle("is-playing", on);
    var dot = card.querySelector(".card-play .dot");
    if (dot) dot.innerHTML = on ? playIcon() : ICON("play", "icon icon--fill");
  }

  function markCards() {
    if (currentMode() !== "cards") return;
    var item = current();
    var folder = item ? folderOf(item.path) : "";
    var next = folder
      ? cardsBox.querySelector('.card[data-album-path="' + CSS.escape(folder) + '"]')
      : null;
    if (litCard && litCard !== next) paintCard(litCard, false);
    if (next) paintCard(next, true);
    litCard = next;
  }

  function playAlbum(path) {
    var now = current();
    if (now && now.path.indexOf(path + "/") === 0) { toggle(); return; }
    var card = cardsBox.querySelector('.card[data-album-path="' + CSS.escape(path) + '"]');
    var items = [];
    fetch("/api/album/tracks?path=" + encodeURIComponent(path))
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (data.error) throw new Error(data.error);
        var artist = card ? card.dataset.artist : "";
        items = (data.tracks || []).map(function (track) {
          var file = path + "/" + track.file;
          var start = track.start == null ? null : Number(track.start);
          return { path: file, key: trackKey(file, start), title: track.title, artist: artist,
                   duration: Math.round(track.duration || 0),
                   start: start, end: track.end == null ? null : Number(track.end) };
        });
        if (!items.length) return;
        setQueue(items, 0);
        startCurrent();
      })
      .catch(function (error) { console.error("альбом не открылся:", error); });
  }

  /* ---------------- the album screen ---------------- */

  var albumView = document.getElementById("album-view");
  var avTracks = document.getElementById("av-tracks");
  var avTitle = document.getElementById("av-title");
  var avMeta = document.getElementById("av-meta");
  var avCover = document.getElementById("av-cover");
  var avPlay = document.getElementById("av-play");
  var avQueue = document.getElementById("av-queue");

  function openAlbum(path) {
    closeMore(false);
    var album = albumsData.filter(function (a) { return a.path === path; })[0];
    if (!album) return;
    avTitle.textContent = album.album;
    avMeta.textContent = [album.artist, album.year].filter(Boolean).join(" · ") +
      " · " + album.tracks + " треков · " + human(album.size_bytes);
    avCover.innerHTML = '<span class="av-letter" aria-hidden="true">' +
      esc(((album.artist || "?")[0] || "?").toUpperCase()) + '</span>';
    if (album.cover_file) {
      var img = document.createElement("img");
      img.alt = "";
      img.src = "/api/cover?size=112&path=" + encodeURIComponent(path);
      img.addEventListener("load", function () { avCover.innerHTML = ""; avCover.appendChild(img); });
      img.addEventListener("error", function () { /* letter stays */ });
    }
    avTracks.dataset.artist = album.artist || "";
    avTracks.innerHTML = '<div class="skeleton-row">Читаю треки…</div>';
    avPlay.disabled = true;
    avQueue.disabled = true;
    albumView.hidden = false;
    document.body.style.overflow = "hidden";
    avTracks.scrollTop = 0;
    albumView.scrollTop = 0;
    avTracks.dataset.path = path;
    loadTracks(path, avTracks, function () {
      avPlay.disabled = false;
      avQueue.disabled = false;
      markRows();
    });
    document.getElementById("av-back").focus();
  }

  function closeAlbum() {
    albumView.hidden = true;
    document.body.style.overflow = "";
  }

  function albumItems() {
    return Array.prototype.map.call(avTracks.querySelectorAll(".track"), rowItem);
  }

  avPlay.addEventListener("click", function () {
    var items = albumItems();
    if (!items.length) return;
    setQueue(items, 0);
    startCurrent();
  });

  avQueue.addEventListener("click", function () {
    var items = albumItems();
    if (!items.length) return;
    if (!queue.length || index < 0) {
      setQueue(items, 0);
      var item = current();
      audio.src = "/api/track/audio?path=" + encodeURIComponent(item.path);
      var start = item.start == null ? 0 : Number(item.start) || 0;
      audio.addEventListener("loadedmetadata", function once() {
        audio.removeEventListener("loadedmetadata", once);
        if (start) {
          try { audio.currentTime = start; } catch (error) { /* not seekable yet */ }
        }
      });
      playing = false;
      paintBar();
      paintPlay();
      markRows();
      return;
    }
    queue = queue.concat(items);
    paintBar();
    saveQueue(queue, index);
  });

  document.getElementById("av-back").addEventListener("click", closeAlbum);
  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    if (!conflictBox.hidden) { event.preventDefault(); closeConflicts(); return; }
    if (!albumView.hidden) { event.preventDefault(); closeAlbum(); return; }
    if (exportMode && !exporting) { event.preventDefault(); setExportMode(false); }
  });
  Array.prototype.forEach.call(document.querySelectorAll(".seg-btn"), function (btn) {
    btn.addEventListener("click", function () { setMode(btn.getAttribute("data-mode")); });
  });


  /* ---------------- export to the card ---------------- */

  var exportMode = false;
  var selection = new Set();
  var exporting = false;
  var pollTimer = 0;

  var exBar = document.getElementById("export-bar");
  var exCount = document.getElementById("ex-count");
  var exBytes = document.getElementById("ex-bytes");
  var exAll = document.getElementById("ex-all");
  var exNone = document.getElementById("ex-none");
  var exVolume = document.getElementById("ex-volume");
  var exGo = document.getElementById("ex-go");
  var exProgress = document.getElementById("ex-progress");
  var exStage = document.getElementById("ex-stage");
  var exFill = document.getElementById("ex-fill");
  var exTrack = document.getElementById("ex-track");
  var exDetail = document.getElementById("ex-detail");
  var exCancel = document.getElementById("ex-cancel");
  var conflictBox = document.getElementById("conflict");
  var cfLead = document.getElementById("cf-lead");
  var cfList = document.getElementById("cf-list");
  var pendingExport = null;
  var currentJob = "";
  var EXPORT_KEY = "mx-export";

  function rememberExport(job) {
    try {
      window.localStorage.setItem(EXPORT_KEY, JSON.stringify({ job: job, at: Date.now() }));
    } catch (error) { /* private mode */ }
  }

  function forgetExport() {
    try { window.localStorage.removeItem(EXPORT_KEY); } catch (error) { /* private mode */ }
  }

  /* the bar grows when the progress row appears; the library must follow */
  if (typeof ResizeObserver === "function") {
    new ResizeObserver(function () {
      if (!exBar.hidden) {
        document.documentElement.style.setProperty("--ex-h", exBar.offsetHeight + "px");
      }
    }).observe(exBar);
  }

  function albumByPath(path) {
    return albumsData.filter(function (album) { return album.path === path; })[0] || null;
  }

  function setExportMode(on) {
    exportMode = on;
    document.body.classList.toggle("is-export", on);
    exBar.hidden = !on;
    if (!on) {
      selection.clear();
      paintSelection();
    } else {
      loadVolumes();
      exProgress.hidden = true;
      paintSelection();
    }
    if (on) {
      window.requestAnimationFrame(function () {
        document.documentElement.style.setProperty("--ex-h", exBar.offsetHeight + "px");
      });
    } else {
      document.documentElement.style.removeProperty("--ex-h");
    }
    var enterBtn = document.getElementById("ex-enter");
    enterBtn.textContent = on ? "Готово" : "Экспорт";
    enterBtn.setAttribute("aria-pressed", on ? "true" : "false");
    enterBtn.classList.toggle("is-on", on);
  }

  function markNode(path, on) {
    [".album", ".card"].forEach(function (selector) {
      var node = document.querySelector(selector + '[data-album-path="' + CSS.escape(path) + '"]');
      if (node) node.classList.toggle("is-selected", on);
    });
  }

  function clearReport() {
    if (!exporting && currentJob && !exProgress.hidden) {
      exProgress.hidden = true;
      currentJob = "";
    }
  }

  function toggleSelect(path) {
    if (selection.has(path)) selection.delete(path);
    else selection.add(path);
    clearReport();
    markNode(path, selection.has(path));
    paintSelection();
  }

  function nodeOf(path, selector) {
    return document.querySelector(selector + '[data-album-path="' + CSS.escape(path) + '"]');
  }

  function watchMore() {
    var more = document.getElementById("lib-more");
    if (!more || typeof IntersectionObserver !== "function") {
      PAGE_SIZE = 5000;       /* no observer: draw everything at once */
      return;
    }
    new IntersectionObserver(function (entries) {
      var seen = entries.some(function (entry) { return entry.isIntersecting; });
      if (seen && renderedCount < filteredAlbums.length) appendPage();
    }, { rootMargin: "800px 0px" }).observe(more);
  }

  function paintSelection() {
    var bytes = 0;
    selection.forEach(function (path) {
      var album = albumByPath(path);
      if (album) bytes += album.size_bytes || 0;
    });
    if (!exportMode || !selection.size) {
      [rows, cardsBox].forEach(function (box) {
        Array.prototype.forEach.call(box.children, function (node) {
          if (node.dataset && node.dataset.albumPath && !selection.has(node.dataset.albumPath)) {
            node.classList.remove("is-selected");
          }
        });
      });
    }
    exCount.textContent = selection.size
      ? selection.size + " " + (selection.size === 1 ? "альбом" : "альбома")
      : "Ничего не выбрано";
    exBytes.textContent = selection.size ? human(bytes) : "";
    exGo.disabled = !selection.size || exporting;
  }

  function visiblePaths() {
    return filteredAlbums.map(function (album) { return album.path; });
  }

  exAll.addEventListener("click", function () {
    visiblePaths().forEach(function (path) { selection.add(path); });
    clearReport();
    paintSelection();
  });
  exNone.addEventListener("click", function () {
    selection.clear();
    clearReport();
    paintSelection();
  });
  document.getElementById("ex-enter").addEventListener("click", function () {
    if (exporting) return;          /* one job at a time */
    setExportMode(!exportMode);
  });
  window.addEventListener("resize", function () {
    if (exportMode) {
      document.documentElement.style.setProperty("--ex-h", exBar.offsetHeight + "px");
    }
  });

  function loadVolumes() {
    if (exVolume.options.length) return;
    exVolume.innerHTML = '<option value="">ищу карту…</option>';
    fetch("/api/volumes")
      .then(function (r) { return r.json(); })
      .then(function (data) {
        /* the internal memory is never an export target */
        var list = (data.volumes || []).filter(function (vol) { return vol.role !== "internal"; });
        var card = data.player && data.player.card;
        list = list.slice().sort(function (left, right) {
          var rank = function (v) { return v.path === card ? 0 : (v.role === "card" ? 1 : 2); };
          return rank(left) - rank(right);
        });
        exVolume.innerHTML = list.map(function (vol) {
          return '<option value="' + esc(vol.path) + '">' + esc(vol.name) +
            " · " + esc(vol.free || "") + " свободно</option>";
        }).join("");
        if (card) exVolume.value = card;
        if (!list.length) {
          exVolume.innerHTML = '<option value="">карта не подключена</option>';
          exGo.disabled = true;
        }
      })
      .catch(function (error) { console.error("тома недоступны:", error); });
  }

  function startExport() {
    if (exporting || !selection.size) return;
    var volume = exVolume.value;
    if (!volume) return;
    var paths = Array.from(selection);
    /* the card scan walks thousands of files: say so instead of going quiet */
    exProgress.hidden = false;
    exFill.style.width = "0%";
    exStage.textContent = "Проверяю карту";
    exDetail.textContent = paths.length + " в выборе";
    fetch("/api/card/compare?volume=" + encodeURIComponent(volume))
      .then(function (r) { return r.ok ? r.json() : { albums: [] }; })
      .then(function (data) {
        var onCard = {};
        (data.albums || []).forEach(function (row) { onCard[row.path] = row; });
        var present = [];
        paths.forEach(function (path) {
          var row = onCard[path];
          if (row) present.push(row);
        });
        /* anything already on the card asks first, identical or not: replacing
           an album is a decision, and silently skipping it hides the copy */
        if (!present.length) return runExport(paths, volume, "");
        pendingExport = { paths: paths, volume: volume, present: present };
        showConflicts(present);
      })
      .catch(function (error) {
        runExport(paths, volume, 0);
        console.error("сравнение с картой не удалось:", error);
      });
  }

  function showConflicts(rows) {
    var differs = rows.filter(function (row) { return row.status !== "same"; });
    var same = rows.filter(function (row) { return row.status === "same"; });
    cfLead.textContent = rows.length +
      (rows.length === 1 ? " альбом уже есть на карте. " : " альбомов уже есть на карте. ") +
      (differs.length ? differs.length + " отличаются от библиотеки. " : "") +
      (same.length ? same.length + " совпадают — перезапись скопирует их заново. " : "") +
      "Перезаписать или пропустить?";
    cfList.innerHTML = rows.map(function (row) {
      var onCardSize = row.card_size_bytes || 0;
      var nasSize = row.status === "same" ? onCardSize : (row.source_size_bytes || 0);
      var nasTracks = row.status === "same"
        ? row.card_tracks : (row.source_tracks != null ? row.source_tracks : "—");
      var cardTracks = row.card_tracks != null ? row.card_tracks : "—";
      var state = row.status === "same" ? "совпадает" : "отличается";
      return '<li class="cf-row">' +
        '<span class="cf-name" title="' + esc(row.display_title || row.path) + '">' +
          esc(row.display_title || row.path) + "</span>" +
        '<span class="cf-cell"><span class="cf-label">NAS</span><b>' + human(nasSize) + "</b> · " + nasTracks + " тр.</span>" +
        '<span class="cf-cell"><span class="cf-label">карта</span><b>' + human(onCardSize) + "</b> · " + cardTracks + " тр.</span>" +
        '<span class="cf-state ' + (row.status === "same" ? "is-same" : "is-differs") + '">' + state + "</span>" +
        "</li>";
    }).join("");
    conflictBox.hidden = false;
  }

  function closeConflicts() {
    conflictBox.hidden = true;
    pendingExport = null;
  }

  document.getElementById("cf-overwrite").addEventListener("click", function () {
    if (!pendingExport) return;
    var volume = pendingExport.volume;
    var send = pendingExport.paths.slice();
    closeConflicts();
    runExport(send, volume, 0);
  });
  document.getElementById("cf-skip").addEventListener("click", function () {
    if (!pendingExport) return;
    var present = new Set(pendingExport.present.map(function (row) { return row.path; }));
    var send = pendingExport.paths.filter(function (path) { return !present.has(path); });
    var skipped = pendingExport.present.length;
    var volume = pendingExport.volume;
    closeConflicts();
    runExport(send, volume, skipped ? skipped + " с карты пропущено" : "");
  });
  document.getElementById("cf-cancel").addEventListener("click", closeConflicts);

  var ERROR_HINTS = {
    "no-space": "освободите место и повторите",
    "permission": "проверьте права на NAS",
    "source-missing": "альбома больше нет на NAS",
    "read-error": "проверьте связь с NAS",
    "card-removed": "вставьте карту и повторите"
  };

  var STAGES = {
    checking: "Проверяю карту", copying: "Копирую", deleting: "Удаляю на карте",
    chmod: "Права доступа", fat: "Порядок файлов", covers: "Обложки",
    cleanup: "Чищу метаданные", done: "Готово", cancelled: "Отменено", error: "Ошибка"
  };

  function paintJob(job) {
    var percent = 0;
    if (job.total_bytes) percent = Math.min(100, (job.done_bytes / job.total_bytes) * 100);
    else if (job.total) percent = Math.min(100, (job.copied / job.total) * 100);
    if (job.state === "done") percent = 100;
    exFill.style.width = percent.toFixed(1) + "%";
    if (exTrack) exTrack.setAttribute("aria-valuenow", String(Math.round(percent)));
    exStage.textContent = STAGES[job.stage] || job.stage || "";
    var parts = [];
    if (job.total) parts.push(job.copied + " из " + job.total);
    if (job.current && job.current.path) parts.push(job.current.path.split("/").pop());
    if (job.eta_seconds) parts.push("ещё ~" + Math.max(1, Math.round(job.eta_seconds / 60)) + " мин");
    if (job.state === "done") parts = [job.copied + " альбом(ов) на карте"];
    if (job.state === "cancelled") {
      parts = ["остановлено на " + job.copied + " из " + job.total + " · недописанный альбом удалён"];
    }
    if (job.state === "error") {
      var hint = ERROR_HINTS[job.error_code] || "";
      var detail = job.error_detail || job.error || "не удалось";
      parts = [hint ? detail + " · " + hint : detail];
      exProgress.setAttribute("aria-live", "assertive");
    } else {
      exProgress.setAttribute("aria-live", "polite");
    }
    exDetail.textContent = parts.join(" · ");
  }

  function runExport(paths, volume, note) {
    if (!paths.length) {
      exProgress.hidden = false;
      exStage.textContent = "Нечего копировать";
      exDetail.textContent = note || "";
      return;
    }
    exporting = true;
    currentJob = "";
    paintSelection();
    exProgress.hidden = false;
    exFill.style.width = "0%";
    exStage.textContent = "Проверяю карту";
    exDetail.textContent = "0 из " + paths.length;
    exBar.querySelectorAll("button").forEach(function (btn) { btn.disabled = true; });
    exVolume.disabled = true;
    exCancel.disabled = false;
    exCancel.focus();
    fetch("/api/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ volume: volume, paths: paths })
    }).then(function (r) { return r.json(); }).then(function (body) {
      if (body.error) throw new Error(body.error);
      currentJob = body.job;
      rememberExport(body.job);
      pollExport(body.job);
    }).catch(function (error) {
      exporting = false;
      exStage.textContent = "Ошибка";
      exDetail.textContent = String(error.message || error);
      exBar.querySelectorAll("button").forEach(function (btn) { btn.disabled = false; });
      paintSelection();
    });
  }

  function pollExport(jobId) {
    clearTimeout(pollTimer);
    fetch("/api/job/" + encodeURIComponent(jobId))
      .then(function (r) { return r.json(); })
      .then(function (job) {
        paintJob(job);
        if (job.state === "running") {
          pollTimer = setTimeout(function () { pollExport(jobId); }, 900);
          return;
        }
        exporting = false;
        currentJob = "";
        forgetExport();
        exBar.querySelectorAll("button").forEach(function (btn) { btn.disabled = false; });
        exCancel.disabled = true;
        exCancel.classList.remove("is-stopping");
        exCancel.textContent = "Отменить";
        exVolume.disabled = false;
        exProgress.setAttribute("aria-live", "polite");
        paintSelection();
        document.getElementById("ex-go").focus();
        if (job.state === "done") {
          selection.clear();
          paintSelection();
        }
      })
      .catch(function (error) {
        exporting = false;
        exStage.textContent = "Ошибка";
        exDetail.textContent = String(error);
        exBar.querySelectorAll("button").forEach(function (btn) { btn.disabled = false; });
      });
  }

  exGo.addEventListener("click", startExport);
  exCancel.addEventListener("click", function () {
    if (!currentJob || !exporting) return;
    confirmDialog("Отменить экспорт?", "Уже скопированные альбомы останутся на карте.",
                  "Отменить", true).then(function (sure) {
      if (!sure) return;
      exStage.textContent = "Отменяю…";
      exDetail.textContent = "остановлюсь после текущего альбома";
      exCancel.classList.add("is-stopping");
      exCancel.disabled = true;
      fetch("/api/job/" + encodeURIComponent(currentJob) + "/cancel", { method: "POST" })
        .catch(function (error) { console.error(error); });
    });
  });

  /* ---------------- playback ---------------- */

  function setQueue(list, at) {
    queue = list;
    index = at;
    paintBar();
    saveQueue(list, at);
  }

  function saveQueue(list, at) {
    /* replace resets the server index to 0, so the index must follow it, not
       race it — otherwise the stored queue points at the first track again */
    fetch("/api/player/queue", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "replace", tracks: list, index: at })
    }).catch(function () { /* the queue still plays; the server copy is a convenience */ });
  }

  /* the track list of the folder the clicked row belongs to, in order */
  function playTrack(key) {
    var now = current();
    if (now && (now.key || now.path) === key) { toggle(); return; }   /* second click pauses */
    var row = document.querySelector('.track[data-key="' + CSS.escape(key) + '"]') ||
      document.querySelector('.track[data-path="' + CSS.escape(key) + '"]');
    var host = row ? row.closest("[data-tracks]") : null;
    var items = host ? [].slice.call(host.querySelectorAll(".track")) : [row];
    var list = items.map(function (el) {
      return rowItem(el);
    });
    var at = list.findIndex(function (item) { return (item.key || item.path) === key; });
    setQueue(list, at < 0 ? 0 : at);
    startCurrent();
  }

  function albumArtist(row) {
    var host = row.closest("[data-artist]");
    return host ? host.getAttribute("data-artist") || "" : "";
  }

  function rowItem(row) {
    var start = row.dataset.start ? Number(row.dataset.start) : null;
    var end = row.dataset.end ? Number(row.dataset.end) : null;
    return {
      path: row.dataset.path,
      key: row.dataset.key || trackKey(row.dataset.path, start),
      title: row.querySelector(".t-name").textContent,
      artist: albumArtist(row),
      duration: seconds(row.querySelector(".t-dur").textContent),
      start: start,
      end: end
    };
  }

  function insertNext(item) {
    if (index < 0) {           /* nothing playing: start it */
      queue = [item];
      index = 0;
      paintBar();
      saveQueue(queue, 0);
      startCurrent();
      return;
    }
    queue.splice(index + 1, 0, item);
    paintBar();
    saveQueue(queue, index);
  }

  function appendItem(item) {
    if (index < 0) { insertNext(item); return; }
    queue.push(item);
    paintBar();
    saveQueue(queue, index);
  }

  function current() {
    return queue[index] || null;
  }

  function relativeTime(item) {
    var start = item && item.start != null ? Number(item.start) : 0;
    return Math.max(0, (audio.currentTime || 0) - start);
  }

  function virtualEnded(item) {
    return !!(item && item.end != null && audio.currentTime >= Number(item.end) - 0.25);
  }

  function paintBar() {
    var item = current();
    if (!item) {
      bar.classList.add("is-empty");
      title.textContent = "Ничего не играет";
      sub.textContent = "Выберите трек в библиотеке";
      cover.textContent = "—";
      paintCover(coverBox, "", 96);
      curEl.textContent = "0:00";
      totEl.textContent = "0:00";
      playBtn.disabled = true;
      prevBtn.disabled = true;
      nextBtn.disabled = true;
      qbadge.textContent = String(queue.length);
      if (typeof paintQueue === "function") paintQueue();
      paintProgress(0, 0);
      return;
    }
    bar.classList.remove("is-empty");
    title.textContent = item.title;
    sub.textContent = item.artist || "";
    cover.textContent = (item.artist || item.title || "?")[0].toUpperCase();
    paintCover(coverBox, folderOf(item.path), 96);
    playBtn.disabled = false;
    prevBtn.disabled = index <= 0;
    nextBtn.disabled = index >= queue.length - 1;
    qbadge.textContent = String(queue.length);
    if (typeof paintQueue === "function") paintQueue();
    if (typeof paintSaveButton === "function") paintSaveButton();
    queueBtn.setAttribute("aria-label", "Очередь, " + queue.length + (queue.length === 1 ? " трек" : " треков"));
    paintPlay();
    paintProgress(relativeTime(item), item.duration || 0);
  }

  function paintPlay() {
    playBtn.innerHTML = playIcon();
    playBtn.setAttribute("aria-label", playing ? "Пауза" : "Воспроизвести");
    playBtn.setAttribute("aria-pressed", playing ? "true" : "false");
  }

  function paintProgress(now, total) {
    total = total || (current() ? current().duration : 0);
    var pct = total ? Math.min(100, Math.max(0, (now / total) * 100)) : 0;
    fill.style.width = pct + "%";
    rail.style.setProperty("--p", pct + "%");
    rail.setAttribute("aria-valuemax", String(Math.round(total)));
    rail.setAttribute("aria-valuenow", String(Math.round(now)));
    rail.setAttribute("aria-valuetext", fmtTime(now) + " из " + fmtTime(total));
    curEl.textContent = fmtTime(now);
    totEl.textContent = fmtTime(total);
    if (subTime) subTime.textContent = fmtTime(now) + " · " + fmtTime(total);
    if (!dragging) handle.style.left = pct + "%";
  }

  var loadToken = 0;

  function startCurrent() {
    var item = current();
    if (!item) return;
    fetch("/api/player/state", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ position: 0 })
    }).catch(function () {});
    var token = ++loadToken;
    var start = item.start == null ? 0 : Number(item.start) || 0;
    audio.src = "/api/track/audio?path=" + encodeURIComponent(item.path);
    var begin = function () {
      if (token !== loadToken) return;
      if (start) {
        try { audio.currentTime = start; } catch (error) { /* not seekable yet */ }
      }
      audio.play().then(function () {
        if (token !== loadToken) return;
        playing = true;
        paintPlay();
        markRows();
        savePosition();
      }).catch(function (error) {
        playing = false;
        paintPlay();
        console.error("не удалось начать воспроизведение:", error);
      });
    };
    if (audio.readyState >= 1) begin();
    else audio.addEventListener("loadedmetadata", begin, { once: true });
  }

  function markRows() {
    var item = current();
    var key = item ? (item.key || item.path) : "";
    document.querySelectorAll(".track").forEach(function (row) {
      var on = (row.dataset.key || row.dataset.path) === key;
      row.classList.toggle("is-playing", on);
      var btn = row.querySelector(".t-play");
      if (btn) {
        btn.innerHTML = on ? playIcon() : ICON("play", "icon icon--fill");
        btn.setAttribute("aria-label", on && playing ? "Пауза" : "Слушать трек");
      }
    });
    if (typeof markPlaylistRows === "function") markPlaylistRows();
    if (typeof markCards === "function" && cardsBuilt) markCards();
  }

  function toggle() {
    var item = current();
    if (!item) return;
    if (audio.paused && virtualEnded(item)) {
      try { audio.currentTime = item.start == null ? 0 : Number(item.start); } catch (error) {}
    }
    if (audio.paused) {
      audio.play().then(function () { playing = true; paintPlay(); markRows(); }).catch(function () {});
    } else {
      audio.pause();
      playing = false;
      paintPlay();
      markRows();
      saveAll();
    }
  }

  function step(delta) {
    var next = index + delta;
    if (next < 0 || next >= queue.length) return;
    index = next;
    /* the reload asks the server for the index, so it has to move with the
       track, not stay on the one that was playing before "next" */
    fetch("/api/player/state", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ index: next, position: 0 })
    }).catch(function () {});
    paintBar();
    startCurrent();
  }

  function savePosition() {
    var item = current();
    if (!item) return;
    fetch("/api/player/state", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ position: relativeTime(item) })
    }).catch(function () {});
  }

  function saveAll() {
    var item = current();
    if (!item) return;
    fetch("/api/player/state", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ position: relativeTime(item), volume: audio.volume, muted: audio.muted })
    }).catch(function () {});
  }

  /* a click anywhere on a track row plays it; the small buttons keep their own
     jobs and are excluded here */
  document.addEventListener("click", function (event) {
    if (!event.target.closest) return;
    if (event.target.closest("[data-act]")) return;
    var row = event.target.closest(".track");
    if (!row) return;
    playTrack(row.dataset.key || row.dataset.path);
  });

  document.getElementById("rows").addEventListener("click", function (event) {
    var button = event.target.closest ? event.target.closest("[data-act]") : null;
    if (!button) return;
    var row = button.closest(".track");
    if (!row) return;
    var item = rowItem(row);
    if (button.getAttribute("data-act") === "next") insertNext(item);
    else appendItem(item);
  });

  /* ---------------- bar wiring ---------------- */

  var pop = bar.querySelector(".queue-pop");
  var qTotal = document.getElementById("q-total");
  var qNow = document.getElementById("q-now");
  var qList = document.getElementById("q-list");

  function paintQueue() {
    if (!pop || !qTotal || !qList) return;   /* called before the popover is wired */
    qTotal.textContent = String(queue.length);
    var item = current();
    qNow.hidden = !item;
    qNow.innerHTML = item
      ? '<span class="cover cover--sm" aria-hidden="true"><span class="cover-letter">' +
          esc((item.artist || item.title || "?")[0].toUpperCase()) +
          '</span><img class="cover-art" alt=""></span>' +
        '<div class="q-now-main"><div class="q-now-title">' + esc(item.title) + '</div>' +
        '<div class="q-now-sub"><span class="now-tag">сейчас</span></div></div>' +
        '<div class="q-dur">' + fmtTime(item.duration) + '</div>'
      : "";
    paintCover(qNow.querySelector(".cover"), folderOf(item ? item.path : ""), 48);
    var rest = queue.slice(index + 1);
    qList.innerHTML = rest.map(function (entry, i) {
      return '<li class="q-item" data-i="' + (index + 1 + i) + '">' +
        '<span class="q-i">' + (i + 1) + '</span>' +
        '<span class="q-line"><span class="q-title">' + esc(entry.title) + '</span>' +
        '<span class="q-artist">' + esc(entry.artist || "") + '</span></span>' +
        '<span class="q-dur">' + fmtTime(entry.duration) + '</span></li>';
    }).join("") || '<li class="q-item" style="color:var(--text-3)">дальше ничего</li>';
  }

  function setQueueOpen(open) {
    if (!pop) return;
    pop.setAttribute("data-open", open ? "true" : "false");
    queueBtn.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) paintQueue();
  }

  var lyricsBtn = document.getElementById("lyrics-btn");
  var lyricsView = document.getElementById("lyrics-view");
  var lyBody = document.getElementById("ly-body");
  var lySub = document.getElementById("ly-sub");

  function closeLyrics() { if (lyricsView) lyricsView.hidden = true; }

  function openLyrics() {
    var item = current();
    if (!item || !lyricsView) return;
    lySub.textContent = item.artist ? item.artist + " — " + item.title : item.title;
    lyBody.textContent = "Читаю…";
    lyricsView.hidden = false;
    fetch("/api/track/lyrics?path=" + encodeURIComponent(item.path))
      .then(function (r) { return r.json(); })
      .then(function (body) {
        lyBody.textContent = (body.lyrics && body.lyrics.trim())
          ? body.lyrics
          : "У этого трека текста нет. Его можно добрать загрузчиком текстов.";
      })
      .catch(function () { lyBody.textContent = "Не удалось прочитать текст."; });
  }

  if (lyricsBtn) lyricsBtn.addEventListener("click", openLyrics);
  var lyClose = document.getElementById("ly-close");
  if (lyClose) lyClose.addEventListener("click", closeLyrics);
  if (lyricsView) {
    lyricsView.addEventListener("click", function (event) {
      if (event.target === lyricsView) closeLyrics();
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !lyricsView.hidden) { event.preventDefault(); closeLyrics(); }
    });
  }

  var moreClose = document.getElementById("more-close");
  if (moreClose) moreClose.addEventListener("click", function () { closeMore(true); });

  /* the rate has to survive a track change: assigning audio.src resets it */
  var RATE_KEY = "mx-rate";
  var rate = 1;
  try { rate = Number(window.localStorage.getItem(RATE_KEY)) || 1; } catch (error) { rate = 1; }

  function rateLabel(value) {
    return (value === Math.round(value) ? value.toFixed(1) : String(value)) + "×";
  }

  function paintRate() {
    audio.playbackRate = rate;
    var label = rateLabel(rate);
    var wide = document.getElementById("rate-btn");
    if (wide) wide.textContent = label;
    Array.prototype.forEach.call(document.querySelectorAll("[data-rate]"), function (button) {
      var on = Number(button.getAttribute("data-rate")) === rate;
      button.classList.toggle("is-on", on);
      if (button.hasAttribute("aria-pressed")) {
        button.setAttribute("aria-pressed", on ? "true" : "false");
      }
    });
  }

  function setRate(value) {
    rate = value || 1;
    try { window.localStorage.setItem(RATE_KEY, String(rate)); } catch (error) { /* private mode */ }
    paintRate();
  }

  Array.prototype.forEach.call(document.querySelectorAll("[data-rate]"), function (button) {
    button.addEventListener("click", function () {
      setRate(Number(button.getAttribute("data-rate")) || 1);
      var pop = document.getElementById("rate-pop");
      if (pop && button.parentNode === pop) {
        pop.hidden = true;
        document.getElementById("rate-btn").setAttribute("aria-expanded", "false");
      }
    });
  });

  var rateBtn = document.getElementById("rate-btn");
  var ratePop = document.getElementById("rate-pop");
  if (rateBtn && ratePop) {
    rateBtn.addEventListener("click", function (event) {
      event.stopPropagation();
      ratePop.hidden = !ratePop.hidden;
      rateBtn.setAttribute("aria-expanded", ratePop.hidden ? "false" : "true");
    });
    document.addEventListener("click", function (event) {
      if (ratePop.hidden) return;
      if (ratePop.contains(event.target) || rateBtn.contains(event.target)) return;
      ratePop.hidden = true;
      rateBtn.setAttribute("aria-expanded", "false");
    });
  }

  audio.addEventListener("loadedmetadata", paintRate);
  audio.addEventListener("play", function () { audio.playbackRate = rate; });
  paintRate();

  var moreAlbum = document.getElementById("more-album");
  if (moreAlbum) moreAlbum.addEventListener("click", function () {
    var item = current();
    if (!item) return;
    barMore.classList.remove("is-open");
    moreBtn.setAttribute("aria-expanded", "false");
    openAlbum(folderOf(item.path));
  });
  var moreLyrics = document.getElementById("more-lyrics");
  if (moreLyrics) moreLyrics.addEventListener("click", function () {
    barMore.classList.remove("is-open");
    moreBtn.setAttribute("aria-expanded", "false");
    openLyrics();
  });

  /* eject lives in the header: it has nothing to do with the library view */
  var headEject = document.getElementById("head-eject");
  if (headEject) headEject.addEventListener("click", function () {
    fetch("/api/volumes").then(function (r) { return r.json(); }).then(function (data) {
      var card = data.player && data.player.card;
      if (!card) { alertDialog("Карта не подключена", "Вставьте карту и повторите."); return; }
      confirmDialog("Извлечь карту?", card + " будет отключена.", "Извлечь", true)
        .then(function (sure) {
          if (!sure) return;
          return fetch("/api/eject", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ volume: card })
          }).then(function (r) { return r.json(); }).then(function (body) {
            if (!body.ejected) alertDialog("Извлечь не удалось", "Система занята картой.");
            else if (typeof cardVolume !== "undefined") { cardVolume.options.length = 0; }
          });
        });
    }).catch(function (error) { alertDialog("Не получилось", String(error)); });
  });

  function closeMore(returnFocus) {
    barMore.classList.remove("is-open");
    moreBtn.setAttribute("aria-expanded", "false");
    if (returnFocus) moreBtn.focus();
  }

  if (moreBtn) {
    moreBtn.addEventListener("click", function () {
      var open = !barMore.classList.contains("is-open");
      if (open) { setQueueOpen(false); collapseAlbums(); }
      barMore.classList.toggle("is-open", open);
      moreBtn.setAttribute("aria-expanded", open ? "true" : "false");
      if (open) {
        var first = barMore.querySelector(".secondary .icon-btn, .speed-chip, .more-row");
        if (first) first.focus();
      }
    });
    document.addEventListener("click", function (event) {
      if (!barMore.classList.contains("is-open")) return;
      if (barMore.contains(event.target) || moreBtn.contains(event.target)) return;
      closeMore(false);
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && barMore.classList.contains("is-open")) {
        event.preventDefault();
        closeMore(true);
      }
    });
  }

  queueBtn.addEventListener("click", function () {
    var open = pop.getAttribute("data-open") !== "true";
    if (open) closeMore(false);
    setQueueOpen(open);
  });

  qList.addEventListener("click", function (event) {
    var row = event.target.closest ? event.target.closest(".q-item[data-i]") : null;
    if (!row) return;
    var chosen = Number(row.getAttribute("data-i"));
    index = chosen;
    fetch("/api/player/state", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ index: chosen, position: 0 })
    }).catch(function () {});
    setQueueOpen(false);
    paintBar();
    startCurrent();
  });

  document.getElementById("q-clear").addEventListener("click", function () {
    queue = [];
    index = -1;
    audio.pause();
    audio.removeAttribute("src");
    playing = false;
    paintBar();
    paintQueue();
    fetch("/api/player/queue", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "clear" })
    }).catch(function () {});
  });

  playBtn.addEventListener("click", toggle);
  prevBtn.addEventListener("click", function () { step(-1); });
  nextBtn.addEventListener("click", function () { step(1); });

  audio.addEventListener("timeupdate", function () {
    var item = current();
    paintProgress(relativeTime(item), item ? item.duration : audio.duration);
    if (item && virtualEnded(item)) {
      if (index < queue.length - 1) {
        step(1);
      } else {
        audio.pause();
        playing = false;
        paintPlay();
        markRows();
      }
      return;
    }
    if (Date.now() - saveTimer > 5000) { saveTimer = Date.now(); savePosition(); }
  });
  audio.addEventListener("playing", function () { playing = true; paintPlay(); markRows(); });
  audio.addEventListener("pause", function () { playing = false; paintPlay(); markRows(); });
  audio.addEventListener("ended", function () {
    if (index < queue.length - 1) { step(1); } else { playing = false; paintPlay(); markRows(); }
  });
  audio.addEventListener("error", function () {
    console.error("трек не открылся:", audio.src);
    playing = false;
    paintPlay();
  });

  function seekTo(clientX) {
    var item = current();
    var box = rail.getBoundingClientRect();
    var pct = Math.min(1, Math.max(0, (clientX - box.left) / box.width));
    var total = (item && item.duration) || audio.duration || 0;
    var start = item && item.start != null ? Number(item.start) : 0;
    var value = pct * total;
    var target = start + value;
    if (item && item.end != null) target = Math.min(target, Number(item.end));
    if (isFinite(audio.duration)) audio.currentTime = target;
    paintProgress(value, total);
  }

  rail.addEventListener("pointerdown", function (event) {
    if (!current()) return;
    dragging = true;
    rail.classList.add("is-dragging");
    seekTo(event.clientX);
    rail.setPointerCapture(event.pointerId);
    event.preventDefault();
  });
  rail.addEventListener("pointermove", function (event) {
    if (!dragging) {
      var box = rail.getBoundingClientRect();
      var pct = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
      var total = (current() && current().duration) || 0;
      tip.textContent = fmtTime(pct * total);
      tip.classList.add("shown");
      tip.style.left = pct * 100 + "%";
      return;
    }
    seekTo(event.clientX);
  });
  rail.addEventListener("pointerup", function () {
    if (!dragging) return;
    dragging = false;
    rail.classList.remove("is-dragging");
    savePosition();
  });
  rail.addEventListener("pointerleave", function () { tip.classList.remove("shown"); });
  rail.addEventListener("keydown", function (event) {
    var keys = ["ArrowLeft", "ArrowRight"];
    if (keys.indexOf(event.key) < 0) return;
    var item = current();
    var start = item && item.start != null ? Number(item.start) : 0;
    var total = (item && item.duration) || audio.duration || 0;
    var delta = event.key === "ArrowRight" ? 5 : -5;
    var value = Math.max(0, Math.min(total, relativeTime(item) + delta));
    audio.currentTime = start + value;
    paintProgress(value, total);
    event.preventDefault();
  });

  /* one function owns the whole volume block: slider position, its fill, the
     icon and the button state can never disagree again */
  function paintVolume() {
    var level = audio.muted ? 0 : audio.volume;
    var percent = Math.round(level * 100);
    var silent = audio.muted || level === 0;
    vol.value = String(percent);
    vol.style.setProperty("--vol", percent + "%");
    volUse.setAttribute("href", silent ? "#i-mute" : "#i-volume");
    volumeBox.classList.toggle("is-muted", silent);
    muteBtn.classList.toggle("is-muted", silent);
    muteBtn.setAttribute("aria-pressed", silent ? "true" : "false");
    muteBtn.setAttribute("aria-label", silent ? "Включить звук" : "Выключить звук");
  }

  vol.addEventListener("input", function () {
    if (audio.muted) audio.muted = false;
    audio.volume = Number(vol.value) / 100;
    if (audio.volume > 0) lastVolume = audio.volume;
    paintVolume();
    saveAll();
  });

  muteBtn.addEventListener("click", function () {
    if (audio.muted) {
      audio.muted = false;
      audio.volume = lastVolume || 0.72;
    } else {
      if (audio.volume > 0) lastVolume = audio.volume;
      audio.muted = true;
    }
    paintVolume();
    saveAll();
  });

  bar.querySelector('[data-role="shuffle"]').addEventListener("click", function (event) {
    var on = event.currentTarget.classList.toggle("is-on");
    event.currentTarget.setAttribute("aria-pressed", on ? "true" : "false");
  });
  bar.querySelector('[data-role="repeat"]').addEventListener("click", function (event) {
    var on = event.currentTarget.classList.toggle("is-on");
    event.currentTarget.setAttribute("aria-pressed", on ? "true" : "false");
    event.currentTarget.setAttribute("aria-label", on ? "Повтор очереди" : "Повтор выключен");
  });

  /* ---------------- playlists ---------------- */

  var plList = document.getElementById("pl-list");
  var plPane = document.getElementById("pl-pane");
  var plAdd = document.getElementById("pl-add");
  var plSave = document.getElementById("pl-save");
  var viewLibrary = document.getElementById("view-library");
  var viewPlaylists = document.getElementById("view-playlists");
  var viewCard = document.getElementById("view-card");

  var playlists = [];      /* [{name, id, tracks, duration}] */
  var openName = "";       /* the playlist shown in the pane */
  var openKey = "";        /* its path under /music, extension included */
  var openId = "";
  var openEntries = [];    /* [{path, title, duration}] of the open playlist */
  var creating = false;

  function fmtLong(sec) {
    sec = Math.max(0, Math.round(sec || 0));
    var h = Math.floor(sec / 3600), m = Math.round((sec % 3600) / 60);
    if (h) return h + " ч " + m + " мин";
    if (m) return m + " мин";
    return sec + " с";
  }

  function playlistCount(n) {
    var tens = n % 100, ones = n % 10;
    if (tens >= 11 && tens <= 14) return n + " плейлистов";
    if (ones === 1) return n + " плейлист";
    if (ones >= 2 && ones <= 4) return n + " плейлиста";
    return n + " плейлистов";
  }

  function countLabel(n) {
    var tens = n % 100, ones = n % 10;
    if (tens >= 11 && tens <= 14) return n + " треков";
    if (ones === 1) return n + " трек";
    if (ones >= 2 && ones <= 4) return n + " трека";
    return n + " треков";
  }

  function showView(name) {
    var library = name === "library";
    if (name !== "library" && typeof exportMode !== "undefined" && exportMode) setExportMode(false);
    viewLibrary.hidden = !library;
    viewPlaylists.hidden = name !== "playlists";
    if (viewCard) viewCard.hidden = name !== "card";
    if (name === "card") loadCard();
    Array.prototype.forEach.call(document.querySelectorAll(".tab"), function (tab) {
      var on = tab.getAttribute("data-view") === name;
      tab.classList.toggle("is-on", on);
      tab.setAttribute("aria-selected", on ? "true" : "false");
    });
    if (library) {
      libCount.textContent = rows.dataset.count || "";
    } else {
      libCount.textContent = playlistCount(playlists.length);
      paintSaveButton();
      if (!playlists.length) loadPlaylists();
    }
  }

  function loadPlaylists() {
    return fetch("/api/playlists")
      .then(function (r) { return r.json(); })
      .then(function (data) {
        playlists = data.playlists || [];
        if (!viewPlaylists.hidden) libCount.textContent = playlistCount(playlists.length);
        renderPlaylistList();
      })
      .catch(function (error) {
        plList.innerHTML = '<li class="pl-new"><span class="pl-hint is-error">список недоступен</span></li>';
        console.error(error);
      });
  }

  function renderPlaylistList() {
    plList.innerHTML = playlists.map(function (item) {
      var on = item.path === openKey;
      var sub = item.kind === "album"
        ? item.folder + " · " + item.tracks
        : item.tracks + " · " + fmtLong(item.duration);
      return '<li class="pl-item"><button class="pl-row' + (on ? " is-active" : "") +
        '" type="button" data-pl="' + esc(item.path) + '"' + (on ? ' aria-current="true"' : "") + '>' +
        '<span class="pl-name">' + esc(item.name) + '</span>' +
        '<span class="pl-meta">' + esc(sub) + '</span>' +
        '</button></li>';
    }).join("");
    if (creating) {
      var li = document.createElement("li");
      li.className = "pl-new";
      li.innerHTML = '<input class="pl-edit" type="text" placeholder="Новый плейлист" ' +
        'aria-label="Название нового плейлиста" data-role="new-name" autocomplete="off">' +
        '<span class="pl-hint" id="pl-hint">Enter — создать, Esc — отмена</span>';
      plList.appendChild(li);
      var input = li.querySelector("input");
      input.addEventListener("keydown", function (event) {
        if (event.key === "Enter") { event.preventDefault(); createPlaylist(input); }
        if (event.key === "Escape") { event.preventDefault(); cancelCreate(); }
      });
      input.addEventListener("input", function () {
        var hint = document.getElementById("pl-hint");
        hint.classList.remove("is-error");
        hint.textContent = "Enter — создать, Esc — отмена";
      });
      input.focus();
    }
  }

  function cancelCreate() {
    creating = false;
    renderPlaylistList();
    plAdd.focus();
  }

  function createPlaylist(input) {
    var name = (input.value || "").trim();
    var hint = document.getElementById("pl-hint");
    if (!name) { hint.textContent = "нужно имя"; hint.classList.add("is-error"); return; }
    var taken = playlists.some(function (item) {
      return item.name.toLowerCase() === name.toLowerCase();
    });
    if (taken) {
      hint.textContent = "«" + name + "» уже есть";
      hint.classList.add("is-error");
      return;
    }
    fetch("/api/playlists/" + encodeURIComponent(name), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ entries: [], allow_empty: true })
    }).then(function (r) { return r.json(); }).then(function (body) {
      if (body.error) throw new Error(body.error);
      creating = false;
      openName = body.name || name;
      openKey = body.path || "";
      openId = body.id || "";
      return loadPlaylists().then(function () { openPlaylist(openKey); });
    }).catch(function (error) {
      hint.textContent = "не получилось: " + String(error.message || error);
      hint.classList.add("is-error");
    });
  }

  function openPlaylist(key) {
    openKey = key;
    openName = key.split("/").pop().replace(/\.m3u8?$/i, "");
    renderPlaylistList();
    paintSaveButton();
    plPane.innerHTML = '<div class="pl-placeholder">Читаю плейлист…</div>';
    fetch("/api/playlists/" + encodeURIComponent(key))
      .then(function (r) { return r.json(); })
      .then(function (body) {
        if (body.error) throw new Error(body.error);
        openId = body.id || "";
        openEntries = body.entries || [];
        renderPane();
      })
      .catch(function (error) {
        plPane.innerHTML = '<div class="pl-placeholder">не удалось прочитать плейлист — ' +
          esc(String(error.message || error)) + '</div>';
      });
  }

  function renderPane() {
    var total = openEntries.reduce(function (sum, entry) { return sum + (entry.duration || 0); }, 0);
    var rowsHTML = openEntries.map(function (entry, i) {
      var item = entryItem(entry);
      return '<li class="pl-track" data-i="' + i + '" data-path="' + esc(item.path) +
        '" data-key="' + esc(item.key) + '">' +
        '<img class="pl-t-art" alt="" loading="lazy" decoding="async" src="' + coverUrl(folderOf(item.path), 48) + '">' +
        '<button class="pl-t-play" type="button" data-act="play" aria-label="Слушать «' + esc(item.title) + '">' +
          ICON("play", "icon icon--fill") + '</button>' +
        '<span class="pl-t-text"><span class="pl-t-name">' + esc(item.title) + '</span>' +
          (item.artist ? '<span class="pl-t-artist">' + esc(item.artist) + '</span>' : "") + '</span>' +
        '<span class="pl-t-dur">' + fmtTime(item.duration) + '</span>' +
        '<button class="pl-t-up" type="button" data-act="up" aria-label="Выше"' + (i === 0 ? " disabled" : "") + '>↑</button>' +
        '<button class="pl-t-remove" type="button" data-act="remove" aria-label="Убрать «' + esc(item.title) + '»">' +
          ICON("close", "icon") + '</button>' +
        '</li>';
    }).join("");
    plPane.innerHTML =
      '<header class="pl-head"><div class="pl-head-main">' +
        '<span class="pl-art" id="pl-art" aria-hidden="true"></span>' +
        '<div><h2 class="pl-title"><button class="pl-name-btn" type="button" data-act="rename" title="Переименовать">' +
          esc(openName) + '</button></h2>' +
        '<p class="pl-sub">' + countLabel(openEntries.length) + ' · ' + fmtLong(total) + '</p></div>' +
      '</div><div class="pl-actions">' +
        '<button class="btn-play" type="button" data-act="play-all"' + (openEntries.length ? "" : " disabled") + '>' +
          ICON("play", "icon icon--fill") + 'Играть</button>' +
        '<button class="btn-ghost" type="button" data-act="queue-all"' + (openEntries.length ? "" : " disabled") + '>В очередь</button>' +
        (openKey.indexOf("_Playlists/") === 0
          ? '<button class="btn-ghost" type="button" data-act="compare">Сравнить с картой</button>'
          : "") +
        '<button class="btn-ghost is-danger" type="button" data-act="delete">Удалить</button>' +
      '</div></header>' +
      (openEntries.length
        ? '<ul class="pl-tracks">' + rowsHTML + '</ul>'
        : '<p class="pl-none">Плейлист пуст. Соберите очередь в библиотеке и нажмите ' +
          '«Сохранить очередь» слева.</p>');
    Array.prototype.forEach.call(plPane.querySelectorAll(".pl-t-art"), function (img) {
      img.addEventListener("error", function () { img.style.visibility = "hidden"; });
    });
    paintPlaylistArt();
    markPlaylistRows();
    if (typeof paintSaveButton === "function") paintSaveButton();
  }

  function paintPlaylistArt() {
    var art = document.getElementById("pl-art");
    if (!art) return;
    var folders = [];
    var own = openKey.indexOf("/") >= 0 ? folderOf(openKey) : "";
    openEntries.forEach(function (entry) {
      // an album rip writes bare file names; the cover is the playlist's own folder
      var folder = String(entry.path || "").indexOf("/") >= 0 ? folderOf(entry.path) : own;
      if (folder && folders.indexOf(folder) < 0) folders.push(folder);
    });
    folders = folders.slice(0, 4);
    if (!folders.length) {
      art.innerHTML = '<span class="letter">—</span>';
      return;
    }
    art.classList.toggle("is-single", folders.length === 1);
    art.innerHTML = folders.map(function (folder) {
      return '<img alt="" src="' + coverUrl(folder, 160) + '">';
    }).join("");
    Array.prototype.forEach.call(art.querySelectorAll("img"), function (img) {
      img.addEventListener("error", function () {
        img.remove();
        if (!art.querySelector("img")) art.innerHTML = '<span class="letter">—</span>';
      });
    });
  }

  function entryItem(entry) {
    var label = entry.title || String(entry.path || "").split("/").pop() || "";
    var cut = label.indexOf(" - ");
    var start = entry.start == null ? null : Number(entry.start);
    var end = entry.end == null ? null : Number(entry.end);
    return {
      path: entry.path,
      key: trackKey(entry.path, start),
      title: cut > 0 ? label.slice(cut + 3) : label,
      artist: cut > 0 ? label.slice(0, cut) : "",
      duration: entry.duration || 0,
      start: start,
      end: end
    };
  }

  function markPlaylistRows() {
    var item = current();
    var key = item ? (item.key || item.path) : "";
    Array.prototype.forEach.call(plPane.querySelectorAll(".pl-track"), function (row) {
      var on = (row.getAttribute("data-key") || row.getAttribute("data-path")) === key;
      row.classList.toggle("is-playing", on);
      var btn = row.querySelector('[data-act="play"]');
      if (btn) btn.innerHTML = on ? playIcon() : ICON("play", "icon icon--fill");
    });
  }

  function playlistItems() {
    return openEntries.map(entryItem);
  }

  function playAll() {
    if (!openEntries.length) return;
    setQueue(playlistItems(), 0);
    startCurrent();
  }

  function queueAll() {
    if (!openEntries.length) return;
    var items = playlistItems();
    if (!queue.length || index < 0) {
      setQueue(items, 0);
      var item = current();
      audio.src = "/api/track/audio?path=" + encodeURIComponent(item.path);
      var start = item.start == null ? 0 : Number(item.start) || 0;
      audio.addEventListener("loadedmetadata", function once() {
        audio.removeEventListener("loadedmetadata", once);
        if (start) {
          try { audio.currentTime = start; } catch (error) { /* not seekable yet */ }
        }
      });
      playing = false;
      paintBar();
      paintPlay();
      markRows();
      return;
    }
    queue = queue.concat(items);
    paintBar();
    saveQueue(queue, index);
  }

  /* the playlist becomes the queue from here on; the same row pauses it */
  function playFromList(i) {
    var item = entryItem(openEntries[i]);
    if (current() && (current().key || current().path) === item.key) { toggle(); return; }
    setQueue(playlistItems(), i);
    startCurrent();
  }

  function saveEntries() {
    return fetch("/api/playlists/" + encodeURIComponent(openKey), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: openId, entries: openEntries })
    }).then(function (r) { return r.json(); });
  }

  function renamePlaylist() {
    promptDialog("Новое имя плейлиста", openName).then(function (wanted) {
      if (!wanted || wanted.trim() === openName) return;
      return fetch("/api/playlists/" + encodeURIComponent(openKey) + "/rename", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: wanted.trim() })
      }).then(function (r) { return r.json(); }).then(function (body) {
        if (body.error) throw new Error(body.error);
        openKey = body.path;
        openName = body.name;
        return loadPlaylists().then(function () { openPlaylist(openKey); });
      });
    }).catch(function (error) {
      alertDialog("Не получилось", String(error.message || error));
    });
  }

  function compareWithCard() {
    fetch("/api/playlists/" + encodeURIComponent(openKey) + "/compare")
      .then(function (r) { return r.json(); })
      .then(function (body) {
        if (body.error) throw new Error(body.error);
        showCompare(body);
      })
      .catch(function (error) {
        alertDialog("Не получилось", String(error.message || error));
      });
  }

  function showCompare(body) {
    var box = document.getElementById("pl-compare");
    var state = { same: "Копии совпадают", nas: "Изменено на NAS", device: "Изменено на карте",
                  conflict: "Изменено с обеих сторон" }[body.state] || body.state;
    document.getElementById("pc-lead").textContent = state +
      (body.device_present ? "" : " · на карте копии нет");
    document.getElementById("pc-nas").innerHTML = body.nas.map(function (entry) {
      return "<li>" + esc(entry.title || entry.path) + "</li>";
    }).join("") || "<li>пусто</li>";
    document.getElementById("pc-device").innerHTML = body.device.map(function (entry) {
      return "<li>" + esc(entry.title || entry.path) + "</li>";
    }).join("") || "<li>пусто</li>";
    box.dataset.key = body.path;
    box.hidden = false;
  }

  function closeCompare() {
    document.getElementById("pl-compare").hidden = true;
  }

  function applyCompare(side) {
    var box = document.getElementById("pl-compare");
    var key = box.dataset.key;
    fetch("/api/playlists/" + encodeURIComponent(key) + "/apply", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ side: side })
    }).then(function (r) { return r.json(); }).then(function (body) {
      if (body.error) throw new Error(body.error);
      closeCompare();
      openPlaylist(key);
      loadPlaylists();
    }).catch(function (error) {
      alertDialog("Не получилось", String(error.message || error));
    });
  }

  document.getElementById("pc-close").addEventListener("click", closeCompare);
  document.getElementById("pc-take-nas").addEventListener("click", function () { applyCompare("nas"); });
  document.getElementById("pc-take-device").addEventListener("click", function () { applyCompare("device"); });

  function removeEntry(i) {
    openEntries.splice(i, 1);
    fetch("/api/playlists/" + encodeURIComponent(openKey), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: openId, entries: openEntries, allow_empty: true })
    }).then(function (r) { return r.json(); }).then(function (body) {
      if (body.error) throw new Error(body.error);
      renderPane();
      return loadPlaylists();
    }).catch(function (error) {
      console.error("не удалось сохранить плейлист:", error);
      openPlaylist(openKey);
    });
  }

  /* queue -> playlist: the two are separate things that convert into each other */
  function saveQueueToPlaylist() {
    if (!openKey || !queue.length) return;
    var entries = queue.map(function (item) {
      return { path: item.path, title: item.title, artist: item.artist || "",
               duration: item.duration || 0,
               start: item.start == null ? null : item.start,
               end: item.end == null ? null : item.end };
    });
    fetch("/api/playlists/" + encodeURIComponent(openKey), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: openId, entries: entries })
    }).then(function (r) { return r.json(); }).then(function (body) {
      if (body.error) throw new Error(body.error);
      openEntries = entries;
      renderPane();
      return loadPlaylists();
    }).catch(function (error) { console.error("очередь не сохранилась:", error); });
  }

  function paintSaveButton() {
    plSave.disabled = !openName || !queue.length;
    plSave.textContent = queue.length
      ? "Сохранить очередь (" + queue.length + ")"
      : "Сохранить очередь";
  }

  function deletePlaylist() {
    confirmDialog("Удалить «" + openName + "»?", openKey, "Удалить", true).then(function (sure) {
      if (!sure) return;
      fetch("/api/playlists/" + encodeURIComponent(openKey), { method: "DELETE" })
      .then(function (r) { return r.json(); })
        .then(function () {
          openName = ""; openKey = ""; openId = ""; openEntries = [];
          plPane.innerHTML = '<div class="pl-placeholder" id="pl-placeholder">Выберите плейлист слева</div>';
          return loadPlaylists();
        })
        .catch(function (error) { console.error(error); });
    });
  }

  plSave.addEventListener("click", saveQueueToPlaylist);

  plList.addEventListener("click", function (event) {
    var row = event.target.closest ? event.target.closest(".pl-row") : null;
    if (row) openPlaylist(row.getAttribute("data-pl"));
  });

  plAdd.addEventListener("click", function () {
    if (creating) { var currentInput = plList.querySelector(".pl-edit"); if (currentInput) currentInput.focus(); return; }
    creating = true;
    renderPlaylistList();
    plList.scrollTop = plList.scrollHeight;
  });

  plPane.addEventListener("click", function (event) {
    var action = event.target.closest ? event.target.closest("[data-act]") : null;
    if (!action) return;
    var act = action.getAttribute("data-act");
    if (act === "play-all") playAll();
    else if (act === "queue-all") queueAll();
    else if (act === "delete") deletePlaylist();
    else if (act === "rename") renamePlaylist();
    else if (act === "compare") compareWithCard();
    else if (act === "up") {
      var upRow = action.closest(".pl-track");
      var upIndex = Number(upRow.getAttribute("data-i"));
      if (upIndex > 0) {
        var moved = openEntries.splice(upIndex, 1)[0];
        openEntries.splice(upIndex - 1, 0, moved);
        saveEntries().then(renderPane).catch(function (error) { console.error(error); });
      }
      return;
    }
    else {
      var row = action.closest(".pl-track");
      if (!row) return;
      var i = Number(row.getAttribute("data-i"));
      if (act === "play") playFromList(i);
      else if (act === "remove") removeEntry(i);
    }
  });

  Array.prototype.forEach.call(document.querySelectorAll(".tab"), function (tab) {
    tab.addEventListener("click", function () { showView(tab.getAttribute("data-view")); });
  });

  /* ---------------- long-hover hints ---------------- */

  var hintTimer = 0;
  var hintEl = null;
  var hintTarget = null;

  function hideHint() {
    clearTimeout(hintTimer);
    hintTarget = null;
    if (hintEl) { hintEl.remove(); hintEl = null; }
  }

  function showHint(btn) {
    var text = btn.getAttribute("aria-label");
    if (!text) return;
    hintEl = document.createElement("div");
    hintEl.className = "hint";
    hintEl.setAttribute("role", "tooltip");
    hintEl.textContent = text;
    document.body.appendChild(hintEl);
    var box = btn.getBoundingClientRect();
    var tip = hintEl.getBoundingClientRect();
    var left = Math.min(window.innerWidth - tip.width - 8,
                        Math.max(8, box.left + box.width / 2 - tip.width / 2));
    var top = box.top - tip.height - 8;
    if (top < 8) top = box.bottom + 8;
    hintEl.style.left = left + "px";
    hintEl.style.top = top + "px";
  }

  /* a badge number is not a label: strip the decorative text before deciding */
  function ownText(btn) {
    var clone = btn.cloneNode(true);
    Array.prototype.forEach.call(
      clone.querySelectorAll(".qbadge, .badge, .count, .cover-letter"), function (node) {
        node.remove();
      });
    return String(clone.textContent || "").trim();
  }

  document.addEventListener("pointerover", function (event) {
    if (event.pointerType === "touch" || !event.target.closest) return;
    var btn = event.target.closest("[aria-label]");
    if (!btn || btn === hintTarget) return;
    if (ownText(btn)) return;
    hideHint();
    hintTarget = btn;
    hintTimer = setTimeout(function () {
      if (hintTarget === btn) showHint(btn);
    }, 650);
  });

  document.addEventListener("pointerout", function (event) {
    if (!event.target.closest) return;
    var btn = event.target.closest("[aria-label]");
    if (btn && btn === hintTarget) hideHint();
  });
  document.addEventListener("click", hideHint);
  window.addEventListener("scroll", hideHint, true);

  /* ---------------- one dialog for every question ---------------- */

  var dialogBox = document.getElementById("dialog");
  var dgTitle = document.getElementById("dg-title");
  var dgBody = document.getElementById("dg-body");
  var dgInput = document.getElementById("dg-input");
  var dgOk = document.getElementById("dg-ok");
  var dgCancel = document.getElementById("dg-cancel");
  var dialogResolve = null;

  function closeDialog(value) {
    if (!dialogBox || dialogBox.hidden) return;
    dialogBox.hidden = true;
    var finish = dialogResolve;
    dialogResolve = null;
    if (finish) finish(value);
  }

  /* opts: {title, body, ok, cancel, danger, input, value} -> Promise */
  function askDialog(opts) {
    if (!dialogBox) return Promise.resolve(false);
    if (dialogResolve) closeDialog(false);
    dgTitle.textContent = opts.title || "";
    dgBody.textContent = opts.body || "";
    dgBody.hidden = !opts.body;
    dgOk.textContent = opts.ok || "ОК";
    dgOk.classList.toggle("is-danger", !!opts.danger);
    dgCancel.hidden = opts.cancel === false;
    dgCancel.textContent = opts.cancelLabel || "Отмена";
    dgInput.hidden = !opts.input;
    dgInput.value = opts.value || "";
    dialogBox.hidden = false;
    window.requestAnimationFrame(function () {
      if (opts.input) { dgInput.focus(); dgInput.select(); }
      else dgOk.focus();
    });
    return new Promise(function (resolve) { dialogResolve = resolve; });
  }

  if (dialogBox) {
    dgOk.addEventListener("click", function () {
      closeDialog(dgInput.hidden ? true : dgInput.value);
    });
    dgCancel.addEventListener("click", function () { closeDialog(false); });
    dialogBox.addEventListener("click", function (event) {
      if (event.target === dialogBox) closeDialog(false);
    });
    dgInput.addEventListener("keydown", function (event) {
      if (event.key === "Enter") { event.preventDefault(); closeDialog(dgInput.value); }
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !dialogBox.hidden) { event.preventDefault(); closeDialog(false); }
    });
  }

  function confirmDialog(title, body, ok, danger) {
    return askDialog({ title: title, body: body, ok: ok || "ОК", danger: danger });
  }

  function promptDialog(title, value) {
    return askDialog({ title: title, input: true, value: value, ok: "Сохранить" });
  }

  function alertDialog(title, body) {
    return askDialog({ title: title, body: body, ok: "Понятно", cancel: false });
  }

  /* ---------------- the card ---------------- */

  var cardVolume = document.getElementById("card-volume");
  var cardRows = document.getElementById("card-rows");
  var cardSummary = document.getElementById("card-summary");
  var cardToken = 0;

  function cardStatus(row) {
    if (row.status === "same") return ["совпадает", ""];
    if (row.status === "differs") return ["отличается", "is-differs"];
    return ["только на карте", "is-only"];
  }

  function loadCard() {
    if (!cardRows) return;
    loadCardVolumes().then(readCard);
  }

  function readCard(keepScroll) {
    var volume = cardVolume.value;
    if (!volume) {
      cardRows.innerHTML = '<div class="skeleton-row">Карта не подключена</div>';
      cardSummary.textContent = "Карта не подключена";
      return Promise.resolve();
    }
    var token = ++cardToken;
    /* the page scrolls the whole view: swapping 300 rows for a skeleton and back
       throws the reader to the top, so the position is carried across */
    var y = keepScroll ? window.scrollY : 0;
    if (!cardRows.querySelector(".card-row")) {
      cardRows.innerHTML = '<div class="skeleton-row">Читаю карту…</div>';
    }
    return fetch("/api/card/compare?volume=" + encodeURIComponent(volume))
      .then(function (r) { return r.ok ? r.json() : { error: "не удалось" }; })
      .then(function (data) {
        if (token !== cardToken) return;
        if (data.error) { cardRows.innerHTML = '<div class="error-row">' + esc(data.error) + '</div>'; return; }
        var albums = data.albums || [];
        var totals = data.totals || {};
        cardSummary.textContent = (totals.all || 0) + " альбомов · совпадает " +
          (totals.same || 0) + " · отличается " + (totals.differs || 0) +
          ((totals.card_only || 0) ? " · только на карте " + totals.card_only : "");
        libCount.textContent = (totals.all || 0) + " на карте";
        cardRows.innerHTML = albums.map(function (row) {
          var status = cardStatus(row);
          return '<div class="card-row" data-path="' + esc(row.path) + '">' +
            '<span class="card-title">' + esc(row.display_title || row.path) + '</span>' +
            '<span class="card-tracks">' + (row.card_tracks || 0) + '</span>' +
            '<span class="card-status ' + status[1] + '">' + status[0] + '</span>' +
            '<span class="card-actions">' +
              '<button type="button" data-act="refresh">Обновить</button>' +
              '<button class="danger" type="button" data-act="delete">Удалить</button>' +
            '</span></div>';
        }).join("") || '<div class="skeleton-row">На карте нет альбомов</div>';
        if (keepScroll) {
          window.requestAnimationFrame(function () { window.scrollTo(0, y); });
        }
      })
      .catch(function (error) {
        if (token !== cardToken) return;
        cardRows.innerHTML = '<div class="error-row">карта недоступна — ' + esc(String(error)) + '</div>';
      });
  }

  function loadCardVolumes() {
    if (cardVolume.options.length) return Promise.resolve();
    return fetch("/api/volumes").then(function (r) { return r.json(); }).then(function (data) {
      var card = data.player && data.player.card;
      var list = (data.volumes || []).filter(function (vol) { return vol.role !== "internal"; });
      cardVolume.innerHTML = list.map(function (vol) {
        return '<option value="' + esc(vol.path) + '">' + esc(vol.name) + " · " + esc(vol.free || "") + "</option>";
      }).join("");
      if (card) cardVolume.value = card;
    }).catch(function () { /* keep the placeholder */ });
  }

  function cardRowFor(path) {
    return cardRows.querySelector('.card-row[data-path="' + CSS.escape(path) + '"]');
  }

  function cardNote(text) {
    var note = document.getElementById("card-note");
    if (!note) return;
    note.textContent = text || "";
    clearTimeout(cardNote.timer);
    if (text) cardNote.timer = setTimeout(function () { note.textContent = ""; }, 5000);
  }

  function setRowBusy(paths, on, kind) {
    paths.forEach(function (path) {
      var row = cardRowFor(path);
      if (!row) return;
      row.classList.toggle("is-busy", on);
      row.setAttribute("aria-busy", on ? "true" : "false");
      Array.prototype.forEach.call(row.querySelectorAll("button"), function (button) {
        button.disabled = on;
        if (!button.dataset.label) button.dataset.label = button.textContent;
        if (!on) { button.textContent = button.dataset.label; return; }
        var mine = button.getAttribute("data-act") === (kind === "delete" ? "delete" : "refresh");
        button.textContent = mine ? (kind === "delete" ? "Удаляю…" : "Обновляю…") : button.dataset.label;
      });
    });
  }

  function runCardJob(kind, target, button) {
    var volume = cardVolume.value;
    if (!volume) return;
    var paths = Array.isArray(target) ? target : [target];
    var verb = kind === "delete" ? "Удаляю" : "Обновляю";
    var what = paths.length === 1 ? paths[0] : paths.length + " альбомов";
    setRowBusy(paths, true, kind);
    cardNote(verb + ": " + what);
    return fetch("/api/card/" + kind, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ volume: volume, paths: paths })
    }).then(function (r) { return r.json(); }).then(function (body) {
      if (body.error) throw new Error(body.error);
      if (!body.job) return null;
      return new Promise(function (resolve, reject) {
        var wait = function () {
          fetch("/api/job/" + encodeURIComponent(body.job)).then(function (r) { return r.json(); })
            .then(function (job) {
              if (job.state === "running") {
                if (job.total) cardNote(verb + ": " + job.copied + " из " + job.total);
                setTimeout(wait, 700);
                return;
              }
              if (job.state === "error") {
                reject(new Error(job.error_detail || job.error || "не удалось"));
                return;
              }
              if (job.state === "cancelled") {
                cardNote("Отменено");
                resolve(job);
                return;
              }
              resolve(job);
            }).catch(reject);
        };
        wait();
      });
    }).then(function (job) {
      return readCard(true).then(function () {
        if (job && job.state === "cancelled") { cardNote("Отменено"); return; }
        var done = kind === "delete" ? "Удалено" : "Обновлено";
        cardNote(done + ": " + (paths.length === 1 ? paths[0] : paths.length + " альбомов"));
        if (kind !== "delete" && paths.length === 1) {
          var row = cardRowFor(paths[0]);
          if (row) {
            row.classList.add("is-done");
            setTimeout(function () { row.classList.remove("is-done"); }, 2200);
          }
        }
      });
    }).catch(function (error) {
      setRowBusy(paths, false, kind);
      cardNote("");
      alertDialog("Не получилось", String(error.message || error));
      return readCard(true);
    });
  }

  if (cardRows) {
    cardRows.addEventListener("click", function (event) {
      var button = event.target.closest("[data-act]");
      if (!button) return;
      var row = button.closest(".card-row");
      if (!row) return;
      var path = row.getAttribute("data-path");
      if (button.getAttribute("data-act") === "refresh") runCardJob("refresh", path, button);
      else {
        confirmDialog("Удалить с карты?", path, "Удалить", true).then(function (sure) {
          if (sure) runCardJob("delete", path, button);
        });
      }
    });
    cardVolume.addEventListener("change", loadCard);
    var cardRefreshAll = document.getElementById("card-refresh-all");
    if (cardRefreshAll) cardRefreshAll.addEventListener("click", function () {
      var paths = Array.prototype.filter.call(cardRows.querySelectorAll(".card-row"), function (row) {
        var status = row.querySelector(".card-status");
        return status && status.classList.contains("is-differs");
      }).map(function (row) { return row.getAttribute("data-path"); });
      if (!paths.length) {
        cardNote("Обновлять нечего — всё совпадает");
        return;
      }
      runCardJob("refresh", paths, null);
    });
    document.getElementById("card-eject").addEventListener("click", function () {
      var volume = cardVolume.value;
      if (!volume) return;
      confirmDialog("Извлечь карту?", volume, "Извлечь", true).then(function (sure) {
        if (!sure) return;
        return fetch("/api/eject", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ volume: volume })
        }).then(function (r) { return r.json(); }).then(function (body) {
          cardSummary.textContent = body.ejected ? "Карта извлечена" : "Извлечь не удалось";
          cardVolume.options.length = 0;
          loadCard();
        });
      }).catch(function (error) { alertDialog("Не получилось", String(error)); });
    });
  }

  /* ---------------- sticky toolbar ---------------- */

  var topBar = document.querySelector(".top");
  var lastScrollY = window.scrollY;

  function syncTopHeight() {
    if (topBar) {
      document.documentElement.style.setProperty("--top-h", topBar.offsetHeight + "px");
    }
  }

  function currentToolbar() {
    return document.querySelector(".view:not([hidden]) .lib-bar");
  }

  window.addEventListener("scroll", function () {
    var bar = currentToolbar();
    if (!bar) return;
    var y = window.scrollY;
    if (exportMode || exporting || y < 40) {
      bar.classList.remove("is-hidden");
    } else if (y > lastScrollY + 6) {
      bar.classList.add("is-hidden");
    } else if (y < lastScrollY - 4) {
      bar.classList.remove("is-hidden");
    }
    lastScrollY = y;
  }, { passive: true });

  syncTopHeight();
  window.addEventListener("resize", syncTopHeight);

  /* ---------------- resume an export after a reload ---------------- */

  (function resumeExport() {
    var saved = null;
    try { saved = JSON.parse(window.localStorage.getItem(EXPORT_KEY) || "null"); } catch (error) { saved = null; }
    if (!saved || !saved.job) return;
    if (Date.now() - (saved.at || 0) > 6 * 3600 * 1000) { forgetExport(); return; }
    fetch("/api/job/" + encodeURIComponent(saved.job))
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (job) {
        if (!job || job.state !== "running") { forgetExport(); return; }
        if (!exportMode) setExportMode(true);
        exporting = true;
        currentJob = saved.job;
        exProgress.hidden = false;
        exStage.textContent = "Экспорт продолжается";
        exDetail.textContent = "страница перезагружалась, задание на NAS не остановилось";
        exBar.querySelectorAll("button").forEach(function (btn) { btn.disabled = true; });
        exVolume.disabled = true;
        exCancel.disabled = false;
        pollExport(saved.job);
      })
      .catch(function () { forgetExport(); });
  })();

  /* ---------------- boot ---------------- */

  setMode(currentMode());
  syncFilterControls();
  watchMore();

  fetch("/api/manifest")
    .then(function (r) { return r.json(); })
    .then(renderLibrary)
    .catch(function (error) {
      rows.innerHTML = '<div class="error-row">манифест недоступен — ' + esc(String(error)) + '</div>';
    });

  fetch("/api/player/state")
    .then(function (r) { return r.json(); })
    .then(function (state) {
      if (state.volume != null) {
        audio.volume = state.volume;
        if (state.volume > 0) lastVolume = state.volume;
      }
      if (state.muted) audio.muted = true;
      paintVolume();
      if (state.queue && state.queue.length && state.index >= 0) {
        queue = state.queue;
        index = state.index;
        audio.src = "/api/track/audio?path=" + encodeURIComponent(queue[index].path);
        var savedStart = queue[index].start == null ? 0 : Number(queue[index].start) || 0;
        audio.addEventListener("loadedmetadata", function once() {
          audio.removeEventListener("loadedmetadata", once);
          try {
            if (state.position) audio.currentTime = savedStart + Number(state.position);
          } catch (error) { /* the browser refuses until it can seek */ }
          paintBar();
        });
        paintBar();
        paintQueue();
      }
    })
    .catch(function () {});
})();
