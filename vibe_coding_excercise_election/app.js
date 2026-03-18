const CITY_CONFIG = [
  {
    id: "roma",
    mapId: "map-roma",
    statsId: "stats-roma",
    dataPath: "./data_processed/maps/geojson_turnout/precincts_roma_turnout_europee_2024.geojson",
  },
  {
    id: "milano",
    mapId: "map-milano",
    statsId: "stats-milano",
    dataPath: "./data_processed/maps/geojson_turnout/precincts_milano_turnout_europee_2024.geojson",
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
  const turnout = feature.properties.turnout_pct;
  return {
    fillColor: getColor(turnout),
    weight: 0.35,
    opacity: 1,
    color: "rgba(43, 56, 55, 0.55)",
    fillOpacity: turnout == null ? 0.3 : 0.85,
  };
}

function formatPct(value) {
  if (value == null || Number.isNaN(value)) return "n.d.";
  return `${value.toFixed(2).replace(".", ",")}%`;
}

function buildTooltip(feature) {
  const props = feature.properties;
  return `
    <div class="map-tooltip">
      <strong>Sezione ${props.SEZIONE}</strong>
      <div>Affluenza: ${formatPct(props.turnout_pct)}</div>
      <div>Elettori: ${props.electors_total ?? "n.d."}</div>
      <div>Votanti: ${props.voters_final ?? "n.d."}</div>
    </div>
  `;
}

function renderStats(targetId, features) {
  const statsNode = document.getElementById(targetId);
  const turnoutValues = features
    .map((feature) => feature.properties.turnout_pct)
    .filter((value) => typeof value === "number" && !Number.isNaN(value));

  if (!turnoutValues.length) {
    statsNode.innerHTML = "<span>Nessun dato disponibile</span>";
    return;
  }

  const mean = turnoutValues.reduce((sum, value) => sum + value, 0) / turnoutValues.length;
  const max = Math.max(...turnoutValues);
  const min = Math.min(...turnoutValues);

  statsNode.innerHTML = `
    <span>Sezioni: ${features.length}</span>
    <span>Media: ${formatPct(mean)}</span>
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
    const layer = L.geoJSON(geojson, {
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
