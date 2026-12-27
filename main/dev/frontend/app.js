// Фронтенд GdeSvet: карта Leaflet, список отключений, фильтры по ресурсу, периоду и поиску.
const UTILITIES = ["electricity", "water", "heating", "gas"];
const { t } = siteLanguage;
const REFRESH_MS = 5 * 60 * 1000;
const TZ = "Asia/Bishkek";
const ZONE_SIZE_M = 400; // сторона квадрата зоны отключения, в метрах
const ZONE_STYLE = {
  color: "#e5322d",    // рамка
  weight: 1.5,
  opacity: 0.7,
  fillColor: "#ff4d4d", // заливка
  fillOpacity: 0.35,
  interactive: false,   // зона не перехватывает клики, клик идёт в пин
};

// Иконки рисуем в 24x24 и красим через currentColor
const SVG = {
  electricity: '<svg viewBox="0 0 24 24"><path d="M13.5 2 5 13.5h5.5L9.500 22 19 10h-5.500z"/></svg>',
  water: '<svg viewBox="0 0 24 24"><path d="M12 2.500c3.500 4.500 6 7.500 6 11a6 6 0 0 1-12 0c0-3.500 2.500-6.500 6-11z"/></svg>',
  heating: '<svg viewBox="0 0 24 24"><path d="M3 3h18v18H3zm3 3v12h2.500V6zm4.500 0v12H13V6zm4.500 0v12H18V6z" fill-rule="evenodd"/></svg>',
  gas: '<svg viewBox="0 0 24 24"><path d="M12 2c.5 3.500 5.500 6 5.500 11.500a5.500 5.500 0 0 1-11 0c0-2 1-3.500 2-4.500 0 2 .8 3 1.800 3C10 9 10.500 5 12 2z"/></svg>',
};

const ICON_ARROW = '<svg class="li" viewBox="0 0 24 24"><path d="M4 12h16M14 6l6 6-6 6"/></svg>';
const ICON_EXT = '<svg class="li" viewBox="0 0 24 24"><path d="M14 4h6v6M20 4l-9 9M18 14v6H4V6h6"/></svg>';
const ICON_X = '<svg class="li" viewBox="0 0 24 24"><path d="M5 5l14 14M19 5 5 19"/></svg>';

const clockOptions = { timeZone: TZ, hour: "2-digit", minute: "2-digit", hourCycle: "h23" };
const dayOptions = { timeZone: TZ, day: "numeric", month: "long" };
let timeFmt = new Intl.DateTimeFormat(siteLanguage.locale, clockOptions);
let dayFmt = new Intl.DateTimeFormat(siteLanguage.locale, dayOptions);
const isoDayFmt = new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" });

const state = {
  outages: [], utility: "", period: "today", query: "", selected: null, selectedPoint: null, view: "map",
  loaded: null, updatedAt: null, error: null,
};
const phone = window.matchMedia("(max-width: 700px)");
let markers = new Map(); // ID отключения -> маркер
let pointMarkers = new Map(); // координаты -> маркер
const markersLayer = L.layerGroup();

const map = L.map("map", { zoomControl: false }).setView([42.8746, 74.6122], 12);
const zoomControl = L.control.zoom({ position: "topright", zoomInTitle: t("zoomIn"), zoomOutTitle: t("zoomOut") }).addTo(map);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: "&copy; <a href='https://www.openstreetmap.org/copyright'>OpenStreetMap</a>",
}).addTo(map);
markersLayer.addTo(map);

const $ = (id) => document.getElementById(id);

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

function fillIcons() {
  document.querySelectorAll("[data-icon]").forEach((el) => {
    el.classList.add("u-" + el.dataset.icon);
    el.innerHTML = SVG[el.dataset.icon];
  });
}

function isoDay(date) {
  const parts = Object.fromEntries(isoDayFmt.formatToParts(date).map(({ type, value }) => [type, value]));
  return [parts.year, parts.month, parts.day].join("-");
}

/* ---------- Форматирование времени ---------- */

function dayLabel(outage) {
  return dayFmt.format(new Date(outage.starts_at));
}

