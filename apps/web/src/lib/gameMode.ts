import type {
  ContinuationDriverLapState,
  ContinuationRequest,
  ContinuationResponse,
  GameOdds,
  GameLap,
  GameOrder,
  GameWarning,
} from "@/types/api";

// --- Orders ---------------------------------------------------------------------------------

/** The lap in progress is already simulated, so an order can only count from the next one. */
export function nextOrderLap(currentLap: number, totalLaps: number): number | null {
  return currentLap < totalLaps ? currentLap + 1 : null;
}

/**
 * The order list with `order` added. Orders for the same lap are merged. After a rewind, orders
 * for later laps are dropped: they were given in a race that no longer happens.
 */
export function addOrder(orders: GameOrder[], order: GameOrder): GameOrder[] {
  const kept = orders.filter((o) => o.lap < order.lap);
  const same = orders.find((o) => o.lap === order.lap);
  return [
    ...kept,
    {
      lap: order.lap,
      pace: order.pace ?? same?.pace ?? null,
      fuel: order.fuel ?? same?.fuel ?? null,
      battery: order.battery ?? same?.battery ?? null,
      pit_compound: order.pit_compound ?? same?.pit_compound ?? null,
    },
  ];
}

export function gameDriver(cont: ContinuationResponse, request: ContinuationRequest): string {
  return (
    cont.game?.driver ?? request.game?.driver ?? request.focus_driver ?? cont.standings[0]?.driver ?? ""
  ).toUpperCase();
}

export type GameMode = "pace" | "fuel" | "battery";

/** The mode last asked for, also when it only starts on the next lap. */
export function orderedMode<K extends GameMode>(
  orders: GameOrder[],
  key: K,
  upToLap: number
): NonNullable<GameOrder[K]> | "normal" {
  return orders.filter((o) => o[key] && o.lap <= upToLap).at(-1)?.[key] ?? "normal";
}

// --- What the player may see ----------------------------------------------------------------

export interface GameView {
  /** Last lap the car has finished; null before its first simulated lap ends. */
  lap: number | null;
  state: ContinuationDriverLapState | null;
  ahead: { driver: string; gap: number } | null;
  behind: { driver: string; gap: number } | null;
  /** "out" once the car has stopped, "flag" once the result is decided. */
  status: "running" | "out" | "flag";
  finishPos: number | null;
  /** The laps of the car up to now, oldest first. */
  laps: Array<{ lap: number; state: ContinuationDriverLapState }>;
  /** Fuel and battery after `lap`. */
  energy: GameLap | null;
}

/**
 * Everything the panel shows about the race comes from here, so nothing later than now gets out.
 *
 * A frame holds the state at the END of its lap: the frame of the lap in progress is the future.
 * With `timeSec` a lap counts once the car itself has crossed the line. Without it, only laps
 * finished before the leader started `currentLap` count, and the flag is never known to be out.
 */
