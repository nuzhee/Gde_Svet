// node --test main/dev/frontend/test_map.js
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { runInNewContext } = require("node:vm");
const { test } = require("node:test");
const assert = require("node:assert/strict");

const source = readFileSync(join(__dirname, "app.js"), "utf8");
const functions = source.slice(source.indexOf("function mapKey("), source.indexOf("let fitted = false"));

test("one outage has multiple markers; shared points are grouped and clicks open the right marker", () => {
  const created = [];
  const state = { outages: [], selected: null, selectedPoint: null };
  const context = {
    state, markers: new Map(), pointMarkers: new Map(), phone: { matches: false },
    SVG: { electricity: "", water: "" }, ZONE_SIZE_M: 400, ZONE_STYLE: {},
    markersLayer: { clearLayers() { created.length = 0; } },
    document: { querySelectorAll: () => [], querySelector: () => null },
    t: x => x, escapeHtml: x => String(x), timeRange: () => "", sourceLink: () => "", listWidth: () => 0,
    L: {
      latLng: () => ({ toBounds: () => ({}) }), rectangle: () => ({ addTo() {} }), divIcon: x => x,
      marker(coords) {
        const marker = { coords, callbacks: {}, opened: false, addTo() { created.push(this); },
          on(event, callback) { this.callbacks[event] = callback; }, bindPopup(html) { this.html = html; },
          openPopup() { this.opened = true; } };
        return marker;
      },
    },
  };
  runInNewContext(functions + "\nthis.renderMap = renderMap; this.mapPoints = mapPoints;", context);
  const a = { lat: 42.87, lon: 74.61, precision: "street", name: "Улица А" };
  const b = { lat: 42.88, lon: 74.62, precision: "street", name: "Улица Б" };
  const first = { id: 1, utility: "electricity", status: "active", area_raw: "Улицы А, Б", map_points: [a, b, b] };
  const second = { id: 2, utility: "water", status: "planned", area_raw: "Улица Б", ...b };
  state.outages = [first, second];
  context.renderMap(state.outages);
  assert.equal(created.length, 2);
  assert.equal(context.markers.size, 2);
  assert.match(created[1].html, /Улица Б/);
  assert.match(created[1].html, /water/);
  created[1].callbacks.click();
  assert.equal(state.selected, 1);
  assert.equal(state.selectedPoint, "42.88,74.62,street");
  assert.equal(created[1].opened, true);
  assert.equal(created[0].opened, false);
  assert.equal(context.mapPoints({ lat: null, lon: null, map_points: [] }).length, 0);
  assert.equal(context.mapPoints(second).length, 1);
});
