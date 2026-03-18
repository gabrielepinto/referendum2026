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


def build_italy_regions_geojson() -> Path:
    regions_path = BOUNDARIES_DIR / "Reg01012024_g" / "Reg01012024_g_WGS84.shp"
    regions = gpd.read_file(regions_path)
    regions["regione"] = regions["DEN_REG"].astype(str).str.upper()

    forecast = pd.read_csv(FORECAST_DIR / "regional_forecast_summary.csv")
    forecast["regione"] = forecast["regione"].astype(str).str.upper()

    merged = regions.merge(forecast, on="regione", how="left")
    merged["forecast_margin"] = merged["forecast_yes_share"] - merged["forecast_no_share"]

    out_path = GEOJSON_DIR / "italy_regions_forecast_pre_election.geojson"
    merged.to_file(out_path, driver="GeoJSON")
    return out_path


def build_summary_figure(regions_geojson: Path) -> Path:
    city_paths = {
        "Italia": regions_geojson,
        "Roma": GEOJSON_DIR / "precincts_roma_forecast_pre_election.geojson",
        "Milano": GEOJSON_DIR / "precincts_milano_forecast_pre_election.geojson",
    }

    fig, axes = plt.subplots(1, 3, figsize=(22, 8), constrained_layout=True)

    for ax, (name, path) in zip(axes, city_paths.items()):
        gdf = gpd.read_file(path)
        gdf.plot(
            column="forecast_yes_share",
            cmap="RdYlBu_r",
            linewidth=0.08,
            edgecolor="white",
            legend=True,
            ax=ax,
            vmin=0.2,
            vmax=0.8,
            missing_kwds={"color": "#d9d9d9", "label": "Missing"},
        )
        ax.set_title(name, fontsize=15)
        ax.set_axis_off()

    fig.suptitle("Referendum 2026 · pre election forecast maps", fontsize=20)
    out_path = FIGURES_DIR / "italy_roma_milano_pre_election_forecast.png"
    fig.savefig(out_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return out_path


def main() -> None:
    GEOJSON_DIR.mkdir(parents=True, exist_ok=True)
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    regions_geojson = build_italy_regions_geojson()
    figure_path = build_summary_figure(regions_geojson)
    print("Saved regional geojson:", regions_geojson)
    print("Saved summary figure:", figure_path)


if __name__ == "__main__":
    main()
