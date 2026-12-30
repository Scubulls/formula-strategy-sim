# Formula Strategy Sim

Everything written in the repository is in English: documents, file names, comments, script messages. The app itself stays bilingual (TR/EN).
F1 telemetry replay, strategy simulation and a local AI race engineer.

## Layout
- `packages/`: data-pipeline, sim-engine, ml-models, ai-engineer (Python 3.12, uv workspace)
- `apps/api`: FastAPI, port 8000. `apps/web`: Next.js 15, port 3000
- `data/`: downloaded data, not in git

## Commands (Windows PowerShell 5.1: no `&&`, use `;`)
```powershell
uv sync --all-packages --python 3.12          # --all-packages is required
uv run --no-sync --python 3.12 f1-pipeline sync-github
uv run --no-sync --python 3.12 f1-pipeline ingest --year 2022 --gp Hungary --session R
uv run --no-sync --python 3.12 f1-pipeline learn-history   # writes race summaries to race_history.json
uv run --no-sync --python 3.12 uvicorn f1_api.main:app --host 127.0.0.1 --port 8000
cd apps/web; npm install; npm run dev
# Checks
uv run --no-sync --python 3.12 ruff check .
uv run --no-sync --python 3.12 pytest -q -rs
cd apps/web; npx tsc --noEmit
```
`START.bat` installs, downloads data and starts everything in one go. Stop a running uvicorn before `uv sync`.
While `next dev` runs, do not delete the `.next` folder and do not run `npm run build`.

## Status (2026-12-31)
The former names are ApexPulse F1 and F1 Strategy Sim; the browser storage keys (`apexpulse_*`) keep the old name so that no user data is lost.
Season tables (2022–2026) are in `data/catalog/`.

### Simulation engine (`packages/sim-engine`)
- `simulator.py` (what-if), `monte_carlo.py` (what-if odds), `optimizer.py`, `continuation.py` (Continue Sim), `game.py` (Game Mode)
  Shared rules: `racecraft.py` (overtaking), `pit_plan.py`, `retirement.py`
- What-if uses the whole race. Given the real plan unchanged, no driver's result may change; a car that really retired does not come back; a wet race raises `WetRaceError` (422 `wet_race`)
- The SC/VSC pit loss excludes the time everyone loses by slowing down, and can never cost more than a normal stop
- Continue Sim uses only the laps up to the start lap, the qualifying laps and earlier races. Never leak the rest of the race into the prediction
- Game Mode is off by default; while off, results must stay bit-identical. An order cannot change laps before it; the interface must not reveal the future. The strength of pace, battery and fuel is a game assumption, not a measurement
- Battery and fuel (`game.py`, `EnergyRules`) depend only on orders and are not affected by flags. 2022–2025 and 2026 are separate:
  the electric motor went from 120 kW to 350 kW, the battery is 4 MJ. Saving must cost more than spending gains
- `data/processed/race_history.json`: summaries of 93 races, not in git. If deleted, Continue Sim learns only from the downloaded races
- `replay_fill.py`: works out car positions from lap times where there is no telemetry (`estimated: true`)
- `race_story.py`: Story data; corrects pit/tyre records against the pit exit laps while reading them
- Every sentence Python writes for the user exists in two languages: `Text(tr, en)` in the engine (`text.py`), `_tr`/`_en` fields in the API. `tests/test_english_texts.py` catches missing English

The settings were chosen on 2023–2024 and measured on 37 races of 2025–2026 (mean position error):

| Share of the race | 1% | 10% | 25% | 50% | 75% |
|---|---|---|---|---|---|
| Engine | 2.30 | 2.19 | 1.88 | 1.51 | 1.20 |
| Everyone holds position | 2.19 | 2.10 | 2.23 | 1.77 | 1.26 |

