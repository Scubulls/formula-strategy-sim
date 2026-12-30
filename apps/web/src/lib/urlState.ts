import type { AppTab } from "@/store/useRaceStore";

const TABS: readonly AppTab[] = [
  "tracker",
  "story",
  "battle",
  "strategy",
  "seasons",
  "destructors",
  "validation",
];

export interface UrlState {
  race?: string;
  tab?: AppTab;
  driver?: string;
  lap?: number;
}

/** Reads the shared view from the address bar; anything malformed is ignored. */
export function readUrlState(search: string): UrlState {
  const qs = new URLSearchParams(search);
  const out: UrlState = {};
  const race = qs.get("race");
  if (race && /^[A-Za-z0-9_-]{1,80}$/.test(race)) out.race = race;
  const tab = TABS.find((t) => t === qs.get("tab"));
  if (tab) out.tab = tab;
  const driver = qs.get("driver")?.toUpperCase();
  if (driver && /^[A-Z]{3}$/.test(driver)) out.driver = driver;
  const lap = Number(qs.get("lap"));
  if (Number.isInteger(lap) && lap >= 1 && lap <= 200) out.lap = lap;
  return out;
}

export function writeUrlState(state: Required<UrlState>): void {
  const url = new URL(window.location.href);
  for (const [key, value] of Object.entries(state)) url.searchParams.set(key, String(value));
  if (url.href !== window.location.href) {
    window.history.replaceState(window.history.state, "", url);
  }
}
