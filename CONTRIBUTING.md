# Contributing to Formula Strategy Sim

Thank you for your interest in contributing to **Formula Strategy Sim**! This guide covers local setup, code style, testing, and pull request guidelines.

## Prerequisites

- **Python 3.12** (pinned in `.python-version`; Python 3.13+ may lack wheels for scientific packages)
- **[uv](https://docs.astral.sh/uv/)** package manager
- **Node.js 20+** and `npm`
- *(Optional)* Local AI server: [Ollama](https://ollama.com/), [LM Studio](https://lmstudio.ai/), or [Unsloth Studio](https://unsloth.ai/)

## Local Setup

```bash
# 1. Install all Python workspace packages (Python 3.12)
uv sync --all-packages --python 3.12

# 2. Sync 2022–2026 multi-season catalog datasets
uv run --no-sync --python 3.12 f1-pipeline sync-github

# 3. Install frontend dependencies
cd apps/web && npm install
```

On Windows PowerShell, start both backend and frontend together with:

```powershell
.\scripts\dev.ps1
```

## Verification Before Opening a PR

Please make sure all three checks pass cleanly:

```bash
# Python lint (ruff)
uv run --no-sync --python 3.12 ruff check .

# Full Python test suite
uv run --no-sync --python 3.12 pytest -v

# Frontend TypeScript check
cd apps/web && npx tsc --noEmit
```

## Coding & Architecture Standards

- **Zero-Hallucination AI:** Local LLMs must never invent lap times, pit losses, probabilities, or financial totals. Always expose calculations as structured data in `packages/data-pipeline`, `packages/sim-engine`, or `packages/ml-models` and feed them via the Key-Point Dataset Router / tool layer.
- **Bilingual UI (EN/TR):** User-facing strings should support both English and Turkish using `useI18n()` / `pick(tr, en)` in `apps/web/src/lib/i18n.ts`.
- **Secrets Hygiene:** Never commit `.env`, `data/ai_settings.json`, API keys, or large cached Parquet files.

## License

By contributing to this repository, you agree that your contributions will be licensed under the [MIT License](LICENSE).
