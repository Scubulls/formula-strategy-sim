"""What earlier races say about a race: car pace, tyre life and pit-lane time.

Early in a race few laps are known, and none of the tyres has reached its limit yet. Races
already run fill that gap. A race only ever learns from races held before it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

import pandas as pd
from pydantic import BaseModel

from f1_data_pipeline.calibration import (
    DEFAULT_GREEN_PIT_LOSS_SEC,
    TYPICAL_TYRES,
    calibrate_race,
)
from f1_data_pipeline.schemas import (
    CompoundModel,
    DriverPaceResidual,
    PitLossEstimate,
    RaceCalibration,
)

DRY = ("SOFT", "MEDIUM", "HARD")
TYPICAL_LIFE = {"SOFT": 13, "MEDIUM": 14, "HARD": 21, "INTERMEDIATE": 16, "WET": 14}

# A race this many races ago counts half; last season counts for less still
PACE_HALF_LIFE_RACES = 4.0
LAST_SEASON_WEIGHT = 0.3
# Full pace history weighs as much as this many clean laps of the driver
PACE_PRIOR_LAPS = 30.0
# Gaps shrink from qualifying to the race, and qualifying says as much as this many recent races
QUALIFYING_TO_RACE = 0.7
QUALIFYING_WEIGHT_RACES = 2.5
# An earlier race at the same circuit counts as this many races elsewhere
SAME_CIRCUIT_WEIGHT = 6.0
TYRE_PRIOR_LAPS = 250.0
LIFE_PRIOR_STINTS = 30.0
PIT_PRIOR_STOPS = 6.0
MIN_TYRE_LAPS = 60


class TyreSummary(BaseModel):
    offset_sec: float
    wear_sec: float
    life_laps: float
    laps: int


class RaceSummary(BaseModel):
    """The few numbers of a finished race that later races learn from."""

    race_id: str
    date: str
    year: int
    circuit: str
    pace_pct: dict[str, float]
    pace_laps: dict[str, int]
    teams: dict[str, str]
    tyres: dict[str, TyreSummary]
    green_pit_loss_sec: float
    green_stops: int


@dataclass
class RacePrior:
    """Expected values before the race, each with its weight in laps, stints or stops."""

    pace: dict[str, tuple[float, float]] = field(default_factory=dict)
    tyres: dict[str, tuple[float, float]] = field(default_factory=dict)
    life: dict[str, float] = field(default_factory=dict)
    green_pit_loss_sec: float = DEFAULT_GREEN_PIT_LOSS_SEC
    tyre_laps: float = TYRE_PRIOR_LAPS
    life_stints: float = LIFE_PRIOR_STINTS
    pit_stops: float = PIT_PRIOR_STOPS


def summarize_race(calibration: RaceCalibration, date: str, circuit: str) -> RaceSummary:
    medium = next((c for c in calibration.compounds if c.compound == "MEDIUM"), None)
    zero = medium.base_offset_sec if medium else -TYPICAL_TYRES[calibration.anchor_compound][0]
    drivers = calibration.driver_residuals
    return RaceSummary(
        race_id=calibration.race_id,
        date=date,
        year=calibration.year,
        circuit=circuit,
        pace_pct={
            r.driver: round(100 * r.pace_offset_sec / calibration.base_lap_time_sec, 4)
            for r in drivers
        },
        pace_laps={r.driver: r.clean_laps for r in drivers},
        teams={r.driver: r.team for r in drivers},
        tyres={
            c.compound: TyreSummary(
                offset_sec=round(c.base_offset_sec - zero, 4),
                wear_sec=c.linear_deg_sec_per_lap,
                life_laps=c.cliff_start_lap,
                laps=c.sample_count,
            )
            for c in calibration.compounds
        },
        green_pit_loss_sec=calibration.pit_loss.green_flag_loss_sec,
        green_stops=calibration.pit_loss.observed_green_stops,
    )


def _mean(pairs: list[tuple[float, float]], start: float, start_weight: float) -> float:
    total = start * start_weight + sum(v * w for v, w in pairs)
    return total / (start_weight + sum(w for _, w in pairs))


def prior_from_history(
    summaries: Iterable[RaceSummary],
    date: str,
    circuit: str,
    base_lap_time_sec: float,
    teams: dict[str, str],
    qualifying_pct: dict[str, float] | None = None,
) -> RacePrior:
    """Expectations for a race on `date`, from the races held before that day.

    `qualifying_pct` is the one-lap pace of this weekend, in percent of the lap time.
    """
    past = sorted((s for s in summaries if s.date and s.date < date), key=lambda s: s.date, reverse=True)
    year = int(date[:4])
    prior = RacePrior(
        tyres=dict(TYPICAL_TYRES),
        life={c: float(n) for c, n in TYPICAL_LIFE.items()},
        tyre_laps=TYRE_PRIOR_LAPS,
        life_stints=LIFE_PRIOR_STINTS,
        pit_stops=PIT_PRIOR_STOPS,
    )
    qualifying = {d: p for d, p in (qualifying_pct or {}).items() if d in teams}
    middle = sum(qualifying.values()) / max(1, len(qualifying))

    def pace(member: str, by_team: bool) -> tuple[float, float]:
        value = weight = 0.0
        for ago, race in enumerate(past):
            w = 0.5 ** (ago / PACE_HALF_LIFE_RACES)
            w *= 1.0 if race.year == year else LAST_SEASON_WEIGHT if race.year == year - 1 else 0.0
            if w < 0.01:
                continue
            for drv, pct in race.pace_pct.items():
                if (race.teams.get(drv) if by_team else drv) != member:
                    continue
                known = w * min(1.0, race.pace_laps.get(drv, 0) / 25.0)
                value += known * pct
                weight += known
        return (value / weight, weight) if weight > 0 else (0.0, 0.0)

    for drv, team in teams.items():
        own, own_weight = pace(drv, by_team=False)
        car, car_weight = pace(team, by_team=True) if team else (0.0, 0.0)
        # The car says most about a driver who has hardly raced it
        car_weight = min(car_weight, 1.0)
        lap_weight = QUALIFYING_WEIGHT_RACES if drv in qualifying else 0.0
        lap = QUALIFYING_TO_RACE * (qualifying.get(drv, middle) - middle)
        weight = own_weight + car_weight + lap_weight
        if weight > 0:
            pct = (own * own_weight + car * car_weight + lap * lap_weight) / weight
            prior.pace[drv] = (
                pct / 100 * base_lap_time_sec,
                PACE_PRIOR_LAPS * weight / (weight + 1.0),
            )

    for comp in TYPICAL_TYRES:
        seen = [
            (r.tyres[comp], SAME_CIRCUIT_WEIGHT if r.circuit == circuit else 1.0)
            for r in past
            if comp in r.tyres and r.tyres[comp].laps >= MIN_TYRE_LAPS
        ]
        offset, wear = TYPICAL_TYRES[comp]
        prior.tyres[comp] = (
            _mean([(t.offset_sec, w) for t, w in seen], offset, 5.0),
            _mean([(t.wear_sec, w) for t, w in seen], wear, 5.0),
        )
        prior.life[comp] = _mean([(t.life_laps, w) for t, w in seen], prior.life[comp], 5.0)

    here = [
        (r.green_pit_loss_sec, float(r.green_stops))
        for r in past
        if r.circuit == circuit and r.green_stops >= 3
    ]
    anywhere = [(r.green_pit_loss_sec, 1.0) for r in past if r.green_stops >= 3]
    general = _mean(anywhere, DEFAULT_GREEN_PIT_LOSS_SEC, 3.0)
    prior.green_pit_loss_sec = _mean(here, general, 1.0)
    return prior


def calibrate_as_of(
    laps_df: pd.DataFrame, lap: int, finished: RaceCalibration, prior: RacePrior
) -> RaceCalibration:
    """Calibration that knows only the laps up to `lap` and the races before this one.

    `finished` supplies what is public beforehand (distance, circuit traits) and, when hardly any
    lap has been run, the general lap-time level, which is the same for every car.
    """
    known = laps_df[pd.to_numeric(laps_df["LapNumber"], errors="coerce") <= lap]
    fuel = finished.fuel_effect_sec_per_lap
    try:
        cal = calibrate_race(
            known,
            race_id=finished.race_id,
            year=finished.year,
            gp=finished.gp,
            session_type=finished.session_type,
            fuel_effect_sec_per_lap=fuel,
            overtake_delta_sec=finished.overtake_delta_sec,
            prior=prior,
        )
        # Fuel was counted to the last known lap; count it to the flag
        base = cal.base_lap_time_sec - (finished.total_laps - cal.total_laps) * fuel
        cal = cal.model_copy(
            update={"total_laps": finished.total_laps, "base_lap_time_sec": round(base, 4)}
        )
    except ValueError:
        cal = _before_the_first_laps(known, finished, prior)

    have = {c.compound for c in cal.compounds}
    zero = prior.tyres[cal.anchor_compound][0]
    missing = [
        CompoundModel(
            compound=c,
            base_offset_sec=round(prior.tyres[c][0] - zero, 4),
            linear_deg_sec_per_lap=round(prior.tyres[c][1], 5),
            quadratic_cliff_sec=0.0,
            cliff_start_lap=max(8, round(prior.life[c])),
            sample_count=0,
            median_stint_length=0.0,
        )
        for c in DRY
        if c not in have
    ]
    return cal.model_copy(update={"compounds": [*cal.compounds, *missing]})


def _before_the_first_laps(
    known: pd.DataFrame, finished: RaceCalibration, prior: RacePrior
) -> RaceCalibration:
    drivers = sorted(known["Driver"].astype(str).unique())
    offsets = {d: prior.pace.get(d, (0.0, 0.0))[0] for d in drivers}
    centre = sum(offsets.values()) / max(1, len(offsets))
    teams = {r.driver: r.team for r in finished.driver_residuals}
    green = prior.green_pit_loss_sec
    return finished.model_copy(
        update={
            "anchor_compound": "MEDIUM",
            "compounds": [],
            "driver_residuals": [
                DriverPaceResidual(
                    driver=d,
                    team=teams.get(d, ""),
                    pace_offset_sec=round(offsets[d] - centre, 4),
                    clean_laps=0,
                )
                for d in drivers
            ],
            "pit_loss": PitLossEstimate(
                green_flag_loss_sec=round(green, 3),
                vsc_loss_sec=round(green * 0.63, 3),
                sc_loss_sec=round(green * 0.49, 3),
            ),
        }
    )
