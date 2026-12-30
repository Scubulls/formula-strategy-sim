import type { RaceStory, StoryCar, StoryEvent, StoryStop, StoryTrackStatus } from "@/types/api";

/** Three is the most that stay distinguishable for colour-blind readers when lines cross. */
export const HIGHLIGHT_COLORS = ["#338CED", "#E76624", "#00A888"] as const;
export const MAX_HIGHLIGHTS = HIGHLIGHT_COLORS.length;

/** Selected drivers by colour slot, so removing one never recolours the others. */
export type HighlightSlots = Array<string | null>;

export function highlightColor(slots: HighlightSlots, driver: string): string | null {
  const idx = slots.indexOf(driver);
  return idx >= 0 ? HIGHLIGHT_COLORS[idx] : null;
}

export interface DriverSeries {
  driver: string;
  team: string;
  grid: number | null;
  finish: number | null;
  retired: boolean;
  lastLap: number;
  byLap: Map<number, StoryCar>;
  stints: Array<{ compound: string | null; start: number; end: number }>;
}

/** One entry per driver, classified finishers first. */
export function buildSeries(story: RaceStory): DriverSeries[] {
  // A lapped car takes the flag before the leader's last laps; the API still lists its final
  // place on those laps, without tyre or gap. It never drove them.
  const completed = new Map(story.drivers.map((d) => [d.driver, d.laps_completed]));
  const byDriver = new Map<string, Map<number, StoryCar>>();
  for (const lap of story.laps) {
    for (const car of lap.cars) {
      if (lap.lap > (completed.get(car.driver) ?? Infinity)) continue;
      let laps = byDriver.get(car.driver);
      if (!laps) byDriver.set(car.driver, (laps = new Map()));
      laps.set(lap.lap, car);
    }
  }
  const stopLaps = new Map<string, Set<number>>();
  for (const s of story.stops) {
    let set = stopLaps.get(s.driver);
    if (!set) stopLaps.set(s.driver, (set = new Set()));
    set.add(s.lap);
  }
  return story.drivers
    .map((d) => {
      const byLap = byDriver.get(d.driver) ?? new Map<number, StoryCar>();
      const stints: DriverSeries["stints"] = [];
      const compoundAt = (lap: number) => byLap.get(lap)?.compound ?? null;
      for (const lap of [...byLap.keys()].sort((a, b) => a - b)) {
        const compound = compoundAt(lap);
        const cur = stints[stints.length - 1];
        // A stop onto the same compound still starts a stint. Sources differ by a lap on when a
        // stop is logged, so a compound change next to it already marks the boundary.
        const stopped =
          (stopLaps.get(d.driver)?.has(lap - 1) ?? false) &&
          compoundAt(lap - 2) === compoundAt(lap - 1) &&
          compoundAt(lap) === (compoundAt(lap + 1) ?? compound);
        if (cur && !stopped && cur.compound === compound && cur.end === lap - 1) cur.end = lap;
        else stints.push({ compound, start: lap, end: lap });
      }
      return {
        driver: d.driver,
        team: d.team,
        grid: d.grid,
        finish: d.finish_position,
        retired: d.retired,
        lastLap: Math.max(0, ...byLap.keys()),
        byLap,
        stints,
      };
    })
    .sort(
      (a, b) =>
        Number(a.retired) - Number(b.retired) ||
        (a.finish ?? 99) - (b.finish ?? 99) ||
        b.lastLap - a.lastLap
    );
}

/** `leaders` is set on a quick run of lead changes, told as one entry from `lap` to `untilLap`. */
export type StoryEntry = StoryEvent & { leaders?: string[]; untilLap?: number };

/** A leader passed again within this many laps belongs to the same run, as in a pit cycle. */
const QUICK_LEAD_LAPS = 3;

function foldLeadChanges(events: StoryEvent[]): StoryEntry[] {
  const out: StoryEntry[] = [];
  let run: StoryEntry | null = null;
  for (const e of events) {
    if (e.kind !== "lead_change" || !e.driver) {
      out.push(e);
      continue;
    }
    const prev: string | null = run ? (run.leaders?.at(-1) ?? run.driver) : null;
    if (run && prev && prev === e.other_driver && e.lap - (run.untilLap ?? run.lap) < QUICK_LEAD_LAPS) {
      run.leaders = [...(run.leaders ?? [run.other_driver, run.driver].filter((d): d is string => !!d)), e.driver];
      run.untilLap = e.lap;
    } else {
      run = { ...e };
      out.push(run);
    }
  }
  return out;
}