function timeRange(o) {
  if (o.date_only) {
    const start = dayLabel(o);
    // В API конец диапазона — полночь после последнего указанного дня.
    const last = o.ends_at ? dayFmt.format(new Date(Date.parse(o.ends_at) - 1)) : start;
    return (last === start ? start : `${start} – ${last}`) + " · " + t("noTime");
  }
  const start = timeFmt.format(new Date(o.starts_at));
  if (!o.ends_at) return `${t("fromTime", start)} · ${dayLabel(o)}`;
  const end = new Date(o.ends_at);
  if (isoDay(new Date(o.starts_at)) !== isoDay(end)) {
    return `${dayLabel(o)}, ${start} → ${dayFmt.format(end)}, ${timeFmt.format(end)}`;
  }
  return `${start} → ${timeFmt.format(end)} · ${dayLabel(o)}`;
}

function sourceLink(o) {
  if (!o.source_url || !/^https?:\/\//i.test(o.source_url)) return "";
  return `<a href="${escapeHtml(o.source_url)}" target="_blank" rel="noopener">${t("source")} ↗</a>`;
}

function showError(message) {
  const box = $("error");
  box.textContent = message || "";
  box.hidden = !message;
}

let toastTimer;
function toast(text) {
  const box = $("toast");
  box.textContent = text;
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { box.hidden = true; }, 2600);
}

async function getJson(url) {
  const resp = await fetch(url);
  if (!resp.ok) throw new Error(`${url}: ${resp.status}`);
  return resp.json();
}

/* ---------- Фильтры ---------- */

function periodQuery() {
  const now = new Date();
  if (state.period === "today") return "?date=" + isoDay(now);
  if (state.period === "tomorrow") return "?date=" + isoDay(new Date(now.getTime() + 86400000));
  const monday = new Date(isoDay(now) + "T00:00:00Z");
  monday.setUTCDate(monday.getUTCDate() - (monday.getUTCDay() + 6) % 7);
  return "?date=" + isoDay(monday) + "&days=7";
}

function matchesQuery(o) {
  const q = state.query.trim().toLowerCase();
  if (!q) return true;
  return [o.area, o.area_raw, o.reason, t(o.utility), ...mapPoints(o).map(p => p.name)]
    .some((s) => (s ?? "").toLowerCase().includes(q));
}

function visibleOutages() {
  const rank = { active: 0, planned: 1, finished: 2 };
  return state.outages
    .filter((o) => matchesQuery(o) && (!state.utility || o.utility === state.utility))
    .sort((a, b) => rank[a.status] - rank[b.status] || a.starts_at.localeCompare(b.starts_at));
}

/* ---------- Отрисовка ---------- */

const periodLabels = {
  today: { count: "countToday", empty: "emptyToday" },
  tomorrow: { count: "countTomorrow", empty: "emptyTomorrow" },
  week: { count: "countWeek", empty: "emptyWeek" },
};

// жёлтая черта переезжает под выбранный период
function renderTabs() {
  document.querySelectorAll("#period button").forEach((b) => b.classList.toggle("on", b.dataset.period === state.period));
  const active = document.querySelector("#period button.on");
  const line = $("tab-line");
  line.style.width = active.offsetWidth + "px";
  line.style.transform = `translateX(${active.offsetLeft}px)`;
}

function renderStatus() {
  const box = $("side-status");
  const total = state.outages.filter(matchesQuery).length;
  if (!total && state.error) {
    box.innerHTML = `${t("serverOffline")}<small>${t("outagesFailed")}</small>`;
  } else if (!total) {
    box.textContent = emptyText();
  } else {
    box.innerHTML = `${t(periodLabels[state.period].count, total)}<small>${t("pickResource")}</small>`;
  }
}

function emptyText() {
  if (state.error && !state.outages.length) return t("serverOffline");
  if (!state.loaded) return t("loading");
  if (state.query.trim()) return t("noMatches");
  return t(periodLabels[state.period].empty);
}

function renderCounts() {
  const base = state.outages.filter(matchesQuery);
  for (const u of UTILITIES) {
    document.querySelector(`[data-count="${u}"]`).textContent = base.filter((o) => o.utility === u).length;
  }
  $("resources").classList.toggle("filtered", Boolean(state.utility));
  document.querySelectorAll("#resources button").forEach((b) => b.classList.toggle("on", b.dataset.utility === state.utility));
}

