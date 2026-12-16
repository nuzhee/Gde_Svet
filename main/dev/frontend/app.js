// Фронтенд GdeSvet: карта Leaflet, список отключений, фильтры по ресурсу, периоду и поиску.
const UTILITIES = ["electricity", "water", "heating", "gas"];
const UTILITY_NAMES = { electricity: "Свет", water: "Вода", heating: "Отопление", gas: "Газ" };
const STATUS_NAMES = { planned: "Скоро", active: "Идёт", finished: "Завершено" };
const REFRESH_MS = 5 * 60 * 1000;
const RADIUS_M = 850;
const TZ = "Asia/Bishkek";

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

const fmt = (opts) => new Intl.DateTimeFormat("ru-RU", { timeZone: TZ, ...opts });
const timeFmt = fmt({ hour: "2-digit", minute: "2-digit" });
const dayFmt = fmt({ day: "numeric", month: "long" });
const isoDayFmt = new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" });

const state = { outages: [], utility: "", period: "today", query: "", selected: null, view: "map", loaded: null, failed: false };
const phone = window.matchMedia("(max-width: 700px)");
const pick = { active: false, latlng: null, marker: null }; // выбор точки для сообщения жителя
let areaCoords = {};
let markers = new Map(); // микрорайон -> маркер
const markersLayer = L.layerGroup();
const circlesLayer = L.layerGroup();

const map = L.map("map", { zoomControl: false }).setView([42.8746, 74.6122], 12);
L.control.zoom({ position: "topright" }).addTo(map);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: "&copy; <a href='https://www.openstreetmap.org/copyright'>OpenStreetMap</a>",
}).addTo(map);
circlesLayer.addTo(map);
markersLayer.addTo(map);

const $ = (id) => document.getElementById(id);

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

function cssVar(utility) {
  return getComputedStyle(document.documentElement).getPropertyValue(`--c-${utility}`).trim();
}

function fillIcons() {
  document.querySelectorAll("[data-icon]").forEach((el) => {
    el.classList.add("u-" + el.dataset.icon);
    el.innerHTML = SVG[el.dataset.icon];
  });
}

function isoDay(date) {
  return isoDayFmt.format(date);
}

/* ---------- Форматирование времени ---------- */

function dayLabel(outage) {
  return dayFmt.format(new Date(outage.starts_at));
}

function timeRange(o) {
  if (o.date_only) return `Весь день · ${dayLabel(o)}`;
  const start = timeFmt.format(new Date(o.starts_at));
  if (!o.ends_at) return `С ${start} · ${dayLabel(o)}`;
  return `${start} → ${timeFmt.format(new Date(o.ends_at))} · ${dayLabel(o)}`;
}

function sourceLink(o) {
  if (!o.source_url || !/^https?:\/\//i.test(o.source_url)) return "";
  return `<a href="${escapeHtml(o.source_url)}" target="_blank" rel="noopener">Источник ↗</a>`;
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
  return "";
}

function matchesQuery(o) {
  const q = state.query.trim().toLowerCase();
  if (!q) return true;
  return [o.area, o.area_raw, o.reason, UTILITY_NAMES[o.utility]].some((s) => (s ?? "").toLowerCase().includes(q));
}

function visibleOutages() {
  const rank = { active: 0, planned: 1, finished: 2 };
  return state.outages
    .filter((o) => matchesQuery(o) && (!state.utility || o.utility === state.utility))
    .sort((a, b) => rank[a.status] - rank[b.status] || a.starts_at.localeCompare(b.starts_at));
}

/* ---------- Отрисовка ---------- */

const PERIOD_PHRASE = { today: "На сегодня", tomorrow: "На завтра", week: "На этой неделе" };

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
  const total = state.outages.length;
  if (state.failed && !total) {
    box.innerHTML = "Нет связи с сервером<small>Данные об отключениях не загрузились</small>";
  } else if (!total) {
    box.textContent = `${PERIOD_PHRASE[state.period]} отключений нет`;
  } else {
    box.innerHTML = `${PERIOD_PHRASE[state.period]} отключений: ${total}<small>Выберите ресурс, чтобы увидеть список</small>`;
  }
}

function emptyText() {
  if (state.failed && !state.outages.length) return "Нет связи с сервером";
  if (state.query.trim()) return "Ничего не найдено";
  return `${PERIOD_PHRASE[state.period]} отключений нет`;
}