/** Key moments, or every stop: the API lists stops of points finishers only as events. */
export function selectEvents(
  story: RaceStory,
  filter: "key" | "stops" | "all",
  drivers: string[]
): StoryEntry[] {
  const key = foldLeadChanges(story.events.filter((e) => e.kind !== "stop"));
  if (filter === "key") return key;
  const stops: StoryEvent[] = story.stops
    .filter((s) => filter === "all" || drivers.length === 0 || drivers.includes(s.driver))
    .map((s) => ({ lap: s.lap, kind: "stop", driver: s.driver, other_driver: null, detail: null }));
  if (filter === "stops") return stops.sort((a, b) => a.lap - b.lap);
  const rank = (e: StoryEvent) => (e.kind === "start" ? 0 : e.kind === "finish" ? 2 : 1);
  return [...key, ...stops].sort((a, b) => a.lap - b.lap || rank(a) - rank(b));
}

export interface StatusSpan {
  status: "sc" | "vsc" | "red";
  start: number;
  end: number;
}

export function statusSpans(story: RaceStory): StatusSpan[] {
  const out: StatusSpan[] = [];
  for (const l of story.laps) {
    if (l.track_status !== "sc" && l.track_status !== "vsc" && l.track_status !== "red") continue;
    const cur = out[out.length - 1];
    if (cur && cur.status === l.track_status && cur.end === l.lap - 1) cur.end = l.lap;
    else out.push({ status: l.track_status, start: l.lap, end: l.lap });
  }
  return out;
}

export function statusLabel(status: StoryTrackStatus, isEn: boolean): string {
  switch (status) {
    case "sc":
      return isEn ? "Safety car" : "Güvenlik aracı";
    case "vsc":
      return isEn ? "Virtual safety car" : "Sanal güvenlik aracı";
    case "red":
      return isEn ? "Red flag" : "Kırmızı bayrak";
    case "yellow":
      return isEn ? "Yellow flag" : "Sarı bayrak";
    default:
      return isEn ? "Green" : "Yeşil";
  }
}

function compoundName(c: string | null): string {
  return c ? c[0].toUpperCase() + c.slice(1).toLowerCase() : "?";
}

function leaderAt(story: RaceStory, lap: number): string | null {
  return (
    story.laps.find((l) => l.lap === lap)?.cars.find((c) => c.position === 1)?.driver ?? null
  );
}

/** One or two sentences, each clause backed by the timing data. */
export function storySummary(story: RaceStory, isEn: boolean): string[] {
  const winner = story.drivers.find((d) => d.finish_position === 1);
  if (!winner || story.laps.length === 0) return [];
  const w = winner.driver;
  const changes = story.events.filter((e) => e.kind === "lead_change").length;
  const out: string[] = [];

  const from =
    winner.grid === 1
      ? isEn ? " from pole" : " ilk sıradan başlayıp"
      : winner.grid
        ? isEn ? ` from P${winner.grid} on the grid` : ` ${winner.grid}. sıradan başlayıp`
        : "";
  const lead =
    changes === 0
      ? isEn ? "the lead never changed hands" : "liderlik hiç el değiştirmedi"
      : isEn
        ? `the lead changed hands ${changes} time${changes === 1 ? "" : "s"}, pit cycles included`
        : `liderlik, pit stoplar sırasındakiler dahil ${changes} kez el değiştirdi`;
  out.push(isEn ? `${w} won${from}; ${lead}.` : `${w}${from} kazandı; ${lead}.`);

  const lastLap = story.laps[story.laps.length - 1].lap;
  // Only tell how the lead was won when the winner also led at the flag.
  if (leaderAt(story, lastLap) !== w) return out;
  let taken = lastLap;
  while (taken > 1 && leaderAt(story, taken - 1) === w) taken -= 1;
  if (taken <= 1) return out;
  const prev = leaderAt(story, taken - 1);
  if (!prev) return out;
  const prevPitted = story.stops.some(
    (s) => s.driver === prev && (s.lap === taken || s.lap === taken - 1)
  );
  const lastStop = Math.max(0, ...story.stops.filter((s) => s.driver === w).map((s) => s.lap));
  const done = prevPitted && lastStop > 0 && lastStop < taken - 1;
  out.push(
    isEn
      ? `${prevPitted ? `He took the lead for good on lap ${taken}, when leader ${prev} pitted` : `He took the lead for good on lap ${taken}; ${prev} had been leading`}${done ? `, having made his own last stop on lap ${lastStop}` : ""}.`
      : `${prevPitted ? `Liderliği ${taken}. turda, o sırada önde olan ${prev} pite girince aldı ve bir daha bırakmadı` : `Liderliği ${taken}. turda aldı ve bir daha bırakmadı; önceki lider ${prev}`}${done ? `; kendi son pit stopunu ${lastStop}. turda yapmıştı` : ""}.`
  );
  return out;
}

