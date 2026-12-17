const period = document.querySelector(".analytics-period");
const dashboard = document.querySelector(".analytics-dashboard");
const resource = document.getElementById("analytics-resource");
const dates = document.getElementById("analytics-dates");
const message = document.getElementById("analytics-message");
const result = document.getElementById("analytics-result");
const retry = document.getElementById("analytics-retry");
const rows = Array.from(document.querySelectorAll("#analytics-rows tr"));
const durationValue = document.getElementById("analytics-duration-value");
const durationNote = document.getElementById("analytics-duration-note");
const dayDetail = document.getElementById("analytics-day-detail");
const scale = document.getElementById("analytics-scale");
const bars = document.getElementById("analytics-bars");
const axis = document.getElementById("analytics-axis");
const legend = document.getElementById("analytics-legend");
const resourcesList = document.getElementById("analytics-resources");
const areasList = document.getElementById("analytics-areas");
const areasEmpty = document.getElementById("analytics-areas-empty");

const { t } = siteLanguage;
const utilities = rows.map(row => row.dataset.resource);
const areaOrder = new Intl.Collator("ru-RU");
let dateFormat, shortDate, axisDate, numbers;

function localizeFormats() {
  const locale = siteLanguage.locale;
  dateFormat = new Intl.DateTimeFormat(locale, {
    day: "numeric", month: "long", year: "numeric", timeZone: "UTC",
  });
  shortDate = new Intl.DateTimeFormat(locale, { day: "numeric", month: "long", timeZone: "UTC" });
  axisDate = new Intl.DateTimeFormat(locale, { day: "2-digit", month: "2-digit", timeZone: "UTC" });
  numbers = new Intl.NumberFormat(locale);
}

localizeFormats();

let data = null;
let latestRequest = 0;

function element(tag, className, content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content !== undefined) node.textContent = content;
  return node;
}

function totalFor(counts, selected) {
  return selected.reduce((sum, utility) => sum + (counts[utility] ?? 0), 0);
}

function renderDuration(selected) {
  let count = 0;
  let seconds = 0;
  for (const utility of selected) {
    count += data.durations[utility].count;
    seconds += data.durations[utility].total_seconds;
  }
  if (!count) {
    durationValue.textContent = t("noData");
    durationNote.textContent = t("durationNote");
    return;
  }
  const average = seconds / count;
  const minutes = Math.round(average / 60);
  const hours = Math.floor(minutes / 60);
  const remainder = minutes % 60;
  const label = [hours && t("hours", numbers.format(hours)), remainder && t("minutes", remainder)].filter(Boolean).join(" ");
  durationValue.textContent = average < 60 ? "< " + t("minutes", 1) : label;
  durationNote.textContent = t("durationCount", numbers.format(count));
}

function renderDaily(selected) {
  const days = data.daily;
  const totals = days.map(day => totalFor(day.resources, selected));
  const step = Math.max(1, Math.ceil(Math.max(...totals) / 3));
  const max = step * 3;
  bars.style.setProperty("--days", days.length);
  axis.style.setProperty("--days", days.length);
  bars.replaceChildren();
  axis.replaceChildren();
  scale.replaceChildren();
  for (let i = 0; i <= 3; i++) {
    const tick = element("span", "", numbers.format(step * i));
    tick.style.bottom = `${i * 100 / 3}%`;
    scale.append(tick);
  }

  const labelInterval = days.length <= 7 ? 1 : Math.ceil((days.length - 1) / 5);
  let highlighted = null;
  const highlights = days.map((day, index) => {
    const date = new Date(day.date);
    const button = element("button", "analytics-day");
    button.type = "button";
    const breakdown = [];
    for (const utility of selected) {
      const count = day.resources[utility] ?? 0;
      if (!count) continue;
      const segment = element("span", `analytics-segment u-${utility}`);
      segment.style.height = `${count / max * 100}%`;
      button.append(segment);
      breakdown.push(`${t(utility)} ${numbers.format(count)}`);
    }
    const total = numbers.format(totals[index]);
    const dateLabel = shortDate.format(date);
    const detail = breakdown.length > 1 ? `${total} (${breakdown.join(", ")})` : total;
    button.setAttribute("aria-label", `${dateLabel}. ${t("dayCount", detail)}`);

    function highlight() {
      highlighted?.classList.remove("is-highlighted");
      button.classList.add("is-highlighted");
      highlighted = button;
      dayDetail.textContent = `${dateLabel} · ${detail}`;
    }

    button.addEventListener("focus", highlight);
    button.addEventListener("pointerenter", highlight);
    button.addEventListener("click", highlight);
    bars.append(button);

    if (index % labelInterval === 0 || index === days.length - 1) {
      const tick = element("span", "", axisDate.format(date));
      tick.style.gridColumn = index + 1;
      axis.append(tick);
    }
    return highlight;
  });

  const lastWithOutages = totals.findLastIndex(total => total > 0);
  highlights[lastWithOutages === -1 ? days.length - 1 : lastWithOutages]();
  legend.replaceChildren(...selected.map(utility => {
    const item = element("li");
    item.append(element("span", `resource-dot u-${utility}`), t(utility));
    return item;
  }));
}

