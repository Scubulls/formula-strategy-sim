"use client";

import { CheckCircle2, Download, Globe2, Loader2, Play, Trophy } from "lucide-react";
import { useEffect, useState } from "react";
import { f1Api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { openF1ErrorText } from "@/lib/openf1Error";
import { importRace } from "@/lib/raceImport";
import { useRaceStore } from "@/store/useRaceStore";
import type {
  CatalogCalendarRace,
  CatalogSeasonsResponse,
  CatalogStandingsResponse,
  ChampionshipSimResponse,
  QualifyingResponse,
  SeasonAnalyticsResponse,
} from "@/types/api";

function CircuitRadarSvg({
  fullThrottle,
  braking,
  tyreWear,
  overtakeDiff,
  scRisk,
  isEn,
}: {
  fullThrottle: number;
  braking: number;
  tyreWear: number;
  overtakeDiff: number;
  scRisk: number;
  isEn: boolean;
}) {
  const cx = 80;
  const cy = 74;
  const rMax = 48;
  const labels = isEn
    ? ["Throttle", "Braking", "Tyre", "Overtake", "SC Risk"]
    : ["Gaz", "Fren", "Lastik", "Geçiş", "SC Risk"];
  const vals = [fullThrottle, braking, tyreWear, overtakeDiff, scRisk];
  const pt = (idx: number, val: number) => {
    const ang = -Math.PI / 2 + (idx * 2 * Math.PI) / 5;
    const r = (Math.max(0, Math.min(100, val)) / 100) * rMax;
    return [cx + Math.cos(ang) * r, cy + Math.sin(ang) * r] as const;
  };
  const polyPts = vals.map((v, i) => pt(i, v).map((n) => n.toFixed(1)).join(",")).join(" ");
  return (
    <svg viewBox="0 0 160 150" className="w-[160px] h-[150px] mx-auto">
      {[0.33, 0.66, 1.0].map((lvl) => (
        <polygon
          key={lvl}
          fill="none"
          stroke="rgba(255,255,255,0.12)"
          points={[0, 1, 2, 3, 4]
            .map((i) => pt(i, lvl * 100).map((n) => n.toFixed(1)).join(","))
            .join(" ")}
        />
      ))}
      <polygon fill="rgba(225,6,0,0.28)" stroke="#E10600" strokeWidth="1.8" points={polyPts} />
      {labels.map((lbl, i) => {
        const [lx, ly] = pt(i, 126);
        return (
          <text
            key={lbl}
            x={lx.toFixed(1)}
            y={ly.toFixed(1)}
            textAnchor="middle"
            dominantBaseline="middle"
            fontSize="8.5"
            fill="#CBD5E1"
            fontFamily="monospace"
          >
            {lbl}
          </text>
        );
      })}
    </svg>
  );
}

export function SeasonsCatalogView() {
  const { setRaceId, setActiveTab, racesVersion, importState } = useRaceStore();
  const { isEn, pick, fmtPct } = useI18n();
  const [seasonsInfo, setSeasonsInfo] = useState<CatalogSeasonsResponse | null>(null);
  const [year, setYear] = useState<number>(2026);
  const [subTab, setSubTab] = useState<
    "circuits" | "drivers" | "constructors" | "qualifying" | "analytics" | "championship"
  >("circuits");
  const [calendar, setCalendar] = useState<CatalogCalendarRace[]>([]);
  const [openF1Error, setOpenF1Error] = useState<string | null>(null);
  const [standings, setStandings] = useState<CatalogStandingsResponse | null>(null);
  const [quali, setQuali] = useState<QualifyingResponse | null>(null);
  const [qualiTrack, setQualiTrack] = useState<string>("");
  const [analytics, setAnalytics] = useState<SeasonAnalyticsResponse | null>(null);
  const [selectedDnaRound, setSelectedDnaRound] = useState<number>(1);
  const [remRaces, setRemRaces] = useState<number>(5);
  const [seasonReady, setSeasonReady] = useState<number | null>(null);
  const [champSim, setChampSim] = useState<ChampionshipSimResponse | null>(null);
  const [simLoading, setSimLoading] = useState(false);
  const [loading, setLoading] = useState(false);
  const importingKey = importState?.phase === "running" ? importState.sessionKey : null;

  useEffect(() => {
    f1Api.getCatalogSeasons().then((res) => {
      setSeasonsInfo(res);
      if (res.synced_seasons.length > 0) {
        setYear(res.synced_seasons[0]);
      }
    });
  }, []);

  useEffect(() => {
    let active = true;
    setLoading(true);
    Promise.all([f1Api.getCatalogCalendar(year), f1Api.getCatalogStandings(year)])
      .then(([calResp, stResp]) => {
        if (active) {
          setCalendar(calResp.races);
          setOpenF1Error(calResp.openf1_error ?? null);
          // A finished season has nothing left to race.
          const left = Math.min(15, calResp.races.filter((r) => !r.winner).length);
          setRemRaces(left);
          setSeasonReady(year);
          setStandings(stResp);
        }
      })
      .catch(() => null)
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [year, racesVersion]);

  useEffect(() => {
    if (subTab === "qualifying") {
      f1Api
        .getCatalogQualifying(year, qualiTrack || undefined)
        .then((res) => {
          setQuali(res);
          if (!qualiTrack && res.track) setQualiTrack(res.track);
        })
        .catch(() => setQuali(null));
    } else if (subTab === "analytics") {
      f1Api
        .getCatalogAnalytics(year)
        .then((res) => {
          setAnalytics(res);
          if (res.circuits_dna.length > 0) setSelectedDnaRound(res.circuits_dna[0].round);
        })
        .catch(() => setAnalytics(null));
    } else if (subTab === "championship" && seasonReady === year && (!champSim || champSim.year !== year)) {
      setSimLoading(true);
      f1Api
        .simulateChampionship(year, remRaces, 2000)
        .then((res) => setChampSim(res))
        .catch(() => setChampSim(null))
        .finally(() => setSimLoading(false));
    }
  }, [subTab, year, qualiTrack, seasonReady]);

  // Progress and the "open" button appear in the top bar, so the user stays on this page.
  const handleImportRace = (race: CatalogCalendarRace) => {
    if (!race.openf1_session_key) return;
    void importRace({
      sessionKey: race.openf1_session_key,
      label: `${race.year} ${race.country}`,
      telemetryMinutes: 8,
      autoOpen: false,
    });
  };

  const leaderDriver = standings?.drivers[0];
  const leaderTeam = standings?.constructors[0];

  return (
    <div className="flex-1 overflow-y-auto p-4 sm:p-5 space-y-4">
      {/* Header & Season Picker */}
      <div className="f1-glass-panel rounded-xl p-4 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-full bg-sky-500/20 border border-sky-500/50 flex items-center justify-center text-sky-400">
            <Globe2 className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-lg font-bold tracking-wider uppercase">
              {pick("Sezonlar & Pist Merkezi (2022–2026)", "Seasons & Circuits Hub (2022–2026)")}
            </h2>
            <p className="text-xs text-slate-400">
              {pick("Veri seti", "Dataset")}:{" "}
              <code className="text-slate-200">toUpperCase78/formula1-datasets</code> +{" "}
              {pick("tek tıkla OpenF1 pist aktarımı", "1-click OpenF1 Circuit Importer")}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-1.5 bg-[#0B0E14] p-1 rounded-lg border border-white/10">
          {(seasonsInfo?.supported_seasons ?? [2026, 2025, 2024, 2023, 2022]).map((y) => (
            <button
              key={y}
              type="button"
              onClick={() => setYear(y)}
              className={`px-3 py-1 rounded text-xs font-mono font-bold transition-colors ${
                year === y
                  ? "bg-[#E10600] text-white"
                  : "text-slate-300 hover:bg-white/10"
              }`}
            >
              {y}
            </button>
          ))}
        </div>
      </div>

      {/* Season Summary Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        <div className="f1-glass-panel rounded-xl p-4 border-l-4 border-l-amber-400">
          <div className="text-[10px] font-bold tracking-widest text-slate-400 uppercase flex items-center gap-1.5">
            <Trophy className="w-3.5 h-3.5 text-amber-400" /> {year}{" "}
            {pick("Pilotlar Şampiyonu / Lider", "Driver Champion / Leader")}
          </div>
          <div className="text-xl font-bold mt-1">{leaderDriver?.driver ?? "--"}</div>
          <div className="text-xs font-mono text-slate-400">
            {leaderDriver
              ? `${leaderDriver.team} • ${leaderDriver.points} ${pick("puan", "pts")} • ${leaderDriver.wins} ${pick("galibiyet", "wins")}`
              : ""}
          </div>
        </div>
        <div className="f1-glass-panel rounded-xl p-4 border-l-4 border-l-sky-400">
          <div className="text-[10px] font-bold tracking-widest text-slate-400 uppercase">
            {year} {pick("Markalar Lideri", "Constructor Leader")}
          </div>
          <div className="text-xl font-bold mt-1">{leaderTeam?.team ?? "--"}</div>
          <div className="text-xs font-mono text-slate-400">
            {leaderTeam
              ? `${leaderTeam.chassis} • ${leaderTeam.points} ${pick("puan", "pts")} • ${leaderTeam.wins} ${pick("galibiyet", "wins")}`
              : ""}
          </div>
        </div>
        <div className="f1-glass-panel rounded-xl p-4 border-l-4 border-l-emerald-400">
          <div className="text-[10px] font-bold tracking-widest text-slate-400 uppercase">
            {pick("Takvim Kapsamı", "Calendar Coverage")}
          </div>
          <div className="text-xl font-bold font-mono f1-tabular mt-1">
            {calendar.length} {pick("Grand Prix", "Grands Prix")}
          </div>
          <div className="text-xs text-slate-400">
            {calendar.filter((c) => c.ingested).length}{" "}
            {pick(
              "pist 60 FPS replay ve Strateji Lab için yüklü",
              "circuits ingested for full 60 FPS replay & Strategy Lab"
            )}
          </div>
        </div>
      </div>

      {/* Sub-Tabs */}
      <div className="flex flex-wrap items-center gap-2">
        {[
          { id: "circuits", label: `${pick("Pist & Takvim", "Circuits & Calendar")} (${calendar.length})` },
          { id: "drivers", label: `${pick("Pilotlar", "Drivers")} (${standings?.drivers.length ?? 0})` },
          { id: "constructors", label: `${pick("Markalar", "Constructors")} (${standings?.constructors.length ?? 0})` },
          { id: "qualifying", label: pick("Sıralama (Q1/Q2/Q3)", "Qualifying (Q1/Q2/Q3)") },
          { id: "analytics", label: pick("Takım Arkadaşı & Pist DNA", "Teammate H2H & Circuit DNA") },
          { id: "championship", label: pick("Şampiyona Sim (WDC/WCC)", "Championship Sim (WDC/WCC)") },
        ].map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setSubTab(t.id as typeof subTab)}
            className={`px-3.5 py-2 rounded-lg text-xs font-bold tracking-wider transition-all ${
              subTab === t.id
                ? "bg-white text-[#0B0E14]"
                : "bg-white/[0.06] text-slate-300 hover:bg-white/[0.12]"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="f1-glass-panel rounded-xl p-12 flex items-center justify-center gap-3 text-slate-300">
          <Loader2 className="w-5 h-5 animate-spin text-[#E10600]" />
          {pick(`${year} sezon verisi yükleniyor...`, `Loading ${year} season dataset...`)}
        </div>
      ) : (
        <>
          {subTab === "circuits" && openF1Error && (
            <div
              role="status"
              className="rounded-xl border border-amber-400/40 bg-amber-500/10 px-4 py-3 text-xs text-amber-100"
            >
              {openF1ErrorText({ code: openF1Error, message: "" }, pick)}
            </div>
          )}
          {subTab === "circuits" && (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
              {calendar.map((race) => (
                <div
                  key={`${race.year}-${race.round}`}
                  className={`f1-glass-panel rounded-xl p-4 flex flex-col justify-between gap-3 border ${
                    race.ingested ? "border-emerald-500/40" : "border-white/10"
                  }`}
                >
                  <div>
                    <div className="flex items-center justify-between text-[10px] font-mono text-slate-400">
                      <span className="font-bold text-[#E10600]">
                        {pick("HAFTA", "ROUND")} {race.round}
                      </span>
                      <span>{race.race_date}</span>
                    </div>
                    <h3 className="text-sm font-bold mt-1 text-white">{race.gp_name}</h3>
                    <div className="text-xs text-slate-300">
                      {race.circuit_name} • {race.city}, {race.country}
                    </div>
                    <div className="mt-2.5 grid grid-cols-3 gap-2 text-[10px] font-mono f1-tabular">
                      <div className="bg-[#0B0E14] rounded p-1.5 text-center border border-white/5">
                        <span className="text-slate-500 block">{pick("UZUNLUK", "LEN")}</span>
                        <strong>{race.circuit_length_km ?? "--"} km</strong>
                      </div>
                      <div className="bg-[#0B0E14] rounded p-1.5 text-center border border-white/5">
                        <span className="text-slate-500 block">{pick("TUR", "LAPS")}</span>
                        <strong>{race.laps ?? "--"}</strong>
                      </div>
                      <div className="bg-[#0B0E14] rounded p-1.5 text-center border border-white/5">
                        <span className="text-slate-500 block">{pick("REKOR", "REC")}</span>
                        <strong>{race.lap_record || "--"}</strong>
                      </div>
                    </div>
                    {race.winner && (
                      <div className="mt-2 text-[11px] text-slate-300">
                        {pick("Kazanan", "Winner")}: <strong className="text-amber-300">{race.winner}</strong>{" "}
                        <span className="text-slate-500">({race.winner_team})</span>
                      </div>
                    )}
                  </div>

                  <div>
                    {race.ingested ? (
                      <button
                        type="button"
                        onClick={() => {
                          setRaceId(race.race_id);
                          setActiveTab("tracker");
                        }}
                        className="w-full py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold flex items-center justify-center gap-1.5"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        <Play className="w-3 h-3" />{" "}
                        {pick("Yarış Merkezi & Strateji Lab'de Aç", "Open in Tracker & Strategy Lab")}
                      </button>
                    ) : race.openf1_session_key ? (
                      <button
                        type="button"
                        disabled={importingKey !== null}
                        onClick={() => handleImportRace(race)}
                        className="w-full py-2 rounded-lg bg-white/10 hover:bg-[#E10600] border border-white/15 text-white text-xs font-bold flex items-center justify-center gap-1.5 transition-colors disabled:opacity-50"
                      >
                        {importingKey === race.openf1_session_key ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <Download className="w-3.5 h-3.5" />
                        )}
                        {pick("OpenF1 ile İndir", "Import via OpenF1")}
                      </button>
                    ) : (
                      <div className="text-[10px] text-center text-slate-500 py-1.5 font-mono">
                        {openF1Error
                          ? pick("Şu an indirilemiyor", "Cannot be downloaded right now")
                          : pick(
                              "Tarihsel Sonuçlar Yüklü (Telemetri için FastF1 CLI)",
                              "Historical Results Loaded (FastF1 CLI for Telemetry)"
                            )}
                      </div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}

          {subTab === "drivers" && standings && (
            <div className="f1-glass-panel rounded-xl overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="text-[10px] uppercase tracking-wider text-slate-400 bg-[#0F141F] border-b border-white/10">
                    <tr>
                      <th className="py-2.5 px-3 text-center">{pick("P", "POS")}</th>
                      <th className="py-2.5 px-3 text-left">{pick("PİLOT", "DRIVER")}</th>
                      <th className="py-2.5 px-3 text-left">{pick("TAKIM", "TEAM")}</th>
                      <th className="py-2.5 px-3 text-left">{pick("ÜLKE", "COUNTRY")}</th>
                      <th className="py-2.5 px-3 text-right">{pick("GALİB.", "WINS")}</th>
                      <th className="py-2.5 px-3 text-right">{pick("PODYUM", "PODIUMS")}</th>
                      <th className="py-2.5 px-3 text-right">{pick("POLE", "POLES")}</th>
                      <th className="py-2.5 px-3 text-right">{pick("PUAN", "POINTS")}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.05] font-mono f1-tabular">
                    {standings.drivers.map((d) => (
                      <tr key={d.driver} className="hover:bg-white/[0.04]">
                        <td className="py-2 px-3 text-center font-bold">{d.position}</td>
                        <td className="py-2 px-3 font-sans font-bold text-white">
                          {d.driver}{" "}
                          <span className="text-[10px] text-slate-500 font-mono">
                            #{d.number}
                          </span>
                        </td>
                        <td className="py-2 px-3 font-sans text-slate-300">{d.team}</td>
                        <td className="py-2 px-3 font-sans text-slate-400">{d.country}</td>
                        <td className="py-2 px-3 text-right text-amber-300 font-bold">{d.wins}</td>
                        <td className="py-2 px-3 text-right text-slate-300">{d.podiums}</td>
                        <td className="py-2 px-3 text-right text-purple-300">{d.poles}</td>
                        <td className="py-2 px-3 text-right font-bold text-emerald-400">
                          {d.points}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {subTab === "constructors" && standings && (
            <div className="f1-glass-panel rounded-xl overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="text-[10px] uppercase tracking-wider text-slate-400 bg-[#0F141F] border-b border-white/10">
                    <tr>
                      <th className="py-2.5 px-3 text-center">{pick("P", "POS")}</th>
                      <th className="py-2.5 px-3 text-left">{pick("TAKIM", "TEAM")}</th>
                      <th className="py-2.5 px-3 text-left">{pick("ŞASİ", "CHASSIS")}</th>
                      <th className="py-2.5 px-3 text-left">{pick("GÜÇ ÜNİTESİ", "POWER UNIT")}</th>
                      <th className="py-2.5 px-3 text-left">{pick("TAKIM PATRONU", "TEAM CHIEF")}</th>
                      <th className="py-2.5 px-3 text-right">{pick("GALİB.", "WINS")}</th>
                      <th className="py-2.5 px-3 text-right">{pick("PUAN", "POINTS")}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.05] font-mono f1-tabular">
                    {standings.constructors.map((t) => (
                      <tr key={t.team} className="hover:bg-white/[0.04]">
                        <td className="py-2 px-3 text-center font-bold">{t.position}</td>
                        <td className="py-2 px-3 font-sans font-bold text-white">{t.team}</td>
                        <td className="py-2 px-3 text-sky-300">{t.chassis || "--"}</td>
                        <td className="py-2 px-3 font-sans text-slate-300">
                          {t.power_unit || "--"}
                        </td>
                        <td className="py-2 px-3 font-sans text-slate-400">
                          {t.team_chief || "--"}
                        </td>
                        <td className="py-2 px-3 text-right text-amber-300 font-bold">{t.wins}</td>
                        <td className="py-2 px-3 text-right font-bold text-emerald-400">
                          {t.points}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {subTab === "qualifying" && (
            <div className="f1-glass-panel rounded-xl p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-bold uppercase tracking-wider text-white">
                  {pick("Sıralama Turları (Q1 / Q2 / Q3)", "Qualifying Results (Q1 / Q2 / Q3)")}
                </h3>
                <select
                  value={qualiTrack}
                  onChange={(e) => setQualiTrack(e.target.value)}
                  className="bg-[#0B0E14] border border-white/15 rounded-lg px-2.5 py-1 text-xs text-white"
                >
                  {(quali?.tracks ?? []).map((tr) => (
                    <option key={tr} value={tr}>{tr}</option>
                  ))}
                </select>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-xs font-mono f1-tabular">
                  <thead className="text-[10px] text-slate-400 border-b border-white/10">
                    <tr>
                      <th className="py-2 px-2 text-center">{pick("P", "POS")}</th>
                      <th className="py-2 px-2 text-left">{pick("PİLOT", "DRIVER")}</th>
                      <th className="py-2 px-2 text-left">{pick("TAKIM", "TEAM")}</th>
                      <th className="py-2 px-2 text-right">Q1</th>
                      <th className="py-2 px-2 text-right">Q2</th>
                      <th className="py-2 px-2 text-right text-purple-300">Q3</th>
                      <th className="py-2 px-2 text-center">{pick("TUR", "LAPS")}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.05]">
                    {(quali?.results ?? []).map((r, i) => (
                      <tr key={`${r.driver}-${i}`} className="hover:bg-white/[0.04]">
                        <td className="py-1.5 px-2 text-center font-bold">{r.position_label}</td>
                        <td className="py-1.5 px-2 font-sans font-bold text-white">{r.driver}</td>
                        <td className="py-1.5 px-2 font-sans text-slate-400">{r.team}</td>
                        <td className="py-1.5 px-2 text-right text-slate-300">{r.q1 || "—"}</td>
                        <td className="py-1.5 px-2 text-right text-amber-200">{r.q2 || "—"}</td>
                        <td className="py-1.5 px-2 text-right text-purple-300 font-bold">{r.q3 || "—"}</td>
                        <td className="py-1.5 px-2 text-center text-slate-400">{r.laps}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {subTab === "analytics" && analytics && (
            <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
              {/* Teammate H2H */}
              <div className="f1-glass-panel rounded-xl p-4 space-y-2.5 xl:col-span-2">
                <h3 className="text-xs font-bold uppercase tracking-wider text-white">
                  {pick(
                    "Takım Arkadaşı Kıyaslaması (Sıralama & Yarış H2H)",
                    "Teammate Comparison (Qualifying & Race H2H)"
                  )}
                </h3>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                  {analytics.teammate_h2h.map((h) => (
                    <div key={h.team} className="bg-[#0B0E14] rounded-lg p-3 border border-white/[0.07] space-y-1.5">
                      <div className="text-[10px] font-bold uppercase text-amber-300">{h.team}</div>
                      <div className="flex items-center justify-between text-xs font-bold text-white">
                        <span>{h.driver_a}</span>
                        <span className="text-[10px] text-slate-500 font-mono">vs</span>
                        <span>{h.driver_b}</span>
                      </div>
                      <div className="flex items-center justify-between text-[10.5px] font-mono text-slate-300">
                        <span>Q: <strong className="text-purple-300">{h.quali_a}-{h.quali_b}</strong></span>
                        <span>R: <strong className="text-emerald-300">{h.race_a}-{h.race_b}</strong></span>
                        <span>{pick("Puan", "Pts")}: {h.points_a}/{h.points_b}</span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {/* Circuit DNA Radar SVG */}
              <div className="f1-glass-panel rounded-xl p-4 space-y-3">
                <h3 className="text-xs font-bold uppercase tracking-wider text-white">
                  {pick("Pist DNA Radar Profili", "Circuit DNA Radar Profile")}
                </h3>
                <select
                  value={selectedDnaRound}
                  onChange={(e) => setSelectedDnaRound(Number(e.target.value))}
                  className="w-full bg-[#0B0E14] border border-white/15 rounded-lg px-2.5 py-1.5 text-xs text-white"
                >
                  {analytics.circuits_dna.map((c) => (
                    <option key={c.round} value={c.round}>
                      R{c.round} • {c.country} ({c.circuit_name})
                    </option>
                  ))}
                </select>
                {(() => {
                  const cd = analytics.circuits_dna.find((c) => c.round === selectedDnaRound) ?? analytics.circuits_dna[0];
                  if (!cd) return null;
                  return (
                    <>
                      <CircuitRadarSvg
                        fullThrottle={cd.full_throttle}
                        braking={cd.braking}
                        tyreWear={cd.tyre_wear}
                        overtakeDiff={cd.overtake_difficulty}
                        scRisk={cd.sc_risk}
                        isEn={isEn}
                      />
                      <div className="grid grid-cols-3 gap-1.5 text-center font-mono text-[10px]">
                        <div className="bg-[#0B0E14] rounded p-1.5">
                          <span className="text-slate-500 block text-[8px]">{pick("TAM GAZ", "THROTTLE")}</span>
                          <strong className="text-white">{fmtPct(cd.full_throttle, 0)}</strong>
                        </div>
                        <div className="bg-[#0B0E14] rounded p-1.5">
                          <span className="text-slate-500 block text-[8px]">{pick("TOP HIZ", "TOP SPEED")}</span>
                          <strong className="text-sky-300">{cd.top_speed_kmh}</strong>
                        </div>
                        <div className="bg-[#0B0E14] rounded p-1.5">
                          <span className="text-slate-500 block text-[8px]">{pick("SC RİSK", "SC RISK")}</span>
                          <strong className="text-amber-300">{fmtPct(cd.sc_risk, 0)}</strong>
                        </div>
                      </div>
                    </>
                  );
                })()}
              </div>

              {/* Start Masters */}
              <div className="f1-glass-panel rounded-xl p-4 space-y-2 xl:col-span-3">
                <h3 className="text-xs font-bold uppercase tracking-wider text-white">
                  {pick(
                    "Start & Yarış Kazanım Ustaları (Grid → Bitiş Ortalaması)",
                    "Start & Race Gain Masters (Avg Grid → Finish)"
                  )}
                </h3>
                <div className="grid grid-cols-2 md:grid-cols-5 gap-2 text-xs font-mono">
                  {analytics.start_masters.slice(0, 10).map((s) => (
                    <div key={s.driver} className="bg-[#0B0E14] rounded-lg p-2 border border-white/[0.06] flex items-center justify-between">
                      <div className="min-w-0">
                        <div className="font-sans font-bold text-white truncate">{s.driver}</div>
                        <div className="text-[9px] text-slate-500">
                          {s.races} {pick("yarış", "races")}
                        </div>
                      </div>
                      <span className={`font-bold ${s.avg_positions_gained >= 0 ? "text-emerald-400" : "text-red-400"}`}>
                        {s.avg_positions_gained >= 0 ? "+" : ""}{s.avg_positions_gained.toFixed(1)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {subTab === "championship" && (
            <div className="space-y-4">
              <div className="f1-glass-panel rounded-xl p-4 flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h3 className="text-xs font-bold uppercase tracking-wider text-white">
                    {pick(
                      "Şampiyona Senaryo Simülatörü (WDC / WCC — 2.000 Monte Carlo)",
                      "Championship Scenario Simulator (WDC / WCC — 2,000 Monte Carlo)"
                    )}
                  </h3>
                  <p className="text-[11px] text-slate-400">
                    {pick(
                      "Kalan yarış sayısını değiştirerek sezon sonu şampiyonluk olasılıklarını hesaplayın.",
                      "Adjust remaining races to simulate end-of-season title probabilities."
                    )}
                    {remRaces === 0 &&
                      ` ${pick("0: sezon bitti, sonuç kesin puan durumu.", "0: the season is over, so this is the final table.")}`}
                  </p>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-xs font-mono text-slate-300">
                    {pick("Kalan Yarış", "Races Left")}: <strong>{remRaces}</strong>
                  </span>
                  <input
                    type="range"
                    min={0}
                    max={15}
                    aria-label={pick("Kalan yarış", "Races left")}
                    value={remRaces}
                    onChange={(e) => setRemRaces(Number(e.target.value))}
                    className="w-28 accent-[#E10600]"
                  />
                  <button
                    type="button"
                    disabled={simLoading}
                    onClick={() => {
                      setSimLoading(true);
                      f1Api
                        .simulateChampionship(year, remRaces, 2000)
                        .then((r) => setChampSim(r))
                        .finally(() => setSimLoading(false));
                    }}
                    className="px-3 py-1.5 rounded-lg bg-[#E10600] hover:bg-[#c80500] text-white text-xs font-bold"
                  >
                    {simLoading ? pick("Hesaplanıyor...", "Computing...") : pick("Simüle Et", "Simulate")}
                  </button>
                </div>
              </div>

              {champSim && (
                <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
                  <div className="f1-glass-panel rounded-xl p-4 space-y-2.5">
                    <h4 className="text-xs font-bold uppercase text-amber-300">
                      {pick("WDC — Pilotlar Şampiyonluk İhtimali", "WDC — Drivers' Title Probability")}
                    </h4>
                    {champSim.wdc.slice(0, 8).map((d) => (
                      <div key={d.driver} className="space-y-1 text-xs font-mono">
                        <div className="flex justify-between">
                          <span className="font-sans font-bold text-white">{d.driver} <span className="text-slate-500 font-normal">({d.current_points}p → ~{d.expected_final_points}p)</span></span>
                          <strong className="text-amber-300">{fmtPct(d.title_prob_pct, 1)}</strong>
                        </div>
                        <div className="h-2 rounded-full bg-white/[0.06] overflow-hidden">
                          <div className="h-full bg-gradient-to-r from-[#E10600] to-amber-400" style={{ width: `${Math.max(1, d.title_prob_pct)}%` }} />
                        </div>
                      </div>
                    ))}
                  </div>
                  <div className="f1-glass-panel rounded-xl p-4 space-y-2.5">
                    <h4 className="text-xs font-bold uppercase text-sky-300">
                      {pick("WCC — Markalar Şampiyonluk İhtimali", "WCC — Constructors' Title Probability")}
                    </h4>
                    {champSim.wcc.slice(0, 8).map((t) => (
                      <div key={t.team} className="space-y-1 text-xs font-mono">
                        <div className="flex justify-between">
                          <span className="font-sans font-bold text-white">{t.team} <span className="text-slate-500 font-normal">({t.current_points}p → ~{t.expected_final_points}p)</span></span>
                          <strong className="text-sky-300">{fmtPct(t.title_prob_pct, 1)}</strong>
                        </div>
                        <div className="h-2 rounded-full bg-white/[0.06] overflow-hidden">
                          <div className="h-full bg-gradient-to-r from-sky-500 to-emerald-400" style={{ width: `${Math.max(1, t.title_prob_pct)}%` }} />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
