"use client";

import {
  Download,
  Flag,
  Loader2,
  Pause,
  Play,
  RefreshCw,
  Volume2,
  Wifi,
  Wind,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { SourceCredit } from "@/components/DataCredits";
import { compoundColor, compoundLetter, f1Api, formatLapTime, formatSectorTime } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { openF1ErrorText, openF1Problem, type OpenF1Problem } from "@/lib/openf1Error";
import { importRace } from "@/lib/raceImport";
import { useRaceStore } from "@/store/useRaceStore";
import type { LiveSnapshot, OpenF1SessionSummary } from "@/types/api";

function miniSectorColor(code: number): string {
  // Official OpenF1 / FIA segment codes
  if (code === 2051) return "#A855F7"; // Purple (overall best)
  if (code === 2049) return "#22C55E"; // Green (personal best)
  if (code === 2048) return "#EAB308"; // Yellow
  if (code === 2064) return "#38BDF8"; // Pit lane
  return "rgba(255,255,255,0.12)";
}

/** OpenF1 sends seconds as numbers, but lapped cars as ready-made text such as "+1 LAP". */
function formatGap(gap: number | string): string {
  const text = String(gap);
  return text.startsWith("+") ? text : `+${text}`;
}

export function LiveOpenF1View() {
  const importing = useRaceStore((s) => s.importState?.phase === "running");
  const { locale, pick } = useI18n();
  const [sessions, setSessions] = useState<OpenF1SessionSummary[]>([]);
  const [selectedKey, setSelectedKey] = useState<string>("latest");
  const [snapshot, setSnapshot] = useState<LiveSnapshot | null>(null);
  const [streaming, setStreaming] = useState(true);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<OpenF1Problem | null>(null);
  const esRef = useRef<EventSource | null>(null);

  useEffect(() => {
    Promise.all([
      f1Api.getLiveSessions(2026, "Race").catch(() => ({ sessions: [] })),
      f1Api.getLiveSessions(2025, "Race").catch(() => ({ sessions: [] })),
      f1Api.getLiveSessions(2024, "Race").catch(() => ({ sessions: [] })),
    ]).then(([s26, s25, s24]) => {
      setSessions([...s26.sessions, ...s25.sessions, ...s24.sessions]);
    });
  }, []);

  // Load initial snapshot + open SSE stream
  useEffect(() => {
    setError(null);
    setLoading(true);
    let cancelled = false;

    f1Api
      .getLiveSnapshot(selectedKey)
      .then((snap) => {
        if (!cancelled) {
          setSnapshot(snap);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(openF1Problem(err));
          setLoading(false);
        }
      });

    if (streaming) {
      const es = new EventSource(f1Api.liveStreamUrl(selectedKey, 10));
      esRef.current = es;
      es.onmessage = (ev) => {
        try {
          const parsed = JSON.parse(ev.data) as LiveSnapshot;
          if (!cancelled) {
            setSnapshot(parsed);
            setLoading(false);
            setError(null);
          }
        } catch {
          // ignore malformed tick
        }
      };
      // The API reached us but OpenF1 did not answer it; the last good snapshot stays on screen
      es.addEventListener("stream_error", (ev) => {
        if (cancelled) return;
        try {
          const { code, error: message } = JSON.parse((ev as MessageEvent<string>).data) as {
            code?: string;
            error?: string;
          };
          setError({ code: code ?? null, message: message ?? "" });
          setLoading(false);
        } catch {
          // ignore malformed tick
        }
      });
      es.onerror = () => {
        // Keep last good snapshot; SSE will retry automatically
      };
      return () => {
        cancelled = true;
        es.close();
        esRef.current = null;
      };
    }

    return () => {
      cancelled = true;
    };
  }, [selectedKey, streaming]);

  // Progress and the "open" button appear in the top bar, so the live view stays open.
  const handleImport = () => {
    if (!snapshot) return;
    void importRace({
      sessionKey: snapshot.session.session_key,
      label: `${snapshot.session.year} ${snapshot.session.country_name}`,
      telemetryMinutes: 8,
      autoOpen: false,
    });
  };

  return (
    <div className="flex-1 overflow-y-auto p-4 sm:p-5 space-y-4">
      {/* Live Stream Control Bar */}
      <div className="f1-glass-panel rounded-xl p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <div className="w-10 h-10 rounded-full bg-[#E10600]/20 border border-[#E10600]/50 flex items-center justify-center text-[#E10600] shrink-0">
            <Wifi className="w-5 h-5" />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h2 className="text-base sm:text-lg font-bold tracking-wider uppercase truncate">
                {snapshot
                  ? `${snapshot.session.year} ${snapshot.session.country_name} — ${snapshot.session.circuit_short_name}`
                  : pick("OpenF1 Canlı Yayın", "OpenF1 Live Stream")}
              </h2>
              {snapshot && (
                <span
                  className={`text-[10px] font-bold px-2 py-0.5 rounded-full uppercase tracking-wider shrink-0 ${
                    snapshot.is_live_now
                      ? "bg-[#E10600] text-white animate-pulse"
                      : "bg-emerald-500/20 border border-emerald-500/40 text-emerald-300"
                  }`}
                >
                  {snapshot.mode_label}
                </span>
              )}
            </div>
            <p className="text-[11px] text-slate-400">
              {pick(
                "Rate-limit korumalı gerçek zamanlı OpenF1 SSE akışı • FIA Mini-Sektörler, Ara Fark, Speed Trap ve Takım Radyosu",
                "Rate-limit protected real-time OpenF1 SSE stream • FIA Mini-Sectors, Interval, Speed Trap & Team Radio"
              )}
            </p>
            <SourceCredit source="openf1" />
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={selectedKey}
            onChange={(e) => setSelectedKey(e.target.value)}
            className="bg-[#0B0E14] border border-white/15 rounded-lg px-3 py-1.5 text-xs font-bold max-w-[230px]"
          >
            <option value="latest">{pick("SON SEANS (OpenF1)", "LATEST SESSION (OpenF1)")}</option>
            {sessions.map((s) => (
              <option key={s.session_key} value={String(s.session_key)}>
                {s.year} {s.country_name} ({s.circuit_short_name})
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => setStreaming((v) => !v)}
            className={`px-3 py-1.5 rounded-lg text-xs font-bold flex items-center gap-1.5 border ${
              streaming
                ? "bg-emerald-600 border-emerald-500 text-white"
                : "bg-slate-800 border-white/15 text-slate-200"
            }`}
          >
            {streaming ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
            {streaming ? pick("CANLI SSE", "SSE LIVE") : pick("DURAKLATILDI", "PAUSED")}
          </button>

          <button
            type="button"
            onClick={() =>
              f1Api
                .getLiveSnapshot(selectedKey)
                .then((s) => {
                  setSnapshot(s);
                  setError(null);
                })
                .catch((err) => setError(openF1Problem(err)))
            }
            className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 border border-white/15 text-slate-200"
            title={pick("Anlık görüntüyü yenile", "Refresh snapshot")}
          >
            <RefreshCw className="w-3.5 h-3.5" />
          </button>

          {snapshot && (
            <button
              type="button"
              disabled={importing}
              onClick={handleImport}
              className="px-3 py-1.5 rounded-lg bg-[#E10600] hover:bg-red-600 disabled:opacity-50 text-white text-xs font-bold flex items-center gap-1.5"
            >
              {importing ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Download className="w-3.5 h-3.5" />
              )}
              {pick("Strateji Lab'e Aktar", "Import to Strategy Lab")}
            </button>
          )}
        </div>
      </div>

      {loading && !snapshot && (
        <div className="f1-glass-panel rounded-xl p-12 flex items-center justify-center gap-3 text-slate-300">
          <Loader2 className="w-5 h-5 animate-spin text-[#E10600]" />
          {pick(
            "OpenF1 canlı zamanlama verileri yükleniyor...",
            "Loading OpenF1 live timing data..."
          )}
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-amber-400/40 bg-amber-500/10 px-4 py-3 text-sm text-amber-100"
        >
          {openF1ErrorText(error, pick)}
          {snapshot && (
            <span className="block mt-1 text-xs text-amber-200/80">
              {pick("Aşağıdaki tablo son alınan veridir.", "The table below is the last data received.")}
            </span>
          )}
        </div>
      )}

      {snapshot && (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
          {/* Broadcast Timing Tower */}
          <div className="xl:col-span-8 f1-glass-panel rounded-xl overflow-hidden">
            <div className="px-4 py-2.5 border-b border-white/10 flex items-center justify-between">
              <span className="text-xs font-bold tracking-wider uppercase text-slate-200">
                {pick(
                  `OpenF1 Zamanlama Kulesi (${snapshot.timing_tower.length} Pilot)`,
                  `OpenF1 Timing Tower (${snapshot.timing_tower.length} Drivers)`
                )}
              </span>
              <span className="text-[10px] font-mono text-slate-400">
                {pick("Güncellendi", "Updated")}:{" "}
                {new Date(snapshot.fetched_at_utc).toLocaleTimeString(locale === "en" ? "en-US" : "tr-TR")}
              </span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="text-[10px] uppercase tracking-wider text-slate-400 bg-[#0F141F] border-b border-white/10">
                  <tr>
                    <th className="py-2 px-2 text-center">{pick("P", "POS")}</th>
                    <th className="py-2 px-2 text-left">{pick("PİLOT", "DRIVER")}</th>
                    <th className="py-2 px-2 text-right">{pick("FARK", "GAP")}</th>
                    <th className="py-2 px-2 text-right">{pick("ARA", "INT")}</th>
                    <th className="py-2 px-2 text-center">{pick("LASTİK", "TYRE")}</th>
                    <th className="py-2 px-2 text-right">{pick("SON TUR", "LAST")}</th>
                    <th className="py-2 px-2 text-center">S1</th>
                    <th className="py-2 px-2 text-center">S2</th>
                    <th className="py-2 px-2 text-center">S3</th>
                    <th className="py-2 px-2 text-right">{pick("HIZ", "TRAP")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.05] font-mono f1-tabular">
                  {snapshot.timing_tower.map((row) => (
                    <tr key={row.driver_number} className="hover:bg-white/[0.04]">
                      <td className="py-2 px-2 text-center font-bold text-slate-200">
                        {row.position}
                      </td>
                      <td className="py-2 px-2 font-sans">
                        <div className="flex items-center gap-2">
                          <span
                            className="w-1 h-7 rounded-full shrink-0"
                            style={{ backgroundColor: row.team_color }}
                          />
                          {row.headshot_url && (
                            <img
                              src={row.headshot_url}
                              alt={row.driver}
                              className="w-7 h-7 rounded-full object-cover bg-slate-900 border border-white/15 shrink-0"
                            />
                          )}
                          <div className="leading-tight">
                            <div className="font-bold text-white text-xs">{row.driver}</div>
                            <div className="text-[10px] text-slate-400 truncate max-w-[115px]">
                              {row.team}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="py-2 px-2 text-right text-slate-300">
                        {row.position === 1
                          ? pick("LİDER", "LEADER")
                          : row.gap_to_leader != null
                          ? formatGap(row.gap_to_leader)
                          : "--"}
                      </td>
                      <td className="py-2 px-2 text-right text-sky-300">
                        {row.interval != null ? formatGap(row.interval) : "--"}
                      </td>
                      <td className="py-2 px-2 text-center">
                        <span
                          className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-[10px] font-bold border"
                          style={{
                            borderColor: compoundColor(row.compound),
                            color: compoundColor(row.compound),
                          }}
                        >
                          {compoundLetter(row.compound)}
                          <span className="text-slate-300">{row.tyre_age}</span>
                        </span>
                      </td>
                      <td className="py-2 px-2 text-right font-semibold text-white">
                        {formatLapTime(row.last_lap_sec)}
                      </td>
                      {[
                        { val: row.sector_1, segs: row.segments_sector_1 },
                        { val: row.sector_2, segs: row.segments_sector_2 },
                        { val: row.sector_3, segs: row.segments_sector_3 },
                      ].map((sec, sIdx) => (
                        <td key={sIdx} className="py-2 px-2 text-center">
                          <div className="text-[10px] text-slate-300">
                            {formatSectorTime(sec.val)}
                          </div>
                          <div className="flex items-center justify-center gap-0.5 mt-0.5">
                            {sec.segs.slice(0, 7).map((code, i) => (
                              <span
                                key={i}
                                className="w-1.5 h-1.5 rounded-[1px]"
                                style={{ backgroundColor: miniSectorColor(code) }}
                              />
                            ))}
                          </div>
                        </td>
                      ))}
                      <td className="py-2 px-2 text-right text-emerald-300 font-bold">
                        {row.speed_trap_kmh ? `${row.speed_trap_kmh}` : "--"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Right Rail: Weather, Team Radio & Race Control */}
          <div className="xl:col-span-4 space-y-4">
            {/* Weather */}
            <div className="f1-glass-panel rounded-xl p-4">
              <div className="text-xs font-bold tracking-wider uppercase text-slate-300 mb-3 flex items-center gap-2">
                <Wind className="w-4 h-4 text-sky-400" /> {pick("Pist Koşulları", "Track Conditions")}
              </div>
              <div className="grid grid-cols-3 gap-2 font-mono f1-tabular text-center">
                <div className="bg-[#0B0E14] rounded-lg p-2 border border-white/10">
                  <div className="text-[9px] text-slate-400">{pick("HAVA", "AIR")}</div>
                  <div className="text-sm font-bold">
                    {snapshot.weather?.air_temperature != null
                      ? `${snapshot.weather.air_temperature.toFixed(1)}°C`
                      : "--"}
                  </div>
                </div>
                <div className="bg-[#0B0E14] rounded-lg p-2 border border-white/10">
                  <div className="text-[9px] text-slate-400">{pick("PİST", "TRACK")}</div>
                  <div className="text-sm font-bold text-amber-300">
                    {snapshot.weather?.track_temperature != null
                      ? `${snapshot.weather.track_temperature.toFixed(1)}°C`
                      : "--"}
                  </div>
                </div>
                <div className="bg-[#0B0E14] rounded-lg p-2 border border-white/10">
                  <div className="text-[9px] text-slate-400">{pick("RÜZGAR", "WIND")}</div>
                  <div className="text-sm font-bold text-sky-300">
                    {snapshot.weather?.wind_speed != null
                      ? `${snapshot.weather.wind_speed.toFixed(1)} m/s`
                      : "--"}
                  </div>
                </div>
              </div>
            </div>

            {/* Playable Team Radio */}
            <div className="f1-glass-panel rounded-xl p-4 space-y-2.5">
              <div className="text-xs font-bold tracking-wider uppercase text-slate-300 flex items-center gap-2">
                <Volume2 className="w-4 h-4 text-[#E10600]" /> {pick("Canlı Takım Radyosu", "Live Team Radio")}
              </div>
              <div className="space-y-2 max-h-64 overflow-y-auto pr-1">
                {snapshot.team_radio.length === 0 ? (
                  <p className="text-xs text-slate-500">
                    {pick(
                      "Bu seansta takım radyosu kaydı yok.",
                      "No team radio recordings for this session."
                    )}
                  </p>
                ) : (
                  snapshot.team_radio.map((clip, i) => (
                    <div
                      key={i}
                      className="bg-[#0B0E14] rounded-lg p-2.5 border border-white/10 space-y-1.5"
                    >
                      <div className="flex items-center justify-between text-[11px]">
                        <span className="font-bold flex items-center gap-1.5">
                          <span
                            className="w-2 h-2 rounded-full"
                            style={{ backgroundColor: clip.team_color }}
                          />
                          {clip.driver}
                        </span>
                        <span className="font-mono text-[10px] text-slate-500">
                          {clip.date ? new Date(clip.date).toLocaleTimeString() : ""}
                        </span>
                      </div>
                      <audio controls preload="none" src={clip.recording_url} className="w-full h-8" />
                    </div>
                  ))
                )}
              </div>
            </div>

            {/* Race Control */}
            <div className="f1-glass-panel rounded-xl p-4 space-y-2.5">
              <div className="text-xs font-bold tracking-wider uppercase text-slate-300 flex items-center gap-2">
                <Flag className="w-4 h-4 text-amber-400" /> {pick("Yarış Kontrol Akışı", "Race Control Feed")}
              </div>
              <div className="space-y-1.5 max-h-56 overflow-y-auto pr-1">
                {snapshot.race_control.map((ev, idx) => (
                  <div
                    key={idx}
                    className="bg-[#0B0E14] rounded-lg p-2 border border-white/[0.07] text-[11px] space-y-0.5"
                  >
                    <div className="flex items-center justify-between text-[10px] font-mono">
                      <span className="text-amber-300 font-bold">
                        {ev.flag || ev.category || pick("BİLGİ", "INFO")}
                      </span>
                      <span className="text-slate-500">
                        {ev.lap != null ? `${pick("TUR", "LAP")} ${ev.lap}` : ""}
                      </span>
                    </div>
                    <div className="text-slate-300 leading-snug">{ev.message}</div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