function mapKey(o) {
  return Number.isFinite(o.lat) && Number.isFinite(o.lon)
    ? `${o.lat},${o.lon},${o.precision ?? "area"}`
    : null;
}

function mapPoints(o) {
  const points = Array.isArray(o.map_points) ? o.map_points.filter(p => p && mapKey(p)) : [];
  // API до обновления и старые записи по-прежнему поддерживаются.
  if (!points.length && mapKey(o)) points.push({ lat: o.lat, lon: o.lon, precision: o.precision, name: o.area_raw });
  return [...new Map(points.map(p => [mapKey(p), p])).values()];
}

function locationTag(o, point = null) {
  const points = point ? [point] : mapPoints(o);
  if (!points.length) return `<span class="tag nomap">${t("notMapped")}</span>`;
  return points.every(p => p.precision === "house") ? "" : `<span class="tag nomap">${t("approximate")}</span>`;
}

function itemHtml(o) {
  const mapped = mapPoints(o).length;
  const emergency = o.kind === "emergency";
  const tags = `<span class="tag ${o.status}">${t(o.status)}</span>` +
    (emergency ? `<span class="tag emergency">${t("emergency")}</span>` : "") +
    locationTag(o);
  return `
    <li><button type="button" class="item u-${o.utility}${emergency ? " emergency" : ""}${mapped ? "" : " unmapped"}${state.selected === o.id ? " sel" : ""}" data-id="${o.id}">
      <span class="ico">${SVG[o.utility]}</span>
      <span class="item-body">
        <div class="item-title">${escapeHtml(o.area_raw)}</div>
        <div class="item-meta">${escapeHtml(timeRange(o))}<br>${tags}</div>
        ${o.reason ? `<div class="item-reason">${escapeHtml(o.reason)}</div>` : ""}
      </span>
    </button></li>`;
}

function renderList(outages) {
  $("count").textContent = outages.length;
  $("list").innerHTML = outages.length
    ? outages.map(itemHtml).join("")
    : `<li class="empty">${emptyText()}</li>`;
  document.querySelector(".list-end").hidden = !outages.length;
}

function popupHtml(name, items, point) {
  const rows = items.map((o) => `
    <div class="popup-item u-${o.utility}">
      <span class="ico">${SVG[o.utility]}</span>
      <div>
        <b>${t(o.utility)}</b>${o.kind === "emergency" ? ` · <span style="color:var(--c-heating)">${t("emergency")}</span>` : ""}
        · ${t(o.status)}
        ${o.area_raw === name ? "" : `<div>${escapeHtml(o.area_raw)}</div>`}
        ${locationTag(o, point)}
        <div class="popup-time">${escapeHtml(timeRange(o))}</div>
        ${o.reason ? `<div class="popup-reason">${escapeHtml(o.reason)}</div>` : ""}
        ${sourceLink(o)}
      </div>
    </div>`).join("");
  return `<div class="popup-title">${escapeHtml(name)}</div>${rows}`;
}

function renderMap(outages) {
  markersLayer.clearLayers();
  markers = new Map();
  pointMarkers = new Map();
  const byPoint = new Map();
  for (const o of outages) {
    for (const point of mapPoints(o)) {
      const key = mapKey(point);
      if (!byPoint.has(key)) byPoint.set(key, []);
      byPoint.get(key).push({ outage: o, point });
    }
  }
  for (const [key, entries] of byPoint) {
    // главным показываем идущее отключение, иначе первое по времени
    const entry = entries.find(({ outage }) => outage.status === "active") ?? entries[0];
    const main = entry.outage;
    const point = entry.point;
    const items = entries.map(e => e.outage);
    const { lat, lon } = point;
    const name = point.name || main.area_raw;
    L.rectangle(L.latLng(lat, lon).toBounds(ZONE_SIZE_M), ZONE_STYLE).addTo(markersLayer);
    const emergency = main.kind === "emergency";
    const approximate = point.precision !== "house" ? " approximate" : "";
    const badge = items.length > 1 ? `<span class="n">${items.length}</span>` : "";
    const icon = L.divIcon({
      className: "pin-wrap", iconSize: [32, 32], iconAnchor: [16, 16], popupAnchor: [0, -18],
      html: `<div class="pin u-${main.utility}${approximate}${emergency ? " emergency" : ""}${main.status === "active" ? " live" : ""}">${SVG[main.utility]}${badge}</div>`,
    });
    const marker = L.marker([lat, lon], { icon });
    if (!phone.matches) {
      marker.bindPopup(popupHtml(name, items, point), { closeButton: false, autoPanPaddingTopLeft: [listWidth() + 30, 20] });
      marker.on("popupclose", () => { if (state.selectedPoint === key && items.some((o) => o.id === state.selected)) { state.selected = null; state.selectedPoint = null; markSelected(); } });
    }
    marker.on("click", () => selectOutage(main.id, { fly: false, pointKey: key }));
    marker.addTo(markersLayer);
    pointMarkers.set(key, marker);
  }
  for (const o of outages) {
    const first = mapPoints(o)[0];
    if (first) markers.set(o.id, pointMarkers.get(mapKey(first)));
  }
}

