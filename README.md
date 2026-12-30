# Formula Strategy Sim

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Next.js 15](https://img.shields.io/badge/Next.js-15-000000?logo=next.js&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

Replay a real Formula 1 race on your own computer, then change the strategy and see what the simulator expects.
It runs on your own computer, in English and Turkish. An update of the interface is planned next.

![The replay: timing table, track map and weather radar](docs/images/race-center.png)

## The strategy engine

The engine answers two different questions:

- **What if?** Change one driver's stops or tyres and run the race again. You get a plain verdict, the odds before and after (1,000 simulated races, or 5,000) and where the time came from. It uses the whole race, so it explains the past and does not predict.
- **How does it go on?** Start from any lap and simulate the rest, with tyre wear, pit stops, overtaking, retirements and safety cars. It uses only what was known at that lap: the laps so far, qualifying and earlier races.

![A what-if result in the Strategy Lab](docs/images/strategy-lab.png)

*Hungary 2022: Leclerc on Medium instead of Hard tyres on lap 39.*

## Measured accuracy

The second question can be tested, so I tested it on 37 races of 2025 and 2026. The settings were chosen on 2023 and 2024. The table shows by how many places the predicted finishing positions were off on average; lower is better.

| Share of the race already driven | 1% | 10% | 25% | 50% | 75% |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Engine | 2.30 | 2.19 | **1.88** | **1.51** | 1.20 |
| "Everyone holds position" | 2.19 | 2.10 | 2.23 | 1.77 | 1.26 |

Bold means better beyond chance (95%).

**Where it falls short:**

- In the opening laps it is no better than assuming that nobody changes place.
- It is weak in wet races, and the what-if refuses them.
- The what-if has no upper limit on tyre wear, so a plan without stops loses far too much time.
- The test races have been looked at several times. The races of a new season will be the fairer test; `scripts/measure_engine.py` repeats it.

## What else is in the app

- **Replay:** track map, timing table, tyres, weather and race control messages
- **Story:** the whole race on one lap axis, with positions, gaps, stints and key events
- **Battle:** two drivers' fastest laps compared corner by corner
- **Game Mode:** be one driver's race engineer and give orders on pace, pit stops, battery and fuel. How strong the orders are is a game assumption, not a measurement
- **AI race engineer (optional):** ask about the race through a model on your computer (Ollama, Unsloth Studio, LM Studio) or, with your own API key, a cloud service (OpenAI, OpenRouter, Google Gemini). A cloud service receives your questions and may charge for them. Python computes the numbers and the model puts them into words; it can still misread a cause
- **Seasons and costs:** results and standings for 2022–2026, and an editable crash cost ledger based on estimates
- **Live view:** OpenF1 timing. OpenF1 closes free access while a session is running

## Quickstart

You need [uv](https://docs.astral.sh/uv/) and Node.js 20 or newer. uv installs Python 3.12 if it is missing.

**Windows:** run `START.bat`. It installs the packages, downloads the season tables and the 2022 Hungarian Grand Prix, and opens the app.

**macOS and Linux:**

```bash
uv sync --all-packages --python 3.12
uv run --no-sync --python 3.12 f1-pipeline sync-github
uv run --no-sync --python 3.12 f1-pipeline ingest --year 2022 --gp Hungary --session R

# Terminal 1
uv run --no-sync --python 3.12 uvicorn f1_api.main:app --host 127.0.0.1 --port 8000
# Terminal 2
cd apps/web && npm install && npm run dev
```

Then open `http://localhost:3000`. Further races can be imported in the app. The API has no login, so keep it on your own computer.

The app was built and tested on Windows only.

## How this was built

I started this project because I am curious about simulation engines and about racing. I built it with an AI coding assistant, Claude Code. I set the direction, made the product decisions and tried the app as it grew; the AI wrote most of the code and the tests. The project is also my way of showing how I work with AI tools.

## Under the hood

Python 3.12, FastAPI, DuckDB and NumPy for the data and the engine; Next.js, React and TypeScript for the interface.

- [Architecture and race model](docs/ARCHITECTURE.md)
- [Data schemas and API](docs/DATA_SCHEMA.md)
- [Contributing](CONTRIBUTING.md), including the tests

## Data and licences

| Source | Used for | Terms |
| :--- | :--- | :--- |
| [FastF1](https://github.com/theOehrly/Fast-F1) | Timing and telemetry of past races | MIT |
| [OpenF1](https://openf1.org/) | Imported races and the live view | CC BY-NC-SA 4.0, non-commercial use only |
| [formula1-datasets](https://github.com/toUpperCase78/formula1-datasets) | Calendars, results and standings | GPL-3.0 |
| [Open-Meteo](https://open-meteo.com/) (ECMWF ERA5) | Weather radar | CC BY 4.0, free API for non-commercial use |

No race data is stored in this repository; the app downloads it. The cost ledger is inspired by the "World Destructors' Championship" of the r/formula1 community.

The code is under the [MIT License](LICENSE). Details are in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).

This is an unofficial project, not affiliated with Formula One Licensing B.V., the FIA or any team. See [TRADEMARKS.md](TRADEMARKS.md).
