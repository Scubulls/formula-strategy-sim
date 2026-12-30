# Third-Party Data Sources & Licenses

Formula Strategy Sim relies exclusively on public, documented open-source libraries and community/scientific APIs. No closed, credential-gated, or scraped broadcasting feeds are used.

## External Data Sources

| Source | Usage | License / Terms |
| :--- | :--- | :--- |
| [FastF1](https://github.com/theOehrly/Fast-F1) | Historical timing, laps, stints, track geometry, and telemetry | MIT License |
| [OpenF1 API](https://openf1.org/) | Live SSE timing tower, team radio clips, and multi-circuit race ingestion | CC BY-NC-SA 4.0; non-commercial use only (rate-limit pacing enforced: `0.45s` interval + TTL cache) |
| [toUpperCase78/formula1-datasets](https://github.com/toUpperCase78/formula1-datasets) | 2022–2026 season calendars, standings, race & qualifying results | GPL-3.0; downloaded at runtime, not redistributed in this repository |
| [Open-Meteo Historical Archive (ECMWF ERA5)](https://open-meteo.com/) | Historical 5×5 spatial weather radar grids (cloud cover, precipitation, wind, pressure) | CC BY 4.0 (free for non-commercial use; commercial license available from Open-Meteo) |

> **Important Note on Destructors' Championship Costs:** Default part unit costs and DNF-seeded damage entries are community-informed *estimates* provided strictly for analytical & interactive spreadsheet modeling. Users may edit every part price and incident quantity inside the app.

The app shows these sources next to the weather radar and the live view, and all of them under Settings.

A fine-tuning dataset exported from the app contains data from these sources, so their terms apply to it too: with OpenF1 data it may only be used non-commercially.

## Fonts

Both are downloaded from Google Fonts when the web app is built, and are not part of this repository.

| Font | Copyright | License |
| :--- | :--- | :--- |
| [Chakra Petch](https://fonts.google.com/specimen/Chakra+Petch) | Copyright 2018 The Chakra Petch Project Authors (https://github.com/m4rc1e/Chakra-Petch.git) | SIL Open Font License 1.1 |
| [JetBrains Mono](https://fonts.google.com/specimen/JetBrains+Mono) | Copyright 2020 The JetBrains Mono Project Authors (https://github.com/JetBrains/JetBrainsMono) | SIL Open Font License 1.1 |

## Core Open-Source Frameworks

- **Python Backend:** FastAPI, Uvicorn, Pydantic v2, DuckDB, Apache Arrow / PyArrow, Pandas, NumPy, SciPy, scikit-learn, httpx, openpyxl
- **Web Frontend:** Next.js 15, React 19, TypeScript, Tailwind CSS, Zustand, Lucide Icons
  - Next.js brings `sharp`, whose `libvips` binaries are under LGPL-3.0-or-later. They are installed from npm and are not part of this repository
- **Local AI Runtime (Optional):** Ollama, LM Studio, llama.cpp, vLLM, or Unsloth Studio (OpenAI-compatible API)
