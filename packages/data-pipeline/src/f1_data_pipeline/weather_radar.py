"""Real historical & regional weather radar service (Open-Meteo ERA5 5x5 + FIA sensors)."""

from __future__ import annotations

import json
import math
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pandas as pd

from f1_data_pipeline.github_datasets import GitHubDatasetStore
from f1_data_pipeline.schemas import SessionMeta
from f1_data_pipeline.storage import RaceStore

OPEN_METEO_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GRID_SIZE = 5
GRID_STEP_DEG = 0.10
GRID_OFFSETS_LAT = [0.20, 0.10, 0.0, -0.10, -0.20]  # North -> South
GRID_OFFSETS_LON = [-0.20, -0.10, 0.0, 0.10, 0.20]  # West -> East
GRID_RADIUS_KM = 22
HOURLY_VARS = (
    "temperature_2m,relative_humidity_2m,dew_point_2m,precipitation,rain,"
    "weather_code,surface_pressure,cloud_cover,wind_speed_10m,"
    "wind_direction_10m,wind_gusts_10m"
)


@dataclass(frozen=True)
class CircuitInfo:
    key: str
    display_name: str
    lat: float
    lon: float
    default_race_utc_hour: int
    tz_offset_hours: float
    tz_label: str
    aliases: tuple[str, ...] = ()
    display_name_en: str = ""  # Only where it differs


