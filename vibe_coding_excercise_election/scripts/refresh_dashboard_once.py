from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run_step(args: list[str]) -> None:
    subprocess.run(args, cwd=ROOT, check=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=["baseline", "yes_surge"], default="baseline")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    python_exe = sys.executable
    fake_input_subdir = "fake_db" if args.scenario == "baseline" else "fake_db_yes_surge"
    output_subdir = "outputs" if args.scenario == "baseline" else "outputs_yes_surge"

    run_step([python_exe, "scripts/pre_election_forecast.py"])
    run_step([python_exe, "scripts/build_poll_adjusted_forecast.py"])
    run_step([python_exe, "scripts/build_forecast_dashboard_maps.py"])
    run_step([python_exe, "scripts/generate_fake_nowcast_db.py", "--scenario", args.scenario, "--output-subdir", fake_input_subdir])
    run_step([python_exe, "scripts/run_nowcast_model.py", "--input-subdir", fake_input_subdir, "--output-subdir", output_subdir])

    if args.scenario == "baseline":
        run_step([python_exe, "scripts/export_dashboard_js_data.py"])
        run_step([python_exe, "scripts/build_dashboard_assets.py"])


if __name__ == "__main__":
    main()
