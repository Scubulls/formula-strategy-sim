"""Game-theoretic reactive rival strategist policy for undercut/overcut defense."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RivalDecision:
    action: str  # "STAY_OUT" or "PIT"
    compound: str | None = None
    reason: str = ""


class ReactiveStrategistPolicy:
    """Decides whether a rival team covers an early pit (undercut defense)."""

    def __init__(self, undercut_gap_window_sec: float = 3.8, min_laps_left: int = 8) -> None:
        self.undercut_gap_window_sec = undercut_gap_window_sec
        self.min_laps_left = min_laps_left

    def choose_action(
        self,
        *,
        current_lap: int,
        total_laps: int,
        tyre_age: int,
        current_compound: str,
        used_compounds: set[str],
        available_compounds: list[str],
        opponent_just_pitted: bool,
        gap_to_opponent_sec: float,
    ) -> RivalDecision:
        laps_left = total_laps - current_lap
        if not opponent_just_pitted or laps_left < self.min_laps_left:
            return RivalDecision(action="STAY_OUT")

        if abs(gap_to_opponent_sec) > self.undercut_gap_window_sec:
            return RivalDecision(action="STAY_OUT")

        # Vulnerable to undercut once tyres are at least 10 laps old
        if tyre_age < 10:
            return RivalDecision(action="STAY_OUT")

        # Pick legal replacement compound matching remaining stint distance
        candidates = [c for c in available_compounds if c != current_compound] or list(
            available_compounds
        )
        if len(used_compounds) < 2:
            legal = [c for c in candidates if c not in used_compounds]
            if legal:
                candidates = legal

        if laps_left <= 18 and "SOFT" in candidates:
            chosen = "SOFT"
        elif laps_left <= 28 and "MEDIUM" in candidates:
            chosen = "MEDIUM"
        elif "HARD" in candidates:
            chosen = "HARD"
        else:
            chosen = candidates[0]

        return RivalDecision(
            action="PIT",
            compound=chosen,
            reason=f"Undercut cover on lap {current_lap} -> {chosen} ({laps_left} laps left).",
        )
