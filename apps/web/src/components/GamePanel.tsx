"use client";

import { AlertTriangle, ArrowDown, ArrowUp, Flag, Gamepad2, Loader2, Wrench, X } from "lucide-react";
import { useEffect, useMemo, useReducer, useState } from "react";
import { compoundColor, compoundLetter, f1Api } from "@/lib/api";
import {
  chanceChange,
  CHANCES,
  gameDriver,
  gameSession,
  nextOrderLap,
  orderedMode,
  recordAnswer,
  toldChance,
  visibleRace,
  visibleWarnings,
  type ChanceKey,
  type GameMode,
  type GameLogEntry,
  type GameView,
} from "@/lib/gameMode";
import { useI18n } from "@/lib/i18n";
import type { ContinuationRequest, ContinuationResponse, GameOdds, GameOrder } from "@/types/api";

export interface GamePanelProps {
  continuation: ContinuationResponse;
  /** The request `continuation` answers; the two must change together. */
  request: ContinuationRequest;
  currentLap: number;
  /**
   * Replay time. Without it the panel runs up to a lap behind the map and never shows the result,
   * because the lap number alone does not say when a car has crossed the line.
   */
  timeSec?: number;
  busy: boolean;
  error: string | null;
  onOrder: (o: GameOrder) => void;
  onExit: () => void;
}

const COMPOUNDS = ["SOFT", "MEDIUM", "HARD", "INTERMEDIATE", "WET"] as const;
const FOCUS = "focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400";

