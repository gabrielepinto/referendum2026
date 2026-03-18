const DASHBOARD_DATA = window.__DASHBOARD_DATA__ || null;
const FORECAST_DATA = window.__FORECAST_GEOJSON__ || {};
const NOWCAST_DATA = window.__NOWCAST_GEOJSON__ || {};

const TILE_CONFIG = {
  url: "https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png",
  options: {
    subdomains: "abcd",
    maxZoom: 20,
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors ' +
      '&copy; <a href="https://carto.com/attributions" target="_blank" rel="noreferrer">CARTO</a>',
  },
};

const SCENARIO_CONFIG = [
  { id: "scenario-35", mapId: "map-scenario-35", statsId: "stats-scenario-35", label: "Scenario 35%", turnout: 0.35 },
  { id: "scenario-45", mapId: "map-scenario-45", statsId: "stats-scenario-45", label: "Scenario 45%", turnout: 0.45 },
  { id: "scenario-55", mapId: "map-scenario-55", statsId: "stats-scenario-55", label: "Scenario 55%", turnout: 0.55 },
];

const NOWCAST_MAP_CONFIG = [
  { id: "italia", mapId: "map-nowcast-italia", statsId: "stats-nowcast-italia", label: "Italia", key: "italia" },
  { id: "roma", mapId: "map-nowcast-roma", statsId: "stats-nowcast-roma", label: "Roma", key: "roma" },
  { id: "milano", mapId: "map-nowcast-milano", statsId: "stats-nowcast-milano", label: "Milano", key: "milano" },
];

function clamp(value, lower, upper) {
  return Math.max(lower, Math.min(upper, value));
}

function getColor(value) {
  if (value == null || Number.isNaN(value)) return "#d7ddd6";
  if (value > 70) return "#2166ac";
  if (value > 60) return "#4393c3";
  if (value > 50) return "#92c5de";
  if (value > 40) return "#f7f7f7";
  if (value > 30) return "#f4a582";
  if (value > 20) return "#d6604d";
  return "#b2182b";
}

function hexToRgb(hex) {
  const normalized = hex.replace("#", "");
  const value = normalized.length === 3
    ? normalized.split("").map((char) => char + char).join("")
    : normalized;
  return {
    r: parseInt(value.slice(0, 2), 16),
    g: parseInt(value.slice(2, 4), 16),
    b: parseInt(value.slice(4, 6), 16),
  };
}

function blendColors(baseHex, mixHex, weight) {
  const base = hexToRgb(baseHex);
  const mix = hexToRgb(mixHex);
  const t = clamp(weight, 0, 1);
  const channel = (a, b) => Math.round((1 - t) * a + t * b);
  return `rgb(${channel(mix.r, base.r)}, ${channel(mix.g, base.g)}, ${channel(mix.b, base.b)})`;
}

function formatPct(value) {
  if (value == null || Number.isNaN(value)) return "n.d.";
  return `${(value * 100).toFixed(1).replace(".", ",")}%`;
}

function formatPctPoints(value) {
  if (value == null || Number.isNaN(value)) return "n.d.";
  return `${value.toFixed(1).replace(".", ",")} p.p.`;
}

function formatInt(value) {
  if (value == null || Number.isNaN(value)) return "n.d.";
  return new Intl.NumberFormat("it-IT").format(value);
}

function styleFeature(feature, valueKey = "forecast_yes_share", mode = "forecast") {
  const value = feature.properties[valueKey];
  const baseColor = getColor(value != null ? value * 100 : value);
  const completion =
    mode === "nowcast"
      ? (
          typeof feature.properties.sections_reported_pct === "number" && !Number.isNaN(feature.properties.sections_reported_pct)
            ? feature.properties.sections_reported_pct
            : feature.properties.result_available === true
              ? 1
              : 0
        )
      : 1;
  return {
    fillColor: blendColors(baseColor, "#c7ccd1", completion),
    weight: feature.geometry?.type === "Polygon" || feature.geometry?.type === "MultiPolygon" ? 0.08 : 0.14,
    opacity: 1,
    color: "rgba(34, 34, 34, 0.12)",
    fillOpacity: value == null ? 0.18 : 0.84,
    smoothFactor: 0.4,
  };
}

