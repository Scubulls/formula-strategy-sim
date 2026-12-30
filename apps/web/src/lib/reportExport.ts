/**
 * One-click post-race engineering debrief report exporter (Printable HTML/PDF & Markdown).
 */

import { fmtPct, lapTag } from "@/lib/i18n";
import type {
  RaceCalibration,
  SessionMeta,
  SimulationResponse,
  StrategyPlanStop,
} from "@/types/api";

function downloadBlob(content: string, filename: string, mime: string) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function exportStrategyMarkdown(
  meta: SessionMeta | null,
  sim: SimulationResponse,
  calibration: RaceCalibration | null,
  stops: StrategyPlanStop[],
  isEn: boolean
) {
  const t = (tr: string, en: string) => (isEn ? en : tr);
  const pct = (p: number) => fmtPct(p * 100, 1, isEn ? "en" : "tr");
  const notes = isEn ? sim.summary_notes_en : sim.summary_notes;
  const stopsTxt = stops.map((s) => `${lapTag(s.pit_lap, isEn ? "en" : "tr")} → ${s.compound}`).join(", ") || t("Pit yok", "No stops");
  const top5 = sim.deterministic_results
    .slice(0, 5)
    .map(
      (r) =>
        `| P${r.simulated_finish_position} | ${r.driver} | ${r.actual_finish_position ? `P${r.actual_finish_position}` : "—"} | ${r.total_race_time_sec.toFixed(2)}s | ${r.delta_vs_baseline_sec != null ? `${r.delta_vs_baseline_sec > 0 ? "+" : ""}${r.delta_vs_baseline_sec.toFixed(2)}s` : "—"} |`
    )
    .join("\n");

  const md = `# Formula Strategy Sim — ${t("Yarış Mühendisliği Raporu", "Race Engineering Report")}

- ${t("**Yarış:**", "**Race:**")} ${meta ? `${meta.year} ${meta.event_name} (${meta.circuit_name})` : sim.race_id}
- ${t("**Odak Pilot:**", "**Focus Driver:**")} ${sim.focus_driver}
- ${t("**Planlanan Pitler:**", "**Planned Stops:**")} ${stopsTxt}
- ${t("**Simülasyon Süresi:**", "**Simulation Time:**")} ${sim.runtime_ms.toFixed(0)} ms
${calibration ? `- ${t("**Pit Kaybı:** Yeşil", "**Pit Loss:** Green")} ${calibration.pit_loss.green_flag_loss_sec.toFixed(1)}s | VSC ${calibration.pit_loss.vsc_loss_sec.toFixed(1)}s | SC ${calibration.pit_loss.sc_loss_sec.toFixed(1)}s` : ""}

## ${t("Monte Carlo Olasılık Özeti", "Monte Carlo Odds")}
${sim.monte_carlo ? `- ${t("**Koşu Sayısı:**", "**Runs:**")} ${sim.monte_carlo.runs}
- ${t("**Beklenen Sıra:**", "**Expected Position:**")} P${sim.monte_carlo.expected_finish_position.toFixed(2)}
- ${t("**Galibiyet:**", "**Win:**")} ${pct(sim.monte_carlo.win_probability)}
- ${t("**Podyum:**", "**Podium:**")} ${pct(sim.monte_carlo.podium_probability)}
- ${t("**Puan:**", "**Points:**")} ${pct(sim.monte_carlo.points_probability)}` : t("Monte Carlo çalıştırılmadı.", "Monte Carlo was not run.")}

## ${t("İlk 5 Simülasyon Sonucu", "Top 5 Simulated Results")}
${t("| Sıra | Pilot | Gerçek | Süre | Değişikliğin etkisi |", "| Position | Driver | Real | Time | Effect of the change |")}
|---|---|---|---|---|
${top5}

## ${t("Mühendislik Notları", "Engineering Notes")}
${notes.map((n) => `- ${n}`).join("\n")}
${sim.rival_reactions.length ? `\n## ${t("Rakip Tepkileri", "Rival Reactions")}\n${sim.rival_reactions.map((r) => `- ${r}`).join("\n")}` : ""}
`;
  downloadBlob(md, `formula_strategy_sim_${t("rapor", "report")}_${sim.race_id}_${sim.focus_driver}.md`, "text/markdown;charset=utf-8");
}

export function exportStrategyHtmlReport(
  meta: SessionMeta | null,
  sim: SimulationResponse,
  calibration: RaceCalibration | null,
  stops: StrategyPlanStop[],
  isEn: boolean
) {
  const t = (tr: string, en: string) => (isEn ? en : tr);
  const pct = (p: number) => fmtPct(p * 100, 1, isEn ? "en" : "tr");
  const notes = isEn ? sim.summary_notes_en : sim.summary_notes;
  const stopsTxt = stops.map((s) => `${lapTag(s.pit_lap, isEn ? "en" : "tr")} (${s.compound})`).join(" → ") || t("Pit yok", "No stops");
  const rowsHtml = sim.deterministic_results
    .slice(0, 10)
    .map(
      (r) => `<tr>
        <td><strong>P${r.simulated_finish_position}</strong></td>
        <td><strong>${r.driver}</strong></td>
        <td>${r.team}</td>
        <td>${r.actual_finish_position ? `P${r.actual_finish_position}` : "—"}</td>
        <td>${r.total_race_time_sec.toFixed(2)}s</td>
        <td>${r.delta_vs_baseline_sec != null ? `${r.delta_vs_baseline_sec > 0 ? "+" : ""}${r.delta_vs_baseline_sec.toFixed(2)}s` : "—"}</td>
      </tr>`
    )
    .join("");

  const html = `<!doctype html>
<html lang="${t("tr", "en")}"><head><meta charset="utf-8"/>
<title>Formula ${t("Strategy Sim Rapor —", "Strategy Sim Report —")} ${sim.race_id}</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background:#0b0e14; color:#e2e8f0; margin:0; padding:32px; }
  .card { background:#131722; border:1px solid rgba(255,255,255,.12); border-radius:12px; padding:20px; margin-bottom:18px; }
  h1 { color:#fff; margin:0 0 6px; font-size:22px; border-left:5px solid #e10600; padding-left:12px; }
  .grid { display:grid; grid-template-columns:repeat(4,1fr); gap:12px; }
  .kpi { background:#0b0e14; padding:12px; border-radius:8px; text-align:center; }
  .kpi small { display:block; color:#94a3b8; font-size:11px; }
  .kpi strong { font-size:20px; color:#fbbf24; }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  th, td { padding:8px 10px; border-bottom:1px solid rgba(255,255,255,.08); text-align:left; }
  th { color:#94a3b8; font-size:11px; text-transform:uppercase; }
  @media print { body { background:#fff; color:#111; } .card { background:#f8fafc; border-color:#cbd5e1; } .kpi { background:#fff; border:1px solid #e2e8f0; } }
</style></head>
<body>
  <div class="card">
    <h1>Formula Strategy Sim — ${t("Yarış Sonu Mühendislik Raporu", "Post-Race Engineering Report")}</h1>
    <p style="color:#94a3b8;margin:4px 0 0;">${meta ? `${meta.year} ${meta.event_name} • ${meta.circuit_name}` : sim.race_id} ${t("| Odak: ", "| Focus: ")}<strong>${sim.focus_driver}</strong> ${t("| Strateji: ", "| Strategy: ")}<strong>${stopsTxt}</strong></p>
  </div>
  ${sim.monte_carlo ? `<div class="card"><div class="grid">
    <div class="kpi">${t("<small>Beklenen Sıra</small>", "<small>Expected Position</small>")}<strong>P${sim.monte_carlo.expected_finish_position.toFixed(2)}</strong></div>
    <div class="kpi">${t("<small>Galibiyet</small>", "<small>Win</small>")}<strong>${pct(sim.monte_carlo.win_probability)}</strong></div>
    <div class="kpi">${t("<small>Podyum</small>", "<small>Podium</small>")}<strong>${pct(sim.monte_carlo.podium_probability)}</strong></div>
    <div class="kpi">${t("<small>Puan</small>", "<small>Points</small>")}<strong>${pct(sim.monte_carlo.points_probability)}</strong></div>
  </div></div>` : ""}
  <div class="card">
    <h2 style="font-size:14px;margin-top:0;">${t("Simüle Klasman (Top 10)", "Simulated Classification (Top 10)")}</h2>
    <table><thead><tr><th>Sim</th>${t("<th>Pilot</th><th>Takım</th><th>Gerçek</th><th>Toplam Süre</th><th>Değişikliğin etkisi</th>", "<th>Driver</th><th>Team</th><th>Real</th><th>Total Time</th><th>Effect of the change</th>")}</tr></thead><tbody>${rowsHtml}</tbody></table>
  </div>
  <div class="card">
    <h2 style="font-size:14px;margin-top:0;">${t("Mühendislik Özeti", "Engineering Summary")}</h2>
    <ul>${notes.map((n) => `<li>${n}</li>`).join("")}</ul>
    ${calibration ? `<p style="font-size:12px;color:#94a3b8;">${t("Kalibre Pit Kaybı: Yeşil", "Calibrated Pit Loss: Green")} ${calibration.pit_loss.green_flag_loss_sec.toFixed(1)}s • VSC ${calibration.pit_loss.vsc_loss_sec.toFixed(1)}s • SC ${calibration.pit_loss.sc_loss_sec.toFixed(1)}s</p>` : ""}
    <p style="font-size:11px;color:#64748b;">${t("PDF olarak kaydetmek için tarayıcıda Ctrl+P → PDF olarak kaydet seçeneğini kullanın.", "To save as PDF, press Ctrl+P in the browser and choose Save as PDF.")}</p>
  </div>
</body></html>`;
  downloadBlob(html, `formula_strategy_sim_${t("rapor", "report")}_${sim.race_id}_${sim.focus_driver}.html`, "text/html;charset=utf-8");
}
