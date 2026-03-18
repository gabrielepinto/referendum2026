from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
FORECAST_DIR = ROOT / "data_processed" / "forecast_pre_election"
GEOJSON_DIR = FORECAST_DIR / "geojson"


POLL_INPUTS = {
    "updated_at": "2026-03-18",
    "political_poll": {
        "source": "Ipsos - 28 febbraio 2026 / pubblicato 5 marzo 2026",
        "date": "2026-02-28",
        "parties": {
            "fdi": 0.280,
            "lega": 0.061,
            "forza_italia": 0.084,
            "noi_moderati": 0.010,
            "futuro_nazionale": 0.036,
            "pd": 0.207,
            "m5s": 0.134,
            "avs": 0.068,
            "azione": 0.028,
            "italia_viva": 0.024,
            "piu_europa": 0.018,
            "altri": 0.050,
        },
    },
    "referendum_polls": [
        {
            "source": "Ipsos Doxa",
            "published_at": "2026-03-05",
            "turnout": 0.42,
            "yes_share": 0.476,
            "no_share": 0.524,
            "weight": 0.45,
        },
        {
            "source": "Ipsos Doxa",
            "published_at": "2026-03-05",
            "turnout": 0.49,
            "yes_share": 0.502,
            "no_share": 0.498,
            "weight": 0.20,
        },
        {
            "source": "YouTrend/Agi Supermedia",
            "published_at": "2026-02-20",
            "turnout": 0.45,
            "yes_share": 0.529,
            "no_share": 0.471,
            "weight": 0.35,
        },
    ],
    "bloc_preferences": {
        "yes_share_by_bloc": {
            "right": 0.91,
            "left": 0.15,
            "m5s": 0.24,
            "center": 0.34,
            "other": 0.50,
        },
        "turnout_by_bloc": {
            "right": 0.50,
            "left": 0.58,
            "m5s": 0.57,
            "center": 0.48,
            "other": 0.42,
        },
    },
}


def clamp(series: pd.Series, lower: float, upper: float) -> pd.Series:
    return series.clip(lower=lower, upper=upper)


def weighted_average(items: list[dict], value_key: str) -> float:
    total_weight = sum(item["weight"] for item in items)
    return sum(item[value_key] * item["weight"] for item in items) / total_weight


