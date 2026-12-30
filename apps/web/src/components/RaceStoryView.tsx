"use client";

import { AlertTriangle, BookOpen, Loader2, RotateCcw } from "lucide-react";
import { memo, useCallback, useEffect, useMemo, useState } from "react";
import { LapAxisArea } from "@/components/charts/LapAxisArea";
import { LapLinesChart, type LineMode } from "@/components/charts/LapLinesChart";
import { TyreStripChart } from "@/components/charts/TyreStripChart";
import { ApiError, compoundColor, compoundLetter, f1Api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import {
  buildSeries,
  eventText,
  highlightColor,
  MAX_HIGHLIGHTS,
  selectEvents,
  statusLabel,
  statusSpans,
  storySummary,
  type HighlightSlots,
} from "@/lib/raceStory";
import type { RaceStory, StoryCar } from "@/types/api";

export interface RaceStoryViewProps {
  raceId: string;
  currentLap: number;
  onSeekLap: (lap: number) => void;
}

type LoadError = "old-api" | "missing" | "failed";
type EventFilter = "key" | "stops" | "all";

export const RaceStoryView = memo(function RaceStoryView({ raceId, currentLap, onSeekLap }: RaceStoryViewProps) {
  const { pick, isEn, lapTag } = useI18n();
  const [loaded, setLoaded] = useState<{ raceId: string; story: RaceStory } | null>(null);
  const [error, setError] = useState<{ raceId: string; kind: LoadError; text: string } | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    setError(null);
    f1Api
      .getRaceStory(raceId)
      .then((story) => active && setLoaded({ raceId, story }))
      .catch((err) => {
        if (!active) return;
        // FastAPI answers an unknown route with exactly "Not Found"; a missing race names the race.
        const kind: LoadError =
          err instanceof ApiError && err.status === 404
            ? err.detail === "Not Found" ? "old-api" : "missing"
            : "failed";
        setError({ raceId, kind, text: err instanceof Error ? err.message : String(err) });
      });
    return () => {
      active = false;
    };
  }, [raceId, attempt]);

  const story = loaded?.raceId === raceId ? loaded.story : null;
  const failure = error?.raceId === raceId ? error : null;

  if (failure && !story) {
    const [title, body] = {
      "old-api": [
        pick("API'nin güncellenmesi gerekiyor", "The API needs an update"),
        pick(
          "Çalışan API bu sayfayı henüz tanımıyor. Uygulamayı kapatıp START.bat ile yeniden aç.",
          "The running API does not know this page yet. Close the app and start it again with START.bat."
        ),
      ],
      missing: [
        pick("Bu yarışın verisi yok", "This race has no data"),
        pick("Sezonlar sekmesinden yarışı indirebilirsin.", "You can download the race from the Seasons tab."),
      ],
      failed: [
        pick("Yarışın hikâyesi yüklenemedi", "Could not load the race story"),
        pick("Bağlantı kopmuş olabilir. Tekrar dene.", "The connection may have dropped. Try again."),
      ],
    }[failure.kind];
    return (
      <Centered>
        <AlertTriangle className="w-6 h-6 text-amber-300 mx-auto" />
        <h2 className="text-base font-bold text-white">{title}</h2>
        <p className="text-sm text-slate-300">{body}</p>
        {failure.kind === "failed" && (
          <p className="text-[11px] font-mono text-slate-400 break-words">{failure.text}</p>
        )}
        <button
          type="button"
          onClick={() => setAttempt((n) => n + 1)}
          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#E10600] hover:bg-red-600 text-white text-xs font-bold"
        >
          <RotateCcw className="w-3.5 h-3.5" /> {pick("Tekrar dene", "Try again")}
        </button>
      </Centered>
    );
  }

  if (!story) {
    return (
      <Centered>
        <Loader2 className="w-6 h-6 animate-spin text-slate-300 mx-auto" />
        <p className="text-sm text-slate-300" role="status">
          {pick("Yarışın hikâyesi hazırlanıyor…", "Preparing the race story…")}
        </p>
      </Centered>
    );
  }

  if (story.laps.length === 0 || story.drivers.length === 0) {
    return (
      <Centered>
        <h2 className="text-base font-bold text-white">{pick("Tur verisi yok", "No lap data")}</h2>
        <p className="text-sm text-slate-300">
          {pick(
            "Bu yarış için tur tur sıralama kaydı bulunamadı, bu yüzden hikâye çizilemiyor.",
            "No lap-by-lap order was recorded for this race, so the story cannot be drawn."
          )}
        </p>
      </Centered>
    );
  }

  return (
    <StoryBody key={raceId} story={story} currentLap={currentLap} onSeekLap={onSeekLap} pick={pick} isEn={isEn} lapTag={lapTag} />
  );
});

