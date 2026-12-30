"""Optional game mode on top of the race continuation: the user runs one driver's race.

The client sends every order again with each call, together with the same start lap and seed. All
luck is therefore drawn beforehand per lap and driver: an order changes what follows from it, but
neither the laps before it nor the dice of the laps after it.

Fuel and battery follow from the orders alone: public data holds neither. Flags do not change them.

The sizes of the pace, fuel and battery orders are GAME ASSUMPTIONS, not measurements.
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


@dataclass(frozen=True)
class EnergyRules:
    """What fuel and battery orders do in one era of the power unit rules."""

    battery_pct_per_lap: float  # charge moved by one lap of deploying or harvesting
    deploy_sec: float  # lap time against balanced use
    harvest_sec: float
    rich_sec: float
    lean_sec: float


# From the rules: a 4 MJ battery in both eras, and an electric motor of 120 kW until 2025 against
# 350 kW from 2026. One lap moves 0.5 MJ. The times are assumptions: electric power is worth more
# from 2026 and the engine less, and saving always costs more than spending it gives back, so the
# gain is in choosing when.
ENERGY_UNTIL_2025 = EnergyRules(12.5, -0.15, 0.17, rich_sec=-0.12, lean_sec=0.15)
ENERGY_FROM_2026 = EnergyRules(12.5, -0.40, 0.45, rich_sec=-0.08, lean_sec=0.11)
START_BATTERY_PCT = 50.0
START_FUEL_LAPS = 0.5  # more than needed to finish, when the user takes over
MAX_FUEL_LAPS = 2.0
FUEL_STEP_LAPS = 0.05


def energy_rules(year: int) -> EnergyRules:
    return ENERGY_FROM_2026 if year >= 2026 else ENERGY_UNTIL_2025


@dataclass(frozen=True)
class EnergyLap:
    """What was really done on a lap, and what is left after it."""

    fuel: str
    battery: str
    fuel_laps: float
    battery_pct: float
    lap_time_sec: float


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

    def __init__(self, request: GameRequest, from_lap: int, total_laps: int, year: int) -> None:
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
        self._energy = self._run_energy(request, from_lap, total_laps, energy_rules(year))

    def _run_energy(
        self, request: GameRequest, from_lap: int, total_laps: int, rules: EnergyRules
    ) -> dict[int, EnergyLap]:
        """Lap by lap, so an order never changes the laps before it. An order that cannot be
        followed (nothing left, or no room for more) falls back to normal use."""
        fuel_orders = {o.lap: o.fuel for o in request.orders if o.fuel is not None}
        battery_orders = {o.lap: o.battery for o in request.orders if o.battery is not None}
        fuel_want = battery_want = "normal"
        fuel_ok = battery_ok = True
        fuel_steps, charge = round(START_FUEL_LAPS / FUEL_STEP_LAPS), START_BATTERY_PCT
        max_steps = round(MAX_FUEL_LAPS / FUEL_STEP_LAPS)
        laps: dict[int, EnergyLap] = {}
        for lap in range(min([from_lap + 1, *fuel_orders, *battery_orders]), total_laps + 1):
            if lap in fuel_orders:
                fuel_want, fuel_ok = fuel_orders[lap], True
            if lap in battery_orders:
                battery_want, battery_ok = battery_orders[lap], True
            if lap <= from_lap:
                continue
            fuel, battery = fuel_want, battery_want
            seconds = 0.0
            if (fuel == "rich" and fuel_steps < 1) or (fuel == "lean" and fuel_steps >= max_steps):
                if fuel_ok:
                    self.warn("fuel_empty" if fuel == "rich" else "fuel_full", lap)
                fuel, fuel_ok = "normal", False
            if (battery == "deploy" and charge < rules.battery_pct_per_lap) or (
                battery == "harvest" and charge > 100.0 - rules.battery_pct_per_lap
            ):
                if battery_ok:
                    self.warn("battery_empty" if battery == "deploy" else "battery_full", lap)
                battery, battery_ok = "normal", False
            if fuel != "normal":
                fuel_steps += -1 if fuel == "rich" else 1
                seconds += rules.rich_sec if fuel == "rich" else rules.lean_sec
            if battery != "normal":
                sign = -1.0 if battery == "deploy" else 1.0
                charge += sign * rules.battery_pct_per_lap
                seconds += rules.deploy_sec if battery == "deploy" else rules.harvest_sec
            laps[lap] = EnergyLap(
                fuel, battery, round(fuel_steps * FUEL_STEP_LAPS, 2), charge, seconds
            )
        return laps

    def energy(self, lap: int) -> EnergyLap:
        return self._energy[lap]

    def lap_time(self, lap: int) -> float:
        """Seconds the orders add to this lap, before tyre wear."""
        return self.order(lap).lap_time_sec + self._energy[lap].lap_time_sec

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