function buildTooltip(feature, mode = "forecast") {
  const props = feature.properties;
  const comuneLabel = props.comune ?? props.COMUNE ?? "Comune non disponibile";
  const areaLabel =
    props.SEZIONE != null
      ? `${comuneLabel} - Sezione ${props.SEZIONE}`
      : comuneLabel;
  const yesKey = mode === "nowcast" ? "nowcast_yes_share" : "forecast_yes_share";
  const noKey = mode === "nowcast" ? "nowcast_no_share" : "forecast_no_share";
  const marginKey = mode === "nowcast" ? "nowcast_margin" : "forecast_margin";
  const turnoutKey = mode === "nowcast" ? "turnout_observed" : "expected_turnout";
  const turnoutLabel = mode === "nowcast" ? "Affluenza osservata" : "Affluenza attesa";
  const marginPct = props[marginKey];
  const sectionsPct =
    typeof props.sections_reported_pct === "number" && !Number.isNaN(props.sections_reported_pct)
      ? props.sections_reported_pct
      : props.result_available === true
        ? 1
        : props.result_available === false
          ? 0
          : null;

  return `
    <div class="map-tooltip">
      <strong>${areaLabel}</strong>
      <div>${mode === "nowcast" ? "Nowcast" : "Forecast"} Si: ${formatPct(props[yesKey])}</div>
      <div>${mode === "nowcast" ? "Nowcast" : "Forecast"} No: ${formatPct(props[noKey])}</div>
      <div>Margine netto: ${formatPct(marginPct)}</div>
      <div>${turnoutLabel}: ${formatPct(props[turnoutKey])}</div>
      ${mode === "nowcast" ? `<div>Sezioni scrutinate: ${formatPct(sectionsPct)}</div>` : ""}
    </div>
  `;
}

function renderStats(targetId, features, mode = "forecast") {
  const statsNode = document.getElementById(targetId);
  const key = mode === "nowcast" ? "nowcast_yes_share" : "forecast_yes_share";
  const values = features
    .map((feature) => feature.properties[key])
    .filter((value) => typeof value === "number" && !Number.isNaN(value));

  if (!values.length) {
    statsNode.innerHTML = "<span>Nessun dato disponibile</span>";
    return;
  }

  const mean = values.reduce((sum, value) => sum + value, 0) / values.length;
  const max = Math.max(...values);
  const min = Math.min(...values);

  const completionValues =
    mode === "nowcast"
      ? features
          .map((feature) => feature.properties.completion_rate)
          .filter((value) => typeof value === "number" && !Number.isNaN(value))
      : [];

  const info = [
    `<span>Aree: ${features.length}</span>`,
    `<span>${mode === "nowcast" ? "Si nowcast" : "Si medio"}: ${formatPct(mean)}</span>`,
    `<span>Range: ${formatPct(min)} - ${formatPct(max)}</span>`,
  ];

  if (completionValues.length) {
    const completion = completionValues.reduce((sum, value) => sum + value, 0) / completionValues.length;
    info.push(`<span>Scrutinio: ${formatPct(completion)}</span>`);
  }

  statsNode.innerHTML = info.join("");
}

function addLegend(map, title) {
  const legend = L.control({ position: "bottomright" });

  legend.onAdd = function onAdd() {
    const div = L.DomUtil.create("div", "leaflet-legend");
    div.innerHTML = `
      <div class="leaflet-legend-title">${title}</div>
      <div class="leaflet-legend-row"><span class="legend-box" style="background:${getColor(10)}"></span><span>No forte</span></div>
      <div class="leaflet-legend-row"><span class="legend-box" style="background:${getColor(25)}"></span><span>No moderato</span></div>
      <div class="leaflet-legend-row"><span class="legend-box" style="background:${getColor(45)}"></span><span>Area contendibile</span></div>
      <div class="leaflet-legend-row"><span class="legend-box" style="background:${getColor(55)}"></span><span>Si moderato</span></div>
      <div class="leaflet-legend-row"><span class="legend-box" style="background:${getColor(75)}"></span><span>Si forte</span></div>
    `;
    return div;
  };

  legend.addTo(map);
}

function createMap(mapId) {
  const map = L.map(mapId, {
    zoomControl: true,
    scrollWheelZoom: false,
    preferCanvas: true,
  });

  L.tileLayer(TILE_CONFIG.url, TILE_CONFIG.options).addTo(map);
  return map;
}

function attachLayerEvents(layer, map, mode, label) {
  layer.eachLayer((leafletLayer) => {
    if (!leafletLayer.feature) return;
    leafletLayer.bindPopup(buildTooltip(leafletLayer.feature, mode), {
      autoPan: true,
      closeButton: false,
    });
    leafletLayer.on({
      mouseover() {
        leafletLayer.setStyle({
          weight: label === "Italia" ? 0.22 : 0.14,
          color: "rgba(17, 17, 17, 0.32)",
          fillOpacity: 0.95,
        });
      },
      mouseout() {
        layer.resetStyle(leafletLayer);
      },
      click() {
        leafletLayer.openPopup();
      },
    });
  });
}