CIRCUITS: tuple[CircuitInfo, ...] = (
    CircuitInfo(
        key="hungaroring",
        display_name="Hungaroring, Budapeşte",
        display_name_en="Hungaroring, Budapest",
        lat=47.5789,
        lon=19.2486,
        default_race_utc_hour=13,
        tz_offset_hours=2.0,
        tz_label="CEST",
        aliases=("hungary", "budapest", "hungaroring", "hungarian"),
    ),
    CircuitInfo(
        key="albert_park",
        display_name="Albert Park, Melbourne",
        lat=-37.8497,
        lon=144.9680,
        default_race_utc_hour=4,
        tz_offset_hours=11.0,
        tz_label="AEDT",
        aliases=("australia", "australian", "melbourne", "albert park"),
    ),
    CircuitInfo(
        key="interlagos",
        display_name="Interlagos, São Paulo",
        lat=-23.7036,
        lon=-46.6997,
        default_race_utc_hour=17,
        tz_offset_hours=-3.0,
        tz_label="BRT",
        aliases=("brazil", "brazilian", "sao paulo", "interlagos", "jose carlos pace"),
    ),
    CircuitInfo(
        key="silverstone",
        display_name="Silverstone, Birleşik Krallık",
        display_name_en="Silverstone, United Kingdom",
        lat=52.0786,
        lon=-1.0169,
        default_race_utc_hour=14,
        tz_offset_hours=1.0,
        tz_label="BST",
        aliases=("silverstone", "great britain", "united kingdom", "british", "uk"),
    ),
    CircuitInfo(
        key="yas_marina",
        display_name="Yas Marina, Abu Dabi",
        display_name_en="Yas Marina, Abu Dhabi",
        lat=24.4672,
        lon=54.6031,
        default_race_utc_hour=13,
        tz_offset_hours=4.0,
        tz_label="GST",
        aliases=("yas marina", "yas island", "abu dhabi", "united arab emirates", "uae"),
    ),
    CircuitInfo(
        key="shanghai",
        display_name="Shanghai International, Şanghay",
        display_name_en="Shanghai International, Shanghai",
        lat=31.3389,
        lon=121.2200,
        default_race_utc_hour=7,
        tz_offset_hours=8.0,
        tz_label="CST",
        aliases=("china", "chinese", "shanghai"),
    ),
    CircuitInfo(
        key="bahrain",
        display_name="Bahrain International, Sakhir",
        lat=26.0325,
        lon=50.5106,
        default_race_utc_hour=15,
        tz_offset_hours=3.0,
        tz_label="AST",
        aliases=("bahrain", "sakhir"),
    ),
    CircuitInfo(
        key="jeddah",
        display_name="Jeddah Corniche, Cidde",
        display_name_en="Jeddah Corniche, Jeddah",
        lat=21.6319,
        lon=39.1044,
        default_race_utc_hour=17,
        tz_offset_hours=3.0,
        tz_label="AST",
        aliases=("jeddah", "saudi arabia", "saudi"),
    ),
    CircuitInfo(
        key="suzuka",
        display_name="Suzuka Circuit, Japonya",
        display_name_en="Suzuka Circuit, Japan",
        lat=34.8431,
        lon=136.5410,
        default_race_utc_hour=5,
        tz_offset_hours=9.0,
        tz_label="JST",
        aliases=("suzuka", "japan", "japanese"),
    ),
    CircuitInfo(
        key="miami",
        display_name="Miami International Autodrome",
        lat=25.9581,
        lon=-80.2389,
        default_race_utc_hour=20,
        tz_offset_hours=-4.0,
        tz_label="EDT",
        aliases=("miami", "miami gardens"),
    ),
    CircuitInfo(
        key="imola",
        display_name="Imola, Enzo e Dino Ferrari",
        lat=44.3439,
        lon=11.7167,
        default_race_utc_hour=13,
        tz_offset_hours=2.0,
        tz_label="CEST",
        aliases=("imola", "emilia romagna", "enzo e dino ferrari"),
    ),
    CircuitInfo(
        key="monaco",
        display_name="Circuit de Monaco, Monte Carlo",
        lat=43.7347,
        lon=7.4206,
        default_race_utc_hour=13,
        tz_offset_hours=2.0,
        tz_label="CEST",
        aliases=("monaco", "monte carlo"),
    ),
    CircuitInfo(
        key="montreal",
        display_name="Gilles-Villeneuve, Montreal",
        lat=45.5000,
        lon=-73.5228,
        default_race_utc_hour=18,
        tz_offset_hours=-4.0,
        tz_label="EDT",
        aliases=("canada", "canadian", "montreal", "gilles-villeneuve", "gilles villeneuve"),
    ),
    CircuitInfo(
        key="barcelona",
        display_name="Circuit de Barcelona-Catalunya",
        lat=41.5700,
        lon=2.2611,
        default_race_utc_hour=13,
        tz_offset_hours=2.0,
        tz_label="CEST",
        aliases=("spain", "spanish", "barcelona", "catalunya", "montmelo"),
    ),
    CircuitInfo(
        key="madrid",
        display_name="IFEMA Madrid Circuit",
        lat=40.4658,
        lon=-3.6175,
        default_race_utc_hour=13,
        tz_offset_hours=2.0,
        tz_label="CEST",
        aliases=("madrid", "madring", "ifema"),
    ),
    CircuitInfo(
        key="spielberg",
        display_name="Red Bull Ring, Spielberg",
        lat=47.2197,
        lon=14.7647,
        default_race_utc_hour=13,
        tz_offset_hours=2.0,
        tz_label="CEST",
        aliases=("austria", "austrian", "spielberg", "red bull ring"),
    ),
    CircuitInfo(
        key="spa",
        display_name="Spa-Francorchamps, Belçika",
        display_name_en="Spa-Francorchamps, Belgium",
        lat=50.4372,
        lon=5.9714,
        default_race_utc_hour=13,
        tz_offset_hours=2.0,
        tz_label="CEST",
        aliases=("belgium", "belgian", "spa", "francorchamps"),
    ),
    CircuitInfo(
        key="zandvoort",
        display_name="Circuit Zandvoort, Hollanda",
        display_name_en="Circuit Zandvoort, Netherlands",
        lat=52.3888,
        lon=4.5409,
        default_race_utc_hour=13,
        tz_offset_hours=2.0,
        tz_label="CEST",
        aliases=("netherlands", "dutch", "zandvoort"),
    ),
    CircuitInfo(
        key="monza",
        display_name="Autodromo Nazionale Monza",
        lat=45.6156,
        lon=9.2811,
        default_race_utc_hour=13,
        tz_offset_hours=2.0,
        tz_label="CEST",
        aliases=("monza", "italy", "italian"),
    ),
    CircuitInfo(
        key="baku",
        display_name="Baku City Circuit, Bakü",
        display_name_en="Baku City Circuit, Baku",
        lat=40.3725,
        lon=49.8533,
        default_race_utc_hour=11,
        tz_offset_hours=4.0,
        tz_label="AZT",
        aliases=("baku", "azerbaijan"),
    ),
    CircuitInfo(
        key="singapore",
        display_name="Marina Bay, Singapur",
        display_name_en="Marina Bay, Singapore",
        lat=1.2914,
        lon=103.8640,
        default_race_utc_hour=12,
        tz_offset_hours=8.0,
        tz_label="SGT",
        aliases=("singapore", "marina bay"),
    ),
    CircuitInfo(
        key="sepang",
        display_name="Sepang International Circuit, Kuala Lumpur",
        lat=2.7608,
        lon=101.7382,
        default_race_utc_hour=7,
        tz_offset_hours=8.0,
        tz_label="MYT",
        aliases=("malaysia", "malaysian", "sepang", "kuala lumpur"),
    ),
    CircuitInfo(
        key="austin",
        display_name="COTA, Austin",
        lat=30.1328,
        lon=-97.6411,
        default_race_utc_hour=19,
        tz_offset_hours=-5.0,
        tz_label="CDT",
        aliases=("austin", "cota", "americas", "united states", "usa"),
    ),
    CircuitInfo(
        key="mexico_city",
        display_name="Hermanos Rodríguez, Mexico City",
        lat=19.4042,
        lon=-99.0907,
        default_race_utc_hour=20,
        tz_offset_hours=-6.0,
        tz_label="CST",
        aliases=("mexico", "mexico city", "rodriguez"),
    ),
    CircuitInfo(
        key="las_vegas",
        display_name="Las Vegas Strip Circuit",
        lat=36.1147,
        lon=-115.1728,
        default_race_utc_hour=6,
        tz_offset_hours=-8.0,
        tz_label="PST",
        aliases=("las vegas", "vegas"),
    ),
    CircuitInfo(
        key="lusail",
        display_name="Lusail International, Katar",
        display_name_en="Lusail International, Qatar",
        lat=25.4900,
        lon=51.4542,
        default_race_utc_hour=16,
        tz_offset_hours=3.0,
        tz_label="AST",
        aliases=("qatar", "lusail", "losail"),
    ),
    CircuitInfo(
        key="paul_ricard",
        display_name="Paul Ricard, Le Castellet",
        lat=43.2506,
        lon=5.7917,
        default_race_utc_hour=13,
        tz_offset_hours=2.0,
        tz_label="CEST",
        aliases=("france", "french", "paul ricard", "le castellet"),
    ),
)

