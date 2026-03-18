const CITY_CONFIG = [
  {
    id: "italia",
    mapId: "map-italia",
    statsId: "stats-italia",
    dataPath: "./data_processed/forecast_pre_election/geojson/italy_regions_forecast_pre_election.geojson",
  },
  {
    id: "roma",
    mapId: "map-roma",
    statsId: "stats-roma",
    dataPath: "./data_processed/forecast_pre_election/geojson/precincts_roma_forecast_pre_election.geojson",
  },
  {
    id: "milano",
    mapId: "map-milano",
    statsId: "stats-milano",
    dataPath: "./data_processed/forecast_pre_election/geojson/precincts_milano_forecast_pre_election.geojson",
  },
];

function getColor(value) {
  if (value == null || Number.isNaN(value)) return "#d7ddd6";
  if (value > 70) return "#7f0000";
  if (value > 60) return "#b30000";
  if (value > 50) return "#e34a33";
  if (value > 40) return "#fc8d59";
  if (value > 30) return "#fdbb84";
  if (value > 20) return "#fdd49e";
  return "#fff5eb";
}

function styleFeature(feature) {
  const value = feature.properties.forecast_yes_share;
  return {
    fillColor: getColor(value != null ? value * 100 : value),
    weight: 0.35,
    opacity: 1,
    color: "rgba(43, 56, 55, 0.55)",
    fillOpacity: value == null ? 0.3 : 0.85,
  };
}

function formatPct(value) {
  if (value == null || Number.isNaN(value)) return "n.d.";
  return `${value.toFixed(2).replace(".", ",")}%`;
}

function buildTooltip(feature) {
  const props = feature.properties;
  const areaLabel =
    props.regione ??
    props.comune ??
    (props.SEZIONE != null ? `Sezione ${props.SEZIONE}` : "Area");
  const marginPct = props.forecast_margin == null ? null : props.forecast_margin * 100;

  return `
    <div class="map-tooltip">
      <strong>${areaLabel}</strong>
      <div>Forecast Si: ${formatPct(props.forecast_yes_share)}</div>
      <div>Forecast No: ${formatPct(props.forecast_no_share)}</div>
      <div>Margine netto: ${formatPct(marginPct)}</div>
    </div>
  `;
}

function renderStats(targetId, features) {
  const statsNode = document.getElementById(targetId);
  const values = features
    .map((feature) => feature.properties.forecast_yes_share)
    .filter((value) => typeof value === "number" && !Number.isNaN(value));

  if (!values.length) {
    statsNode.innerHTML = "<span>Nessun dato disponibile</span>";
    return;
  }

  const mean = values.reduce((sum, value) => sum + value, 0) / values.length;
  const max = Math.max(...values);
  const min = Math.min(...values);

  statsNode.innerHTML = `
    <span>Aree: ${features.length}</span>
    <span>Si medio: ${formatPct(mean)}</span>
    <span>Range: ${formatPct(min)} - ${formatPct(max)}</span>
  `;
}

async function buildMap(config) {
  const map = L.map(config.mapId, {
    zoomControl: true,
    scrollWheelZoom: false,
  });

  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: '&copy; OpenStreetMap contributors',
  }).addTo(map);

  try {
    const response = await fetch(config.dataPath);
    if (!response.ok) {
      throw new Error(`Errore HTTP ${response.status}`);
    }

    const geojson = await response.json();
    let layer;
    layer = L.geoJSON(geojson, {
      style: styleFeature,
      onEachFeature(feature, leafletLayer) {
        leafletLayer.bindTooltip(buildTooltip(feature), { sticky: true });
        leafletLayer.on({
          mouseover() {
            leafletLayer.setStyle({
              weight: 1.2,
              color: "#142322",
              fillOpacity: 0.95,
            });
            leafletLayer.bringToFront();
          },
          mouseout() {
            layer.resetStyle(leafletLayer);
          },
        });
      },
    }).addTo(map);

    map.fitBounds(layer.getBounds(), { padding: [12, 12] });
    renderStats(config.statsId, geojson.features);
  } catch (error) {
    document.getElementById(config.statsId).innerHTML = `<span>${error.message}</span>`;
    document.getElementById(config.mapId).innerHTML = `
      <div style="display:flex;height:100%;align-items:center;justify-content:center;padding:24px;color:#5b6c68;text-align:center;">
        Impossibile caricare la mappa.<br>${error.message}
      </div>
    `;
  }
}

CITY_CONFIG.forEach((config) => {
  buildMap(config);
});