export function GamePanel({
  continuation,
  request,
  currentLap,
  timeSec,
  busy,
  error,
  onOrder,
  onExit,
}: GamePanelProps) {
  const { pick, fmtPct, lapTag } = useI18n();
  const [, refresh] = useReducer((n: number) => n + 1, 0);
  const [compound, setCompound] = useState<string | null>(null);

  const driver = gameDriver(continuation, request);
  const session = gameSession(request, driver);
  const view = visibleRace(continuation, driver, currentLap, timeSec);

  useEffect(() => {
    const open = recordAnswer(session, request, continuation);
    refresh();
    if (!open) return;
    f1Api
      .continueSimulation(continuation.race_id, open.request)
      .then((resp) => {
        open.entry.before = resp.game?.odds ?? null;
      })
      .catch(() => {
        open.entry.before = null;
      })
      .finally(refresh);
    // `session` follows from `request`
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [continuation, request]);

  const orders = useMemo(() => request.game?.orders ?? [], [request]);
  const next = nextOrderLap(currentLap, continuation.total_laps);
  const pending = orders.find((o) => o.pit_compound && o.lap > (view.lap ?? continuation.from_lap));
  const tyre = view.state?.compound ?? null;
  const chosen = compound ?? (tyre === "HARD" ? "MEDIUM" : "HARD");
  const odds = continuation.game?.odds ?? null;
  const last = session.entries.at(-1);
  const flag = continuation.lap_frames.find((f) => f.lap === currentLap)?.flag ?? "GREEN";
  const warnings = visibleWarnings(
    continuation.game?.warnings,
    view,
    next != null && next < continuation.total_laps
  );
  const done = view.status !== "running";
  const canOrder = !busy && !done && next != null;

  const notes = warnings.map((w) => (
    <p key={w.code} role="status" className="flex items-start gap-2 text-xs text-amber-100">
      <AlertTriangle className="w-3.5 h-3.5 mt-px shrink-0 text-amber-300" />
      {warningText(w.code, pick)}
    </p>
  ));

  const modes: Array<{ key: GameMode; title: string; options: Array<{ id: string; label: string; hint: string }> }> = [
    {
      key: "pace",
      title: pick("Tempo", "Pace"),
      options: [
        { id: "push", label: pick("Bastır", "Push"), hint: pick("hızlı, lastik yer", "faster, wears tyres") },
        { id: "normal", label: "Normal", hint: pick("dengeli", "balanced") },
        { id: "save", label: pick("Koru", "Save"), hint: pick("yavaş, lastik korur", "slower, saves tyres") },
      ],
    },
    {
      key: "battery",
      title: pick("Pil", "Battery"),
      options: [
        { id: "deploy", label: pick("Boşalt", "Deploy"), hint: pick("hızlı, pili harcar", "faster, drains it") },
        { id: "normal", label: "Normal", hint: pick("dengeli", "balanced") },
        { id: "harvest", label: pick("Doldur", "Harvest"), hint: pick("yavaş, pili doldurur", "slower, charges it") },
      ],
    },
    {
      key: "fuel",
      title: pick("Yakıt", "Fuel"),
      options: [
        { id: "rich", label: pick("Harca", "Spend"), hint: pick("biraz hızlı", "a little faster") },
        { id: "normal", label: "Normal", hint: pick("dengeli", "balanced") },
        { id: "lean", label: pick("Tasarruf", "Save fuel"), hint: pick("biraz yavaş", "a little slower") },
      ],
    },
  ];
  const chanceName: Record<ChanceKey, string> = {
    win_prob: pick("Kazanma", "Win"),
    podium_prob: pick("Podyum", "Podium"),
    points_prob: pick("Puan", "Points"),
  };
  const pct = (v: number | null | undefined) => (v == null ? "–" : fmtPct(v * 100, 0));

  return (
    <section
      aria-label={pick(`Oyun modu: ${driver} yarış mühendisi`, `Game mode: race engineer for ${driver}`)}
      className="f1-glass-panel rounded-xl w-full lg:max-w-[320px] lg:max-h-full lg:overflow-y-auto text-slate-200"
    >
      <header className="flex items-center justify-between gap-2 px-3 py-2 border-b border-white/10">
        <h2 className="flex items-center gap-2 text-sm font-bold text-white">
          <Gamepad2 className="w-4 h-4 text-[#E10600]" />
          {pick(`${driver} sende`, `You run ${driver}`)}
        </h2>
        <button type="button" onClick={onExit} className={`flex items-center gap-1 rounded-md px-2 py-1 text-xs text-slate-300 hover:bg-white/10 hover:text-white ${FOCUS}`}>
          <X className="w-3.5 h-3.5" /> {pick("Oyundan çık", "Leave game")}
        </button>
      </header>

      <div className="p-3 space-y-3">
        {done ? (
          <>
            <ResultCard view={view} start={session.start} driver={driver} />
            {notes}
          </>
        ) : (
          <>
            <CarStatus view={view} flag={flag} />
            {notes}

            {modes.map((m, i) => {
              const active = orderedMode(orders, m.key, currentLap + 1);
              return (
                <fieldset key={m.key} disabled={!canOrder} className="space-y-1.5">
                  <legend className="flex w-full items-center justify-between text-xs">
                    <strong className="text-white">{m.title}</strong>
                    {i === 0 && (
                      <span className="text-slate-400">
                        {next == null ? pick("son tur", "last lap") : pick(`emirler ${lapTag(next)} itibarıyla`, `orders count from ${lapTag(next)}`)}
                      </span>
                    )}
                  </legend>
                  <div className="grid grid-cols-3 gap-1.5">
                    {m.options.map((o) => (
                      <button
                        key={o.id}
                        type="button"
                        aria-pressed={active === o.id}
                        onClick={() =>
                          active !== o.id &&
                          next != null &&
                          onOrder({ lap: next, pace: null, pit_compound: null, [m.key]: o.id })
                        }
                        className={`rounded-lg border px-1 py-1.5 text-center transition-colors disabled:cursor-not-allowed ${FOCUS} ${
                          active === o.id
                            ? "bg-white border-white text-[#0B0E14]"
                            : "border-white/15 text-white enabled:hover:bg-white/10 disabled:text-slate-400"
                        }`}
                      >
                        <span className="block text-sm font-bold">{o.label}</span>
                        <span className={`block text-[11px] leading-tight ${active === o.id ? "text-slate-700" : "text-slate-400"}`}>{o.hint}</span>
                      </button>
                    ))}
                  </div>
                </fieldset>
              );
            })}

            <fieldset disabled={!canOrder || next === continuation.total_laps} className="space-y-1.5">
              <legend className="text-xs font-bold text-white">{pick("Pit stop: takılacak lastik", "Pit stop: tyre to fit")}</legend>
              <div className="flex gap-1.5">
                {COMPOUNDS.map((c) => (
                  <button
                    key={c}
                    type="button"
                    aria-pressed={chosen === c}
                    aria-label={c[0] + c.slice(1).toLowerCase()}
                    title={c[0] + c.slice(1).toLowerCase()}
                    onClick={() => setCompound(c)}
                    className={`h-9 flex-1 rounded-lg border-2 text-sm font-bold disabled:opacity-50 disabled:cursor-not-allowed ${FOCUS} ${
                      chosen === c ? "bg-white/15 text-white" : "border-white/15 text-slate-300 enabled:hover:bg-white/10"
                    }`}
                    style={chosen === c ? { borderColor: compoundColor(c) } : undefined}
                  >
                    {compoundLetter(c)}
                  </button>
                ))}
              </div>
              <button
                type="button"
                // A stop already under way cannot be changed; a new order would add a second one.
                disabled={pending != null && (pending.lap !== next || pending.pit_compound === chosen)}
                onClick={() => next != null && onOrder({ lap: next, pace: null, pit_compound: chosen })}
                className={`flex w-full items-center justify-center gap-2 rounded-lg bg-[#E10600] py-2.5 text-sm font-bold text-white enabled:hover:bg-red-600 disabled:bg-white/10 disabled:text-slate-400 disabled:cursor-not-allowed ${FOCUS}`}
              >
                <Wrench className="w-4 h-4" />
                {pending && (pending.lap !== next || pending.pit_compound === chosen)
                  ? pick(
                      `${lapTag(pending.lap)} sonunda pite giriyor: ${tyreName(pending.pit_compound)}`,
                      `Pitting at the end of ${lapTag(pending.lap)}: ${tyreName(pending.pit_compound)}`
                    )
                  : pending
                    ? pick(`Lastiği değiştir: ${tyreName(chosen)}`, `Change tyre to ${tyreName(chosen)}`)
                    : pick(`Pite gir: ${tyreName(chosen)}`, `Pit now: ${tyreName(chosen)}`)}
              </button>
            </fieldset>

            <div aria-live="polite" className="space-y-1.5">
              {busy && (
                <p className="flex items-center gap-2 text-xs text-slate-200">
                  <Loader2 className="w-3.5 h-3.5 animate-spin" /> {pick("Emir iletiliyor, yarış yeniden hesaplanıyor…", "Passing on the order, working out the race…")}
                </p>
              )}
            </div>
            {error && !busy && (
              <div role="alert" className="rounded-lg border border-red-400/50 bg-red-500/15 px-2.5 py-2 text-xs text-red-100">
                <strong className="block">{pick("Emir uygulanamadı. Yarış eskisi gibi sürüyor, tekrar deneyebilirsin.", "The order did not go through. The race goes on as before; you can try again.")}</strong>
                <span className="break-words text-red-200">{error}</span>
              </div>
            )}

            <Odds odds={odds} last={last} names={chanceName} pct={pct} />
          </>
        )}

        <OrderLog entries={session.entries} view={view} manualPit={request.game?.manual_pit ?? false} names={chanceName} pct={pct} />

        <p className="border-t border-white/10 pt-2 text-[11px] leading-snug text-slate-400">
          {pick(
            "Tempo, pil ve yakıt etkileri oyun varsayımıdır, ölçülmüş veri değildir. Araçların gerçek pil ve yakıt durumu yayımlanmaz.",
            "Pace, battery and fuel effects are game assumptions, not measurements. Teams do not publish real battery or fuel levels."
          )}
        </p>
      </div>
    </section>
  );
}

function warningText(code: string, pick: (tr: string, en: string) => string): string {
  switch (code) {
    case "tyre_critical":
      return pick("Lastik bitmek üzere. Pit stop düşün.", "The tyres are nearly gone. Think about a stop.");
    case "compound_rule_due":
      return pick("Kural: kuru yarışta ikinci bir lastik tipi kullanmalısın.", "Rule: a dry race needs a second tyre compound.");
    case "wrong_tyres":
      return pick("Lastik pistin durumuna uymuyor.", "These tyres do not suit the track.");
    case "forced_stop_tyre":
      return pick("Lastik bittiği için araç kendisi pite girdi.", "The tyres were finished, so the car came in by itself.");
    case "forced_stop_compound":
      return pick("İkinci lastik kuralı için araç kendisi pite girdi.", "The car came in by itself to meet the two-compound rule.");
    case "compound_rule_broken":
      return pick("Tek tip lastikle bitirdin; gerçekte bu ceza getirir.", "You finished on one compound; in reality that means a penalty.");
    case "pit_order_ignored":
      return pick("Pit emri uygulanamadı: çok erken ya da çok geç.", "The stop could not be made: too early or too late.");
    case "fuel_empty":
      return pick("Fazla yakıt kalmadı; araç normal yakıtla sürüyor.", "No spare fuel left; the car is back on normal fuel use.");
    case "fuel_full":
      return pick("Yeterince yakıt biriktirdin; tasarruf durdu.", "You have saved enough fuel; saving has stopped.");
    case "battery_empty":
      return pick("Pil boşaldı; yeniden hızlanmak için doldur.", "The battery is empty; harvest to use it again.");
    case "battery_full":
      return pick("Pil doldu; artık harcayabilirsin.", "The battery is full; you can deploy it now.");
    default:
      return code;
  }
}

function tyreName(c: string | null | undefined): string {
  return c ? c[0].toUpperCase() + c.slice(1).toLowerCase() : "?";
}

function CarStatus({ view, flag }: { view: GameView; flag: string }) {
  const { pick, lapTag } = useI18n();
  const s = view.state;
  if (!s || view.lap == null) {
    return (
      <p className="text-xs text-slate-300">
        {pick("İlk tur sürüyor. Araç çizgiyi geçince durumu burada görünür.", "The first lap is under way. The car's status appears once it crosses the line.")}
      </p>
    );
  }
  const life = Math.max(0, Math.min(100, s.tyre_life_pct));
  const gap = (g: GameView["ahead"], none: string) => (g ? `${g.driver} ${g.gap.toFixed(1)} ${pick("sn", "s")}` : none);
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-3">
        <strong className="text-3xl leading-none text-white f1-tabular">P{s.pos}</strong>
        <dl className="grid flex-1 grid-cols-[auto_1fr] gap-x-2 text-xs f1-tabular">
          <dt className="text-slate-400">{pick("Önde", "Ahead")}</dt>
          <dd className="text-right text-white">{gap(view.ahead, s.pos === 1 ? pick("lidersin", "you lead") : "–")}</dd>
          <dt className="text-slate-400">{pick("Arkada", "Behind")}</dt>
          <dd className="text-right text-white">{gap(view.behind, "–")}</dd>
        </dl>
      </div>
      <div>
        <div className="flex items-center justify-between text-xs">
          <span className="flex items-center gap-1.5 text-white">
            <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: compoundColor(s.compound) }} />
            {tyreName(s.compound)}, {pick(`${s.tyre_age} turluk`, `${s.tyre_age} lap${s.tyre_age === 1 ? "" : "s"} old`)}
          </span>
          <span className="text-slate-300 f1-tabular">{pick(`ömrü %${life.toFixed(0)}`, `${life.toFixed(0)}% life`)}</span>
        </div>
        <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-white/10">
          <div className={`h-full rounded-full ${life < 20 ? "bg-red-400" : life < 45 ? "bg-amber-300" : "bg-emerald-400"}`} style={{ width: `${life}%` }} />
        </div>
      </div>
      {view.energy?.battery_pct != null && view.energy.fuel_laps != null && (
        <div className="grid grid-cols-2 gap-3 text-xs">
          <div>
            <div className="flex justify-between">
              <span className="text-slate-400">{pick("Pil", "Battery")}</span>
              <span className="text-white f1-tabular">{pick(`%${view.energy.battery_pct.toFixed(0)}`, `${view.energy.battery_pct.toFixed(0)}%`)}</span>
            </div>
            <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-white/10">
              <div className="h-full rounded-full bg-sky-400" style={{ width: `${view.energy.battery_pct}%` }} />
            </div>
          </div>
          <div className="flex flex-col justify-between">
            <span className="text-slate-400">{pick("Fazla yakıt", "Spare fuel")}</span>
            <span className="text-white f1-tabular">{view.energy.fuel_laps.toFixed(2)} {pick("tur", "laps")}</span>
          </div>
        </div>
      )}
      <p className="flex items-center justify-between text-[11px] text-slate-400">
        <span>{pick(`${lapTag(view.lap)} sonundaki durum`, `As of the end of ${lapTag(view.lap)}`)}</span>
        {flag !== "GREEN" && (
          <span className="rounded bg-amber-300 px-1.5 py-0.5 font-bold text-[#0B0E14]">
            {flag === "SC"
              ? pick("Güvenlik aracı", "Safety car")
              : flag === "VSC"
                ? pick("Sanal güvenlik aracı", "Virtual safety car")
                : flag === "RED"
                  ? pick("Kırmızı bayrak", "Red flag")
                  : pick("Sarı bayrak", "Yellow flag")}
          </span>
        )}
      </p>
    </div>
  );
}