# Fallback ISO dates for preset/popular races when catalog parquet is unavailable
PRESET_RACE_DATES: dict[str, str] = {
    "2022_hungary_R": "2022-07-31",
    "2023_bahrain_R": "2023-03-05",
    "2024_brazil_R": "2024-11-03",
    "2024_united_kingdom_R": "2024-07-07",
    "2024_great_britain_R": "2024-07-07",
    "2026_australia_R": "2026-03-08",
    "2026_china_R": "2026-03-15",
    "2026_united_arab_emirates_R": "2026-12-06",
    "2026_abu_dhabi_R": "2026-12-06",
}

# Weather code: Turkish label, English label, category
WMO_LABELS: dict[int, tuple[str, str, str]] = {
    0: ("Açık", "Clear", "clear"),
    1: ("Az Bulutlu", "Mostly Clear", "clear"),
    2: ("Parçalı Bulutlu", "Partly Cloudy", "cloudy"),
    3: ("Kapalı / Çok Bulutlu", "Overcast", "cloudy"),
    45: ("Sisli", "Fog", "fog"),
    48: ("Kırağılı Sis", "Rime Fog", "fog"),
    51: ("Hafif Çiseleme", "Light Drizzle", "drizzle"),
    53: ("Orta Çiseleme", "Moderate Drizzle", "drizzle"),
    55: ("Yoğun Çiseleme", "Dense Drizzle", "drizzle"),
    56: ("Hafif Dondurucu Çiseleme", "Freezing Drizzle", "drizzle"),
    57: ("Yoğun Dondurucu Çiseleme", "Heavy Freezing Drizzle", "drizzle"),
    61: ("Hafif Yağmur", "Light Rain", "rain"),
    63: ("Orta Yağmur", "Moderate Rain", "rain"),
    65: ("Şiddetli Yağmur", "Heavy Rain", "rain"),
    66: ("Hafif Dondurucu Yağmur", "Freezing Rain", "rain"),
    67: ("Şiddetli Dondurucu Yağmur", "Heavy Freezing Rain", "rain"),
    71: ("Hafif Kar", "Light Snow", "rain"),
    73: ("Orta Kar", "Moderate Snow", "rain"),
    75: ("Yoğun Kar", "Heavy Snow", "rain"),
    77: ("Kar Taneleri", "Snow Grains", "rain"),
    80: ("Hafif Sağanak", "Light Showers", "rain"),
    81: ("Orta Sağanak", "Moderate Showers", "rain"),
    82: ("Şiddetli Sağanak", "Heavy Showers", "storm"),
    85: ("Hafif Kar Sağanağı", "Light Snow Showers", "rain"),
    86: ("Yoğun Kar Sağanağı", "Heavy Snow Showers", "rain"),
    95: ("Gök Gürültülü Fırtına", "Thunderstorm", "storm"),
    96: ("Dolu ile Fırtına", "Hail Storm", "storm"),
    99: ("Şiddetli Dolu Fırtınası", "Severe Hail Storm", "storm"),
}


