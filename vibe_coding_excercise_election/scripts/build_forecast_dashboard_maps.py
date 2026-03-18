from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
FORECAST_DIR = ROOT / "data_processed" / "forecast_pre_election"
GEOJSON_DIR = FORECAST_DIR / "geojson"
FIGURES_DIR = FORECAST_DIR / "figures"
BOUNDARIES_DIR = ROOT / "data_processed" / "italy_boundaries" / "Limiti01012024_g" / "Limiti01012024_g"


def _to_wgs84(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    if gdf.crs is None:
        gdf = gdf.set_crs(32632, allow_override=True)
    if str(gdf.crs).upper() != "EPSG:4326":
        gdf = gdf.to_crs(4326)
    return gdf


def build_italy_comuni_geojson() -> Path:
    comuni_path = BOUNDARIES_DIR / "Com01012024_g" / "Com01012024_g_WGS84.shp"
    comuni = gpd.read_file(comuni_path)
    comuni = _to_wgs84(comuni)
    comuni["comune"] = comuni["COMUNE"].astype(str).str.upper()

    forecast = pd.read_csv(FORECAST_DIR / "national_comune_forecast.csv")
    forecast["comune"] = forecast["comune"].astype(str).str.upper()
    forecast_by_name = (
        forecast.groupby("comune", as_index=False)
        .agg(
            forecast_yes_share=("forecast_yes_share", "mean"),
            forecast_no_share=("forecast_no_share", "mean"),
            forecast_margin=("forecast_margin", "mean"),
            expected_turnout=("expected_turnout", "mean"),
            electors_total=("electors_total", "sum"),
            regione=("regione", "first"),
            provincia=("provincia", "first"),
        )
    )

    merged = comuni.merge(forecast_by_name, on="comune", how="left")
    metric = merged.to_crs(3857)
    metric["geometry"] = metric.geometry.simplify(220, preserve_topology=True)
    merged = metric.to_crs(4326)

    out_path = GEOJSON_DIR / "italy_comuni_forecast_pre_election.geojson"
    merged.to_file(out_path, driver="GeoJSON")
    return out_path


def build_summary_figure(comuni_geojson: Path) -> Path:
    city_paths = {
        "Italia": comuni_geojson,
        "Roma": GEOJSON_DIR / "precincts_roma_forecast_pre_election.geojson",
        "Milano": GEOJSON_DIR / "precincts_milano_forecast_pre_election.geojson",
    }

    fig, axes = plt.subplots(1, 3, figsize=(22, 8), constrained_layout=True)

    for ax, (name, path) in zip(axes, city_paths.items()):
        gdf = gpd.read_file(path)
        gdf.plot(
            column="forecast_yes_share",
            cmap="RdBu",
            linewidth=0.02 if name == "Italia" else 0.03,
            edgecolor="white" if name == "Italia" else "#d9d9d9",
            legend=True,
            ax=ax,
            vmin=0.2,
            vmax=0.8,
            missing_kwds={"color": "#d9d9d9", "label": "Missing"},
        )
        ax.set_title(name, fontsize=15)
        ax.set_axis_off()

    fig.suptitle("Referendum 2026 - pre election forecast maps", fontsize=20)
    out_path = FIGURES_DIR / "italy_roma_milano_pre_election_forecast.png"
    fig.savefig(out_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return out_path


def main() -> None:
    GEOJSON_DIR.mkdir(parents=True, exist_ok=True)
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    comuni_geojson = build_italy_comuni_geojson()
    figure_path = build_summary_figure(comuni_geojson)
    print("Saved comuni geojson:", comuni_geojson)
    print("Saved summary figure:", figure_path)


if __name__ == "__main__":
    main()
