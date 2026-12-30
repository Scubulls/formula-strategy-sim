# Formula Strategy Sim — Data Schemas and API Contracts

Every processed session is stored in the folder `data/processed/{race_id}/` (e.g. `2022_hungary_R`).

---

## 1. Directory Layout and File Schemas

### `session_meta.json`
| Field | Type | Description |
| :--- | :--- | :--- |
| `race_id` | `string` | Unique identifier (`{year}_{gp_slug}_{session_type}`) |
| `year` | `int` | Season year |
| `gp` | `string` | Grand Prix name |
| `session_type` | `string` | `"R"`, `"Q"`, `"S"`, etc. |
| `event_name` | `string` | Official event name |
| `circuit_name` | `string` | Circuit / location name |
| `total_laps` | `int` | Total number of laps |
| `driver_count` | `int` | Number of drivers |
| `telemetry_hz` | `float` | Resampling frequency (default `2.0`) |
| `rotation_deg` | `float` | Canonical rotation angle of the circuit |
| `bounds` | `object` | `{min_x, max_x, min_y, max_y, width, height, scale}` |
| `session_duration_sec` | `float` | Total length of the telemetry time axis (s) |
| `has_telemetry` | `bool` | Whether the telemetry Parquet file was produced |
| `has_calibration` | `bool` | Whether `calibration.json` was produced |
| `race_date` | `string` (nullable) | UTC start date (`YYYY-MM-DD`) |
| `ingested_at_utc` | `string` | ISO-8601 UTC timestamp |

### `drivers.parquet`
| Column | Type | Description |
| :--- | :--- | :--- |
| `driver` | `string` | 3-letter abbreviation (`VER`, `ALO`, `LEC`) |
| `driver_number` | `string` | Car number |
| `full_name` | `string` | Driver's full name |
| `team` | `string` | Team name |
| `team_color` | `string` | Team colour in `#RRGGBB` format |
| `grid_position` | `int64` (nullable) | Starting position |
| `finish_position` | `int64` (nullable) | Finishing position |
| `status` | `string` | Finish / retirement status |

### `track_geometry.parquet`
| Column | Type | Description |
| :--- | :--- | :--- |
| `point_index` | `int64` | Ordered track point index |
| `x`, `y`, `z` | `float64` | Rotated real metre/coordinate values |
| `distance` | `float64` | Cumulative distance from the start-finish line (m) |
| `norm_x`, `norm_y` | `float64` | Normalised `[0, 1]` coordinate, aspect ratio preserved |
| `sector_hint` | `int64` | Approximate sector (1, 2 or 3) |
| `drs_active` | `bool` | Whether DRS is open on the reference fast lap |

### `corners.parquet`
| Column | Type | Description |
| :--- | :--- | :--- |
| `number` | `int64` | Corner number |
| `letter` | `string` | Sub-letter, if any (`""`, `"A"`, `"B"`) |
| `x`, `y` | `float64` | Rotated corner coordinate |
| `norm_x`, `norm_y` | `float64` | Normalised `[0, 1]` coordinate |
| `distance` | `float64` | Distance from start-finish (m) |
| `angle` | `float64` | Placement angle of the track label |

### `laps.parquet`
| Column | Type | Description |
| :--- | :--- | :--- |
| `Driver` | `string` | Driver code |
| `Team` | `string` | Team name |
| `LapNumber` | `int64` | Lap number |
| `Stint` | `int64` | Stint number |
| `Compound` | `string` | Tyre compound (`SOFT`, `MEDIUM`, `HARD`, `INTERMEDIATE`, `WET`) |
| `TyreLife` | `float64` | Tyre age (laps) |
| `LapTimeSeconds` | `float64` | Lap time (s) |
| `Sector1Seconds`, `Sector2Seconds`, `Sector3Seconds` | `float64` | Sector times (s) |
| `LapStartSeconds` | `float64` | From the start of the session to the start of the lap (s) |
| `Position` | `float64` | Position at the end of the lap |
| `TrackStatus` | `string` | FIA track status code (`"1"`=Green, `"4"`=SC, `"6"`/`"7"`=VSC) |
| `IsPitIn`, `IsPitOut` | `bool` | In-lap/out-lap flags |
| `IsAccurate` | `bool` | FastF1 timing accuracy flag |

### `stints.parquet`
| Column | Type | Description |
| :--- | :--- | :--- |
| `Driver` | `string` | Driver code |
| `Team` | `string` | Team name |
| `Stint` | `int64` | Stint number |
| `Compound` | `string` | Tyre compound |
| `StartLap`, `EndLap`, `LapCount` | `int64` | Stint range and length |
| `StartTyreLife` | `float64` | Tyre age at the start of the stint |

### `telemetry.parquet`
| Column | Type | Description |
| :--- | :--- | :--- |
| `session_time_sec` | `float64` | Uniform time grid (`0, 0.5, 1.0, ...`) |
| `driver` | `string` | Driver code |
| `x`, `y`, `z` | `float64` | Rotated and spline-interpolated position |
| `norm_x`, `norm_y` | `float64` | Normalised `[0, 1]` map position |
| `speed` | `float64` | Car speed (`km/h`, `>= 0`) |
| `rpm` | `float64` | Engine speed |
| `gear` | `int64` | Gear (`0..8`) |
| `throttle` | `float64` | Throttle percentage (`0..100`) |
| `brake` | `int64` | Brake state (`0` or `1`) |
| `drs` | `int64` | Raw DRS status code |
| `drs_active` | `bool` | Whether DRS is open (`drs in {10, 12, 14}`) |

### `weather.parquet` & `race_control.parquet`
- `weather.parquet`: `session_time_sec`, `air_temp`, `track_temp`, `humidity`, `pressure`, `rainfall`, `wind_direction`, `wind_speed`.
- `race_control.parquet`: `session_time_sec`, `lap`, `category`, `message`, `flag`, `scope`, `sector`.

### `weather_radar.json`
Cached Open-Meteo weather grid around the circuit, fetched when the radar is first opened.

### `calibration.json`
The serialised `RaceCalibration` Pydantic model:
- `base_lap_time_sec` (`float`)
- `anchor_compound` (`string`)
- `fuel_effect_sec_per_lap` (`float`)
- `track_evolution_sec_per_lap` (`float`)
- `overtake_delta_sec` (`float`)
- `compounds` (`list[CompoundModel]`)
- `pit_loss` (`PitLossEstimate`)
- `driver_residuals` (`list[DriverPaceResidual]`)
- `fit_metrics` (`CalibrationFitMetrics`: `lap_time_mae_sec`, `lap_time_rmse_sec`, `r2_score`, `clean_lap_count`)

---

## 2. REST API Contract Examples

### `GET /api/v1/races/{race_id}/telemetry/frame?t=120.5`
```json
{
  "race_id": "2022_hungary_R",
  "requested_time_sec": 120.5,
  "actual_time_sec": 120.5,
  "drivers": [
    {
      "driver": "VER",
      "session_time_sec": 120.5,
      "x": 1234.5,
      "y": -567.2,
      "z": 241.0,
      "norm_x": 0.42,
      "norm_y": 0.31,
      "speed": 268.4,
      "rpm": 11420.0,
      "gear": 7,
      "throttle": 100.0,
      "brake": 0,
      "drs": 0,
      "drs_active": false
    }
  ]
}
```

### `GET /api/v1/ai/status`
```json
{
  "available": false,
  "base_url": "http://localhost:11434",
  "model": "qwen2.5:7b",
  "installed_models": [],
  "error": "Ollama server is not reachable"
}
```
