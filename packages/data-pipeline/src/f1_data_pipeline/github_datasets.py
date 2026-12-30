"""Multi-season catalog sync & query hub backed by toUpperCase78/formula1-datasets (2022–2026)."""

from __future__ import annotations

import io
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import httpx
import numpy as np
import pandas as pd

GITHUB_RAW_BASE = "https://raw.githubusercontent.com/toUpperCase78/formula1-datasets/master"
SUPPORTED_SEASONS: list[int] = [2022, 2023, 2024, 2025, 2026]

SEASON_FILES: dict[int, dict[str, str]] = {
    2022: {
        "calendar": "Formula1_2022season_calendar.csv",
        "drivers": "Formula1_2022season_drivers.csv",
        "teams": "Formula1_2022season_teams.csv",
        "race_results": "Formula1_2022season_raceResults.csv",
        "qualifying_results": "Formula1_2022season_qualifyingResults.csv",
    },
    2023: {
        "calendar": "Formula1_2023season_calendar.csv",
        "drivers": "Formula1_2023season_drivers.csv",
        "teams": "Formula1_2023season_teams.csv",
        "race_results": "Formula1_2023season_raceResults.csv",
        "qualifying_results": "Formula1_2023season_qualifyingResults.csv",
    },
    2024: {
        "calendar": "Formula1_2024season_calendar.csv",
        "drivers": "Formula1_2024season_drivers.csv",
        "teams": "Formula1_2024season_teams.csv",
        "race_results": "Formula1_2024season_raceResults.csv",
        "qualifying_results": "Formula1_2024season_qualifyingResults.csv",
    },
    2025: {
        "calendar": "Formula1_2025Season_Calendar.csv",
        "drivers": "Formula1_2025Season_Drivers.csv",
        "teams": "Formula1_2025Season_Teams.csv",
        "race_results": "Formula1_2025Season_RaceResults.csv",
        "qualifying_results": "Formula1_2025Season_QualifyingResults.csv",
    },
    2026: {
        "calendar": "Formula1_2026Season_Calendar.csv",
        "drivers": "Formula1_2026Season_Drivers.csv",
        "teams": "Formula1_2026Season_Teams.csv",
        "race_results": "Formula1_2026Season_RaceResults.csv",
        "qualifying_results": "Formula1_2026Season_QualifyingResults.csv",
    },
}


def _sql_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace("'", "''")


def _clean_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    return df.where(pd.notna(df), None).to_dict(orient="records")


