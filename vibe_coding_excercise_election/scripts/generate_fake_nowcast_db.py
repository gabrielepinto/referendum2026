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


def clip_series(values: pd.Series, low: float, high: float) -> pd.Series:
    return values.clip(lower=low, upper=high)


def get_fake_dir(output_subdir: str) -> Path:
    return NOWCAST_DIR / output_subdir


def apply_yes_surge_to_comuni(comuni: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    comuni = comuni.copy()
    surge_mask = (
        (comuni["completion_rate"] >= 0.45)
        & (
            (comuni["turnout_observed"] - comuni["expected_turnout"] > 0.025)
            | (comuni["forecast_yes_share"] > 0.50)
        )
    )

    boosted = comuni["final_yes_share_truth"] + 0.10 + rng.normal(0.03, 0.015, len(comuni))
    comuni.loc[surge_mask, "final_yes_share_truth"] = clip_series(
        boosted.loc[surge_mask],
        0.08,
        0.96,
    )
    comuni["final_no_share_truth"] = 1.0 - comuni["final_yes_share_truth"]

    partial_boost = 0.06 + 0.12 * comuni["completion_rate"]
    comuni.loc[surge_mask, "observed_yes_share_partial"] = clip_series(
        comuni.loc[surge_mask, "final_yes_share_truth"] + partial_boost.loc[surge_mask] + rng.normal(0, 0.01, surge_mask.sum()),
        0.05,
        0.98,
    )
    return comuni


def apply_yes_surge_to_sections(sections: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    sections = sections.copy()
    completion_numeric = sections["completion_flag"].astype(float)
    urban_yes_mask = (
        (sections["forecast_yes_share"] >= 0.48)
        | (sections["turnout_observed"] - sections["turnout_expected"] > 0.03)
    )
    sections.loc[urban_yes_mask, "completion_flag"] = rng.binomial(1, 0.82, urban_yes_mask.sum())
    completion_numeric = sections["completion_flag"].astype(float)

    sections["final_yes_share_truth"] = clip_series(
        sections["final_yes_share_truth"] + 0.11 + 0.04 * completion_numeric + rng.normal(0.01, 0.015, len(sections)),
        0.04,
        0.98,
    )
    sections["observed_yes_share"] = sections["final_yes_share_truth"]
    sections.loc[sections["completion_flag"] == 0, "observed_yes_share"] = np.nan
    sections["result_available"] = sections["completion_flag"].astype(bool)
    return sections


def build_fake_db(scenario: str, output_subdir: str, seed: int) -> Path:
    rng = np.random.default_rng(seed)
    fake_dir = get_fake_dir(output_subdir)
    fake_dir.mkdir(parents=True, exist_ok=True)

    comuni = pd.read_csv(FORECAST_DIR / "national_comune_forecast.csv")
    comuni["sections_total"] = np.maximum(1, np.round(comuni["electors_total"].fillna(0) / 820)).astype(int)
    comuni["sections_reported"] = rng.binomial(comuni["sections_total"], 0.42)
    comuni["completion_rate"] = comuni["sections_reported"] / comuni["sections_total"]
    comuni["turnout_observed"] = clip_series(
        comuni["expected_turnout"] + rng.normal(0, 0.018, len(comuni)),
        0.12,
        0.9,
    )

    comuni["final_yes_share_truth"] = clip_series(
        comuni["forecast_yes_share"] + rng.normal(0, 0.03, len(comuni)),
        0.05,
        0.95,
    )
    comuni["final_no_share_truth"] = 1.0 - comuni["final_yes_share_truth"]

    partial_noise = rng.normal(0, 0.05 * (1 - comuni["completion_rate"]), len(comuni))
    comuni["observed_yes_share_partial"] = comuni["final_yes_share_truth"] + partial_noise
    comuni["observed_yes_share_partial"] = clip_series(comuni["observed_yes_share_partial"], 0.02, 0.98)
    comuni.loc[comuni["sections_reported"] == 0, "observed_yes_share_partial"] = np.nan

    comuni["observed_valid_votes_partial"] = (
        comuni["electors_total"] * comuni["turnout_observed"] * comuni["completion_rate"]
    ).round()
    comuni["observed_yes_votes_partial"] = (
        comuni["observed_valid_votes_partial"] * comuni["observed_yes_share_partial"]
    ).round()
    comuni["observed_no_votes_partial"] = comuni["observed_valid_votes_partial"] - comuni["observed_yes_votes_partial"]

    null_idx = comuni.sample(frac=0.18, random_state=42).index
    comuni.loc[null_idx, ["observed_yes_share_partial", "observed_valid_votes_partial", "observed_yes_votes_partial", "observed_no_votes_partial"]] = np.nan
    comuni.loc[null_idx, "sections_reported"] = 0
    comuni.loc[null_idx, "completion_rate"] = 0.0

    section_frames: list[pd.DataFrame] = []
    for city_slug in ["roma", "milano"]:
        gdf = gpd.read_file(FORECAST_DIR / "geojson" / f"precincts_{city_slug}_forecast_pre_election.geojson")
        frame = pd.DataFrame(gdf.drop(columns="geometry"))
        frame["city_slug"] = city_slug
        frame["completion_flag"] = rng.binomial(1, 0.46 if city_slug == "roma" else 0.51, len(frame))
        frame["turnout_expected"] = 0.62 if city_slug == "roma" else 0.58
        frame["turnout_observed"] = clip_series(
            pd.Series(frame["turnout_expected"]) + rng.normal(0, 0.035, len(frame)),
            0.05,
            0.95,
        )
        frame["final_yes_share_truth"] = clip_series(
            frame["forecast_yes_share"] + rng.normal(0, 0.045, len(frame)),
            0.03,
            0.97,
        )
        frame["observed_yes_share"] = frame["final_yes_share_truth"]
        frame.loc[frame["completion_flag"] == 0, "observed_yes_share"] = np.nan
        frame["result_available"] = frame["completion_flag"].astype(bool)
        frame = frame.rename(columns={"SEZIONE": "section_label"})
        section_frames.append(frame)

    sections = pd.concat(section_frames, ignore_index=True)

    if scenario == "yes_surge":
        comuni = apply_yes_surge_to_comuni(comuni, rng)
        sections = apply_yes_surge_to_sections(sections, rng)

    comuni["observed_valid_votes_partial"] = (
        comuni["electors_total"] * comuni["turnout_observed"] * comuni["completion_rate"]
    ).round()
    comuni["observed_yes_votes_partial"] = (
        comuni["observed_valid_votes_partial"] * comuni["observed_yes_share_partial"]
    ).round()
    comuni["observed_no_votes_partial"] = comuni["observed_valid_votes_partial"] - comuni["observed_yes_votes_partial"]

    comuni_out = comuni[
        [
            "regione",
            "provincia",
            "comune",
            "electors_total",
            "sections_total",
            "sections_reported",
            "completion_rate",
            "expected_turnout",
            "turnout_observed",
            "forecast_yes_share",
            "final_yes_share_truth",
            "observed_yes_share_partial",
            "observed_valid_votes_partial",
            "observed_yes_votes_partial",
            "observed_no_votes_partial",
        ]
    ].copy()
    comuni_out.to_csv(fake_dir / "fake_nowcast_comuni.csv", index=False)

    sections_out = sections[
        [
            "city_slug",
            "comune",
            "section",
            "section_label",
            "forecast_yes_share",
            "turnout_expected",
            "turnout_observed",
            "final_yes_share_truth",
            "observed_yes_share",
            "result_available",
        ]
    ].copy()
    sections_out.to_csv(fake_dir / "fake_nowcast_sections.csv", index=False)

    yes_truth = float(
        np.nansum(comuni_out["electors_total"] * comuni_out["turnout_observed"] * comuni_out["final_yes_share_truth"])
        / np.nansum(comuni_out["electors_total"] * comuni_out["turnout_observed"])
    )

    summary = {
        "scenario": scenario,
        "seed": seed,
        "num_comuni": int(len(comuni_out)),
        "num_comuni_without_results": int((comuni_out["sections_reported"] == 0).sum()),
        "num_sections": int(len(sections_out)),
        "num_sections_without_results": int((~sections_out["result_available"]).sum()),
        "simulated_final_yes_share_national": yes_truth,
    }
    with open(fake_dir / "fake_nowcast_summary.json", "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2)

    print("Saved fake comune db:", fake_dir / "fake_nowcast_comuni.csv")
    print("Saved fake section db:", fake_dir / "fake_nowcast_sections.csv")
    print("Saved summary:", fake_dir / "fake_nowcast_summary.json")
    return fake_dir


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=["baseline", "yes_surge"], default="baseline")
    parser.add_argument("--output-subdir", default="fake_db")
    parser.add_argument("--seed", type=int, default=20260318)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    build_fake_db(args.scenario, args.output_subdir, args.seed)


if __name__ == "__main__":
    main()