function renderCounts() {
  const base = state.outages.filter(matchesQuery);
  for (const u of UTILITIES) {
    document.querySelector(`[data-count="${u}"]`).textContent = base.filter((o) => o.utility === u).length;
  }
  $("resources").classList.toggle("filtered", Boolean(state.utility));
  document.querySelectorAll("#resources button").forEach((b) => b.classList.toggle("on", b.dataset.utility === state.utility));
}

function itemHtml(o) {
  const mapped = o.area && areaCoords[o.area];
  const emergency = o.kind === "emergency";
  const tags = `<span class="tag ${o.status}">${STATUS_NAMES[o.status]}</span>` +
    (emergency ? '<span class="tag emergency">Авария</span>' : "") +
    (mapped ? "" : '<span class="tag nomap">Нет на карте</span>');
  return `
    <li><button type="button" class="item u-${o.utility}${emergency ? " emergency" : ""}${mapped ? "" : " unmapped"}${state.selected === o.id ? " sel" : ""}" data-id="${o.id}">
      <span class="ico">${SVG[o.utility]}</span>
      <span class="item-body">
        <div class="item-title">${escapeHtml(o.area ?? o.area_raw)}</div>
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

function popupHtml(name, items) {
  const rows = items.map((o) => `
    <div class="popup-item u-${o.utility}">
      <span class="ico">${SVG[o.utility]}</span>
      <div>
        <b>${escapeHtml(UTILITY_NAMES[o.utility])}</b>${o.kind === "emergency" ? ' · <span style="color:var(--c-heating)">авария</span>' : ""}
        · ${escapeHtml(STATUS_NAMES[o.status])}
        <div class="popup-time">${escapeHtml(timeRange(o))}</div>
        ${o.reason ? `<div class="popup-reason">${escapeHtml(o.reason)}</div>` : ""}
        ${sourceLink(o)}
      </div>
    </div>`).join("");
  return `<div class="popup-title">${escapeHtml(name)}</div>${rows}`;
}

function renderMap(outages) {
  markersLayer.clearLayers();
  circlesLayer.clearLayers();
  markers = new Map();
  const byArea = new Map();
  for (const o of outages) {
    if (!o.area || !areaCoords[o.area]) continue;
    if (!byArea.has(o.area)) byArea.set(o.area, []);
    byArea.get(o.area).push(o);
  }
  for (const [name, items] of byArea) {
    const { lat, lon } = areaCoords[name];
    // главным показываем идущее отключение, иначе первое по времени
    const main = items.find((o) => o.status === "active") ?? items[0];
    const emergency = main.kind === "emergency";
    const color = cssVar(main.utility);
    L.circle([lat, lon], {
      radius: RADIUS_M, color, weight: 1.5, fillColor: color, fillOpacity: 0.16,
      dashArray: emergency ? "5 5" : null, interactive: false,
    }).addTo(circlesLayer);
    const badge = items.length > 1 ? `<span class="n">${items.length}</span>` : "";
    const icon = L.divIcon({
      className: "pin-wrap", iconSize: [32, 32], iconAnchor: [16, 16], popupAnchor: [0, -18],
      html: `<div class="pin u-${main.utility}${emergency ? " emergency" : ""}${main.status === "active" ? " live" : ""}">${SVG[main.utility]}${badge}</div>`,
    });
    const marker = L.marker([lat, lon], { icon });
    if (!phone.matches) {
      marker.bindPopup(popupHtml(name, items), { closeButton: false, autoPanPaddingTopLeft: [listWidth() + 30, 20] });
      marker.on("popupclose", () => { if (state.selected === items[0].id) { state.selected = null; markSelected(); } });
    }
    marker.on("click", () => selectOutage(items[0].id, { fly: false }));
    marker.addTo(markersLayer);
    markers.set(name, marker);
  }
}

function markSelected() {
  document.querySelectorAll("#list .item").forEach((el) => el.classList.toggle("sel", Number(el.dataset.id) === state.selected));
}

function selectOutage(id, { fly = true } = {}) {
  const o = state.outages.find((x) => x.id === id);
  if (!o) return;
  state.selected = id;
  markSelected();
  const marker = o.area && markers.get(o.area);
  if (phone.matches) {
    openSheet(o);
    if (marker && state.view === "map") panAboveSheet(marker.getLatLng());
    return;
  }
  if (!marker) {
    toast("Для этого отключения нет микрорайона на карте");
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
  if (fitted || !markers.size) return;
  fitted = true;
  const pts = [...markers.values()].map((m) => m.getLatLng());
  map.fitBounds(L.latLngBounds(pts), { paddingTopLeft: [50, 60], paddingBottomRight: [50, 90], maxZoom: 14 });
}

// ширина выезжающего списка на компьютере (0, когда он закрыт)
function listWidth() {
  return !phone.matches && state.utility ? document.querySelector(".list-panel").offsetWidth : 0;
}

function focusMarkers() {
  if (phone.matches || !markers.size) return;
  const pts = [...markers.values()].map((m) => m.getLatLng());
  map.fitBounds(L.latLngBounds(pts), { paddingTopLeft: [listWidth() + 40, 60], paddingBottomRight: [40, 60], maxZoom: 14 });
}

function selectUtility(utility) {
  state.utility = utility;
  state.selected = null;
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
  renderList(outages);
  renderMap(outages);
  fitOnce();
}

/* ---------- Шторка (телефон) ---------- */

function duration(ms) {
  const min = Math.max(1, Math.round(ms / 60000));
  if (min < 60) return `${min} мин`;
  const h = Math.round(min / 60);
  return h >= 48 ? `~${Math.round(h / 24)} дн` : `~${h} ч`;
}

function progressInfo(o) {
  const now = Date.now();
  const start = Date.parse(o.starts_at);
  const end = o.ends_at ? Date.parse(o.ends_at) : null;
  if (o.status === "finished") return { pct: 100, label: "Завершено" };
  if (o.status === "planned") return { pct: 0, label: `Начнётся через ${duration(start - now)}` };
  if (!end) return { pct: null, label: "Время восстановления не указано" };
  const pct = Math.min(100, Math.max(0, ((now - start) / (end - start)) * 100));
  return { pct, label: `До восстановления · ${duration(end - now)}` };
}

function sourceHost(url) {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return ""; }
}

function sheetHtml(o) {
  const siblings = state.outages.filter((x) => x.area && x.area === o.area && matchesQuery(x));
  const host = o.source_url && /^https?:\/\//i.test(o.source_url) ? sourceHost(o.source_url) : "";
  const p = progressInfo(o);
  const statusText = { active: "Идёт сейчас", planned: "Скоро", finished: "Завершено" }[o.status];
  const startClock = o.date_only ? "Весь день" : timeFmt.format(new Date(o.starts_at));
  const endBlock = o.ends_at && !o.date_only
    ? `<b>${timeFmt.format(new Date(o.ends_at))}</b><small>${dayFmt.format(new Date(o.ends_at))}${o.status === "finished" ? "" : ", ожидается"}</small>`
    : `<b>—</b><small>не указано</small>`;
  return `
    <div class="sh-head">
      <div>
        <div class="sh-kind">${SVG[o.utility]}${escapeHtml(UTILITY_NAMES[o.utility] === "Свет" ? "Электричество" : UTILITY_NAMES[o.utility])}</div>
        <span class="sh-status">${statusText}</span>
      </div>
      <button type="button" class="sh-close" id="sh-close" aria-label="Закрыть">${ICON_X}</button>
    </div>
    <div class="sh-body">
      <div class="sh-title">${escapeHtml(o.area ?? o.area_raw)}</div>
      <div class="sh-meta"><i></i>${o.kind === "emergency" ? "Авария" : "Плановое"}${host ? " · " + escapeHtml(host) : ""}</div>
      ${siblings.length > 1 ? `<div class="sh-others">${siblings.map((x) => `
        <button type="button" class="u-${x.utility}${x.id === o.id ? " on" : ""}" data-id="${x.id}"><span class="ico">${SVG[x.utility]}</span>${escapeHtml(UTILITY_NAMES[x.utility])}</button>`).join("")}</div>` : ""}
      <div class="sh-times">
        <div class="sh-time"><label>Начало</label><b>${startClock}</b><small>${dayFmt.format(new Date(o.starts_at))}</small></div>
        ${ICON_ARROW}
        <div class="sh-time"><label>Восстановление</label>${endBlock}</div>
      </div>
      ${p.pct === null ? "" : `<div class="sh-bar"><i style="width:${p.pct}%"></i></div>`}
      <div class="sh-bar-label">${escapeHtml(p.label)}</div>
      ${o.reason ? `<div class="sh-h">Причина</div><div class="sh-reason">${escapeHtml(o.reason)}</div>` : ""}
      ${host ? `<a class="sh-src" href="${escapeHtml(o.source_url)}" target="_blank" rel="noopener"><span>Источник: ${escapeHtml(host)}</span>${ICON_EXT}</a>` : ""}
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
  $("view-label").textContent = view === "list" ? "Карта" : "Список";
  if (view === "map") map.invalidateSize();
}

