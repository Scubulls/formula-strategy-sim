"""Zero-hallucination AI Race Engineer orchestrator (Key-Point Dataset Router + Local LLM)."""

from __future__ import annotations

import contextlib
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from f1_ai_engineer.game_chat import (
    GAME_PROMPT,
    GameContext,
    game_facts,
    game_reply,
    game_suggestions,
)
from f1_ai_engineer.model_errors import problem_code, sentences
from f1_ai_engineer.ollama_client import (
    OllamaClient,
    OllamaHealth,
    is_cloud_url,
    strip_thought_tags,
)
from f1_ai_engineer.tools import RACE_ENGINEER_TOOLS
from f1_data_pipeline import (
    DestructorsLedgerStore,
    GitHubDatasetStore,
    RaceStore,
    add_english_radar_text,
)
from f1_sim_engine import (
    CounterfactualRaceSimulator,
    DriverStrategyOverride,
    RetiredDriverError,
    SimulationResponse,
    StrategyOverride,
    WetRaceError,
    build_race_baseline,
    optimize_driver_strategy,
    run_historical_backtest,
)

logger = logging.getLogger(__name__)

DRIVER_NAME_MAP: dict[str, str] = {
    "verstappen": "VER",
    "max": "VER",
    "leclerc": "LEC",
    "charles": "LEC",
    "hamilton": "HAM",
    "lewis": "HAM",
    "russell": "RUS",
    "george": "RUS",
    "antonelli": "ANT",
    "kimi": "ANT",
    "sainz": "SAI",
    "carlos": "SAI",
    "perez": "PER",
    "checo": "PER",
    "norris": "NOR",
    "lando": "NOR",
    "alonso": "ALO",
    "fernando": "ALO",
    "ocon": "OCO",
    "piastri": "PIA",
    "vettel": "VET",
    "stroll": "STR",
    "gasly": "GAS",
    "tsunoda": "TSU",
    "albon": "ALB",
    "bottas": "BOT",
    "zhou": "ZHO",
    "ricciardo": "RIC",
    "magnussen": "MAG",
    "schumacher": "MSC",
    "latifi": "LAT",
    "hulkenberg": "HUL",
    "bearman": "BEA",
    "hadjar": "HAD",
    "bortoleto": "BOR",
    "lawson": "LAW",
    "colapinto": "COL",
    "lindblad": "LIN",
    "doohan": "DOO",
    "sargeant": "SAR",
}

COMPOUND_KEYWORDS: list[tuple[str, str]] = [
    ("soft", "SOFT"),
    ("yumuşak", "SOFT"),
    ("yumusak", "SOFT"),
    ("medium", "MEDIUM"),
    ("orta", "MEDIUM"),
    ("hard", "HARD"),
    ("sert", "HARD"),
    ("inter", "INTERMEDIATE"),
    ("wet", "WET"),
]

SYSTEM_PROMPT_EN = (
    "Senior F1 Race Engineer. Use ONLY the provided JSON facts; never invent numbers. "
    "If the facts do not answer the question, say so. Lower lap times and pace residuals are faster. "
    "Only name a cause that a fact shows; laps_led 0 means the driver never led. "
    "Never repeat JSON key names. "
    "Keep it to 2-5 short sentences or bullets, no markdown ** or backticks."
)
SYSTEM_PROMPT = SYSTEM_PROMPT_EN
_REPLY_IN = {
    "tr": "Reply in natural Turkish. Keep driver codes, and use these words: "
    "stop = pit, lap = tur, tyre = lastik, compound = lastik tipi, safety car = güvenlik aracı.",
    "en": "Reply in plain English.",
}


def _prompt(base: str, language: str) -> str:
    return f"{base} {_REPLY_IN[language]}"


_NO_STOP_RE = re.compile(
    r"pit(?:e|s)?\s*(?:stop\s*)?(?:yapma|girme|atma)|pitsiz|(?:no|without|zero|0)[\s-]*(?:pit|stop)|never\s+pit"
    r"|(?:not|n't)\s+pit"
)

_FOREIGN_SCRIPT_RE = re.compile(
    r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af\u0400-\u04ff\u0600-\u06ff]"
)
_TR_DIACRITIC_RE = re.compile(r"[çğıöşüÇĞİÖŞÜ]")
_TR_WORDS = {
    "ve", "ile", "için", "tur", "yarış", "sıra", "hız", "lastik", "fark",
    "takım", "maliyet", "olasılığı", "bitirdi", "kıyas", "hazır", "özet",
    "podyum", "kazanma", "hasar", "yağış", "durumu", "sonucu", "olarak",
}
_EN_WORDS = {
    "the", "and", "for", "with", "finished", "strategy", "faster", "pace",
    "lap", "race", "team", "cost", "rain", "optimal", "podium", "win",
    "damage", "gap", "highest", "lowest", "probability", "expected", "compare",
    "ahead", "behind", "pit", "compound", "weather", "result", "summary",
}


def detect_language_issue(text: str, target_lang: str) -> str | None:
    """Detect CJK/foreign script leakage or wrong language relative to target_lang ('tr' | 'en')."""
    if not text or not text.strip():
        return "empty"
    if _FOREIGN_SCRIPT_RE.search(text):
        return "foreign_script"

    tokens = set(re.findall(r"[a-zA-ZçğıöşüÇĞİÖŞÜ]+", text.lower()))
    tr_hits = len(tokens & _TR_WORDS)
    en_hits = len(tokens & _EN_WORDS)
    tr_chars = len(_TR_DIACRITIC_RE.findall(text))

    if target_lang == "tr":
        if (en_hits >= 2 and tr_chars == 0 and tr_hits == 0) or (en_hits >= tr_hits + 2 and tr_chars <= 1):
            return "needs_tr"
    elif target_lang == "en" and (tr_chars >= 2 or (tr_hits >= 2 and tr_hits > en_hits)):
        return "needs_en"
    return None


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    race_id: str
    message: str
    language: str = Field(default="tr", pattern="^(tr|en)$")
    selected_driver: str | None = None
    history: list[ChatMessage] = Field(default_factory=list)
    # Set while a game is running: then nothing beyond it may be used
    game: GameContext | None = None


class ChatMetric(BaseModel):
    label: str
    value: str
    tone: str = "neutral"  # "good" | "warn" | "neutral"


class ToolCallAudit(BaseModel):
    name: str
    arguments: dict[str, Any]
    summary: str


class ChatResponse(BaseModel):
    reply: str
    mode: str  # "ollama" | "openai_compatible" | "deterministic_offline"
    model: str
    metrics: list[ChatMetric] = Field(default_factory=list)
    tool_calls: list[ToolCallAudit] = Field(default_factory=list)
    attached_simulation: SimulationResponse | None = None
    # Why the model gave no answer, in the user's language
    model_problem: str | None = None


def _in_language(pair: tuple[str, str], language: str) -> str:
    return pair[1] if language == "en" else pair[0]


def _cloud_problem(health: OllamaHealth, language: str) -> str | None:
    """A cloud service the user set up on purpose should not fail silently."""
    if health.cloud and not health.available and health.error:
        return _in_language((health.error, health.error_en or health.error), language)
    if health.cloud and not health.model_installed:
        return _in_language(sentences("missing"), language)
    return None


class SuggestionsRequest(BaseModel):
    race_id: str
    language: str = Field(default="tr", pattern="^(tr|en)$")
    selected_driver: str | None = None
    active_tab: str = "tracker"
    history: list[ChatMessage] = Field(default_factory=list)
    force_refresh: bool = False
    game: GameContext | None = None


class SuggestionsResponse(BaseModel):
    suggestions: list[str]
    source: str  # "ollama" | "openai_compatible" | "deterministic_offline"
    model: str