function markSelected() {
  document.querySelectorAll("#list .item").forEach((el) => el.classList.toggle("sel", Number(el.dataset.id) === state.selected));
}

function selectOutage(id, { fly = true, pointKey = null } = {}) {
  const o = state.outages.find((x) => x.id === id);
  if (!o) return;
  state.selected = id;
  const points = mapPoints(o);
  const point = points.find(p => mapKey(p) === pointKey) ?? points[0];
  state.selectedPoint = point ? mapKey(point) : null;
  markSelected();
  const marker = pointMarkers.get(state.selectedPoint);
  if (phone.matches) {
    openSheet(o);
    if (marker && state.view === "map") panAboveSheet(marker.getLatLng());
    return;
  }
  if (!marker) {
    toast(t("missingPoint"));
    return;
  }
  if (fly) {
    // центр смещаем, чтобы маркер не оказался под списком; попап открываем после перелёта
    const zoom = Math.max(map.getZoom(), 14);
    const center = map.unproject(map.project(marker.getLatLng(), zoom).subtract([listWidth() / 2, 0]), zoom);
    map.once("moveend", () => marker.openPopup());
    map.flyTo(center, zoom, { duration: 0.6 });
  } else {
    marker.openPopup();
  }
  const el = document.querySelector(`#list .item[data-id="${id}"]`);
  if (el && !fly) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

let fitted = false;

// при первой загрузке показываем все отключения, а не весь город
function fitOnce() {
  if (fitted || !pointMarkers.size) return;
  fitted = true;
  const pts = [...pointMarkers.values()].map((m) => m.getLatLng());
  map.fitBounds(L.latLngBounds(pts), { paddingTopLeft: [50, 60], paddingBottomRight: [50, 90], maxZoom: 14 });
}

// ширина выезжающего списка на компьютере (0, когда он закрыт)
function listWidth() {
  return !phone.matches && state.utility ? document.querySelector(".list-panel").offsetWidth : 0;
}

function focusMarkers() {
  if (phone.matches || !pointMarkers.size) return;
  const pts = [...pointMarkers.values()].map((m) => m.getLatLng());
  map.fitBounds(L.latLngBounds(pts), { paddingTopLeft: [listWidth() + 40, 60], paddingBottomRight: [40, 60], maxZoom: 14 });
}

function selectUtility(utility) {
  state.utility = utility;
  state.selected = null;
  state.selectedPoint = null;
  map.closePopup();
  render();
  if (utility) focusMarkers();
}

function render() {
  // список на компьютере виден только при выбранном ресурсе
  document.body.classList.toggle("has-list", Boolean(state.utility));
  const outages = visibleOutages();
  renderCounts();
  renderStatus();
  renderConnection();
  renderList(outages);
  renderMap(outages);
  fitOnce();
}

/* ---------- Шторка (телефон) ---------- */

function duration(ms) {
  const min = Math.max(1, Math.round(ms / 60000));
  if (min < 60) return t("minutes", min);
  const h = Math.round(min / 60);
  return "~" + (h >= 48 ? t("days", Math.round(h / 24)) : t("hours", h));
}

function progressInfo(o) {
  if (o.date_only) return { pct: null, label: timeRange(o) };
  const now = Date.now();
  const start = Date.parse(o.starts_at);
  const end = o.ends_at ? Date.parse(o.ends_at) : null;
  if (o.status === "finished") return { pct: 100, label: t("finished") };
  if (o.status === "planned") return { pct: 0, label: t("beginsIn", duration(start - now)) };
  if (!end) return { pct: null, label: t("noRestorationTime") };
  const pct = Math.min(100, Math.max(0, ((now - start) / (end - start)) * 100));
  return { pct, label: t("restoresIn", duration(end - now)) };
}

function sourceHost(url) {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return ""; }
}

