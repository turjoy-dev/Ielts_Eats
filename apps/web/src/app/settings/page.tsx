"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  Cpu,
  Database,
  Download,
  ExternalLink,
  Eye,
  EyeOff,
  HardDriveUpload,
  KeyRound,
  Loader2,
  PlugZap,
  Save,
  Server,
  ShieldCheck,
  Sparkles,
  Zap,
} from "lucide-react";
import {
  api,
  type AIProviderId,
  type AISettingsResponse,
  type AISettingsTestResponse,
  type BackupRestoreResponse,
  type BackupStatusResponse,
  type FailoverChainTestResponse,
  type HealthResponse,
  type UserProfile,
} from "@/lib/api";

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

const PROVIDER_ORDER: AIProviderId[] = ["gemini", "groq", "openrouter", "ollama"];

const PROVIDER_META: Record<
  AIProviderId,
  { badge: string; helper: string; accent: string }
> = {
  gemini: {
    badge: "Best for Bangla + IELTS",
    helper: "100% free tier via Google AI Studio. Strongest Bangla tips & Cambridge rubric accuracy.",
    accent: "text-blue-700 bg-blue-50 border-blue-200",
  },
  groq: {
    badge: "Ultra-Fast Free",
    helper: "Sub-second LPU inference on Llama 3.3 70B. Great for rapid Speaking & Writing feedback.",
    accent: "text-orange-700 bg-orange-50 border-orange-200",
  },
  openrouter: {
    badge: "Free :free Models",
    helper: "Access multiple free cloud LLMs with one key. Supports any custom :free model ID.",
    accent: "text-violet-700 bg-violet-50 border-violet-200",
  },
  ollama: {
    badge: "100% Offline",
    helper: "Runs locally on your laptop GPU/CPU with zero internet required.",
    accent: "text-slate-700 bg-slate-100 border-slate-200",
  },
};

