"use client";

import { Radio, Volume2, VolumeX } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useI18n } from "@/lib/i18n";
import type {
  ContinuationDriverLapState,
  ContinuationFlagType,
  WeatherSample,
} from "@/types/api";

interface PitWallRadioBarProps {
  selectedDriver: string;
  currentLap: number;
  totalLaps: number;
  weather: WeatherSample | null;
  activeFlag: ContinuationFlagType | null;
  activeFlagCause: string | null;
  driverState: ContinuationDriverLapState | null;
  rejoinInfo: { isCleanAir: boolean; nearestRival: string | null } | null;
}

export function PitWallRadioBar({
  selectedDriver,
  currentLap,
  totalLaps,
  weather,
  activeFlag,
  activeFlagCause,
  driverState,
  rejoinInfo,
}: PitWallRadioBarProps) {
  const { isEn, pick } = useI18n();
  const [ttsEnabled, setTtsEnabled] = useState(false);
  const lastSpokenRef = useRef<string>("");

  const message = useMemo<{ level: "info" | "warn" | "critical"; text: string }>(() => {
    if (activeFlag === "RED") {
      return {
        level: "critical",
        text: isEn
          ? `Box ${selectedDriver}! Red Flag active — free tyre change window.${activeFlagCause ? ` (${activeFlagCause})` : ""}`
          : `${selectedDriver} kutuya! Kırmızı bayrak aktif — ücretsiz lastik değişimi fırsatı.${activeFlagCause ? ` (${activeFlagCause})` : ""}`,
      };
    }
    if (activeFlag === "SC" || activeFlag === "VSC") {
      const label = activeFlag === "SC" ? pick("Güvenlik Aracı", "Safety Car") : "VSC";
      return {
        level: "critical",
        text: isEn
          ? `${label} deployed! Discounted pit window open for ${selectedDriver}${rejoinInfo?.isCleanAir ? " — clean air rejoin." : rejoinInfo?.nearestRival ? ` — near ${rejoinInfo.nearestRival}.` : "."}`
          : `${label} çıktı! ${selectedDriver} için ucuz pit penceresi açık${rejoinInfo?.isCleanAir ? " — çıkış temiz hava." : rejoinInfo?.nearestRival ? ` — ${rejoinInfo.nearestRival} yakını.` : "."}`,
      };
    }
    if (weather?.rainfall) {
      return {
        level: "warn",
        text: pick(
          "Pistte yağış algılandı! Intermediate / Wet geçiş penceresini takip et.",
          "Rain detected on track! Monitor Intermediate / Wet crossover window."
        ),
      };
    }
    if (driverState && !driverState.retired && driverState.tyre_life_pct <= 28 && currentLap < totalLaps - 2) {
      return {
        level: "warn",
        text: isEn
          ? `${selectedDriver} tyre life critical (${driverState.tyre_life_pct.toFixed(0)}%). Pit call advised${rejoinInfo?.isCleanAir ? " — clean air rejoin!" : rejoinInfo?.nearestRival ? ` (${rejoinInfo.nearestRival} traffic!)` : "."}`
          : `${selectedDriver} lastik ömrü kritik (%${driverState.tyre_life_pct.toFixed(0)}). Pit çağrısı önerilir${rejoinInfo?.isCleanAir ? " — çıkış temiz hava!" : rejoinInfo?.nearestRival ? ` (${rejoinInfo.nearestRival} trafiği!)` : "."}`,
      };
    }
    if (rejoinInfo) {
      return {
        level: "info",
        text: isEn
          ? (rejoinInfo.isCleanAir
              ? `L${currentLap} pit rejoin: ${selectedDriver} returns into clean air.`
              : `L${currentLap} pit rejoin: ${selectedDriver} risks traffic near ${rejoinInfo.nearestRival ?? "rival"}.`)
          : (rejoinInfo.isCleanAir
              ? `T${currentLap} pit çıkışı: ${selectedDriver} temiz havada piste döner.`
              : `T${currentLap} pit çıkışı: ${selectedDriver}, ${rejoinInfo.nearestRival ?? "rakip"} trafiğine düşebilir.`),
      };
    }
    return {
      level: "info",
      text: isEn
        ? `L${currentLap}/${totalLaps} • Monitoring ${selectedDriver} telemetry & pit window.`
        : `T${currentLap}/${totalLaps} • ${selectedDriver} telemetri ve pit penceresi izleniyor.`,
    };
  }, [activeFlag, activeFlagCause, weather?.rainfall, driverState, rejoinInfo, selectedDriver, currentLap, totalLaps, isEn, pick]);

  useEffect(() => {
    if (!ttsEnabled || typeof window === "undefined" || !("speechSynthesis" in window)) return;
    if (message.level === "info") return;
    if (lastSpokenRef.current === message.text) return;
    lastSpokenRef.current = message.text;
    try {
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(message.text);
      utter.lang = isEn ? "en-US" : "tr-TR";
      utter.rate = 1.05;
      window.speechSynthesis.speak(utter);
    } catch {
      // ignore unsupported TTS voices
    }
  }, [message, ttsEnabled, isEn]);

  const tone =
    message.level === "critical"
      ? "bg-red-950/90 border-red-500/60 text-red-100"
      : message.level === "warn"
      ? "bg-amber-950/90 border-amber-400/50 text-amber-100"
      : "bg-[#0F131C]/90 border-white/15 text-slate-200";

  return (
    <div
      className={`flex items-center gap-2 px-3 py-1 rounded-full border backdrop-blur-md shadow-lg text-[10px] max-w-[460px] ${tone}`}
    >
      <Radio className={`w-3 h-3 shrink-0 ${message.level === "critical" ? "text-red-400 animate-pulse" : message.level === "warn" ? "text-amber-300" : "text-sky-400"}`} />
      <span className="truncate font-medium">{message.text}</span>
      <button
        type="button"
        onClick={() => {
          setTtsEnabled((v) => !v);
          if (typeof window !== "undefined" && "speechSynthesis" in window) {
            window.speechSynthesis.cancel();
          }
        }}
        className={`ml-1 p-1 rounded-full shrink-0 transition ${
          ttsEnabled ? "bg-emerald-500/30 text-emerald-200" : "bg-white/10 text-slate-400 hover:text-white"
        }`}
        title={
          ttsEnabled
            ? pick("Sesli Mühendis Radyosunu Kapat", "Mute Engineer Voice Radio")
            : pick(
                "Sesli Mühendis Radyosunu Aç (Türkçe TTS)",
                "Enable Engineer Voice Radio (English TTS)"
              )
        }
      >
        {ttsEnabled ? <Volume2 className="w-3 h-3" /> : <VolumeX className="w-3 h-3" />}
      </button>
    </div>
  );
}
