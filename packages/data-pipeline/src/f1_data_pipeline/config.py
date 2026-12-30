"""Configuration and iconic historical What-If race presets."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pydantic_settings import BaseSettings, SettingsConfigDict


def make_race_id(year: int, gp: str, session_type: str) -> str:
    """Create a canonical filesystem-safe race identifier."""
    slug = re.sub(r"[^a-z0-9]+", "_", gp.strip().lower()).strip("_")
    return f"{year}_{slug}_{session_type.strip().upper()}"


class PipelineSettings(BaseSettings):
    """Settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    fastf1_cache_dir: Path = Path(".cache/fastf1")
    data_dir: Path = Path("data/processed")
    telemetry_hz: float = 2.0
    fuel_effect_sec_per_lap: float = 0.055


ICONIC_PRESETS: dict[str, dict[str, Any]] = {
    "2022_hungary_R": {
        "race_id": "2022_hungary_R",
        "year": 2022,
        "gp": "Hungary",
        "session": "R",
        "title": "2022 Hungarian Grand Prix — Race",
        "circuit": "Hungaroring",
        "overtake_delta_sec": 1.2,
        "what_if_prompt": (
            "Ferrari 39. turda Charles Leclerc'e Hard yerine Soft/Medium taksaydı "
            "Verstappen'in undercut hamlesine karşı yarışı kazanabilir miydi?"
        ),
    },
    "2022_hungary_Q": {
        "race_id": "2022_hungary_Q",
        "year": 2022,
        "gp": "Hungary",
        "session": "Q",
        "title": "2022 Hungarian Grand Prix — Qualifying",
        "circuit": "Hungaroring",
        "overtake_delta_sec": 1.2,
        "what_if_prompt": (
            "Q2 ve Q3 telemetri karşılaştırması: Russell pole turunu nerede kazandı?"
        ),
    },
    "2021_abudhabi_R": {
        "race_id": "2021_abudhabi_R",
        "year": 2021,
        "gp": "Abu Dhabi",
        "session": "R",
        "title": "2021 Abu Dhabi Grand Prix — Race",
        "circuit": "Yas Marina",
        "overtake_delta_sec": 0.85,
        "what_if_prompt": (
            "Mercedes, Latifi kazası sonrası güvenlik aracı altında Hamilton'ı pite alıp "
            "taze Soft taksaydı son turda pozisyon mücadelesi nasıl sonuçlanırdı?"
        ),
    },
    "2022_monaco_R": {
        "race_id": "2022_monaco_R",
        "year": 2022,
        "gp": "Monaco",
        "session": "R",
        "title": "2022 Monaco Grand Prix — Race",
        "circuit": "Circuit de Monaco",
        "overtake_delta_sec": 2.5,
        "what_if_prompt": (
            "Ferrari çift pit hatasını yapmasaydı Leclerc evinde yarışı lider bitirebilir miydi?"
        ),
    },
    "2023_bahrain_R": {
        "race_id": "2023_bahrain_R",
        "year": 2023,
        "gp": "Bahrain",
        "session": "R",
        "title": "2023 Bahrain Grand Prix — Race",
        "circuit": "Bahrain International Circuit",
        "overtake_delta_sec": 0.65,
        "what_if_prompt": (
            "Yüksek lastik aşınmalı Bahreyn'de alternatif Soft-Hard-Soft stratejisi "
            "Aston Martin veya Ferrari'ye podyum/ikincilik kazandırır mıydı?"
        ),
    },
    "2024_britain_R": {
        "race_id": "2024_britain_R",
        "year": 2024,
        "gp": "Great Britain",
        "session": "R",
        "title": "2024 British Grand Prix — Race",
        "circuit": "Silverstone",
        "overtake_delta_sec": 0.75,
        "what_if_prompt": (
            "Değişken yağmur koşullarında Norris bir tur erken veya geç Medium/Soft "
            "geçişi yapsaydı Hamilton'ın önünde bitirebilir miydi?"
        ),
    },
}

DEFAULT_OVERTAKE_DELTAS: dict[str, float] = {
    "monaco": 2.5,
    "hungary": 1.2,
    "singapore": 1.4,
    "zandvoort": 1.3,
    "imola": 1.3,
    "spain": 1.0,
    "australia": 1.0,
    "abu_dhabi": 0.85,
    "bahrain": 0.65,
    "monza": 0.6,
    "great_britain": 0.75,
    "belgium": 0.7,
    "austria": 0.7,
}


def get_overtake_delta_prior(gp: str) -> float:
    """Return a circuit-specific overtake delta prior in seconds per lap."""
    slug = re.sub(r"[^a-z0-9]+", "_", gp.strip().lower()).strip("_")
    for key, value in DEFAULT_OVERTAKE_DELTAS.items():
        if key in slug:
            return value
    return 0.95