function transformScenarioGeojson(baseGeojson, scenarioTurnout) {
  const expectedNationalTurnout = DASHBOARD_DATA?.forecast?.expected_turnout ?? 0.45;
  const scenarioFeatures = baseGeojson.features.map((feature) => {
    const cloned = {
      ...feature,
      properties: { ...feature.properties },
    };
    const baseYes = cloned.properties.forecast_yes_share;
    if (typeof baseYes === "number" && !Number.isNaN(baseYes)) {
      const expectedLocalTurnout =
        typeof cloned.properties.expected_turnout === "number" && !Number.isNaN(cloned.properties.expected_turnout)
          ? cloned.properties.expected_turnout
          : expectedNationalTurnout;
      const turnoutShift = 0.22 * (scenarioTurnout - expectedLocalTurnout);
      const structuralBoost = 0.07 * (expectedLocalTurnout - expectedNationalTurnout);
      const adjustedYes = clamp(baseYes + turnoutShift + structuralBoost, 0.18, 0.82);
      cloned.properties.forecast_yes_share = adjustedYes;
      cloned.properties.forecast_no_share = 1 - adjustedYes;
      cloned.properties.forecast_margin = adjustedYes - (1 - adjustedYes);
      cloned.properties.scenario_turnout = scenarioTurnout;
    }
    return cloned;
  });

  return {
    ...baseGeojson,
    features: scenarioFeatures,
  };
}

function renderScenarioMaps() {
  const italyGeojson = FORECAST_DATA.italia;
  if (!italyGeojson) {
    return;
  }

  SCENARIO_CONFIG.forEach((config) => {
    const map = createMap(config.mapId);
    const scenarioGeojson = transformScenarioGeojson(italyGeojson, config.turnout);
    const layer = L.geoJSON(scenarioGeojson, {
      style: (feature) => styleFeature(feature, "forecast_yes_share", "forecast"),
    }).addTo(map);

    attachLayerEvents(layer, map, "forecast", "Italia");
    map.fitBounds(layer.getBounds(), { padding: [12, 12] });
    renderStats(config.statsId, scenarioGeojson.features, "forecast");
    addLegend(map, `${config.label} - blu Si / rosso No`);
  });
}

function renderNowcastMaps() {
  NOWCAST_MAP_CONFIG.forEach((config) => {
    const target = NOWCAST_DATA[config.key];
    const statsNode = document.getElementById(config.statsId);

    if (!target) {
      statsNode.innerHTML = "<span>Layer nowcast non disponibile</span>";
      return;
    }

    const map = createMap(config.mapId);
    const layer = L.geoJSON(target, {
      style: (feature) => styleFeature(feature, "nowcast_yes_share", "nowcast"),
    }).addTo(map);

    attachLayerEvents(layer, map, "nowcast", config.label);
    map.fitBounds(layer.getBounds(), { padding: [16, 16] });
    renderStats(config.statsId, target.features, "nowcast");
    addLegend(map, `${config.label} - blu Si / rosso No`);
  });
}

function renderTopSummary() {
  if (!DASHBOARD_DATA) {
    return;
  }

  document.getElementById("last-updated-pill").textContent = `Ultimo aggiornamento: ${DASHBOARD_DATA.updated_at}`;

  document.getElementById("current-summary-main").textContent =
    `${formatPct(DASHBOARD_DATA.nowcast.yes_share)} Si`;
  document.getElementById("current-summary-detail").textContent =
    `${formatPct(DASHBOARD_DATA.nowcast.no_share)} No - affluenza osservata ${formatPct(DASHBOARD_DATA.nowcast.observed_turnout)}`;

  const reliability = Math.round(DASHBOARD_DATA.uncertainty.confidence_score);
  document.getElementById("forecast-summary-main").textContent =
    `${formatPct(DASHBOARD_DATA.forecast.yes_share)} Si`;
  document.getElementById("forecast-summary-detail").textContent =
    `${formatPct(DASHBOARD_DATA.forecast.no_share)} No (affidabilita ${reliability}/100)`;

  document.getElementById("completion-summary-main").textContent =
    `${formatPct(DASHBOARD_DATA.nowcast.weighted_completion_rate)}`;
  document.getElementById("completion-summary-detail").textContent =
    `${formatInt(DASHBOARD_DATA.nowcast.sections_reported)} sezioni su ${formatInt(DASHBOARD_DATA.nowcast.sections_total)}`;

  const score = Math.round(DASHBOARD_DATA.uncertainty.score);
  const fill = document.getElementById("uncertainty-meter-fill");
  const scoreNode = document.getElementById("uncertainty-score");
  const copyNode = document.getElementById("uncertainty-copy");
  fill.style.width = `${score}%`;
  scoreNode.textContent = `${score}/100`;
  scoreNode.className = `uncertainty-score uncertainty-${DASHBOARD_DATA.uncertainty.label}`;
  copyNode.textContent =
    `Incertezza ${DASHBOARD_DATA.uncertainty.label}: cresce se l'affluenza osservata si discosta dal previsto oppure se il risultato nazionale stimato appare meno plausibile rispetto al forecast iniziale.`;
}

renderTopSummary();
renderScenarioMaps();
renderNowcastMaps();
