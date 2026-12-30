# Formula Strategy Sim — Architecture

How the parts fit together and which rules the simulations follow. File formats are in [DATA_SCHEMA.md](DATA_SCHEMA.md); measured accuracy is in the [README](../README.md#measured-accuracy).

---

## 1. Data Flow

1. **Collection (`packages/data-pipeline`)**
   - **FastF1:** timing, telemetry, positions, corners and circuit rotation.
   - **OpenF1:** import of further races, and the live session view with team radio.
   - **formula1-datasets (GitHub):** season calendars, results, standings and qualifying for 2022–2026.
   - **Open-Meteo ERA5:** historical weather around the circuit.
2. **Storage (`data/`, not in git)**
   - One folder per race in `data/processed/{race_id}/`, season tables in `data/catalog/`.
   - Tables are **Parquet** files, read through an in-memory **DuckDB** connection.
3. **API (`apps/api`)**
   - **FastAPI**, REST with JSON. Live sessions are streamed as Server-Sent Events.
4. **Interface (`apps/web`)**
   - Next.js 15, React 19, TypeScript and Tailwind CSS, with Canvas for the track map and SVG for charts.

Where a race has no telemetry, `replay_fill.py` works out car positions from lap and sector times and marks them `estimated`.

---

## 2. Race Model

### 2.1 Lap time

A driver's time on lap $l$ is the sum of these parts:

$$T_{\text{lap}}(l) = T_{\text{base}} + \Delta_{\text{fuel}}(l) + \Delta_{\text{tyre}}(c, a) + \Delta_{\text{track}}(l) + \Delta_{\text{traffic}}(l) + \Delta_{\text{pit}}(l) + \Delta_{\text{driver/car}} + \varepsilon$$

- **Fuel:** fixed at `0.055 s/lap`, `(total_laps - l) * 0.055`, so that it cannot be confused with track evolution.
- **Tyre**, for compound $c$ at age $a$:
  $$\Delta_{\text{tyre}}(c, a) = b_c + d_{1,c} \cdot (a - 1) + d_{2,c} \cdot \max(0, a - a_{\text{cliff}, c})^2$$
  where $b_c$ is the pace difference to the anchor compound, $d_{1,c} \ge 0$ the wear per lap and $d_{2,c} \ge 0$ the cliff at the end of the tyre's life.
- **Track evolution:** the pace gained as rubber builds up.
- **Pit loss:** the median of the race's own stops. Defaults without enough stops: `21.5 s` green, `13.5 s` VSC, `10.5 s` SC.

### 2.2 Calibration (`calibration.py`)

- Uses clean green-flag laps only: no lap 1, no in-laps or out-laps, no laps slower than 107% of the driver's median.
- `scipy.optimize.least_squares` with `soft_l1` loss fits driver pace, compound offsets, wear, cliff and track evolution together.
- The result and its error (`fit_metrics`) go to `calibration.json`.

### 2.3 Following and passing (`racecraft.py`)

Shared by every simulation. A car within `1.2 s` of the one ahead may pass; the chance depends on its pace advantage, the gap and the circuit's `overtake_delta_sec`. The coefficients were fitted on 15 dry races (3,470 laps, 434 passes).

---

## 3. Simulations (`packages/sim-engine`)

| Module | Question it answers |
| :--- | :--- |
| `simulator.py` | What if this driver had used another strategy? Uses the whole race |
| `monte_carlo.py` | How likely is each result of that strategy? Vectorised NumPy, 5,000 runs |
| `optimizer.py` | Which strategies are best for this driver? |
| `continuation.py` | How does the race go on from lap N? Uses only what was known at that lap |
| `game.py` | The same, with the user's pace, battery, fuel and pit orders for one car |
| `backtest.py` | How close does a replay of the real strategies come to the real result? |

Rules that must hold:

- The real plan, given back unchanged, leaves every driver's result unchanged.
- A car that really retired does not come back in a what-if.
- What-if and the optimizer refuse wet races.
- `continuation.py` never uses laps after its start lap.
- With Game Mode off, results are identical to those without it, and an order cannot change laps before it.

---

## 4. Models and the AI Engineer

### 4.1 Models (`packages/ml-models`)
- `MLTyreDegradationModel`: gradient boosting (scikit-learn) on compound, tyre age, lap, driver and track temperature. The backtest compares it with the calibrated model.
- `ReactiveStrategistPolicy`: rules by which a rival answers an early stop in a what-if.
- `MLOvertakeModel`: a logistic model for passes. The simulations use `racecraft.py` instead.

### 4.2 Race engineer (`packages/ai-engineer`)
- Works with **Ollama**, any **OpenAI-compatible** server on the same computer or in the cloud, or offline with fixed texts.
- With a cloud service only a question sends race data; the suggested questions are then computed by the app.
- The language model never invents lap times, pit losses or odds. It gets them from tools that read stored data or run the simulations (`tools.py`).
- Without a model the rest of the app keeps working; `/api/v1/ai/status` then answers `available: false`.

---

## 5. Interface

- **Replay:** the cars' exact positions live outside React (`lib/liveFrame.ts`). The map draws them on every screen frame, the speed dial follows about 30 times a second and all other panels 10 times a second.
- **Track map:** the still part (track, pit lane, corner numbers) is drawn once and reused; cars, trails and labels are drawn on top. Labels push each other apart so they do not overlap.
- **No spoilers:** Race Center panels show only what was known at the replay's current moment. In Game Mode the clock cannot be moved past the point already played.
- **Languages:** texts exist in Turkish and English, in the interface and in the API; only the rival reactions of a what-if are English alone.
