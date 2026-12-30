"use client";

import {
  CheckCircle2,
  Download,
  Loader2,
  Plug,
  Save,
  Settings,
  X,
} from "lucide-react";
import { memo, useEffect, useRef, useState } from "react";
import { DataSources } from "@/components/DataCredits";
import { f1Api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useRaceStore } from "@/store/useRaceStore";
import type { OllamaHealth } from "@/types/api";

type ProviderKind = "ollama" | "openai_compatible" | "offline";

const PRESETS: Record<ProviderKind, { url: string; model: string; hintTr: string; hintEn: string }> = {
  ollama: {
    url: "http://localhost:11434",
    model: "qwen2.5:7b",
    hintTr: "Terminalde 'ollama serve' çalışıyor olmalı. Test edince yüklü modeller otomatik listelenir.",
    hintEn: "Ensure 'ollama serve' is running in your terminal. Installed models will auto-populate after testing.",
  },
  openai_compatible: {
    url: "http://localhost:1234/v1",
    model: "",
    hintTr: "LM Studio (varsayılan :1234/v1), Unsloth Studio (:8888/v1), llama.cpp (:8080/v1) veya vLLM gibi OpenAI-uyumlu lokal sunucular.",
    hintEn: "OpenAI-compatible local servers such as LM Studio (:1234/v1), Unsloth Studio (:8888/v1), llama.cpp (:8080/v1), or vLLM.",
  },
  offline: {
    url: "http://localhost:11434",
    model: "deterministic-offline",
    hintTr: "LLM olmadan yalnızca gerçek simülasyon ve kalibrasyon hesaplarıyla hızlı yanıt üretir.",
    hintEn: "Produces fast grounded briefings using only deterministic simulation and calibration calculations (no LLM).",
  },
};