def _parse_numeric_points(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").fillna(0.0)


def _normalize_col(name: str) -> str:
    return "".join(ch.lower() for ch in str(name) if ch.isalnum())


def _find_col(df: pd.DataFrame, *candidates: str) -> str | None:
    norm_map = {_normalize_col(c): c for c in df.columns}
    for cand in candidates:
        found = norm_map.get(_normalize_col(cand))
        if found:
            return found
    return None


# A lap this much slower than the median was spoiled by traffic, a mistake or rain
MAX_QUALIFYING_GAP_PCT = 3.5


def _race_day(text: str, year: int) -> date | None:
    """Day of a DD/MM/YYYY calendar entry. The season is known, and the source mistypes years."""
    try:
        day, month, _ = (int(part) for part in text.split("/"))
        return date(year, month, day)
    except ValueError:
        return None


def _lap_seconds(text: str) -> float | None:
    minutes, _, seconds = str(text).strip().rpartition(":")
    try:
        return float(minutes or 0) * 60 + float(seconds)
    except ValueError:
        return None


def qualifying_pace(rows: list[dict[str, Any]]) -> dict[int, float]:
    """Pace per car number from Q1/Q2/Q3 times, corrected for the track getting faster."""
    times: dict[int, list[float | None]] = {}
    for row in rows:
        if str(row["number"]).isdigit():
            times[int(row["number"])] = [_lap_seconds(row[q]) for q in ("q1", "q2", "q3")]

    level = [1.0, 1.0, 1.0]
    for q in (1, 2):
        gains = [t[q] / t[q - 1] for t in times.values() if t[q] and t[q - 1]]
        level[q] = level[q - 1] * (float(np.median(gains)) if gains else 1.0)
    best = {
        number: min(t / level[q] for q, t in enumerate(laps) if t)
        for number, laps in times.items()
        if any(laps)
    }
    if len(best) < 5:
        return {}
    median = float(np.median(list(best.values())))
    gaps = {number: 100 * (t / median - 1) for number, t in best.items()}
    return {n: round(g, 4) for n, g in gaps.items() if g <= MAX_QUALIFYING_GAP_PCT}


class GitHubDatasetStore:
    """Downloads, caches (Parquet), and queries multi-season F1 datasets from GitHub."""

    def __init__(self, catalog_dir: Path | str = Path("data/catalog")) -> None:
        self.catalog_dir = Path(catalog_dir)

    def season_dir(self, year: int) -> Path:
        return self.catalog_dir / str(year)

    def list_available_seasons(self) -> list[int]:
        if not self.catalog_dir.is_dir():
            return []
        found: list[int] = []
        for year in SUPPORTED_SEASONS:
            if (self.season_dir(year) / "calendar.parquet").is_file():
                found.append(year)
        return sorted(found, reverse=True)

    def sync_season(
        self,
        year: int,
        force: bool = False,
        client: httpx.Client | None = None,
    ) -> dict[str, int]:
        if year not in SEASON_FILES:
            raise ValueError(f"Unsupported season year: {year}. Expected one of {SUPPORTED_SEASONS}.")

        target = self.season_dir(year)
        target.mkdir(parents=True, exist_ok=True)
        counts: dict[str, int] = {}

        owns_client = client is None
        http = client or httpx.Client(timeout=25.0)
        try:
            for key, filename in SEASON_FILES[year].items():
                out_path = target / f"{key}.parquet"
                if out_path.is_file() and not force:
                    counts[key] = len(pd.read_parquet(out_path))
                    continue

                url = f"{GITHUB_RAW_BASE}/{filename}"
                resp = http.get(url)
                resp.raise_for_status()
                df = pd.read_csv(io.BytesIO(resp.content))
                # Normalize object columns cleanly to string/None for Arrow compatibility
                for col in df.columns:
                    if df[col].dtype == object:
                        df[col] = df[col].where(pd.notna(df[col]), None)
                df.to_parquet(out_path, index=False)
                counts[key] = int(len(df))
        finally:
            if owns_client:
                http.close()

        return counts

    def sync_all(
        self, years: list[int] | None = None, force: bool = False
    ) -> dict[int, dict[str, int]]:
        target_years = years or list(SUPPORTED_SEASONS)
        summary: dict[int, dict[str, int]] = {}
        with httpx.Client(timeout=25.0) as client:
            for year in target_years:
                summary[year] = self.sync_season(year, force=force, client=client)
        return summary

    def _read_table(self, year: int, table: str) -> pd.DataFrame:
        path = self.season_dir(year) / f"{table}.parquet"
        if not path.is_file():
            raise FileNotFoundError(
                f"Catalog table '{table}' for season {year} not synced yet."
            )
        with duckdb.connect(":memory:") as con:
            return con.execute(f"SELECT * FROM read_parquet('{_sql_path(path)}')").df()

    def get_calendar(self, year: int) -> list[dict[str, Any]]:
        cal_df = self._read_table(year, "calendar")
        try:
            res_df = self._read_table(year, "race_results")
        except FileNotFoundError:
            res_df = pd.DataFrame()

        # Build winner & winning team lookup by track / country
        winners: dict[str, dict[str, str]] = {}
        if not res_df.empty:
            t_col = _find_col(res_df, "Track")
            p_col = _find_col(res_df, "Position")
            d_col = _find_col(res_df, "Driver")
            tm_col = _find_col(res_df, "Team")
            fl_col = _find_col(res_df, "Fastest Lap Time")
            if t_col and p_col and d_col:
                p1_rows = res_df.loc[res_df[p_col].astype(str).str.strip() == "1"]
                for _, row in p1_rows.iterrows():
                    tk = str(row[t_col]).strip().lower()
                    winners[tk] = {
                        "winner": str(row[d_col] or ""),
                        "winner_team": str(row[tm_col] or "") if tm_col else "",
                        "winning_fastest_lap": str(row[fl_col] or "") if fl_col else "",
                    }

        c_round = _find_col(cal_df, "Round")
        c_date = _find_col(cal_df, "Race Date")
        c_gp = _find_col(cal_df, "GP Name")
        c_country = _find_col(cal_df, "Country")
        c_city = _find_col(cal_df, "City")
        c_circuit = _find_col(cal_df, "Circuit Name")
        c_laps = _find_col(cal_df, "Number of Laps")
        c_len = _find_col(cal_df, "Circuit Length(km)")
        c_dist = _find_col(cal_df, "Race Distance(km)")
        c_rec = _find_col(cal_df, "Lap Record")
        c_owner = _find_col(cal_df, "Record Owner")
        c_ryear = _find_col(cal_df, "Record Year")

        items: list[dict[str, Any]] = []
        for idx, row in cal_df.iterrows():
            country = str(row[c_country] or "") if c_country else ""
            gp_name = str(row[c_gp] or "") if c_gp else ""
            win_info = winners.get(country.lower())
            if not win_info:
                # Substring fallback (e.g., "United Arab Emirates" <-> "Abu Dhabi")
                for key, val in winners.items():
                    if key in gp_name.lower() or key in country.lower():
                        win_info = val
                        break
            items.append(
                {
                    "year": year,
                    "round": int(row[c_round]) if c_round and pd.notna(row[c_round]) else idx + 1,
                    "race_date": str(row[c_date] or "") if c_date else "",
                    "gp_name": gp_name,
                    "country": country,
                    "city": str(row[c_city] or "") if c_city else "",
                    "circuit_name": str(row[c_circuit] or "") if c_circuit else "",
                    "laps": int(row[c_laps]) if c_laps and pd.notna(row[c_laps]) else None,
                    "circuit_length_km": (
                        float(row[c_len]) if c_len and pd.notna(row[c_len]) else None
                    ),
                    "race_distance_km": (
                        float(row[c_dist]) if c_dist and pd.notna(row[c_dist]) else None
                    ),
                    "lap_record": str(row[c_rec] or "") if c_rec else "",
                    "record_owner": str(row[c_owner] or "") if c_owner else "",
                    "record_year": (
                        str(row[c_ryear]).replace(".0", "")
                        if c_ryear and pd.notna(row[c_ryear])
                        else ""
                    ),
                    "winner": win_info["winner"] if win_info else None,
                    "winner_team": win_info["winner_team"] if win_info else None,
                }
            )
        return items

    def get_drivers(self, year: int) -> list[dict[str, Any]]:
        return _clean_records(self._read_table(year, "drivers"))

    def get_teams(self, year: int) -> list[dict[str, Any]]:
        return _clean_records(self._read_table(year, "teams"))

    def get_race_results(self, year: int, track: str | None = None) -> list[dict[str, Any]]:
        df = self._read_table(year, "race_results")
        t_col = _find_col(df, "Track")
        if track and t_col:
            df = df.loc[df[t_col].astype(str).str.lower() == track.strip().lower()]
        return _clean_records(df)

    def get_standings(self, year: int) -> dict[str, Any]:
        res_df = self._read_table(year, "race_results")
        try:
            drv_meta_df = self._read_table(year, "drivers")
        except FileNotFoundError:
            drv_meta_df = pd.DataFrame()
        try:
            team_meta_df = self._read_table(year, "teams")
        except FileNotFoundError:
            team_meta_df = pd.DataFrame()

        d_col = _find_col(res_df, "Driver")
        tm_col = _find_col(res_df, "Team")
        p_col = _find_col(res_df, "Position")
        pts_col = _find_col(res_df, "Points")
        grid_col = _find_col(res_df, "Starting Grid")

        if not (d_col and tm_col and p_col and pts_col):
            raise ValueError(f"Unexpected race_results CSV schema for season {year}.")

        work = res_df.copy()
        work["_pts"] = _parse_numeric_points(work[pts_col])
        work["_pos_num"] = pd.to_numeric(work[p_col], errors="coerce")
        work["_grid_num"] = (
            pd.to_numeric(work[grid_col], errors="coerce") if grid_col else pd.Series(dtype=float)
        )
        work["_win"] = (work["_pos_num"] == 1).astype(int)
        work["_podium"] = (work["_pos_num"] <= 3).astype(int)
        work["_pole"] = (work["_grid_num"] == 1).astype(int) if grid_col else 0

        # Enrich driver bios
        drv_info: dict[str, dict[str, Any]] = {}
        if not drv_meta_df.empty:
            dm_name = _find_col(drv_meta_df, "Driver")
            dm_abbr = _find_col(drv_meta_df, "Abbreviation")
            dm_num = _find_col(drv_meta_df, "Race Number", "No")
            dm_cty = _find_col(drv_meta_df, "Country")
            if dm_name:
                for _, r in drv_meta_df.iterrows():
                    drv_info[str(r[dm_name]).strip()] = {
                        "abbreviation": str(r[dm_abbr] or "") if dm_abbr else "",
                        "number": str(r[dm_num] or "").replace(".0", "") if dm_num else "",
                        "country": str(r[dm_cty] or "") if dm_cty else "",
                    }

        drv_agg = (
            work.groupby(d_col, sort=False)
            .agg(
                team=(tm_col, "last"),
                points=("_pts", "sum"),
                wins=("_win", "sum"),
                podiums=("_podium", "sum"),
                poles=("_pole", "sum"),
                races=("_pts", "count"),
            )
            .reset_index()
            .sort_values(["points", "wins", "podiums"], ascending=[False, False, False])
            .reset_index(drop=True)
        )

        driver_standings: list[dict[str, Any]] = []
        for idx, r in drv_agg.iterrows():
            name = str(r[d_col]).strip()
            meta = drv_info.get(name, {})
            driver_standings.append(
                {
                    "position": idx + 1,
                    "driver": name,
                    "abbreviation": meta.get("abbreviation", name[:3].upper()),
                    "number": meta.get("number", ""),
                    "country": meta.get("country", ""),
                    "team": str(r["team"] or ""),
                    "points": round(float(r["points"]), 1),
                    "wins": int(r["wins"]),
                    "podiums": int(r["podiums"]),
                    "poles": int(r["poles"]),
                    "races": int(r["races"]),
                }
            )

        # Enrich team bios
        tm_info: dict[str, dict[str, Any]] = {}
        if not team_meta_df.empty:
            tn_col = _find_col(team_meta_df, "Team")
            tf_col = _find_col(team_meta_df, "Full Team Name")
            tb_col = _find_col(team_meta_df, "Base")
            tc_col = _find_col(team_meta_df, "Team Chief")
            tch_col = _find_col(team_meta_df, "Chassis")
            tpu_col = _find_col(team_meta_df, "Power Unit")
            if tn_col:
                for _, r in team_meta_df.iterrows():
                    tm_info[str(r[tn_col]).strip()] = {
                        "full_name": str(r[tf_col] or "") if tf_col else "",
                        "base": str(r[tb_col] or "") if tb_col else "",
                        "team_chief": str(r[tc_col] or "") if tc_col else "",
                        "chassis": str(r[tch_col] or "") if tch_col else "",
                        "power_unit": str(r[tpu_col] or "") if tpu_col else "",
                    }

        tm_agg = (
            work.groupby(tm_col, sort=False)
            .agg(
                points=("_pts", "sum"),
                wins=("_win", "sum"),
                podiums=("_podium", "sum"),
            )
            .reset_index()
            .sort_values(["points", "wins", "podiums"], ascending=[False, False, False])
            .reset_index(drop=True)
        )
        team_standings: list[dict[str, Any]] = []
        for idx, r in tm_agg.iterrows():
            tname = str(r[tm_col]).strip()
            tmeta = tm_info.get(tname, {})
            team_standings.append(
                {
                    "position": idx + 1,
                    "team": tname,
                    "full_name": tmeta.get("full_name", tname),
                    "base": tmeta.get("base", ""),
                    "team_chief": tmeta.get("team_chief", ""),
                    "chassis": tmeta.get("chassis", ""),
                    "power_unit": tmeta.get("power_unit", ""),
                    "points": round(float(r["points"]), 1),
                    "wins": int(r["wins"]),
                    "podiums": int(r["podiums"]),
                }
            )

        return {
            "year": year,
            "source": "toUpperCase78/formula1-datasets",
            "drivers": driver_standings,
            "constructors": team_standings,
        }

    def get_qualifying(self, year: int, track: str | None = None) -> dict[str, Any]:
        """Return Q1/Q2/Q3 qualifying classification table for a season/track."""
        df = self._read_table(year, "qualifying_results")
        t_col = _find_col(df, "Track")
        tracks: list[str] = []
        if t_col:
            seen: set[str] = set()
            for raw_t in df[t_col].dropna().astype(str).tolist():
                st = raw_t.strip()
                if st and st not in seen:
                    tracks.append(st)
                    seen.add(st)

        selected_track = track.strip() if track else (tracks[0] if tracks else "")
        sub = df
        if selected_track and t_col:
            sub = df.loc[df[t_col].astype(str).str.strip().str.lower() == selected_track.lower()].copy()

        p_col = _find_col(sub, "Position")
        d_col = _find_col(sub, "Driver")
        tm_col = _find_col(sub, "Team")
        no_col = _find_col(sub, "No")
        q1_col = _find_col(sub, "Q1")
        q2_col = _find_col(sub, "Q2")
        q3_col = _find_col(sub, "Q3")
        l_col = _find_col(sub, "Laps")

        rows: list[dict[str, Any]] = []
        for idx, r in sub.iterrows():
            pos_raw = str(r[p_col] or "").strip() if p_col else str(idx + 1)
            rows.append(
                {
                    "position": int(pos_raw) if pos_raw.isdigit() else 99,
                    "position_label": pos_raw or str(idx + 1),
                    "number": str(r[no_col] or "").replace(".0", "") if no_col else "",
                    "driver": str(r[d_col] or "").strip() if d_col else "",
                    "team": str(r[tm_col] or "").strip() if tm_col else "",
                    "q1": str(r[q1_col] or "") if q1_col and pd.notna(r[q1_col]) else "",
                    "q2": str(r[q2_col] or "") if q2_col and pd.notna(r[q2_col]) else "",
                    "q3": str(r[q3_col] or "") if q3_col and pd.notna(r[q3_col]) else "",
                    "laps": int(pd.to_numeric(r[l_col], errors="coerce")) if l_col and pd.notna(pd.to_numeric(r[l_col], errors="coerce")) else 0,
                }
            )
        rows.sort(key=lambda x: x["position"])
        return {
            "year": year,
            "track": selected_track,
            "tracks": tracks,
            "results": rows,
        }

    def get_qualifying_pace(self, year: int, race_date: str | None, gp: str) -> dict[int, float]:
        """One-lap pace per car number, in percent against the median car (negative is faster).

        The weekend is found by race date (YYYY-MM-DD), or by track name when the date is unknown.
        """
        try:
            calendar = self.get_calendar(year)
            tracks = self.get_qualifying(year)["tracks"]
        except FileNotFoundError:
            return {}
        track = next((t for t in tracks if t.lower() == gp.lower()), None)
        if race_date:
            # Both tables list the season's races in order; a cancelled race has no date
            days = [d for d in (_race_day(c["race_date"], year) for c in calendar) if d]
            day = date.fromisoformat(race_date)
            near = [i for i, d in enumerate(days) if abs((d - day).days) <= 1]
            track = tracks[near[0]] if near and len(days) == len(tracks) else None
        if track is None:
            return {}
        return qualifying_pace(self.get_qualifying(year, track)["results"])

    def get_season_analytics(self, year: int) -> dict[str, Any]:
        """Compute Teammate H2H (Quali & Race), Start Masters, and Circuit DNA profiles."""
        res_df = self._read_table(year, "race_results")
        try:
            q_df = self._read_table(year, "qualifying_results")
        except FileNotFoundError:
            q_df = pd.DataFrame()
        try:
            cal_items = self.get_calendar(year)
        except FileNotFoundError:
            cal_items = []

        t_col = _find_col(res_df, "Track")
        tm_col = _find_col(res_df, "Team")
        d_col = _find_col(res_df, "Driver")
        p_col = _find_col(res_df, "Position")
        g_col = _find_col(res_df, "Starting Grid")
        pts_col = _find_col(res_df, "Points")

        work = res_df.copy()
        work["_pos"] = pd.to_numeric(work[p_col], errors="coerce") if p_col else np.nan
        work["_grid"] = pd.to_numeric(work[g_col], errors="coerce") if g_col else np.nan
        work["_pts"] = _parse_numeric_points(work[pts_col]) if pts_col else 0.0

        # Quali lookup: (track_lower, team_lower) -> list[(driver, q_pos)]
        quali_map: dict[tuple[str, str], dict[str, float]] = {}
        if not q_df.empty:
            qt_c = _find_col(q_df, "Track")
            qtm_c = _find_col(q_df, "Team")
            qd_c = _find_col(q_df, "Driver")
            qp_c = _find_col(q_df, "Position")
            if qt_c and qtm_c and qd_c and qp_c:
                for _, qr in q_df.iterrows():
                    qp_val = pd.to_numeric(qr[qp_c], errors="coerce")
                    if pd.isna(qp_val):
                        continue
                    key = (str(qr[qt_c]).strip().lower(), str(qr[qtm_c]).strip().lower())
                    quali_map.setdefault(key, {})[str(qr[qd_c]).strip()] = float(qp_val)

        # Teammate H2H
        teammate_h2h: list[dict[str, Any]] = []
        if t_col and tm_col and d_col:
            for team_name, tdf in work.groupby(tm_col, sort=False):
                drv_counts = tdf[d_col].astype(str).str.strip().value_counts()
                if len(drv_counts) < 2:
                    continue
                drv_a, drv_b = str(drv_counts.index[0]), str(drv_counts.index[1])
                sub_a = tdf.loc[tdf[d_col].astype(str).str.strip() == drv_a]
                sub_b = tdf.loc[tdf[d_col].astype(str).str.strip() == drv_b]
                race_a_wins = 0
                race_b_wins = 0
                quali_a_wins = 0
                quali_b_wins = 0
                shared_tracks = set(sub_a[t_col].astype(str).str.strip()) & set(
                    sub_b[t_col].astype(str).str.strip()
                )
                for trk in shared_tracks:
                    ra = sub_a.loc[sub_a[t_col].astype(str).str.strip() == trk, "_pos"].iloc[0]
                    rb = sub_b.loc[sub_b[t_col].astype(str).str.strip() == trk, "_pos"].iloc[0]
                    if pd.notna(ra) and pd.notna(rb):
                        if ra < rb:
                            race_a_wins += 1
                        elif rb < ra:
                            race_b_wins += 1
                    qm = quali_map.get((trk.lower(), str(team_name).strip().lower()), {})
                    if drv_a in qm and drv_b in qm:
                        if qm[drv_a] < qm[drv_b]:
                            quali_a_wins += 1
                        elif qm[drv_b] < qm[drv_a]:
                            quali_b_wins += 1

                if len(shared_tracks) >= 2:
                    avg_a = sub_a["_pos"].dropna().mean()
                    avg_b = sub_b["_pos"].dropna().mean()
                    teammate_h2h.append(
                        {
                            "team": str(team_name).strip(),
                            "driver_a": drv_a,
                            "driver_b": drv_b,
                            "races_together": len(shared_tracks),
                            "quali_a": quali_a_wins,
                            "quali_b": quali_b_wins,
                            "race_a": race_a_wins,
                            "race_b": race_b_wins,
                            "points_a": round(float(sub_a["_pts"].sum()), 1),
                            "points_b": round(float(sub_b["_pts"].sum()), 1),
                            "avg_finish_a": round(float(avg_a), 2) if pd.notna(avg_a) else None,
                            "avg_finish_b": round(float(avg_b), 2) if pd.notna(avg_b) else None,
                        }
                    )
            teammate_h2h.sort(key=lambda r: -(r["points_a"] + r["points_b"]))

        # Start Masters (Grid - Finish)
        start_masters: list[dict[str, Any]] = []
        if d_col and tm_col and g_col and p_col:
            valid = work.loc[work["_grid"].notna() & work["_pos"].notna() & (work["_grid"] > 0)].copy()
            valid["_gain"] = valid["_grid"] - valid["_pos"]
            for drv_name, ddf in valid.groupby(d_col, sort=False):
                if len(ddf) < 3:
                    continue
                start_masters.append(
                    {
                        "driver": str(drv_name).strip(),
                        "team": str(ddf[tm_col].iloc[-1]).strip(),
                        "races": int(len(ddf)),
                        "total_positions_gained": int(ddf["_gain"].sum()),
                        "avg_positions_gained": round(float(ddf["_gain"].mean()), 2),
                    }
                )
            start_masters.sort(key=lambda x: (-x["avg_positions_gained"], -x["total_positions_gained"]))

        # Circuit DNA Profiles (5-axis radar: full_throttle, braking, tyre_wear, overtake_diff, sc_risk)
        dna_lookup: dict[str, tuple[int, int, int, int, int, int]] = {
            "monza": (82, 72, 42, 40, 45, 355),
            "jeddah": (78, 56, 48, 55, 82, 344),
            "baku": (70, 82, 52, 48, 86, 351),
            "spa": (75, 58, 70, 38, 58, 342),
            "silverstone": (72, 48, 82, 52, 56, 332),
            "monaco": (42, 86, 56, 98, 90, 290),
            "hungary": (56, 70, 74, 86, 36, 315),
            "hungaroring": (56, 70, 74, 86, 36, 315),
            "singapore": (52, 84, 78, 82, 88, 312),
            "bahrain": (64, 78, 86, 44, 38, 332),
            "suzuka": (66, 52, 84, 70, 50, 330),
            "shanghai": (62, 70, 76, 54, 48, 336),
            "china": (62, 70, 76, 54, 48, 336),
            "melbourne": (70, 62, 58, 62, 72, 334),
            "australia": (70, 62, 58, 62, 72, 334),
            "interlagos": (68, 64, 72, 46, 76, 336),
            "brazil": (68, 64, 72, 46, 76, 336),
            "yas island": (66, 72, 62, 56, 32, 334),
            "abu dhabi": (66, 72, 62, 56, 32, 334),
            "united arab emirates": (66, 72, 62, 56, 32, 334),
            "barcelona": (64, 62, 84, 74, 32, 330),
            "spain": (64, 62, 84, 74, 32, 330),
            "spielberg": (70, 70, 58, 42, 42, 332),
            "austria": (70, 70, 58, 42, 42, 332),
            "zandvoort": (60, 66, 76, 86, 54, 318),
            "imola": (66, 68, 64, 80, 56, 330),
            "miami": (68, 72, 66, 54, 52, 338),
            "montreal": (68, 86, 58, 52, 74, 336),
            "austin": (64, 68, 80, 56, 50, 332),
            "mexico": (66, 78, 62, 58, 50, 352),
            "las vegas": (80, 76, 54, 38, 68, 354),
            "lusail": (70, 52, 88, 64, 38, 334),
            "qatar": (70, 52, 88, 64, 38, 334),
        }
        circuits_dna: list[dict[str, Any]] = []
        for cal in cal_items:
            blob = f"{cal.get('circuit_name', '')} {cal.get('city', '')} {cal.get('country', '')}".lower()
            metrics = (65, 65, 65, 60, 50, 330)
            for key, vals in dna_lookup.items():
                if key in blob:
                    metrics = vals
                    break
            circuits_dna.append(
                {
                    "round": cal["round"],
                    "gp_name": cal["gp_name"],
                    "country": cal["country"],
                    "circuit_name": cal["circuit_name"],
                    "full_throttle": metrics[0],
                    "braking": metrics[1],
                    "tyre_wear": metrics[2],
                    "overtake_difficulty": metrics[3],
                    "sc_risk": metrics[4],
                    "top_speed_kmh": metrics[5],
                }
            )

        return {
            "year": year,
            "teammate_h2h": teammate_h2h,
            "start_masters": start_masters[:15],
            "circuits_dna": circuits_dna,
        }

    def get_raced_tracks(self, year: int) -> list[str]:
        """Names of the races with results, in season order."""
        try:
            results = self._read_table(year, "race_results")
        except FileNotFoundError:
            return []
        column = _find_col(results, "Track")
        if column is None:
            return []
        names = results[column].dropna().astype(str).str.strip()
        return [name for name in names.unique() if name]

    def get_races_left(self, year: int) -> int | None:
        """Races still to come, or None when there is no calendar to count them."""
        try:
            calendar = self.get_calendar(year)
        except FileNotFoundError:
            return None
        if not calendar:
            return None
        if calendar[-1]["winner"]:  # a cancelled race never gets a result
            return 0
        return max(0, len(calendar) - len(self.get_raced_tracks(year)))

    def simulate_championship(
        self,
        year: int,
        remaining_races: int = 5,
        runs: int = 2000,
        random_seed: int = 42,
    ) -> dict[str, Any]:
        """Project WDC & WCC championship title odds via vectorized Monte Carlo."""
        standings = self.get_standings(year)
        res_df = self._read_table(year, "race_results")
        d_col = _find_col(res_df, "Driver")
        tm_col = _find_col(res_df, "Team")
        pts_col = _find_col(res_df, "Points")
        if not (d_col and tm_col and pts_col):
            raise ValueError(f"Unexpected race_results schema for {year}.")

        work = res_df.copy()
        work["_pts"] = _parse_numeric_points(work[pts_col])
        rng = np.random.default_rng(random_seed)
        rem = max(0, min(24, int(remaining_races)))
        left = self.get_races_left(year)
        if left is not None:
            rem = min(rem, left)
        n_runs = max(200, min(10000, int(runs)))

        # Drivers WDC MC
        top_drivers = standings["drivers"][:12]
        n_d = len(top_drivers)
        d_base = np.array([d["points"] for d in top_drivers], dtype=np.float64)
        d_means = np.zeros(n_d, dtype=np.float64)
        d_stds = np.zeros(n_d, dtype=np.float64)
        for i, d in enumerate(top_drivers):
            sub_pts = work.loc[work[d_col].astype(str).str.strip() == d["driver"], "_pts"].to_numpy()
            if len(sub_pts) >= 2:
                d_means[i] = float(np.mean(sub_pts))
                d_stds[i] = max(2.5, float(np.std(sub_pts)))
            else:
                d_means[i] = d["points"] / max(1, d["races"])
                d_stds[i] = 4.0

        d_proj = np.broadcast_to(d_base, (n_runs, n_d)).copy()
        for _ in range(rem):
            add = np.clip(rng.normal(d_means[None, :], d_stds[None, :], size=(n_runs, n_d)), 0.0, 26.0)
            # Occasional DNF (0 pts)
            dnf = rng.random((n_runs, n_d)) < 0.06
            d_proj += np.where(dnf, 0.0, add)

        d_winners = np.argmax(d_proj, axis=1)
        d_ranks = np.empty((n_runs, n_d), dtype=np.int32)
        d_ord = np.argsort(-d_proj, axis=1)
        d_ranks[np.arange(n_runs)[:, None], d_ord] = np.arange(1, n_d + 1)[None, :]

        wdc_out = []
        for i, d in enumerate(top_drivers):
            wdc_out.append(
                {
                    "driver": d["driver"],
                    "team": d["team"],
                    "current_points": d["points"],
                    "expected_final_points": round(float(np.mean(d_proj[:, i])), 1),
                    "title_prob_pct": round(float(np.mean(d_winners == i)) * 100.0, 1),
                    "top3_prob_pct": round(float(np.mean(d_ranks[:, i] <= 3)) * 100.0, 1),
                }
            )
        wdc_out.sort(key=lambda x: (-x["title_prob_pct"], -x["expected_final_points"]))

        # Constructors WCC MC
        teams = standings["constructors"][:10]
        n_t = len(teams)
        t_base = np.array([t["points"] for t in teams], dtype=np.float64)
        t_means = np.zeros(n_t, dtype=np.float64)
        t_stds = np.zeros(n_t, dtype=np.float64)
        t_col = _find_col(work, "Track")
        for i, t in enumerate(teams):
            tdf = work.loc[work[tm_col].astype(str).str.strip() == t["team"]]
            if t_col and not tdf.empty:
                per_race = tdf.groupby(t_col)["_pts"].sum().to_numpy()
                t_means[i] = float(np.mean(per_race))
                t_stds[i] = max(4.0, float(np.std(per_race)))
            else:
                t_means[i] = t["points"] / 10.0
                t_stds[i] = 8.0

        t_proj = np.broadcast_to(t_base, (n_runs, n_t)).copy()
        for _ in range(rem):
            add = np.clip(rng.normal(t_means[None, :], t_stds[None, :], size=(n_runs, n_t)), 0.0, 44.0)
            t_proj += add
        t_winners = np.argmax(t_proj, axis=1)

        wcc_out = []
        for i, t in enumerate(teams):
            wcc_out.append(
                {
                    "team": t["team"],
                    "current_points": t["points"],
                    "expected_final_points": round(float(np.mean(t_proj[:, i])), 1),
                    "title_prob_pct": round(float(np.mean(t_winners == i)) * 100.0, 1),
                }
            )
        wcc_out.sort(key=lambda x: (-x["title_prob_pct"], -x["expected_final_points"]))

        return {
            "year": year,
            "remaining_races": rem,
            "runs": n_runs,
            "wdc": wdc_out,
            "wcc": wcc_out,
        }
