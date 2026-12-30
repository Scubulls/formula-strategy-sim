"use client";

import {
  BookOpen,
  Bot,
  ChevronDown,
  DollarSign,
  Flag,
  FlaskConical,
  Globe2,
  Loader2,
  Radio,
  Settings,
  ShieldCheck,
  Swords,
  X,
} from "lucide-react";
import { memo, useEffect, useMemo, useState } from "react";
import { f1Api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { importRace, openImportedRace } from "@/lib/raceImport";
import { useRaceStore, type AppTab } from "@/store/useRaceStore";
import type { CatalogCalendarRace, OllamaHealth, SessionMeta } from "@/types/api";

interface TopBroadcastBarProps {
  races: SessionMeta[];
  aiHealth: OllamaHealth | null;
}

const NAV_ITEMS: Array<{ id: AppTab; tr: string; en: string; icon: React.ReactNode }> = [
  { id: "tracker", tr: "YARIŞ MERKEZİ", en: "RACE CENTER", icon: <Radio className="w-3.5 h-3.5" /> },
  { id: "story", tr: "HİKÂYE", en: "STORY", icon: <BookOpen className="w-3.5 h-3.5" /> },
  { id: "battle", tr: "KAPIŞMA", en: "BATTLE", icon: <Swords className="w-3.5 h-3.5" /> },
  { id: "strategy", tr: "STRATEJİ", en: "STRATEGY", icon: <FlaskConical className="w-3.5 h-3.5" /> },
  { id: "seasons", tr: "SEZONLAR", en: "SEASONS", icon: <Globe2 className="w-3.5 h-3.5" /> },
  { id: "destructors", tr: "MALİYET", en: "COST LEDGER", icon: <DollarSign className="w-3.5 h-3.5" /> },
  { id: "validation", tr: "DOĞRULAMA", en: "VALIDATION", icon: <ShieldCheck className="w-3.5 h-3.5" /> },
];

const YEARS = [2026, 2025, 2024, 2023, 2022];

export const TopBroadcastBar = memo(function TopBroadcastBar({ races, aiHealth }: TopBroadcastBarProps) {
  const {
    raceId,
    setRaceId,
    activeTab,
    setActiveTab,
    aiDrawerOpen,
    setAiDrawerOpen,
    setSettingsOpen,
    importState,
    setImportState,
  } = useRaceStore();
  const { locale, setLocale, isEn, pick } = useI18n();

  const currentRace = races.find((r) => r.race_id === raceId);
  const [selectedYear, setSelectedYear] = useState<number>(currentRace?.year ?? 2022);
  const [calendarRaces, setCalendarRaces] = useState<CatalogCalendarRace[]>([]);
  const [elapsedSec, setElapsedSec] = useState(0);
  const importing = importState?.phase === "running";
  const importStartedAt = importState?.phase === "running" ? importState.startedAt : null;

  useEffect(() => {
    if (importStartedAt == null) return;
    const tick = () => setElapsedSec(Math.floor((Date.now() - importStartedAt) / 1000));
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, [importStartedAt]);

  useEffect(() => {
    if (currentRace && currentRace.year !== selectedYear) {
      setSelectedYear(currentRace.year);
    }
  }, [currentRace?.year]);

  useEffect(() => {
    let active = true;
    f1Api
      .getCatalogCalendar(selectedYear)
      .then((res) => {
        if (active) setCalendarRaces(res.races);
      })
      .catch(() => {
        if (active) setCalendarRaces([]);
      });
    return () => {
      active = false;
    };
  }, [selectedYear, races.length]);

  const racesForYear = useMemo(
    () => races.filter((r) => r.year === selectedYear),
    [races, selectedYear]
  );

  const importableRaces = useMemo(() => {
    const localIds = new Set(races.map((r) => r.race_id));
    return calendarRaces.filter(
      (c) => !localIds.has(c.race_id) && c.openf1_session_key != null
    );
  }, [calendarRaces, races]);

  const handleYearChange = (nextYear: number) => {
    setSelectedYear(nextYear);
    const localMatch = races.find((r) => r.year === nextYear);
    if (localMatch) {
      setRaceId(localMatch.race_id);
    }
  };

  const handleRaceSelect = (value: string) => {
    if (value.startsWith("import:")) {
      const sk = parseInt(value.replace("import:", ""), 10);
      if (!Number.isFinite(sk)) return;
      const race = importableRaces.find((c) => c.openf1_session_key === sk);
      void importRace({
        sessionKey: sk,
        label: race ? `${race.year} ${race.country}` : `OpenF1 ${sk}`,
        telemetryMinutes: 6,
        autoOpen: true,
      });
      return;
    }
    if (value) setRaceId(value);
  };

  const raceInYear = racesForYear.some((r) => r.race_id === raceId);

  const aiConnected = Boolean(aiHealth?.available && aiHealth.model_installed);

  return (
    <header className="bg-[#E10600] text-white select-none shadow-lg shadow-black/40 border-b border-red-900/60 shrink-0 z-30">
      <div className="min-h-14 flex flex-wrap xl:flex-nowrap items-center justify-between px-3 sm:px-4 py-1.5 gap-x-2 gap-y-1.5">
      {/* Brand + 2 Cascading Dropdowns (Year -> Race) */}
      <div className="flex items-center gap-2 min-w-0 flex-1 xl:flex-none">
        <div className="hidden sm:flex items-center gap-1.5 shrink-0">
          <div className="w-8 h-7 rounded-sm bg-white text-[#E10600] font-bold italic flex items-center justify-center tracking-tighter text-xs shadow">
            <Flag className="w-3.5 h-3.5 mr-0.5" />
            F1
          </div>
          <div className="leading-none hidden 2xl:block">
            <div className="text-[10px] font-bold tracking-[0.16em] text-white/95">
              STRATEGY SIM
            </div>
            <div className="text-[8px] tracking-[0.14em] text-white/75 uppercase">
              {pick("YARIŞ DUVARI", "RACE WALL")}
            </div>
          </div>
        </div>

        <div className="h-6 w-px bg-white/25 hidden sm:block" />

        {/* Dropdown 1: Season Year */}
        <div className="relative flex items-center shrink-0">
          <select
            value={selectedYear}
            onChange={(e) => handleYearChange(parseInt(e.target.value, 10))}
            aria-label={pick("Sezon Yılı", "Season Year")}
            className="appearance-none bg-black/25 hover:bg-black/35 border border-white/25 rounded px-2.5 pr-6 py-1.5 text-[11px] font-mono font-bold cursor-pointer focus:outline-none focus:ring-2 focus:ring-white/50"
          >
            {YEARS.map((y) => (
              <option key={y} value={y} className="bg-[#131722] text-white">
                {y}
              </option>
            ))}
          </select>
          <ChevronDown className="w-3 h-3 pointer-events-none absolute right-1.5 text-white/80" />
        </div>

        {/* Dropdown 2: Race within Selected Year */}
        <div className="relative flex items-center min-w-0">
          <select
            value={raceInYear ? raceId : ""}
            onChange={(e) => handleRaceSelect(e.target.value)}
            disabled={importing}
            aria-label={pick("Yarış Seç", "Select Race")}
            className="appearance-none bg-black/25 hover:bg-black/35 border border-white/25 rounded px-2.5 pr-7 py-1.5 text-[11px] font-bold tracking-wide uppercase cursor-pointer focus:outline-none focus:ring-2 focus:ring-white/50 w-full max-w-[220px] truncate"
          >
            {!raceInYear && (
              <option value="" disabled className="bg-[#131722] text-slate-300">
                {pick("Yarış seç…", "Select race…")}
              </option>
            )}
            {racesForYear.length > 0 && (
              <optgroup label={pick("Hazır Pistler", "Ready Circuits")} className="bg-[#131722] text-emerald-300">
                {racesForYear.map((r) => (
                  <option key={r.race_id} value={r.race_id} className="bg-[#131722] text-white">
                    ● {r.gp} — {r.circuit_name}
                  </option>
                ))}
              </optgroup>
            )}
            {importableRaces.length > 0 && (
              <optgroup label={pick("OpenF1'den İndir", "Import from OpenF1")} className="bg-[#131722] text-amber-300">
                {importableRaces.map((c) => (
                  <option
                    key={c.openf1_session_key}
                    value={`import:${c.openf1_session_key}`}
                    className="bg-[#131722] text-slate-300"
                  >
                    ↓ {c.country} ({c.circuit_name})
                  </option>
                ))}
              </optgroup>
            )}
          </select>
          {importing ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin absolute right-2 text-white" />
          ) : (
            <ChevronDown className="w-3.5 h-3.5 pointer-events-none absolute right-2 text-white/80" />
          )}
        </div>
      </div>

      {/* Simplified Primary Navigation */}
      <nav
        aria-label={pick("Ana bölümler", "Main sections")}
        className="order-last xl:order-none w-full xl:w-auto grid grid-cols-4 sm:flex sm:justify-between xl:justify-center items-center gap-1"
      >
        {NAV_ITEMS.map((item) => {
          const active = activeTab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setActiveTab(item.id)}
              aria-current={active ? "page" : undefined}
              className={`flex items-center justify-center gap-1 px-1 sm:px-2 py-1.5 text-[10px] sm:text-[11px] font-bold sm:tracking-wide rounded transition-all whitespace-nowrap ${
                active
                  ? "bg-white text-[#E10600] shadow"
                  : "text-white/90 hover:bg-black/20"
              }`}
            >
              <span className="hidden sm:inline xl:hidden 2xl:inline" aria-hidden="true">
                {item.icon}
              </span>
              <span>{isEn ? item.en : item.tr}</span>
            </button>
          );
        })}
      </nav>

      {/* Right Actions: Language + Settings + AI Engineer */}
      <div className="flex items-center gap-1.5 shrink-0">
        <div
          className="flex items-center bg-black/25 border border-white/25 rounded p-0.5 text-[10px] font-bold"
          title={pick("Dil Seçimi (Türkçe / English)", "Language (Turkish / English)")}
        >
          <button
            type="button"
            onClick={() => setLocale("tr")}
            aria-label="Türkçe"
            aria-pressed={locale === "tr"}
            className={`px-1.5 py-0.5 rounded transition-colors ${
              locale === "tr" ? "bg-white text-[#E10600]" : "text-white/80 hover:text-white"
            }`}
          >
            TR
          </button>
          <button
            type="button"
            onClick={() => setLocale("en")}
            aria-label="English"
            aria-pressed={locale === "en"}
            className={`px-1.5 py-0.5 rounded transition-colors ${
              locale === "en" ? "bg-white text-[#E10600]" : "text-white/80 hover:text-white"
            }`}
          >
            EN
          </button>
        </div>

        <button
          type="button"
          onClick={() => setSettingsOpen(true)}
          className="flex items-center gap-1 px-2.5 py-1.5 rounded border border-white/25 bg-black/20 hover:bg-black/35 text-white text-[10.5px] font-bold"
          title={pick("Lokal AI & Sistem Ayarları", "Local AI & System Settings")}
          aria-label={pick("Ayarlar", "Settings")}
        >
          <Settings className="w-3.5 h-3.5" />
          <span className="hidden sm:inline xl:hidden 2xl:inline">{pick("AYARLAR", "SETTINGS")}</span>
        </button>

        <button
          type="button"
          onClick={() => setAiDrawerOpen(!aiDrawerOpen)}
          aria-label={pick("AI yarış mühendisi", "AI race engineer")}
          aria-expanded={aiDrawerOpen}
          className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded border text-[10.5px] font-bold tracking-wider transition-all ${
            aiDrawerOpen
              ? "bg-white text-[#0B0E14] border-white shadow"
              : "bg-black/25 hover:bg-black/40 text-white border-white/30"
          }`}
        >
          <Bot className="w-4 h-4" />
          <span className="hidden sm:inline">AI</span>
          <span
            className={`w-2 h-2 rounded-full ${
              aiConnected
                ? "bg-emerald-400 shadow-[0_0_8px_#34d399]"
                : "bg-amber-300"
            }`}
            title={
              aiConnected
                ? pick(`Bağlı: ${aiHealth?.model}`, `Connected: ${aiHealth?.model}`)
                : pick(
                    "Çevrimdışı mod (Ayarlardan lokal model bağlayabilirsin)",
                    "Offline mode (connect a local model in Settings)"
                  )
            }
          />
        </button>
      </div>
      </div>

      {importState && (
        <div
          role={importState.phase === "failed" ? "alert" : "status"}
          className="flex items-center gap-2 px-3 sm:px-4 py-1.5 bg-[#0F131C] border-t border-white/10 text-xs text-slate-100"
        >
          {importState.phase === "running" && (
            <>
              <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" aria-hidden="true" />
              <span className="min-w-0 truncate">
                {pick(`${importState.label} OpenF1'den indiriliyor`, `Downloading ${importState.label} from OpenF1`)}
              </span>
              <span className="font-mono f1-tabular text-slate-400 shrink-0" aria-hidden="true">
                {elapsedSec} {pick("sn", "s")}
              </span>
            </>
          )}
          {importState.phase === "ready" && (
            <>
              <span className="min-w-0 truncate">
                {pick(`${importState.label} hazır.`, `${importState.label} is ready.`)}
              </span>
              <button
                type="button"
                onClick={() => openImportedRace(importState.raceId)}
                className="px-2 py-0.5 rounded bg-white text-[#0B0E14] font-bold shrink-0"
              >
                {pick("Aç", "Open")}
              </button>
            </>
          )}
          {importState.phase === "failed" && (
            <span className="min-w-0 break-words">
              <strong className="text-red-300">
                {pick(`${importState.label} indirilemedi.`, `Could not download ${importState.label}.`)}
              </strong>{" "}
              {importState.reason}
            </span>
          )}
          {importState.phase !== "running" && (
            <button
              type="button"
              onClick={() => setImportState(null)}
              aria-label={pick("Bildirimi kapat", "Dismiss message")}
              className="ml-auto p-1 rounded hover:bg-white/10 shrink-0"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      )}
    </header>
  );
});
