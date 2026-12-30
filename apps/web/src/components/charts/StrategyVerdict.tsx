"use client";

import { AlertTriangle, ArrowDownRight, ArrowUpRight, Equal, Eye, RotateCcw } from "lucide-react";
import { probNoise } from "@/lib/gameMode";
import { useI18n } from "@/lib/i18n";
import type { MonteCarloSummary, SimulationResponse, SimulationWarning } from "@/types/api";

/** Under a second over a whole race the model cannot tell two plans apart. */
const SAME_SEC = 1;
/** Smaller changes than this do not matter to a reader, however many simulations ran. */
const SAME_POS = 0.2;

/** The same for the average finish; the spread of the new run stands in for both. */
function posNoise(mc: MonteCarloSummary): number {
  const spread = Object.entries(mc.position_probabilities).map(([p, w]) => [Number(p), w] as const);
  const total = spread.reduce((t, [, w]) => t + w, 0);
  if (total <= 0) return SAME_POS;
  const mean = spread.reduce((t, [p, w]) => t + p * w, 0) / total;
  const variance = spread.reduce((t, [p, w]) => t + w * (p - mean) ** 2, 0) / total;
  return Math.max(SAME_POS, 2 * Math.sqrt((2 * variance) / Math.max(1, mc.runs)));
}

type Tone = "good" | "bad" | "even";

const TONE: Record<Tone, { border: string; text: string }> = {
  good: { border: "border-l-emerald-400", text: "text-emerald-300" },
  bad: { border: "border-l-red-400", text: "text-red-300" },
  even: { border: "border-l-slate-400", text: "text-slate-300" },
};

export interface StrategyVerdictProps {
  sim: SimulationResponse;
  /** Set when the run answers the featured "could he have won?" question. */
  asksWin: boolean;
  /** Why the shown result no longer matches the editor, or null when it does. */
  staleReason: string | null;
  running: boolean;
  onRerun: () => void;
  onWatch: () => void;
}