export function visibleRace(
  cont: ContinuationResponse,
  driver: string,
  currentLap: number,
  timeSec?: number
): GameView {
  const view: GameView = {
    lap: null, state: null, ahead: null, behind: null, status: "running", finishPos: null, laps: [],
    energy: null,
  };
  const current = cont.lap_frames.find((f) => f.lap === currentLap);
  const starts = current?.drivers.filter((d) => !d.retired).map((d) => d.lap_start_sec) ?? [];
  const now = timeSec ?? (starts.length ? Math.min(...starts) : cont.handoff_time_sec);

  let past: ContinuationResponse["lap_frames"] = [];
  let lastCum = -Infinity;
  for (const frame of cont.lap_frames) {
    if (frame.lap > currentLap) break;
    const mine = frame.drivers.find((d) => d.driver === driver);
    if (!mine || mine.cum_time_sec > now + 0.01) break;
    if (mine.retired) {
      view.status = "out";
      break;
    }
    // A lapped car that has finished repeats its last lap in the remaining frames
    if (mine.cum_time_sec === lastCum) break;
    lastCum = mine.cum_time_sec;
    past = [...past, frame];
    // The game's own lap table counts the extra wear of the pace orders
    const life = cont.game?.laps?.find((l) => l.lap === frame.lap)?.tyre_life_pct;
    view.laps.push({ lap: frame.lap, state: life == null ? mine : { ...mine, tyre_life_pct: life } });
  }
  const frame = past.at(-1);
  const mine = view.laps.at(-1);
  if (!frame || !mine) return view;
  view.lap = mine.lap;
  view.state = mine.state;
  view.energy = cont.game?.laps?.find((l) => l.lap === mine.lap) ?? null;

  const front = frame.drivers.find((d) => !d.retired && d.pos === mine.state.pos - 1);
  if (front) {
    view.ahead = { driver: front.driver, gap: Math.max(0, mine.state.cum_time_sec - front.cum_time_sec) };
  }
  // The car behind crosses later; use the last lap on which it already has.
  for (const f of [...past].reverse().slice(0, 2)) {
    const own = f.drivers.find((d) => d.driver === driver);
    const back = own && f.drivers.find((d) => !d.retired && d.pos === own.pos + 1);
    if (own && back && back.cum_time_sec <= now) {
      view.behind = { driver: back.driver, gap: Math.max(0, back.cum_time_sec - own.cum_time_sec) };
      break;
    }
  }

  if (timeSec != null && view.status === "running") {
    const last = cont.lap_frames.at(-1);
    const own = last?.drivers.find((d) => d.driver === driver);
    const winner = last?.drivers.find((d) => d.pos === 1);
    if (last?.lap === cont.total_laps && own && winner && !own.retired) {
      if (timeSec >= Math.max(own.cum_time_sec, winner.cum_time_sec)) {
        view.status = "flag";
        view.finishPos = own.pos;
      }
    }
  }
  return view;
}

/** Warnings already due that a later stop has not settled. */
export function visibleWarnings(
  warnings: GameWarning[] | undefined,
  view: GameView,
  canStop: boolean
): GameWarning[] {
  const now = view.lap;
  if (!warnings || now == null || view.status === "out") return [];
  const lastStop = view.laps.filter((l) => l.state.in_pit).at(-1)?.lap ?? 0;
  const open = warnings.filter((w) => {
    if (w.lap == null) return true;
    if (w.lap > now) return false;
    if (view.status === "flag") return w.code === "compound_rule_broken";
    // News of something that happened goes stale; a decision stays due until the next stop.
    const news = /^(forced_stop|fuel_|battery_|pit_order_ignored)/.test(w.code);
    return news ? now - w.lap < 3 : canStop && w.lap >= lastStop;
  });
  return open.filter((w, i) => open.findIndex((x) => x.code === w.code) === i);
}

// --- Odds -----------------------------------------------------------------------------------

/** Smaller changes than this do not matter to a reader, however many simulations ran. */
const SAME_PROB = 0.02;

/** Two standard errors of the difference between two simulated chances. */
export function probNoise(a: number, b: number, runs: number): number {
  return Math.max(SAME_PROB, 2 * Math.sqrt((a * (1 - a) + b * (1 - b)) / Math.max(1, runs)));
}

export type ChanceKey = "win_prob" | "podium_prob" | "points_prob";
export const CHANCES: ChanceKey[] = ["win_prob", "podium_prob", "points_prob"];

/** +1 better, -1 worse, 0 within the noise; null when either side is missing. */
export function chanceChange(before: GameOdds | null, after: GameOdds | null, key: ChanceKey): -1 | 0 | 1 | null {
  const a = before?.[key];
  const b = after?.[key];
  if (a == null || b == null) return null;
  if (Math.abs(b - a) < probNoise(a, b, after?.runs ?? 500)) return 0;
  return b > a ? 1 : -1;
}