WMO_OTHER = ("Değişken Bulutlu", "Variable Clouds", "cloudy")

SOURCE_ARCHIVE = "Open-Meteo ERA5 Arşiv + FIA Pist Sensörü"
SOURCE_FORECAST = "Open-Meteo Tahmin Modeli + FIA Pist Sensörü"
SOURCE_OFFLINE = "FIA Pist Sensörü (Çevrimdışı Yedek)"
SOURCES_EN = {
    SOURCE_ARCHIVE: "Open-Meteo ERA5 Archive + FIA Trackside Sensor",
    SOURCE_FORECAST: "Open-Meteo Forecast Model + FIA Trackside Sensor",
    SOURCE_OFFLINE: "FIA Trackside Sensor (Offline Fallback)",
}


def _norm_text(value: str | None) -> str:
    if not value:
        return ""
    decomposed = unicodedata.normalize("NFKD", str(value))
    ascii_str = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(ascii_str.lower().replace("_", " ").replace("-", " ").split())


def wmo_description_tr(code: int | None) -> tuple[str, str]:
    """Return Turkish meteorological label and broad category for a WMO code."""
    if code is None:
        return ("Bilinmiyor", "cloudy")
    label_tr, _, category = WMO_LABELS.get(int(code), WMO_OTHER)
    return label_tr, category


def wmo_description_en(code: int | None) -> str:
    """Return the English label for a WMO code."""
    return "Unknown" if code is None else WMO_LABELS.get(int(code), WMO_OTHER)[1]


