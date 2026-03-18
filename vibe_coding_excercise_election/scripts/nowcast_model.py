from __future__ import annotations

import sqlite3
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from sklearn.neighbors import BallTree


ROOT = Path(__file__).resolve().parents[1]
SIM_DIR = ROOT / "data_processed" / "nowcast_simulation"
FORECAST_DIR = ROOT / "data_processed" / "forecast_pre_election"
NOWCAST_DIR = ROOT / "data_processed" / "nowcast_outputs"

EARTH_RADIUS_KM = 6371.0088


def haversine_neighbors(lat: np.ndarray, lon: np.ndarray, radius_km: float) -> tuple[BallTree, np.ndarray]:
    radians = np.deg2rad(np.column_stack([lat, lon]))
    tree = BallTree(radians, metric="haversine")
    radius = radius_km / EARTH_RADIUS_KM
    return tree, radius


def weighted_mean(values: np.ndarray, weights: np.ndarray) -> float:
    valid = np.isfinite(values) & np.isfinite(weights) & (weights > 0)
    if valid.sum() == 0:
        return np.nan
    return float(np.average(values[valid], weights=weights[valid]))


def run_comune_nowcast(comuni: pd.DataFrame) -> pd.DataFrame:
    comuni = comuni.copy()
    comuni["lat"] = pd.to_numeric(comuni["lat"], errors="coerce")
    comuni["lon"] = pd.to_numeric(comuni["lon"], errors="coerce")
    comuni["reported_yes_share"] = pd.to_numeric(comuni["reported_yes_share"], errors="coerce")
    comuni["forecast_yes_share"] = pd.to_numeric(comuni["forecast_yes_share"], errors="coerce")
    comuni["turnout_observed"] = pd.to_numeric(comuni["turnout_observed"], errors="coerce")
    comuni["expected_turnout"] = pd.to_numeric(comuni["expected_turnout"], errors="coerce")
    comuni["reporting_fraction"] = pd.to_numeric(comuni["reporting_fraction"], errors="coerce").fillna(0)

    valid_geo = comuni["lat"].notna() & comuni["lon"].notna()
    tree, radius = haversine_neighbors(comuni.loc[valid_geo, "lat"].values, comuni.loc[valid_geo, "lon"].values, 100)
    valid_idx = np.flatnonzero(valid_geo.values)

    nowcast = np.full(len(comuni), np.nan)
    lower = 0.03
    upper = 0.97

    for position, base_idx in enumerate(valid_idx):
        row = comuni.iloc[base_idx]
        prior = row["forecast_yes_share"]
        turnout_shift = 0.30 * ((row["turnout_observed"] or prior) - (row["expected_turnout"] or row["turnout_observed"]))

        if row["reporting_fraction"] >= 0.999 and np.isfinite(row["reported_yes_share"]):
            nowcast[base_idx] = float(np.clip(row["reported_yes_share"], lower, upper))
            continue

        neighbor_positions = tree.query_radius(tree.data[position: position + 1], r=radius, return_distance=True)
        neigh_pos = neighbor_positions[0][0]
        neigh_dist = neighbor_positions[1][0] * EARTH_RADIUS_KM
        neigh_global = valid_idx[neigh_pos]
        mask = neigh_global != base_idx
        neigh_global = neigh_global[mask]
        neigh_dist = neigh_dist[mask]

        neigh_df = comuni.iloc[neigh_global]
        reporting_mask = neigh_df["reported_yes_share"].notna().values
        neigh_df = neigh_df.loc[reporting_mask]
        neigh_dist = neigh_dist[reporting_mask]

        if len(neigh_df) > 0:
            weights = np.exp(-neigh_dist / 35.0) * (0.25 + neigh_df["reporting_fraction"].values)
            neigh_obs = weighted_mean(neigh_df["reported_yes_share"].values, weights)
            neigh_prior = weighted_mean(neigh_df["forecast_yes_share"].values, weights)
            if np.isfinite(neigh_obs) and np.isfinite(neigh_prior) and neigh_prior > 0:
                ratio = prior / neigh_prior
                neighbor_component = np.clip(ratio * neigh_obs, lower, upper)
            else:
                neighbor_component = prior
        else:
            neighbor_component = prior

        baseline = np.clip(0.6 * prior + 0.4 * neighbor_component + turnout_shift, lower, upper)

        if np.isfinite(row["reported_yes_share"]):
            local_weight = 0.20 + 0.80 * np.sqrt(max(row["reporting_fraction"], 0))
            estimate = local_weight * row["reported_yes_share"] + (1 - local_weight) * baseline
        else:
            estimate = baseline

        nowcast[base_idx] = float(np.clip(estimate, lower, upper))

    comuni["nowcast_yes_share"] = nowcast
    comuni["nowcast_yes_share"] = comuni["nowcast_yes_share"].fillna(comuni["forecast_yes_share"])
    comuni["nowcast_no_share"] = 1 - comuni["nowcast_yes_share"]
    comuni["nowcast_margin"] = comuni["nowcast_yes_share"] - comuni["nowcast_no_share"]
    return comuni