function Centered({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex-1 flex items-center justify-center p-6">
      <div className="f1-glass-panel rounded-xl p-6 max-w-md w-full text-center space-y-3">{children}</div>
    </div>
  );
}

function StoryBody({
  story,
  currentLap,
  onSeekLap,
  pick,
  isEn,
  lapTag,
}: {
  story: RaceStory;
  currentLap: number;
  onSeekLap: (lap: number) => void;
  pick: (tr: string, en: string) => string;
  isEn: boolean;
  lapTag: (lap: number | string) => string;
}) {
  const series = useMemo(() => buildSeries(story), [story]);
  const carAt = useMemo(() => {
    const byDriver = new Map(series.map((s) => [s.driver, s.byLap]));
    return (driver: string, lap: number) => byDriver.get(driver)?.get(lap);
  }, [series]);
  const spans = useMemo(() => statusSpans(story), [story]);
  const summary = useMemo(() => storySummary(story, isEn), [story, isEn]);
  const [slots, setSlots] = useState<HighlightSlots>(() =>
    Array.from({ length: MAX_HIGHLIGHTS }, (_, i) => series[i]?.driver ?? null)
  );
  const [mode, setMode] = useState<LineMode>("position");
  const [showTable, setShowTable] = useState(false);
  const [filter, setFilter] = useState<EventFilter>("key");
  const [hoverLap, setHoverLap] = useState<number | null>(null);

  const toggle = useCallback((driver: string) => {
    setSlots((prev) => {
      if (prev.includes(driver)) return prev.map((d) => (d === driver ? null : d));
      const free = prev.indexOf(null);
      return free < 0 ? prev : prev.map((d, i) => (i === free ? driver : d));
    });
  }, []);

  const picked = slots.filter((d): d is string => d != null);
  const full = picked.length >= MAX_HIGHLIGHTS;
  const lapRow = hoverLap != null ? story.laps.find((l) => l.lap === hoverLap) : undefined;
  const compounds = [...new Set(series.flatMap((s) => s.stints.map((st) => st.compound)))].filter(
    (c): c is string => !!c
  );

  const carText = (car: StoryCar | undefined) => {
    if (!car) return "–";
    const gap =
      car.position === 1
        ? pick("lider", "leader")
        : car.laps_down > 0
          ? pick(`${car.laps_down} tur geride`, `${car.laps_down} lap${car.laps_down > 1 ? "s" : ""} down`)
          : car.gap_to_leader_sec != null
            ? `+${car.gap_to_leader_sec.toFixed(1)} ${pick("sn", "s")}`
            : "–";
    return `P${car.position} · ${gap}`;
  };

  const shownCars = lapRow
    ? picked.length
      ? picked.map((d) => ({ driver: d, car: carAt(d, lapRow.lap) }))
      : lapRow.cars.filter((c) => carAt(c.driver, lapRow.lap)).sort((a, b) => a.position - b.position).slice(0, 3).map((c) => ({ driver: c.driver, car: c }))
    : [];

  const events = selectEvents(story, filter, picked);

  const chip = (on: boolean) =>
    `px-2.5 py-1.5 rounded-md text-xs font-semibold transition-colors ${
      on ? "bg-white text-[#0B0E14]" : "text-slate-300 hover:bg-white/10"
    }`;

  return (
    <div className="flex-1 min-w-0 overflow-y-auto p-4 sm:p-5 space-y-4">
      <header className="f1-glass-panel rounded-xl p-4 flex items-start gap-3">
        <BookOpen className="w-5 h-5 text-[#E10600] mt-0.5 shrink-0" />
        <div className="space-y-1">
          <h2 className="text-base font-bold text-white">{pick("Yarışın Hikâyesi", "Race Story")}</h2>
          <p className="text-sm text-slate-200 leading-relaxed max-w-4xl">
            {summary.length
              ? summary.join(" ")
              : pick("Bu yarışın resmî sonucu kayıtlı değil.", "The official result is not on record for this race.")}
          </p>
        </div>
      </header>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="flex items-center gap-1 bg-[#0B0E14] p-1 rounded-lg border border-white/10" role="group" aria-label={pick("Grafik", "Chart")}>
          <button type="button" aria-pressed={mode === "position"} onClick={() => setMode("position")} className={chip(mode === "position")}>
            {pick("Sıralama", "Position")}
          </button>
          <button type="button" aria-pressed={mode === "gap"} onClick={() => setMode("gap")} className={chip(mode === "gap")}>
            {pick("Lidere fark", "Gap to leader")}
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-1" role="group" aria-label={pick("Öne çıkan pilotlar", "Highlighted drivers")}>
          {series.map((s) => {
            const color = highlightColor(slots, s.driver);
            return (
              <button
                key={s.driver}
                type="button"
                aria-pressed={color != null}
                disabled={!color && full}
                onClick={() => toggle(s.driver)}
                title={
                  !color && full
                    ? pick(`En fazla ${MAX_HIGHLIGHTS} pilot. Önce birini bırak.`, `Up to ${MAX_HIGHLIGHTS} drivers. Remove one first.`)
                    : s.team
                }
                className={`h-7 px-2 rounded-md text-xs font-semibold border flex items-center gap-1.5 ${
                  color
                    ? "bg-white/10 border-white/40 text-white"
                    : "border-white/10 text-slate-300 enabled:hover:border-white/40 disabled:text-slate-400 disabled:cursor-not-allowed"
                }`}
              >
                {color && <span className="w-3 h-[3px] rounded-full" style={{ backgroundColor: color }} />}
                {s.driver}
              </button>
            );
          })}
          {picked.length > 0 && (
            <button type="button" onClick={() => setSlots(slots.map(() => null))} className="h-7 px-2 text-xs text-slate-300 underline underline-offset-2 hover:text-white">
              {pick("Seçimi temizle", "Clear")}
            </button>
          )}
        </div>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_320px] gap-4 items-start">
        <section className="f1-glass-panel rounded-xl p-4 min-w-0">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
            <h3 className="text-sm font-bold text-white">
              {mode === "position"
                ? pick("Tur tur sıralama", "Position lap by lap")
                : pick("Lidere fark (saniye, yukarısı önde)", "Gap to leader (seconds, higher is ahead)")}
            </h3>
            <button type="button" aria-expanded={showTable} onClick={() => setShowTable(!showTable)} className="text-xs text-slate-300 underline underline-offset-2 hover:text-white">
              {showTable ? pick("Tabloyu gizle", "Hide table") : pick("Tablo olarak göster", "Show as table")}
            </button>
          </div>
          <p className="text-xs text-slate-400 mb-2">
            {pick(
              "Bir tura tıkla, Yarış Merkezi o turdan açılsın. Halka: pit stop. Çarpı: yarış dışı. Kırmızı çizgi: oynatmanın şu anki turu.",
              "Click a lap to open the Race Center there. Ring: pit stop. Cross: retired. Red line: current replay lap."
            )}
          </p>
          <LapAxisArea
            totalLaps={story.total_laps}
            currentLap={currentLap}
            hoverLap={hoverLap}
            onHoverLap={setHoverLap}
            onSeekLap={onSeekLap}
            label={pick("Tur seçici: ok tuşlarıyla gez, Enter ile oynatmayı o tura al", "Lap picker: arrow keys to move, Enter to seek the replay")}
            valueText={
              lapRow
                ? `${pick("Tur", "Lap")} ${lapRow.lap}, ${statusLabel(lapRow.track_status, isEn)}. ${shownCars.map((c) => `${c.driver} ${carText(c.car)}`).join("; ")}`
                : `${pick("Tur", "Lap")} ${currentLap}`
            }
            tooltip={
              lapRow && (
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <strong className="text-white">{pick(`Tur ${lapRow.lap}`, `Lap ${lapRow.lap}`)}</strong>
                    {lapRow.track_status !== "green" && <span className="text-amber-200">{statusLabel(lapRow.track_status, isEn)}</span>}
                  </div>
                  {shownCars.map(({ driver, car }) => (
                    <div key={driver} className="flex items-center gap-2">
                      <span className="w-3 h-[3px] rounded-full shrink-0" style={{ backgroundColor: highlightColor(slots, driver) ?? "#94A3B8" }} />
                      <span className="w-8">{driver}</span>
                      <strong className="text-white f1-tabular">{carText(car)}</strong>
                      {car?.compound && (
                        <span className="ml-auto flex items-center gap-1">
                          {car.pitted && <span className="text-slate-300">{pick("pit", "pit")}</span>}
                          <span className="w-2 h-2 rounded-full" style={{ backgroundColor: compoundColor(car.compound) }} />
                          {compoundLetter(car.compound)}
                        </span>
                      )}
                    </div>
                  ))}
                </div>
              )
            }
          >
            {(scale) => (
              <>
                <LapLinesChart scale={scale} series={series} spans={spans} mode={mode} slots={slots} currentLap={currentLap} hoverLap={hoverLap} isEn={isEn} />
                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 pt-3 pb-2">
                  <h3 className="text-sm font-bold text-white">{pick("Lastikler", "Tyres")}</h3>
                  {compounds.map((c) => (
                    <span key={c} className="flex items-center gap-1.5 text-xs text-slate-300">
                      <span className="w-3 h-2.5 rounded-sm" style={{ backgroundColor: compoundColor(c) }} />
                      {compoundLetter(c)} · {c[0] + c.slice(1).toLowerCase()}
                    </span>
                  ))}
                </div>
                <TyreStripChart scale={scale} series={series} spans={spans} slots={slots} currentLap={currentLap} hoverLap={hoverLap} isEn={isEn} />
              </>
            )}
          </LapAxisArea>

          {showTable && (
            <div className="mt-4 max-h-80 overflow-auto border border-white/10 rounded-lg">
              {picked.length === 0 ? (
                <p className="p-3 text-xs text-slate-300">{pick("Tablo için en az bir pilot seç.", "Select at least one driver for the table.")}</p>
              ) : (
                <table className="w-full text-xs f1-tabular">
                  <thead className="sticky top-0 bg-[#131722] text-slate-300">
                    <tr>
                      <th className="p-2 text-left">{pick("Tur", "Lap")}</th>
                      <th className="p-2 text-left">{pick("Pist", "Track")}</th>
                      {picked.map((d) => <th key={d} className="p-2 text-left">{d}</th>)}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/5 text-slate-200">
                    {story.laps.map((l) => (
                      <tr key={l.lap} className={l.lap === currentLap ? "bg-white/10" : undefined}>
                        <td className="p-2">{l.lap}</td>
                        <td className="p-2 text-slate-300">{statusLabel(l.track_status, isEn)}</td>
                        {picked.map((d) => {
                          const car = carAt(d, l.lap);
                          return (
                            <td key={d} className="p-2 whitespace-nowrap">
                              {carText(car)}
                              {car?.compound ? ` · ${compoundLetter(car.compound)}` : ""}
                              {car?.pitted ? ` · ${pick("pit", "pit")}` : ""}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}
        </section>

        <section className="f1-glass-panel rounded-xl p-4 min-w-0">
          <div className="flex items-center justify-between gap-2 mb-2">
            <h3 className="text-sm font-bold text-white">{pick("Neler oldu?", "What happened?")}</h3>
            <div className="flex gap-0.5 bg-[#0B0E14] p-0.5 rounded-lg border border-white/10">
              {([["key", pick("Önemli", "Key")], ["stops", pick("Pitler", "Stops")], ["all", pick("Tümü", "All")]] as const).map(([id, text]) => (
                <button key={id} type="button" aria-pressed={filter === id} onClick={() => setFilter(id)} className={chip(filter === id)}>
                  {text}
                </button>
              ))}
            </div>
          </div>
          {filter === "stops" && picked.length > 0 && (
            <p className="text-xs text-slate-400 mb-2">{pick(`Yalnızca seçili pilotlar: ${picked.join(", ")}`, `Selected drivers only: ${picked.join(", ")}`)}</p>
          )}
          {events.length === 0 ? (
            <p className="text-xs text-slate-300 py-3">{pick("Kayıtlı olay yok.", "No events on record.")}</p>
          ) : (
            <ol className="max-h-[640px] overflow-y-auto -mx-1">
              {events.map((e, i) => (
                <li key={`${e.kind}-${e.lap}-${e.driver}-${i}`}>
                  <button
                    type="button"
                    onClick={() => onSeekLap(e.lap)}
                    onPointerEnter={() => setHoverLap(e.lap)}
                    onPointerLeave={() => setHoverLap(null)}
                    className={`w-full text-left flex gap-3 px-2 py-1.5 rounded-md text-xs leading-snug hover:bg-white/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 ${
                      hoverLap === e.lap ? "bg-white/10" : ""
                    }`}
                  >
                    <span className="w-8 shrink-0 font-semibold text-slate-400 f1-tabular">{lapTag(e.lap)}</span>
                    <span className="text-slate-200">{eventText(e, story, isEn)}</span>
                  </button>
                </li>
              ))}
            </ol>
          )}
        </section>
      </div>
    </div>
  );
}