def add_english_radar_text(radar: dict[str, Any]) -> dict[str, Any]:
    """Fill the English texts of a radar in place: files cached earlier hold only Turkish ones."""
    name = str(radar.get("circuit_name") or "")
    names_en = {c.display_name: c.display_name_en for c in CIRCUITS if c.display_name_en}
    radar.setdefault("circuit_name_en", names_en.get(name, name))
    source = str(radar.get("source") or "")
    radar.setdefault("source_en", SOURCES_EN.get(source, source))
    for frame in radar.get("frames") or []:
        frame.setdefault("condition_en", wmo_description_en(frame.get("weather_code")))
    return radar


def resolve_circuit_info(
    gp: str | None = None,
    circuit_name: str | None = None,
    event_name: str | None = None,
) -> CircuitInfo:
    """Resolve official F1 circuit GPS coordinates & local race timezone info."""
    haystack = " | ".join(
        part for part in (_norm_text(circuit_name), _norm_text(gp), _norm_text(event_name)) if part
    )
    best: tuple[int, CircuitInfo] | None = None
    for info in CIRCUITS:
        for alias in info.aliases:
            al = _norm_text(alias)
            if not al:
                continue
            if al in haystack:
                score = len(al)
                # Prefer exact circuit name matches over broad country aliases
                if al in _norm_text(circuit_name):
                    score += 50
                if al in _norm_text(gp):
                    score += 20
                if best is None or score > best[0]:
                    best = (score, info)
    if best is not None:
        return best[1]
    raise ValueError(
        f"Circuit coordinates not found for gp='{gp}', circuit='{circuit_name}', event='{event_name}'."
    )