def run_section_nowcast(sections: pd.DataFrame, comune_nowcast: pd.DataFrame) -> pd.DataFrame:
    sections = sections.copy()
    comune_anchor = comune_nowcast.set_index("comune")["nowcast_yes_share"].to_dict()
    outputs: list[pd.DataFrame] = []

    for city_slug, sdf in sections.groupby("city_slug", dropna=False):
        sdf = sdf.copy()
        sdf["lat"] = pd.to_numeric(sdf["lat"], errors="coerce")
        sdf["lon"] = pd.to_numeric(sdf["lon"], errors="coerce")
        sdf["reported_yes_share"] = pd.to_numeric(sdf["reported_yes_share"], errors="coerce")
        sdf["forecast_yes_share"] = pd.to_numeric(sdf["forecast_yes_share"], errors="coerce")
        sdf["turnout_observed"] = pd.to_numeric(sdf["turnout_observed"], errors="coerce")
        sdf["section"] = pd.to_numeric(sdf["section"], errors="coerce")

        parent_comune = str(sdf["comune"].dropna().iloc[0]).upper()
        city_anchor = float(comune_anchor.get(parent_comune, sdf["forecast_yes_share"].mean()))
        prior_city_mean = float(sdf["forecast_yes_share"].mean())
        city_shift = city_anchor - prior_city_mean
        turnout_center = float(sdf["turnout_observed"].dropna().mean()) if sdf["turnout_observed"].notna().any() else 0.5

        tree, radius = haversine_neighbors(sdf["lat"].values, sdf["lon"].values, 2.5)
        data = tree.data
        estimates = []
        sources = []

        for idx, row in sdf.iterrows():
            prior = row["forecast_yes_share"]
            if bool(row["results_available"]) and np.isfinite(row["reported_yes_share"]):
                estimates.append(float(np.clip(row["reported_yes_share"], 0.03, 0.97)))
                sources.append("reported_section")
                continue

            pos = sdf.index.get_loc(idx)
            neigh_pos, neigh_dist = tree.query_radius(data[pos: pos + 1], r=radius, return_distance=True)
            neigh_pos = neigh_pos[0]
            neigh_dist = neigh_dist[0] * EARTH_RADIUS_KM
            mask = neigh_pos != pos
            neigh_pos = neigh_pos[mask]
            neigh_dist = neigh_dist[mask]

            neigh_df = sdf.iloc[neigh_pos]
            observed_mask = neigh_df["reported_yes_share"].notna().values
            neigh_df = neigh_df.loc[observed_mask]
            neigh_dist = neigh_dist[observed_mask]

            if len(neigh_df) > 0:
                weights = np.exp(-neigh_dist / 0.8)
                neigh_obs = weighted_mean(neigh_df["reported_yes_share"].values, weights)
                neigh_prior = weighted_mean(neigh_df["forecast_yes_share"].values, weights)
                if np.isfinite(neigh_obs) and np.isfinite(neigh_prior) and neigh_prior > 0:
                    ratio = prior / neigh_prior
                    local_component = np.clip(ratio * neigh_obs, 0.03, 0.97)
                else:
                    local_component = prior
                source = "neighbor_sections"
            else:
                local_component = prior
                source = "prior_only"

            turnout_adjust = 0.18 * ((row["turnout_observed"] if np.isfinite(row["turnout_observed"]) else turnout_center) - turnout_center)
            anchor_component = np.clip(prior + city_shift, 0.03, 0.97)
            estimate = np.clip(0.55 * local_component + 0.45 * anchor_component + turnout_adjust, 0.03, 0.97)
            estimates.append(float(estimate))
            sources.append(source)

        sdf["nowcast_yes_share"] = estimates
        sdf["nowcast_no_share"] = 1 - sdf["nowcast_yes_share"]
        sdf["nowcast_margin"] = sdf["nowcast_yes_share"] - sdf["nowcast_no_share"]
        sdf["nowcast_source"] = sources
        outputs.append(sdf)

    return pd.concat(outputs, ignore_index=True)


