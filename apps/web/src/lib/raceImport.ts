import { f1Api } from "@/lib/api";
import { openF1Problem } from "@/lib/openf1Error";
import { useRaceStore } from "@/store/useRaceStore";

const POLL_MS = 1000;
/** Rate limits can hold a download up for minutes; without any step for this long it is stuck. */
const STALLED_MS = 5 * 60_000;

interface ImportOptions {
  sessionKey: number;
  label: string;
  telemetryMinutes: number;
  /** Open the race when it is ready, unless the user has gone elsewhere meanwhile. */
  autoOpen: boolean;
}

export function openImportedRace(raceId: string): void {
  const store = useRaceStore.getState();
  store.setImportState(null);
  store.setRaceId(raceId);
  store.setRaceCenterMode("replay");
  store.setActiveTab("tracker");
}

/** Downloads one race. Progress and errors go to the store; the top bar shows them on every tab. */
export async function importRace({
  sessionKey,
  label,
  telemetryMinutes,
  autoOpen,
}: ImportOptions): Promise<void> {
  const before = useRaceStore.getState();
  if (before.importState?.phase === "running") return;
  const { setImportState } = before;
  const say = (tr: string, en: string) => (useRaceStore.getState().locale === "en" ? en : tr);
  const fail = (message: string, code: string | null = null) =>
    setImportState({ phase: "failed", label, problem: { code, message } });

  setImportState({ phase: "running", label, sessionKey, progress: null, elapsedSec: 0 });
  try {
    const job = await f1Api.startOpenF1Ingest(sessionKey, telemetryMinutes);
    let missed = 0;
    let lastStep = "";
    let lastStepAt = Date.now();
    while (Date.now() - lastStepAt < STALLED_MS) {
      await new Promise((r) => setTimeout(r, POLL_MS));
      let st;
      try {
        st = await f1Api.getIngestStatus(job.job_id);
        missed = 0;
      } catch (err) {
        if (++missed >= 3) throw err;
        continue;
      }
      if (st.status === "completed" && st.race_id) {
        const now = useRaceStore.getState();
        now.bumpRacesVersion();
        if (autoOpen && now.raceId === before.raceId && now.activeTab === before.activeTab) {
          openImportedRace(st.race_id);
        } else {
          setImportState({ phase: "ready", label, raceId: st.race_id });
        }
        return;
      }
      if (st.status === "failed") {
        fail(st.error ?? "", st.error_code);
        return;
      }
      const step = JSON.stringify(st.progress);
      if (step !== lastStep) {
        lastStep = step;
        lastStepAt = Date.now();
      }
      setImportState({
        phase: "running",
        label,
        sessionKey,
        progress: st.progress,
        elapsedSec: st.elapsed_sec,
      });
    }
    fail(
      say(
        "5 dakikadır ilerlemiyor. Arka planda sürüyor olabilir; biraz sonra sayfayı yenile.",
        "No progress for 5 minutes. It may still be running; reload the page in a while."
      )
    );
  } catch (err) {
    const { code, message } = openF1Problem(err);
    fail(message || say("API yanıt vermedi", "The API did not answer"), code);
  }
}
