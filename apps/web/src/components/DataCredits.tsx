"use client";

import { useI18n } from "@/lib/i18n";

const SOURCES = {
  openf1: { name: "OpenF1", url: "https://openf1.org/", license: "CC BY-NC-SA 4.0", terms: "https://creativecommons.org/licenses/by-nc-sa/4.0/" },
  openmeteo: { name: "Open-Meteo", url: "https://open-meteo.com/", license: "CC BY 4.0", terms: "https://creativecommons.org/licenses/by/4.0/" },
  fastf1: { name: "FastF1", url: "https://github.com/theOehrly/Fast-F1", license: "MIT", terms: "https://github.com/theOehrly/Fast-F1/blob/master/LICENSE" },
  datasets: { name: "toUpperCase78/formula1-datasets", url: "https://github.com/toUpperCase78/formula1-datasets", license: "GPL-3.0", terms: "https://www.gnu.org/licenses/gpl-3.0.html" },
} as const;

type SourceId = keyof typeof SOURCES;

function Outside({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noreferrer" className="underline decoration-white/30 hover:text-white">
      {children}
    </a>
  );
}

/** One line next to the data it belongs to. */
export function SourceCredit({ source, note }: { source: SourceId; note?: string }) {
  const { pick } = useI18n();
  const s = SOURCES[source];
  return (
    <p className="text-[10px] text-slate-400">
      {pick("Kaynak", "Source")}: <Outside href={s.url}>{s.name}</Outside> (
      <Outside href={s.terms}>{s.license}</Outside>){note ? ` · ${note}` : ""}
    </p>
  );
}

/** Every source with its licence, and the notice about the trademarks. */
export function DataSources() {
  const { pick } = useI18n();
  const use: Record<SourceId, string> = {
    openf1: pick(
      "indirilen yarışlar ve canlı veri; yalnızca ticari olmayan kullanım",
      "downloaded races and live data; non-commercial use only"
    ),
    openmeteo: pick(
      "hava radarı (ECMWF ERA5); ücretsiz API yalnızca ticari olmayan kullanım için",
      "weather radar (ECMWF ERA5); the free API is for non-commercial use only"
    ),
    fastf1: pick("geçmiş yarışların zamanları ve telemetrisi", "timing and telemetry of past races"),
    datasets: pick("sezon takvimleri, sonuçlar ve puan durumu", "season calendars, results and standings"),
  };
  return (
    <details className="rounded-xl bg-[#0B0E14] border border-white/10 px-3 py-2 text-[11px] text-slate-300">
      <summary className="cursor-pointer font-bold text-slate-200">
        {pick("Veri kaynakları ve lisanslar", "Data sources and licences")}
      </summary>
      <ul className="mt-2 space-y-1.5">
        {(Object.keys(SOURCES) as SourceId[]).map((id) => (
          <li key={id}>
            <Outside href={SOURCES[id].url}>{SOURCES[id].name}</Outside> (
            <Outside href={SOURCES[id].terms}>{SOURCES[id].license}</Outside>): {use[id]}
          </li>
        ))}
      </ul>
      <p className="mt-2 text-slate-400">
        {pick(
          "Uygulama bu verileri işler ve değiştirir: eksik konumları hesaplar, hava ızgarasını yumuşatır, sonuçları simüle eder.",
          "The app processes and changes this data: it works out missing positions, smooths the weather grid and simulates results."
        )}
      </p>
      <p className="mt-2 text-slate-400">
        {pick(
          "Resmî olmayan, bağımsız bir projedir. Formula One Licensing B.V., FIA veya takımlarla bağlantısı yoktur. F1 ve Formula 1, Formula One Licensing B.V. markalarıdır.",
          "An unofficial, independent project, not affiliated with Formula One Licensing B.V., the FIA or any team. F1 and Formula 1 are trademarks of Formula One Licensing B.V."
        )}
      </p>
    </details>
  );
}
