"use client";

import { useRaceStore, type AppLocale } from "@/store/useRaceStore";

const COMPASS_TR = ["K", "KD", "D", "GD", "G", "GB", "B", "KB"] as const;
const COMPASS_EN = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"] as const;

const WMO_EN: Record<number, string> = {
  0: "Clear",
  1: "Mostly Clear",
  2: "Partly Cloudy",
  3: "Overcast",
  45: "Fog",
  48: "Rime Fog",
  51: "Light Drizzle",
  53: "Moderate Drizzle",
  55: "Dense Drizzle",
  56: "Freezing Drizzle",
  57: "Heavy Freezing Drizzle",
  61: "Light Rain",
  63: "Moderate Rain",
  65: "Heavy Rain",
  66: "Freezing Rain",
  67: "Heavy Freezing Rain",
  71: "Light Snow",
  73: "Moderate Snow",
  75: "Heavy Snow",
  77: "Snow Grains",
  80: "Light Showers",
  81: "Moderate Showers",
  82: "Heavy Showers",
  85: "Light Snow Showers",
  86: "Heavy Snow Showers",
  95: "Thunderstorm",
  96: "Hail Storm",
  99: "Severe Hail Storm",
};

export function compassDir(deg: number | null | undefined, locale: AppLocale): string {
  if (deg == null || !Number.isFinite(deg)) return "--";
  const norm = ((deg % 360) + 360) % 360;
  const table = locale === "en" ? COMPASS_EN : COMPASS_TR;
  return `${table[Math.round(norm / 45) % 8]} ${Math.round(norm)}°`;
}

export function wmoConditionLabel(
  code: number | null | undefined,
  fallbackTr: string | undefined,
  locale: AppLocale
): string {
  if (locale === "en" && code != null && WMO_EN[code]) {
    return WMO_EN[code];
  }
  return fallbackTr || (locale === "en" ? "Cloudy" : "Bulutlu");
}

export function lapTag(lap: number | string, locale: AppLocale): string {
  return `${locale === "en" ? "L" : "T"}${lap}`;
}

export function fmtPct(value: number, decimals: number, locale: AppLocale): string {
  return locale === "en" ? `${value.toFixed(decimals)}%` : `%${value.toFixed(decimals)}`;
}

export function formatDateLocalized(iso: string | undefined, locale: AppLocale): string {
  if (!iso) return "";
  if (locale === "en") return iso;
  const parts = iso.split("-");
  if (parts.length !== 3) return iso;
  return `${parts[2]}.${parts[1]}.${parts[0]}`;
}

export function useI18n() {
  const locale = useRaceStore((s) => s.locale);
  const setLocale = useRaceStore((s) => s.setLocale);
  const isEn = locale === "en";
  const pick = (tr: string, en: string): string => (isEn ? en : tr);
  const boundLapTag = (lap: number | string): string => lapTag(lap, locale);
  const boundFmtPct = (value: number, decimals = 1): string => fmtPct(value, decimals, locale);
  return { locale, setLocale, isEn, pick, lapTag: boundLapTag, fmtPct: boundFmtPct };
}