2025–2026 has been looked at several times; do not retune the engine on the same races. The clean test is the races of a new season:
```powershell
uv run --no-sync --python 3.12 f1-pipeline sync-github --years 2027 --force      # qualifying times
uv run --no-sync --python 3.12 python scripts/measure_engine.py download --year 2027
uv run --no-sync --python 3.12 python scripts/measure_engine.py measure --years 2027 --save data/measure/2027.csv
```
`sync-github` only knows 2022–2026 for now; for a new season add its file names to `github_datasets.py`.

### AI engineer (`packages/ai-engineer`)
- Connected to Unsloth Studio (`http://127.0.0.1:8888/v1`, Gemma 4 12B) through Settings. The key is only in `data/ai_settings.json`; an empty key keeps the saved one, but only for the same server
- `ollama_client.py` switches the model's thinking off (`chat_template_kwargs`) and limits the answer; with thinking on, one answer took over 4 minutes
- `orchestrator.py`: facts are computed first and go to the model rounded, with directions in words (`_for_model`). If the model fails, the computed answer is sent and the panel says so
- `game_chat.py`: during a game the chat gets only what the web app sends (`gameChat` in `page.tsx`), no tools and no race name, so it cannot reveal the result
- Cloud services (`openai_compatible` with a public address, `is_cloud_url`): https only, no thinking switch, no model chosen for the user, and the suggestions stay computed so that nothing costs money unasked. `model_errors.py` turns failures into a sentence in both languages; never pass on the service's own message, it can repeat the key. Only tried with a pretend service, not with a real key
- Small models still misread causes now and then; let Python count and sort, never the model

### Interface (`apps/web/src`)
- `lib/useTelemetryBuffer.ts`: replay buffer; the most recently requested moment wins, answers for an old race are dropped
- `lib/liveFrame.ts`: the cars at the exact moment, outside React. The map draws from it on every frame and the speed dial about 30 times a second;
  all other panels follow through page state every 100 ms (`PANEL_INTERVAL_MS` in `page.tsx`). Do not put per-frame values back into page state
- `lib/continuationReplay.ts`: the simulated cars. A car joins as it crosses the line; until then the map shows its measured position (`carsStillToJoin`, `lib/telemetrySample.ts`)
- `lib/openf1Error.ts`: a sentence in both languages for each OpenF1 error code of the API. `components/ImportProgress.tsx`: import step, percentage and time left
- `lib/urlState.ts`: race, tab, driver and lap in the address bar
- `components/RaceStoryView.tsx` + `charts/`: Story. `charts/StrategyVerdict.tsx`: strategy verdict card
- `components/GamePanel.tsx`, `lib/gameMode.ts`, `lib/gameSession.ts`: Game Mode. `lib/gameSave.ts`: reopens the game after a page reload (`sessionStorage`)
- Below 1024 pixels Race Center is a single column with the map fixed at the top

### Known gaps
- In the opening laps the engine is no better than "everyone holds position"; it is weak in wet races
- Continue Sim started at exactly lap 67 of Hungary 2022 brings the retired BOT back (7 similar cases in 80 races; `continuation.py`)
- What-if has no upper limit on tyre wear: a Soft plan without stops loses more than 900 seconds
- Throttle, brake and gear are approximate at estimated positions; Battle compares only laps with real telemetry
- OpenF1 closes free access while an F1 session is live. The app says so (HTTP 401/403 → `openf1_restricted`), but this was only tried with a simulated refusal, never during a real session
- `npm audit`: 2 findings in postcss, which comes through Next
- During safety car laps the battery does not charge and no fuel is saved (a game simplification)
- Not tried: use on a real phone (only checked at a 375x812 browser size), `START.bat` on a computer with nothing installed

## Next up
1. When races of a new season arrive, test the engine with `scripts/measure_engine.py` without touching its settings

## Rules
- Do not delete files or folders and do not `git push` without the user's approval
- Do not write API keys into code, commits or output (`data/ai_settings.json` must stay out of git)
- Do not add third-party F1 data to the repository
