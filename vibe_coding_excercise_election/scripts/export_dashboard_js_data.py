from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GEOJSON_DIR = ROOT / "data_processed" / "forecast_pre_election" / "geojson"
OUTPUT_DIR = ROOT / "data_processed" / "forecast_pre_election" / "js"

FILES = {
    "italia": GEOJSON_DIR / "italy_comuni_forecast_pre_election_poll_adjusted.geojson",
    "roma": GEOJSON_DIR / "precincts_roma_forecast_pre_election.geojson",
    "milano": GEOJSON_DIR / "precincts_milano_forecast_pre_election.geojson",
}


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    for key, path in FILES.items():
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)

        script = (
            "window.__FORECAST_GEOJSON__ = window.__FORECAST_GEOJSON__ || {};\n"
            f"window.__FORECAST_GEOJSON__.{key} = "
            + json.dumps(payload, ensure_ascii=False)
            + ";\n"
        )

        out_path = OUTPUT_DIR / f"{key}.js"
        with open(out_path, "w", encoding="utf-8") as handle:
            handle.write(script)

        print("Saved", out_path)


if __name__ == "__main__":
    main()