function Change({ dir }: { dir: -1 | 0 | 1 | null }) {
  if (!dir) return null;
  return dir > 0 ? (
    <ArrowUp aria-hidden="true" className="inline h-3.5 w-3.5 text-emerald-300" />
  ) : (
    <ArrowDown aria-hidden="true" className="inline h-3.5 w-3.5 text-red-300" />
  );
}

interface OddsText {
  names: Record<ChanceKey, string>;
  pct: (v: number | null | undefined) => string;
}

function Odds({ odds, last, names, pct }: OddsText & { odds: GameOdds | null; last: GameLogEntry | undefined }) {
  const { pick, lapTag } = useI18n();
  // After a quiet refresh the odds also contain laps raced since, so they are no order's effect.
  const effect = last && last.after === odds ? last : undefined;
  const before = effect?.before ?? null;
  return (
    <div className="border-t border-white/10 pt-2" aria-live={effect ? "polite" : "off"}>
      <div className="flex items-baseline justify-between text-xs">
        <strong className="text-white">{pick("Şansın", "Your odds")}</strong>
        <span className="text-slate-400">
          {odds?.from_lap != null && pick(`${lapTag(odds.from_lap)} itibarıyla`, `as of ${lapTag(odds.from_lap)}`)}
        </span>
      </div>
      {!odds ? (
        <p className="mt-1 text-xs text-slate-300">{pick("Bu yarış için şans hesabı gelmedi.", "No odds came back for this race.")}</p>
      ) : (
        <>
          <dl className="mt-1 space-y-0.5 text-sm f1-tabular">
            {CHANCES.map((k) => {
              const dir = chanceChange(before, odds, k);
              return (
                <div key={k} className="flex items-baseline justify-between">
                  <dt className="text-slate-300">{names[k]}</dt>
                  <dd className="font-bold text-white">
                    {dir ? <span className="font-normal text-slate-400">{pct(before?.[k])} → </span> : null}
                    {pct(odds[k])} <Change dir={dir} />
                  </dd>
                </div>
              );
            })}
            <div className="flex items-baseline justify-between">
              <dt className="text-slate-300">{pick("Beklenen bitiş", "Expected finish")}</dt>
              <dd className="font-bold text-white">{odds.expected_pos != null ? `P${odds.expected_pos.toFixed(1)}` : "–"}</dd>
            </div>
          </dl>
          {effect && (
            <p className="mt-1 text-[11px] leading-snug text-slate-400">
              {effect.before === undefined
                ? pick("Son emrin etkisi hesaplanıyor…", "Working out what your last order did…")
                : effect.before === null
                  ? pick("Son emrin etkisi hesaplanamadı.", "Could not work out what your last order did.")
                  : CHANCES.some((k) => chanceChange(before, odds, k))
                    ? pick("Oklar: son emrin olmasaydı → emrinle.", "Arrows: without your last order → with it.")
                    : pick("Son emrin şansını belirgin değiştirmedi.", "Your last order did not clearly change your odds.")}
            </p>
          )}
        </>
      )}
    </div>
  );
}

