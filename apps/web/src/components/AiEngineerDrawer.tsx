"use client";

import { Bot, Eye, Loader2, RefreshCw, Send, Settings, Sparkles, Wrench, X } from "lucide-react";
import { memo, useCallback, useEffect, useRef, useState } from "react";
import { f1Api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useRaceStore } from "@/store/useRaceStore";
import type { ChatMetric, GameChatContext, OllamaHealth, SimulationResponse, ToolCallAudit } from "@/types/api";

interface AiEngineerDrawerProps {
  aiHealth: OllamaHealth | null;
  /** Set while a game is running. */
  game: GameChatContext | null;
}

interface UiMessage {
  role: "user" | "assistant";
  content: string;
  mode?: string;
  problem?: string | null;
  metrics?: ChatMetric[];
  toolCalls?: ToolCallAudit[];
  sim?: SimulationResponse | null;
}

export const AiEngineerDrawer = memo(function AiEngineerDrawer({ aiHealth, game }: AiEngineerDrawerProps) {
  const {
    raceId,
    selectedDriver,
    activeTab,
    aiDrawerOpen,
    setAiDrawerOpen,
    setSettingsOpen,
    setActiveSimulation,
    setGhostEnabled,
    setActiveTab,
  } = useRaceStore();
  const { locale, pick } = useI18n();

  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [messages, setMessages] = useState<UiMessage[]>([]);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [suggestionsSource, setSuggestionsSource] = useState<string>("deterministic_offline");
  const [suggestionsModel, setSuggestionsModel] = useState<string>("");
  const [loadingSuggestions, setLoadingSuggestions] = useState(false);
  // Changes several times a second, so requests read the latest one instead of depending on it
  const gameRef = useRef(game);
  gameRef.current = game;
  const inGame = game != null;

  // What was said about the real race must not reach the game, nor the other way round
  useEffect(() => setMessages([]), [raceId, inGame]);

  const loadSuggestions = useCallback(
    async (
      historyOverride?: Array<{ role: string; content: string }>,
      forceRefresh = false
    ) => {
      setLoadingSuggestions(true);
      try {
        const res = await f1Api.getAiSuggestions({
          race_id: raceId,
          language: locale,
          selected_driver: selectedDriver,
          active_tab: activeTab,
          history: historyOverride ?? [],
          force_refresh: forceRefresh,
          game: gameRef.current ?? undefined,
        });
        setSuggestions(res.suggestions);
        setSuggestionsSource(res.source);
        setSuggestionsModel(res.model);
      } catch {
        // Keep previous chips quietly on transient errors
      } finally {
        setLoadingSuggestions(false);
      }
    },
    [raceId, locale, selectedDriver, activeTab]
  );

  // Fetch fresh race-aware suggestions whenever drawer opens or context changes
  useEffect(() => {
    if (!aiDrawerOpen) return;
    let cancelled = false;
    setLoadingSuggestions(true);
    f1Api
      .getAiSuggestions({
        race_id: raceId,
        language: locale,
        selected_driver: selectedDriver,
        active_tab: activeTab,
        history: messages.slice(-4).map((m) => ({ role: m.role, content: m.content })),
        game: gameRef.current ?? undefined,
      })
      .then((res) => {
        if (!cancelled) {
          setSuggestions(res.suggestions);
          setSuggestionsSource(res.source);
          setSuggestionsModel(res.model);
        }
      })
      .catch(() => null)
      .finally(() => {
        if (!cancelled) setLoadingSuggestions(false);
      });
    return () => {
      cancelled = true;
    };
  }, [aiDrawerOpen, raceId, locale, selectedDriver, activeTab, inGame]);

  if (!aiDrawerOpen) return null;

  const welcomeMsg: UiMessage = {
    role: "assistant",
    content: pick(
      "Merhaba, pit duvarı hazır. Bir pilotun stratejisini, hava durumunu, hasar maliyetini veya yarış kıyası sorabilirsin; tüm yanıtlar gerçek simülasyon ve veri araçlarıyla hesaplanır.",
      "Pit wall ready. Ask about driver comparisons, optimal strategy, weather radar, crash costs, or what-if simulations; every answer is grounded in verified telemetry and simulation data."
    ),
  };
  const visibleMessages = messages.length > 0 ? messages : [welcomeMsg];
  const isConnected = Boolean(aiHealth?.available && aiHealth.model_installed);
  const isAiGenerated = suggestionsSource === "ollama" || suggestionsSource === "openai_compatible";

  const sendMessage = async (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || sending) return;
    setInput("");
    const userMsg: UiMessage = { role: "user", content: trimmed };
    const nextHistory = [...messages, userMsg];
    setMessages(nextHistory);
    setSending(true);
    try {
      const historyPayload = messages.map((m) => ({ role: m.role, content: m.content }));
      const resp = await f1Api.chatAi({
        race_id: raceId,
        message: trimmed,
        history: historyPayload,
        language: locale,
        selected_driver: selectedDriver,
        game: gameRef.current ?? undefined,
      });
      const assistantMsg: UiMessage = {
        role: "assistant",
        content: resp.reply,
        mode: resp.mode,
        problem: resp.model_problem,
        metrics: resp.metrics,
        toolCalls: resp.tool_calls,
        sim: resp.attached_simulation,
      };
      const updatedMsgs = [...nextHistory, assistantMsg];
      setMessages(updatedMsgs);

      // Ask local AI for fresh contextual follow-up suggestions
      loadSuggestions(
        updatedMsgs.slice(-4).map((m) => ({ role: m.role, content: m.content })),
        true
      );
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: `${pick("Bir hata oluştu", "Error")}: ${err instanceof Error ? err.message : pick("istek başarısız", "request failed")}`,
        },
      ]);
    } finally {
      setSending(false);
    }
  };

  return (
    <aside className="fixed top-14 right-0 bottom-0 w-full max-w-[400px] bg-[#111622]/95 backdrop-blur-xl border-l border-white/15 shadow-2xl z-40 flex flex-col">
      {/* Header */}
      <div className="p-4 border-b border-white/10 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <div className="w-9 h-9 rounded-full bg-[#E10600]/20 border border-[#E10600]/50 flex items-center justify-center text-[#E10600]">
            <Bot className="w-5 h-5" />
          </div>
          <div>
            <div className="text-sm font-bold tracking-wider uppercase">
              {pick("AI Yarış Mühendisi", "AI Race Engineer")}
            </div>
            <div className="text-[10px] font-mono flex items-center gap-1.5 text-slate-400">
              <span
                className={`w-1.5 h-1.5 rounded-full ${
                  isConnected ? "bg-emerald-400" : "bg-amber-400"
                }`}
              />
              {isConnected
                ? `${pick("Bağlı", "Connected")}: ${aiHealth?.model}`
                : pick("Çevrimdışı Hesap Modu", "Offline Compute Mode")}
            </div>
          </div>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setSettingsOpen(true)}
            className="px-2 py-1 rounded bg-white/10 hover:bg-white/20 text-[10px] font-bold text-slate-200 flex items-center gap-1"
            title={pick("AI Modelini Bağla", "Connect an AI Model")}
          >
            <Settings className="w-3 h-3" /> {pick("Bağla", "Connect")}
          </button>
          <button
            type="button"
            onClick={() => setAiDrawerOpen(false)}
            className="p-1.5 rounded hover:bg-white/10 text-slate-300"
            aria-label={pick("Kapat", "Close")}
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Dynamic Local-AI Managed Quick Suggestions */}
      <div className="p-3 border-b border-white/10 space-y-2">
        <div className="flex items-center justify-between text-[9.5px]">
          <span className="font-bold uppercase tracking-wider text-slate-400 flex items-center gap-1">
            <Sparkles className={`w-3 h-3 ${isAiGenerated ? "text-emerald-400" : "text-amber-400"}`} />
            {pick("AI Önerileri", "AI Suggestions")}
            {isAiGenerated && suggestionsModel && (
              <span className="font-mono font-normal text-emerald-300/90 truncate max-w-[165px]">
                • {suggestionsModel.split("/").pop()}
              </span>
            )}
          </span>
          {!aiHealth?.cloud && <button
            type="button"
            disabled={loadingSuggestions}
            onClick={() =>
              loadSuggestions(
                messages.slice(-4).map((m) => ({ role: m.role, content: m.content })),
                true
              )
            }
            className="p-1 rounded hover:bg-white/10 text-slate-400 hover:text-white disabled:opacity-40"
            title={pick("Lokal AI'dan yeni öneriler üret", "Generate fresh suggestions from Local AI")}
          >
            <RefreshCw className={`w-3 h-3 ${loadingSuggestions ? "animate-spin" : ""}`} />
          </button>}
        </div>

        <div className="flex flex-wrap gap-1.5">
          {loadingSuggestions && suggestions.length === 0 ? (
            <span className="text-[10px] text-slate-500 flex items-center gap-1.5 py-1">
              <Loader2 className="w-3 h-3 animate-spin" />
              {pick("Lokal AI öneri hazırlıyor...", "Local AI is generating suggestions...")}
            </span>
          ) : (
            suggestions.map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => sendMessage(q)}
                className="text-[10px] px-2.5 py-1 rounded-full bg-white/[0.06] hover:bg-[#E10600]/30 border border-white/10 text-slate-200 transition-colors text-left"
              >
                {q}
              </button>
            ))
          )}
        </div>
      </div>

      {/* Clean Messages */}
      <div className="flex-1 overflow-y-auto p-4 space-y-3">
        {visibleMessages.map((m, idx) => (
          <div
            key={idx}
            className={`rounded-xl p-3.5 text-xs leading-relaxed whitespace-pre-line ${
              m.role === "user"
                ? "bg-[#E10600]/25 border border-[#E10600]/40 ml-8 text-white"
                : "bg-[#0B0E14] border border-white/10 mr-3 text-slate-200 space-y-2.5"
            }`}
          >
            <div>{m.content}</div>

            {(isConnected || m.problem) && m.mode === "deterministic_offline" && (
              <div className="text-[10px] text-amber-300">
                {m.problem && <>{m.problem} </>}
                {pick(
                  "Bu cevap modelden değil, uygulamanın kendi hesabından.",
                  "This answer comes from the app's own calculation, not from the model."
                )}
              </div>
            )}

            {/* Clean Structured Metric Pills */}
            {m.metrics && m.metrics.length > 0 && (
              <div className="grid grid-cols-2 gap-1.5">
                {m.metrics.map((met, mIdx) => (
                  <div
                    key={mIdx}
                    className={`rounded-lg px-2.5 py-1.5 border ${
                      met.tone === "good"
                        ? "bg-emerald-500/10 border-emerald-500/30"
                        : met.tone === "warn"
                        ? "bg-amber-500/10 border-amber-500/30"
                        : "bg-white/[0.04] border-white/10"
                    }`}
                  >
                    <div className="text-[9px] text-slate-400 uppercase">{met.label}</div>
                    <div className="text-xs font-mono f1-tabular font-bold text-white">
                      {met.value}
                    </div>
                  </div>
                ))}
              </div>
            )}

            {m.sim && (
              <button
                type="button"
                onClick={() => {
                  setActiveSimulation(m.sim ?? null);
                  setGhostEnabled(true);
                  setActiveTab("strategy");
                  setAiDrawerOpen(false);
                }}
                className="w-full py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] font-bold flex items-center justify-center gap-1.5"
              >
                <Eye className="w-3.5 h-3.5" /> {pick("Strateji Lab'de Aç", "Open in Strategy Lab")}
              </button>
            )}

            {m.toolCalls && m.toolCalls.length > 0 && (
              <details className="text-[10px] text-slate-400">
                <summary className="cursor-pointer hover:text-slate-200 flex items-center gap-1">
                  <Wrench className="w-3 h-3" /> {pick("Hesaplama detayı", "Tool details")} ({m.toolCalls.length})
                </summary>
                <div className="mt-1 space-y-0.5 pl-4 font-mono text-sky-300">
                  {m.toolCalls.map((tc, tIdx) => (
                    <div key={tIdx}>
                      {tc.name}: {tc.summary}
                    </div>
                  ))}
                </div>
              </details>
            )}
          </div>
        ))}

        {sending && (
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <Loader2 className="w-4 h-4 animate-spin text-[#E10600]" />
            {pick("Hesaplanıyor...", "Computing...")}
          </div>
        )}
      </div>

      {/* Input */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          sendMessage(input);
        }}
        className="p-3 border-t border-white/10 flex items-center gap-2"
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={pick(
            "Örn: LEC 39. turda Soft taksaydı?",
            "e.g. What if LEC pitted for Soft on lap 39?"
          )}
          className="flex-1 bg-[#0B0E14] border border-white/15 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-[#E10600]"
        />
        <button
          type="submit"
          disabled={sending || !input.trim()}
          className="w-9 h-9 rounded-lg bg-[#E10600] hover:bg-red-600 disabled:opacity-40 flex items-center justify-center text-white shrink-0"
          aria-label={pick("Gönder", "Send")}
        >
          <Send className="w-4 h-4" />
        </button>
      </form>
    </aside>
  );
});