export const SettingsModal = memo(function SettingsModal() {
  const { settingsOpen, setSettingsOpen, bumpAiHealthVersion } = useRaceStore();
  const { isEn, pick } = useI18n();
  const [provider, setProvider] = useState<ProviderKind>("ollama");
  const [baseUrl, setBaseUrl] = useState("http://localhost:11434");
  const [model, setModel] = useState("qwen2.5:7b");
  const [apiKey, setApiKey] = useState("");
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [probeResult, setProbeResult] = useState<OllamaHealth | null>(null);
  const [saveMsg, setSaveMsg] = useState<string | null>(null);

  // A slow answer must not undo what the user has chosen meanwhile
  const touchedRef = useRef(false);
  useEffect(() => {
    if (!settingsOpen) return;
    touchedRef.current = false;
    setSaveMsg(null);
    f1Api
      .getAiSettings()
      .then((res) => {
        if (touchedRef.current) return;
        setProvider(res.provider);
        setBaseUrl(res.base_url);
        setModel(res.model);
        setProbeResult(res.health);
      })
      .catch(() => null);
  }, [settingsOpen]);

  if (!settingsOpen) return null;

  const switchProvider = (next: ProviderKind) => {
    touchedRef.current = true;
    setProvider(next);
    setBaseUrl(PRESETS[next].url);
    setModel(PRESETS[next].model);
    setProbeResult(null);
    setSaveMsg(null);
  };

  const handleTest = async () => {
    setTesting(true);
    setSaveMsg(null);
    try {
      const res = await f1Api.testAiSettings({
        provider,
        base_url: baseUrl.trim(),
        model: model.trim(),
        api_key: apiKey.trim(),
      });
      setProbeResult(res);
      if (res.installed_models.length > 0 && !res.installed_models.includes(model)) {
        setModel(res.installed_models[0]);
      }
    } catch (err) {
      setProbeResult({
        available: false,
        provider,
        base_url: baseUrl,
        model,
        model_installed: false,
        installed_models: [],
        error: err instanceof Error ? err.message : pick("Bağlantı hatası", "Connection error"),
      });
    } finally {
      setTesting(false);
    }
  };

  const handleSave = async () => {
    setSaving(true);
    setSaveMsg(null);
    try {
      const res = await f1Api.saveAiSettings({
        provider,
        base_url: baseUrl.trim(),
        model: model.trim() || "deterministic-offline",
        api_key: apiKey.trim(),
      });
      setProbeResult(res.health);
      bumpAiHealthVersion();
      setSaveMsg(
        pick(
          "Kaydedildi ve sunucu yeniden başlatılmadan aktif edildi.",
          "Saved and activated without restarting the server."
        )
      );
    } catch (err) {
      setSaveMsg(
        `${pick("Kaydetme hatası", "Save error")}: ${err instanceof Error ? err.message : pick("bilinmeyen", "unknown")}`
      );
    } finally {
      setSaving(false);
    }
  };

  const detectedModels = probeResult?.installed_models ?? [];

  return (
    <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="w-full max-w-lg rounded-2xl bg-[#131722] border border-white/15 shadow-2xl overflow-hidden max-h-full flex flex-col">
        {/* Header */}
        <div className="px-5 py-4 border-b border-white/10 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-full bg-[#E10600]/20 border border-[#E10600]/40 flex items-center justify-center text-[#E10600]">
              <Settings className="w-4 h-4" />
            </div>
            <div>
              <h2 className="text-sm font-bold tracking-wider uppercase text-white">
                {pick("Lokal AI Bağlantı Ayarları", "Local AI Connection Settings")}
              </h2>
              <p className="text-[11px] text-slate-400">
                {pick(
                  "Ollama, Unsloth Studio, LM Studio, llama.cpp veya vLLM sunucunu canlı bağla.",
                  "Connect Ollama, Unsloth Studio, LM Studio, llama.cpp, or vLLM live."
                )}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setSettingsOpen(false)}
            className="p-1.5 rounded hover:bg-white/10 text-slate-400 hover:text-white"
            aria-label={pick("Kapat", "Close")}
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Body */}
        <div className="p-5 space-y-4 min-h-0 overflow-y-auto">
          {/* Provider selector */}
          <div className="grid grid-cols-3 gap-2">
            {[
              { id: "ollama", label: "Ollama" },
              { id: "openai_compatible", label: "LM Studio / OpenAI" },
              { id: "offline", label: pick("Çevrimdışı Mod", "Offline Mode") },
            ].map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => switchProvider(item.id as ProviderKind)}
                className={`py-2 px-2 rounded-lg text-[11px] font-bold border transition-all ${
                  provider === item.id
                    ? "bg-[#E10600] border-[#E10600] text-white"
                    : "bg-[#0B0E14] border-white/15 text-slate-300 hover:border-white/35"
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>

          <p className="text-[11px] text-slate-400 bg-[#0B0E14] rounded-lg px-3 py-2 border border-white/10">
            {isEn ? PRESETS[provider].hintEn : PRESETS[provider].hintTr}
          </p>

          {provider !== "offline" && (
            <>
              <div className="space-y-1">
                <label className="text-[10px] font-bold tracking-wider text-slate-400 uppercase">
                  {pick("Sunucu Adresi (Base URL)", "Server Address (Base URL)")}
                </label>
                <input
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  placeholder={PRESETS[provider].url}
                  className="w-full bg-[#0B0E14] border border-white/15 rounded-lg px-3 py-2 text-xs font-mono text-white focus:outline-none focus:border-[#E10600]"
                />
              </div>

              <div className="space-y-1">
                <label className="text-[10px] font-bold tracking-wider text-slate-400 uppercase">
                  {pick("Model Adı", "Model Name")}
                </label>
                {detectedModels.length > 0 ? (
                  <select
                    value={model}
                    onChange={(e) => setModel(e.target.value)}
                    className="w-full bg-[#0B0E14] border border-white/15 rounded-lg px-3 py-2 text-xs font-mono text-white focus:outline-none focus:border-[#E10600]"
                  >
                    {detectedModels.map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    value={model}
                    onChange={(e) => setModel(e.target.value)}
                    placeholder={pick("Örn: qwen2.5:7b veya llama-3.1-8b", "e.g. qwen2.5:7b or llama-3.1-8b")}
                    className="w-full bg-[#0B0E14] border border-white/15 rounded-lg px-3 py-2 text-xs font-mono text-white focus:outline-none focus:border-[#E10600]"
                  />
                )}
              </div>

              {provider === "openai_compatible" && (
                <div className="space-y-1">
                  <label className="text-[10px] font-bold tracking-wider text-slate-400 uppercase">
                    {pick("API Anahtarı (Gerekliyse / Opsiyonel)", "API Key (Optional / if required)")}
                  </label>
                  <input
                    type="password"
                    value={apiKey}
                    onChange={(e) => setApiKey(e.target.value)}
                    placeholder={pick(
                      "Lokal LM Studio için boş bırakabilirsin",
                      "Leave empty for local LM Studio / Ollama"
                    )}
                    className="w-full bg-[#0B0E14] border border-white/15 rounded-lg px-3 py-2 text-xs font-mono text-white focus:outline-none focus:border-[#E10600]"
                  />
                </div>
              )}
            </>
          )}

          {/* Probe status */}
          {probeResult && (
            <div
              className={`rounded-lg p-3 border text-xs ${
                probeResult.available
                  ? "bg-emerald-500/10 border-emerald-500/40 text-emerald-300"
                  : "bg-amber-500/10 border-amber-500/40 text-amber-200"
              }`}
            >
              <div className="font-bold flex items-center gap-1.5">
                {probeResult.available ? (
                  <>
                    <CheckCircle2 className="w-4 h-4" />
                    {pick(
                      `Bağlantı başarılı (${detectedModels.length} model bulundu)`,
                      `Connected successfully (${detectedModels.length} models found)`
                    )}
                  </>
                ) : (
                  <>{pick("Sunucuya ulaşılamadı — çevrimdışı mod devrede", "Server unreachable — offline mode active")}</>
                )}
              </div>
              {probeResult.error && (
                <div className="mt-1 text-[11px] font-mono opacity-80 break-all">
                  {isEn ? probeResult.error_en ?? probeResult.error : probeResult.error}
                </div>
              )}
            </div>
          )}

          {saveMsg && (
            <div className="text-xs text-emerald-300 font-medium text-center">{saveMsg}</div>
          )}

          {/* Unsloth Fine-Tune Dataset Export */}
          <div className="rounded-xl bg-sky-500/10 border border-sky-400/30 p-3 flex flex-wrap items-center justify-between gap-3">
            <div className="space-y-0.5 min-w-0">
              <div className="text-xs font-bold text-sky-200">
                {pick("Unsloth LoRA Fine-Tune Veri Seti (.jsonl)", "Unsloth LoRA Fine-Tune Dataset (.jsonl)")}
              </div>
              <p className="text-[10.5px] text-slate-300">
                {pick(
                  "Yüklü yarış kalibrasyonları, hava radarı ve hasar defterinden gerçek ChatML eğitim seti üret.",
                  "Generate a grounded ChatML training set from local race calibrations, weather radar, and crash ledgers."
                )}
              </p>
            </div>
            <a
              href={f1Api.unslothDatasetExportUrl(isEn ? "en" : "tr")}
              className="px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold flex items-center gap-1.5 shrink-0"
            >
              <Download className="w-3.5 h-3.5" /> {pick(".jsonl İndir", "Download .jsonl")}
            </a>
          </div>

          <DataSources />
        </div>

        {/* Footer */}
        <div className="px-5 py-3.5 bg-[#0F131C] border-t border-white/10 flex items-center justify-between gap-2">
          <button
            type="button"
            disabled={testing || provider === "offline"}
            onClick={handleTest}
            className="px-3.5 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-white text-xs font-bold flex items-center gap-1.5 border border-white/15"
          >
            {testing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Plug className="w-3.5 h-3.5" />}
            {pick("Bağlantıyı Test Et", "Test Connection")}
          </button>

          <button
            type="button"
            disabled={saving}
            onClick={handleSave}
            className="px-4 py-2 rounded-lg bg-[#E10600] hover:bg-red-600 disabled:opacity-50 text-white text-xs font-bold flex items-center gap-1.5"
          >
            {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
            {pick("Kaydet ve Aktif Et", "Save & Activate")}
          </button>
        </div>
      </div>
    </div>
  );
});