/** The result this driver is racing for: the chance nearest to 50%. */
export function openChance(odds: GameOdds | null): ChanceKey {
  const known = CHANCES.filter((k) => odds?.[k] != null);
  const open = known.filter((k) => (odds?.[k] ?? 0) >= 0.02 && (odds?.[k] ?? 0) <= 0.98);
  const off = (k: ChanceKey) => Math.abs((odds?.[k] ?? 0) - 0.5);
  return (open.length ? open : known).sort((x, y) => off(x) - off(y))[0] ?? "points_prob";
}

/** The chance to tell an order's effect with: the open one, unless only another clearly moved. */
export function toldChance(before: GameOdds | null, after: GameOdds | null): ChanceKey {
  const open = openChance(before ?? after);
  if (chanceChange(before, after, open)) return open;
  return CHANCES.find((k) => chanceChange(before, after, k)) ?? open;
}

// --- What each order did --------------------------------------------------------------------

export interface GameLogEntry {
  order: GameOrder;
  after: GameOdds | null;
  /** The same race from the same lap without this order. Undefined while it is being worked out. */
  before: GameOdds | null | undefined;
}

export interface GameSession {
  start: GameOdds | null;
  orders: GameOrder[];
  entries: GameLogEntry[];
}

// Survives leaving the Race Center tab, like the Strategy Lab drafts.
const sessions = new Map<string, GameSession>();

export function gameSession(request: ContinuationRequest, driver: string): GameSession {
  const { game: _game, monte_carlo_runs: _runs, ...race } = request;
  const key = JSON.stringify([driver, race]);
  let session = sessions.get(key);
  if (!session) sessions.set(key, (session = { start: null, orders: [], entries: [] }));
  return session;
}

/** The order log and the odds at the start, as text that survives a page reload. */
export function packSession(request: ContinuationRequest, driver: string): GameSession {
  const session = gameSession(request, driver);
  // A comparison still being worked out is lost with the page
  return { ...session, entries: session.entries.map((e) => ({ ...e, before: e.before ?? null })) };
}

export function unpackSession(request: ContinuationRequest, driver: string, saved: GameSession): void {
  Object.assign(gameSession(request, driver), saved);
}

/**
 * Takes in a new answer. Returns the entry whose effect is still open with the request that
 * settles it: the current one minus the new order. Comparing with the odds shown before would
 * credit the order with everything that happened on the laps in between.
 */
export function recordAnswer(
  session: GameSession,
  request: ContinuationRequest,
  cont: ContinuationResponse
): { entry: GameLogEntry; request: ContinuationRequest } | null {
  const MODES = ["pace", "fuel", "battery", "pit_compound"] as const;
  const orders = request.game?.orders ?? [];
  const odds = cont.game?.odds ?? null;
  if (orders.length === 0) {
    // A quiet refresh also has no orders; the result is judged against the odds at the start.
    if (odds && (!session.start || odds.from_lap === cont.from_lap)) session.start = odds;
    session.orders = [];
    session.entries = [];
    return null;
  }
  const same = (a: GameOrder | undefined, b: GameOrder) =>
    a?.lap === b.lap && MODES.every((k) => (a[k] ?? null) === (b[k] ?? null));
  const order = orders[orders.length - 1];
  const old = session.orders.find((o) => o.lap === order.lap);
  let entry = session.entries.at(-1);
  if (orders.length !== session.orders.length || !same(session.orders.at(-1), order)) {
    const without = [...orders.slice(0, -1), ...(old ? [old] : [])];
    entry = {
      // Only what was new: a stop added to a lap that already had a pace order is its own entry
      order: {
        lap: order.lap,
        pace: old?.pace === order.pace ? null : order.pace,
        fuel: old?.fuel === order.fuel ? null : order.fuel,
        battery: old?.battery === order.battery ? null : order.battery,
        pit_compound: old?.pit_compound === order.pit_compound ? null : order.pit_compound,
      },
      after: odds,
      before: undefined,
    };
    session.entries = [...session.entries.filter((e) => e.order.lap <= order.lap), entry];
    session.orders = orders;
    if (!odds) {
      entry.before = null;
      return null;
    }
    return { entry, request: { ...request, game: { ...request.game, orders: without } } };
  }
  return null;
}