def _parse_date_to_iso(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = str(raw).strip()
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(cleaned, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def resolve_race_date(meta: SessionMeta, catalog_dir: Path | str = Path("data/catalog")) -> str:
    """Resolve exact YYYY-MM-DD race date from metadata, GitHub calendar or preset map."""
    if meta.race_date:
        return meta.race_date
    cat = GitHubDatasetStore(catalog_dir)
    try:
        calendar = cat.get_calendar(meta.year)
    except FileNotFoundError:
        calendar = []

    if calendar:
        try:
            c_info = resolve_circuit_info(meta.gp, meta.circuit_name, meta.event_name)
            aliases = {_norm_text(a) for a in c_info.aliases}
        except ValueError:
            aliases = set()

        target_tokens = {
            t
            for t in (
                _norm_text(meta.gp),
                _norm_text(meta.circuit_name),
                _norm_text(meta.event_name),
            )
            if t
        }
        # Strip generic suffixes for cleaner comparison
        target_tokens.update(t.replace(" grand prix", "").strip() for t in list(target_tokens))

        best_row: tuple[int, dict[str, Any]] | None = None
        for row in calendar:
            row_cty = _norm_text(row.get("country"))
            row_city = _norm_text(row.get("city"))
            row_gp = _norm_text(row.get("gp_name"))
            row_circ = _norm_text(row.get("circuit_name"))
            row_blob = f"{row_cty} {row_city} {row_gp} {row_circ}"

            score = 0
            for tok in target_tokens:
                if not tok:
                    continue
                if tok in (row_cty, row_city):
                    score += 60
                elif tok in row_circ:
                    score += 50
                elif tok in row_gp:
                    score += 35
            for al in aliases:
                if al and al in row_blob:
                    score += 20 + len(al)
            if score > 0 and (best_row is None or score > best_row[0]):
                best_row = (score, row)

        if best_row is not None:
            iso = _parse_date_to_iso(best_row[1].get("race_date"))
            if iso:
                return iso

    preset = PRESET_RACE_DATES.get(meta.race_id)
    if preset:
        return preset
    return f"{meta.year}-07-01"


def _safe_float(val: Any, ndigits: int = 1) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return round(f, ndigits)


def _format_local_hhmm(hour_utc: int, tz_offset_hours: float) -> str:
    total_mins = int(round(((hour_utc + tz_offset_hours) % 24.0) * 60))
    hh = (total_mins // 60) % 24
    mm = total_mins % 60
    return f"{hh:02d}:{mm:02d}"


def _build_trackside_data(
    store: RaceStore, race_id: str
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    df = store.load_weather_df(race_id)
    if df.empty:
        return None, []

    work = df.sort_values("session_time_sec").reset_index(drop=True)
    rain_bool = work["rainfall"].fillna(False).astype(bool) if "rainfall" in work else pd.Series(False, index=work.index)
    rain_samples = int(rain_bool.sum())
    sample_count = int(len(work))

    def _col_stats(col: str) -> tuple[float | None, float | None, float | None]:
        if col not in work.columns:
            return None, None, None
        vals = pd.to_numeric(work[col], errors="coerce").dropna()
        if vals.empty:
            return None, None, None
        return (
            round(float(vals.min()), 1),
            round(float(vals.max()), 1),
            round(float(vals.mean()), 1),
        )

    air_min, air_max, _ = _col_stats("air_temp")
    trk_min, trk_max, _ = _col_stats("track_temp")
    _, _, hum_avg = _col_stats("humidity")
    _, _, pres_avg = _col_stats("pressure")
    _, wind_max, _ = _col_stats("wind_speed")

    summary = {
        "sample_count": sample_count,
        "air_temp_min": air_min,
        "air_temp_max": air_max,
        "track_temp_min": trk_min,
        "track_temp_max": trk_max,
        "humidity_avg": hum_avg,
        "pressure_avg": pres_avg,
        "wind_speed_max_ms": wind_max,
        "rain_samples": rain_samples,
        "rain_pct": round((rain_samples / max(sample_count, 1)) * 100.0, 1),
    }

    max_pts = 48
    if len(work) > max_pts:
        indices = np.linspace(0, len(work) - 1, max_pts, dtype=int)
        sampled = work.iloc[indices]
    else:
        sampled = work

    timeline: list[dict[str, Any]] = []
    for _, row in sampled.iterrows():
        timeline.append(
            {
                "session_time_sec": _safe_float(row.get("session_time_sec"), 1) or 0.0,
                "air_temp": _safe_float(row.get("air_temp"), 1),
                "track_temp": _safe_float(row.get("track_temp"), 1),
                "humidity": _safe_float(row.get("humidity"), 1),
                "pressure": _safe_float(row.get("pressure"), 1),
                "rainfall": bool(row.get("rainfall")) if pd.notna(row.get("rainfall")) else False,
                "wind_direction": _safe_float(row.get("wind_direction"), 0),
                "wind_speed": _safe_float(row.get("wind_speed"), 2),
            }
        )
    return summary, timeline


def _fetch_open_meteo_grid(
    lat: float,
    lon: float,
    race_date: str,
    url: str,
) -> list[dict[str, Any]] | None:
    lats = [f"{lat + dlat:.4f}" for dlat in GRID_OFFSETS_LAT for _ in GRID_OFFSETS_LON]
    lons = [f"{lon + dlon:.4f}" for _ in GRID_OFFSETS_LAT for dlon in GRID_OFFSETS_LON]

    params = {
        "latitude": ",".join(lats),
        "longitude": ",".join(lons),
        "start_date": race_date,
        "end_date": race_date,
        "hourly": HOURLY_VARS,
        "timezone": "UTC",
    }
    resp = httpx.get(url, params=params, timeout=18.0)
    if resp.status_code != 200:
        return None
    data = resp.json()
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or len(data) != GRID_SIZE * GRID_SIZE:
        return None
    center_hourly = data[12].get("hourly", {})
    temps = center_hourly.get("temperature_2m", [])
    if not any(t is not None for t in temps):
        return None
    return data


def _build_frames_from_open_meteo(
    grid_data: list[dict[str, Any]],
    circuit: CircuitInfo,
) -> tuple[int, list[dict[str, Any]]]:
    center_hourly = grid_data[12].get("hourly", {})
    total_hours = len(center_hourly.get("time", [])) or 24
    start_h = max(0, min(total_hours - 6, circuit.default_race_utc_hour - 1))
    end_h = min(total_hours, start_h + 6)

    frames: list[dict[str, Any]] = []
    for h in range(start_h, end_h):
        def _cval(field: str, nd: int = 1, h_idx: int = h) -> float | None:
            arr = center_hourly.get(field) or []
            return _safe_float(arr[h_idx] if h_idx < len(arr) else None, nd)

        wcode_arr = center_hourly.get("weather_code") or []
        raw_code = wcode_arr[h] if h < len(wcode_arr) else None
        wcode = int(raw_code) if raw_code is not None else None
        cond_tr, category = wmo_description_tr(wcode)

        grid_cloud: list[list[float]] = []
        grid_rain: list[list[float]] = []
        for r in range(GRID_SIZE):
            c_row: list[float] = []
            rn_row: list[float] = []
            for c in range(GRID_SIZE):
                cell_hourly = grid_data[r * GRID_SIZE + c].get("hourly", {})
                cc_arr = cell_hourly.get("cloud_cover") or []
                rn_arr = cell_hourly.get("precipitation") or cell_hourly.get("rain") or []
                cc_v = _safe_float(cc_arr[h] if h < len(cc_arr) else None, 1)
                rn_v = _safe_float(rn_arr[h] if h < len(rn_arr) else None, 2)
                c_row.append(max(0.0, min(100.0, cc_v if cc_v is not None else 0.0)))
                rn_row.append(max(0.0, rn_v if rn_v is not None else 0.0))
            grid_cloud.append(c_row)
            grid_rain.append(rn_row)

        frames.append(
            {
                "hour_utc": h,
                "time_utc": f"{h:02d}:00",
                "time_local": _format_local_hhmm(h, circuit.tz_offset_hours),
                "weather_code": wcode,
                "condition_tr": cond_tr,
                "category": category,
                "center": {
                    "temp_c": _cval("temperature_2m", 1),
                    "humidity_pct": _cval("relative_humidity_2m", 0),
                    "dew_point_c": _cval("dew_point_2m", 1),
                    "pressure_hpa": _cval("surface_pressure", 1),
                    "cloud_cover_pct": _cval("cloud_cover", 0),
                    "precipitation_mm": _cval("precipitation", 2),
                    "rain_mm": _cval("rain", 2),
                    "wind_speed_kmh": _cval("wind_speed_10m", 1),
                    "wind_gusts_kmh": _cval("wind_gusts_10m", 1),
                    "wind_direction_deg": _cval("wind_direction_10m", 0),
                },
                "grid_cloud_pct": grid_cloud,
                "grid_rain_mm": grid_rain,
            }
        )
    return circuit.default_race_utc_hour, frames


def _build_offline_fallback(
    circuit: CircuitInfo,
    timeline: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Honest trackside-only fallback when Open-Meteo is unreachable."""
    if not timeline:
        sample_pts = [{}]
    else:
        idxs = np.linspace(0, len(timeline) - 1, min(6, len(timeline)), dtype=int)
        sample_pts = [timeline[int(i)] for i in idxs]

    frames: list[dict[str, Any]] = []
    start_h = max(0, min(18, circuit.default_race_utc_hour - 1))
    for i, pt in enumerate(sample_pts):
        h = (start_h + i) % 24
        is_rain = bool(pt.get("rainfall"))
        hum = _safe_float(pt.get("humidity"), 0)
        cloud_est = 95.0 if is_rain else max(5.0, min(85.0, (hum or 40.0) * 0.7))
        rain_est = 0.8 if is_rain else 0.0
        wind_ms = _safe_float(pt.get("wind_speed"), 2)
        wind_kmh = round(wind_ms * 3.6, 1) if wind_ms is not None else None
        frames.append(
            {
                "hour_utc": h,
                "time_utc": f"{h:02d}:00",
                "time_local": _format_local_hhmm(h, circuit.tz_offset_hours),
                "weather_code": 61 if is_rain else (2 if cloud_est > 45 else 0),
                "condition_tr": "Yağışlı (Pist Sensörü)" if is_rain else "Kuru (Pist Sensörü)",
                "condition_en": "Rain (Trackside Sensor)" if is_rain else "Dry (Trackside Sensor)",
                "category": "rain" if is_rain else ("cloudy" if cloud_est > 45 else "clear"),
                "center": {
                    "temp_c": _safe_float(pt.get("air_temp"), 1),
                    "humidity_pct": hum,
                    "dew_point_c": None,
                    "pressure_hpa": _safe_float(pt.get("pressure"), 1),
                    "cloud_cover_pct": round(cloud_est, 0),
                    "precipitation_mm": rain_est,
                    "rain_mm": rain_est,
                    "wind_speed_kmh": wind_kmh,
                    "wind_gusts_kmh": None,
                    "wind_direction_deg": _safe_float(pt.get("wind_direction"), 0),
                },
                "grid_cloud_pct": [[round(cloud_est, 1)] * GRID_SIZE for _ in range(GRID_SIZE)],
                "grid_rain_mm": [[rain_est] * GRID_SIZE for _ in range(GRID_SIZE)],
            }
        )
    return frames


def get_race_weather_radar(
    store: RaceStore,
    race_id: str,
    catalog_dir: Path | str = Path("data/catalog"),
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Return cached or freshly fetched real 5x5 Open-Meteo radar + FIA trackside timeline."""
    meta = store.get_meta(race_id)
    cache_path = store.race_dir(race_id) / "weather_radar.json"
    summary, timeline = _build_trackside_data(store, race_id)

    if cache_path.is_file() and not force_refresh:
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        cached["trackside_summary"] = summary
        cached["trackside_timeline"] = timeline
        return add_english_radar_text(cached)

    circuit = resolve_circuit_info(meta.gp, meta.circuit_name, meta.event_name)
    race_date = resolve_race_date(meta, catalog_dir=catalog_dir)

    grid_data: list[dict[str, Any]] | None = None
    source_label = SOURCE_ARCHIVE
    is_live_archive = False

    try:
        grid_data = _fetch_open_meteo_grid(
            circuit.lat, circuit.lon, race_date, OPEN_METEO_ARCHIVE_URL
        )
        if grid_data is not None:
            is_live_archive = True
        else:
            grid_data = _fetch_open_meteo_grid(
                circuit.lat, circuit.lon, race_date, OPEN_METEO_FORECAST_URL
            )
            if grid_data is not None:
                is_live_archive = True
                source_label = SOURCE_FORECAST
    except Exception:
        grid_data = None

    if grid_data is not None:
        race_start_utc_hour, frames = _build_frames_from_open_meteo(grid_data, circuit)
    else:
        race_start_utc_hour = circuit.default_race_utc_hour
        frames = _build_offline_fallback(circuit, timeline)
        source_label = SOURCE_OFFLINE

    payload: dict[str, Any] = {
        "race_id": race_id,
        "circuit_name": circuit.display_name,
        "lat": circuit.lat,
        "lon": circuit.lon,
        "race_date": race_date,
        "tz_label": circuit.tz_label,
        "tz_offset_hours": circuit.tz_offset_hours,
        "race_start_utc_hour": race_start_utc_hour,
        "grid_size": GRID_SIZE,
        "radius_km": GRID_RADIUS_KM,
        "source": source_label,
        "is_live_archive": is_live_archive,
        "frames": frames,
        "trackside_summary": summary,
        "trackside_timeline": timeline,
    }

    add_english_radar_text(payload)
    if is_live_archive:
        cache_payload = {k: v for k, v in payload.items() if k not in ("trackside_summary", "trackside_timeline")}
        cache_path.write_text(json.dumps(cache_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    return payload
