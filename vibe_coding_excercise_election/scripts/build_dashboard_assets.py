from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import geopandas as gpd
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
PRE_DIR = ROOT / "data_processed" / "forecast_pre_election"
PRE_GEOJSON_DIR = PRE_DIR / "geojson"
NOWCAST_DIR = ROOT / "data_processed" / "nowcast_test"
NOWCAST_OUTPUT_DIR = NOWCAST_DIR / "outputs"
NOWCAST_GEOJSON_DIR = NOWCAST_DIR / "geojson"
DASHBOARD_DIR = ROOT / "data_processed" / "dashboard"
DASHBOARD_JS_DIR = DASHBOARD_DIR / "js"


def _clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def _load_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)


def _write_js_assignment(path: Path, expression: str, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    script = f"{expression} = {json.dumps(payload, ensure_ascii=False)};\n"
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(script)


def _normalize_section_key(series: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(series, errors="coerce")
    return numeric.round().astype("Int64")


def build_nowcast_italy_geojson() -> Path:
    comuni = gpd.read_file(PRE_GEOJSON_DIR / "italy_comuni_forecast_pre_election.geojson")
    comuni["comune"] = comuni["comune"].astype(str).str.upper()

    nowcast = pd.read_csv(NOWCAST_OUTPUT_DIR / "nowcast_comuni.csv")
    nowcast["comune"] = nowcast["comune"].astype(str).str.upper()

    nowcast_by_comune = (
        nowcast.groupby("comune", as_index=False)
        .agg(
            regione=("regione", "first"),
            provincia=("provincia", "first"),
            electors_total=("electors_total", "sum"),
            sections_total=("sections_total", "sum"),
            sections_reported=("sections_reported", "sum"),
            completion_rate=("completion_rate", "mean"),
            expected_turnout=("expected_turnout", "mean"),
            turnout_observed=("turnout_observed", "mean"),
            forecast_yes_share=("forecast_yes_share", "mean"),
            nowcast_yes_share=("nowcast_yes_share", "mean"),
            nowcast_no_share=("nowcast_no_share", "mean"),
            observed_yes_share_partial=("observed_yes_share_partial", "mean"),
        )
    )
    nowcast_by_comune["nowcast_margin"] = (
        nowcast_by_comune["nowcast_yes_share"] - nowcast_by_comune["nowcast_no_share"]
    )
    nowcast_by_comune["sections_reported_pct"] = (
        nowcast_by_comune["sections_reported"] / nowcast_by_comune["sections_total"].replace({0: pd.NA})
    )

    merged = comuni.drop(
        columns=[
            "forecast_yes_share",
            "forecast_no_share",
            "forecast_margin",
            "expected_turnout",
            "electors_total",
            "regione",
            "provincia",
        ],
        errors="ignore",
    ).merge(nowcast_by_comune, on="comune", how="left")

    out_path = NOWCAST_GEOJSON_DIR / "italy_comuni_nowcast.geojson"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    merged.to_file(out_path, driver="GeoJSON")
    return out_path


def build_nowcast_section_geojson(city_slug: str) -> Path:
    base = gpd.read_file(PRE_GEOJSON_DIR / f"precincts_{city_slug}_forecast_pre_election.geojson")
    base["section_key"] = _normalize_section_key(base["SEZIONE"])

    nowcast = pd.read_csv(NOWCAST_OUTPUT_DIR / f"nowcast_sections_{city_slug}.csv")
    nowcast["section_key"] = _normalize_section_key(nowcast["section"])
    nowcast["completion_rate"] = nowcast["result_available"].fillna(False).astype(float)

    merged = base.drop(
        columns=[
            "forecast_yes_share",
            "forecast_no_share",
            "forecast_margin",
            "forecast_source",
            "city_slug",
            "comune",
        ],
        errors="ignore",
    ).merge(
        nowcast[
            [
                "city_slug",
                "comune",
                "section_key",
                "forecast_yes_share",
                "turnout_expected",
                "turnout_observed",
                "observed_yes_share",
                "result_available",
                "completion_rate",
                "nowcast_yes_share",
                "nowcast_no_share",
            ]
        ],
        on="section_key",
        how="left",
    )
    merged["nowcast_margin"] = merged["nowcast_yes_share"] - merged["nowcast_no_share"]
    merged["sections_reported_pct"] = merged["completion_rate"]

    out_path = NOWCAST_GEOJSON_DIR / f"precincts_{city_slug}_nowcast.geojson"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    merged.to_file(out_path, driver="GeoJSON")
    return out_path


def build_dashboard_summary() -> dict:
    poll_adjusted_summary_path = PRE_DIR / "poll_adjusted_summary.json"
    if poll_adjusted_summary_path.exists():
        pre_summary = _load_json(poll_adjusted_summary_path)
        forecast_mode = "poll_adjusted"
    else:
        pre_summary = _load_json(PRE_DIR / "national_summary.json")
        forecast_mode = "base_model"
    nowcast_summary = _load_json(NOWCAST_OUTPUT_DIR / "nowcast_summary.json")
    nowcast_comuni = pd.read_csv(NOWCAST_OUTPUT_DIR / "nowcast_comuni.csv")

    valid_turnout = nowcast_comuni["turnout_observed"].notna()
    if valid_turnout.any():
        observed_turnout = (
            nowcast_comuni.loc[valid_turnout, "turnout_observed"]
            * nowcast_comuni.loc[valid_turnout, "electors_total"]
        ).sum() / nowcast_comuni.loc[valid_turnout, "electors_total"].sum()
    else:
        observed_turnout = None

    sections_total = float(nowcast_comuni["sections_total"].sum())
    sections_reported = float(nowcast_comuni["sections_reported"].sum())
    weighted_completion = sections_reported / sections_total if sections_total else 0.0

    forecast_yes = float(pre_summary["forecast_yes_share_national"])
    nowcast_yes = float(nowcast_summary["nowcast_yes_share_national"])
    expected_turnout = float(pre_summary["expected_turnout_national"])

    plausibility_gap = abs(nowcast_yes - forecast_yes)
    plausibility_score = _clamp(1 - plausibility_gap / 0.10, 0.0, 1.0)

    turnout_gap = abs((observed_turnout or expected_turnout) - expected_turnout)
    turnout_score = _clamp(1 - turnout_gap / 0.18, 0.0, 1.0)

    confidence_score = 100 * (
        0.60 * weighted_completion + 0.25 * plausibility_score + 0.15 * turnout_score
    )
    uncertainty_score = 100 - confidence_score

    if uncertainty_score < 30:
        uncertainty_label = "bassa"
    elif uncertainty_score < 55:
        uncertainty_label = "media"
    else:
        uncertainty_label = "alta"

    scenarios = []
    for turnout in (0.35, 0.45, 0.55):
        shift = 0.22 * (turnout - expected_turnout)
        yes_share = _clamp(forecast_yes + shift, 0.18, 0.82)
        scenarios.append(
            {
                "id": f"scenario-{int(turnout * 100)}",
                "turnout": turnout,
                "yes_share": yes_share,
                "no_share": 1 - yes_share,
            }
        )

    updated_at = datetime.now(ZoneInfo("Europe/Rome")).strftime("%d/%m/%Y %H:%M CET")

    summary = {
        "updated_at": updated_at,
        "forecast": {
            "yes_share": forecast_yes,
            "no_share": float(pre_summary["forecast_no_share_national"]),
            "expected_turnout": expected_turnout,
            "num_comuni": int(pre_summary["num_comuni"]),
            "mode": forecast_mode,
        },
        "nowcast": {
            "yes_share": nowcast_yes,
            "no_share": 1 - nowcast_yes,
            "mean_completion_rate": float(nowcast_summary["mean_completion_rate"]),
            "weighted_completion_rate": weighted_completion,
            "observed_turnout": observed_turnout,
            "num_comuni_observed_zero": int(nowcast_summary["num_comuni_observed_zero"]),
            "sections_total": int(sections_total),
            "sections_reported": int(sections_reported),
        },
        "uncertainty": {
            "score": uncertainty_score,
            "label": uncertainty_label,
            "confidence_score": confidence_score,
            "drivers": {
                "completion_score": weighted_completion,
                "plausibility_score": plausibility_score,
                "turnout_score": turnout_score,
                "plausibility_gap": plausibility_gap,
                "turnout_gap": turnout_gap,
            },
        },
        "turnout_scenarios": scenarios,
    }

    _write_json(DASHBOARD_DIR / "dashboard_summary.json", summary)
    return summary


def export_js_payloads(summary: dict) -> None:
    _write_js_assignment(
        DASHBOARD_JS_DIR / "dashboard_data.js",
        "window.__DASHBOARD_DATA__",
        summary,
    )

    nowcast_files = {
        "italia": NOWCAST_GEOJSON_DIR / "italy_comuni_nowcast.geojson",
        "roma": NOWCAST_GEOJSON_DIR / "precincts_roma_nowcast.geojson",
        "milano": NOWCAST_GEOJSON_DIR / "precincts_milano_nowcast.geojson",
    }

    payload = {}
    for key, path in nowcast_files.items():
        with open(path, "r", encoding="utf-8") as handle:
            payload[key] = json.load(handle)

    _write_js_assignment(
        DASHBOARD_JS_DIR / "nowcast_geojson.js",
        "window.__NOWCAST_GEOJSON__",
        payload,
    )


def main() -> None:
    build_nowcast_italy_geojson()
    build_nowcast_section_geojson("roma")
    build_nowcast_section_geojson("milano")
    summary = build_dashboard_summary()
    export_js_payloads(summary)
    print("Saved dashboard assets in", DASHBOARD_DIR)


if __name__ == "__main__":
    main()