def _parse_suggestions_list(raw_text: str, limit: int = 4) -> list[str]:
    """Robustly extract up to `limit` short questions from JSON arrays or bulleted LLM outputs."""
    cleaned = _clean_reply(raw_text)
    if not cleaned:
        return []

    candidates: list[str] = []
    # Strip markdown ```json ... ``` fences if present
    unfenced = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned.strip(), flags=re.IGNORECASE | re.DOTALL)
    # Try direct JSON array extraction
    m_arr = re.search(r"\[.*\]", unfenced, flags=re.DOTALL)
    if m_arr:
        try:
            parsed = json.loads(m_arr.group(0))
            if isinstance(parsed, list):
                candidates = [str(item).strip() for item in parsed if isinstance(item, (str, int, float))]
        except json.JSONDecodeError:
            candidates = []

    if not candidates:
        for line in unfenced.splitlines():
            ln = line.strip()
            ln = re.sub(r"^(?:[-*•]|\d+[.)])\s*", "", ln).strip().strip('"').strip("'")
            if ln:
                candidates.append(ln)

    out: list[str] = []
    seen: set[str] = set()
    for item in candidates:
        norm = " ".join(item.replace('"', "").split()).strip()
        if len(norm) < 8 or len(norm) > 95:
            continue
        low = norm.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(norm)
        if len(out) >= limit:
            break
    return out


def _build_race_aware_fallback_suggestions(
    *,
    race_id: str,
    language: str,
    selected_driver: str,
    rival_driver: str,
    year: int,
    has_rain: bool,
    active_tab: str,
) -> list[str]:
    """Generate dynamic race-specific prompt chips when offline or LLM fails."""
    is_en = language == "en"
    drv = selected_driver
    riv = rival_driver if rival_driver != drv else ("VER" if drv != "VER" else "LEC")
    if is_en:
        items = [
            f"Find the best strategy for {drv}",
            f"Compare {drv} vs {riv}",
            (
                f"How did rain affect {year} {race_id.split('_')[1].title()} pit stops?"
                if has_rain
                else f"What was the weather and wind risk in {year}?"
            ),
        ]
        if active_tab == "destructors":
            items.append(f"Which team had the highest crash cost in {year}?")
        elif active_tab == "validation":
            items.append("What is the backtest accuracy report for this race?")
        else:
            items.append(f"Which team had the highest crash cost in {year}?")
        return items[:4]

    items = [
        f"{drv} için en iyi stratejiyi bul",
        f"{drv} vs {riv} kıyasla",
        (
            "Yağış pit kararlarını nasıl etkiledi?"
            if has_rain
            else "Bu yarışta hava durumu ve rüzgar nasıldı?"
        ),
    ]
    if active_tab == "validation":
        items.append("Bu yarışın doğruluk raporu nedir?")
    else:
        items.append(f"{year} sezonunda hasar maliyeti en yüksek takım hangisi?")
    return items[:4]


@dataclass
class _KeyPointBundle:
    matched_specific: bool = False
    # The fallback text is the whole answer; a model could only add guesses
    final: bool = False
    context: dict[str, Any] = field(default_factory=dict)
    metrics: list[ChatMetric] = field(default_factory=list)
    audits: list[ToolCallAudit] = field(default_factory=list)
    attached_sim: SimulationResponse | None = None
    fallback_lines: list[str] = field(default_factory=list)

    @property
    def fallback_reply(self) -> str:
        return "\n".join(ln for ln in self.fallback_lines if ln).strip()


# Driver codes that are also everyday words; they count only in capitals
_WORD_CODES = {"ANT", "BOT", "HAD", "PER", "COL", "LIN", "CAM", "STR"}


def _extract_drivers(text: str, available: list[str]) -> list[str]:
    lower = text.lower()
    found: list[str] = []
    avail_set = {d.upper() for d in available}

    for name, code in DRIVER_NAME_MAP.items():
        if re.search(rf"\b{re.escape(name)}\b", lower) and code in avail_set and code not in found:
            found.append(code)

    for token in re.findall(r"\b[A-Za-z]{3}\b", text):
        up = token.upper()
        if token != up and up in _WORD_CODES:
            continue
        if up in avail_set and up not in found:
            found.append(up)

    return found


def _extract_year(text: str, default_year: int) -> int:
    m = re.search(r"\b(202[2-6])\b", text)
    if m:
        return int(m.group(1))
    return default_year if 2022 <= default_year <= 2026 else 2024


def _extract_target_compound(text: str) -> str:
    lower = text.lower()
    m_tr = re.search(r"yerine\s+([a-zğüşöçı]+)", lower)
    if m_tr:
        after = m_tr.group(1)
        for kw, comp in COMPOUND_KEYWORDS:
            if kw in after:
                return comp

    m_en = re.search(r"([a-z]+)\s+instead\s+of", lower)
    if m_en:
        before = m_en.group(1)
        for kw, comp in COMPOUND_KEYWORDS:
            if kw in before:
                return comp

    matches: list[tuple[int, str]] = []
    for kw, comp in COMPOUND_KEYWORDS:
        pos = lower.rfind(kw)
        if pos >= 0:
            matches.append((pos, comp))
    if matches:
        matches.sort(key=lambda item: item[0])
        return matches[-1][1]
    return "MEDIUM"


def _extract_pit_lap(text: str, default_lap: int | None = None) -> int | None:
    lower = text.lower()
    for pat in (r"\b(\d{1,2})\s*\.?\s*tur", r"\blap\s*(\d{1,2})\b", r"\bl(\d{1,2})\b"):
        m = re.search(pat, lower)
        if m:
            lap = int(m.group(1))
            if 1 <= lap <= 80:
                return lap
    return default_lap


def _for_model(value: Any) -> Any:
    """Facts as a small model reads them best: rounded, chances in percent, directions in words."""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for raw_key, item in value.items():
            key = str(raw_key)  # stops are keyed by lap number
            if key.endswith("_probability") and isinstance(item, (int, float)):
                out[key.replace("_probability", "_chance_pct")] = round(item * 100, 1)
            elif key in ("delta_vs_baseline_sec", "delta_vs_actual_sec"):
                if key == "delta_vs_baseline_sec" and item is not None:
                    side = "slower" if item > 0 else "faster"
                    out["effect"] = (
                        f"{abs(item):.1f} s {side} than the real strategy"
                        if abs(item) >= 0.05
                        else "same race time as the real strategy"
                    )
            else:
                out[key] = _for_model(item)
        return out
    if isinstance(value, (list, tuple)):
        return [_for_model(v) for v in value]
    return round(value, 2) if isinstance(value, float) else value


def _facts_json(value: Any) -> str:
    return json.dumps(_for_model(value), ensure_ascii=False)


def _clean_reply(text: str) -> str:
    cleaned = strip_thought_tags(text or "")
    cleaned = re.sub(r"^[ \t]*[*•][ \t]+", "- ", cleaned, flags=re.MULTILINE)
    cleaned = cleaned.replace("**", "").replace("`", "")
    return cleaned.strip()


