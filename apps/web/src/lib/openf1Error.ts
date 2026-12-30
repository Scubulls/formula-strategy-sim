import { ApiError } from "@/lib/api";

/** Why OpenF1 did not answer; the codes come from the API. */
export type OpenF1ErrorCode = "openf1_restricted" | "openf1_unavailable" | "openf1_no_data";

export interface OpenF1Problem {
  code: string | null;
  /** The technical reason, for problems without a sentence of their own. */
  message: string;
}

export function openF1Problem(err: unknown): OpenF1Problem {
  const detail = err instanceof ApiError ? err.detail : null;
  if (typeof detail === "object" && detail !== null) {
    const { code, message } = detail as { code?: unknown; message?: unknown };
    if (typeof code === "string") {
      return { code, message: typeof message === "string" ? message : "" };
    }
  }
  return { code: null, message: err instanceof Error ? err.message : "" };
}

export function openF1ErrorText(
  { code, message }: OpenF1Problem,
  pick: (tr: string, en: string) => string
): string {
  switch (code) {
    case "openf1_restricted":
      return pick(
        "OpenF1 şu an ücretsiz erişime kapalı. Bu, bir F1 seansı sürerken olur: anlık veri ücretli hesap istiyor. Seans bitince yeniden dene. İndirilmiş yarışlar çalışmaya devam eder.",
        "OpenF1 is closed to free access right now. This happens while an F1 session is running: real-time data needs a paid account. Try again once the session is over. Downloaded races keep working."
      );
    case "openf1_unavailable":
      return pick(
        "OpenF1'e ulaşılamıyor. İnternet bağlantını kontrol et ya da biraz sonra yeniden dene.",
        "OpenF1 cannot be reached. Check your internet connection or try again in a while."
      );
    case "openf1_no_data":
      return pick(
        "OpenF1'de bu yarışın tur verisi yok. Yarış yeni bittiyse birkaç saat sonra yeniden dene.",
        "OpenF1 has no lap data for this race. If it has only just finished, try again in a few hours."
      );
    default:
      return message || pick("Bilinmeyen hata", "Unknown error");
  }
}
