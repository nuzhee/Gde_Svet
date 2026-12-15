// Фронтенд GdeSvet: карта Leaflet, фильтры и таблица отключений.
const ICONS = { electricity: "⚡", water: "💧", heating: "🔥", gas: "🟡" };
const UTILITY_NAMES = { electricity: "Свет", water: "Вода", heating: "Отопление", gas: "Газ" };
const STATUS_NAMES = { planned: "Запланировано", active: "Сейчас", finished: "Завершено" };
const REFRESH_MS = 5 * 60 * 1000;

const dateFmt = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Asia/Bishkek", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
});
const dayFmt = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Asia/Bishkek", day: "2-digit", month: "2-digit",
});

const map = L.map("map").setView([42.8746, 74.6122], 12);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: "&copy; участники <a href='https://www.openstreetmap.org/copyright'>OpenStreetMap</a>",
}).addTo(map);
const markersLayer = L.layerGroup().addTo(map);

let areaCoords = {};

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

function formatTime(iso) {
  return iso ? dateFmt.format(new Date(iso)) : "—";
}

function formatOutageTime(outage, end = false) {
  const iso = end ? outage.ends_at : outage.starts_at;
  if (!outage.date_only || !iso) return formatTime(iso);
  const timestamp = Date.parse(iso) - (end ? 1 : 0);
  return dayFmt.format(timestamp);
}

function sourceLink(o) {
  if (!o.source_url || !/^https?:\/\//i.test(o.source_url)) return "—";
  return `<a href="${escapeHtml(o.source_url)}" target="_blank" rel="noopener">источник</a>`;
}

function showError(message) {
  const box = document.getElementById("error");
  box.textContent = message || "";
  box.hidden = !message;
}

async function getJson(url) {
  const resp = await fetch(url);
  if (!resp.ok) throw new Error(`${url}: ${resp.status}`);
  return resp.json();
}

function buildQuery() {
  const params = new URLSearchParams();
  const utility = document.getElementById("f-utility").value;
  const area = document.getElementById("f-area").value;
  const date = document.getElementById("f-date").value;
  if (utility) params.set("utility", utility);
  if (area) params.set("area", area);
  if (date) params.set("date", date);
  if (document.getElementById("f-active").checked) params.set("active", "true");
  return params.toString();
}

function renderStats(stats) {
  const sum = (obj) => Object.values(obj).reduce((a, b) => a + b, 0);
  document.getElementById("stats").textContent =
    `Сейчас отключено: ${sum(stats.active)} · Запланировано: ${sum(stats.planned)} · ` +
    `Объявлений: ${sum(stats.announcements)} (ошибок разбора: ${stats.announcements.error ?? 0})`;
}

function popupHtml(name, items) {
  const rows = items.map((o) => `
    <div class="popup-item">
      ${ICONS[o.utility]} <b>${escapeHtml(UTILITY_NAMES[o.utility])}</b>
      ${o.kind === "emergency" ? '<span class="emergency">авария</span>' : ""}
      — ${escapeHtml(STATUS_NAMES[o.status])}<br>
      ${escapeHtml(formatOutageTime(o))} — ${escapeHtml(formatOutageTime(o, true))}${o.date_only ? " · время не указано" : ""}<br>
      ${o.reason ? escapeHtml(o.reason) + "<br>" : ""}
      ${sourceLink(o)}
    </div>`).join("");
  return `<b>${escapeHtml(name)}</b><hr>${rows}`;
}

function renderMap(outages) {
  markersLayer.clearLayers();
  const byArea = new Map();
  for (const o of outages) {
    if (!o.area || !areaCoords[o.area]) continue;
    if (!byArea.has(o.area)) byArea.set(o.area, []);
    byArea.get(o.area).push(o);
  }
  for (const [name, items] of byArea) {
    const { lat, lon } = areaCoords[name];
    const icons = [...new Set(items.map((o) => ICONS[o.utility]))].join("");
    const isActive = items.some((o) => o.status === "active");
    const icon = L.divIcon({
      className: "",
      html: `<div class="marker${isActive ? " active" : ""}">${icons}</div>`,
      iconSize: null,
    });
    L.marker([lat, lon], { icon }).bindPopup(popupHtml(name, items)).addTo(markersLayer);
  }
}

function renderTable(outages) {
  document.getElementById("count").textContent = outages.length;
  document.querySelector("#table tbody").innerHTML = outages.map((o) => `
    <tr>
      <td>${ICONS[o.utility]} ${escapeHtml(UTILITY_NAMES[o.utility])}${o.kind === "emergency" ? ' <span class="emergency">авария</span>' : ""}</td>
      <td>${escapeHtml(o.area ?? o.area_raw)}</td>
      <td class="status-${escapeHtml(o.status)}">${escapeHtml(STATUS_NAMES[o.status])}</td>
      <td>${escapeHtml(formatOutageTime(o))}</td>
      <td>${escapeHtml(formatOutageTime(o, true))}${o.date_only ? " · время не указано" : ""}</td>
      <td>${escapeHtml(o.reason ?? "")}</td>
      <td>${sourceLink(o)}</td>
    </tr>`).join("");
}

function renderUnmapped(outages) {
  const items = outages.filter((o) => !o.area);
  document.getElementById("unmapped").innerHTML = items.length
    ? items.map((o) => `<li>${ICONS[o.utility]} ${escapeHtml(o.area_raw)} — ${escapeHtml(UTILITY_NAMES[o.utility])}, ` +
        `${escapeHtml(STATUS_NAMES[o.status])}, ${escapeHtml(formatOutageTime(o))}</li>`).join("")
    : "<li>Нет</li>";
}

async function refresh() {
  try {
    const qs = buildQuery();
    const [outages, stats] = await Promise.all([
      getJson("/api/outages" + (qs ? "?" + qs : "")),
      getJson("/api/stats"),
    ]);
    showError("");
    renderStats(stats);
    renderMap(outages);
    renderTable(outages);
    renderUnmapped(outages);
  } catch (e) {
    showError("Не удалось загрузить данные: " + e.message);
  }
}

async function init() {
  try {
    const areas = await getJson("/api/areas");
    const select = document.getElementById("f-area");
    for (const a of areas) {
      areaCoords[a.name] = a;
      select.add(new Option(a.name, a.name));
    }
  } catch (e) {
    showError("Не удалось загрузить справочник микрорайонов: " + e.message);
  }
  const form = document.getElementById("filters");
  form.addEventListener("change", refresh);
  // reset срабатывает до обновления полей, поэтому ждём следующий тик
  form.addEventListener("reset", () => setTimeout(refresh, 0));
  setInterval(refresh, REFRESH_MS);
  refresh();
}

init();