class RaceEngineerOrchestrator:
    """Executes Key-Point Dataset-Grounded F1 Race Engineer conversations via local LLM or offline."""

    def __init__(
        self,
        store: RaceStore,
        ollama: OllamaClient | None = None,
        catalog_dir: Path | str = Path("data/catalog"),
        destructors_dir: Path | str = Path("data/destructors"),
    ) -> None:
        self.store = store
        self.ollama = ollama or OllamaClient()
        self.catalog_dir = Path(catalog_dir)
        self.destructors_dir = Path(destructors_dir)
        self.catalog = GitHubDatasetStore(self.catalog_dir)
        self.destructors = DestructorsLedgerStore(
            catalog_dir=self.catalog_dir,
            destructors_dir=self.destructors_dir,
        )
        self._suggestion_cache: dict[tuple[str, str, str, str, str], list[str]] = {}

    def _race_summary(self, race_id: str) -> dict[str, Any]:
        """Who finished where and how: the facts behind most questions about a race."""
        story = self.store.get_story(race_id)
        stops: dict[str, list[dict[str, Any]]] = {}
        for s in story["stops"]:
            stops.setdefault(s["driver"], []).append(
                {
                    "lap": s["lap"],
                    "tyres": f"{s['from_compound']}>{s['to_compound']}",
                    "track": s["track_status"],
                    "pos_before": s["position_before"],
                    "pos_after": s["position_after"],
                    "pos_5_laps_later": s["position_5_laps_later"],
                }
            )
        led: dict[str, int] = {}
        for lap in story["laps"]:
            for c in lap["cars"][:1]:
                led[c["driver"]] = led.get(c["driver"], 0) + 1
        start = {c["driver"]: c["compound"] for c in story["laps"][0]["cars"]} if story["laps"] else {}
        cars = sorted(
            story["drivers"], key=lambda d: (d["finish_position"] is None, d["finish_position"] or 0)
        )
        return {
            "race_id": race_id,
            "total_laps": story["total_laps"],
            "result": [
                {
                    "driver": d["driver"],
                    "team": d["team"],
                    "grid": d["grid"],
                    "finish": d["finish_position"],
                    "retired_after_lap": d["laps_completed"] if d["retired"] else None,
                    "laps_led": led.get(d["driver"], 0),
                    "start_tyre": start.get(d["driver"]),
                    "stops": stops.get(d["driver"], []),
                }
                for d in cars
            ],
            # Counted here, because small models sort long lists badly
            "most_places_lost_five_laps_after_a_stop": [
                {
                    "driver": s["driver"],
                    "stop_lap": s["lap"],
                    "from_pos": s["position_before"],
                    "to_pos": s["position_5_laps_later"],
                }
                for s in sorted(
                    (s for s in story["stops"] if s["position_before"] and s["position_5_laps_later"]),
                    key=lambda s: s["position_before"] - s["position_5_laps_later"],
                )[:4]
                if s["position_5_laps_later"] > s["position_before"]
            ],
            "neutralised_laps": {
                kind: laps
                for kind in ("sc", "vsc", "red")
                if (laps := [x["lap"] for x in story["laps"] if x["track_status"] == kind])
            },
        }

    def _execute_tool(
        self, name: str, args: dict[str, Any], default_race_id: str, is_en: bool = False
    ) -> tuple[dict[str, Any], SimulationResponse | None, str]:
        if name == "get_destructors_summary":
            meta_year = 2024
            with contextlib.suppress(Exception):
                meta_year = int(self.store.get_meta(default_race_id).year)
            year = int(args.get("year") or meta_year)
            ledger = self.destructors.get_ledger(year)
            tot = ledger["season_totals"]
            payload = {
                "year": year,
                "budget_cap_usd": ledger["budget_cap_usd"],
                "total_cost_usd": tot["total_cost_usd"],
                "total_incidents": tot["total_incidents"],
                "avg_per_race_usd": tot["avg_per_race_usd"],
                "most_expensive_race": tot["most_expensive_race"],
                "most_expensive_part": tot["most_expensive_part"],
                "top_5_teams": [
                    {
                        "rank": t["rank"],
                        "team": t["team"],
                        "total_cost_usd": t["total_cost_usd"],
                        "budget_cap_pct": t["budget_cap_pct"],
                        "incidents_count": t["incidents_count"],
                    }
                    for t in ledger["team_standings"][:5]
                ],
                "top_3_drivers": [
                    {
                        "rank": d["rank"],
                        "driver": d["driver"],
                        "team": d["team"],
                        "total_cost_usd": d["total_cost_usd"],
                    }
                    for d in ledger["driver_standings"][:3]
                ],
            }
            top_t = payload["top_5_teams"][0] if payload["top_5_teams"] else None
            if top_t:
                total_word = "total" if is_en else "toplam"
                summary = f"{year} {total_word} ${tot['total_cost_usd']:,} ({top_t['team']})"
            else:
                summary = f"{year} damage data" if is_en else f"{year} hasar verisi"
            return payload, None, summary

        if name == "get_season_standings":
            meta_year = 2024
            with contextlib.suppress(Exception):
                meta_year = int(self.store.get_meta(default_race_id).year)
            year = int(args.get("year") or meta_year)
            standings = self.catalog.get_standings(year)
            analytics = self.catalog.get_season_analytics(year)
            payload = {
                "year": year,
                "top_5_drivers": standings["drivers"][:5],
                "top_5_constructors": standings["constructors"][:5],
                "teammate_h2h": analytics["teammate_h2h"][:5],
            }
            lead = standings["drivers"][0]["driver"] if standings["drivers"] else "—"
            summary = (
                f"{year} standings (Leader: {lead})"
                if is_en
                else f"{year} puan durumu (Lider: {lead})"
            )
            return payload, None, summary

        race_id = str(args.get("race_id") or default_race_id)
        if name == "get_race_summary":
            facts = self._race_summary(race_id)
            top = ", ".join(r["driver"] for r in facts["result"][:3])
            return facts, None, f"Podium: {top}" if is_en else f"Podyum: {top}"

        cal = self.store.get_calibration(race_id)

        if name == "get_race_calibration":
            data = cal.model_dump()
            mae, loss = cal.fit_metrics.lap_time_mae_sec, cal.pit_loss.green_flag_loss_sec
            summary = (
                f"MAE {mae:.3f} s, Pit loss {loss:.1f} s"
                if is_en
                else f"MAE {mae:.3f} sn, Pit kaybı {loss:.1f} sn"
            )
            return data, None, summary

        if name == "get_weather_summary":
            radar_path = self.store.race_dir(race_id) / "weather_radar.json"
            radar_info: dict[str, Any] = {}
            if radar_path.is_file():
                rd = add_english_radar_text(json.loads(radar_path.read_text(encoding="utf-8")))
                frames = rd.get("frames") or []
                radar_info = {
                    "circuit_name": rd.get("circuit_name_en" if is_en else "circuit_name"),
                    "race_date": rd.get("race_date"),
                    "source": rd.get("source_en" if is_en else "source"),
                    "conditions": list(
                        dict.fromkeys(
                            str(f.get("condition_en" if is_en else "condition_tr") or "")
                            for f in frames
                        )
                    ),
                    "max_rain_mm": max(
                        (float(f.get("center", {}).get("precipitation_mm") or 0.0) for f in frames),
                        default=0.0,
                    ),
                    "avg_temp_c": round(
                        sum(float(f.get("center", {}).get("temp_c") or 0.0) for f in frames)
                        / max(1, len(frames)),
                        1,
                    )
                    if frames
                    else None,
                    "max_wind_kmh": max(
                        (float(f.get("center", {}).get("wind_speed_kmh") or 0.0) for f in frames),
                        default=0.0,
                    ),
                }
            w_df = self.store.load_weather_df(race_id)
            trackside: dict[str, Any] = {}
            if not w_df.empty:
                rain_pct = float(w_df["rainfall"].fillna(False).astype(bool).mean() * 100.0)
                trackside = {
                    "sample_count": int(len(w_df)),
                    "air_temp_min": round(float(w_df["air_temp"].dropna().min()), 1)
                    if w_df["air_temp"].notna().any()
                    else None,
                    "air_temp_max": round(float(w_df["air_temp"].dropna().max()), 1)
                    if w_df["air_temp"].notna().any()
                    else None,
                    "track_temp_min": round(float(w_df["track_temp"].dropna().min()), 1)
                    if w_df["track_temp"].notna().any()
                    else None,
                    "track_temp_max": round(float(w_df["track_temp"].dropna().max()), 1)
                    if w_df["track_temp"].notna().any()
                    else None,
                    "rain_pct": round(rain_pct, 1),
                }
            payload = {"race_id": race_id, "radar": radar_info, "trackside": trackside}
            cond_lbl = ", ".join(radar_info.get("conditions", [])[:2])
            if is_en:
                return payload, None, f"Weather summary: {cond_lbl or 'Trackside sensor'}"
            return payload, None, f"Hava özeti: {cond_lbl or 'Pist sensörü'}"

        laps_df = self.store.load_laps_df(race_id)
        stints_df = self.store.load_stints_df(race_id)
        drivers_df = self.store.load_drivers_df(race_id)
        baseline = build_race_baseline(
            calibration=cal, laps_df=laps_df, stints_df=stints_df, drivers_df=drivers_df
        )

        if name == "compare_drivers":
            drv_a = str(args.get("driver_a", baseline.drivers[0])).upper()
            drv_b = str(
                args.get("driver_b", baseline.drivers[min(1, len(baseline.drivers) - 1)])
            ).upper()
            res_map = {r.driver: r.pace_offset_sec for r in cal.driver_residuals}
            payload: dict[str, Any] = {
                "race_id": race_id,
                "driver_a": {
                    "driver": drv_a,
                    "team": baseline.teams.get(drv_a, ""),
                    "actual_finish": baseline.actual_finish_pos.get(drv_a),
                    "pace_residual_sec": res_map.get(drv_a),
                    "start_compound": baseline.start_compounds.get(drv_a),
                    "pit_stops": baseline.pit_schedules.get(drv_a, {}),
                },
                "driver_b": {
                    "driver": drv_b,
                    "team": baseline.teams.get(drv_b, ""),
                    "actual_finish": baseline.actual_finish_pos.get(drv_b),
                    "pace_residual_sec": res_map.get(drv_b),
                    "start_compound": baseline.start_compounds.get(drv_b),
                    "pit_stops": baseline.pit_schedules.get(drv_b, {}),
                },
            }
            # Enrich with real Battle Mode telemetry & corner DNA if available
            try:
                battle = self.store.get_battle_comparison(race_id, drv_a, drv_b)
                dom_a = sum(1 for s in battle["track_dominance"] if s["leader"] == "A")
                dom_b = len(battle["track_dominance"]) - dom_a
                corners = battle.get("corner_breakdown") or []
                biggest_corners = sorted(
                    corners, key=lambda c: abs(c.get("time_delta_sec", 0.0)), reverse=True
                )[:3]
                payload["telemetry_battle"] = {
                    "lap_a": battle["driver_a"],
                    "lap_b": battle["driver_b"],
                    "dominance_segments": {drv_a: dom_a, drv_b: dom_b},
                    "key_corners": biggest_corners,
                }
            except Exception:
                pass
            summary = f"{drv_a} vs {drv_b} compared" if is_en else f"{drv_a} vs {drv_b} kıyaslandı"
            return payload, None, summary

        if name == "run_what_if_simulation":
            target = str(args.get("driver", baseline.drivers[0])).upper()
            raw_ovs = args.get("overrides", []) or []
            ovs = [
                StrategyOverride(
                    driver=target,
                    pit_lap=int(o["pit_lap"]),
                    new_compound=str(o["new_compound"]).upper(),
                )
                for o in raw_ovs
            ]
            reactive = bool(args.get("reactive_rivals", False))
            mc_runs = int(args.get("monte_carlo_runs", 1000))
            if target not in baseline.drivers:
                raise ValueError(f"{target} did not take part in this race.")
            full_plan = bool(args.get("full_plan", False))
            sim = CounterfactualRaceSimulator(baseline)
            resp = sim.simulate_deterministic(
                focus_driver=target,
                overrides=[] if full_plan else ovs,
                strategy_plans=[
                    DriverStrategyOverride(
                        driver=target,
                        stops=[{"pit_lap": o.pit_lap, "compound": o.new_compound} for o in ovs],
                    )
                ]
                if full_plan
                else [],
                reactive_rivals=reactive,
                include_monte_carlo=True,
                monte_carlo_runs=mc_runs,
            )
            focus_r = next(r for r in resp.deterministic_results if r.driver == target)
            mc = resp.monte_carlo
            compact = {
                "race_id": race_id,
                "focus_driver": target,
                "actual_pos": focus_r.actual_finish_position,
                "simulated_pos": focus_r.simulated_finish_position,
                # Against the same simulation without the change; the difference to the real race
                # would also hold the error of the model
                "delta_vs_baseline_sec": focus_r.delta_vs_baseline_sec,
                "warnings": [
                    w.model_dump(exclude_none=True) for w in resp.warnings if w.code != "stop_replaced"
                ],
                "traffic_loss_sec": focus_r.traffic_loss_sec,
                "real_stops": baseline.pit_schedules.get(target, {}),
                "simulated_stops": {s.pit_lap: s.compound for s in focus_r.pit_stops},
                "monte_carlo": mc.model_dump() if mc else None,
                "rival_reactions": resp.rival_reactions,
            }
            summary = (
                f"{target}: P{focus_r.actual_finish_position} → P{focus_r.simulated_finish_position}"
            )
            return compact, resp, summary

        if name == "optimize_strategy":
            target = str(args.get("driver", baseline.drivers[0])).upper()
            runs = int(args.get("runs_per_candidate", 350))
            cands = optimize_driver_strategy(
                baseline=baseline, driver=target, runs_per_candidate=runs, top_k=3
            )
            payload = {
                "race_id": race_id,
                "driver": target,
                "top_strategies": [c.model_dump() for c in cands],
            }
            summary = (
                f"Top 3 strategies computed ({cands[0].label})"
                if is_en
                else f"En iyi 3 strateji hesaplandı ({cands[0].label})"
            )
            return payload, None, summary

        if name == "get_backtest_report":
            weather_df = self.store.load_weather_df(race_id)
            report = run_historical_backtest(
                calibration=cal,
                laps_df=laps_df,
                stints_df=stints_df,
                drivers_df=drivers_df,
                weather_df=weather_df,
            )
            overlap = report.top10_overlap * 100
            summary = (
                f"Position error {report.position_mae:.2f}, Top-10 overlap {overlap:.0f}%"
                if is_en
                else f"Pozisyon hatası {report.position_mae:.2f}, İlk 10 isabeti %{overlap:.0f}"
            )
            return report.model_dump(), None, summary

        raise ValueError(f"Unknown tool: {name}")

    def _gather_keypoints(self, req: ChatRequest) -> _KeyPointBundle:
        """Deterministically fetch verified key points from local datasets before calling the LLM."""
        try:
            return self._collect_keypoints(req)
        except (WetRaceError, RetiredDriverError) as exc:
            is_en = req.language == "en"
            if isinstance(exc, WetRaceError):
                line = (
                    "Part of this race was run on intermediate or wet tyres. Pit what-ifs and strategy "
                    "search only know a dry track, so I cannot give a trustworthy answer here."
                    if is_en
                    else "Bu yarışın bir bölümü ara ya da yağmur lastiğiyle geçti. Pit senaryosu ve strateji "
                    "araması yalnızca kuru pisti bildiği için burada güvenilir bir cevap veremem."
                )
            else:
                line = (
                    "This driver retired from the race, so no strategy can be ranked."
                    if is_en
                    else "Bu pilot yarışı bırakmış; bu yüzden stratejileri sıralanamıyor."
                )
            return _KeyPointBundle(matched_specific=True, final=True, fallback_lines=[line])

    def _collect_keypoints(self, req: ChatRequest) -> _KeyPointBundle:
        text = req.message
        lower = text.lower()
        is_en = req.language == "en"
        cal = self.store.get_calibration(req.race_id)
        avail = [r.driver for r in cal.driver_residuals]
        mentioned = _extract_drivers(text, avail)
        selected = (req.selected_driver or "").upper()
        target = (
            mentioned[0]
            if mentioned
            else selected
            if selected in avail
            else (avail[0] if avail else "LEC")
        )
        year = _extract_year(text, cal.year)

        bundle = _KeyPointBundle()
        bundle.context["race_overview"] = {
            "race_id": req.race_id,
            "year": cal.year,
            "gp": cal.gp,
            "total_laps": cal.total_laps,
            "base_lap_time_sec": cal.base_lap_time_sec,
            "green_pit_loss_sec": cal.pit_loss.green_flag_loss_sec,
            "sc_pit_loss_sec": cal.pit_loss.sc_loss_sec,
            "compounds": [
                {
                    "compound": c.compound,
                    "deg_sec_per_lap": c.linear_deg_sec_per_lap,
                    "cliff_start_lap": c.cliff_start_lap,
                }
                for c in cal.compounds
            ],
        }

        # 1. Strategy optimization
        if any(k in lower for k in ("en iyi strateji", "optimize", "best strategy", "öner", "podyum")):
            bundle.matched_specific = True
            data, _, summary = self._execute_tool(
                "optimize_strategy",
                {"race_id": req.race_id, "driver": target, "runs_per_candidate": 350},
                req.race_id,
                is_en,
            )
            bundle.audits.append(
                ToolCallAudit(
                    name="optimize_strategy",
                    arguments={"race_id": req.race_id, "driver": target},
                    summary=summary,
                )
            )
            bundle.context["optimal_strategies"] = data
            best = data["top_strategies"][0]
            bundle.fallback_lines.append(
                f"Top 3 legal strategies for {target}:"
                if is_en
                else f"{target} için en yüksek olasılıklı 3 yasal strateji:"
            )
            for c in data["top_strategies"]:
                if is_en:
                    bundle.fallback_lines.append(
                        f"{c['rank']}. {c['label']} — Expected P{c['expected_finish_position']:.2f}, "
                        f"Win {c['win_probability']*100:.1f}%, Podium {c['podium_probability']*100:.1f}%"
                    )
                else:
                    bundle.fallback_lines.append(
                        f"{c['rank']}. {c['label']} — Beklenen P{c['expected_finish_position']:.2f}, "
                        f"Kazanma %{c['win_probability']*100:.1f}, Podyum %{c['podium_probability']*100:.1f}"
                    )
            bundle.metrics.extend(
                [
                    ChatMetric(
                        label="Recommended" if is_en else "Önerilen",
                        value=best["label"],
                        tone="good",
                    ),
                    ChatMetric(
                        label="Win Prob" if is_en else "Kazanma Şansı",
                        value=f"{best['win_probability']*100:.1f}%" if is_en else f"%{best['win_probability']*100:.1f}",
                        tone="good",
                    ),
                    ChatMetric(
                        label="Podium Prob" if is_en else "Podyum Şansı",
                        value=f"{best['podium_probability']*100:.1f}%" if is_en else f"%{best['podium_probability']*100:.1f}",
                        tone="neutral",
                    ),
                ]
            )

        # 2. Driver comparison
        if len(mentioned) >= 2 and any(
            k in lower for k in ("kıyasla", "karşılaştır", "compare", "vs", "fark")
        ):
            bundle.matched_specific = True
            a, b = mentioned[0], mentioned[1]
            data, _, summary = self._execute_tool(
                "compare_drivers",
                {"race_id": req.race_id, "driver_a": a, "driver_b": b},
                req.race_id,
                is_en,
            )
            bundle.audits.append(
                ToolCallAudit(
                    name="compare_drivers",
                    arguments={"race_id": req.race_id, "driver_a": a, "driver_b": b},
                    summary=summary,
                )
            )
            bundle.context["driver_comparison"] = data
            da, db = data["driver_a"], data["driver_b"]
            faster = a if (da["pace_residual_sec"] or 0) <= (db["pace_residual_sec"] or 0) else b
            gap = abs((da["pace_residual_sec"] or 0) - (db["pace_residual_sec"] or 0))
            data["clean_lap_pace"] = f"{faster} is {gap:.2f} s per lap faster"
            del da["pace_residual_sec"], db["pace_residual_sec"]
            bundle.metrics.extend(
                [
                    ChatMetric(
                        label=f"{a} Finish" if is_en else f"{a} Bitiş",
                        value=f"P{da['actual_finish']}",
                        tone="neutral",
                    ),
                    ChatMetric(
                        label=f"{b} Finish" if is_en else f"{b} Bitiş",
                        value=f"P{db['actual_finish']}",
                        tone="neutral",
                    ),
                    ChatMetric(
                        label="Faster Pace" if is_en else "Hızlı Tempo",
                        value=f"{faster} (-{gap:.3f} s/lap)" if is_en else f"{faster} (-{gap:.3f} sn/tur)",
                        tone="good",
                    ),
                ]
            )
            tb = data.get("telemetry_battle")
            if tb:
                dom = tb["dominance_segments"]
                if is_en:
                    bundle.fallback_lines.append(
                        f"{a} ({da['team']}) finished P{da['actual_finish']} (Best {tb['lap_a']['lap_time_sec']:.3f}s, "
                        f"top speed {tb['lap_a']['top_speed']} km/h); {b} ({db['team']}) finished P{db['actual_finish']} "
                        f"(Best {tb['lap_b']['lap_time_sec']:.3f}s, top speed {tb['lap_b']['top_speed']} km/h). "
                        f"Pure pace advantage: {faster} +{gap:.3f} s/lap. Track dominance: {a} {dom[a]} - {dom[b]} {b} segments."
                    )
                else:
                    bundle.fallback_lines.append(
                        f"{a} ({da['team']}) P{da['actual_finish']} bitirdi (En hızlı tur {tb['lap_a']['lap_time_sec']:.3f}s, "
                        f"top hız {tb['lap_a']['top_speed']} km/s); {b} ({db['team']}) P{db['actual_finish']} bitirdi "
                        f"(En hızlı tur {tb['lap_b']['lap_time_sec']:.3f}s, top hız {tb['lap_b']['top_speed']} km/s). "
                        f"Saf tempoda {faster} +{gap:.3f} sn/tur daha hızlı. Pist hakimiyeti: {a} {dom[a]} - {dom[b]} {b} segment."
                    )
            else:
                if is_en:
                    bundle.fallback_lines.append(
                        f"{a} ({da['team']}) finished P{da['actual_finish']} while {b} ({db['team']}) "
                        f"finished P{db['actual_finish']}. In clean lap pace, {faster} was {gap:.3f} s/lap faster."
                    )
                else:
                    bundle.fallback_lines.append(
                        f"{a} ({da['team']}) yarışı P{da['actual_finish']} bitirirken {b} ({db['team']}) "
                        f"P{db['actual_finish']} bitirdi. Saf tur temposunda {faster}, tur başına ortalama "
                        f"{gap:.3f} saniye daha hızlıydı."
                    )

        # 3. What-If simulation (only when not purely asking for optimize/compare unless compound/lap explicit)
        has_what_if_kw = any(
            k in lower
            for k in (
                "taksaydı",
                "olsaydı",
                "what if",
                "yerine",
                "instead of",
                "simüle",
            )
        )
        has_pit_detail = any(k in lower for k in ("pit", "tur", "lap")) and any(
            kw in lower for kw, _ in COMPOUND_KEYWORDS
        )
        no_stop = _NO_STOP_RE.search(lower) is not None
        if has_what_if_kw or has_pit_detail or no_stop:
            bundle.matched_specific = True
            stints_df = self.store.load_stints_df(req.race_id)
            drv_stints = stints_df.loc[stints_df["Driver"].str.upper() == target]
            default_pit = int(cal.total_laps * 0.55)
            if len(drv_stints) > 1:
                default_pit = int(drv_stints.iloc[-1]["StartLap"]) - 1
            pit_lap = _extract_pit_lap(text, default_lap=default_pit) or default_pit
            compound = _extract_target_compound(text)
            reactive = any(k in lower for k in ("reaktif", "rakip", "reactive", "undercut"))

            args = {
                "race_id": req.race_id,
                "driver": target,
                "overrides": [{"pit_lap": pit_lap, "new_compound": compound}],
                "reactive_rivals": reactive,
                "monte_carlo_runs": 1000,
            }
            if no_stop:
                args |= {"overrides": [], "full_plan": True}
            data, sim_obj, summary = self._execute_tool(
                "run_what_if_simulation", args, req.race_id, is_en
            )
            bundle.audits.append(
                ToolCallAudit(name="run_what_if_simulation", arguments=args, summary=summary)
            )
            bundle.context["what_if_simulation"] = data
            bundle.attached_sim = sim_obj
            mc = data["monte_carlo"]
            improved = (data["simulated_pos"] or 99) < (data["actual_pos"] or 99)
            bundle.metrics.extend(
                [
                    ChatMetric(
                        label="Finish Delta" if is_en else "Bitiş Değişimi",
                        value=f"P{data['actual_pos']} → P{data['simulated_pos']}",
                        tone="good" if improved else "warn",
                    ),
                    ChatMetric(
                        label="Win Prob" if is_en else "Kazanma Şansı",
                        value=f"{mc['win_probability']*100:.1f}%" if is_en else f"%{mc['win_probability']*100:.1f}",
                        tone="good" if mc["win_probability"] >= 0.15 else "neutral",
                    ),
                    ChatMetric(
                        label="Podium Prob" if is_en else "Podyum Şansı",
                        value=f"{mc['podium_probability']*100:.1f}%" if is_en else f"%{mc['podium_probability']*100:.1f}",
                        tone="good" if mc["podium_probability"] >= 0.5 else "neutral",
                    ),
                    ChatMetric(
                        label="Expected Pos" if is_en else "Beklenen Sıra",
                        value=f"P{mc['expected_finish_position']:.2f}",
                        tone="neutral",
                    ),
                ]
            )
            if no_stop:
                delta = data["delta_vs_baseline_sec"]
                cost_en = f", {abs(delta):.0f} s {'slower' if delta > 0 else 'faster'}" if delta else ""
                cost_tr = f", {abs(delta):.0f} sn {'kayıp' if delta > 0 else 'kazanç'}" if delta else ""
                bundle.fallback_lines.append(
                    f"Without a pit stop {target} finishes P{data['simulated_pos']} instead of "
                    f"P{data['actual_pos']}{cost_en}. The rules require two dry compounds, and the "
                    "engine has no upper limit on tyre wear, so read the time as very rough."
                    if is_en
                    else f"{target} hiç pit yapmasaydı P{data['actual_pos']} yerine "
                    f"P{data['simulated_pos']} bitirirdi{cost_tr}. Kurallar iki farklı kuru lastik "
                    "istiyor; motorda lastik aşınmasının üst sınırı da olmadığı için süre çok kabadır."
                )
                bundle.context["note"] = (
                    "A race without a stop breaks the two-compound rule, and the engine has no upper "
                    "limit on tyre wear: call the time very rough."
                )
            else:
                bundle.fallback_lines.append(
                    (
                        f"Pitting {target} onto {compound} on lap {pit_lap} changes the finish from "
                        f"P{data['actual_pos']} to P{data['simulated_pos']} (Win {mc['win_probability']*100:.1f}%, "
                        f"Podium {mc['podium_probability']*100:.1f}%)."
                    )
                    if is_en
                    else (
                        f"{target} pilotu {pit_lap}. turda {compound} lastiğe geçirildiğinde simülasyon sonucu "
                        f"P{data['actual_pos']} yerine P{data['simulated_pos']} (Kazanma %{mc['win_probability']*100:.1f}, "
                        f"Podyum %{mc['podium_probability']*100:.1f})."
                    )
                )

        # 4. Weather / Radar
        if any(
            k in lower for k in ("hava", "yağmur", "yağış", "rüzgar", "sıcaklık", "radar", "weather", "rain")
        ):
            bundle.matched_specific = True
            data, _, summary = self._execute_tool(
                "get_weather_summary", {"race_id": req.race_id}, req.race_id, is_en
            )
            bundle.audits.append(
                ToolCallAudit(
                    name="get_weather_summary",
                    arguments={"race_id": req.race_id},
                    summary=summary,
                )
            )
            bundle.context["weather"] = data
            rd = data.get("radar") or {}
            tr = data.get("trackside") or {}
            if tr.get("air_temp_min") is not None:
                bundle.metrics.append(
                    ChatMetric(
                        label="Air Temp" if is_en else "Hava Sıcaklığı",
                        value=f"{tr['air_temp_min']}–{tr['air_temp_max']}°C",
                    )
                )
            if tr.get("track_temp_max") is not None:
                bundle.metrics.append(
                    ChatMetric(
                        label="Track Temp" if is_en else "Pist Sıcaklığı",
                        value=f"{tr['track_temp_min']}–{tr['track_temp_max']}°C",
                        tone="warn",
                    )
                )
            if rd.get("max_rain_mm") is not None:
                bundle.metrics.append(
                    ChatMetric(
                        label="Max Rain" if is_en else "Maks. Yağış",
                        value=f"{rd['max_rain_mm']:.2f} mm/h" if is_en else f"{rd['max_rain_mm']:.2f} mm/sa",
                        tone="warn" if rd["max_rain_mm"] >= 0.4 else "good",
                    )
                )
            conds = ", ".join(rd.get("conditions") or []) or ("Trackside sensor" if is_en else "Kayıtlı sensör verisi")
            bundle.fallback_lines.append(
                (
                    f"Weather summary for {rd.get('circuit_name', req.race_id)} ({rd.get('race_date', '')}): {conds}. "
                    f"Track temp {tr.get('track_temp_min', '--')}–{tr.get('track_temp_max', '--')}°C, "
                    f"peak rain {rd.get('max_rain_mm', 0):.2f} mm/h, wet samples {tr.get('rain_pct', 0):.0f}%."
                )
                if is_en
                else (
                    f"{rd.get('circuit_name', req.race_id)} ({rd.get('race_date', '')}) hava özeti: {conds}. "
                    f"Pist sıcaklığı {tr.get('track_temp_min', '--')}–{tr.get('track_temp_max', '--')}°C, "
                    f"maksimum yağış {rd.get('max_rain_mm', 0):.2f} mm/sa, yağışlı ölçüm oranı %{tr.get('rain_pct', 0):.0f}."
                )
            )

        # 5. Destructors' Championship / Crash Costs
        if any(
            k in lower
            for k in ("hasar", "maliyet", "para", "kaza", "bütçe", "parça", "destructor", "excel", "cost", "crash")
        ):
            bundle.matched_specific = True
            data, _, summary = self._execute_tool(
                "get_destructors_summary", {"year": year}, req.race_id, is_en
            )
            bundle.audits.append(
                ToolCallAudit(
                    name="get_destructors_summary",
                    arguments={"year": year},
                    summary=summary,
                )
            )
            bundle.context["destructors"] = data
            top_t = data["top_5_teams"][0] if data["top_5_teams"] else None
            bundle.metrics.append(
                ChatMetric(
                    label=f"{year} Total Damage" if is_en else f"{year} Toplam Hasar",
                    value=f"${data['total_cost_usd']:,}",
                    tone="warn",
                )
            )
            if top_t:
                bundle.metrics.append(
                    ChatMetric(
                        label="Top Team" if is_en else "En Yüksek Takım",
                        value=f"{top_t['team']} (${top_t['total_cost_usd']:,})",
                        tone="warn",
                    )
                )
                bundle.fallback_lines.append(
                    (
                        f"Estimated {year} total damage is ${data['total_cost_usd']:,} "
                        f"({data['total_incidents']} incidents, avg ${data['avg_per_race_usd']:,}/race). "
                        f"Highest cost team: {top_t['team']} (${top_t['total_cost_usd']:,}, "
                        f"{top_t['budget_cap_pct']:.2f}% of budget cap)."
                    )
                    if is_en
                    else (
                        f"{year} sezonunda tahmini toplam hasar ${data['total_cost_usd']:,} "
                        f"({data['total_incidents']} olay, yarış başı ort. ${data['avg_per_race_usd']:,}). "
                        f"En yüksek maliyetli takım {top_t['team']} (${top_t['total_cost_usd']:,}, "
                        f"bütçe sınırının %{top_t['budget_cap_pct']:.2f}'si)."
                    )
                )

        # 6. Season Standings / Teammate H2H
        if any(
            k in lower
            for k in ("şampiyona", "puan", "sıralama", "pole", "q3", "takım arkadaşı", "h2h", "sezon", "standings")
        ):
            bundle.matched_specific = True
            try:
                data, _, summary = self._execute_tool(
                    "get_season_standings", {"year": year}, req.race_id, is_en
                )
                bundle.audits.append(
                    ToolCallAudit(
                        name="get_season_standings",
                        arguments={"year": year},
                        summary=summary,
                    )
                )
                bundle.context["season_standings"] = data
                lead = data["top_5_drivers"][0] if data["top_5_drivers"] else None
                if lead:
                    bundle.metrics.append(
                        ChatMetric(
                            label=f"{year} Leader" if is_en else f"{year} Lideri",
                            value=f"{lead['driver']} ({lead['points']}p)",
                            tone="good",
                        )
                    )
                    bundle.fallback_lines.append(
                        (
                            f"{year} championship leader: {lead['driver']} ({lead['team']}, {lead['points']} pts, {lead['wins']} wins)."
                        )
                        if is_en
                        else (
                            f"{year} sürücüler lideri {lead['driver']} ({lead['team']}, {lead['points']} puan, {lead['wins']} galibiyet)."
                        )
                    )
            except Exception:
                pass

        # 7. Backtest / Model Validation
        if any(k in lower for k in ("backtest", "doğruluk", "accuracy", "mae", "model")):
            bundle.matched_specific = True
            data, _, summary = self._execute_tool(
                "get_backtest_report", {"race_id": req.race_id}, req.race_id, is_en
            )
            bundle.audits.append(
                ToolCallAudit(
                    name="get_backtest_report",
                    arguments={"race_id": req.race_id},
                    summary=summary,
                )
            )
            bundle.context["backtest"] = {
                "position_mae": data["position_mae"],
                "top10_overlap": data["top10_overlap"],
                "winner_match": data["winner_match"],
                "physics_vs_ml": data["physics_vs_ml"],
            }
            pvm = data["physics_vs_ml"]
            bundle.metrics.extend(
                [
                    ChatMetric(
                        label="Position MAE" if is_en else "Pozisyon Hatası",
                        value=f"{data['position_mae']:.2f} pos" if is_en else f"{data['position_mae']:.2f} sıra",
                        tone="good" if data["position_mae"] <= 1.5 else "warn",
                    ),
                    ChatMetric(
                        label="Top-10 Overlap" if is_en else "İlk 10 İsabeti",
                        value=f"{data['top10_overlap']*100:.0f}%" if is_en else f"%{data['top10_overlap']*100:.0f}",
                        tone="good",
                    ),
                    ChatMetric(
                        label="Physics MAE" if is_en else "Fizik Tur Hatası",
                        value=f"{pvm['physics_lap_mae_sec']:.3f} s" if is_en else f"{pvm['physics_lap_mae_sec']:.3f} sn",
                    ),
                ]
            )
            bundle.fallback_lines.append(
                (
                    f"{req.race_id} validation report: mean position error {data['position_mae']:.2f}, "
                    f"top-10 overlap {data['top10_overlap']*100:.0f}%, physics lap MAE {pvm['physics_lap_mae_sec']:.3f}s."
                )
                if is_en
                else (
                    f"{req.race_id} doğrulama sonucu: ortalama pozisyon hatası {data['position_mae']:.2f} sıra, "
                    f"ilk 10 isabeti %{data['top10_overlap']*100:.0f}, fizik tur hatası {pvm['physics_lap_mae_sec']:.3f} sn."
                )
            )

        if not bundle.matched_specific:
            podium = ""
            with contextlib.suppress(Exception):  # a race without lap data still gets an answer
                facts = self._race_summary(req.race_id)
                bundle.context["race_summary"] = facts
                own = next((r for r in facts["result"] if r["driver"] == target), None)
                podium = ("Podium: " if is_en else "Podyum: ") + ", ".join(
                    r["driver"] for r in facts["result"][:3]
                ) + ". "
                if own and own["finish"] and own["grid"]:
                    podium += (
                        f"{target} started P{own['grid']} and finished P{own['finish']}. "
                        if is_en
                        else f"{target} P{own['grid']} başladı, P{own['finish']} bitirdi. "
                    )
            bundle.metrics.extend(
                [
                    ChatMetric(
                        label="Base Pace" if is_en else "Temel Tempo",
                        value=f"{cal.base_lap_time_sec:.2f} s" if is_en else f"{cal.base_lap_time_sec:.2f} sn",
                    ),
                    ChatMetric(
                        label="Green Pit Loss" if is_en else "Yeşil Pit Kaybı",
                        value=f"{cal.pit_loss.green_flag_loss_sec:.1f} s" if is_en else f"{cal.pit_loss.green_flag_loss_sec:.1f} sn",
                    ),
                    ChatMetric(
                        label="Calibration MAE" if is_en else "Kalibrasyon MAE",
                        value=f"{cal.fit_metrics.lap_time_mae_sec:.3f} s" if is_en else f"{cal.fit_metrics.lap_time_mae_sec:.3f} sn",
                    ),
                ]
            )
            bundle.fallback_lines.append(
                (
                    f"{podium}Ask about driver comparisons, optimal strategy, "
                    f"pit what-if scenarios, weather radar, or season crash costs."
                )
                if is_en
                else (
                    f"{podium}Pilot kıyası, en iyi strateji, "
                    f"pit senaryosu, hava durumu veya sezon hasar maliyetlerini sorabilirsin."
                )
            )

        return bundle

    async def chat(self, req: ChatRequest) -> ChatResponse:
        if req.game is not None:
            return await self._chat_in_game(req, req.game)
        kp = self._gather_keypoints(req)
        health = await self.ollama.health()
        problem = None if kp.final else _cloud_problem(health, req.language)
        if (
            not kp.final
            and health.available
            and health.model_installed
            and health.provider in ("ollama", "openai_compatible")
        ):
            try:
                return await self._chat_llm(req, health.provider, health.model, kp)
            except Exception as exc:
                logger.warning("The model gave no answer; sending the computed one", exc_info=True)
                problem = _in_language(sentences(problem_code(exc)), req.language)
        return ChatResponse(
            reply=kp.fallback_reply,
            mode="deterministic_offline",
            model="deterministic-offline",
            metrics=kp.metrics,
            tool_calls=kp.audits,
            attached_simulation=kp.attached_sim,
            model_problem=problem,
        )

    async def _chat_in_game(self, req: ChatRequest, game: GameContext) -> ChatResponse:
        """Answer from the running game only. No tools: they all know the finished race."""
        fallback = game_reply(game, req.language == "en")
        health = await self.ollama.health()
        problem = _cloud_problem(health, req.language)
        if health.available and health.model_installed:
            try:
                raw = await self.ollama.chat(
                    messages=[
                        {"role": "system", "content": _prompt(GAME_PROMPT, req.language)},
                        {"role": "system", "content": json.dumps(game_facts(game), ensure_ascii=False)},
                        *({"role": m.role, "content": m.content} for m in req.history[-4:]),
                        {"role": "user", "content": req.message},
                    ],
                    tools=None,
                )
                text = _clean_reply(str((raw.get("message") or {}).get("content", "")))
                return ChatResponse(
                    reply=await self._ensure_target_language(text, req.language, fallback),
                    mode=health.provider,
                    model=health.model,
                )
            except Exception as exc:
                logger.warning("The model gave no answer; sending the computed one", exc_info=True)
                problem = _in_language(sentences(problem_code(exc)), req.language)
        return ChatResponse(
            reply=fallback,
            mode="deterministic_offline",
            model="deterministic-offline",
            model_problem=problem,
        )

    async def _ensure_target_language(self, text: str, target_lang: str, fallback: str) -> str:
        """Verify output script & language; translate to TR/EN if drifted or contains CJK/foreign script."""
        cleaned = _clean_reply(text)
        issue = detect_language_issue(cleaned, target_lang)
        if issue is None:
            return cleaned
        if issue == "empty":
            return fallback

        instr = (
            "Translate this F1 engineering text into clean natural Turkish. "
            "Keep all numbers, driver codes, units, and USD amounts exact. "
            "Plain text only, no markdown, no Chinese or other scripts."
            if target_lang == "tr"
            else (
                "Translate/rewrite this F1 engineering text into clean natural English. "
                "Keep all numbers, driver codes, units, and USD amounts exact. "
                "Plain text only, no markdown, no Chinese or other scripts."
            )
        )
        try:
            raw = await self.ollama.chat(
                messages=[
                    {"role": "system", "content": instr},
                    {"role": "user", "content": cleaned},
                ],
                tools=None,
                temperature=0.1,
            )
            translated = _clean_reply(str((raw.get("message") or {}).get("content", "")))
            post_issue = detect_language_issue(translated, target_lang)
            if post_issue in ("empty", "foreign_script") or not translated:
                return fallback
            return translated
        except Exception:
            return fallback

    async def _chat_llm(
        self, req: ChatRequest, provider: str, model_name: str, kp: _KeyPointBundle
    ) -> ChatResponse:
        # English instructions, but the answer straight in the user's language: a second call that
        # translates doubles the wait. It only runs if the model answered in the wrong language.
        sys_prompt = _prompt(SYSTEM_PROMPT_EN, req.language)
        kp_header = "VERIFIED FACTS (JSON, use ONLY these numbers):\n"
        if kp.matched_specific:
            messages: list[dict[str, Any]] = [
                {"role": "system", "content": sys_prompt},
                {
                    "role": "system",
                    "content": f"{kp_header}{_facts_json(kp.context)}",
                },
            ]
            for msg in req.history[-4:]:
                messages.append({"role": msg.role, "content": msg.content})
            messages.append({"role": "user", "content": req.message})

            raw = await self.ollama.chat(messages=messages, tools=None)
            content = _clean_reply(str((raw.get("message") or {}).get("content", "")))
            final_reply = await self._ensure_target_language(
                content, req.language, kp.fallback_reply
            )
            return ChatResponse(
                reply=final_reply,
                mode=provider,
                model=model_name,
                metrics=kp.metrics,
                tool_calls=kp.audits,
                attached_simulation=kp.attached_sim,
            )

        # Open-ended question: allow up to 2 deduplicated tool rounds + guaranteed final synthesis
        messages = [
            {"role": "system", "content": sys_prompt},
            {
                "role": "system",
                "content": (
                    f"Active race_id='{req.race_id}'. Base JSON: {_facts_json(kp.context)}"
                ),
            },
        ]
        for msg in req.history[-4:]:
            messages.append({"role": msg.role, "content": msg.content})
        messages.append({"role": "user", "content": req.message})

        audits = list(kp.audits)
        attached_sim = kp.attached_sim
        seen_calls: set[str] = set()

        for _ in range(2):
            raw = await self.ollama.chat(messages=messages, tools=RACE_ENGINEER_TOOLS)
            assistant_msg = raw.get("message", {}) or {}
            tool_calls = assistant_msg.get("tool_calls") or []
            if not tool_calls:
                content = _clean_reply(str(assistant_msg.get("content", "")))
                final_reply = await self._ensure_target_language(
                    content, req.language, kp.fallback_reply
                )
                return ChatResponse(
                    reply=final_reply,
                    mode=provider,
                    model=model_name,
                    metrics=kp.metrics,
                    tool_calls=audits,
                    attached_simulation=attached_sim,
                )

            messages.append(assistant_msg)
            any_new = False
            for tc in tool_calls:
                fn = tc.get("function", {}) or {}
                t_name = str(fn.get("name", ""))
                t_args = fn.get("arguments", {})
                if isinstance(t_args, str):
                    try:
                        t_args = json.loads(t_args)
                    except json.JSONDecodeError:
                        t_args = {}
                call_sig = f"{t_name}:{json.dumps(t_args, sort_keys=True)}"
                if call_sig in seen_calls:
                    continue
                seen_calls.add(call_sig)
                any_new = True
                sim_obj = None
                try:
                    result_dict, sim_obj, summary = self._execute_tool(
                        t_name, t_args, req.race_id, req.language == "en"
                    )
                    audits.append(ToolCallAudit(name=t_name, arguments=t_args, summary=summary))
                except Exception as exc:  # the model may ask for a driver or race that is not there
                    result_dict = {"error": str(exc) or type(exc).__name__}
                if sim_obj is not None:
                    attached_sim = sim_obj
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.get("id", "call_0"),
                        "content": _facts_json(result_dict),
                    }
                )
            if not any_new:
                break

        # Guaranteed final synthesis turn with tools disabled (English-first)
        messages.append(
            {
                "role": "user",
                "content": (
                    "Now answer my question from the data above in 2-5 short sentences. "
                    + _REPLY_IN[req.language]
                ),
            }
        )
        final_raw = await self.ollama.chat(messages=messages, tools=None)
        raw_final = _clean_reply(str((final_raw.get("message") or {}).get("content", "")))
        audit_fb = (
            ("Computed data: " if req.language == "en" else "Hesaplanan veriler: ")
            + " | ".join(a.summary for a in audits)
            if audits
            else kp.fallback_reply
        )
        final_content = await self._ensure_target_language(raw_final, req.language, audit_fb)

        return ChatResponse(
            reply=final_content,
            mode=provider,
            model=model_name,
            metrics=kp.metrics,
            tool_calls=audits,
            attached_simulation=attached_sim,
        )

    async def suggest_prompts(self, req: SuggestionsRequest) -> SuggestionsResponse:
        """Generate race-aware, conversation-aware prompt suggestions using the connected local AI."""
        if req.game is not None:
            return SuggestionsResponse(
                suggestions=game_suggestions(req.game, req.language == "en"),
                source="deterministic_offline",
                model="deterministic-offline",
            )
        cal = self.store.get_calibration(req.race_id)
        avail = [r.driver for r in cal.driver_residuals]
        top_drivers = sorted(cal.driver_residuals, key=lambda r: r.pace_offset_sec)[:4]
        top_codes = [d.driver for d in top_drivers]
        sel_drv = (
            req.selected_driver.upper()
            if req.selected_driver and req.selected_driver.upper() in avail
            else (top_codes[0] if top_codes else (avail[0] if avail else "LEC"))
        )
        rival = next((d for d in top_codes if d != sel_drv), avail[min(1, len(avail) - 1)] if avail else "VER")

        has_rain = False
        radar_summary = ""
        radar_path = self.store.race_dir(req.race_id) / "weather_radar.json"
        if radar_path.is_file():
            with contextlib.suppress(Exception):
                rd = json.loads(radar_path.read_text(encoding="utf-8"))
                frames = rd.get("frames") or []
                max_rain = max(
                    (float(f.get("center", {}).get("precipitation_mm") or 0.0) for f in frames),
                    default=0.0,
                )
                has_rain = max_rain >= 0.15
                radar_summary = f"max_rain={max_rain:.2f}mm/h"

        fallback = _build_race_aware_fallback_suggestions(
            race_id=req.race_id,
            language=req.language,
            selected_driver=sel_drv,
            rival_driver=rival,
            year=cal.year,
            has_rain=has_rain,
            active_tab=req.active_tab,
        )

        # These questions appear without being asked for, so a paid service must not write them
        if is_cloud_url(self.ollama.base_url):
            return SuggestionsResponse(
                suggestions=fallback,
                source="deterministic_offline",
                model="deterministic-offline",
            )

        health = await self.ollama.health()
        if not (
            health.available
            and health.model_installed
            and health.provider in ("ollama", "openai_compatible")
        ):
            return SuggestionsResponse(
                suggestions=fallback,
                source="deterministic_offline",
                model="deterministic-offline",
            )

        cache_key = (req.race_id, sel_drv, req.active_tab, req.language, health.model)
        if not req.force_refresh and not req.history and cache_key in self._suggestion_cache:
            return SuggestionsResponse(
                suggestions=self._suggestion_cache[cache_key],
                source=health.provider,
                model=health.model,
            )

        hist_excerpt = [
            {"role": m.role, "content": m.content[:140]}
            for m in req.history[-4:]
        ]
        ctx = {
            "race_id": req.race_id,
            "year": cal.year,
            "gp": cal.gp,
            "total_laps": cal.total_laps,
            "selected_driver": sel_drv,
            "fastest_drivers": top_codes,
            "active_tab": req.active_tab,
            "has_rain": has_rain,
            "weather_note": radar_summary,
            "recent_chat": hist_excerpt,
        }
        # Always prompt in compact English to reduce token usage and improve local LLM reliability
        sys_msg = (
            "Return ONLY a JSON array of 4 short clickable "
            f"{'Turkish' if req.language == 'tr' else 'English'} F1 questions (<58 chars each) "
            "tailored to the JSON context. Mix these kinds: what if a driver pitted on another lap or tyre, "
            "compare two drivers, best strategy for a driver, why a driver won or lost places. "
            "No trivia, no markdown, no explanations."
        )
        try:
            raw = await self.ollama.chat(
                messages=[
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": json.dumps(ctx, ensure_ascii=False)},
                ],
                tools=None,
                temperature=0.35,
            )
            parsed = _parse_suggestions_list(str((raw.get("message") or {}).get("content", "")), limit=4)
            if len(parsed) < 2:
                return SuggestionsResponse(
                    suggestions=fallback,
                    source="deterministic_offline",
                    model="deterministic-offline",
                )

            # Verify language & guard against CJK/foreign script; translate array if locale=='tr' or drifted
            joined = " | ".join(parsed)
            issue = detect_language_issue(joined, req.language)
            if issue is not None:
                target_name = "Turkish" if req.language == "tr" else "English"
                tr_raw = await self.ollama.chat(
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                f"Translate each item in this JSON array into short natural {target_name} "
                                "(<58 chars each). Keep driver codes exact. Return ONLY a JSON array, "
                                "no Chinese or other scripts."
                            ),
                        },
                        {"role": "user", "content": json.dumps(parsed, ensure_ascii=False)},
                    ],
                    tools=None,
                    temperature=0.1,
                )
                translated = _parse_suggestions_list(
                    str((tr_raw.get("message") or {}).get("content", "")), limit=4
                )
                if len(translated) >= 2 and detect_language_issue(" | ".join(translated), req.language) != "foreign_script":
                    parsed = translated
                else:
                    return SuggestionsResponse(
                        suggestions=fallback,
                        source="deterministic_offline",
                        model="deterministic-offline",
                    )

            for fb in fallback:
                if len(parsed) >= 4:
                    break
                if fb.lower() not in {p.lower() for p in parsed}:
                    parsed.append(fb)
            final_list = parsed[:4]
            if not req.history:
                self._suggestion_cache[cache_key] = final_list
            return SuggestionsResponse(
                suggestions=final_list,
                source=health.provider,
                model=health.model,
            )
        except Exception:
            return SuggestionsResponse(
                suggestions=fallback,
                source="deterministic_offline",
                model="deterministic-offline",
            )