export function StrategyVerdict({ sim, asksWin, staleReason, running, onRerun, onWatch }: StrategyVerdictProps) {
  const { pick, isEn, fmtPct, lapTag } = useI18n();
  const focus = sim.focus_driver;
  const res = sim.deterministic_results.find((r) => r.driver === focus);
  const mc = sim.monte_carlo;
  const before = sim.unchanged ?? null;
  const why = sim.explanation ?? null;
  if (!res) return null;

  const sec = pick("sn", "s");
  const signed = (v: number, digits = 1) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(digits)}`;
  const delta = why?.total_delta_sec ?? res.delta_vs_baseline_sec;
  const posFrom = res.baseline_finish_position;
  const posTo = res.simulated_finish_position;

  const time = delta == null || Math.abs(delta) < SAME_SEC ? 0 : Math.sign(delta);
  const place = posFrom == null ? 0 : Math.sign(posTo - posFrom);

  const nf = new Intl.NumberFormat(isEn ? "en-US" : "tr-TR");
  const show = (v: number | null | undefined, pct: boolean) => (v == null ? "–" : pct ? fmtPct(v * 100, 1) : `P${v.toFixed(1)}`);
  // `gain` is +1 or -1 only when the change is larger than the noise of this many simulations.
  const row = (id: string, label: string, a: number | null | undefined, b: number, pct: boolean, noise: number) => {
    const diff = a == null ? 0 : (b - a) * (pct ? 1 : -1);
    return { id, label, a, b, pct, gain: Math.abs(diff) < noise ? 0 : Math.sign(diff) };
  };
  const chance = (id: string, label: string, a: number | null | undefined, b: number) =>
    row(id, label, a, b, true, probNoise(a ?? b, b, mc?.runs ?? 1));
  const rows = mc
    ? [
        chance("win", pick("Kazanma", "Win"), before?.win_prob, mc.win_probability),
        chance("podium", pick("Podyum", "Podium"), before?.podium_prob, mc.podium_probability),
        chance("points", pick("Puan", "Points"), before?.points_prob, mc.points_probability),
        row("finish", pick("Ortalama bitiş", "Average finish"), before?.expected_pos, mc.expected_finish_position, false, posNoise(mc)),
      ]
    : [];
  // What the driver is racing for: the result that was most open (nearest 50%) without the change.
  // Nothing open (a certain winner, a backmarker) leaves the average finish.
  const open = rows
    .filter((r) => r.pct && r.a != null && r.a >= 0.02 && r.a <= 0.98)
    .sort((x, y) => Math.abs((x.a ?? 0) - 0.5) - Math.abs((y.a ?? 0) - 0.5))[0];
  const odds = open ?? rows.find((r) => r.id === "finish" && r.a != null) ?? null;

  // Negative is better, as with time. With odds at hand only a clear change in them settles it.
  const chances = odds ? -odds.gain : 0;
  const signs = [time, place, chances];
  const mixed = signs.includes(1) && signs.includes(-1);
  const lean = mixed ? 0 : odds ? chances : time || place;
  const tone: Tone = lean < 0 ? "good" : lean > 0 ? "bad" : "even";
  const Icon = tone === "good" ? ArrowUpRight : tone === "bad" ? ArrowDownRight : Equal;

  const abs = delta != null ? Math.abs(delta).toFixed(1) : null;
  const timePart =
    time < 0 ? pick(`${abs} sn daha hızlı`, `${abs} s faster`)
    : time > 0 ? pick(`${abs} sn daha yavaş`, `${abs} s slower`)
    : pick("yarış süresi neredeyse aynı", "race time almost the same");
  const posPart =
    posFrom == null || posFrom === posTo
      ? pick(`bitiş sırası P${posTo}`, `finish P${posTo}`)
      : pick(`bitiş sırası P${posFrom} yerine P${posTo}`, `finish P${posTo} instead of P${posFrom}`);
  const oddsName = !odds
    ? ""
    : {
        win: pick("kazanma ihtimali", "the chance to win"),
        podium: pick("podyum ihtimali", "the chance of a podium"),
        points: pick("puan ihtimali", "the chance of points"),
        finish: pick("ortalama bitiş sırası", "the average finish"),
      }[odds.id as "win" | "podium" | "points" | "finish"];
  const oddsPart = !odds
    ? null
    : odds.gain === 0
      ? pick(`${oddsName} belirgin değişmiyor`, `${oddsName} does not clearly change`)
      : odds.gain > 0
        ? pick(`${oddsName} iyileşiyor`, `${oddsName} improves`)
        : pick(`${oddsName} kötüleşiyor`, `${oddsName} gets worse`);
  const oddsTone: Tone = !odds || odds.gain === 0 ? "even" : odds.gain > 0 ? "good" : "bad";
  const timeTone: Tone = time < 0 ? "good" : time > 0 ? "bad" : "even";
  const head = mixed
    ? pick(`${focus} için sonuç karışık`, `A mixed result for ${focus}`)
    : tone === "good"
      ? pick(`${focus} için daha iyi bir plan`, `A better plan for ${focus}`)
      : tone === "bad"
        ? pick(`${focus} için daha kötü bir plan`, `A worse plan for ${focus}`)
        : odds && (time || place)
          ? pick(`${focus}: ihtimallerde belirgin bir fark yok`, `${focus}: no clear difference in the odds`)
          : pick(`${focus} için belirgin bir fark yok`, `No clear difference for ${focus}`);

  const win = mc?.win_probability ?? null;
  const winAnswer =
    !asksWin || win == null
      ? null
      : win >= 0.5
        ? pick("Kazanabilir miydi? Muhtemelen evet.", "Could he have won? Probably yes.")
        : win >= 0.25
          ? pick("Kazanabilir miydi? Şansı vardı ama favori değildi.", "Could he have won? He had a chance, but not the best one.")
          : pick("Kazanabilir miydi? Muhtemelen hayır.", "Could he have won? Probably not.");

  const causes = why
    ? [
        { id: "tyre", label: pick("Lastik", "Tyres"), v: why.tyre_delta_sec },
        { id: "pit", label: pick("Pit stop", "Pit stops"), v: why.pit_delta_sec },
        { id: "traffic", label: pick("Trafik", "Traffic"), v: why.traffic_delta_sec },
        { id: "other", label: pick("Diğer", "Other"), v: why.other_delta_sec },
      ]
    : [];
  const span = Math.max(1, ...causes.map((c) => Math.abs(c.v)));
  const main = why && Math.abs(why.total_delta_sec) >= SAME_SEC ? causes.find((c) => c.id === why.main_cause) : null;

  return (
    <section
      aria-label={pick("Simülasyonun cevabı", "Simulation verdict")}
      className={`f1-glass-panel rounded-xl p-4 border-l-4 ${TONE[tone].border} space-y-4`}
    >
      {staleReason && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-amber-500/15 border border-amber-400/40 px-3 py-2 text-xs text-amber-100" role="status">
          <span className="flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" /> {staleReason}
          </span>
          <button
            type="button"
            onClick={onRerun}
            disabled={running}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-amber-300 hover:bg-amber-200 disabled:opacity-60 text-[#0B0E14] font-bold"
          >
            <RotateCcw className={`w-3.5 h-3.5 ${running ? "animate-spin" : ""}`} /> {pick("Yeniden simüle et", "Simulate again")}
          </button>
        </div>
      )}

      <div className={`space-y-4 transition-opacity ${staleReason ? "opacity-50" : ""}`}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="text-lg font-bold text-white flex items-center gap-2">
              <Icon className={`w-5 h-5 shrink-0 ${TONE[tone].text}`} />
              {winAnswer ?? head}
            </h3>
            <p className="text-sm text-slate-200 mt-1">
              {winAnswer ? `${head}. ` : ""}
              {pick("Değişikliksiz simülasyona göre ", "Against the unchanged simulation: ")}
              <strong className={TONE[timeTone].text}>{timePart}</strong>, {posPart}
              {odds && oddsPart && (
                <>
                  {mixed && chances !== 0 && (time || place) === -chances ? pick("; ama ", "; but ") : "; "}
                  <strong className={TONE[oddsTone].text}>{oddsPart}</strong> ({show(odds.a, odds.pct)} → {show(odds.b, odds.pct)})
                </>
              )}
              .
              {main && (
                <> {pick("En büyük etken", "Biggest factor")}: {main.label.toLocaleLowerCase(isEn ? "en" : "tr")} ({signed(main.v)} {sec}).</>
              )}
            </p>
            {mc && (
              <p className="text-xs text-slate-400 mt-1">
                {pick(
                  `${nf.format(mc.runs)} simülasyonda ${nf.format(Math.round(mc.win_probability * mc.runs))} galibiyet; yarış dışı kalma ${fmtPct(mc.dnf_probability * 100, 1)}. Gerçek yarışta ${res.actual_finish_position ? `P${res.actual_finish_position}` : "sınıflandırılmadı"}.`,
                  `${nf.format(Math.round(mc.win_probability * mc.runs))} wins in ${nf.format(mc.runs)} simulations; retirement ${fmtPct(mc.dnf_probability * 100, 1)}. Real race: ${res.actual_finish_position ? `P${res.actual_finish_position}` : "not classified"}.`
                )}
              </p>
            )}
          </div>
          <button type="button" onClick={onWatch} className="px-3 py-2 rounded-lg bg-white/10 hover:bg-white/20 border border-white/15 text-white text-xs font-bold flex items-center gap-1.5 shrink-0">
            <Eye className="w-3.5 h-3.5" /> {pick("Haritada izle", "Watch on map")}
          </button>
        </div>

        {(sim.warnings?.length ?? 0) > 0 && (
          <ul className="space-y-1">
            {sim.warnings?.map((w, i) => (
              <li key={i} className="flex items-start gap-2 text-xs text-amber-100">
                <AlertTriangle className="w-3.5 h-3.5 mt-px shrink-0 text-amber-300" />
                {warningText(w, focus, pick, lapTag)}
              </li>
            ))}
          </ul>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-x-8 gap-y-4">
          {rows.length > 0 && (
            <table className="w-full text-sm f1-tabular self-start">
              <caption className="text-left text-xs font-bold text-slate-300 pb-1.5">{pick(`${focus}: ihtimaller`, `${focus}: odds`)}</caption>
              <thead className="text-xs text-slate-400">
                <tr>
                  <th className="py-1 text-left font-normal" />
                  <th className="py-1 text-right font-normal">{pick("Değişikliksiz", "Unchanged")}</th>
                  <th className="py-1 text-right font-normal">{pick("Senin planın", "Your plan")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/10">
                {rows.map((r) => {
                  return (
                    <tr key={r.label}>
                      <th scope="row" className="py-1.5 text-left font-normal text-slate-300">{r.label}</th>
                      <td className="py-1.5 text-right text-slate-300">{show(r.a, r.pct)}</td>
                      <td className={`py-1.5 text-right font-bold ${r.gain === 0 ? "text-white" : r.gain > 0 ? "text-emerald-300" : "text-red-300"}`}>
                        {r.gain !== 0 && <span aria-hidden="true" className="mr-1">{r.gain > 0 ? "▲" : "▼"}</span>}
                        {show(r.b, r.pct)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}

          {why && (
            <div>
              <div className="text-xs font-bold text-slate-300 pb-1.5">{pick("Süre nereden geldi?", "Where the time came from")}</div>
              <div className="flex text-xs text-slate-400 py-1">
                <span className="w-20" />
                <span className="flex-1 text-left">{pick("kazanç", "gained")}</span>
                <span className="flex-1 text-right">{pick("kayıp", "lost")}</span>
                <span className="w-20" />
              </div>
              {causes.map((c) => {
                const w = (Math.abs(c.v) / span) * 50;
                return (
                  <div key={c.id} className="flex items-center text-sm border-t border-white/10 py-1.5">
                    <span className="w-20 text-slate-300">{c.label}</span>
                    <div className="relative flex-1 h-4">
                      <span className="absolute left-1/2 inset-y-0 w-px bg-white/25" />
                      <span
                        className={`absolute top-1 h-2 ${c.v < 0 ? "bg-emerald-400 rounded-l" : "bg-red-400 rounded-r"}`}
                        style={c.v < 0 ? { right: "50%", width: `${w}%` } : { left: "50%", width: `${w}%` }}
                      />
                    </div>
                    <strong className="w-20 text-right text-white f1-tabular">{signed(c.v)} {sec}</strong>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}

function warningText(
  w: SimulationWarning,
  driver: string,
  pick: (tr: string, en: string) => string,
  lapTag: (lap: number | string) => string
): string {
  const lap = w.lap != null ? lapTag(w.lap) : "";
  const comp = w.compound ? w.compound[0] + w.compound.slice(1).toLowerCase() : "";
  switch (w.code) {
    case "one_compound":
      return pick(
        "Plan tek tip lastik kullanıyor. Kuru yarışta en az iki farklı tip zorunlu; gerçekte bu plan ceza alırdı.",
        "The plan uses one compound. A dry race requires two; in reality this plan would be penalised."
      );
    case "lap1_stop_ignored":
      return pick("1. turdaki pit stop hesaba katılmadı.", "The stop on lap 1 was not counted.");
    case "stop_replaced":
      return pick(
        `${lap ? `${lap} turundaki ` : ""}gerçek pit stop eklenmedi, senin stopun onun yerine geçti.`,
        `Your stop took the place of the real one${lap ? ` on ${lap}` : ""}; it was not added to it.`
      );
    case "compound_not_used_in_race":
      return pick(
        `${lap ? `${lap}: ` : ""}Bu yarışta ${comp || "bu"} lastik için yeterli veri yok. Hesap başka bir lastiğin temposuyla yapıldı, sonuca güvenme.`,
        `${lap ? `${lap}: ` : ""}This race has too little data on the ${comp || "chosen"} tyre. Another compound's pace was used, so do not rely on the result.`
      );
    case "driver_retired":
      return pick(
        `${driver} gerçekte yarış dışı kaldı${lap ? ` (son turu ${lap})` : ""}. Plan ne olursa olsun araç simülasyonda da aynı turda duruyor.`,
        `${driver} really retired${lap ? ` (last lap ${lap})` : ""}. Whatever the plan, the car stops on the same lap in the simulation.`
      );
    default:
      return w.code;
  }
}
