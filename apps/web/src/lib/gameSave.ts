import { packSession, unpackSession, type GameSession } from "@/lib/gameMode";
import type { ContinuationRequest } from "@/types/api";

/**
 * A running game, kept for this browser tab so that a page reload does not end it. The engine
 * gives the same race for the same request, so the request and the clock are enough.
 */
export interface SavedGame {
  request: ContinuationRequest;
  timeSec: number;
  reachedSec: number;
  session: GameSession;
}

const KEY = "f1sim_running_game";

export function saveGame(request: ContinuationRequest, timeSec: number, reachedSec: number): void {
  try {
    const session = packSession(request, request.game?.driver ?? "");
    sessionStorage.setItem(KEY, JSON.stringify({ request, timeSec, reachedSec, session }));
  } catch {
    // Without storage a reload ends the game, as it always did
  }
}

export function readSavedGame(raceId: string): SavedGame | null {
  try {
    const saved = JSON.parse(sessionStorage.getItem(KEY) ?? "null") as SavedGame | null;
    if (!saved?.request?.game?.driver || saved.request.race_id !== raceId) return null;
    if (!Number.isFinite(saved.timeSec) || !Number.isFinite(saved.reachedSec)) return null;
    unpackSession(saved.request, saved.request.game.driver, saved.session);
    return saved;
  } catch {
    return null;
  }
}

export function forgetGame(): void {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    // nothing was saved
  }
}
