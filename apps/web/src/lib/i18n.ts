"use client";

import { useRaceStore, type AppLocale } from "@/store/useRaceStore";

const COMPASS_TR = ["K", "KD", "D", "GD", "G", "GB", "B", "KB"] as const;
const COMPASS_EN = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"] as const;

export function compassDir(deg: number | null | undefined, locale: AppLocale): string {
  if (deg == null || !Number.isFinite(deg)) return "--";
  const norm = ((deg % 360) + 360) % 360;
  const table = locale === "en" ? COMPASS_EN : COMPASS_TR;
  return `${table[Math.round(norm / 45) % 8]} ${Math.round(norm)}°`;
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
