"""World Destructors' Championship — F1 crash & part cost Excel-style ledger (2022–2026)."""

from __future__ import annotations

import csv
import io
import json
import math
import uuid
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from f1_data_pipeline.github_datasets import GitHubDatasetStore, _find_col

DEFAULT_BUDGET_CAP_USD = 135_000_000

DEFAULT_PARTS: list[dict[str, Any]] = [
    {"key": "front_wing", "label_tr": "Ön Kanat", "label_en": "Front Wing", "unit_cost_usd": 125_000},
    {"key": "rear_wing", "label_tr": "Arka Kanat & DRS", "label_en": "Rear Wing & DRS", "unit_cost_usd": 85_000},
    {"key": "floor", "label_tr": "Taban & Kenar", "label_en": "Floor & Edge", "unit_cost_usd": 225_000},
    {"key": "sidepod", "label_tr": "Sidepod / Karoser", "label_en": "Sidepod / Bodywork", "unit_cost_usd": 225_000},
    {"key": "suspension", "label_tr": "Süspansiyon", "label_en": "Suspension", "unit_cost_usd": 125_000},
    {"key": "gearbox", "label_tr": "Vites Kutusu", "label_en": "Gearbox", "unit_cost_usd": 500_000},
    {"key": "monocoque", "label_tr": "Şasi / Monokok", "label_en": "Survival Cell / Monocoque", "unit_cost_usd": 675_000},
    {"key": "brakes", "label_tr": "Fren Sistemi", "label_en": "Brakes & Ducts", "unit_cost_usd": 55_000},
    {"key": "wheel", "label_tr": "Jant & Tekerlek", "label_en": "Wheel / Rim", "unit_cost_usd": 25_000},
    {"key": "power_unit", "label_tr": "Güç Ünitesi / ICE", "label_en": "Power Unit / ICE", "unit_cost_usd": 1_500_000},
    {"key": "nose_cone", "label_tr": "Burun Konisi / Halo", "label_en": "Nose Cone / Halo", "unit_cost_usd": 65_000},
]


def _default_parts_copy() -> list[dict[str, Any]]:
    return [dict(p) for p in DEFAULT_PARTS]


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        f = float(value)
        return int(f) if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _incident_cost(parts_qty: dict[str, int], price_map: dict[str, int]) -> int:
    return sum(max(0, int(qty)) * int(price_map.get(k, 0)) for k, qty in parts_qty.items())


