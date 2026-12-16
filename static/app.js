"use strict";

// All user-visible strings in one place (easy to translate later).
const STRINGS = {
  reading: "Reading flight plan...",
  loaded: "Loaded",
  points: "points",
  estimatedNote: "Altitudes and times are ESTIMATED (dashed).",
  unresolved: "Unresolved points (shown as a gap)",
  warnings: "warning(s)",
  noCesium: "The globe could not be loaded (CesiumJS from the internet). The profile chart and the data still work.",
  noPlotly: "The chart library could not be loaded (Plotly from the internet).",
  profileEmpty: "Load a flight plan to see the vertical profile",
  rowEstimated: "Estimated total time (profile model)",
  rowFiled: "Filed EET (item 16 / totalEstimatedElapsedTime)",
  rowTrajectory: "Trajectory time (FIXM)",
  xAxis: "Along-route distance (NM)",
  yAxis: "Flight level (FL)",
  rawHeader: "As written in the file",
  meaningHeader: "Meaning",
  fieldHeader: "Field",
  itemHeader: "Item",
  moreLines: "more value(s) not shown",
  decodedNote: "Left: the value as written in the file. Right: what it means (from the ICAO decode tables). Hover a field name to see where the other format keeps it.",
  fixmCounterpart: "FIXM",
  fplCounterpart: "FPL2012",
  comparisonEmpty: "Load two flight plans to compare them.",
  comparisonLoading: "Comparing flight plans...",
  comparisonNote: "Normalized fields are compared where available; raw fields are marked. Route points include airway expansion and estimated TOC/TOD. Differences are B minus A.",
  comparisonFields: "Fields",
  comparisonPoints: "Route points",
  comparisonMetrics: "Summary metrics",
};

const SLOT_COLOR = { A: "#1f77b4", B: "#e8590c" };
const GREY = "#8a8a8a";
const MARKER_PX = { filed: 9, airway: 5, toc_tod: 9, estimated: 7 };
const PLOTLY_DASH = { solid: "solid", dashed: "dash", dotted: "dot" };

const state = { A: null, B: null };      // { filename, data } per slot, data = /api/parse response
const slotErrors = { A: null, B: null };
const uploadVersion = { A: 0, B: 0 };
let viewer = null;
let exaggeration = 5;
let panelSlot = "A";                     // flight shown in the Summary / Decoded fields tabs
let comparison = null;
let comparisonVersion = 0;

const banner = document.querySelector("#testNavdataBanner");
const globeMessage = document.querySelector("#globeMessage");
const flyButton = document.querySelector("#flyTo");

// ---------------------------------------------------------------- helpers

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, ch => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
}