function OrderLog({
  entries,
  view,
  manualPit,
  names,
  pct,
}: OddsText & { entries: GameLogEntry[]; view: GameView; manualPit: boolean }) {
  const { pick, lapTag } = useI18n();
  if (entries.length === 0) {
    return view.status === "running" ? (
      <p className="border-t border-white/10 pt-2 text-xs text-slate-300">
        {!manualPit
          ? pick(
              "Henüz emir vermedin. Pit stopları takım kendisi yapar; istersen sen de çağırabilirsin.",
              "No orders yet. The team makes the stops itself; you can also call one."
            )
          : pick(
          "Henüz emir vermedin. Pite sen çağırırsın; kendisi yalnızca lastik biterse ya da kural zorlarsa girer.",
          "No orders yet. You call the stops; he only comes in by himself if the tyres are finished or the rules force it."
        )}
      </p>
    ) : null;
  }
  const modeName: Record<string, string> = {
    push: pick("Bastır", "Push"),
    save: pick("Koru", "Save"),
    deploy: pick("Pili boşalt", "Deploy battery"),
    harvest: pick("Pili doldur", "Harvest"),
    rich: pick("Yakıt harca", "Spend fuel"),
    lean: pick("Yakıt tasarrufu", "Save fuel"),
  };
  const told = (mode: string | null | undefined, normal: string) => mode && (modeName[mode] ?? normal);
  const posAt = (lap: number) => view.laps.find((l) => l.lap === lap)?.state.pos;
  return (
    <div className="border-t border-white/10 pt-2">
      <h3 className="text-xs font-bold text-white">{pick("Emirlerin", "Your orders")}</h3>
      <ol className="mt-1 max-h-36 space-y-1.5 overflow-y-auto text-xs" tabIndex={0} aria-label={pick("Emir geçmişi, en yenisi üstte", "Order log, newest first")}>
        {[...entries].reverse().map((e, i) => {
          const key = toldChance(e.before ?? null, e.after);
          const dir = chanceChange(e.before ?? null, e.after, key);
          const from = posAt(e.order.lap - 1);
          const to = posAt(e.order.lap);
          return (
            <li key={`${e.order.lap}-${entries.length - i}`} className="flex gap-2">
              <span className="w-8 shrink-0 text-slate-400 f1-tabular">{lapTag(e.order.lap)}</span>
              <span className="min-w-0">
                <span className="text-white">
                  {[
                    told(e.order.pace, pick("Normal tempo", "Normal pace")),
                    told(e.order.battery, pick("Pil normal", "Battery normal")),
                    told(e.order.fuel, pick("Yakıt normal", "Fuel normal")),
                    e.order.pit_compound && pick(`Pit, ${tyreName(e.order.pit_compound)}`, `Stop, ${tyreName(e.order.pit_compound)}`),
                  ]
                    .filter(Boolean)
                    .join(" + ")}
                </span>
                {e.order.pit_compound && from != null && to != null && <span className="text-slate-300">, P{from} → P{to}</span>}
                <span className="block text-slate-300 f1-tabular">
                  {e.before === undefined
                    ? pick("etkisi hesaplanıyor…", "working out the effect…")
                    : e.before === null
                      ? pick("etkisi hesaplanamadı", "effect unknown")
                      : dir
                        ? <>{names[key]} {pct(e.before[key])} → {pct(e.after?.[key])} <Change dir={dir} /></>
                        : pick(`${names[key]} ihtimalinde belirgin fark yok`, `${names[key]} chance: no clear change`)}
                </span>
              </span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

function ResultCard({ view, start, driver }: { view: GameView; start: GameOdds | null; driver: string }) {
  const { pick, fmtPct, lapTag } = useI18n();
  const pos = view.finishPos;
  const expected = start?.expected_pos ?? null;
  const diff = pos != null && expected != null ? expected - pos : null;
  return (
    <div role="status" className="space-y-2">
      <h3 className="flex items-center gap-2 text-lg font-bold text-white">
        <Flag className="h-5 w-5 text-[#E10600]" />
        {view.status === "out"
          ? pick(`${driver} yarış dışı kaldı`, `${driver} is out of the race`)
          : pos === 1
            ? pick(`${driver} kazandı`, `${driver} won`)
            : pick(`${driver} yarışı P${pos} bitirdi`, `${driver} finished P${pos}`)}
      </h3>
      {view.status === "out" && view.lap != null && (
        <p className="text-sm">{pick(`Son tamamladığı tur ${lapTag(view.lap)}.`, `Last completed lap: ${lapTag(view.lap)}.`)}</p>
      )}
      {diff != null && expected != null && (
        <p className="text-sm">
          {Math.abs(diff) < 0.5
            ? pick("Başta beklenen yerde.", "Right where he was expected at the start.")
            : diff > 0
              ? pick(`Başta beklenen P${expected.toFixed(1)} idi; daha iyisini yaptın.`, `P${expected.toFixed(1)} was expected at the start; you did better.`)
              : pick(`Başta beklenen P${expected.toFixed(1)} idi; bu kez daha geride kaldı.`, `P${expected.toFixed(1)} was expected at the start; this time he fell short.`)}
        </p>
      )}
      {start && (
        <p className="text-xs text-slate-300 f1-tabular">
          {pick("Devraldığındaki ihtimaller", "Odds when you took over")}:{" "}
          {[
            [pick("kazanma", "win"), start.win_prob] as const,
            [pick("podyum", "podium"), start.podium_prob] as const,
            [pick("puan", "points"), start.points_prob] as const,
          ]
            .map(([n, v]) => `${n} ${v == null ? "–" : fmtPct(v * 100, 0)}`)
            .join(", ")}
        </p>
      )}
      <p className="text-xs text-slate-400">
        {pick("Tek bir yarış şansı da içerir; sonuç kararlarının kesin ölçüsü değildir.", "One race includes luck too; the result is not an exact measure of your calls.")}
      </p>
    </div>
  );
}