class DestructorsLedgerStore:
    """Manages editable per-season F1 damage ledgers seeded from real GitHub DNF/DNS results."""

    def __init__(
        self,
        catalog_dir: Path | str = Path("data/catalog"),
        destructors_dir: Path | str = Path("data/destructors"),
    ) -> None:
        self.catalog_dir = Path(catalog_dir)
        self.destructors_dir = Path(destructors_dir)
        self.catalog = GitHubDatasetStore(self.catalog_dir)

    def _file_path(self, year: int) -> Path:
        return self.destructors_dir / f"{year}.json"

    def _seed_from_catalog(self, year: int) -> dict[str, Any]:
        parts = _default_parts_copy()
        try:
            calendar = self.catalog.get_calendar(year)
        except FileNotFoundError:
            calendar = []
        try:
            res_df = self.catalog._read_table(year, "race_results")
        except FileNotFoundError:
            return {
                "year": year,
                "budget_cap_usd": DEFAULT_BUDGET_CAP_USD,
                "parts": parts,
                "incidents": [],
                "is_custom_edited": False,
            }

        round_by_track: dict[str, tuple[int, int]] = {}
        for cal in calendar:
            laps_n = _safe_int(cal.get("laps"), 56) or 56
            rnd = _safe_int(cal.get("round"), 99)
            for key in (cal.get("country", ""), cal.get("city", ""), cal.get("gp_name", "")):
                if key:
                    round_by_track[str(key).strip().lower()] = (rnd, laps_n)

        t_col = _find_col(res_df, "Track")
        p_col = _find_col(res_df, "Position")
        d_col = _find_col(res_df, "Driver")
        tm_col = _find_col(res_df, "Team")
        l_col = _find_col(res_df, "Laps")
        tr_col = _find_col(res_df, "Time/Retired", "Time", "Status")

        incidents: list[dict[str, Any]] = []
        if not (t_col and p_col and d_col and tm_col):
            return {
                "year": year,
                "budget_cap_usd": DEFAULT_BUDGET_CAP_USD,
                "parts": parts,
                "incidents": incidents,
                "is_custom_edited": False,
            }

        for idx, row in res_df.iterrows():
            pos_str = str(row[p_col] or "").strip().upper()
            ret_str = str(row[tr_col] or "").strip().upper() if tr_col else ""
            is_incident = pos_str in ("NC", "DNF", "DNS", "EX") or any(
                tok in ret_str for tok in ("DNF", "DNS", "ACCIDENT", "COLLISION", "CRASH")
            )
            if not is_incident:
                continue

            track = str(row[t_col] or "Unknown").strip()
            driver = str(row[d_col] or "Unknown").strip()
            team = str(row[tm_col] or "Unknown").strip()
            lap_ret = _safe_int(row[l_col], 0) if l_col else 0
            rnd, total_laps = round_by_track.get(track.lower(), (99, 56))
            if rnd == 99:
                for k, v in round_by_track.items():
                    if k and (k in track.lower() or track.lower() in k):
                        rnd, total_laps = v
                        break

            status_label = "DNS" if ("DNS" in pos_str or "DNS" in ret_str) else "DNF"
            if lap_ret <= 2:
                severity = "high"
                note = "İlk tur / start kazası tahmini (düzenlenebilir)"
                dmg = {"front_wing": 1, "suspension": 1, "floor": 1, "wheel": 1}
            elif lap_ret < max(5, int(total_laps * 0.55)):
                severity = "medium"
                note = "Yarış ortası kaza / hasar tahmini (düzenlenebilir)"
                dmg = {"floor": 1, "front_wing": 1, "sidepod": 1}
            else:
                severity = "low"
                if idx % 2 == 0:
                    note = "Geç tur mekanik / vites kutusu arızası tahmini (düzenlenebilir)"
                    dmg = {"gearbox": 1}
                else:
                    note = "Geç tur temas / fren & taban hasarı tahmini (düzenlenebilir)"
                    dmg = {"brakes": 1, "floor": 1}

            incidents.append(
                {
                    "id": f"{year}_{rnd}_{driver[:3].upper()}_{idx}",
                    "round": rnd,
                    "track": track,
                    "driver": driver,
                    "team": team,
                    "lap_retired": lap_ret,
                    "status": status_label,
                    "severity": severity,
                    "note": note,
                    "estimated": True,
                    "parts": dmg,
                }
            )

        incidents.sort(key=lambda x: (x["round"], x["track"], x["team"], x["driver"]))
        return {
            "year": year,
            "budget_cap_usd": DEFAULT_BUDGET_CAP_USD,
            "parts": parts,
            "incidents": incidents,
            "is_custom_edited": False,
        }

    def _compute_view(self, raw: dict[str, Any]) -> dict[str, Any]:
        year = int(raw["year"])
        budget_cap = max(1_000_000, _safe_int(raw.get("budget_cap_usd"), DEFAULT_BUDGET_CAP_USD))
        parts = raw.get("parts") or _default_parts_copy()
        price_map = {str(p["key"]): max(0, _safe_int(p.get("unit_cost_usd"), 0)) for p in parts}
        part_label_map = {str(p["key"]): str(p.get("label_tr", p["key"])) for p in parts}

        incidents_raw = raw.get("incidents") or []
        try:
            # Incidents name races as the results do, so the results also give the race list
            ordered_tracks = self.catalog.get_raced_tracks(year)
            if not ordered_tracks:
                calendar = self.catalog.get_calendar(year)
                ordered_tracks = [
                    str(c.get("country") or c.get("gp_name") or "").strip() for c in calendar
                ]
        except FileNotFoundError:
            ordered_tracks = []

        race_cols_set: set[str] = set()
        race_cols: list[str] = []
        for tr in ordered_tracks:
            if tr and tr not in race_cols_set:
                race_cols.append(tr)
                race_cols_set.add(tr)

        enriched_incidents: list[dict[str, Any]] = []
        team_map: dict[str, dict[str, Any]] = {}
        driver_map: dict[str, dict[str, Any]] = {}
        race_cost_totals: dict[str, int] = {}
        part_cost_totals: dict[str, int] = {k: 0 for k in price_map}
        total_cost = 0

        for inc in incidents_raw:
            track = str(inc.get("track") or "Unknown").strip()
            if track and track not in race_cols_set:
                race_cols.append(track)
                race_cols_set.add(track)
            team = str(inc.get("team") or "Unknown").strip()
            driver = str(inc.get("driver") or "Unknown").strip()
            raw_parts = inc.get("parts") or {}
            clean_parts = {str(k): max(0, _safe_int(v, 0)) for k, v in raw_parts.items() if _safe_int(v, 0) > 0}
            cost = _incident_cost(clean_parts, price_map)
            total_cost += cost
            race_cost_totals[track] = race_cost_totals.get(track, 0) + cost

            for pk, qty in clean_parts.items():
                part_cost_totals[pk] = part_cost_totals.get(pk, 0) + qty * price_map.get(pk, 0)

            enriched_incidents.append(
                {
                    "id": str(inc.get("id") or uuid.uuid4().hex[:8]),
                    "round": _safe_int(inc.get("round"), 99),
                    "track": track,
                    "driver": driver,
                    "team": team,
                    "lap_retired": _safe_int(inc.get("lap_retired"), 0),
                    "status": str(inc.get("status") or "DNF"),
                    "severity": str(inc.get("severity") or "medium"),
                    "note": str(inc.get("note") or ""),
                    "estimated": bool(inc.get("estimated", False)),
                    "parts": clean_parts,
                    "total_cost_usd": cost,
                }
            )

            t_entry = team_map.setdefault(
                team,
                {
                    "team": team,
                    "total_cost_usd": 0,
                    "incidents_count": 0,
                    "parts_breakdown": {},
                    "race_costs": {},
                },
            )
            t_entry["total_cost_usd"] += cost
            t_entry["incidents_count"] += 1
            t_entry["race_costs"][track] = t_entry["race_costs"].get(track, 0) + cost
            for pk, qty in clean_parts.items():
                t_entry["parts_breakdown"][pk] = t_entry["parts_breakdown"].get(pk, 0) + qty

            d_entry = driver_map.setdefault(
                driver,
                {
                    "driver": driver,
                    "team": team,
                    "total_cost_usd": 0,
                    "incidents_count": 0,
                    "race_costs": {},
                },
            )
            d_entry["total_cost_usd"] += cost
            d_entry["incidents_count"] += 1
            d_entry["race_costs"][track] = d_entry["race_costs"].get(track, 0) + cost

        race_denom = max(1, len(race_cols))
        team_standings = sorted(
            team_map.values(), key=lambda r: (-r["total_cost_usd"], r["team"])
        )
        for idx, row in enumerate(team_standings, start=1):
            row["rank"] = idx
            row["avg_per_race_usd"] = round(row["total_cost_usd"] / race_denom)
            row["budget_cap_pct"] = round((row["total_cost_usd"] / budget_cap) * 100.0, 2)

        driver_standings = sorted(
            driver_map.values(), key=lambda r: (-r["total_cost_usd"], r["driver"])
        )
        for idx, row in enumerate(driver_standings, start=1):
            row["rank"] = idx
            row["avg_per_race_usd"] = round(row["total_cost_usd"] / race_denom)

        most_exp_race = (
            max(race_cost_totals.items(), key=lambda x: x[1]) if race_cost_totals else ("—", 0)
        )
        most_exp_part_k, most_exp_part_v = (
            max(part_cost_totals.items(), key=lambda x: x[1]) if part_cost_totals else ("front_wing", 0)
        )

        return {
            "year": year,
            "budget_cap_usd": budget_cap,
            "is_custom_edited": bool(raw.get("is_custom_edited", False)),
            "disclaimer_tr": (
                "Kaza kayıtları gerçek DNF/DNS yarış sonuçlarından otomatik oluşturulmuş tahmini başlangıç "
                "verileridir. Her parçanın adedini ve birim maliyetini doğrudan düzenleyip kaydedebilirsiniz."
            ),
            "parts": parts,
            "incidents": enriched_incidents,
            "race_columns": race_cols,
            "team_standings": team_standings,
            "driver_standings": driver_standings,
            "season_totals": {
                "total_cost_usd": total_cost,
                "total_incidents": len(enriched_incidents),
                "avg_per_race_usd": round(total_cost / race_denom),
                "race_count": len(race_cols),
                "most_expensive_race": {"track": most_exp_race[0], "cost_usd": most_exp_race[1]},
                "most_expensive_part": {
                    "key": most_exp_part_k,
                    "label_tr": part_label_map.get(most_exp_part_k, most_exp_part_k),
                    "cost_usd": most_exp_part_v,
                },
            },
        }

    def get_ledger(self, year: int) -> dict[str, Any]:
        path = self._file_path(year)
        if path.is_file():
            raw = json.loads(path.read_text(encoding="utf-8"))
        else:
            raw = self._seed_from_catalog(year)
        return self._compute_view(raw)

    def save_ledger(self, year: int, payload: dict[str, Any]) -> dict[str, Any]:
        self.destructors_dir.mkdir(parents=True, exist_ok=True)
        raw = {
            "year": year,
            "budget_cap_usd": max(1_000_000, _safe_int(payload.get("budget_cap_usd"), DEFAULT_BUDGET_CAP_USD)),
            "parts": payload.get("parts") or _default_parts_copy(),
            "incidents": payload.get("incidents") or [],
            "is_custom_edited": True,
        }
        self._file_path(year).write_text(
            json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return self._compute_view(raw)

    def reset_ledger(self, year: int) -> dict[str, Any]:
        path = self._file_path(year)
        if path.is_file():
            path.unlink()
        return self.get_ledger(year)

    def export_excel_bytes(self, year: int) -> bytes:
        data = self.get_ledger(year)
        wb = Workbook()

        hdr_fill = PatternFill(start_color="E10600", end_color="E10600", fill_type="solid")
        hdr_font = Font(color="FFFFFF", bold=True, size=10)
        bold_font = Font(bold=True, size=10)
        usd_fmt = "$#,##0"
        pct_fmt = "0.00%"

        def _style_header(ws: Any, headers: list[str]) -> None:
            ws.append(headers)
            for col_i in range(1, len(headers) + 1):
                cell = ws.cell(row=1, column=col_i)
                cell.fill = hdr_fill
                cell.font = hdr_font
                cell.alignment = Alignment(horizontal="center", vertical="center")
            ws.freeze_panes = "A2"

        def _autosize(ws: Any) -> None:
            for col in ws.columns:
                max_len = max((len(str(c.value or "")) for c in col), default=8)
                ws.column_dimensions[get_column_letter(col[0].column)].width = min(40, max(10, max_len + 3))

        # Sheet 1: Takim_Ozeti
        ws1 = wb.active
        ws1.title = "Takim_Ozeti"
        _style_header(ws1, ["Sıra", "Takım", "Kaza/Hasar Sayısı", "Toplam Maliyet (USD)", "Yarış Başı Ort. (USD)", "Bütçe Sınırı (%)"])
        for row in data["team_standings"]:
            ws1.append([
                row["rank"],
                row["team"],
                row["incidents_count"],
                row["total_cost_usd"],
                row["avg_per_race_usd"],
                row["budget_cap_pct"] / 100.0,
            ])
            r_idx = ws1.max_row
            ws1.cell(r_idx, 4).number_format = usd_fmt
            ws1.cell(r_idx, 5).number_format = usd_fmt
            ws1.cell(r_idx, 6).number_format = pct_fmt
        ws1.append(["", "TOPLAM", data["season_totals"]["total_incidents"], data["season_totals"]["total_cost_usd"], data["season_totals"]["avg_per_race_usd"], ""])
        tot_r = ws1.max_row
        for c in range(1, 6):
            ws1.cell(tot_r, c).font = bold_font
        ws1.cell(tot_r, 4).number_format = usd_fmt
        ws1.cell(tot_r, 5).number_format = usd_fmt
        _autosize(ws1)

        # Sheet 2: Pilot_Siralamasi
        ws2 = wb.create_sheet("Pilot_Siralamasi")
        _style_header(ws2, ["Sıra", "Pilot", "Takım", "Olay Sayısı", "Toplam Maliyet (USD)", "Yarış Başı Ort. (USD)"])
        for row in data["driver_standings"]:
            ws2.append([
                row["rank"],
                row["driver"],
                row["team"],
                row["incidents_count"],
                row["total_cost_usd"],
                row["avg_per_race_usd"],
            ])
            r_idx = ws2.max_row
            ws2.cell(r_idx, 5).number_format = usd_fmt
            ws2.cell(r_idx, 6).number_format = usd_fmt
        _autosize(ws2)

        # Sheet 3: Yaris_Matrisi (Teams x GPs pivot)
        ws3 = wb.create_sheet("Yaris_Matrisi")
        r_cols = data["race_columns"]
        _style_header(ws3, ["Takım", *r_cols, "TOPLAM (USD)", "ORT/YARIŞ (USD)"])
        for row in data["team_standings"]:
            vals = [row["race_costs"].get(gp, 0) for gp in r_cols]
            ws3.append([row["team"], *vals, row["total_cost_usd"], row["avg_per_race_usd"]])
            r_idx = ws3.max_row
            for c_i in range(2, len(r_cols) + 4):
                ws3.cell(r_idx, c_i).number_format = usd_fmt
        _autosize(ws3)

        # Sheet 4: Kaza_ve_Parca_Detay
        ws4 = wb.create_sheet("Kaza_ve_Parca_Detay")
        part_keys = [p["key"] for p in data["parts"]]
        part_headers = [p["label_tr"] for p in data["parts"]]
        _style_header(ws4, ["Round", "Yarış", "Takım", "Pilot", "Tur", "Durum", *part_headers, "Toplam (USD)", "Not"])
        for inc in data["incidents"]:
            ws4.append([
                inc["round"],
                inc["track"],
                inc["team"],
                inc["driver"],
                inc["lap_retired"],
                inc["status"],
                *[inc["parts"].get(pk, 0) for pk in part_keys],
                inc["total_cost_usd"],
                inc["note"],
            ])
            ws4.cell(ws4.max_row, 7 + len(part_keys)).number_format = usd_fmt
        _autosize(ws4)

        # Sheet 5: Parca_Birim_Fiyatlari
        ws5 = wb.create_sheet("Parca_Birim_Fiyatlari")
        _style_header(ws5, ["Parça Kodu", "Parça (TR)", "Part (EN)", "Birim Maliyet (USD)"])
        for p in data["parts"]:
            ws5.append([p["key"], p["label_tr"], p["label_en"], p["unit_cost_usd"]])
            ws5.cell(ws5.max_row, 4).number_format = usd_fmt
        _autosize(ws5)

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def export_csv_bytes(self, year: int) -> bytes:
        data = self.get_ledger(year)
        part_keys = [p["key"] for p in data["parts"]]
        part_headers = [p["label_tr"] for p in data["parts"]]
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["Round", "Yarış", "Takım", "Pilot", "Tur", "Durum", *part_headers, "Toplam_USD", "Not"])
        for inc in data["incidents"]:
            writer.writerow([
                inc["round"],
                inc["track"],
                inc["team"],
                inc["driver"],
                inc["lap_retired"],
                inc["status"],
                *[inc["parts"].get(pk, 0) for pk in part_keys],
                inc["total_cost_usd"],
                inc["note"],
            ])
        return out.getvalue().encode("utf-8-sig")
