from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "dati"
PROCESSED_DIR = ROOT / "data_processed"
RAW_SECTION_DIR = PROCESSED_DIR / "sezione_raw" / "risultati_elettorali"
OUTPUT_DIR = PROCESSED_DIR / "forecast_pre_election"
FIGURES_DIR = OUTPUT_DIR / "figures"
GEOJSON_DIR = OUTPUT_DIR / "geojson"


CITY_TO_COMUNE = {
    "bologna": "BOLOGNA",
    "firenze": "FIRENZE",
    "genova": "GENOVA",
    "milano": "MILANO",
    "napoli": "NAPOLI",
    "palermo": "PALERMO",
    "reggiocalabria": "REGGIO DI CALABRIA",
    "rimini": "RIMINI",
    "roma": "ROMA",
    "taranto": "TARANTO",
    "torino": "TORINO",
}

SECTION_CAMERA_FILES = [
    "camera_liste_2022.csv",
    "camera_2022.csv",
    "pol2022_liste.csv",
]

REFERENDUM_TRAINING_FILES = {
    "milano": [
        "referendum_acqua_privatizzazione_2011.csv",
        "referendum_acqua_tariffe_2011.csv",
        "referendum_expo_2011.csv",
        "referendum_impedimento_2011.csv",
        "referendum_navigli_2011.csv",
        "referendum_nucleare_2011.csv",
        "referendum_risparimo_energetico_2011.csv",
        "referendum_traffico_2011.csv",
        "referendum_verde_2011.csv",
        "referendum_costituzione_2016.csv",
        "referendum_trivelle_2016.csv",
    ],
    "firenze": [
        "referendum_2016.csv",
    ],
    "genova": [
        "referendum_referendum_2016.csv",
    ],
}


@dataclass
class SectionFeatureBundle:
    city_slug: str
    comune: str
    features: pd.DataFrame
    source_quality: float


@dataclass
class IdentityCalibrator:
    lower: float = 0.12
    upper: float = 0.88

    def predict(self, values: Iterable[float]) -> np.ndarray:
        array = np.asarray(values, dtype=float)
        return np.clip(array, self.lower, self.upper)


def ensure_output_dirs() -> None:
    for path in [OUTPUT_DIR, FIGURES_DIR, GEOJSON_DIR]:
        path.mkdir(parents=True, exist_ok=True)


def normalize_text(value: str) -> str:
    value = str(value).strip().lower()
    value = value.replace("'", " ")
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def find_first_column(columns: Iterable[str], keywords: Iterable[str]) -> str | None:
    normalized = {column: normalize_text(column) for column in columns}
    for keyword in keywords:
        key = normalize_text(keyword)
        for column, norm in normalized.items():
            if key == norm or key in norm:
                return column
    return None


