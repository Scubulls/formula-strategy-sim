"""Protocols for ML models consumed by the simulation engine."""

from __future__ import annotations

from typing import Protocol


class TyreDegradationPredictor(Protocol):
    """Predicts lap-time degradation delta (s/lap) for a given compound and context."""

    def predict_delta_sec(
        self,
        *,
        compound: str,
        tyre_age: int,
        track_temp_c: float,
        fuel_load_kg: float,
        circuit_id: str,
    ) -> float: ...


class OvertakeProbabilityModel(Protocol):
    """Predicts single-lap overtake probability between attacking and defending cars."""

    def predict_overtake_prob(
        self,
        *,
        pace_delta_sec: float,
        tyre_age_delta: int,
        drs_available: bool,
        circuit_overtake_delta_sec: float,
    ) -> float: ...