def build_poll_adjusted_forecast() -> None:
    base = pd.read_csv(FORECAST_DIR / "national_comune_forecast.csv")

    right_recent = 0.6 * base["right_share_2024"].fillna(0) + 0.4 * base["right_share_2022"].fillna(base["right_share_2024"]).fillna(0)
    left_recent = 0.6 * base["left_share_2024"].fillna(0) + 0.4 * base["left_share_2022"].fillna(base["left_share_2024"]).fillna(0)
    m5s_recent = 0.6 * base["m5s_share_2024"].fillna(0) + 0.4 * base["m5s_share_2022"].fillna(base["m5s_share_2024"]).fillna(0)
    center_recent = 0.6 * base["center_share_2024"].fillna(0) + 0.4 * base["center_share_2022"].fillna(base["center_share_2024"]).fillna(0)
    residual_recent = (1 - right_recent - left_recent - m5s_recent - center_recent).clip(lower=0)

    bloc_prefs = POLL_INPUTS["bloc_preferences"]["yes_share_by_bloc"]
    bloc_turnout = POLL_INPUTS["bloc_preferences"]["turnout_by_bloc"]

    local_poll_yes = (
        right_recent * bloc_prefs["right"] * bloc_turnout["right"]
        + left_recent * bloc_prefs["left"] * bloc_turnout["left"]
        + m5s_recent * bloc_prefs["m5s"] * bloc_turnout["m5s"]
        + center_recent * bloc_prefs["center"] * bloc_turnout["center"]
        + residual_recent * bloc_prefs["other"] * bloc_turnout["other"]
    ) / (
        right_recent * bloc_turnout["right"]
        + left_recent * bloc_turnout["left"]
        + m5s_recent * bloc_turnout["m5s"]
        + center_recent * bloc_turnout["center"]
        + residual_recent * bloc_turnout["other"]
    ).replace({0: pd.NA})

    poll_yes_target = weighted_average(POLL_INPUTS["referendum_polls"], "yes_share")
    poll_turnout_target = weighted_average(POLL_INPUTS["referendum_polls"], "turnout")

    base_expected_votes = base["electors_total"] * base["expected_turnout"]
    base_yes_target = float((base["forecast_yes_share"] * base_expected_votes).sum() / base_expected_votes.sum())

    local_poll_yes = local_poll_yes.fillna(poll_yes_target)
    local_poll_yes = local_poll_yes - local_poll_yes.mean() + poll_yes_target

    adjusted_yes = 0.65 * base["forecast_yes_share"] + 0.35 * local_poll_yes
    adjusted_yes = adjusted_yes + 0.45 * (poll_yes_target - base_yes_target)
    adjusted_yes = clamp(adjusted_yes, 0.18, 0.82)

    adjusted_turnout = 0.40 * base["expected_turnout"] + 0.60 * poll_turnout_target
    adjusted_turnout = clamp(adjusted_turnout, 0.20, 0.80)

    out = base.copy()
    out["forecast_yes_share_poll_adjusted"] = adjusted_yes
    out["forecast_no_share_poll_adjusted"] = 1 - adjusted_yes
    out["forecast_margin_poll_adjusted"] = adjusted_yes - (1 - adjusted_yes)
    out["expected_turnout_poll_adjusted"] = adjusted_turnout
    out["poll_local_yes_proxy"] = local_poll_yes

    expected_valid_votes = out["electors_total"] * out["expected_turnout_poll_adjusted"]
    adjusted_summary = {
        "updated_at": POLL_INPUTS["updated_at"],
        "poll_yes_target": poll_yes_target,
        "poll_turnout_target": poll_turnout_target,
        "base_yes_target": base_yes_target,
        "forecast_yes_share_national": float((out["forecast_yes_share_poll_adjusted"] * expected_valid_votes).sum() / expected_valid_votes.sum()),
        "forecast_no_share_national": float((out["forecast_no_share_poll_adjusted"] * expected_valid_votes).sum() / expected_valid_votes.sum()),
        "expected_turnout_national": float(expected_valid_votes.sum() / out["electors_total"].sum()),
        "num_comuni": int(len(out)),
        "method": "Base model + poll blend using latest party polls, referendum polls and bloc-level turnout/position assumptions.",
    }

    out.to_csv(FORECAST_DIR / "national_comune_forecast_poll_adjusted.csv", index=False)

    with open(FORECAST_DIR / "poll_inputs_latest.json", "w", encoding="utf-8") as handle:
        json.dump(POLL_INPUTS, handle, ensure_ascii=False, indent=2)

    with open(FORECAST_DIR / "poll_adjusted_summary.json", "w", encoding="utf-8") as handle:
        json.dump(adjusted_summary, handle, ensure_ascii=False, indent=2)

    base_geo = gpd.read_file(GEOJSON_DIR / "italy_comuni_forecast_pre_election.geojson")
    merged_geo = base_geo.drop(
        columns=[
            "forecast_yes_share",
            "forecast_no_share",
            "forecast_margin",
            "expected_turnout",
        ],
        errors="ignore",
    ).merge(
        out[
            [
                "comune",
                "forecast_yes_share_poll_adjusted",
                "forecast_no_share_poll_adjusted",
                "forecast_margin_poll_adjusted",
                "expected_turnout_poll_adjusted",
            ]
        ],
        on="comune",
        how="left",
    )
    merged_geo = merged_geo.rename(
        columns={
            "forecast_yes_share_poll_adjusted": "forecast_yes_share",
            "forecast_no_share_poll_adjusted": "forecast_no_share",
            "forecast_margin_poll_adjusted": "forecast_margin",
            "expected_turnout_poll_adjusted": "expected_turnout",
        }
    )
    merged_geo.to_file(GEOJSON_DIR / "italy_comuni_forecast_pre_election_poll_adjusted.geojson", driver="GeoJSON")


if __name__ == "__main__":
    build_poll_adjusted_forecast()