def normalize_turnout(series: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(series, errors="coerce")
    numeric = numeric.replace([np.inf, -np.inf], np.nan)
    if numeric.dropna().empty:
        return numeric
    if numeric.dropna().median() > 1.5:
        return numeric / 100.0
    return numeric


def extract_section_id(series: pd.Series) -> pd.Series:
    text = series.astype(str).str.extract(r"(\d+)")[0]
    return pd.to_numeric(text, errors="coerce").astype("Int64")


def logistic(x: pd.Series | np.ndarray | float) -> pd.Series | np.ndarray | float:
    return 1.0 / (1.0 + np.exp(-x))


def zscore(series: pd.Series) -> pd.Series:
    std = series.std(ddof=0)
    if std == 0 or np.isnan(std):
        return pd.Series(np.zeros(len(series)), index=series.index)
    return (series - series.mean()) / std


def read_national_section_turnout() -> pd.DataFrame:
    zip_path = DATA_DIR / "dati_per_comune" / "europee-20240609.zip"
    with zipfile.ZipFile(zip_path) as archive:
        with archive.open("Europee_Votanti_ITALIA_LivSez.csv") as handle:
            df = pd.read_csv(handle, sep=";")

    df["comune"] = df["COMUNE"].astype(str).str.upper()
    df["section"] = pd.to_numeric(df["SEZIONE"], errors="coerce").astype("Int64")
    df["electors_total"] = pd.to_numeric(df["ELETTORI"], errors="coerce")
    df["electors_male"] = pd.to_numeric(df["ELETTORI_UOMINI"], errors="coerce")
    df["electors_female"] = pd.to_numeric(df["ELETTORI_DONNE"], errors="coerce")
    df["turnout_2024"] = (
        pd.to_numeric(df["VOTANTI_QUARTA"], errors="coerce") / df["electors_total"]
    )
    df["female_share"] = df["electors_female"] / df["electors_total"]
    return df[["comune", "section", "electors_total", "female_share", "turnout_2024"]]


def party_group_from_column(column: str) -> str | None:
    key = normalize_text(column)

    right_tokens = [
        "fratelli d italia",
        "fdi",
        "lega",
        "forza italia",
        "noi moderati",
    ]
    left_tokens = [
        "partito democratico",
        "alleanza verdi e sinistra",
        "si verdi",
        "sinistra italiana verdi",
    ]
    m5s_tokens = ["movimento 5 stelle", "m5s"]
    center_tokens = [
        "azione",
        "italia viva",
        "piu europa",
        "europa",
        "impegno civico",
        "mastella",
    ]

    if any(token in key for token in right_tokens):
        return "right"
    if any(token in key for token in left_tokens):
        return "left"
    if any(token in key for token in m5s_tokens):
        return "m5s"
    if any(token in key for token in center_tokens):
        return "center"
    return None


def build_bloc_features(df: pd.DataFrame) -> pd.DataFrame:
    columns = list(df.columns)
    section_col = find_first_column(columns, ["SEZIONE"])
    turnout_col = find_first_column(columns, ["AFFLUENZA"])
    total_col = find_first_column(columns, ["TOTALE"])

    out = pd.DataFrame(index=df.index)
    out["section"] = extract_section_id(df[section_col]) if section_col else pd.Series(pd.NA, index=df.index)
    out["turnout"] = normalize_turnout(df[turnout_col]) if turnout_col else np.nan
    out["total_votes"] = pd.to_numeric(df[total_col], errors="coerce") if total_col else np.nan

    group_values = {"right": 0.0, "left": 0.0, "m5s": 0.0, "center": 0.0}
    for column in columns:
        group = party_group_from_column(column)
        if group is None:
            continue
        group_values[group] = group_values[group] + pd.to_numeric(df[column], errors="coerce").fillna(0.0)

    for group, values in group_values.items():
        out[f"{group}_votes"] = values

    denominator = out["total_votes"].replace({0: np.nan})
    for group in ["right", "left", "m5s", "center"]:
        out[f"{group}_share"] = out[f"{group}_votes"] / denominator

    return out


def locate_first_existing_file(city_slug: str, candidates: Iterable[str]) -> Path | None:
    city_dir = RAW_SECTION_DIR / city_slug
    for candidate in candidates:
        path = city_dir / candidate
        if path.exists():
            return path
    return None


def load_section_current_features(city_slug: str, national_section_turnout: pd.DataFrame) -> SectionFeatureBundle | None:
    comune = CITY_TO_COMUNE[city_slug]
    europee_path = locate_first_existing_file(city_slug, ["europee_2024.csv"])
    camera_path = locate_first_existing_file(city_slug, SECTION_CAMERA_FILES)

    if europee_path is None:
        return None

    europee_df = pd.read_csv(europee_path)
    europee_features = build_bloc_features(europee_df)
    europee_features = europee_features.rename(
        columns={
            "turnout": "turnout_2024_local",
            "total_votes": "total_votes_2024",
            "right_share": "right_share_2024",
            "left_share": "left_share_2024",
            "m5s_share": "m5s_share_2024",
            "center_share": "center_share_2024",
        }
    )
    keep_cols_2024 = [
        "section",
        "turnout_2024_local",
        "total_votes_2024",
        "right_share_2024",
        "left_share_2024",
        "m5s_share_2024",
        "center_share_2024",
    ]
    base = europee_features[keep_cols_2024].copy()

    source_quality = 0.65
    if camera_path is not None:
        camera_df = pd.read_csv(camera_path)
        camera_features = build_bloc_features(camera_df)
        camera_features = camera_features.rename(
            columns={
                "turnout": "turnout_2022",
                "total_votes": "total_votes_2022",
                "right_share": "right_share_2022",
                "left_share": "left_share_2022",
                "m5s_share": "m5s_share_2022",
                "center_share": "center_share_2022",
            }
        )
        keep_cols_2022 = [
            "section",
            "turnout_2022",
            "total_votes_2022",
            "right_share_2022",
            "left_share_2022",
            "m5s_share_2022",
            "center_share_2022",
        ]
        base = base.merge(camera_features[keep_cols_2022], on="section", how="outer")
        source_quality = 0.8

    turnout_lookup = national_section_turnout[national_section_turnout["comune"] == comune].copy()
    merged = base.merge(turnout_lookup, on="section", how="left")
    merged["comune"] = comune
    merged["city_slug"] = city_slug
    merged["turnout_2024"] = merged["turnout_2024"].fillna(merged["turnout_2024_local"])
    merged["size_proxy"] = merged["electors_total"].fillna(merged["total_votes_2024"])

    for column in [
        "right_share_2022",
        "left_share_2022",
        "m5s_share_2022",
        "center_share_2022",
        "turnout_2022",
        "total_votes_2022",
    ]:
        if column not in merged:
            merged[column] = np.nan

    return SectionFeatureBundle(city_slug=city_slug, comune=comune, features=merged, source_quality=source_quality)


def parse_referendum_target(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    normalized = {column: normalize_text(column) for column in df.columns}

    section_col = None
    si_col = None
    no_col = None
    turnout_col = None

    for column, key in normalized.items():
        if section_col is None and "sezione" in key:
            section_col = column
        if si_col is None and ("si validi" == key or key == "si"):
            si_col = column
        if no_col is None and ("no validi" == key or key == "no"):
            no_col = column
        if turnout_col is None and "affluenza" in key:
            turnout_col = column

    if not section_col or not si_col or not no_col:
        raise ValueError(f"Cannot parse referendum file {path}")

    out = pd.DataFrame()
    out["section"] = extract_section_id(df[section_col])
    out["si_votes"] = pd.to_numeric(df[si_col], errors="coerce")
    out["no_votes"] = pd.to_numeric(df[no_col], errors="coerce")
    out["valid_votes"] = out["si_votes"] + out["no_votes"]
    out["yes_share"] = out["si_votes"] / out["valid_votes"].replace({0: np.nan})
    out["aligned_yes_proxy"] = 1.0 - out["yes_share"]
    out["turnout_ref"] = normalize_turnout(df[turnout_col]) if turnout_col else np.nan
    out["referendum_file"] = path.name
    return out.dropna(subset=["section", "aligned_yes_proxy"])


def build_training_dataset(section_bundles: dict[str, SectionFeatureBundle]) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    for city_slug, filenames in REFERENDUM_TRAINING_FILES.items():
        if city_slug not in section_bundles:
            continue
        current = section_bundles[city_slug].features.copy()
        for filename in filenames:
            path = RAW_SECTION_DIR / city_slug / filename
            if not path.exists():
                continue
            target = parse_referendum_target(path)
            merged = current.merge(target, on="section", how="inner")
            merged["training_city"] = city_slug
            merged["training_weight"] = merged["turnout_ref"].fillna(0.5).clip(lower=0.1)
            frames.append(merged)
    if not frames:
        raise RuntimeError("No training data available for referendum calibration.")
    return pd.concat(frames, ignore_index=True)


def compute_prior(df: pd.DataFrame) -> pd.Series:
    turnout_recent = (
        0.65 * df["turnout_2024"].fillna(df["turnout_2022"]).fillna(0.55)
        + 0.35 * df["turnout_2022"].fillna(df["turnout_2024"]).fillna(0.55)
    )
    female_share = df["female_share"].fillna(0.52)
    size_proxy = df["size_proxy"].fillna(df.get("electors_total", pd.Series(np.nan, index=df.index))).fillna(
        df.get("electors_total_2024", pd.Series(np.nan, index=df.index))
    )
    size_proxy = size_proxy.fillna(size_proxy.median() if not size_proxy.dropna().empty else 1000)

    right_recent = 0.6 * df["right_share_2024"].fillna(0) + 0.4 * df["right_share_2022"].fillna(df["right_share_2024"]).fillna(0)
    left_recent = 0.6 * df["left_share_2024"].fillna(0) + 0.4 * df["left_share_2022"].fillna(df["left_share_2024"]).fillna(0)
    m5s_recent = 0.6 * df["m5s_share_2024"].fillna(0) + 0.4 * df["m5s_share_2022"].fillna(df["m5s_share_2024"]).fillna(0)
    center_recent = 0.6 * df["center_share_2024"].fillna(0) + 0.4 * df["center_share_2022"].fillna(df["center_share_2024"]).fillna(0)

    ideology_gap = right_recent - left_recent - m5s_recent + 0.25 * center_recent
    turnout_component = 0.75 * (turnout_recent - 0.55)
    female_component = 0.10 * zscore(female_share)
    size_component = -0.06 * zscore(np.log1p(size_proxy))

    logit = 0.05 + 1.8 * ideology_gap + turnout_component + female_component + size_component
    return pd.Series(logistic(logit), index=df.index)


def build_national_comune_features() -> pd.DataFrame:
    euro = pd.read_csv(PROCESSED_DIR / "comune" / "europee_2024_comune_normalized.csv")
    cam = pd.read_csv(PROCESSED_DIR / "comune" / "camera_2022_comune_normalized.csv")

    euro["group"] = euro["list_name"].map(party_group_from_column)
    cam["group"] = cam["list_name"].map(party_group_from_column)

    cam = (
        cam.sort_values(["comune", "list_name"])
        .drop_duplicates(subset=["comune", "list_name"], keep="first")
        .copy()
    )

    euro["votes"] = pd.to_numeric(euro["votes"], errors="coerce")
    cam["votes_list"] = pd.to_numeric(cam["votes_list"], errors="coerce")
    for column in ["electors_total", "electors_male", "electors_female", "turnout_total"]:
        euro[column] = pd.to_numeric(euro[column], errors="coerce")
    for column in ["electors_total", "electors_male", "turnout_total"]:
        cam[column] = pd.to_numeric(cam[column], errors="coerce")

    euro_pivot = (
        euro.pivot_table(
            index=["regione", "provincia", "comune"],
            columns="group",
            values="votes",
            aggfunc="sum",
            fill_value=0.0,
        )
        .rename(columns=lambda x: f"{x}_votes_2024")
        .reset_index()
    )
    cam_pivot = (
        cam.pivot_table(
            index=["circoscrizione", "comune"],
            columns="group",
            values="votes_list",
            aggfunc="sum",
            fill_value=0.0,
        )
        .rename(columns=lambda x: f"{x}_votes_2022")
        .reset_index()
    )

    euro_meta = euro.groupby(["regione", "provincia", "comune"], as_index=False).agg(
        electors_total=("electors_total", "first"),
        electors_male=("electors_male", "first"),
        electors_female=("electors_female", "first"),
        turnout_total=("turnout_total", "first"),
    )
    cam_meta = cam.groupby("comune", as_index=False).agg(
        electors_total_2022=("electors_total", "first"),
        electors_male_2022=("electors_male", "first"),
        turnout_total_2022=("turnout_total", "first"),
    )

    comune = euro_meta.merge(euro_pivot, on=["regione", "provincia", "comune"], how="left")
    comune = comune.merge(cam_pivot.drop(columns=["circoscrizione"]), on="comune", how="left")
    comune = comune.merge(cam_meta, on="comune", how="left")

    for group in ["right", "left", "m5s", "center"]:
        comune[f"{group}_votes_2024"] = comune.get(f"{group}_votes_2024", 0.0).fillna(0.0)
        comune[f"{group}_votes_2022"] = comune.get(f"{group}_votes_2022", 0.0).fillna(0.0)
        comune[f"{group}_share_2024"] = comune[f"{group}_votes_2024"] / comune["turnout_total"].replace({0: np.nan})
        comune[f"{group}_share_2022"] = comune[f"{group}_votes_2022"] / comune["turnout_total_2022"].replace({0: np.nan})

    comune["turnout_2024"] = comune["turnout_total"] / comune["electors_total"]
    comune["turnout_2022"] = comune["turnout_total_2022"] / comune["electors_total_2022"]
    comune["female_share"] = comune["electors_female"] / comune["electors_total"]
    comune["size_proxy"] = comune["electors_total"]
    comune["comune"] = comune["comune"].astype(str).str.upper()
    return comune


def fit_calibrator(training_df: pd.DataFrame) -> IdentityCalibrator:
    _ = training_df
    return IdentityCalibrator()


def forecast_national_comune(calibrator: IdentityCalibrator) -> tuple[pd.DataFrame, dict[str, float]]:
    comune = build_national_comune_features()
    comune["prior_yes"] = compute_prior(comune)
    comune["forecast_yes_share"] = calibrator.predict(comune["prior_yes"])
    comune["forecast_no_share"] = 1.0 - comune["forecast_yes_share"]
    comune["expected_turnout"] = (
        0.65 * comune["turnout_2024"].fillna(comune["turnout_2022"]).fillna(0.55)
        + 0.35 * comune["turnout_2022"].fillna(comune["turnout_2024"]).fillna(0.55)
    )
    comune["expected_valid_votes"] = comune["electors_total"] * comune["expected_turnout"]
    comune["forecast_yes_votes"] = comune["expected_valid_votes"] * comune["forecast_yes_share"]
    comune["forecast_no_votes"] = comune["expected_valid_votes"] * comune["forecast_no_share"]
    comune["forecast_margin"] = comune["forecast_yes_share"] - comune["forecast_no_share"]

    summary = {
        "forecast_yes_share_national": float(comune["forecast_yes_votes"].sum() / comune["expected_valid_votes"].sum()),
        "forecast_no_share_national": float(comune["forecast_no_votes"].sum() / comune["expected_valid_votes"].sum()),
        "expected_turnout_national": float((comune["electors_total"] * comune["expected_turnout"]).sum() / comune["electors_total"].sum()),
        "num_comuni": int(len(comune)),
    }
    return comune, summary


def forecast_sections(
    section_bundles: dict[str, SectionFeatureBundle],
    comune_forecast: pd.DataFrame,
    calibrator: IdentityCalibrator,
) -> pd.DataFrame:
    parent_lookup = comune_forecast.set_index("comune")["forecast_yes_share"].to_dict()
    rows: list[pd.DataFrame] = []

    for city_slug, comune_name in CITY_TO_COMUNE.items():
        geojson_path = DATA_DIR / "dati_per_sezione" / "geoframes" / f"precincts_{city_slug}_bulding.geojson"
        if not geojson_path.exists():
            continue

        gdf = gpd.read_file(geojson_path)
        gdf["section"] = extract_section_id(gdf["SEZIONE"])
        comune_prior = parent_lookup.get(comune_name, np.nan)

        if city_slug in section_bundles:
            features = section_bundles[city_slug].features.copy()
            features["prior_yes"] = compute_prior(features)
            features["section_forecast_raw"] = calibrator.predict(features["prior_yes"])
            blend_weight = section_bundles[city_slug].source_quality
            features["forecast_yes_share"] = blend_weight * features["section_forecast_raw"] + (1 - blend_weight) * comune_prior
            features["forecast_source"] = "section_plus_comune_prior"
            keep = features[["section", "forecast_yes_share", "forecast_source"]]
        else:
            keep = pd.DataFrame(
                {
                    "section": gdf["section"],
                    "forecast_yes_share": comune_prior,
                    "forecast_source": "comune_prior_only",
                }
            )

        gdf = gdf.merge(keep, on="section", how="left")
        gdf["forecast_yes_share"] = gdf["forecast_yes_share"].fillna(comune_prior)
        gdf["forecast_no_share"] = 1.0 - gdf["forecast_yes_share"]
        gdf["forecast_margin"] = gdf["forecast_yes_share"] - gdf["forecast_no_share"]
        gdf["city_slug"] = city_slug
        gdf["comune"] = comune_name

        out_path = GEOJSON_DIR / f"precincts_{city_slug}_forecast_pre_election.geojson"
        gdf.to_file(out_path, driver="GeoJSON")
        rows.append(pd.DataFrame(gdf.drop(columns="geometry")))

    if not rows:
        raise RuntimeError("No section forecast outputs were created.")
    return pd.concat(rows, ignore_index=True)


def save_rome_milan_map() -> None:
    city_files = {
        "Roma": GEOJSON_DIR / "precincts_roma_forecast_pre_election.geojson",
        "Milano": GEOJSON_DIR / "precincts_milano_forecast_pre_election.geojson",
    }
    fig, axes = plt.subplots(1, 2, figsize=(18, 10), constrained_layout=True)
    for ax, (city, path) in zip(axes, city_files.items()):
        gdf = gpd.read_file(path)
        gdf.plot(
            column="forecast_yes_share",
            cmap="RdYlBu_r",
            linewidth=0.05,
            edgecolor="white",
            legend=True,
            ax=ax,
            vmin=0.2,
            vmax=0.8,
            missing_kwds={"color": "#d9d9d9", "label": "Missing"},
        )
        ax.set_title(f"{city} - pre election yes forecast", fontsize=14)
        ax.set_axis_off()

    fig.suptitle("Referendum pre election forecast - section level map", fontsize=18)
    fig.savefig(FIGURES_DIR / "roma_milano_pre_election_forecast.png", dpi=180, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    ensure_output_dirs()

    national_section_turnout = read_national_section_turnout()
    section_bundles = {}
    for city_slug in CITY_TO_COMUNE:
        bundle = load_section_current_features(city_slug, national_section_turnout)
        if bundle is not None:
            section_bundles[city_slug] = bundle

    training_df = build_training_dataset(section_bundles)
    training_df["prior_yes"] = compute_prior(training_df)
    calibrator = fit_calibrator(training_df)
    training_df["calibrated_yes"] = calibrator.predict(training_df["prior_yes"])

    comune_forecast, national_summary = forecast_national_comune(calibrator)
    section_forecast = forecast_sections(section_bundles, comune_forecast, calibrator)
    save_rome_milan_map()

    region_summary = (
        comune_forecast.groupby("regione", as_index=False)
        .agg(
            electors_total=("electors_total", "sum"),
            expected_valid_votes=("expected_valid_votes", "sum"),
            forecast_yes_votes=("forecast_yes_votes", "sum"),
            forecast_no_votes=("forecast_no_votes", "sum"),
        )
    )
    region_summary["forecast_yes_share"] = region_summary["forecast_yes_votes"] / region_summary["expected_valid_votes"]
    region_summary["forecast_no_share"] = region_summary["forecast_no_votes"] / region_summary["expected_valid_votes"]

    diagnostics = {
        "training_rows": int(len(training_df)),
        "training_cities": sorted(training_df["training_city"].dropna().unique().tolist()),
        "training_referendum_files": sorted(training_df["referendum_file"].dropna().unique().tolist()),
        "mean_prior_yes_train": float(training_df["prior_yes"].mean()),
        "mean_calibrated_yes_train": float(training_df["calibrated_yes"].mean()),
    }

    training_df.to_csv(OUTPUT_DIR / "training_dataset.csv", index=False)
    comune_forecast.to_csv(OUTPUT_DIR / "national_comune_forecast.csv", index=False)
    region_summary.to_csv(OUTPUT_DIR / "regional_forecast_summary.csv", index=False)
    section_forecast.to_csv(OUTPUT_DIR / "section_forecast.csv", index=False)

    with open(OUTPUT_DIR / "national_summary.json", "w", encoding="utf-8") as handle:
        json.dump(national_summary, handle, indent=2)

    with open(OUTPUT_DIR / "model_diagnostics.json", "w", encoding="utf-8") as handle:
        json.dump(diagnostics, handle, indent=2)

    print("National yes forecast:", round(national_summary["forecast_yes_share_national"], 4))
    print("National turnout forecast:", round(national_summary["expected_turnout_national"], 4))
    print("Training rows:", diagnostics["training_rows"])
    print("Output dir:", OUTPUT_DIR)


if __name__ == "__main__":
    main()
