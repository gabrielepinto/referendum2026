from __future__ import annotations

import argparse
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
FORECAST_DIR = ROOT / "data_processed" / "forecast_pre_election"
NOWCAST_DIR = ROOT / "data_processed" / "nowcast_test"


def get_paths(input_subdir: str, output_subdir: str) -> tuple[Path, Path]:
    fake_dir = NOWCAST_DIR / input_subdir
    output_dir = NOWCAST_DIR / output_subdir
    return fake_dir, output_dir


def load_comune_centroids() -> pd.DataFrame:
    gdf = gpd.read_file(FORECAST_DIR / "geojson" / "italy_comuni_forecast_pre_election.geojson")
    metric = gdf.to_crs(3857)
    centroids = metric.geometry.centroid
    frame = pd.DataFrame(gdf.drop(columns="geometry"))
    frame["x"] = centroids.x
    frame["y"] = centroids.y
    frame["comune"] = frame["comune"].astype(str).str.upper()
    return frame[["comune", "x", "y"]]


def load_section_centroids(city_slug: str) -> pd.DataFrame:
    gdf = gpd.read_file(FORECAST_DIR / "geojson" / f"precincts_{city_slug}_forecast_pre_election.geojson")
    metric = gdf.to_crs(3857)
    centroids = metric.geometry.centroid
    frame = pd.DataFrame(gdf.drop(columns="geometry"))
    frame["x"] = centroids.x
    frame["y"] = centroids.y
    return frame[["section", "x", "y"]]


def weighted_neighbor_average(
    x: np.ndarray,
    y: np.ndarray,
    values: np.ndarray,
    mask_observed: np.ndarray,
    radius_m: float,
) -> np.ndarray:
    dx = x[:, None] - x[None, :]
    dy = y[:, None] - y[None, :]
    dist = np.sqrt(dx * dx + dy * dy)
    within = (dist > 0) & (dist <= radius_m) & mask_observed[None, :]
    weights = np.where(within, 1.0 / np.maximum(dist, 1000.0), 0.0)
    num = (weights * np.where(mask_observed, values, 0.0)[None, :]).sum(axis=1)
    den = weights.sum(axis=1)
    out = np.divide(num, den, out=np.full(len(x), np.nan), where=den > 0)
    return out


def run_comune_nowcast(fake_dir: Path) -> tuple[pd.DataFrame, dict[str, float]]:
    comuni = pd.read_csv(fake_dir / "fake_nowcast_comuni.csv")
    coords = load_comune_centroids()
    comuni["comune"] = comuni["comune"].astype(str).str.upper()
    comuni = comuni.merge(coords, on="comune", how="left")

    prior = comuni["forecast_yes_share"].to_numpy()
    observed = comuni["observed_yes_share_partial"].to_numpy()
    completion = comuni["completion_rate"].fillna(0.0).to_numpy()
    x = comuni["x"].fillna(comuni["x"].median()).to_numpy()
    y = comuni["y"].fillna(comuni["y"].median()).to_numpy()
    observed_mask = np.isfinite(observed)

    neighbor_obs = weighted_neighbor_average(x, y, observed, observed_mask, radius_m=100_000.0)
    neighbor_prior = weighted_neighbor_average(x, y, prior, np.isfinite(prior), radius_m=100_000.0)
    historical_ratio = np.divide(prior, neighbor_prior, out=np.ones_like(prior), where=np.isfinite(neighbor_prior) & (neighbor_prior > 0))
    spatial_projection = np.clip(neighbor_obs * historical_ratio, 0.03, 0.97)

    turnout_signal = comuni["turnout_observed"].fillna(comuni["expected_turnout"]) - comuni["expected_turnout"]
    turnout_projection = np.clip(prior + 0.55 * turnout_signal, 0.03, 0.97)

    fallback_projection = np.where(np.isfinite(spatial_projection), 0.7 * spatial_projection + 0.3 * prior, 0.75 * prior + 0.25 * turnout_projection)
    nowcast_yes = completion * np.where(np.isfinite(observed), observed, fallback_projection) + (1 - completion) * (0.6 * fallback_projection + 0.4 * turnout_projection)
    nowcast_yes = np.clip(nowcast_yes, 0.03, 0.97)

    comuni["neighbor_observed_yes"] = neighbor_obs
    comuni["historical_ratio_vs_neighbors"] = historical_ratio
    comuni["turnout_projection_yes"] = turnout_projection
    comuni["nowcast_yes_share"] = nowcast_yes
    comuni["nowcast_no_share"] = 1.0 - comuni["nowcast_yes_share"]

    summary = {
        "nowcast_yes_share_national": float(
            np.nansum(comuni["electors_total"] * comuni["turnout_observed"] * comuni["nowcast_yes_share"])
            / np.nansum(comuni["electors_total"] * comuni["turnout_observed"])
        ),
        "num_comuni_observed_zero": int((comuni["sections_reported"] == 0).sum()),
        "mean_completion_rate": float(comuni["completion_rate"].mean()),
    }
    return comuni, summary


