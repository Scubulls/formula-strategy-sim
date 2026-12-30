"""Structured Ollama / OpenAI-compatible tool definitions for the AI Race Engineer.

Golden rule: the LLM never invents lap times, pit losses, or win probabilities;
it must call these tools and ground every explanation in returned numbers.
"""

from __future__ import annotations

from typing import Any

RACE_ENGINEER_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_race_summary",
            "description": (
                "Result of a race: grid, finish, retirements, every pit stop with the position "
                "before and five laps later, and safety car laps."
            ),
            "parameters": {
                "type": "object",
                "properties": {"race_id": {"type": "string"}},
                "required": ["race_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_race_calibration",
            "description": (
                "Fetch calibrated physics parameters (base lap time, compound degradation slopes, "
                "cliff laps, Green/VSC/SC pit-lane loss, driver pace residuals, MAE/RMSE) for a race."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "race_id": {
                        "type": "string",
                        "description": "Canonical race identifier, e.g. '2022_hungary_R'.",
                    }
                },
                "required": ["race_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_drivers",
            "description": (
                "Compare two drivers' clean-lap pace residual, stint strategy, and finishing position "
                "in a given race session."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "race_id": {"type": "string"},
                    "driver_a": {
                        "type": "string",
                        "description": "3-letter driver code, e.g. 'LEC'.",
                    },
                    "driver_b": {
                        "type": "string",
                        "description": "3-letter driver code, e.g. 'VER'.",
                    },
                },
                "required": ["race_id", "driver_a", "driver_b"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_what_if_simulation",
            "description": (
                "Execute a counterfactual race strategy simulation with pit-stop overrides and "
                "Monte Carlo sampling. Returns finish position probabilities and race deltas."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "race_id": {"type": "string"},
                    "driver": {
                        "type": "string",
                        "description": "Target driver code, e.g. 'LEC' or 'HAM'.",
                    },
                    "overrides": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "pit_lap": {"type": "integer", "minimum": 1},
                                "new_compound": {
                                    "type": "string",
                                    "enum": ["SOFT", "MEDIUM", "HARD", "INTERMEDIATE", "WET"],
                                },
                            },
                            "required": ["pit_lap", "new_compound"],
                        },
                    },
                    "full_plan": {
                        "type": "boolean",
                        "description": (
                            "True if overrides are the complete list of stops (empty: no stop at "
                            "all). False changes or adds only the given stops."
                        ),
                    },
                    "reactive_rivals": {
                        "type": "boolean",
                        "description": "Whether rival teams react with undercut/overcut defenses.",
                    },
                    "monte_carlo_runs": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 20000,
                    },
                },
                "required": ["race_id", "driver", "overrides"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "optimize_strategy",
            "description": (
                "Evaluate legal 1-stop and 2-stop compound/pit-lap combinations via Monte Carlo "
                "and return the top 3 strategies for a target driver."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "race_id": {"type": "string"},
                    "driver": {"type": "string", "description": "3-letter driver code, e.g. 'LEC'."},
                    "runs_per_candidate": {"type": "integer", "minimum": 100, "maximum": 2000},
                },
                "required": ["race_id", "driver"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_backtest_report",
            "description": (
                "Run historical zero-override backtest verifying simulator position MAE, "
                "top-10 overlap, winner match, and Physics vs ML lap-time accuracy."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "race_id": {"type": "string"},
                },
                "required": ["race_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather_summary",
            "description": (
                "Get real historical Open-Meteo ERA5 radar conditions and FIA trackside sensor "
                "weather summary (air/track temp, humidity, wind, rain intensity) for a race."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "race_id": {"type": "string"},
                },
                "required": ["race_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_destructors_summary",
            "description": (
                "Get World Destructors' Championship estimated crash & part damage costs "
                "per team and driver for a given season year (2022–2026)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "year": {"type": "integer", "minimum": 2022, "maximum": 2026},
                },
                "required": ["year"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_season_standings",
            "description": (
                "Get WDC driver standings, WCC constructor standings, and teammate H2H stats "
                "from the local multi-season dataset (2022–2026)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "year": {"type": "integer", "minimum": 2022, "maximum": 2026},
                },
                "required": ["year"],
            },
        },
    },
]
