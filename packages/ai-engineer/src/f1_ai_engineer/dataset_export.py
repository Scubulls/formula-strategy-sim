"""One-click Unsloth LoRA fine-tuning JSONL dataset generator from real F1 telemetry & physics."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from f1_data_pipeline.destructors import DestructorsLedgerStore
from f1_data_pipeline.storage import RaceStore

SYSTEM_PROMPT = (
    "Sen F1 Strategy Sim kıdemli yarış mühendisisin. Yalnızca gerçek telemetri, lastik aşınma "
    "kalibrasyonu, hava durumu ve Monte Carlo simülasyon verilerine dayanarak net, sayılara "
    "dayalı ve Türkçe yanıt verirsin. Veri yoksa asla rakam uydurmazsın."
)


def _msg(user_q: str, assistant_a: str) -> str:
    return json.dumps(
        {
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_q},
                {"role": "assistant", "content": assistant_a},
            ]
        },
        ensure_ascii=False,
    )


def build_unsloth_jsonl(
    store: RaceStore,
    catalog_dir: Path,
    destructors: DestructorsLedgerStore,
) -> tuple[str, int]:
    """Generate ChatML/OpenAI-messages JSONL rows ready for Unsloth SFTTrainer."""
    lines: list[str] = []

    for race_meta in store.list_races():
        rid = str(race_meta["race_id"])
        gp = str(race_meta.get("gp") or rid)
        year = int(race_meta.get("year") or 2024)
        total_laps = int(race_meta.get("total_laps") or 0)

        # 1. Calibration & compound degradation Q&A
        try:
            cal = store.get_calibration(rid)
            comp_lines = [
                f"- {c.compound}: temel fark {c.base_offset_sec:+.2f}s, aşınma {c.linear_deg_sec_per_lap:.3f}s/tur, "
                f"uçurum turu ~T{c.cliff_start_lap} (medyan stint {c.median_stint_length:.0f} tur)"
                for c in cal.compounds
            ]
            ans = (
                f"{year} {gp} Grand Prix ({total_laps} tur) kalibrasyon özeti:\n"
                f"Referans tur süresi: {cal.base_lap_time_sec:.2f}s | Yakıt etkisi: {cal.fuel_effect_sec_per_lap:.3f}s/tur\n"
                f"Pit kaybı: Yeşil {cal.pit_loss.green_flag_loss_sec:.1f}s | VSC {cal.pit_loss.vsc_loss_sec:.1f}s | SC {cal.pit_loss.sc_loss_sec:.1f}s\n"
                f"Geçiş için gereken tempo avantajı: +{cal.overtake_delta_sec:.2f}s/tur\n"
                "Lastik hamurları:\n" + "\n".join(comp_lines)
            )
            lines.append(
                _msg(
                    f"{year} {gp} yarışında lastik aşınması ve pit kaybı verileri nedir?",
                    ans,
                )
            )

            # 2. Fastest drivers residual Q&A
            if cal.driver_residuals:
                top5 = sorted(cal.driver_residuals, key=lambda d: d.pace_offset_sec)[:5]
                pace_txt = ", ".join(f"{d.driver} ({d.pace_offset_sec:+.2f}s)" for d in top5)
                lines.append(
                    _msg(
                        f"{year} {gp} yarışında en hızlı temiz tempo kime aitti?",
                        f"Kalibre edilmiş temiz tur hızına göre {year} {gp} ilk 5 pilot: {pace_txt}. "
                        f"Model doğruluk metrikleri: MAE {cal.fit_metrics.lap_time_mae_sec:.2f}s, R² {cal.fit_metrics.r2_score:.2f}.",
                    )
                )

            # 3. Pit strategy / SC recommendation
            if cal.pit_loss.green_flag_loss_sec > cal.pit_loss.sc_loss_sec + 4.0:
                gain = cal.pit_loss.green_flag_loss_sec - cal.pit_loss.sc_loss_sec
                lines.append(
                    _msg(
                        f"{year} {gp} yarışında Güvenlik Aracı çıkarsa pite girmek mantıklı mı?",
                        f"Evet. {year} {gp} pistinde yeşil bayrak pit kaybı {cal.pit_loss.green_flag_loss_sec:.1f}s iken "
                        f"Güvenlik Aracı altında bu kayıp {cal.pit_loss.sc_loss_sec:.1f}s seviyesine düşüyor. "
                        f"Bu yaklaşık {gain:.1f}s doğrudan pist üstü avantaj sağlar; lastik ömrü uygun penceredeyse pit önerilir.",
                    )
                )
        except Exception:
            pass

        # 4. Weather radar summary Q&A
        radar_path = store.race_dir(rid) / "weather_radar.json"
        if radar_path.is_file():
            try:
                rd: dict[str, Any] = json.loads(radar_path.read_text(encoding="utf-8"))
                frames = rd.get("frames") or []
                if frames:
                    max_rain = max(
                        float(f.get("center", {}).get("precipitation_mm") or 0.0) for f in frames
                    )
                    avg_temp = sum(
                        float(f.get("center", {}).get("temp_c") or 0.0) for f in frames
                    ) / len(frames)
                    conds = ", ".join(dict.fromkeys(str(f.get("condition_tr") or "") for f in frames))
                    lines.append(
                        _msg(
                            f"{year} {gp} ({rd.get('race_date', '')}) günü hava durumu nasıldı?",
                            f"{rd.get('circuit_name', gp)} için {rd.get('race_date', '')} Open-Meteo ERA5 verisine göre "
                            f"ortalama hava sıcaklığı {avg_temp:.1f}°C, en yüksek saatlik yağış {max_rain:.2f} mm/sa. "
                            f"Yarış penceresi koşulları: {conds}.",
                        )
                    )
            except Exception:
                pass

    # 5. Season Destructors' Championship Q&A
    for yr in (2022, 2023, 2024, 2025, 2026):
        try:
            ledger = destructors.get_ledger(yr)
            top_teams = ledger["team_standings"][:3]
            if not top_teams:
                continue
            tot = ledger["season_totals"]
            t_str = "; ".join(
                f"{t['rank']}. {t['team']} (${t['total_cost_usd']:,}, %{t['budget_cap_pct']:.2f} bütçe)"
                for t in top_teams
            )
            lines.append(
                _msg(
                    f"{yr} sezonunda en çok hasar maliyeti olan takımlar hangileri?",
                    f"{yr} World Destructors' Championship tahmini özeti: Sezon toplam hasar ${tot['total_cost_usd']:,} "
                    f"({tot['total_incidents']} olay, yarış başı ort. ${tot['avg_per_race_usd']:,}). "
                    f"İlk 3 takım: {t_str}. En pahalı parça grubu: {tot['most_expensive_part']['label_tr']} "
                    f"(${tot['most_expensive_part']['cost_usd']:,}).",
                )
            )
        except Exception:
            pass

    if not lines:
        lines.append(
            _msg(
                "Sistemde henüz yarış verisi yoksa nasıl davranmalısın?",
                "Veri yoksa tahmini rakam uydurmam; kullanıcıdan ilgili yarışı Race Center veya Seasons sekmesinden içeri aktarmasını isterim.",
            )
        )

    return "\n".join(lines) + "\n", len(lines)