def export_geojson(section_nowcast: pd.DataFrame) -> None:
    geo_dir = NOWCAST_DIR / "geojson"
    geo_dir.mkdir(parents=True, exist_ok=True)

    for city_slug in ["roma", "milano"]:
        source_path = FORECAST_DIR / "geojson" / f"precincts_{city_slug}_forecast_pre_election.geojson"
        gdf = gpd.read_file(source_path)
        city_df = section_nowcast.loc[section_nowcast["city_slug"] == city_slug].copy()
        city_df["section"] = pd.to_numeric(city_df["section"], errors="coerce")
        gdf["section"] = pd.to_numeric(gdf["SEZIONE"].astype(str).str.extract(r"(\d+)")[0], errors="coerce")
        merged = gdf.merge(
            city_df[
                [
                    "section",
                    "nowcast_yes_share",
                    "nowcast_no_share",
                    "nowcast_margin",
                    "nowcast_source",
                    "results_available",
                    "reported_yes_share",
                ]
            ],
            on="section",
            how="left",
        )
        merged.to_file(geo_dir / f"precincts_{city_slug}_nowcast_simulated.geojson", driver="GeoJSON")


def main() -> None:
    NOWCAST_DIR.mkdir(parents=True, exist_ok=True)
    db_path = SIM_DIR / "fake_nowcast.sqlite"
    if not db_path.exists():
        raise FileNotFoundError(f"Missing fake DB: {db_path}")

    with sqlite3.connect(db_path) as conn:
        comuni = pd.read_sql_query("select * from comune_status", conn)
        sections = pd.read_sql_query("select * from section_status", conn)

    comune_nowcast = run_comune_nowcast(comuni)
    section_nowcast = run_section_nowcast(sections, comune_nowcast)
    export_geojson(section_nowcast)

    comune_nowcast.to_csv(NOWCAST_DIR / "comune_nowcast.csv", index=False)
    section_nowcast.to_csv(NOWCAST_DIR / "section_nowcast.csv", index=False)

    summary = pd.DataFrame(
        {
            "metric": [
                "national_yes_nowcast",
                "national_no_nowcast",
                "reporting_comuni",
                "reporting_sections",
            ],
            "value": [
                float(np.average(comune_nowcast["nowcast_yes_share"], weights=comune_nowcast["electors_total"])),
                float(np.average(comune_nowcast["nowcast_no_share"], weights=comune_nowcast["electors_total"])),
                int(comune_nowcast["results_available"].sum()),
                int(section_nowcast["results_available"].sum()),
            ],
        }
    )
    summary.to_csv(NOWCAST_DIR / "nowcast_summary.csv", index=False)

    print("Saved comune nowcast:", NOWCAST_DIR / "comune_nowcast.csv")
    print("Saved section nowcast:", NOWCAST_DIR / "section_nowcast.csv")
    print("Saved summary:", NOWCAST_DIR / "nowcast_summary.csv")


if __name__ == "__main__":
    main()