function renderBarList(list, entries) {
  const max = Math.max(1, ...entries.map(([, count]) => count));
  list.replaceChildren(...entries.map(([label, count, utility]) => {
    const item = element("li");
    const title = element("div", "analytics-bar-label");
    title.append(element("span", "", label), element("strong", "", numbers.format(count)));
    const track = element("div", "analytics-bar-track");
    track.setAttribute("aria-hidden", "true");
    const fill = element("span", utility ? `u-${utility}` : "");
    fill.style.width = `${count / max * 100}%`;
    track.append(fill);
    item.append(title, track);
    return item;
  }));
}

function render() {
  if (!data) return;
  const selected = resource.value ? [resource.value] : utilities;
  dates.textContent = dateFormat.formatRange(new Date(data.from_date), new Date(data.to_date));
  let total = 0;
  for (const row of rows) {
    const utility = row.dataset.resource;
    row.hidden = !selected.includes(utility);
    const counts = data.resources[utility];
    row.cells[1].textContent = numbers.format(counts.total);
    row.cells[2].textContent = numbers.format(counts.active);
    row.cells[3].textContent = numbers.format(counts.planned);
    if (!row.hidden) total += counts.total;
  }
  message.textContent = total === 0 ? t("noOutagesInPeriod") : "";
  message.hidden = total > 0;

  renderDuration(selected);
  renderDaily(selected);
  renderBarList(resourcesList, selected.map(utility => [t(utility), data.resources[utility].total, utility]));
  const ranked = Object.entries(data.areas)
    .map(([area, counts]) => [area, totalFor(counts, selected)])
    .filter(([, count]) => count > 0)
    .sort(([areaA, countA], [areaB, countB]) => countB - countA || areaOrder.compare(areaA, areaB))
    .slice(0, 5);
  renderBarList(areasList, ranked);
  areasEmpty.hidden = ranked.length > 0;
  result.hidden = false;
}

async function refresh() {
  const request = ++latestRequest;
  const days = period.querySelector("input:checked").value;
  data = null;
  dashboard.setAttribute("aria-busy", "true");
  result.hidden = true;
  retry.hidden = true;
  message.textContent = t("loadingStats");
  message.hidden = false;
  try {
    const response = await fetch(`/api/analytics?days=${days}`);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const payload = await response.json();
    if (request !== latestRequest) return;
    data = payload;
    render();
  } catch {
    if (request !== latestRequest) return;
    data = null;
    message.hidden = false;
    message.textContent = t("statsFailed");
    retry.hidden = false;
  } finally {
    if (request === latestRequest) dashboard.setAttribute("aria-busy", "false");
  }
}

document.addEventListener("gdesvet:languagechange", () => {
  localizeFormats();
  if (data) render();
  else message.textContent = t(retry.hidden ? "loadingStats" : "statsFailed");
});

period.addEventListener("change", refresh);
resource.addEventListener("change", render);
retry.addEventListener("click", refresh);
setInterval(refresh, 5 * 60 * 1000);
refresh();