function sheetHtml(o) {
  const points = mapPoints(o);
  const point = points.find(p => mapKey(p) === state.selectedPoint) ?? points[0];
  const key = point ? mapKey(point) : null;
  const siblings = key ? visibleOutages().filter(x => mapPoints(x).some(p => mapKey(p) === key)) : [];
  const host = o.source_url && /^https?:\/\//i.test(o.source_url) ? sourceHost(o.source_url) : "";
  const p = progressInfo(o);
  const statusText = t(o.status === "active" ? "activeNow" : o.status);
  const startClock = o.date_only ? "—" : timeFmt.format(new Date(o.starts_at));
  const endBlock = o.ends_at && !o.date_only
    ? `<b>${timeFmt.format(new Date(o.ends_at))}</b><small>${dayFmt.format(new Date(o.ends_at))}${o.status === "finished" ? "" : ", " + t("expected")}</small>`
    : `<b>—</b><small>${t("notSpecified")}</small>`;
  return `
    <div class="sh-head">
      <div>
        <div class="sh-kind">${SVG[o.utility]}${t(o.utility === "electricity" ? "electricityFull" : o.utility)}</div>
        <span class="sh-status">${statusText}</span>
      </div>
      <button type="button" class="sh-close" id="sh-close" aria-label="${t("close")}">${ICON_X}</button>
    </div>
    <div class="sh-body">
      <div class="sh-title">${escapeHtml(point?.name || o.area_raw)}</div>
      ${point?.name && point.name !== o.area_raw ? `<div>${escapeHtml(o.area_raw)}</div>` : ""}
      <div class="sh-meta"><i></i>${t(o.kind === "emergency" ? "emergency" : "plannedKind")}${host ? " · " + escapeHtml(host) : ""}</div>
      ${locationTag(o, point)}
      ${siblings.length > 1 ? `<div class="sh-others">${siblings.map((x) => `
        <button type="button" class="u-${x.utility}${x.id === o.id ? " on" : ""}" data-id="${x.id}"><span class="ico">${SVG[x.utility]}</span>${t(x.utility)}</button>`).join("")}</div>` : ""}
      ${o.date_only ? "" : `<div class="sh-times">
        <div class="sh-time"><label>${t("start")}</label><b>${startClock}</b><small>${dayFmt.format(new Date(o.starts_at))}</small></div>
        ${ICON_ARROW}
        <div class="sh-time"><label>${t("restoration")}</label>${endBlock}</div>
      </div>`}
      ${p.pct === null ? "" : `<div class="sh-bar"><i style="width:${p.pct}%"></i></div>`}
      <div class="sh-bar-label">${escapeHtml(p.label)}</div>
      ${o.reason ? `<div class="sh-h">${t("reason")}</div><div class="sh-reason">${escapeHtml(o.reason)}</div>` : ""}
      ${host ? `<a class="sh-src" href="${escapeHtml(o.source_url)}" target="_blank" rel="noopener"><span>${t("source")}: ${escapeHtml(host)}</span>${ICON_EXT}</a>` : ""}
    </div>`;
}

function openSheet(o) {
  const sheet = $("sheet");
  sheet.className = "sheet u-" + o.utility;
  sheet.innerHTML = sheetHtml(o);
  sheet.hidden = false;
  $("scrim").hidden = false;
  sheet.scrollTop = 0;
}

function closeSheet() {
  $("sheet").hidden = true;
  $("scrim").hidden = true;
  state.selected = null;
  state.selectedPoint = null;
  markSelected();
}

// сдвигаем карту так, чтобы маркер остался над шторкой
function panAboveSheet(latlng) {
  const sheetH = $("sheet").getBoundingClientRect().height;
  const mapTop = $("map").getBoundingClientRect().top;
  const wantY = Math.max(mapTop + 50, (window.innerHeight - sheetH) / 2);
  const haveY = mapTop + map.latLngToContainerPoint(latlng).y;
  map.panBy([0, haveY - wantY], { animate: true });
}

