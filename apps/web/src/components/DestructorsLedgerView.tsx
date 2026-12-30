"use client";

import {
  DollarSign,
  Download,
  FileSpreadsheet,
  Loader2,
  Plus,
  RotateCcw,
  Save,
  Trash2,
  Wrench,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { f1Api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { DestructorsIncident, DestructorsLedger, DestructorsPart } from "@/types/api";

const YEARS = [2026, 2025, 2024, 2023, 2022];

function fmtUsd(amount: number): string {
  return `$${Math.round(amount).toLocaleString("en-US")}`;
}

function fmtUsdCompact(amount: number): string {
  if (amount <= 0) return "—";
  if (amount >= 1_000_000) return `$${(amount / 1_000_000).toFixed(2)}M`;
  if (amount >= 1_000) return `$${Math.round(amount / 1_000)}K`;
  return `$${amount}`;
}

function heatBg(cost: number): string {
  if (cost <= 0) return "bg-transparent text-slate-600";
  if (cost < 200_000) return "bg-amber-500/10 text-amber-200";
  if (cost < 500_000) return "bg-orange-500/20 text-orange-200";
  if (cost < 1_000_000) return "bg-red-500/25 text-red-200 font-semibold";
  return "bg-red-600/40 text-white font-bold";
}

export function DestructorsLedgerView() {
  const { isEn, pick, lapTag, fmtPct } = useI18n();
  const [year, setYear] = useState<number>(2024);
  const [subTab, setSubTab] = useState<"standings" | "matrix" | "incidents" | "parts">("standings");
  const [ledger, setLedger] = useState<DestructorsLedger | null>(null);
  const [draftParts, setDraftParts] = useState<DestructorsPart[]>([]);
  const [draftIncidents, setDraftIncidents] = useState<DestructorsIncident[]>([]);
  const [draftCap, setDraftCap] = useState<number>(135_000_000);
  const [dirty, setDirty] = useState(false);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirmReset, setConfirmReset] = useState(false);

  const [teamFilter, setTeamFilter] = useState<string>("ALL");
  const [raceFilter, setRaceFilter] = useState<string>("ALL");

  // New incident inline form
  const [newTrack, setNewTrack] = useState("");
  const [newTeam, setNewTeam] = useState("");
  const [newDriver, setNewDriver] = useState("");
  const [newLap, setNewLap] = useState(1);
  const [newNote, setNewNote] = useState("");

  const syncFromResponse = (res: DestructorsLedger) => {
    setLedger(res);
    setDraftParts(res.parts.map((p) => ({ ...p })));
    setDraftIncidents(res.incidents.map((i) => ({ ...i, parts: { ...i.parts } })));
    setDraftCap(res.budget_cap_usd);
    setDirty(false);
    if (res.race_columns.length > 0) setNewTrack(res.race_columns[0]);
    if (res.team_standings.length > 0) setNewTeam(res.team_standings[0].team);
  };

  useEffect(() => {
    let active = true;
    setLoading(true);
    setNotice(null);
    setConfirmReset(false);
    f1Api
      .getDestructors(year)
      .then((res) => {
        if (active) syncFromResponse(res);
      })
      .catch(() => null)
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [year]);

  const priceMap = useMemo(() => {
    const m: Record<string, number> = {};
    for (const p of draftParts) m[p.key] = Math.max(0, Number(p.unit_cost_usd) || 0);
    return m;
  }, [draftParts]);

  const calcIncCost = (inc: DestructorsIncident) =>
    Object.entries(inc.parts).reduce((acc, [k, qty]) => acc + (qty > 0 ? qty * (priceMap[k] || 0) : 0), 0);

  const handleSave = async () => {
    setSaving(true);
    setNotice(null);
    try {
      const updated = await f1Api.saveDestructors(year, {
        budget_cap_usd: draftCap,
        parts: draftParts,
        incidents: draftIncidents,
      });
      syncFromResponse(updated);
      setNotice(
        pick(
          "Değişiklikler kaydedildi ve tüm tablolar yeniden hesaplandı.",
          "Changes saved and all tables recalculated."
        )
      );
    } catch (err) {
      setNotice(err instanceof Error ? err.message : pick("Kayıt başarısız.", "Save failed."));
    } finally {
      setSaving(false);
    }
  };

  const handleReset = async () => {
    setConfirmReset(false);
    setSaving(true);
    setNotice(null);
    try {
      const updated = await f1Api.resetDestructors(year);
      syncFromResponse(updated);
      setNotice(
        pick(
          `${year} sezonu varsayılan DNF tahminlerine sıfırlandı.`,
          `${year} season reset to default DNF estimates.`
        )
      );
    } catch (err) {
      setNotice(err instanceof Error ? err.message : pick("Sıfırlama başarısız.", "Reset failed."));
    } finally {
      setSaving(false);
    }
  };

  const updatePartQty = (incId: string, partKey: string, delta: number) => {
    setDraftIncidents((prev) =>
      prev.map((inc) => {
        if (inc.id !== incId) return inc;
        const cur = inc.parts[partKey] ?? 0;
        const next = Math.max(0, cur + delta);
        const nextParts = { ...inc.parts };
        if (next === 0) delete nextParts[partKey];
        else nextParts[partKey] = next;
        return { ...inc, parts: nextParts, estimated: false };
      })
    );
    setDirty(true);
  };

  const deleteIncident = (incId: string) => {
    setDraftIncidents((prev) => prev.filter((i) => i.id !== incId));
    setDirty(true);
  };

  const addIncident = () => {
    if (!newDriver.trim() || !newTeam.trim() || !newTrack.trim()) return;
    const item: DestructorsIncident = {
      id: `custom_${Date.now()}`,
      round: Math.max(1, (ledger?.race_columns.indexOf(newTrack) ?? 0) + 1),
      track: newTrack.trim(),
      driver: newDriver.trim(),
      team: newTeam.trim(),
      lap_retired: Math.max(1, newLap),
      status: pick("KAZA", "CRASH"),
      severity: "medium",
      note: newNote.trim() || pick("Kullanıcı ekledi", "Added by user"),
      estimated: false,
      parts: { front_wing: 1 },
      total_cost_usd: priceMap.front_wing || 125_000,
    };
    setDraftIncidents((prev) => [item, ...prev]);
    setNewDriver("");
    setNewNote("");
    setDirty(true);
  };

  const filteredIncidents = useMemo(
    () =>
      draftIncidents.filter(
        (i) =>
          (teamFilter === "ALL" || i.team === teamFilter) &&
          (raceFilter === "ALL" || i.track === raceFilter)
      ),
    [draftIncidents, teamFilter, raceFilter]
  );

  const uniqueTeams = useMemo(
    () => Array.from(new Set(draftIncidents.map((i) => i.team))).sort(),
    [draftIncidents]
  );

  const maxTeamCost = ledger?.team_standings[0]?.total_cost_usd || 1;

  return (
    <div className="flex-1 overflow-y-auto p-4 sm:p-5 space-y-4">
      {/* Header Bar */}
      <div className="f1-glass-panel rounded-xl p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-full bg-amber-500/20 border border-amber-400/50 flex items-center justify-center text-amber-300">
            <FileSpreadsheet className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-base sm:text-lg font-bold tracking-wider uppercase text-white">
              {pick(
                "World Destructors' Championship — Hasar & Maliyet Defteri",
                "World Destructors' Championship — Crash & Cost Ledger"
              )}
            </h2>
            <p className="text-[11px] text-slate-400">
              {pick(
                "Excel mantığında takım/pilot/yarış bazlı parça maliyeti analizi • Düzenlenebilir & .xlsx / .csv dışa aktarım",
                "Excel-style team/driver/race part damage cost tracker • Editable with .xlsx / .csv export"
              )}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1 bg-[#0B0E14] p-1 rounded-lg border border-white/10">
            {YEARS.map((y) => (
              <button
                key={y}
                type="button"
                onClick={() => setYear(y)}
                className={`px-2.5 py-1 rounded text-xs font-mono font-bold transition-colors ${
                  year === y ? "bg-[#E10600] text-white" : "text-slate-300 hover:bg-white/10"
                }`}
              >
                {y}
              </button>
            ))}
          </div>

          <a
            href={f1Api.destructorsExportUrl(year, "xlsx")}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold"
          >
            <Download className="w-3.5 h-3.5" /> Excel (.xlsx)
          </a>
          <a
            href={f1Api.destructorsExportUrl(year, "csv")}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white/10 hover:bg-white/20 text-white text-xs font-semibold"
          >
            <Download className="w-3.5 h-3.5" /> CSV
          </a>
          {dirty && (
            <button
              type="button"
              onClick={handleSave}
              disabled={saving}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#E10600] hover:bg-[#c80500] text-white text-xs font-bold animate-pulse"
            >
              <Save className="w-3.5 h-3.5" />{" "}
              {saving ? pick("Kaydediliyor...", "Saving...") : pick("Kaydet", "Save")}
            </button>
          )}
          <button
            type="button"
            onClick={() => setConfirmReset(true)}
            disabled={saving || confirmReset}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-white/15 hover:border-white/40 disabled:opacity-50 text-slate-200 text-xs font-semibold"
          >
            <RotateCcw className="w-3.5 h-3.5" /> {pick("Varsayılana sıfırla", "Reset to defaults")}
          </button>
        </div>
      </div>

      {confirmReset && (
        <div
          role="alertdialog"
          aria-label={pick("Sıfırlamayı onayla", "Confirm reset")}
          onKeyDown={(e) => e.key === "Escape" && setConfirmReset(false)}
          className="rounded-xl border border-red-400/50 bg-red-500/10 px-4 py-3 flex flex-wrap items-center justify-between gap-3"
        >
          <p className="text-sm text-red-100 max-w-3xl">
            {pick(
              `${year} sezonunda yaptığın bütün düzenlemeler (kazalar, parça fiyatları, bütçe sınırı) silinip ilk tahminlere dönülecek. Bu geri alınamaz.`,
              `All your edits to the ${year} season (incidents, part prices, budget cap) will be deleted and the first estimates restored. This cannot be undone.`
            )}
          </p>
          <div className="flex gap-2">
            <button
              type="button"
              autoFocus
              onClick={() => setConfirmReset(false)}
              className="px-3 py-1.5 rounded-lg bg-white/10 hover:bg-white/20 text-white text-xs font-bold"
            >
              {pick("Vazgeç", "Cancel")}
            </button>
            <button
              type="button"
              onClick={handleReset}
              className="px-3 py-1.5 rounded-lg bg-red-600 hover:bg-red-500 text-white text-xs font-bold"
            >
              {pick(`${year} sezonunu sıfırla`, `Reset ${year} season`)}
            </button>
          </div>
        </div>
      )}

      {/* Transparency banner */}
      {ledger && (
        <div className="bg-amber-500/10 border border-amber-500/30 rounded-xl px-3.5 py-2 text-[11px] text-amber-200 flex flex-wrap items-center justify-between gap-2">
          <span>
            ℹ️{" "}
            {isEn
              ? "Default part unit costs and DNF-seeded damage entries are editable baseline estimates for interactive modeling — not official FIA or team financial disclosures."
              : ledger.disclaimer_tr}
            {ledger.is_custom_edited && (
              <strong className="ml-2 text-emerald-300">
                • {pick("Özel düzenlemeleriniz kayıtlı", "Custom edits saved")}
              </strong>
            )}
          </span>
          {notice && <span className="text-emerald-300 font-semibold">{notice}</span>}
        </div>
      )}

      {/* KPI Cards */}
      {ledger && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <div className="f1-glass-panel rounded-xl p-3.5">
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
              {pick("Sezon Toplam Hasar", "Season Total Damage")}
            </div>
            <div className="text-xl font-mono font-bold text-white mt-1">
              {fmtUsd(ledger.season_totals.total_cost_usd)}
            </div>
            <div className="text-[10px] text-slate-400 mt-0.5">
              {ledger.season_totals.total_incidents} {pick("kaza / arıza kaydı", "incidents")}
            </div>
          </div>
          <div className="f1-glass-panel rounded-xl p-3.5">
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
              {pick("Yarış Başı Ortalama", "Avg Cost / Race")}
            </div>
            <div className="text-xl font-mono font-bold text-amber-300 mt-1">
              {fmtUsd(ledger.season_totals.avg_per_race_usd)}
            </div>
            <div className="text-[10px] text-slate-400 mt-0.5">
              {ledger.season_totals.race_count} {pick("Grand Prix üzerinden", "Grands Prix")}
            </div>
          </div>
          <div className="f1-glass-panel rounded-xl p-3.5">
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
              {pick("En Masraflı Yarış", "Most Expensive Race")}
            </div>
            <div className="text-lg font-bold text-red-300 mt-1 truncate">
              {ledger.season_totals.most_expensive_race.track}
            </div>
            <div className="text-[10px] font-mono text-slate-400 mt-0.5">
              {fmtUsd(ledger.season_totals.most_expensive_race.cost_usd)}
            </div>
          </div>
          <div className="f1-glass-panel rounded-xl p-3.5">
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
              {pick("En Çok Harcanan Parça", "Top Cost Part")}
            </div>
            <div className="text-lg font-bold text-sky-300 mt-1 truncate">
              {isEn
                ? ledger.parts.find((p) => p.key === ledger.season_totals.most_expensive_part.key)?.label_en ??
                  ledger.season_totals.most_expensive_part.label_tr
                : ledger.season_totals.most_expensive_part.label_tr}
            </div>
            <div className="text-[10px] font-mono text-slate-400 mt-0.5">
              {fmtUsd(ledger.season_totals.most_expensive_part.cost_usd)}
            </div>
          </div>
        </div>
      )}

      {/* Sub-navigation */}
      <div className="flex flex-wrap items-center gap-1.5 bg-[#0F131C] p-1 rounded-xl border border-white/10 w-fit">
        {(
          [
            ["standings", pick("Takım & Pilot Sıralaması", "Team & Driver Standings")],
            ["matrix", pick("Excel Yarış Matrisi", "Excel Race Matrix")],
            ["incidents", pick("Kaza & Parça Defteri (Düzenle)", "Incidents & Parts (Edit)")],
            ["parts", pick("Parça Birim Fiyatları", "Part Unit Costs")],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            onClick={() => setSubTab(id)}
            className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-colors ${
              subTab === id
                ? "bg-[#E10600] text-white"
                : "text-slate-300 hover:bg-white/10"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {loading && (
        <div className="flex items-center justify-center py-14 text-slate-400 gap-2 text-xs">
          <Loader2 className="w-4 h-4 animate-spin" />{" "}
          {pick(`${year} hasar defteri yükleniyor...`, `Loading ${year} cost ledger...`)}
        </div>
      )}

      {/* SUBTAB 1: Team & Driver Standings */}
      {!loading && ledger && subTab === "standings" && (
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
          <div className="f1-glass-panel rounded-xl p-4 space-y-3">
            <h3 className="text-xs font-bold uppercase tracking-wider text-white flex items-center gap-1.5">
              <DollarSign className="w-4 h-4 text-[#E10600]" />
              {pick(
                `Takımlar Hasar Şampiyonası (Bütçe Sınırı: ${fmtUsdCompact(ledger.budget_cap_usd)})`,
                `Constructors' Damage Championship (Budget Cap: ${fmtUsdCompact(ledger.budget_cap_usd)})`
              )}
            </h3>
            <div className="space-y-2.5">
              {ledger.team_standings.map((row) => {
                const widthPct = Math.max(4, (row.total_cost_usd / maxTeamCost) * 100);
                return (
                  <div key={row.team} className="bg-[#0B0E14] rounded-lg p-2.5 border border-white/[0.06] space-y-1.5">
                    <div className="flex items-center justify-between text-xs">
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="font-mono text-slate-500 w-5">{row.rank}.</span>
                        <strong className="text-white truncate">{row.team}</strong>
                        <span className="text-[10px] text-slate-400">
                          ({row.incidents_count} {pick("olay", "incidents")})
                        </span>
                      </div>
                      <div className="text-right font-mono f1-tabular shrink-0">
                        <strong className="text-amber-300">{fmtUsd(row.total_cost_usd)}</strong>
                        <span className="text-[9.5px] text-slate-400 ml-2">
                          {fmtPct(row.budget_cap_pct, 2)} cap
                        </span>
                      </div>
                    </div>
                    <div className="h-2 rounded-full bg-white/[0.06] overflow-hidden">
                      <div
                        className="h-full rounded-full bg-gradient-to-r from-amber-500 via-orange-500 to-red-600"
                        style={{ width: `${widthPct}%` }}
                      />
                    </div>
                    <div className="flex flex-wrap items-center justify-between text-[9.5px] font-mono text-slate-400">
                      <span>{pick("Yarış başı ort.", "Avg / race")}: {fmtUsd(row.avg_per_race_usd)}</span>
                      <span className="truncate max-w-[260px]">
                        {Object.entries(row.parts_breakdown)
                          .sort((a, b) => b[1] - a[1])
                          .slice(0, 3)
                          .map(([pk, q]) => {
                            const part = ledger.parts.find((p) => p.key === pk);
                            const label = isEn ? part?.label_en ?? pk : part?.label_tr ?? pk;
                            return `${label}: ${q}`;
                          })
                          .join(" • ")}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="f1-glass-panel rounded-xl p-4 space-y-3">
            <h3 className="text-xs font-bold uppercase tracking-wider text-white">
              {pick("Pilotlar Hasar Sıralaması", "Drivers' Damage Standings")}
            </h3>
            <div className="overflow-x-auto">
              <table className="w-full text-xs font-mono f1-tabular">
                <thead className="text-[10px] text-slate-400 border-b border-white/10">
                  <tr>
                    <th className="py-1.5 text-left">#</th>
                    <th className="py-1.5 text-left">{pick("PİLOT", "DRIVER")}</th>
                    <th className="py-1.5 text-left">{pick("TAKIM", "TEAM")}</th>
                    <th className="py-1.5 text-center">{pick("OLAY", "INC.")}</th>
                    <th className="py-1.5 text-right">{pick("TOPLAM", "TOTAL")}</th>
                    <th className="py-1.5 text-right">{pick("ORT/YARIŞ", "AVG/RACE")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.05]">
                  {ledger.driver_standings.map((row) => (
                    <tr key={row.driver} className="hover:bg-white/[0.04]">
                      <td className="py-2 text-slate-400">{row.rank}</td>
                      <td className="py-2 font-sans font-bold text-white">{row.driver}</td>
                      <td className="py-2 font-sans text-slate-400 truncate max-w-[140px]">{row.team}</td>
                      <td className="py-2 text-center text-slate-300">{row.incidents_count}</td>
                      <td className="py-2 text-right text-amber-300 font-bold">
                        {fmtUsd(row.total_cost_usd)}
                      </td>
                      <td className="py-2 text-right text-slate-400">
                        {fmtUsdCompact(row.avg_per_race_usd)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* SUBTAB 2: Excel Pivot Matrix */}
      {!loading && ledger && subTab === "matrix" && (
        <div className="f1-glass-panel rounded-xl p-4">
          {/* No padding on the scrolling box: sticky columns must sit flush with its edges */}
          <div className="overflow-x-auto">
          <table className="min-w-full text-[10.5px] font-mono f1-tabular border-collapse">
            <thead>
              <tr className="bg-[#E10600]/90 text-white">
                <th className="sticky left-0 z-10 bg-[#E10600] px-3 py-2 text-left whitespace-nowrap">
                  {pick("TAKIM", "TEAM")}
                </th>
                {ledger.race_columns.map((gp) => (
                  <th key={gp} className="px-2 py-2 text-center whitespace-nowrap border-l border-white/15">
                    {gp.slice(0, 7)}
                  </th>
                ))}
                <th className="sticky right-[76px] z-10 bg-[#9b0400] px-2.5 py-2 text-right whitespace-nowrap border-l border-white/25">
                  {pick("TOPLAM", "TOTAL")}
                </th>
                <th className="sticky right-0 z-10 box-border w-[76px] min-w-[76px] bg-[#7a0300] px-2.5 py-2 text-right whitespace-nowrap">
                  {pick("ORT.", "AVG.")}
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.06]">
              {ledger.team_standings.map((row) => (
                <tr key={row.team} className="hover:bg-white/[0.03]">
                  <td className="sticky left-0 z-10 bg-[#0F131C] px-3 py-2 font-sans font-bold text-white whitespace-nowrap border-r border-white/10">
                    {row.team}
                  </td>
                  {ledger.race_columns.map((gp) => {
                    const cost = row.race_costs[gp] || 0;
                    return (
                      <td
                        key={gp}
                        className={`px-2 py-2 text-center whitespace-nowrap border-l border-white/[0.04] ${heatBg(cost)}`}
                        title={`${row.team} • ${gp}: ${fmtUsd(cost)}`}
                      >
                        {fmtUsdCompact(cost)}
                      </td>
                    );
                  })}
                  <td className="sticky right-[76px] z-10 bg-[#131722] px-2.5 py-2 text-right font-bold text-amber-300 border-l border-white/15">
                    {fmtUsdCompact(row.total_cost_usd)}
                  </td>
                  <td className="sticky right-0 z-10 box-border w-[76px] min-w-[76px] bg-[#131722] px-2.5 py-2 text-right text-slate-300">
                    {fmtUsdCompact(row.avg_per_race_usd)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        </div>
      )}

      {/* SUBTAB 3: Editable Incident & Parts Ledger */}
      {!loading && ledger && subTab === "incidents" && (
        <div className="space-y-3">
          {/* Add Incident Bar */}
          <div className="f1-glass-panel rounded-xl p-3 flex flex-wrap items-end gap-2 text-xs">
            <div>
              <label className="block text-[9px] text-slate-400 mb-0.5">{pick("Yarış", "Race")}</label>
              <select
                value={newTrack}
                onChange={(e) => setNewTrack(e.target.value)}
                className="bg-[#0B0E14] border border-white/15 rounded px-2 py-1 text-white"
              >
                {ledger.race_columns.map((gp) => (
                  <option key={gp} value={gp}>{gp}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[9px] text-slate-400 mb-0.5">{pick("Takım", "Team")}</label>
              <input
                value={newTeam}
                onChange={(e) => setNewTeam(e.target.value)}
                placeholder={pick("Örn. Red Bull Racing", "e.g. Red Bull Racing")}
                className="bg-[#0B0E14] border border-white/15 rounded px-2 py-1 text-white w-36"
              />
            </div>
            <div>
              <label className="block text-[9px] text-slate-400 mb-0.5">{pick("Pilot", "Driver")}</label>
              <input
                value={newDriver}
                onChange={(e) => setNewDriver(e.target.value)}
                placeholder={pick("Örn. Max Verstappen", "e.g. Max Verstappen")}
                className="bg-[#0B0E14] border border-white/15 rounded px-2 py-1 text-white w-36"
              />
            </div>
            <div>
              <label className="block text-[9px] text-slate-400 mb-0.5">{pick("Tur", "Lap")}</label>
              <input
                type="number"
                min={1}
                value={newLap}
                onChange={(e) => setNewLap(Number(e.target.value) || 1)}
                className="bg-[#0B0E14] border border-white/15 rounded px-2 py-1 text-white w-14 font-mono"
              />
            </div>
            <div className="flex-1 min-w-[140px]">
              <label className="block text-[9px] text-slate-400 mb-0.5">
                {pick("Not / Kaza Açıklaması", "Note / Incident Description")}
              </label>
              <input
                value={newNote}
                onChange={(e) => setNewNote(e.target.value)}
                placeholder={pick("Örn. T1 temas, ön kanat + süspansiyon", "e.g. T1 contact, front wing + suspension")}
                className="w-full bg-[#0B0E14] border border-white/15 rounded px-2 py-1 text-white"
              />
            </div>
            <button
              type="button"
              onClick={addIncident}
              className="px-3 py-1.5 rounded-lg bg-[#E10600] hover:bg-[#c80500] text-white font-bold flex items-center gap-1"
            >
              <Plus className="w-3.5 h-3.5" /> {pick("Kaza Ekle", "Add Incident")}
            </button>
          </div>

          {/* Filters */}
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <select
              value={teamFilter}
              onChange={(e) => setTeamFilter(e.target.value)}
              className="bg-[#0F131C] border border-white/15 rounded-lg px-2.5 py-1 text-white"
            >
              <option value="ALL">
                {pick(`Tüm Takımlar (${uniqueTeams.length})`, `All Teams (${uniqueTeams.length})`)}
              </option>
              {uniqueTeams.map((t) => (
                <option key={t} value={t}>{t}</option>
              ))}
            </select>
            <select
              value={raceFilter}
              onChange={(e) => setRaceFilter(e.target.value)}
              className="bg-[#0F131C] border border-white/15 rounded-lg px-2.5 py-1 text-white"
            >
              <option value="ALL">{pick("Tüm Yarışlar", "All Races")}</option>
              {ledger.race_columns.map((gp) => (
                <option key={gp} value={gp}>{gp}</option>
              ))}
            </select>
            <span className="text-[11px] text-slate-400 font-mono">
              {filteredIncidents.length} {pick("kayıt gösteriliyor", "records shown")}
            </span>
          </div>

          {/* Spreadsheet incident list */}
          <div className="f1-glass-panel rounded-xl p-3 space-y-2 max-h-[540px] overflow-y-auto">
            {filteredIncidents.map((inc) => (
              <div
                key={inc.id}
                className="bg-[#0B0E14] rounded-xl p-3 border border-white/[0.08] space-y-2"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-white/10 text-slate-300">
                      R{inc.round} • {inc.track}
                    </span>
                    <strong className="text-white">{inc.driver}</strong>
                    <span className="text-slate-400">({inc.team})</span>
                    <span className="text-[10px] font-mono text-amber-300">
                      {lapTag(inc.lap_retired)} • {inc.status}
                    </span>
                    <span className="text-[10px] text-slate-500">{inc.note}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="font-mono font-bold text-amber-300 text-xs">
                      {fmtUsd(calcIncCost(inc))}
                    </span>
                    <button
                      type="button"
                      onClick={() => deleteIncident(inc.id)}
                      className="p-1 rounded text-slate-500 hover:text-red-400 hover:bg-red-500/10"
                      title={pick("Kaydı Sil", "Delete Record")}
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {draftParts.map((part) => {
                    const qty = inc.parts[part.key] || 0;
                    return (
                      <div
                        key={part.key}
                        className={`flex items-center gap-1 rounded-lg px-2 py-0.5 border text-[9.5px] ${
                          qty > 0
                            ? "bg-red-500/15 border-red-400/40 text-white"
                            : "bg-white/[0.03] border-white/[0.06] text-slate-500"
                        }`}
                      >
                        <span>{isEn ? part.label_en : part.label_tr}</span>
                        <button
                          type="button"
                          onClick={() => updatePartQty(inc.id, part.key, -1)}
                          className="w-4 h-4 rounded bg-black/40 hover:bg-black/70 text-slate-300 font-bold leading-none"
                        >
                          -
                        </button>
                        <span className="font-mono w-3 text-center">{qty}</span>
                        <button
                          type="button"
                          onClick={() => updatePartQty(inc.id, part.key, 1)}
                          className="w-4 h-4 rounded bg-black/40 hover:bg-black/70 text-slate-300 font-bold leading-none"
                        >
                          +
                        </button>
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* SUBTAB 4: Editable Part Price Catalog */}
      {!loading && ledger && subTab === "parts" && (
        <div className="f1-glass-panel rounded-xl p-4 space-y-4 max-w-2xl">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-bold uppercase tracking-wider text-white flex items-center gap-1.5">
              <Wrench className="w-4 h-4 text-sky-400" />{" "}
              {pick("Parça Birim Fiyatları & FIA Bütçe Sınırı", "Part Unit Costs & FIA Budget Cap")}
            </h3>
            <button
              type="button"
              onClick={handleSave}
              disabled={saving}
              className="px-3 py-1.5 rounded-lg bg-[#E10600] hover:bg-[#c80500] text-white text-xs font-bold flex items-center gap-1.5"
            >
              <Save className="w-3.5 h-3.5" /> {pick("Fiyatları Kaydet & Hesapla", "Save & Recalculate")}
            </button>
          </div>

          <div className="bg-[#0B0E14] rounded-lg p-3 border border-white/10 flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-200">
              {pick("FIA Sezonluk Bütçe Sınırı (USD)", "FIA Season Budget Cap (USD)")}
            </span>
            <input
              type="number"
              step={1000000}
              value={draftCap}
              onChange={(e) => {
                setDraftCap(Math.max(1_000_000, Number(e.target.value) || 135_000_000));
                setDirty(true);
              }}
              className="bg-[#131722] border border-white/15 rounded px-2.5 py-1 text-right font-mono text-xs text-white w-40"
            />
          </div>

          <div className="divide-y divide-white/[0.06]">
            {draftParts.map((part, idx) => (
              <div key={part.key} className="py-2 flex items-center justify-between gap-3">
                <div>
                  <div className="text-xs font-semibold text-white">
                    {isEn ? part.label_en : part.label_tr}
                  </div>
                  <div className="text-[10px] text-slate-500">
                    {isEn ? part.label_tr : part.label_en}
                  </div>
                </div>
                <div className="flex items-center gap-1.5 font-mono text-xs">
                  <span className="text-slate-400">$</span>
                  <input
                    type="number"
                    step={5000}
                    min={0}
                    value={part.unit_cost_usd}
                    onChange={(e) => {
                      const val = Math.max(0, Number(e.target.value) || 0);
                      setDraftParts((prev) =>
                        prev.map((p, i) => (i === idx ? { ...p, unit_cost_usd: val } : p))
                      );
                      setDirty(true);
                    }}
                    className="bg-[#0B0E14] border border-white/15 rounded px-2.5 py-1 text-right text-amber-300 w-32"
                  />
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