function formatDuration(seconds) {
  if (seconds === null || seconds === undefined) return null;
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.round(seconds % 60);
  return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function formatAltitude(point) {
  if (point.alt_m === null || point.alt_m === undefined) return "unknown";
  const ft = point.alt_m / 0.3048;
  const text = `${Math.round(point.alt_m)} m / ${Math.round(ft)} ft / FL${String(Math.round(ft / 100)).padStart(3, "0")}`;
  return point.alt_is_estimated ? `${text} (estimated)` : text;
}

function showGlobeMessage(text) {
  globeMessage.textContent = text;
  globeMessage.hidden = !text;
}

// ---------------------------------------------------------------- globe

async function initGlobe() {
  if (typeof Cesium === "undefined") {
    showGlobeMessage(STRINGS.noCesium);
    return;
  }
  let token = null;
  try {
    token = (await (await fetch("/api/config")).json()).cesium_ion_token;
  } catch (error) {
    token = null;
  }
  const options = {
    baseLayerPicker: false, geocoder: false, homeButton: false, sceneModePicker: false,
    navigationHelpButton: false, animation: false, timeline: false, fullscreenButton: false,
  };
  if (token) {
    Cesium.Ion.defaultAccessToken = token;
    options.terrain = Cesium.Terrain.fromWorldTerrain();    // imagery: the Ion default base layer
  } else {
    options.baseLayer = Cesium.ImageryLayer.fromProviderAsync(
      Cesium.TileMapServiceImageryProvider.fromUrl(Cesium.buildModuleUrl("Assets/Textures/NaturalEarthII"))
    );
  }
  viewer = new Cesium.Viewer("globe", options);
  viewer.scene.globe.depthTestAgainstTerrain = false;
  renderGlobe();
}

function materialFor(style, color) {
  if (style === "dotted") {
    return new Cesium.PolylineDashMaterialProperty({
      color: Cesium.Color.fromCssColorString(GREY), dashLength: 24, dashPattern: parseInt("0011001100110011", 2),
    });
  }
  if (style === "dashed") return new Cesium.PolylineDashMaterialProperty({ color, dashLength: 16 });
  return color;
}

function popupHtml(slot, item, marker) {
  const point = item.data.model.points[marker.index];
  const rows = [
    ["Flight", `${slot}: ${item.data.model.identification.callsign || item.filename} (${item.data.format})`],
    ["Point", point.label],
    ["Kind / role", `${point.kind} / ${point.role}`],
    ["Latitude, longitude", `${point.lat.toFixed(5)}, ${point.lon.toFixed(5)}`],
    ["Altitude", formatAltitude(point)],
    ["Time (UTC)", point.time_utc ? `${point.time_utc}${point.time_is_estimated ? " (estimated)" : ""}` : "unknown"],
    ["Along route", point.along_route_m === null ? "unknown" : `${(point.along_route_m / 1852).toFixed(1)} NM`],
    ["Source", `${point.source}${point.filed ? "" : " (not written in the flight plan)"}`],
  ];
  if (point.via_airway) rows.push(["Added by airway", point.via_airway]);
  if (point.properties.length) rows.push(["Properties (file)", point.properties.join(", ")]);
  if (point.estimated_properties.length) rows.push(["Properties (estimated)", point.estimated_properties.join(", ")]);
  if (point.segment_to_next && point.segment_to_next.type) {
    rows.push(["Next segment", [point.segment_to_next.type, point.segment_to_next.designator].filter(Boolean).join(" ")]);
  }
  if (point.met) {
    rows.push(["Met", Object.entries(point.met).map(([key, value]) => `${key} ${value}`).join(", ")]);
  }
  return "<table>" + rows.map(([key, value]) => `<tr><th>${escapeHtml(key)}</th><td>${escapeHtml(value)}</td></tr>`).join("") + "</table>";
}

function renderGlobe() {
  if (!viewer) return;
  viewer.entities.removeAll();
  const all = [];
  for (const slot of ["A", "B"]) {
    const item = state[slot];
    if (!item) continue;
    const color = Cesium.Color.fromCssColorString(SLOT_COLOR[slot]);
    const { scene } = item.data;

    for (const run of scene.runs) {
      const flat = run.positions.flatMap(([lon, lat, alt]) => [lon, lat, alt * exaggeration]);
      const positions = Cesium.Cartesian3.fromDegreesArrayHeights(flat);
      all.push(...positions);
      viewer.entities.add({
        name: `${slot} ${run.style}`,
        polyline: { positions, arcType: Cesium.ArcType.GEODESIC, width: 3, material: materialFor(run.style, color) },
      });
    }

    for (const marker of scene.markers) {
      const position = Cesium.Cartesian3.fromDegrees(marker.lon, marker.lat, (marker.alt_m || 0) * exaggeration);
      all.push(position);
      const small = marker.marker === "airway";
      viewer.entities.add({
        name: `${slot}: ${marker.label}`,
        position,
        description: popupHtml(slot, item, marker),
        point: {
          pixelSize: MARKER_PX[marker.marker],
          color: marker.marker === "toc_tod" ? Cesium.Color.GOLD : color,
          outlineColor: marker.marker === "toc_tod" ? color : Cesium.Color.WHITE,
          outlineWidth: 2,
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
        },
        label: {
          text: marker.label,
          font: small ? "10px sans-serif" : "bold 12px sans-serif",
          fillColor: Cesium.Color.WHITE,
          outlineColor: color,
          outlineWidth: 3,
          style: Cesium.LabelStyle.FILL_AND_OUTLINE,
          verticalOrigin: slot === "A" ? Cesium.VerticalOrigin.BOTTOM : Cesium.VerticalOrigin.TOP,
          pixelOffset: new Cesium.Cartesian2(0, slot === "A" ? -10 : 10),
          distanceDisplayCondition: new Cesium.DistanceDisplayCondition(0, small ? 1.5e6 : 6e6),
          disableDepthTestDistance: Number.POSITIVE_INFINITY,
        },
      });
    }
  }
  viewer.__routePositions = all;
  flyButton.disabled = all.length === 0;
}

function flyToRoute() {
  const positions = viewer && viewer.__routePositions;
  if (!positions || !positions.length) return;
  const sphere = Cesium.BoundingSphere.fromPoints(positions);
  viewer.camera.flyToBoundingSphere(sphere, {
    duration: 1.5,
    offset: new Cesium.HeadingPitchRange(0, Cesium.Math.toRadians(-40), Math.max(sphere.radius * 3, 30000)),
  });
}

// ---------------------------------------------------------------- profile chart

function renderProfile() {
  const element = document.querySelector("#profileChart");
  if (typeof Plotly === "undefined") {
    element.textContent = STRINGS.noPlotly;
    return;
  }
  const traces = [];
  for (const slot of ["A", "B"]) {
    const item = state[slot];
    if (!item) continue;
    const color = SLOT_COLOR[slot];
    const { profile } = item.data.scene;
    const name = `${slot}: ${item.data.model.identification.callsign || item.filename} (${item.data.format})`;
    profile.traces.forEach((trace, index) => traces.push({
      type: "scatter", mode: "lines", x: trace.x_nm, y: trace.fl, text: trace.text,
      line: { color: trace.style === "dotted" ? GREY : color, dash: PLOTLY_DASH[trace.style], width: 2.5 },
      name, legendgroup: slot, showlegend: index === 0,
      hovertemplate: `%{text}<br>%{x:.1f} NM, FL%{y:.0f}<extra>${slot}</extra>`,
    }));
    if (profile.markers.length) {
      traces.push({
        type: "scatter", mode: "markers+text", x: profile.markers.map(m => m.x_nm), y: profile.markers.map(m => m.fl),
        text: profile.markers.map(m => m.label), textposition: slot === "A" ? "top center" : "bottom center",
        marker: { symbol: "diamond", size: 11, color: "gold", line: { color, width: 2 } },
        legendgroup: slot, showlegend: false, hovertemplate: `%{text}<br>%{x:.1f} NM, FL%{y:.0f}<extra>${slot}</extra>`,
      });
    }
  }
  const layout = {
    margin: { l: 60, r: 20, t: 30, b: 50 },
    xaxis: { title: STRINGS.xAxis, rangemode: "tozero" },
    yaxis: { title: STRINGS.yAxis, rangemode: "tozero" },
    legend: { orientation: "h", y: 1.15 },
    annotations: traces.length ? [] : [{ text: STRINGS.profileEmpty, showarrow: false, xref: "paper", yref: "paper", x: 0.5, y: 0.5 }],
  };
  Plotly.react(element, traces, layout, { responsive: true, displaylogo: false });
}

// ---------------------------------------------------------------- side panel

function setStatus(slot, text, isError = false) {
  const status = document.querySelector(`#status${slot}`);
  status.textContent = text;
  status.classList.toggle("error", isError);
}

function describeSlot(slot) {
  const item = state[slot];
  const status = document.querySelector(`#status${slot}`);
  status.classList.remove("error");
  status.replaceChildren();
  document.querySelector(`#slot${slot} .clear`).hidden = !item;
  if (!item) {
    if (slotErrors[slot]) setStatus(slot, slotErrors[slot], true);
    return;
  }
  const { data } = item;
  const lines = [
    `${STRINGS.loaded}: ${item.filename} - ${data.format}, ${data.model.points.length} ${STRINGS.points}, ${data.model.warnings.length} ${STRINGS.warnings}; parsed in ${data.parse_time_ms} ms`,
  ];
  if (data.format === "FPL2012") lines.push(STRINGS.estimatedNote);
  if (data.scene.gaps.length) {
    lines.push(`${STRINGS.unresolved}: ${data.scene.gaps.flatMap(gap => gap.names).join(", ")}`);
  }
  lines.forEach((line, index) => {
    const div = document.createElement("div");
    div.textContent = line;
    if (index > 0) div.className = "note";
    status.append(div);
  });
}

function renderTiming() {
  const table = document.querySelector("#timingTable");
  const rows = [
    [STRINGS.rowEstimated, "estimated_total_s"],
    [STRINGS.rowFiled, "filed_eet_s"],
    [STRINGS.rowTrajectory, "trajectory_s"],
  ];
  table.hidden = !(state.A || state.B);
  const body = table.querySelector("tbody");
  body.replaceChildren();
  for (const [label, key] of rows) {
    const tr = document.createElement("tr");
    const th = document.createElement("td");
    th.textContent = label;
    tr.append(th);
    for (const slot of ["A", "B"]) {
      const td = document.createElement("td");
      const value = state[slot] ? formatDuration(state[slot].data.timing[key]) : null;
      td.textContent = value || "-";
      if (!value) td.className = "muted";
      tr.append(td);
    }
    body.append(tr);
  }
}

// ---------------------------------------------------------------- summary and decoded fields

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

function renderSummary(item) {
  const table = el("table", "summary-table");
  for (const { label, value } of item.data.panel.summary) {
    const tr = el("tr");
    tr.append(el("th", null, label), el("td", null, value));
    table.append(tr);
  }
  return table;
}

function renderRawCell(row) {
  const cell = el("td", "raw");
  for (const line of row.raw) {
    const div = el("div", "raw-line");
    if (line.path) div.append(el("span", "raw-path", line.path));
    div.append(el("code", null, line.text));
    cell.append(div);
  }
  if (row.raw_more) cell.append(el("div", "muted", `+ ${row.raw_more} ${STRINGS.moreLines}`));
  return cell;
}

function renderDecoded(item) {
  const root = el("div");
  const showEmpty = document.querySelector("#showEmpty").checked;
  const fixm = item.data.format === "FIXM";
  const hideExtensions = document.querySelector("#hideExtensions").checked;
  root.append(el("p", "note", STRINGS.decodedNote));
  for (const group of item.data.panel.decoded) {
    const rows = group.rows.filter(row =>
      !(hideExtensions && row.extensions?.length && !row.present) &&
      (row.present || showEmpty || (!hideExtensions && row.extensions?.length)));
    if (!rows.length) continue;
    const section = el("section", "decoded-group");
    section.append(el("h3", null, group.title));
    const table = el("table", "decoded-table");
    const head = el("tr");
    [STRINGS.itemHeader, STRINGS.fieldHeader, STRINGS.rawHeader, STRINGS.meaningHeader].forEach(text => head.append(el("th", null, text)));
    const thead = el("thead");
    thead.append(head);
    table.append(thead);
    const body = el("tbody");
    for (const row of rows) {
      const tr = el("tr", row.present ? null : "absent");
      tr.dataset.item = row.item;
      tr.dataset.fixmPath = row.fixm_path;
      tr.append(el("td", "item", row.item));
      const label = el("td", "field");
      const name = el("div", "field-name", row.label);
      const counterpart = fixm ? `${STRINGS.fplCounterpart}: ${row.fpl_item}` : `${STRINGS.fixmCounterpart}: ${row.fixm_path}`;
      name.title = row.fpl_item || row.fixm_path ? counterpart : "";
      label.append(name);
      if (row.help) label.append(el("div", "muted", row.help));
      tr.append(label, renderRawCell(row));
      const meaning = el("td", "meaning");
      row.meaning.forEach(line => meaning.append(el("div", null, line)));
      (row.warnings || []).forEach(line => meaning.append(el("div", "field-warning", line)));
      if (!hideExtensions) {
        (row.extensions || []).forEach(extension => {
          const block = el("div", "extension-entry");
          block.append(el("div", "extension-label", `extension at ${extension.path} — ${extension.namespace_name || "unknown namespace"}`));
          extension.leaves.forEach(leaf => block.append(el("div", null, `${leaf.path} = ${leaf.value}`)));
          meaning.append(block);
        });
      }
      tr.append(meaning);
      body.append(tr);
    }
    table.append(body);
    section.append(table);
    root.append(section);
  }
  return root;
}

function showWarningTarget(slot, warning) {
  panelSlot = slot;
  renderDetails();
  selectTab("tabDecoded");
  const pointMatch = warning.match(/^(?:Unknown point|Bearing\/distance) ([^: ]+)/);
  const itemMatch = warning.match(/Item (10|13|15|16|18)(?:\s+([A-Z]+)\/)?/i);
  const field = pointMatch ? "15c" : itemMatch ? (itemMatch[2] || (itemMatch[1] === "15" ? "15c" : itemMatch[1])) :
    warning.includes("PBN/") ? "PBN" : null;
  if (field) {
    const row = [...document.querySelectorAll("#panelDecoded tr[data-item]")].find(node => node.dataset.item.startsWith(field));
    if (row) {
      row.classList.add("highlighted-field");
      row.scrollIntoView({ block: "center" });
    }
  }
  if (pointMatch && viewer) {
    const points = state[slot].data.model.points;
    const index = points.findIndex(point => point.name === pointMatch[1]);
    const point = points[index];
    const nearest = index < 0 ? null : point.resolved ? point : points.slice(0, index).reverse().find(p => p.resolved && p.lat !== null && p.lon !== null) ||
      points.slice(index + 1).find(p => p.resolved && p.lat !== null && p.lon !== null);
    if (nearest) viewer.camera.flyTo({
      destination: Cesium.Cartesian3.fromDegrees(nearest.lon, nearest.lat, Math.max((nearest.alt_m || 0) * exaggeration + 50000, 50000)),
      duration: 1.5,
    });
  }
}

function renderExtensionsAndWarnings() {
  const root = document.querySelector("#panelExtensions");
  root.replaceChildren();
  for (const slot of ["A", "B"]) {
    if (!state[slot]) continue;
    const item = state[slot];
    root.append(el("h3", null, `Flight ${slot}: warnings`));
    if (!item.data.model.warnings.length) {
      root.append(el("p", "note", "No warnings."));
    } else {
      const list = el("ul", "warning-list");
      item.data.model.warnings.forEach(warning => {
        const li = el("li");
        li.append(el("strong", null, warning.startsWith("Vertical profile and times are ESTIMATED:") ? "Info: " : "Warning: "));
        if (/^(?:Unknown point|Bearing\/distance) [^: ]+/.test(warning) ||
            /Item (?:10|13|15|16)\b|Item 18\s+[A-Z]+\/|PBN\//i.test(warning)) {
          const button = el("button", "warning-link", warning);
          button.type = "button";
          button.addEventListener("click", () => showWarningTarget(slot, warning));
          li.append(button);
        } else {
          li.append(document.createTextNode(warning));
        }
        list.append(li);
      });
      root.append(list);
    }
  }
  const item = state[panelSlot];
  if (!item) return;
  root.append(el("h3", null, `Flight ${panelSlot}: extensions`));
  if (document.querySelector("#hideExtensions").checked) {
    root.append(el("p", "note", "Extension data is hidden."));
    return;
  }
  const groups = new Map();
  item.data.model.extensions.forEach(extension => {
    const key = extension.namespace_name || extension.namespace || "Unknown namespace";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(extension);
  });
  if (!groups.size) root.append(el("p", "note", "No extension data."));
  for (const [namespace, extensions] of groups) {
    root.append(el("h4", null, namespace));
    extensions.forEach(extension => {
      const section = el("section", "extension-entry");
      section.append(el("div", "extension-label", `${extension.kind} at ${extension.path}`));
      if (extension.type) section.append(el("div", null, `Type: ${extension.type}`));
      extension.leaves.forEach(leaf => section.append(el("div", null, `${leaf.path} = ${leaf.value}`)));
      const details = el("details");
      details.append(el("summary", null, "XML snippet"), el("pre", null, extension.xml_snippet));
      section.append(details);
      root.append(section);
    });
  }
}

function comparisonValue(value) {
  if (value === null || value === undefined) return "\u2014";
  if (typeof value === "number") return String(Math.round(value * 100) / 100);
  if (Array.isArray(value)) return value.map(comparisonValue).join(", ");
  if (typeof value === "object") return Object.entries(value).map(([key, item]) =>
    `${key.split(".").pop()}: ${comparisonValue(item)}`).join("; ");
  return String(value);
}

function comparisonTable(headers, rows) {
  const table = el("table", "comparison-table");
  const head = el("tr");
  headers.forEach(text => head.append(el("th", null, text)));
  const thead = el("thead");
  thead.append(head);
  table.append(thead);
  const body = el("tbody");
  rows.forEach(values => {
    const tr = el("tr");
    values.forEach(value => tr.append(el("td", null, comparisonValue(value))));
    body.append(tr);
  });
  table.append(body);
  return table;
}

function renderComparison() {
  const root = document.querySelector("#panelComparison");
  root.replaceChildren();
  if (!state.A || !state.B) {
    root.append(el("p", "note", STRINGS.comparisonEmpty));
    return;
  }
  if (!comparison || comparison.loading) {
    root.append(el("p", "note", STRINGS.comparisonLoading));
    return;
  }
  if (comparison.error) {
    root.append(el("p", "field-warning", comparison.error));
    return;
  }
  root.append(el("p", "note", STRINGS.comparisonNote));
  root.append(el("h3", null, STRINGS.comparisonMetrics));
  const metrics = [
    ["Points", "point_count"], ["Maximum altitude (m)", "max_altitude_m"],
    ["Great-circle route distance (m)", "distance_m"], ["Filed EET (s)", "filed_eet_s"],
    ["Estimated airborne time (s)", "estimated_total_s"], ["FIXM trajectory time (s)", "trajectory_s"],
  ];
  root.append(comparisonTable(["Metric", "A", "B"], metrics.map(([label, key]) =>
    [label, comparison.metrics.a[key], comparison.metrics.b[key]])));
  root.append(el("h3", null, STRINGS.comparisonFields));
  root.append(comparisonTable(["Field", "A", "B", "Status"], comparison.fields.map(row =>
    [`${row.item} ${row.label} (${row.basis})`, row.a, row.b, row.status])));
  root.append(el("h3", null, STRINGS.comparisonPoints));
  const pointText = point => point ? `${point.label}${point.filed ? "" : " (derived)"}${point.alt_is_estimated || point.time_is_estimated ? " (estimated)" : ""}${point.change ? `; change: ${comparisonValue(point.change)}` : ""}` : null;
  root.append(comparisonTable(["A", "B", "Status", "Change", "\u0394 altitude (m)", "\u0394 time (s)"],
    comparison.points.map(row => [pointText(row.a), pointText(row.b), row.status,
      row.change_status === "absent" ? null : row.change_status, row.altitude_delta_m, row.time_delta_s])));
}

async function updateComparison() {
  const version = ++comparisonVersion;
  comparison = null;
  if (!state.A || !state.B) { renderComparison(); return; }
  comparison = { loading: true };
  renderComparison();
  const form = new FormData();
  form.append("A", state.A.file);
  form.append("B", state.B.file);
  try {
    const response = await fetch("/api/compare", { method: "POST", body: form });
    const data = await response.json();
    if (version !== comparisonVersion) return;
    comparison = response.ok ? data : { error: data.error || "Comparison failed." };
  } catch (error) {
    if (version !== comparisonVersion) return;
    comparison = { error: `Comparison failed: ${error.message}` };
  }
  renderComparison();
}

function renderDetails() {
  const details = document.querySelector("#details");
  if (!state[panelSlot]) panelSlot = state.A ? "A" : "B";
  details.hidden = !(state.A || state.B);
  for (const radio of document.querySelectorAll("input[name=panelSlot]")) {
    radio.checked = radio.value === panelSlot;
    radio.disabled = !state[radio.value];
  }
  const summary = document.querySelector("#panelSummary");
  const decoded = document.querySelector("#panelDecoded");
  summary.replaceChildren();
  decoded.replaceChildren();
  const item = state[panelSlot];
  if (!item) return;
  summary.append(renderSummary(item));
  decoded.append(renderDecoded(item));
  renderExtensionsAndWarnings();
  renderComparison();
}

function selectTab(id) {
  for (const tab of document.querySelectorAll("[role=tab]")) {
    const selected = tab.id === id;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    document.querySelector(`#${tab.getAttribute("aria-controls")}`).hidden = !selected;
  }
}

for (const tab of document.querySelectorAll("[role=tab]")) {
  tab.addEventListener("click", () => selectTab(tab.id));
  tab.addEventListener("keydown", event => {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    const tabs = [...document.querySelectorAll("[role=tab]")];
    const next = tabs[(tabs.indexOf(tab) + (event.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
    selectTab(next.id);
    next.focus();
  });
}
for (const radio of document.querySelectorAll("input[name=panelSlot]")) {
  radio.addEventListener("change", () => { panelSlot = radio.value; renderDetails(); });
}
document.querySelector("#showEmpty").addEventListener("change", renderDetails);
document.querySelector("#hideExtensions").addEventListener("change", renderDetails);

function refresh() {
  describeSlot("A");
  describeSlot("B");
  renderTiming();
  renderDetails();
  renderGlobe();
  renderProfile();
}

// ---------------------------------------------------------------- upload

async function upload(slot, file) {
  const version = ++uploadVersion[slot];
  slotErrors[slot] = null;
  setStatus(slot, STRINGS.reading);
  const form = new FormData();
  form.append("file", file);
  form.append("slot", slot);
  let ok = false;
  let message = null;
  try {
    const response = await fetch("/api/parse", { method: "POST", body: form });
    const data = await response.json();
    if (version !== uploadVersion[slot]) return;
    if (data.navdata) banner.hidden = !data.navdata.is_test;
    if (response.ok && !data.error) {
      state[slot] = { filename: file.name, file, data };
      panelSlot = slot;
      ok = true;
    } else {
      state[slot] = null;
      message = data.error || "The flight plan could not be read.";
    }
  } catch (error) {
    if (version !== uploadVersion[slot]) return;
    state[slot] = null;
    message = `The flight plan could not be read: ${error.message}`;
  }
  slotErrors[slot] = message;
  refresh();
  updateComparison();
  if (ok && viewer) flyToRoute();
}

function clearSlot(slot) {
  uploadVersion[slot]++;
  slotErrors[slot] = null;
  state[slot] = null;
  document.querySelector(`#file${slot}`).value = "";
  refresh();
  updateComparison();
}

for (const slot of ["A", "B"]) {
  const root = document.querySelector(`#slot${slot}`);
  const input = root.querySelector("input[type=file]");
  const zone = root.querySelector(".drop-zone");
  input.addEventListener("change", () => { if (input.files[0]) upload(slot, input.files[0]); });
  zone.addEventListener("dragover", event => { event.preventDefault(); zone.classList.add("dragover"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("dragover"));
  zone.addEventListener("drop", event => {
    event.preventDefault();
    zone.classList.remove("dragover");
    if (event.dataTransfer.files[0]) upload(slot, event.dataTransfer.files[0]);
  });
  root.querySelector(".clear").addEventListener("click", () => clearSlot(slot));
}
// a file dropped beside a drop zone must not make the browser navigate away from the page
window.addEventListener("dragover", event => event.preventDefault());
window.addEventListener("drop", event => event.preventDefault());

document.querySelector("#exaggeration").addEventListener("input", event => {
  exaggeration = Number(event.target.value);
  document.querySelector("#exaggerationValue").textContent = exaggeration;
  renderGlobe();
});
flyButton.addEventListener("click", flyToRoute);

renderTiming();
renderProfile();
initGlobe();