def run_section_nowcast(fake_dir: Path, city_slug: str) -> pd.DataFrame:
    sections = pd.read_csv(fake_dir / "fake_nowcast_sections.csv")
    sections = sections[sections["city_slug"] == city_slug].copy()
    coords = load_section_centroids(city_slug)
    sections = sections.merge(coords, on="section", how="left")

    prior = sections["forecast_yes_share"].to_numpy()
    observed = sections["observed_yes_share"].to_numpy()
    observed_mask = np.isfinite(observed)
    x = sections["x"].to_numpy()
    y = sections["y"].to_numpy()

    neighbor_obs = weighted_neighbor_average(x, y, observed, observed_mask, radius_m=2_000.0)
    neighbor_prior = weighted_neighbor_average(x, y, prior, np.isfinite(prior), radius_m=2_000.0)
    historical_ratio = np.divide(prior, neighbor_prior, out=np.ones_like(prior), where=np.isfinite(neighbor_prior) & (neighbor_prior > 0))
    spatial_projection = np.clip(neighbor_obs * historical_ratio, 0.03, 0.97)
    turnout_signal = sections["turnout_observed"] - sections["turnout_expected"]
    turnout_projection = np.clip(prior + 0.65 * turnout_signal, 0.03, 0.97)

    nowcast = np.where(
        observed_mask,
        observed,
        np.where(np.isfinite(spatial_projection), 0.65 * spatial_projection + 0.35 * turnout_projection, 0.7 * prior + 0.3 * turnout_projection),
    )
    nowcast = np.clip(nowcast, 0.03, 0.97)

    sections["neighbor_observed_yes"] = neighbor_obs
    sections["historical_ratio_vs_neighbors"] = historical_ratio
    sections["nowcast_yes_share"] = nowcast
    sections["nowcast_no_share"] = 1.0 - nowcast
    return sections


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-subdir", default="fake_db")
    parser.add_argument("--output-subdir", default="outputs")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    fake_dir, output_dir = get_paths(args.input_subdir, args.output_subdir)
    output_dir.mkdir(parents=True, exist_ok=True)

    comuni_nowcast, summary = run_comune_nowcast(fake_dir)
    comuni_nowcast.to_csv(output_dir / "nowcast_comuni.csv", index=False)

    section_frames = []
    for city_slug in ["roma", "milano"]:
        city_sections = run_section_nowcast(fake_dir, city_slug)
        city_sections.to_csv(output_dir / f"nowcast_sections_{city_slug}.csv", index=False)
        section_frames.append(city_sections)

    all_sections = pd.concat(section_frames, ignore_index=True)
    all_sections.to_csv(output_dir / "nowcast_sections_all.csv", index=False)

    with open(output_dir / "nowcast_summary.json", "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2)

    print("Saved comune nowcast:", output_dir / "nowcast_comuni.csv")
    print("Saved section nowcast:", output_dir / "nowcast_sections_all.csv")
    print("Saved summary:", output_dir / "nowcast_summary.json")


if __name__ == "__main__":
    main()
