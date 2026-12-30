# Formula Strategy Sim

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)
![Next.js 15](https://img.shields.io/badge/Next.js-15-000000?logo=next.js&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

**Formula Strategy Sim** is an open-source, broadcast-grade **Formula 1 telemetry replay, real-weather radar, counterfactual strategy simulator, crash cost ledger, and fact-grounded local AI Race Engineer** platform.

It supports both **English (`EN`)** and **Turkish (`TR`)** across the entire web UI and local AI engine, with a one-click `TR | EN` switcher in the top broadcast bar.

> **Core Engineering Principle:** LLMs never invent lap times, pit losses, probabilities, or financial totals. Every number is computed deterministically by `data-pipeline`, `sim-engine`, and `ml-models`; local LLMs (Ollama, Unsloth Studio, LM Studio, vLLM, llama.cpp) receive verified facts via our **Key-Point Dataset Router** to produce crisp, grounded race-engineer briefings.

---

## Key Features

### 1. Race Center (60 FPS Replay + Live OpenF1 SSE)
- **Broadcast Timing Tower** with tyre compounds, tyre age / remaining life `%`, live speeds, and pit duration flash badges.
- **60 FPS HTML5 Canvas Track Map** with real circuit rotation, inferred DRS zones, dashed pit lane (`PIT IN / BOX / EXIT`), deduplicated corner numbers, and smooth collision-free driver tags (`Smart / All / Minimal`).
- **Live Pit Rejoin Ghost Marker:** Projects in real time where the selected driver would rejoin on track after pitting (`CLEAN AIR` vs. rival traffic).
- **Automatic Pit Wall Radio + TTS:** Live race engineer callouts for SC/VSC, Red Flags, rain crossovers, and tyre cliffs — with optional browser voice readout (`en-US` / `tr-TR`).
- **OpenF1 Live Stream (`LIVE OPENF1`):** Rate-limit-protected (`0.45s` pacing + `429` retry + TTL cache) Server-Sent Events timing tower, FIA mini-sectors, weather, race control, and playable team radio clips. OpenF1 closes free access while a session is live; the app then says so and keeps working with downloaded races.

### 2. Real Historical Weather Radar (Open-Meteo ERA5 5×5 Grid + FIA Sensors)
- Fetches real **5×5 spatial meteorological grids (~44 km × 44 km)** around 26 official F1 circuits for the exact race date from the **Open-Meteo ERA5 Historical Archive** (cached permanently per race in `weather_radar.json`).
- Renders bilinearly interpolated cloud cover and Doppler rainfall (`mm/h`) synced with replay playback, hourly scrubbing pills, a 3×3 telemetry grid (`AIR`, `TRACK`, `HUM`, `RAIN`, `CLOUD`, `PRESS`, `WIND`, `DIR`, `GUST / DEW`), and a race-long temperature/rain sparkline.

### 3. Partial-Race Continuation Simulator (Tyre Life • Pit AI • Probabilistic Flags)
- OpenF1 multi-circuit imports often contain 7–8 minutes of telemetry (e.g., Laps 1–6). Click **`CONTINUE`** in the top playback bar to simulate the remainder all the way to the checkered flag with seamless 60 FPS track replay.
- **Calibrated Probabilistic Flags (Never Forced Randomly):** Flags depend on circuit risk tier (Low / Medium / High), real rain intensity multiplier, close-battle traffic density, tyre-cliff cars, and cooldown windows — verified via a transparent **500-run Monte Carlo Flag Audit** (`Clean Green %`, `VSC %`, `SC %`, `Red Flag %`).
- Includes remaining tyre life `%`, FIA mandatory 2-compound rule, SC/VSC opportunistic stops, Red Flag free tyre changes, and automatic wet/dry crossovers.
- **Uses only what was known at the start lap:** laps so far, that weekend's qualifying and earlier races.
- **Game Mode (optional, off by default):** become one driver's race engineer. Order `Push / Normal / Save` and pit stops while the race plays, and see how each order moves the win, podium and points odds. Also manage the battery and spare fuel, with separate rules for 2022–2025 and for 2026, where electric power matters far more. Later events stay hidden until they happen, and a page reload picks the game up again. The strength of these orders is a game assumption, not a measurement.

### 4. Head-to-Head Battle Mode & Corner Driving DNA
- Distance-aligned fastest-lap comparison with full-width synchronized **Speed**, **Throttle**, and **Cumulative Delta Time (`Δt`)** traces + **20-segment Track Dominance** circuit map.
- **Corner-by-Corner Driving DNA Table:** Apex minimum speed, speed delta, braking point, throttle pickup, `ms` delta, and corner winner per turn.

### 5. Strategy Lab (5,000x Monte Carlo + Report Export)
- **Verdict first:** a plain answer to "was this plan better?", odds before and after, and where the time came from (tyres, pit lane, traffic).
- Explains when it cannot answer: wet races are not supported here, and a car that really retired stays out.
- Interactive multi-stop pit schedule editor + **Car Engineering Setup** (aero trim, push mode, fuel load, pit crew delta, track temp offset, custom SC lap injection).
- **Vectorized NumPy Monte Carlo:** 5,000 full races in **under a second**.
- **Tyre Degradation Curve Lab** (calibrated `SOFT / MEDIUM / HARD` curves + cliff lines), **Multi-Team Game Theory Battle**, **Saved Scenario Comparison** (`localStorage`), and 1-click **HTML/PDF & Markdown Engineering Report Export**.

### 6. World Destructors' Championship — Excel Crash & Cost Ledger (`COST LEDGER`)
- Interactive Excel-style season tracker (`2022–2026`) seeded from real DNF/DNS results with 11 editable car parts and customizable FIA budget cap (`$135M`).
- 4 views: **Team & Driver Standings**, **Season × Race Heat Matrix**, **Editable Incidents & Parts Ledger**, and **Part Unit Cost Catalog**.
- Exports styled **5-sheet Excel (`.xlsx`)** and UTF-8 BOM **`.csv`** workbooks. *(Default entries are editable baseline estimates derived from real DNFs.)*

### 7. Multi-Season Analytics Hub (`SEASONS`, 2022–2026)
- Backed by `toUpperCase78/formula1-datasets`: **Circuits & Calendar** (with 1-click OpenF1 importer), **Drivers**, **Constructors**, **Qualifying (Q1/Q2/Q3)**, **Teammate H2H & Start Masters**, **5-axis Circuit DNA Radar SVG**, and **WDC/WCC Championship Monte Carlo Simulator (2,000 runs)**.

### 8. Local AI Race Engineer (Ollama / Unsloth / LM Studio) + Fine-Tune Export
- Live **Settings** modal supporting **Ollama**, **OpenAI-compatible servers** (Unsloth Studio, LM Studio, vLLM, llama.cpp), and **Deterministic Offline Mode**.
- **Key-Point Dataset Router:** Fetches exact verified facts from race calibrations, battle DNA, weather radar, destructors ledger, and season standings in a single grounded prompt (`tools=None` for matched intents) to prevent tool-calling loops on local GGUF models (verified live with `unsloth/gemma-4-12b-it-GGUF`).
- **Race Summary Facts and Game Mode Safety:** Open questions ("why did Ferrari lose?") are answered from the real result, stops and laps led. While a game runs, the engineer only knows the laps driven so far.
- **Dynamic AI Suggestions:** Context-aware quick-prompt chips generated dynamically by your local AI based on the active race, selected drivers, weather, tab, and conversation history (`POST /api/v1/ai/suggestions`).
- **Answers in Your Language:** The model writes directly in the selected language (`TR` or `EN`). A language guard checks each answer; text in the wrong language or script is translated, and if that fails the app's own computed answer is shown.
- **1-Click Unsloth LoRA Dataset Export:** Download a ChatML `.jsonl` training file generated directly from your local telemetry and calibrations (`/api/v1/ai/export-unsloth-dataset`).

### 9. Race Story (`STORY`)
- The whole race on one lap axis: positions, gap to the leader, tyre stints, SC/VSC/red-flag shading and key events. Click a lap to open the replay there.
- The address bar keeps race, tab, driver and lap, so a moment can be shared or reloaded.

---

## Architecture

```mermaid
flowchart LR
    subgraph Sources["Public Data Sources"]
        FF1["FastF1\n(Timing & Telemetry)"]
        OF1["OpenF1 API\n(Live SSE & Radio)"]
        GH["GitHub Datasets\n(2022–2026 Catalog)"]
        OM["Open-Meteo ERA5\n(5×5 Weather Radar)"]
    end

    subgraph Core["Data, Physics & ML Layer"]
        ETL["packages/data-pipeline\n(Python 3.12 + DuckDB + openpyxl)"]
        PQ["Local Lake\n(data/processed, catalog, destructors)"]
        SIM["packages/sim-engine\n(Counterfactual + Continuation + MC)"]
        ML["packages/ml-models\n(Tyre GBDT + Overtake + Policy)"]
        AI["packages/ai-engineer\n(Key-Point Router + Local LLM)"]
    end

    subgraph App["Delivery Layer"]
        API["apps/api\n(FastAPI REST + SSE)"]
        WEB["apps/web\n(Next.js 15 + React 19 + EN/TR)"]
    end

    FF1 --> ETL
    OF1 --> ETL
    GH --> ETL
    OM --> ETL
    ETL --> PQ
    PQ --> API
    PQ --> SIM
    PQ --> ML
    ML --> SIM
    SIM --> API
    AI <--> API
    API <--> WEB
```

---

## Quickstart

### Prerequisites
- **Python 3.12** (pinned via `.python-version`)
- **[uv](https://docs.astral.sh/uv/)**
- **Node.js 20+** and `npm`

### Windows PowerShell (One Command)
```powershell
# Install Python workspace + sync 2022–2026 catalog + install web deps
uv sync --all-packages --python 3.12
uv run --no-sync --python 3.12 f1-pipeline sync-github
cd apps/web; npm install; cd ../..

# Launch FastAPI (:8000) + Next.js (:3000) together
.\scripts\dev.ps1
```

### macOS / Linux
```bash
uv sync --all-packages --python 3.12
uv run --no-sync --python 3.12 f1-pipeline sync-github
uv run --no-sync --python 3.12 f1-pipeline ingest --year 2022 --gp Hungary --session R

# Terminal 1 — FastAPI backend
uv run --no-sync --python 3.12 uvicorn f1_api.main:app --reload --port 8000

# Terminal 2 — Next.js frontend
cd apps/web && npm install && npm run dev
```

- **Web App:** `http://localhost:3000`
- **Swagger API Docs:** `http://127.0.0.1:8000/docs`

### Running Tests & Lint
```bash
uv run --no-sync --python 3.12 ruff check .
uv run --no-sync --python 3.12 pytest -v
cd apps/web && npx tsc --noEmit
```

---

## How This Was Built

I built this project with an AI coding assistant, Claude Code. I set the direction, made the product decisions and tried the app as it grew; the AI wrote most of the code and the tests. The project is also my way of showing how I work with AI tools.

The simulator was checked against real races that were not used to choose its settings. The results are below, including where it falls short.

---

## Measured Accuracy

**Blind test of the continuation simulator** (37 races of 2025–2026; the engine sees only laps up to the start point, that weekend's qualifying and earlier races). Mean finishing-position error, lower is better:

| Race distance at the start | 1% | 10% | 25% | 50% | 75% |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Engine | 2.30 | 2.19 | **1.88** | **1.51** | 1.20 |
| "Everyone holds position" | 2.19 | 2.10 | 2.23 | 1.77 | 1.26 |

Bold means better beyond chance (95%). In the opening laps the engine is **not** better than assuming nobody changes place. The engine was tuned on 2023–2024, but the 2025–2026 races have been looked at several times, so new races will be the fairer test. Repeat it with `scripts/measure_engine.py`.

**2022 Hungary (`2022_hungary_R`), what-if engine:**

- Replay of the real strategies: mean position error `1.1`, winner right, all of the top 10 right. This uses the full race, so it is a consistency check, not a forecast.
- Lap-time model: error `0.50 s` (`R² = 0.55`); gradient boosting in cross-validation: `0.48 s` (`R² = 0.68`).
- Leclerc on lap 39 without the Hard tyre, his other stops kept (5,000 runs): win chance `6.7%` → `33.6%`, with Soft or Medium alike. Better odds, but still not the favourite.

---

## Data Sources, APIs & Acknowledgements

Formula Strategy Sim is made possible by the following public datasets, open APIs, scientific weather archives, and community projects. We gratefully acknowledge their maintainers and contributors:

| Source / Project | How It Is Used in Formula Strategy Sim | License / Terms |
| :--- | :--- | :--- |
| **[FastF1](https://github.com/theOehrly/Fast-F1)** | Historical timing, laps, stints, track geometry, corners, and high-frequency telemetry | MIT License |
| **[OpenF1 API](https://openf1.org/)** | Live SSE timing tower, FIA mini-sectors, race control, playable team radio clips, and multi-circuit race ingestion | CC BY-NC-SA 4.0; non-commercial use only (`0.45s` pacing + `429` retry + TTL cache) |
| **[toUpperCase78/formula1-datasets](https://github.com/toUpperCase78/formula1-datasets)** | Multi-season (`2022–2026`) race calendars, standings, race results, and qualifying (`Q1/Q2/Q3`) datasets | GPL-3.0; downloaded at runtime, not redistributed in this repository |
| **[Open-Meteo Historical Weather API & ECMWF ERA5](https://open-meteo.com/)** | Historical 5×5 spatial weather radar grids (cloud cover, precipitation, wind, pressure, temperature) around 26 F1 circuits | CC BY 4.0 (free for non-commercial use; Copernicus Climate Change Service / ECMWF ERA5 reanalysis) |
| **Optional Local AI Runtimes:** [Ollama](https://ollama.com/) • [Unsloth](https://unsloth.ai/) • [LM Studio](https://lmstudio.ai/) | Local LLM inference for the Race Engineer drawer and OpenAI-compatible GGUF serving (plus ChatML LoRA dataset export) | Respective upstream licenses |

> **Community Inspiration — World Destructors' Championship:** The interactive crash & part-cost ledger is inspired by the `r/formula1` community's long-running "World Destructors' Championship" spreadsheet tradition. Default part unit costs and DNF-seeded incidents are editable baseline *estimates* intended purely for interactive modeling — not official FIA or team financial disclosures.

### Project Licenses & Documentation

- **Code License:** [MIT License](LICENSE)
- **Third-Party Licenses & Attribution Details:** [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)
- **Trademark Notice:** [TRADEMARKS.md](TRADEMARKS.md)
- **Contributing Guide:** [CONTRIBUTING.md](CONTRIBUTING.md)
- **Architecture & Data Schema:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) • [docs/DATA_SCHEMA.md](docs/DATA_SCHEMA.md)

> Formula Strategy Sim is an unofficial, independent open-source project and is not affiliated with Formula One Licensing B.V., the FIA, or any F1 team.
