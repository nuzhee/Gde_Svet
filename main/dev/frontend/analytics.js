const period = document.querySelector(".analytics-period");
const summary = document.querySelector(".analytics-summary");
const resource = document.getElementById("analytics-resource");
const dates = document.getElementById("analytics-dates");
const message = document.getElementById("analytics-message");
const result = document.getElementById("analytics-result");
const retry = document.getElementById("analytics-retry");
const rows = Array.from(document.querySelectorAll("#analytics-rows tr"));
const dateFormat = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric", month: "long", year: "numeric", timeZone: "UTC",
});

let data = null;
let latestRequest = 0;

function render() {
  if (!data) return;
  dates.textContent = dateFormat.formatRange(new Date(data.from_date), new Date(data.to_date));
  let total = 0;
  for (const row of rows) {
    const utility = row.dataset.resource;
    row.hidden = Boolean(resource.value && resource.value !== utility);
    const counts = data.resources[utility];
    row.cells[1].textContent = counts.total;
    row.cells[2].textContent = counts.active;
    row.cells[3].textContent = counts.planned;
    if (!row.hidden) total += counts.total;
  }
  message.textContent = total === 0 ? "Нет опубликованных данных за этот период." : "";
  message.hidden = total > 0;
  result.hidden = false;
}

async function refresh() {
  const request = ++latestRequest;
  const days = period.querySelector("input:checked").value;
  data = null;
  summary.setAttribute("aria-busy", "true");
  result.hidden = true;
  retry.hidden = true;
  message.textContent = "Загрузка статистики…";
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
    message.textContent = "Не удалось загрузить статистику.";
    retry.hidden = false;
  } finally {
    if (request === latestRequest) summary.setAttribute("aria-busy", "false");
  }
}

period.addEventListener("change", refresh);
resource.addEventListener("change", render);
retry.addEventListener("click", refresh);
setInterval(refresh, 5 * 60 * 1000);
refresh();
