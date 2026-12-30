"""Optional game mode on top of the race continuation: the user runs one driver's race.

The client sends every order again with each call, together with the same start lap and seed. All
luck is therefore drawn beforehand per lap and driver: an order changes what follows from it, but
neither the laps before it nor the dice of the laps after it.

The sizes of the pace orders are GAME ASSUMPTIONS, not measurements.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from f1_data_pipeline.calibration import TYPICAL_TYRES
from f1_data_pipeline.schemas import CompoundModel
from f1_sim_engine.interfaces import GameRequest, GameWarning


@dataclass(frozen=True)
class PaceOrder:
    lap_time_sec: float  # against normal pace
    wear: float  # laps of tyre wear per lap driven
    risk: float  # times the usual retirement risk


# Game assumptions. The lap times are those of the engineering setup's push modes. The wear is set
# by hand on typical MEDIUM wear: held from a fresh tyre, pushing pays over stints of up to about
# 25 laps and saving over stints of more than about 35. On tracks that wear tyres faster both
# limits come earlier. The wear of an order stays for the rest of the stint.
PACE_ORDERS = {
    "push": PaceOrder(lap_time_sec=-0.22, wear=1.33, risk=1.25),
    "normal": PaceOrder(lap_time_sec=0.0, wear=1.0, risk=1.0),
    "save": PaceOrder(lap_time_sec=0.18, wear=0.80, risk=0.9),
}
TYRE_CRITICAL_PCT = 20.0
TYRE_FINISHED_PCT = 5.0  # the bottom of the tyre life scale
RULE_WARNING_LAPS = 5


def extra_wear_cost(model: CompoundModel, extra: np.ndarray | float) -> np.ndarray | float:
    """Seconds per lap from `extra` laps of ordered wear, beyond what ageing already costs.

    Some races show no wear at all in the calibration. Pushing would be free there, so ordered
    wear costs at least what the compound typically loses.
    """
    typical = TYPICAL_TYRES[model.compound][1]
    return extra * max(0.0, typical - model.linear_deg_sec_per_lap)


class GamePlan:
    """The user's orders, looked up by lap."""

    def __init__(self, request: GameRequest, from_lap: int, total_laps: int) -> None:
        self.driver = request.driver.upper().strip()
        self.manual_pit = request.manual_pit
        self.warnings: list[GameWarning] = []
        self.stops: dict[int, str] = {}
        changes: dict[int, str] = {}
        for order in request.orders:  # the last order for a lap counts
            if order.pace is not None:
                changes[order.lap] = order.pace
            if order.pit_compound is None:
                continue
            if from_lap < order.lap < total_laps:
                self.stops[order.lap] = order.pit_compound
            else:
                self.warn("pit_order_ignored", order.lap)
        self.last_stop = max(self.stops, default=0)
        self._pace: dict[int, str] = {}
        current = "normal"
        for lap in range(min([from_lap, *changes]), total_laps + 1):
            current = changes.get(lap, current)
            self._pace[lap] = current

    def pace(self, lap: int) -> str:
        return self._pace[lap]

    def order(self, lap: int) -> PaceOrder:
        return PACE_ORDERS[self._pace[lap]]

    def warn(self, code: str, lap: int) -> None:
        self.warnings.append(GameWarning(code=code, lap=lap))


class GameLuck:
    """Every random number of the shown race, drawn beforehand per lap and driver."""

    def __init__(self, seed: int, total_laps: int, drivers: list[str]) -> None:
        rng = np.random.default_rng([abs(seed), 4099])
        shape = (total_laps + 1, len(drivers))
        self._column = {d: i for i, d in enumerate(drivers)}
        self._lap_noise = rng.normal(size=shape)
        self._pit_noise = rng.normal(size=shape)
        self._passing = rng.random(shape)
        self._failure = rng.random(shape)
        self.flag = rng.random((total_laps + 1, 3))  # what happens, red or not, how long

    def lap_noise(self, lap: int, driver: str) -> float:
        return float(self._lap_noise[lap, self._column[driver]])

    def pit_noise(self, lap: int, driver: str) -> float:
        return float(self._pit_noise[lap, self._column[driver]])

    def failure(self, lap: int, driver: str) -> float:
        return float(self._failure[lap, self._column[driver]])

    def passing(self, lap: int, order: list[str]) -> np.ndarray:
        return self._passing[lap, [self._column[d] for d in order]]
