import { f1Api } from "@/lib/api";
import { useRaceStore } from "@/store/useRaceStore";

const POLL_MS = 2000;
const MAX_POLLS = 150;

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
  const fail = (reason: string) => setImportState({ phase: "failed", label, reason });

  setImportState({ phase: "running", label, sessionKey, startedAt: Date.now() });
  try {
    const job = await f1Api.startOpenF1Ingest(sessionKey, telemetryMinutes);
    let missed = 0;
    for (let i = 0; i < MAX_POLLS; i++) {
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
        fail(st.error ?? say("Bilinmeyen hata", "Unknown error"));
        return;
      }
    }
    fail(
      say(
        "5 dakikada bitmedi. Arka planda sürüyor olabilir; biraz sonra sayfayı yenile.",
        "Not finished after 5 minutes. It may still be running; reload the page in a while."
      )
    );
  } catch (err) {
    fail(err instanceof Error ? err.message : say("API yanıt vermedi", "The API did not answer"));
  }
}