/* ---------- Экраны: сообщить / уведомления ---------- */

function openScreen(id) {
  closeSheet();
  $(id).hidden = false;
}

function closeScreens() {
  document.querySelectorAll(".screen").forEach((el) => { el.hidden = true; });
}

function validateReport() {
  const type = document.querySelector("#rp-types .opt.on");
  $("rp-submit").disabled = !(type && ($("rp-addr").value.trim() || pick.latlng));
}

function validateNotify() {
  const any = document.querySelector("#nt-types input:checked");
  $("nt-submit").disabled = !($("nt-addr").value.trim() && any);
}

function startPick() {
  closeScreens();
  if (state.view === "list") setView("map");
  pick.active = true;
  toast("Коснитесь карты, чтобы указать точку");
  map.once("click", (e) => {
    pick.active = false;
    pick.latlng = e.latlng;
    if (pick.marker) pick.marker.remove();
    pick.marker = L.circleMarker(e.latlng, { radius: 9, color: "#14161A", weight: 2, dashArray: "3 3", fillColor: "#FFC400", fillOpacity: 0.9 }).addTo(map);
    $("rp-pick").classList.add("done");
    $("rp-pick-label").textContent = "Точка выбрана";
    openScreen("scr-report");
    validateReport();
  });
}

function initScreens() {
  document.querySelectorAll("[data-open]").forEach((b) => b.addEventListener("click", () => openScreen(b.dataset.open)));
  document.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", closeScreens));
  $("rp-types").addEventListener("click", (e) => {
    const btn = e.target.closest(".opt");
    if (!btn) return;
    document.querySelectorAll("#rp-types .opt").forEach((o) => o.classList.toggle("on", o === btn));
    validateReport();
  });
  $("rp-addr").addEventListener("input", validateReport);
  $("rp-pick").addEventListener("click", startPick);
  $("nt-addr").addEventListener("input", validateNotify);
  $("nt-types").addEventListener("change", validateNotify);
  // сервер пока не принимает сообщения жителей и подписки, поэтому честно говорим об этом
  $("report-form").addEventListener("submit", (e) => { e.preventDefault(); toast("Приём сообщений жителей пока не подключён к серверу"); });
  $("notify-form").addEventListener("submit", (e) => { e.preventDefault(); toast("Подписки пока не подключены к серверу"); });
  $("nt-connect").addEventListener("click", () => toast("Telegram-бот пока не подключён"));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeScreens(); closeSheet(); } });
}

