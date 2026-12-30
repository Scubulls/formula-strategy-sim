/**
 * One-click post-race engineering debrief report exporter (Printable HTML/PDF & Markdown).
 */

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
  stops: StrategyPlanStop[]
) {
  const stopsTxt = stops.map((s) => `T${s.pit_lap} → ${s.compound}`).join(", ") || "Pit yok";
  const top5 = sim.deterministic_results
    .slice(0, 5)
    .map(
      (r) =>
        `| P${r.simulated_finish_position} | ${r.driver} | ${r.actual_finish_position ? `P${r.actual_finish_position}` : "—"} | ${r.total_race_time_sec.toFixed(2)}s | ${r.delta_vs_baseline_sec != null ? `${r.delta_vs_baseline_sec > 0 ? "+" : ""}${r.delta_vs_baseline_sec.toFixed(2)}s` : "—"} |`
    )
    .join("\n");

  const md = `# F1 Strategy Sim — Yarış Mühendisliği Raporu

- **Yarış:** ${meta ? `${meta.year} ${meta.event_name} (${meta.circuit_name})` : sim.race_id}
- **Odak Pilot:** ${sim.focus_driver}
- **Planlanan Pitler:** ${stopsTxt}
- **Simülasyon Süresi:** ${sim.runtime_ms.toFixed(0)} ms
${calibration ? `- **Pit Kaybı:** Yeşil ${calibration.pit_loss.green_flag_loss_sec.toFixed(1)}s | VSC ${calibration.pit_loss.vsc_loss_sec.toFixed(1)}s | SC ${calibration.pit_loss.sc_loss_sec.toFixed(1)}s` : ""}

## Monte Carlo Olasılık Özeti
${sim.monte_carlo ? `- **Koşu Sayısı:** ${sim.monte_carlo.runs}
- **Beklenen Sıra:** P${sim.monte_carlo.expected_finish_position.toFixed(2)}
- **Galibiyet:** %${(sim.monte_carlo.win_probability * 100).toFixed(1)}
- **Podyum:** %${(sim.monte_carlo.podium_probability * 100).toFixed(1)}
- **Puan:** %${(sim.monte_carlo.points_probability * 100).toFixed(1)}` : "Monte Carlo çalıştırılmadı."}

## İlk 5 Simülasyon Sonucu
| Sıra | Pilot | Gerçek | Süre | Değişikliğin etkisi |
|---|---|---|---|---|
${top5}

## Mühendislik Notları
${sim.summary_notes.map((n) => `- ${n}`).join("\n")}
${sim.rival_reactions.length ? `\n## Rakip Tepkileri\n${sim.rival_reactions.map((r) => `- ${r}`).join("\n")}` : ""}
`;
  downloadBlob(md, `f1_strategy_sim_rapor_${sim.race_id}_${sim.focus_driver}.md`, "text/markdown;charset=utf-8");
}

export function exportStrategyHtmlReport(
  meta: SessionMeta | null,
  sim: SimulationResponse,
  calibration: RaceCalibration | null,
  stops: StrategyPlanStop[]
) {
  const stopsTxt = stops.map((s) => `T${s.pit_lap} (${s.compound})`).join(" → ") || "Pit yok";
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
<html lang="tr"><head><meta charset="utf-8"/>
<title>F1 Strategy Sim Rapor — ${sim.race_id}</title>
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
    <h1>F1 Strategy Sim — Yarış Sonu Mühendislik Raporu</h1>
    <p style="color:#94a3b8;margin:4px 0 0;">${meta ? `${meta.year} ${meta.event_name} • ${meta.circuit_name}` : sim.race_id} | Odak: <strong>${sim.focus_driver}</strong> | Strateji: <strong>${stopsTxt}</strong></p>
  </div>
  ${sim.monte_carlo ? `<div class="card"><div class="grid">
    <div class="kpi"><small>Beklenen Sıra</small><strong>P${sim.monte_carlo.expected_finish_position.toFixed(2)}</strong></div>
    <div class="kpi"><small>Galibiyet</small><strong>%${(sim.monte_carlo.win_probability * 100).toFixed(1)}</strong></div>
    <div class="kpi"><small>Podyum</small><strong>%${(sim.monte_carlo.podium_probability * 100).toFixed(1)}</strong></div>
    <div class="kpi"><small>Puan</small><strong>%${(sim.monte_carlo.points_probability * 100).toFixed(1)}</strong></div>
  </div></div>` : ""}
  <div class="card">
    <h2 style="font-size:14px;margin-top:0;">Simüle Klasman (Top 10)</h2>
    <table><thead><tr><th>Sim</th><th>Pilot</th><th>Takım</th><th>Gerçek</th><th>Toplam Süre</th><th>Değişikliğin etkisi</th></tr></thead><tbody>${rowsHtml}</tbody></table>
  </div>
  <div class="card">
    <h2 style="font-size:14px;margin-top:0;">Mühendislik Özeti</h2>
    <ul>${sim.summary_notes.map((n) => `<li>${n}</li>`).join("")}</ul>
    ${calibration ? `<p style="font-size:12px;color:#94a3b8;">Kalibre Pit Kaybı: Yeşil ${calibration.pit_loss.green_flag_loss_sec.toFixed(1)}s • VSC ${calibration.pit_loss.vsc_loss_sec.toFixed(1)}s • SC ${calibration.pit_loss.sc_loss_sec.toFixed(1)}s</p>` : ""}
    <p style="font-size:11px;color:#64748b;">PDF olarak kaydetmek için tarayıcıda Ctrl+P → PDF olarak kaydet seçeneğini kullanın.</p>
  </div>
</body></html>`;
  downloadBlob(html, `f1_strategy_sim_rapor_${sim.race_id}_${sim.focus_driver}.html`, "text/html;charset=utf-8");
}
