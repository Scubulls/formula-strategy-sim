"use client";

import { CheckCircle2, Info, Loader2, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { compoundColor, f1Api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useRaceStore } from "@/store/useRaceStore";
import type { BacktestReport, RaceCalibration } from "@/types/api";

export function ModelValidationView() {
  const { raceId } = useRaceStore();
  const { isEn, pick, fmtPct } = useI18n();
  const [cal, setCal] = useState<RaceCalibration | null>(null);
  const [backtest, setBacktest] = useState<BacktestReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    Promise.all([f1Api.getCalibration(raceId), f1Api.getBacktest(raceId)])
      .then(([c, b]) => {
        if (active) {
          setCal(c);
          setBacktest(b);
        }
      })
      .catch((err) => {
        if (active)
          setError(
            err instanceof Error
              ? err.message
              : pick("Doğrulama yüklenemedi", "Failed to load validation report")
          );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [raceId]);

  if (loading) {
    return (
      <div className="flex-1 flex items-center justify-center gap-3 text-slate-300">
        <Loader2 className="w-5 h-5 animate-spin text-[#E10600]" />
        {pick("Model doğruluk testi hesaplanıyor...", "Computing model validation report...")}
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex-1 p-6">
        <div className="f1-glass-panel rounded-xl p-6 text-red-300 border-red-500/40">{error}</div>
      </div>
    );
  }

  if (!cal || !backtest) return null;

  const ages = Array.from({ length: 28 }, (_, i) => i + 1);
  const degCurves = cal.compounds.map((c) => ({
    compound: c.compound,
    pts: ages.map((age) => {
      const lin = c.linear_deg_sec_per_lap * (age - 1);
      const cliffAge = Math.max(0, age - c.cliff_start_lap);
      const quad = c.quadratic_cliff_sec * cliffAge * cliffAge;
      return c.base_offset_sec + lin + quad;
    }),
  }));
  const minY = Math.min(...degCurves.flatMap((d) => d.pts)) - 0.3;
  const maxY = Math.max(...degCurves.flatMap((d) => d.pts)) + 0.3;
  const toPts = (vals: number[]) =>
    vals
      .map((v, i) => {
        const x = (i / (ages.length - 1)) * 540 + 40;
        const y = 195 - ((v - minY) / Math.max(maxY - minY, 0.5)) * 165;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");

  return (
    <div className="flex-1 overflow-y-auto p-5 space-y-5">
      {/* Plain Turkish Explainer Header */}
      <div className="f1-glass-panel rounded-xl p-4 space-y-2 border-l-4 border-l-emerald-500">
        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-2.5">
            <ShieldCheck className="w-5 h-5 text-emerald-400" />
            <h2 className="text-base font-bold tracking-wider uppercase">
              {pick("Simülasyon Doğruluk Raporu", "Simulation Accuracy Report")} ({raceId})
            </h2>
          </div>
          {backtest.winner_match && (
            <span className="flex items-center gap-1.5 px-3 py-1 rounded-full bg-emerald-500/20 text-emerald-300 text-xs font-bold">
              <CheckCircle2 className="w-3.5 h-3.5" />{" "}
              {pick("Kazanan Doğru Tahmin Edildi", "Winner Predicted Accurately")}
            </span>
          )}
        </div>
        <p className="text-xs text-slate-300 flex items-start gap-2">
          <Info className="w-4 h-4 text-sky-400 shrink-0 mt-0.5" />
          {isEn ? (
            <span>
              <strong>What does this show?</strong> We run our simulation engine using the{" "}
              <strong>actual pit strategies</strong> teams executed and compare against official FIA
              finishing positions. The lower the error, the more reliable the What-If predictions in
              Strategy Lab.
            </span>
          ) : (
            <span>
              <strong>Bu sayfa ne gösterir?</strong> Simülasyon motorumuzu takımların{" "}
              <strong>gerçekte yaptığı pit stratejileriyle</strong> çalıştırıp gerçek FIA yarış
              sonucuyla karşılaştırırız. Hata payı ne kadar düşükse, Strateji Lab&apos;deki
              &quot;What-If&quot; tahminleri o kadar güvenilirdir.
            </span>
          )}
        </p>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
        <div className="f1-glass-panel rounded-xl p-4">
          <div className="text-[10px] font-bold text-slate-400">
            {pick("ORTALAMA SIRA HATASI", "AVG POSITION ERROR")}
          </div>
          <div className="text-2xl font-mono f1-tabular font-bold mt-1 text-emerald-400">
            ±{backtest.position_mae.toFixed(2)}
          </div>
          <div className="text-[10px] text-slate-400 mt-0.5">
            {pick("Gerçek sıradan sapma", "Deviation vs actual finish")}
          </div>
        </div>
        <div className="f1-glass-panel rounded-xl p-4">
          <div className="text-[10px] font-bold text-slate-400">
            {pick("İLK 10 İSABETİ", "TOP-10 OVERLAP")}
          </div>
          <div className="text-2xl font-mono f1-tabular font-bold mt-1 text-sky-400">
            {fmtPct(backtest.top10_overlap * 100, 0)}
          </div>
          <div className="text-[10px] text-slate-400 mt-0.5">
            {pick("Puan alan pilotlar", "Points-scoring drivers")}
          </div>
        </div>
        <div className="f1-glass-panel rounded-xl p-4">
          <div className="text-[10px] font-bold text-slate-400">
            {pick("FİZİK MODEL HATASI", "PHYSICS MODEL ERROR")}
          </div>
          <div className="text-2xl font-mono f1-tabular font-bold mt-1">
            {backtest.physics_vs_ml.physics_lap_mae_sec.toFixed(3)}s
          </div>
          <div className="text-[10px] text-slate-400 mt-0.5">
            {pick("Tur zamanı ort. hata", "Lap time MAE")}
          </div>
        </div>
        <div className="f1-glass-panel rounded-xl p-4">
          <div className="text-[10px] font-bold text-slate-400">
            {pick("YAPAY ZEKA (ML) HATASI", "ML MODEL ERROR")}
          </div>
          <div className="text-2xl font-mono f1-tabular font-bold mt-1 text-purple-400">
            {backtest.physics_vs_ml.ml_cv_mae_sec != null
              ? `${backtest.physics_vs_ml.ml_cv_mae_sec.toFixed(3)}s`
              : "—"}
          </div>
          <div className="text-[10px] text-slate-400 mt-0.5">
            {backtest.physics_vs_ml.ml_cv_r2_score != null
              ? `${pick("Uyum (R²)", "Fit (R²)")}: ${fmtPct(backtest.physics_vs_ml.ml_cv_r2_score * 100, 0)}`
              : ""}
          </div>
        </div>
        <div className="f1-glass-panel rounded-xl p-4">
          <div className="text-[10px] font-bold text-slate-400">
            {pick("ORT. PİT KAYBI", "AVG PIT LOSS")}
          </div>
          <div className="text-2xl font-mono f1-tabular font-bold mt-1 text-amber-300">
            {cal.pit_loss.green_flag_loss_sec.toFixed(1)}s
          </div>
          <div className="text-[10px] text-slate-400 mt-0.5">
            {cal.pit_loss.observed_green_stops} {pick("gerçek pit stop", "observed pit stops")}
          </div>
        </div>
      </div>

      {/* Charts & Table */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        <div className="f1-glass-panel rounded-xl p-4">
          <h3 className="text-xs font-bold tracking-wider uppercase text-slate-200 mb-1">
            {pick("Lastik Aşınma Eğrileri", "Tyre Degradation Curves")}
          </h3>
          <p className="text-[11px] text-slate-400 mb-3">
            {pick(
              "Lastik yaşlandıkça (1 → 28 tur) her bileşiğin tur başına kaç saniye yavaşladığını gösterir.",
              "Shows how many seconds per lap each compound loses as it ages (1 → 28 laps)."
            )}
          </p>
          <svg viewBox="0 0 600 225" className="w-full h-56">
            <line x1="40" y1="195" x2="585" y2="195" stroke="rgba(255,255,255,0.18)" />
            <line x1="40" y1="20" x2="40" y2="195" stroke="rgba(255,255,255,0.18)" />
            <text x="310" y="218" fill="#94A3B8" fontSize="10" textAnchor="middle">
              {pick("Lastik Yaşı (Tur Sayısı)", "Tyre Age (Laps)")}
            </text>
            <text x="12" y="110" fill="#94A3B8" fontSize="10" transform="rotate(-90 12 110)" textAnchor="middle">
              {pick("Kayıp (sn/tur)", "Loss (s/lap)")}
            </text>
            {degCurves.map((c) => (
              <polyline
                key={c.compound}
                fill="none"
                stroke={compoundColor(c.compound)}
                strokeWidth="3"
                points={toPts(c.pts)}
              />
            ))}
          </svg>
          <div className="mt-2 grid grid-cols-3 gap-2 text-[11px] font-mono f1-tabular">
            {cal.compounds.map((c) => (
              <div key={c.compound} className="bg-[#0B0E14] rounded-lg p-2 border border-white/10">
                <div className="font-bold" style={{ color: compoundColor(c.compound) }}>
                  {c.compound}
                </div>
                <div className="text-slate-300">
                  {pick("Hız farkı", "Pace offset")}: {c.base_offset_sec >= 0 ? "+" : ""}
                  {c.base_offset_sec.toFixed(2)}s
                </div>
                <div className="text-slate-400">
                  {pick("Aşınma", "Degradation")}: {c.linear_deg_sec_per_lap.toFixed(3)}
                  {pick("s/tur", "s/lap")}
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="f1-glass-panel rounded-xl p-4 overflow-hidden">
          <h3 className="text-xs font-bold tracking-wider uppercase text-slate-200 mb-1">
            {pick("Gerçek Bitiş vs Simülasyon Tahmini", "Actual Finish vs Simulation Prediction")}
          </h3>
          <p className="text-[11px] text-slate-400 mb-3">
            {pick(
              "\"Fark 0\" ise pilot tam olarak gerçek bitiş sırasında tahmin edilmiştir.",
              "Exact match means the driver was predicted at their exact actual finishing position."
            )}
          </p>
          <div className="max-h-72 overflow-y-auto">
            <table className="w-full text-xs">
              <thead className="text-[10px] text-slate-400 uppercase tracking-wider border-b border-white/10 sticky top-0 bg-[#131722]">
                <tr>
                  <th className="py-2 text-left">{pick("Pilot", "Driver")}</th>
                  <th className="py-2 text-left">{pick("Takım", "Team")}</th>
                  <th className="py-2 text-right">{pick("Gerçek", "Actual")}</th>
                  <th className="py-2 text-right">{pick("Tahmin", "Predicted")}</th>
                  <th className="py-2 text-right">{pick("Fark", "Error")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.05] font-mono f1-tabular">
                {backtest.drivers.map((row) => (
                  <tr key={row.driver} className="hover:bg-white/[0.04]">
                    <td className="py-1.5 font-sans font-bold text-slate-100">{row.driver}</td>
                    <td className="py-1.5 font-sans text-slate-400 truncate max-w-[140px]">
                      {row.team}
                    </td>
                    <td className="py-1.5 text-right">P{row.actual_pos}</td>
                    <td className="py-1.5 text-right">P{row.predicted_pos}</td>
                    <td
                      className={`py-1.5 text-right font-bold ${
                        row.position_error === 0
                          ? "text-emerald-400"
                          : row.position_error <= 2
                          ? "text-sky-400"
                          : "text-amber-400"
                      }`}
                    >
                      {row.position_error === 0 ? pick("Tam", "Exact") : `±${row.position_error}`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