export default function SettingsPage() {
  const [aiSettings, setAiSettings] = useState<AISettingsResponse | null>(null);
  const [selectedProvider, setSelectedProvider] = useState<AIProviderId>("gemini");
  const [modelInput, setModelInput] = useState("gemini-2.5-flash");
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [ollamaUrlInput, setOllamaUrlInput] = useState("http://127.0.0.1:11434");

  const [aiSaving, setAiSaving] = useState(false);
  const [aiSavedMsg, setAiSavedMsg] = useState<string | null>(null);
  const [aiError, setAiError] = useState<string | null>(null);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<AISettingsTestResponse | null>(null);
  const [failoverSaving, setFailoverSaving] = useState(false);
  const [failoverMsg, setFailoverMsg] = useState<string | null>(null);
  const [failoverError, setFailoverError] = useState<string | null>(null);
  const [chainTesting, setChainTesting] = useState(false);
  const [chainTestResult, setChainTestResult] = useState<FailoverChainTestResponse | null>(null);

  const [profile, setProfile] = useState<UserProfile>({
    name: "IELTS Candidate",
    exam_type: "Academic",
    target_band: 7.5,
    exam_date: "",
    ollama_model: "gemma4:e4b",
  });
  const [health, setHealth] = useState<HealthResponse | null>(null);
  // The form holds sample values until the real profile arrives, so it can't be saved before then.
  const [profileLoaded, setProfileLoaded] = useState(false);
  const [profileSaving, setProfileSaving] = useState(false);
  const [profileSaved, setProfileSaved] = useState(false);
  const [profileError, setProfileError] = useState<string | null>(null);
  const [initialLoading, setInitialLoading] = useState(true);

  // SQLite Online Backup & Safe Restore state
  const [backupStatus, setBackupStatus] = useState<BackupStatusResponse | null>(null);
  const [backupDownloading, setBackupDownloading] = useState(false);
  const [restoreFile, setRestoreFile] = useState<File | null>(null);
  const [restorePreview, setRestorePreview] = useState<BackupRestoreResponse | null>(null);
  const [restoreBusy, setRestoreBusy] = useState(false);
  const [backupError, setBackupError] = useState<string | null>(null);
  const [backupMsg, setBackupMsg] = useState<string | null>(null);

  const mountedRef = useRef(true);
  const backupBusyRef = useRef(false);
  const aiTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const profileTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const hydrateProviderForm = (cfg: AISettingsResponse, prov: AIProviderId) => {
    setSelectedProvider(prov);
    setModelInput(cfg.providers[prov]?.model || cfg.providers[prov]?.default_model || "");
    setOllamaUrlInput(cfg.ollama_base_url || "http://127.0.0.1:11434");
    setApiKeyInput("");
    setShowKey(false);
    setTestResult(null);
    setAiError(null);
  };

  useEffect(() => {
    mountedRef.current = true;
    const loadAll = async () => {
      const [aiRes, profRes, healthRes, backupRes] = await Promise.allSettled([
        api.getAISettings(),
        api.getProfile(),
        api.getHealth(),
        api.getBackupStatus(),
      ]);
      if (!mountedRef.current) return;
      if (aiRes.status === "fulfilled") {
        setAiSettings(aiRes.value);
        hydrateProviderForm(aiRes.value, aiRes.value.active_provider);
      } else {
        setAiError(aiRes.reason instanceof Error ? aiRes.reason.message : "Could not load AI settings");
      }
      if (profRes.status === "fulfilled") {
        setProfile({ ...profRes.value, exam_date: profRes.value.exam_date || "" });
        setProfileLoaded(true);
      } else {
        setProfileError(profRes.reason instanceof Error ? profRes.reason.message : "Could not load candidate profile");
      }
      if (healthRes.status === "fulfilled") {
        setHealth(healthRes.value);
      }
      if (backupRes.status === "fulfilled") {
        setBackupStatus(backupRes.value);
      } else {
        setBackupError(backupRes.reason instanceof Error ? backupRes.reason.message : "Could not load backup telemetry");
      }
      setInitialLoading(false);
    };
    void loadAll();
    return () => {
      mountedRef.current = false;
      if (aiTimerRef.current) clearTimeout(aiTimerRef.current);
      if (profileTimerRef.current) clearTimeout(profileTimerRef.current);
    };
  }, []);

  const handleSelectCard = (prov: AIProviderId) => {
    if (!aiSettings) {
      setSelectedProvider(prov);
      return;
    }
    hydrateProviderForm(aiSettings, prov);
  };

  const handleSaveAI = async (e: React.FormEvent) => {
    e.preventDefault();
    setAiSaving(true);
    setAiSavedMsg(null);
    setAiError(null);
    try {
      const updated = await api.updateAISettings({
        provider: selectedProvider,
        model: modelInput.trim() || undefined,
        api_key: apiKeyInput.trim() ? apiKeyInput.trim() : undefined,
        ollama_base_url: selectedProvider === "ollama" ? ollamaUrlInput.trim() : undefined,
      });
      if (!mountedRef.current) return;
      setAiSettings(updated);
      setApiKeyInput("");
      setShowKey(false);
      setAiSavedMsg(`Active AI switched to ${updated.active_provider_label} (${updated.active_model}). Takes effect immediately!`);
      if (typeof window !== "undefined") {
        window.dispatchEvent(new Event("ielts:health-refresh"));
      }
      api
        .getHealth()
        .then((h) => {
          if (mountedRef.current) setHealth(h);
        })
        .catch(() => null);
      if (aiTimerRef.current) clearTimeout(aiTimerRef.current);
      aiTimerRef.current = setTimeout(() => {
        if (mountedRef.current) setAiSavedMsg(null);
      }, 5000);
    } catch (err) {
      if (mountedRef.current) {
        setAiError(err instanceof Error ? err.message : "Failed to save AI settings");
      }
    } finally {
      if (mountedRef.current) setAiSaving(false);
    }
  };

  const handleTestConnection = async () => {
    setTesting(true);
    setTestResult(null);
    setAiError(null);
    try {
      const res = await api.testAISettings({
        provider: selectedProvider,
        model: modelInput.trim() || undefined,
        api_key: apiKeyInput.trim() ? apiKeyInput.trim() : undefined,
        ollama_base_url: selectedProvider === "ollama" ? ollamaUrlInput.trim() : undefined,
      });
      if (mountedRef.current) setTestResult(res);
    } catch (err) {
      if (mountedRef.current) {
        setTestResult({
          ok: false,
          provider: selectedProvider,
          model: modelInput,
          latency_ms: 0,
          error_detail: err instanceof Error ? err.message : "Network error while testing connection",
        });
      }
    } finally {
      if (mountedRef.current) setTesting(false);
    }
  };

  const handleToggleAutoFailover = async () => {
    if (!aiSettings || failoverSaving) return;
    const nextEnabled = !aiSettings.auto_failover_enabled;
    setFailoverSaving(true);
    setFailoverError(null);
    setFailoverMsg(null);
    try {
      const updated = await api.updateAISettings({ auto_failover_enabled: nextEnabled });
      if (!mountedRef.current) return;
      setAiSettings(updated);
      setFailoverMsg(
        nextEnabled
          ? "Zero-Cost Auto-Failover enabled — rate limits (HTTP 429) will seamlessly roll over to the next configured provider."
          : "Auto-Failover paused — requests will only use the active primary provider."
      );
    } catch (err) {
      if (mountedRef.current) {
        setFailoverError(err instanceof Error ? err.message : "Could not update auto-failover setting");
      }
    } finally {
      if (mountedRef.current) setFailoverSaving(false);
    }
  };

  const handleMoveFailoverProvider = async (index: number, direction: -1 | 1) => {
    if (!aiSettings || failoverSaving) return;
    const currentOrder = [...(aiSettings.failover_order || PROVIDER_ORDER)];
    const targetIdx = index + direction;
    if (targetIdx < 0 || targetIdx >= currentOrder.length) return;
    const temp = currentOrder[index];
    currentOrder[index] = currentOrder[targetIdx];
    currentOrder[targetIdx] = temp;

    setFailoverSaving(true);
    setFailoverError(null);
    setFailoverMsg(null);
    try {
      const updated = await api.updateAISettings({ failover_order: currentOrder });
      if (!mountedRef.current) return;
      setAiSettings(updated);
      setFailoverMsg("Failover priority order saved.");
    } catch (err) {
      if (mountedRef.current) {
        setFailoverError(err instanceof Error ? err.message : "Could not reorder failover chain");
      }
    } finally {
      if (mountedRef.current) setFailoverSaving(false);
    }
  };

  const handleTestFailoverChain = async () => {
    setChainTesting(true);
    setChainTestResult(null);
    setFailoverError(null);
    try {
      const res = await api.testAIFailoverChain();
      if (mountedRef.current) setChainTestResult(res);
    } catch (err) {
      if (mountedRef.current) {
        setFailoverError(err instanceof Error ? err.message : "Failed to test failover chain");
      }
    } finally {
      if (mountedRef.current) setChainTesting(false);
    }
  };

  const handleDownloadBackup = async () => {
    if (backupBusyRef.current) return;
    backupBusyRef.current = true;
    setBackupDownloading(true);
    setBackupError(null);
    setBackupMsg(null);
    try {
      const { blob, filename } = await api.downloadBackupZip();
      if (!mountedRef.current) return;
      const url = URL.createObjectURL(blob);
      try {
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
      } finally {
        URL.revokeObjectURL(url);
      }
      setBackupMsg(`Backup downloaded: ${filename} (${formatBytes(blob.size)})`);
      const fresh = await api.getBackupStatus().catch(() => null);
      if (mountedRef.current && fresh) setBackupStatus(fresh);
    } catch (err) {
      if (mountedRef.current) {
        setBackupError(err instanceof Error ? err.message : "Backup download failed");
      }
    } finally {
      backupBusyRef.current = false;
      if (mountedRef.current) setBackupDownloading(false);
    }
  };

  const handleSelectRestoreFile = async (file: File | null) => {
    setRestoreFile(file);
    setRestorePreview(null);
    setBackupError(null);
    setBackupMsg(null);
    if (!file) return;
    if (backupBusyRef.current) return;
    backupBusyRef.current = true;
    setRestoreBusy(true);
    try {
      const preview = await api.restoreBackupZip(file, true);
      if (!mountedRef.current) return;
      setRestorePreview(preview);
    } catch (err) {
      if (mountedRef.current) {
        setBackupError(err instanceof Error ? err.message : "Backup archive failed integrity verification");
      }
    } finally {
      backupBusyRef.current = false;
      if (mountedRef.current) setRestoreBusy(false);
    }
  };

  const handleConfirmRestore = async () => {
    if (!restoreFile || !restorePreview || backupBusyRef.current) return;
    backupBusyRef.current = true;
    setRestoreBusy(true);
    setBackupError(null);
    setBackupMsg(null);
    try {
      const res = await api.restoreBackupZip(restoreFile, false);
      if (!mountedRef.current) return;
      if (res.summary) setBackupStatus(res.summary);
      setRestorePreview(null);
      setRestoreFile(null);
      setBackupMsg(
        `Restore finished. A copy of your old data is in data/backups/${res.safety_backup_file ?? ""}`
      );
      if (typeof window !== "undefined") {
        window.dispatchEvent(new Event("ielts:health-refresh"));
      }
    } catch (err) {
      if (mountedRef.current) {
        setBackupError(err instanceof Error ? err.message : "Restore failed");
      }
    } finally {
      backupBusyRef.current = false;
      if (mountedRef.current) setRestoreBusy(false);
    }
  };

  const handleRetryProfile = async () => {
    setProfileError(null);
    try {
      const loaded = await api.getProfile();
      if (!mountedRef.current) return;
      setProfile({ ...loaded, exam_date: loaded.exam_date || "" });
      setProfileLoaded(true);
    } catch (err) {
      if (mountedRef.current) setProfileError(err instanceof Error ? err.message : "Could not load your profile");
    }
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!profileLoaded) return;
    const trimmedName = profile.name.trim();
    if (!trimmedName) {
      setProfileError("Please enter your name before saving your profile.");
      return;
    }
    setProfileSaving(true);
    setProfileSaved(false);
    setProfileError(null);
    try {
      const saved = await api.updateProfile({
        name: trimmedName,
        exam_type: profile.exam_type,
        target_band: Number(profile.target_band),
        ollama_model: profile.ollama_model,
      });
      if (!mountedRef.current) return;
      setProfile({ ...saved, exam_date: saved.exam_date || "" });
      setProfileSaved(true);
      if (profileTimerRef.current) clearTimeout(profileTimerRef.current);
      profileTimerRef.current = setTimeout(() => {
        if (mountedRef.current) setProfileSaved(false);
      }, 3000);
    } catch (err) {
      if (mountedRef.current) {
        setProfileError(err instanceof Error ? err.message : "Could not save profile");
      }
    } finally {
      if (mountedRef.current) setProfileSaving(false);
    }
  };

  const currentProviderCfg = aiSettings?.providers[selectedProvider] || null;
  const presets = (() => {
    const base = currentProviderCfg?.presets || [];
    if (selectedProvider === "ollama" && health?.ollama.models?.length) {
      return Array.from(new Set([...health.ollama.models, ...base]));
    }
    return base;
  })();

  return (
    <div className="max-w-4xl space-y-6">
      <div>
        <h1 className="text-3xl font-semibold text-slate-900">Settings</h1>
          <p className="mt-1 max-w-2xl text-base text-slate-600">
            Choose the AI that marks your work, set your target band, and back up your progress.
          </p>
      </div>

      {/* Multi-Provider AI Configuration */}
      <form
        onSubmit={handleSaveAI}
        className="rounded-2xl bg-white border border-slate-200 p-6 space-y-6 shadow-xs"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Sparkles className="h-5 w-5 text-indigo-600" />
            <h2 className="text-lg font-bold text-slate-900">AI marker</h2>
          </div>
          {aiSettings && (
            <span className="inline-flex items-center gap-1.5 text-xs font-semibold px-3 py-1 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200">
              Active: {aiSettings.active_provider_label} ({aiSettings.active_model})
            </span>
          )}
        </div>

        {/* Provider Selector Cards */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {PROVIDER_ORDER.map((pId) => {
            const cfg = aiSettings?.providers[pId];
            const meta = PROVIDER_META[pId];
            const isSelected = selectedProvider === pId;
            const isActiveSaved = aiSettings?.active_provider === pId;
            return (
              <button
                key={pId}
                type="button"
                onClick={() => handleSelectCard(pId)}
                className={`text-left rounded-xl border p-4 transition-colors cursor-pointer space-y-2 ${
                  isSelected
                    ? "border-indigo-600 bg-indigo-50/40 ring-2 ring-indigo-600/20"
                    : "border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50/60"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-bold text-slate-900 text-sm flex items-center gap-1.5">
                    {pId === "groq" ? (
                      <Zap className="h-4 w-4 text-orange-500" />
                    ) : pId === "ollama" ? (
                      <Server className="h-4 w-4 text-slate-600" />
                    ) : (
                      <Sparkles className="h-4 w-4 text-indigo-600" />
                    )}
                    {cfg?.label || pId}
                  </span>
                  <span className={`text-xs font-semibold px-2 py-0.5 rounded-full border ${meta.accent}`}>
                    {meta.badge}
                  </span>
                </div>
                <p className="text-xs text-slate-600 leading-relaxed">{meta.helper}</p>
                <div className="flex items-center justify-between pt-1 text-xs">
                  <span className="font-mono text-slate-500 truncate max-w-[210px]">
                    {cfg?.model || cfg?.default_model || ""}
                  </span>
                  {cfg?.requires_api_key ? (
                    cfg.has_api_key ? (
                      <span className="inline-flex items-center gap-1 font-semibold text-emerald-700">
                        <CheckCircle2 className="h-3.5 w-3.5" /> Saved ({cfg.masked_api_key})
                      </span>
                    ) : (
                      <span className="text-slate-500">No key yet</span>
                    )
                  ) : (
                    <span className="font-semibold text-slate-600">
                      {isActiveSaved ? "Active Local" : "Offline Ready"}
                    </span>
                  )}
                </div>
              </button>
            );
          })}
        </div>

        {/* Selected Provider Form Controls */}
        <div className="rounded-xl bg-slate-50 border border-slate-200 p-5 space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {/* Preset + Custom Model Input */}
            <div className="space-y-1.5 text-sm">
              <div className="flex items-center justify-between">
                <label htmlFor="ai-model-input" className="font-semibold text-slate-700">
                  Model ID (Editable)
                </label>
                {presets.length > 0 && (
                  <select
                    aria-label="Choose Preset Model"
                    value={presets.includes(modelInput) ? modelInput : ""}
                    onChange={(e) => {
                      if (e.target.value) setModelInput(e.target.value);
                    }}
                    className="text-xs rounded-md border border-slate-300 bg-white px-2 py-1 text-slate-700 cursor-pointer"
                  >
                    <option value="">Presets...</option>
                    {presets.map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                  </select>
                )}
              </div>
              <input
                id="ai-model-input"
                type="text"
                value={modelInput}
                onChange={(e) => setModelInput(e.target.value)}
                placeholder={currentProviderCfg?.default_model || "Enter model ID"}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-600"
              />
            </div>

            {/* Cloud API Key Input OR Ollama Base URL */}
            {selectedProvider === "ollama" ? (
              <div className="space-y-1.5 text-sm">
                <label htmlFor="ollama-url-input" className="font-semibold text-slate-700">
                  Local Ollama Base URL
                </label>
                <input
                  id="ollama-url-input"
                  type="url"
                  value={ollamaUrlInput}
                  onChange={(e) => setOllamaUrlInput(e.target.value)}
                  placeholder="http://127.0.0.1:11434"
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-600"
                />
              </div>
            ) : (
              <div className="space-y-1.5 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label htmlFor="ai-api-key-input" className="font-semibold text-slate-700 flex items-center gap-1.5">
                    <KeyRound className="h-3.5 w-3.5 text-indigo-600" />
                    {currentProviderCfg?.label || selectedProvider} API Key
                  </label>
                  <div className="flex flex-wrap items-center gap-2">
                    {currentProviderCfg?.has_api_key && (
                      <span className="inline-flex items-center gap-1 text-xs font-semibold px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800">
                        <CheckCircle2 className="h-3 w-3" /> Saved ({currentProviderCfg.masked_api_key})
                      </span>
                    )}
                    {currentProviderCfg?.key_url && (
                      <a
                        href={currentProviderCfg.key_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-700 hover:underline"
                      >
                        Get free key ({currentProviderCfg.key_domain})
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>
                </div>
                <div className="relative">
                  <input
                    id="ai-api-key-input"
                    type={showKey ? "text" : "password"}
                    value={apiKeyInput}
                    onChange={(e) => setApiKeyInput(e.target.value)}
                    autoComplete="off"
                    placeholder={
                      currentProviderCfg?.has_api_key
                        ? "Saved securely — leave blank to keep existing key"
                        : `Paste your free ${currentProviderCfg?.label || ""} API key`
                    }
                    className="w-full rounded-lg border border-slate-300 bg-white pl-3 pr-10 py-2 font-mono text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-600"
                  />
                  <button
                    type="button"
                    onClick={() => setShowKey((s) => !s)}
                    aria-label={showKey ? "Hide API key" : "Show API key"}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-800 cursor-pointer"
                  >
                    {showKey ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Live Test Connection Result */}
          {testResult && (
            <div
              className={`rounded-xl border px-4 py-3 text-xs flex items-start justify-between gap-3 ${
                testResult.ok
                  ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                  : "border-rose-200 bg-rose-50 text-rose-900"
              }`}
            >
              <div className="flex items-start gap-2">
                {testResult.ok ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-600 mt-0.5 shrink-0" />
                ) : (
                  <AlertCircle className="h-4 w-4 text-rose-600 mt-0.5 shrink-0" />
                )}
                <div className="space-y-0.5">
                  <div className="font-bold">
                    {testResult.ok
                      ? `Connection Verified — ${testResult.provider} (${testResult.model})`
                      : `Connection Failed${testResult.status_code ? ` (HTTP ${testResult.status_code})` : ""}`}
                  </div>
                  {testResult.error_detail && <div className="leading-relaxed">{testResult.error_detail}</div>}
                </div>
              </div>
              <span className="font-mono font-bold tabular-nums shrink-0">{testResult.latency_ms} ms</span>
            </div>
          )}

          {aiError && (
            <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800 flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{aiError}</span>
            </div>
          )}

          {aiSavedMsg && (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-800 flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{aiSavedMsg}</span>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <span className="text-xs text-slate-500">
              API keys are stored locally in <code className="font-mono">data/ai_settings.json</code> (gitignored) and never returned in plaintext.
            </span>
            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                disabled={testing || initialLoading}
                onClick={handleTestConnection}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-800 hover:bg-slate-100 disabled:opacity-50 cursor-pointer"
              >
                {testing ? <Loader2 className="h-4 w-4 animate-spin" /> : <PlugZap className="h-4 w-4 text-indigo-600" />}
                {testing ? "Testing..." : "Test Connection"}
              </button>
              <button
                type="submit"
                disabled={aiSaving || initialLoading}
                className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
              >
                {aiSaving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                Save and use this AI
              </button>
            </div>
          </div>
        </div>
      </form>

      {/* Backup AI providers */}
      <section className="rounded-2xl bg-white border border-slate-200 p-6 space-y-5 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-5 w-5 text-emerald-600" />
              <h2 className="text-lg font-bold text-slate-900">Backup AI providers</h2>
            </div>
            <p className="text-xs text-slate-600 max-w-2xl">
              If your active free-tier provider hits an HTTP 429 rate limit or times out, IELTS Eats automatically rolls
              over to the next configured provider in priority order—skipping unconfigured cloud keys cleanly.
            </p>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={aiSettings?.auto_failover_enabled ?? true}
            disabled={initialLoading || failoverSaving || !aiSettings}
            onClick={handleToggleAutoFailover}
            className={`inline-flex items-center gap-2 rounded-full px-3.5 py-1.5 text-xs font-bold border transition cursor-pointer disabled:opacity-50 ${
              (aiSettings?.auto_failover_enabled ?? true)
                ? "bg-emerald-50 border-emerald-300 text-emerald-800"
                : "bg-slate-100 border-slate-300 text-slate-600"
            }`}
          >
            <span
              className={`h-2.5 w-2.5 rounded-full ${
                (aiSettings?.auto_failover_enabled ?? true) ? "bg-emerald-500" : "bg-slate-400"
              }`}
            />
            {(aiSettings?.auto_failover_enabled ?? true) ? "Auto-Failover ON" : "Auto-Failover OFF"}
          </button>
        </div>

        {/* Priority Order List */}
        <div className="space-y-2">
          {(aiSettings?.failover_order || PROVIDER_ORDER).map((pId, idx, list) => {
            const cfg = aiSettings?.providers[pId];
            const isPrimary = aiSettings?.active_provider === pId;
            const chainPing = chainTestResult?.results.find((r) => r.provider === pId);

            const readiness = (() => {
              if (pId === "ollama") {
                return health?.ollama.online
                  ? { label: "Local Reachable", cls: "bg-emerald-50 text-emerald-800 border-emerald-200" }
                  : { label: "Local Offline", cls: "bg-slate-100 text-slate-600 border-slate-200" };
              }
              return cfg?.has_api_key
                ? { label: "Key Saved", cls: "bg-emerald-50 text-emerald-800 border-emerald-200" }
                : { label: "Not Configured", cls: "bg-amber-50 text-amber-800 border-amber-200" };
            })();

            return (
              <div
                key={pId}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50/70 px-4 py-3"
              >
                <div className="flex flex-wrap items-center gap-2.5 min-w-0">
                  <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-slate-200 text-xs font-bold text-slate-800 shrink-0">
                    {idx + 1}
                  </span>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-bold text-slate-900">{cfg?.label || pId}</span>
                      {isPrimary && (
                        <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-xs font-bold text-indigo-700">
                          Primary
                        </span>
                      )}
                      <span className={`rounded-full border px-2 py-0.5 text-xs font-semibold ${readiness.cls}`}>
                        {readiness.label}
                      </span>
                    </div>
                    <div className="font-mono text-xs text-slate-500 truncate">
                      {cfg?.model || cfg?.default_model || ""}
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  {chainPing && (
                    <span
                      className={`text-xs font-semibold px-2.5 py-1 rounded-lg border ${
                        chainPing.status === "ready"
                          ? "bg-emerald-50 text-emerald-800 border-emerald-200"
                          : chainPing.status === "not_configured"
                          ? "bg-slate-100 text-slate-500 border-slate-200"
                          : "bg-rose-50 text-rose-800 border-rose-200"
                      }`}
                    >
                      {chainPing.status === "ready"
                        ? `OK, ${chainPing.latency_ms} ms`
                        : chainPing.status === "not_configured"
                        ? "Skipped (No Key)"
                        : `HTTP ${chainPing.status_code || 503}, ${chainPing.latency_ms} ms`}
                    </span>
                  )}
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      aria-label={`Move ${cfg?.label || pId} up`}
                      disabled={idx === 0 || failoverSaving}
                      onClick={() => handleMoveFailoverProvider(idx, -1)}
                      className="rounded-lg border border-slate-300 bg-white p-1.5 text-slate-700 hover:bg-slate-100 disabled:opacity-40 cursor-pointer"
                    >
                      <ArrowUp className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      aria-label={`Move ${cfg?.label || pId} down`}
                      disabled={idx === list.length - 1 || failoverSaving}
                      onClick={() => handleMoveFailoverProvider(idx, 1)}
                      className="rounded-lg border border-slate-300 bg-white p-1.5 text-slate-700 hover:bg-slate-100 disabled:opacity-40 cursor-pointer"
                    >
                      <ArrowDown className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>

        {chainTestResult && (
          <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs space-y-1.5">
            <div className="font-bold text-slate-800">
              Failover Chain Diagnostic: {chainTestResult.ready_providers} of {chainTestResult.total_configured}{" "}
              configured provider(s) responded OK.
            </div>
            {chainTestResult.results
              .filter((r) => r.status === "error" && r.error_detail)
              .map((r) => (
                <div key={r.provider} className="text-rose-700">
                  <span className="font-semibold">{r.provider_label}:</span> {r.error_detail}
                </div>
              ))}
          </div>
        )}

        {failoverError && (
          <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-800 flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{failoverError}</span>
          </div>
        )}

        {failoverMsg && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-800 flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{failoverMsg}</span>
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="text-xs text-slate-500">
            Order runs after your active primary provider. If every configured provider is unreachable, IELTS Eats uses
            deterministic offline fallback honestly.
          </span>
          <button
            type="button"
            disabled={chainTesting || initialLoading}
            onClick={handleTestFailoverChain}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-100 disabled:opacity-50 cursor-pointer"
          >
            {chainTesting ? <Loader2 className="h-4 w-4 animate-spin" /> : <PlugZap className="h-4 w-4 text-emerald-600" />}
            {chainTesting ? "Testing Chain..." : "Test Failover Chain"}
          </button>
        </div>
      </section>

      {/* Your profile Settings */}
      <form
        onSubmit={handleSaveProfile}
        className="rounded-2xl bg-white border border-slate-200 p-6 space-y-5 shadow-xs"
      >
        <h2 className="text-lg font-bold text-slate-900">Your profile</h2>
        <fieldset disabled={!profileLoaded} className="grid grid-cols-1 md:grid-cols-3 gap-4 disabled:opacity-60">
          <label className="space-y-1.5 text-sm">
            <span className="font-semibold text-slate-700">Your Name</span>
            <input
              type="text"
              value={profile.name}
              onChange={(e) => setProfile({ ...profile, name: e.target.value })}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-slate-900"
            />
          </label>

          <label className="space-y-1.5 text-sm">
            <span className="font-semibold text-slate-700">IELTS Exam Track</span>
            <select
              value={profile.exam_type}
              onChange={(e) => setProfile({ ...profile, exam_type: e.target.value as "Academic" | "General" })}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-900"
            >
              <option value="Academic">Academic</option>
              <option value="General">General Training</option>
            </select>
          </label>

          <label className="space-y-1.5 text-sm">
            <span className="font-semibold text-slate-700">Target Band ({profile.target_band.toFixed(1)})</span>
            <input
              type="range"
              min="5.0"
              max="9.0"
              step="0.5"
              value={profile.target_band}
              onChange={(e) => setProfile({ ...profile, target_band: Number(e.target.value) })}
              className="w-full accent-indigo-600 mt-2"
            />
          </label>
        </fieldset>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
          {profileError ? (
            <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-rose-700">
              <AlertCircle className="h-4 w-4 shrink-0" /> {profileError}
              {!profileLoaded && (
                <button
                  type="button"
                  onClick={handleRetryProfile}
                  className="shrink-0 rounded-lg border border-rose-200 bg-white px-3 py-1 text-xs text-rose-800 hover:bg-rose-100 cursor-pointer"
                >
                  Retry
                </button>
              )}
            </span>
          ) : profileSaved ? (
            <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-emerald-700">
              <CheckCircle2 className="h-4 w-4" /> Profile saved locally!
            </span>
          ) : (
            <span className="text-xs text-slate-500">
              {profileLoaded ? "Saved on this computer." : "Loading your profile..."}
            </span>
          )}
          <button
            type="submit"
            disabled={profileSaving || !profileLoaded}
            className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer"
          >
            {profileSaving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
            Save Profile
          </button>
        </div>
      </form>

      {/* Data Backup & Restore (SQLite Online Snapshot) */}
      <section className="rounded-2xl bg-white border border-slate-200 p-6 space-y-5 shadow-xs">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <Database className="h-5 w-5 text-indigo-600" />
              <h2 className="text-lg font-bold text-slate-900">Back up and restore</h2>
            </div>
            <p className="text-xs text-slate-600">
              Saves your progress, vocabulary and tests in one file. The app also does this by itself once a day and
              keeps the last 10 in <code className="font-mono">data/backups/</code>.{" "}
              <strong className="text-slate-800">API keys are never included in backups.</strong>
            </p>
          </div>
          <button
            type="button"
            disabled={backupDownloading || restoreBusy}
            onClick={handleDownloadBackup}
            className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-xs font-bold text-white hover:bg-indigo-700 disabled:opacity-50 cursor-pointer shrink-0 self-start"
          >
            {backupDownloading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}
            {backupDownloading ? "Creating Snapshot..." : "Download Backup (.zip)"}
          </button>
        </div>

        {/* Live Database Health Summary */}
        {backupStatus && (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            {(
              [
                {
                  key: "ielts_prep.db",
                  label: "Core Progress & Coaching",
                  metrics: (rc: Record<string, number>) => {
                    const attempts =
                      (rc.reading_attempts || 0) +
                      (rc.listening_attempts || 0) +
                      (rc.writing_submissions || 0) +
                      (rc.speaking_sessions || 0);
                    return `${attempts} graded attempt(s), ${rc.study_phases || 0} phase(s), ${rc.resolved_mistakes || 0} resolved mistake(s)`;
                  },
                },
                {
                  key: "vocab.db",
                  label: "Band 8–9 Vocab & 1–3–7 Course",
                  metrics: (rc: Record<string, number>) =>
                    `${rc.vocab_items || 0} vocab items, ${rc.user_vocab_progress || 0} SM-2 tracked, ${rc.vocab_paragraph_submissions || 0} paragraph(s)`,
                },
                {
                  key: "question_bank.db",
                  label: "Unified Question Bank & Bundles",
                  metrics: (rc: Record<string, number>) =>
                    `${rc.mock_exam_bundles || 0} mock bundle(s), ${(rc.reading_tests || 0) + (rc.listening_tests || 0) + (rc.writing_prompts || 0) + (rc.speaking_sets || 0)} bank items`,
                },
              ] as const
            ).map((item) => {
              const dbInfo = backupStatus.databases[item.key];
              return (
                <div key={item.key} className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold text-slate-900 font-mono">{item.key}</span>
                    <span className="text-xs font-bold px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 tabular-nums">
                      {formatBytes(dbInfo?.size_bytes || 0)}
                    </span>
                  </div>
                  <div className="text-xs font-semibold text-slate-700">{item.label}</div>
                  <div className="text-xs text-slate-500 tabular-nums">
                    {item.metrics(dbInfo?.row_counts || {})}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600 rounded-xl bg-slate-50 border border-slate-200 px-4 py-2.5">
          <span className="flex items-center gap-1.5">
            <ShieldCheck className="h-4 w-4 text-emerald-600 shrink-0" />
            <span>
              Total live snapshot footprint:{" "}
              <strong className="text-slate-900 tabular-nums">
                {formatBytes(backupStatus?.total_size_bytes || 0)}
              </strong>{" "}
              Local safety snapshots in <code className="font-mono">data/backups/</code>:{" "}
              <strong className="text-slate-900 tabular-nums">{backupStatus?.local_backups_count ?? 0}</strong>
            </span>
          </span>
          {backupStatus?.latest_local_backup && (
            <span className="text-xs font-mono text-slate-500 truncate">
              Latest: {backupStatus.latest_local_backup.filename}
            </span>
          )}
        </div>

        {backupError && (
          <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800 flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{backupError}</span>
          </div>
        )}

        {backupMsg && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-900 flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
            <span>{backupMsg}</span>
          </div>
        )}

        {/* Safe 2-Step Restore Flow */}
        <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50/50 p-4 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="space-y-0.5">
              <div className="text-xs font-bold text-slate-900 flex items-center gap-1.5">
                <HardDriveUpload className="h-4 w-4 text-indigo-600" />
                Safe 2-Step Restore from Backup (.zip)
              </div>
              <p className="text-xs text-slate-600">
                First we check the file without changing anything. Then we save a copy of your current data and restore.
              </p>
            </div>
            <label className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 cursor-pointer shrink-0 self-start">
              <HardDriveUpload className="h-3.5 w-3.5 text-indigo-600" />
              <span>{restoreFile ? restoreFile.name : "Choose Backup .zip"}</span>
              <input
                type="file"
                accept=".zip,application/zip"
                disabled={restoreBusy}
                onChange={(e) => void handleSelectRestoreFile(e.target.files?.[0] || null)}
                className="sr-only"
                aria-label="Select IELTS Eats backup zip file"
              />
            </label>
          </div>

          {restoreBusy && !restorePreview && (
            <div className="flex items-center gap-2 text-xs font-semibold text-indigo-700">
              <Loader2 className="h-4 w-4 animate-spin" />
              Checking the file...
            </div>
          )}

          {restorePreview && (
            <div className="rounded-xl border border-indigo-200 bg-white p-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-emerald-100 text-emerald-800 text-xs font-bold">
                    <CheckCircle2 className="h-3.5 w-3.5" /> File is OK
                  </span>
                  <span className="text-xs text-slate-600 tabular-nums">
                    Snapshot UTC:{" "}
                    <strong className="text-slate-900">
                      {restorePreview.manifest.created_at_utc?.slice(0, 19).replace("T", " ") || "Unknown"}
                    </strong>
                  </span>
                </div>
                <button
                  type="button"
                  disabled={restoreBusy}
                  onClick={() => {
                    setRestorePreview(null);
                    setRestoreFile(null);
                  }}
                  className="text-xs font-semibold text-slate-500 hover:text-slate-800 cursor-pointer"
                >
                  Cancel
                </button>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 text-xs text-slate-500">
                      <th className="py-1.5 pr-3 font-bold">Database</th>
                      <th className="py-1.5 px-3 font-bold">Current Size</th>
                      <th className="py-1.5 px-3 font-bold">Backup Size</th>
                      <th className="py-1.5 px-3 font-bold">Key Records (now, then backup)</th>
                      <th className="py-1.5 pl-3 font-bold">SHA-256</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {Object.entries(restorePreview.comparison).map(([dbName, cmp]) => {
                      const curSum = Object.values(cmp.current_row_counts || {}).reduce((a, b) => a + b, 0);
                      const incSum = Object.values(cmp.incoming_row_counts || {}).reduce((a, b) => a + b, 0);
                      return (
                        <tr key={dbName}>
                          <td className="py-2 pr-3 font-mono font-bold text-slate-900">{dbName}</td>
                          <td className="py-2 px-3 tabular-nums text-slate-600">{formatBytes(cmp.current_size_bytes)}</td>
                          <td className="py-2 px-3 tabular-nums font-semibold text-indigo-700">
                            {formatBytes(cmp.incoming_size_bytes)}
                          </td>
                          <td className="py-2 px-3 tabular-nums text-slate-800">
                            {curSum} now, <strong className="text-indigo-700">{incSum}</strong> rows
                          </td>
                          <td className="py-2 pl-3 font-mono text-xs text-emerald-700">
                            {cmp.sha256.slice(0, 12)}…
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div className="rounded-lg bg-amber-50 border border-amber-200 px-3.5 py-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <span className="text-xs text-amber-900">
                  An automatic safety backup (<code className="font-mono">data/backups/pre_restore_*.zip</code>) will be saved before replacing your live databases.
                </span>
                <button
                  type="button"
                  disabled={restoreBusy}
                  onClick={handleConfirmRestore}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-xs font-bold text-white hover:bg-emerald-700 disabled:opacity-50 cursor-pointer shrink-0 self-start sm:self-auto"
                >
                  {restoreBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <CheckCircle2 className="h-3.5 w-3.5" />}
                  {restoreBusy ? "Restoring..." : "Confirm & Restore Data"}
                </button>
              </div>
            </div>
          )}
        </div>
      </section>

      {/* Diagnostics */}
      <div className="rounded-2xl bg-white border border-slate-200 p-6 space-y-3 shadow-xs">
        <div className="flex items-center gap-2 font-bold text-slate-900">
          <Cpu className="h-5 w-5 text-indigo-600" />
          Runtime Diagnostics
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
          <div className="rounded-xl bg-slate-50 border border-slate-200 p-3.5">
            <div className="text-slate-500">Active AI Provider</div>
            <div className={`font-bold mt-1 ${health?.ai_ready ? "text-emerald-700" : "text-amber-700"}`}>
              {health?.active_provider_label || aiSettings?.active_provider_label || "Loading..."},{" "}
              {health?.ai_ready ? "Ready" : "Setup Needed"}
            </div>
          </div>
          <div className="rounded-xl bg-slate-50 border border-slate-200 p-3.5">
            <div className="text-slate-500">Local Ollama Server</div>
            <div className={`font-bold mt-1 ${health?.ollama.online ? "text-emerald-700" : "text-slate-600"}`}>
              {health?.ollama.online ? `Online (${health.ollama.models.length} models)` : "Offline (Optional)"}
            </div>
          </div>
          <div className="rounded-xl bg-slate-50 border border-slate-200 p-3.5">
            <div className="text-slate-500">Speech Engine</div>
            <div className="font-bold mt-1 text-slate-900">
              {health?.whisper_local.available ? "Local Whisper + Browser" : "Browser Live Speech + TTS"}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