function setView(view) {
  state.view = view;
  document.body.classList.toggle("m-list", view === "list");
  $("view-label").textContent = t(view === "list" ? "map" : "list");
  if (view === "map") map.invalidateSize();
}

/* ---------- Загрузка ---------- */

function renderConnection() {
  showError(state.error ? `${t("loadFailed")}: ${state.error}` : "");
  const updated = $("updated");
  updated.textContent = t("loading");
  if (state.error) updated.textContent = t("offline");
  else if (state.updatedAt) updated.textContent = t("updated", timeFmt.format(state.updatedAt));
}

let refreshId = 0;

async function refresh() {
  const requestId = ++refreshId;
  const query = periodQuery();
  if (state.loaded !== query) {
    state.outages = [];
    state.loaded = null;
    state.error = null;
    state.updatedAt = null;
    closeSheet();
    render();
  }
  try {
    const outages = await getJson("/api/outages" + query);
    if (requestId !== refreshId) return;
    Object.assign(state, { outages, loaded: query, error: null, updatedAt: new Date() });
    if (!$("sheet").hidden) {
      const current = outages.find((item) => item.id === state.selected);
      if (current) openSheet(current);
      else closeSheet();
    }
  } catch (e) {
    if (requestId !== refreshId) return;
    state.error = e.message || String(e);
  }
  render();
}

function updateLanguage() {
  timeFmt = new Intl.DateTimeFormat(siteLanguage.locale, clockOptions);
  dayFmt = new Intl.DateTimeFormat(siteLanguage.locale, dayOptions);
  for (const [selector, label] of [[".leaflet-control-zoom-in", "zoomIn"], [".leaflet-control-zoom-out", "zoomOut"]]) {
    const control = zoomControl.getContainer().querySelector(selector);
    control.title = t(label);
    control.setAttribute("aria-label", t(label));
  }
  const selected = state.outages.find(o => o.id === state.selected);
  const sheetOpen = !$("sheet").hidden;
  const selectedPoint = state.selectedPoint;
  const popupOpen = selected && pointMarkers.get(selectedPoint)?.isPopupOpen();
  $("toast").hidden = true;
  $("view-label").textContent = t(state.view === "list" ? "map" : "list");
  renderTabs();
  render();
  if (selected) {
    state.selected = selected.id;
    state.selectedPoint = selectedPoint;
    markSelected();
    if (sheetOpen) openSheet(selected);
    if (popupOpen) (pointMarkers.get(selectedPoint) ?? markers.get(selected.id))?.openPopup();
  }
}

function init() {
  fillIcons();

  $("resources").addEventListener("click", (e) => {
    const btn = e.target.closest("button");
    if (!btn) return;
    selectUtility(state.utility === btn.dataset.utility ? "" : btn.dataset.utility);
  });
  $("list-close").addEventListener("click", () => selectUtility(""));
  $("period").addEventListener("click", (e) => {
    const btn = e.target.closest("button");
    if (!btn || btn.dataset.period === state.period) return;
    state.period = btn.dataset.period;
    renderTabs();
    refresh();
  });
  $("search").addEventListener("input", (e) => { state.query = e.target.value; render(); });
  $("list").addEventListener("click", (e) => {
    const btn = e.target.closest(".item");
    if (btn) selectOutage(Number(btn.dataset.id));
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeSheet(); });
  $("view-toggle").addEventListener("click", () => setView(state.view === "map" ? "list" : "map"));
  $("scrim").addEventListener("click", closeSheet);
  $("sheet").addEventListener("click", (e) => {
    if (e.target.closest("#sh-close")) return closeSheet();
    const other = e.target.closest(".sh-others button");
    if (other) selectOutage(Number(other.dataset.id), { fly: false, pointKey: state.selectedPoint });
  });
  // при смене ширины перерисовываем маркеры: на телефоне у них нет попапа
  phone.addEventListener("change", () => { closeSheet(); setView("map"); render(); map.invalidateSize(); });

  document.addEventListener("gdesvet:languagechange", updateLanguage);
  renderTabs();
  document.fonts.ready.then(renderTabs);
  window.addEventListener("resize", renderTabs);
  setInterval(refresh, REFRESH_MS);
  refresh();
}

init();