function stopText(s: StoryStop, isEn: boolean): string {
  const parts = [
    isEn
      ? `${s.driver} pitted: ${compoundName(s.from_compound)} → ${compoundName(s.to_compound)}`
      : `${s.driver} pite girdi: ${compoundName(s.from_compound)} → ${compoundName(s.to_compound)}`,
  ];
  if (s.position_before != null && s.position_after != null) {
    parts.push(
      `P${s.position_before} → P${s.position_after}` +
        (s.position_5_laps_later != null
          ? isEn
            ? ` (P${s.position_5_laps_later} five laps later)`
            : ` (5 tur sonra P${s.position_5_laps_later})`
          : "")
    );
  }
  if (s.rejoin_behind) {
    const gap = s.rejoin_gap_sec != null ? ` (${s.rejoin_gap_sec.toFixed(1)} ${isEn ? "s" : "sn"})` : "";
    parts.push(isEn ? `car ahead on rejoin: ${s.rejoin_behind}${gap}` : `çıkışta önündeki araç: ${s.rejoin_behind}${gap}`);
  }
  if (s.track_status === "sc" || s.track_status === "vsc" || s.track_status === "red") {
    parts.push(statusLabel(s.track_status, isEn).toLocaleLowerCase(isEn ? "en" : "tr"));
  }
  return parts.join(", ");
}

const PENALTY_REASON_TR: Array<[RegExp, string]> = [
  [/CAUSING A COLLISION/, "çarpışmaya neden olma"],
  [/TRACK LIMITS/, "pist sınırı ihlali"],
  [/SPEEDING IN THE PIT ?LANE/, "pit yolunda hız ihlali"],
  [/UNSAFE RELEASE/, "pitten güvensiz çıkış"],
  [/STARTING PROCEDURE/, "start kuralı ihlali"],
  [/FALSE START|JUMP START/, "hatalı start"],
  [/LEAVING THE TRACK AND GAINING/, "pist dışına çıkıp avantaj sağlama"],
  [/FORCING .*OFF/, "rakibi pist dışına itme"],
];

/** Turns the stewards' English message into a short line; unknown reasons stay as published. */
function penaltyText(driver: string, detail: string | null, isEn: boolean): string {
  const text = (detail ?? "").toUpperCase();
  const sec = text.match(/(\d+) SECOND/)?.[1];
  const kind = /DRIVE.?THROUGH/.test(text)
    ? isEn ? "drive-through" : "pit yolundan geçme"
    : /STOP.AND.GO/.test(text)
      ? `${sec ? `${sec} ${isEn ? "s " : "sn "}` : ""}${isEn ? "stop-and-go" : "dur-kalk"}`
      : sec
        ? `${sec} ${isEn ? "seconds" : "saniye"}`
        : "";
  const published = text.match(/\) ?- ?(.+?)(?: \([\d:]+\))?$/)?.[1] ?? "";
  const reason = isEn
    ? published.toLowerCase()
    : (PENALTY_REASON_TR.find(([re]) => re.test(published))?.[1] ?? published);
  const parts = [kind, reason].filter(Boolean).join(", ");
  return `${isEn ? "Penalty" : "Ceza"}${driver ? `: ${driver}` : ""}${parts ? `, ${parts}` : ""}`;
}

export function eventText(ev: StoryEntry, story: RaceStory, isEn: boolean): string {
  const d = ev.driver ?? "";
  const o = ev.other_driver;
  switch (ev.kind) {
    case "start":
      return d
        ? isEn ? `Start: ${d} on pole` : `Start: ilk cepte ${d}`
        : isEn ? "Start" : "Start verildi";
    case "stop": {
      const s = story.stops.find((x) => x.driver === ev.driver && x.lap === ev.lap);
      return s ? stopText(s, isEn) : isEn ? `${d} pitted` : `${d} pite girdi`;
    }
    case "lead_change": {
      if (ev.leaders) {
        const chain = ev.leaders.join(" → ");
        return isEn
          ? `Lead changes up to lap ${ev.untilLap}: ${chain}`
          : `${ev.untilLap}. tura kadar liderlik: ${chain}`;
      }
      const oPitted = story.stops.some(
        (s) => s.driver === o && (s.lap === ev.lap || s.lap === ev.lap - 1)
      );
      if (!o) return isEn ? `${d} takes the lead` : `Yeni lider ${d}`;
      return isEn
        ? `${d} takes the lead (${oPitted ? `${o} pitted` : `was ${o}`})`
        : `Yeni lider ${d} (${oPitted ? `${o} pite girdi` : `önceki: ${o}`})`;
    }
    case "sc":
    case "vsc":
    case "red":
      return statusLabel(ev.kind, isEn);
    case "retirement":
      return isEn ? `${d} is out of the race` : `${d} yarış dışı`;
    case "penalty":
      return penaltyText(d, ev.detail, isEn);
    case "fastest_lap": {
      const sec = Number(ev.detail);
      const t = ev.detail
        ? Number.isFinite(sec) && sec > 0
          ? `${Math.floor(sec / 60)}:${(sec % 60).toFixed(3).padStart(6, "0")}`
          : ev.detail
        : null;
      return `${isEn ? "Fastest lap" : "En hızlı tur"}: ${d}${t ? ` (${t})` : ""}`;
    }
    case "finish":
      return d
        ? isEn ? `Chequered flag: ${d}` : `Damalı bayrak: ${d}`
        : isEn ? "Chequered flag" : "Damalı bayrak";
  }
}