/* ---------- Загрузка ---------- */

async function refresh() {
  const period = state.period;
  try {
    const outages = await getJson("/api/outages" + periodQuery());
    if (period !== state.period) return; // пока грузили, выбрали другой период
    Object.assign(state, { outages, loaded: period, failed: false });
    showError("");
    $("updated").textContent = "Обновлено " + timeFmt.format(new Date());
  } catch (e) {
    if (period !== state.period) return;
    state.failed = true;
    // чужие данные под новой вкладкой показывать нельзя
    if (state.loaded !== period) state.outages = [];
    showError("Не удалось загрузить данные: " + e.message);
    $("updated").textContent = "Нет связи";
  }
  render();
}

async function init() {
  fillIcons();
  try {
    for (const a of await getJson("/api/areas")) areaCoords[a.name] = a;
  } catch (e) {
    showError("Не удалось загрузить справочник микрорайонов: " + e.message);
  }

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
  initScreens();
  $("view-toggle").addEventListener("click", () => setView(state.view === "map" ? "list" : "map"));
  $("scrim").addEventListener("click", closeSheet);
  $("sheet").addEventListener("click", (e) => {
    if (e.target.closest("#sh-close")) return closeSheet();
    const other = e.target.closest(".sh-others button");
    if (other) selectOutage(Number(other.dataset.id), { fly: false });
  });
  // при смене ширины перерисовываем маркеры: на телефоне у них нет попапа
  phone.addEventListener("change", () => { closeSheet(); setView("map"); render(); map.invalidateSize(); });

  renderTabs();
  document.fonts.ready.then(renderTabs);
  window.addEventListener("resize", renderTabs);
  setInterval(refresh, REFRESH_MS);
  refresh();
}

init();
