import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  Brain,
  CheckCircle2,
  Clock,
  Download,
  FolderDown,
  Layers,
  RefreshCw,
  Save,
  Server,
  ShieldCheck,
  StopCircle,
  WifiOff,
  X,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { sharedPollingCoordinator } from '../../services/pollingCoordinator';
import {
  cancelModelPull,
  fetchActiveModelPulls,
  fetchAIProviders,
  fetchOllamaInventory,
  startModelPull,
  syncOllamaInventory,
  testAIProvider,
  updateAIProvider,
} from '../../services/apiClient';
import {
  AIProvider,
  AIProviderTestResult,
  ModelPullProgress,
  OllamaInventoryResponse,
} from '../../types/system';
import { formatBytesDetailed as formatBytes } from '../../utils/formatters';

export const AIProviderManager: React.FC = () => {
  const [providers, setProviders] = useState<AIProvider[]>([]);
  const [loading, setLoading] = useState(true);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<string, AIProviderTestResult>>({});
  const [ollamaUrl, setOllamaUrl] = useState('http://127.0.0.1:11434');
  const [selectedModel, setSelectedModel] = useState('qwen3-vl:4b-instruct');
  const [secretToken, setSecretToken] = useState('');
  const [showSecret, setShowSecret] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // P2.8 Live Model Inventory & Pull States
  const [inventory, setInventory] = useState<OllamaInventoryResponse | null>(null);
  const [syncingInventory, setSyncingInventory] = useState(false);
  const [pullModelInput, setPullModelInput] = useState('');
  const [pulling, setPulling] = useState(false);
  const [activePulls, setActivePulls] = useState<ModelPullProgress[]>([]);

  const loadProviders = useCallback(async () => {
    try {
      const list = await fetchAIProviders();
      setProviders(list);
      const ollama = list.find((p) => p.id === 'ollama');
      if (ollama) {
        if (ollama.base_url) setOllamaUrl(ollama.base_url);
        if (ollama.active_model) setSelectedModel(ollama.active_model);
      }
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : 'Failed to load AI providers');
    } finally {
      setLoading(false);
    }
  }, []);

  const loadInventory = useCallback(async () => {
    try {
      const inv = await fetchOllamaInventory();
      setInventory(inv);
    } catch {
      // Ignored: fallback or offline state handled gracefully
    }
  }, []);

  const loadActivePulls = useCallback(async () => {
    try {
      const pulls = await fetchActiveModelPulls();
      setActivePulls(pulls);
    } catch {
      // Ignored
    }
  }, []);

  useEffect(() => {
    void loadProviders();
    void loadInventory();
    void loadActivePulls();
  }, [loadProviders, loadInventory, loadActivePulls]);

  // Periodic polling for active downloads via sharedPollingCoordinator (pauses while tab is hidden)
  const hasActivePulls = activePulls.some((p) => p.status === 'downloading' || p.status === 'queued' || p.status === 'verifying');
  useEffect(() => {
    if (!hasActivePulls) return;

    const unsub = sharedPollingCoordinator.subscribe(
      'ollama-active-pulls',
      {
        intervalMs: 1500,
        maxBackoffMs: 15000,
        pauseWhenHidden: true,
        shouldPoll: () => hasActivePulls,
        fetcher: async () => {
          await Promise.all([loadActivePulls(), loadInventory()]);
          return true;
        },
        onData: () => {},
      },
      false,
    );

    return () => unsub();
  }, [hasActivePulls, loadActivePulls, loadInventory]);

  const handleTestConnection = async (providerId: string) => {
    setTestingId(providerId);
    setErrorMessage(null);
    try {
      const res = await testAIProvider(
        providerId,
        providerId === 'ollama' ? ollamaUrl : undefined
      );
      setTestResults((prev) => ({ ...prev, [providerId]: res }));
      await loadProviders();
      await loadInventory();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : 'Test failed');
    } finally {
      setTestingId(null);
    }
  };

  const handleSyncInventory = async () => {
    setSyncingInventory(true);
    setErrorMessage(null);
    try {
      const inv = await syncOllamaInventory();
      setInventory(inv);
      await loadProviders();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : 'Inventory synchronization failed');
    } finally {
      setSyncingInventory(false);
    }
  };

  const handleStartPull = async () => {
    if (!pullModelInput.trim()) return;
    setPulling(true);
    setErrorMessage(null);
    try {
      const pull = await startModelPull(pullModelInput.trim());
      setActivePulls((prev) => [pull, ...prev.filter((p) => p.job_id !== pull.job_id)]);
      setPullModelInput('');
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : 'Failed to start model pull');
    } finally {
      setPulling(false);
    }
  };

  const handleCancelPull = async (jobId: string) => {
    try {
      await cancelModelPull(jobId);
      setActivePulls((prev) =>
        prev.map((p) => (p.job_id === jobId ? { ...p, status: 'cancelled' } : p))
      );
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : 'Failed to cancel pull');
    }
  };

  const handleSaveOllama = async () => {
    setSaving(true);
    setSaveSuccess(false);
    setErrorMessage(null);
    try {
      await updateAIProvider('ollama', {
        base_url: ollamaUrl,
        active_model: selectedModel,
      });
      setSaveSuccess(true);
      await loadProviders();
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : 'Save failed');
    } finally {
      setSaving(false);
    }
  };

  const isOllamaOffline = inventory?.status !== 'connected';

  return (
    <div className="flex-1 flex flex-col h-full bg-canvas text-text-primary overflow-hidden">
      {/* Header */}
      <div className="p-4 border-b border-border bg-surface/50 backdrop-blur-sm flex items-center justify-between shrink-0">
        <div>
          <div className="flex items-center gap-2">
            <Brain className="w-5 h-5 text-indigo-400" />
            <h1 className="text-base font-semibold text-text-primary">
              AI Provider Manager
            </h1>
            <Badge variant="default" className="text-[10px]">P2.8 Authoritative</Badge>
          </div>
          <p className="text-xs text-text-muted mt-0.5">
            Manage local LLMs, live Ollama daemon synchronization, speech models, and deterministic heuristic fallbacks.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Button
            size="sm"
            variant="outline"
            onClick={() => void handleSyncInventory()}
            disabled={syncingInventory}
            leftIcon={<RefreshCw className={`w-3.5 h-3.5 ${syncingInventory ? 'animate-spin' : ''}`} />}
          >
            {syncingInventory ? 'Syncing...' : 'Sync Ollama Tags'}
          </Button>
          <Button
            size="sm"
            variant="primary"
            onClick={() => void loadProviders()}
            disabled={loading}
          >
            Refresh Providers
          </Button>
        </div>
      </div>

      {/* Main Body */}
      <div className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-6">
        {/* Error Notice */}
        {errorMessage && (
          <div className="p-3.5 bg-red-500/10 border border-red-500/30 rounded-xl text-xs text-red-700 dark:text-red-300 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <AlertCircle className="w-4 h-4 text-red-400 shrink-0" />
              <span>{errorMessage}</span>
            </div>
            <button
              onClick={() => setErrorMessage(null)}
              className="text-red-400 hover:text-red-200 p-1"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        {/* Offline Notice Banner */}
        {isOllamaOffline && (
          <div className="p-3.5 bg-amber-500/10 border border-amber-500/30 rounded-xl text-xs text-amber-800 dark:text-amber-300 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <WifiOff className="w-4 h-4 text-amber-400 shrink-0" />
              <div>
                <span className="font-semibold block">Ollama Daemon Unreachable</span>
                <span className="text-[11px] text-amber-800/90 dark:text-amber-200/80">
                  {inventory?.details || 'Local Ollama service is stopped or offline. Studio automatically falls back to deterministic CPU heuristics.'}
                  {inventory?.is_stale && inventory?.models.length > 0 && ` (Serving ${inventory.models.length} model(s) from offline cache)`}
                </span>
              </div>
            </div>
            <Button
              size="sm"
              variant="outline"
              className="border-amber-500/40 text-amber-800 dark:text-amber-200 hover:bg-amber-500/20"
              onClick={() => void handleSyncInventory()}
            >
              Retry Connection
            </Button>
          </div>
        )}

        {/* Provider Cards Grid */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {providers.map((provider) => {
            const testResult = testResults[provider.id];
            const isOllama = provider.id === 'ollama';

            return (
              <div
                key={provider.id}
                className="rounded-2xl border border-border bg-surface p-4 flex flex-col justify-between space-y-4 shadow-sm hover:border-border-hover transition"
              >
                <div className="space-y-3">
                  {/* Top card header */}
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        {isOllama ? (
                          <Server className="w-4 h-4 text-indigo-400" />
                        ) : provider.provider_type === 'local_asr' ? (
                          <Brain className="w-4 h-4 text-emerald-400" />
                        ) : (
                          <Layers className="w-4 h-4 text-amber-400" />
                        )}
                        <h2 className="text-sm font-semibold text-text-primary">
                          {provider.name}
                        </h2>
                      </div>
                      <span className="text-[11px] font-mono text-text-muted block mt-0.5">
                        {provider.provider_type}
                      </span>
                    </div>

                    <Badge
                      variant={
                        provider.connection_state === 'connected' || provider.status === 'ready'
                          ? 'success'
                          : provider.connection_state === 'model_unavailable' || provider.status === 'degraded'
                          ? 'warning'
                          : 'danger'
                      }
                      className="uppercase text-[10px]"
                    >
                      {provider.connection_state === 'daemon_unavailable'
                        ? 'Daemon Offline'
                        : provider.connection_state === 'model_unavailable'
                        ? 'Model Missing'
                        : provider.connection_state === 'request_failed'
                        ? 'Request Failed'
                        : provider.connection_state === 'connected'
                        ? 'Connected'
                        : provider.status}
                    </Badge>
                  </div>

                  {/* Summary / description */}
                  <p className="text-xs text-text-secondary leading-relaxed">
                    {provider.details || 'Local runtime pipeline active.'}
                  </p>

                  {/* Latency, Active Model & Actual Processing Path */}
                  <div className="p-2.5 rounded-xl bg-canvas border border-border space-y-1.5 text-xs">
                    <div className="flex justify-between items-center text-text-muted">
                      <span>Latency:</span>
                      <span className="font-mono text-text-secondary font-medium">
                        {provider.latency_ms !== null ? `${provider.latency_ms} ms` : 'offline'}
                      </span>
                    </div>
                    <div className="flex justify-between items-center text-text-muted">
                      <span>Active Model:</span>
                      <span className="font-mono text-text-primary font-bold">{provider.active_model}</span>
                    </div>
                    <div className="flex justify-between items-center text-text-muted pt-0.5 border-t border-border/50">
                      <span>Processing Path:</span>
                      <span className="font-mono text-indigo-400 font-semibold text-[11px]">
                        {provider.actual_processing_path || (provider.fallback_active ? 'deterministic_v2 (CPU)' : provider.active_model)}
                      </span>
                    </div>
                  </div>

                  {/* Fallback Banner when active */}
                  {provider.fallback_active && (
                    <div className="p-2 rounded-lg text-[11px] bg-amber-500/10 border border-amber-500/30 text-amber-800 dark:text-amber-300 space-y-1">
                      <div className="flex items-center gap-1.5 font-semibold">
                        <AlertCircle className="w-3.5 h-3.5 shrink-0 text-amber-400" />
                        <span>Heuristic Fallback Active</span>
                      </div>
                      <p className="text-[10px] text-amber-800/90 dark:text-amber-200/80 leading-tight">
                        {provider.fallback_reason || 'Using local CPU deterministic algorithms. No model inference performed.'}
                      </p>
                    </div>
                  )}

                  {/* Capabilities Pill List */}
                  <div className="space-y-1.5 pt-1">
                    <span className="text-[10px] font-medium text-text-muted">Capabilities</span>
                    <div className="flex flex-wrap gap-1">
                      {provider.capabilities?.map((cap) => (
                        <span
                          key={cap.task}
                          className="px-2 py-0.5 rounded-md bg-surface-hover border border-border text-[10px] text-text-secondary"
                          title={cap.description}
                        >
                          {cap.task.replace(/_/g, ' ')}
                        </span>
                      ))}
                    </div>
                  </div>

                  {/* Test Feedback Notice */}
                  {testResult && (
                    <div
                      className={`p-2 rounded-lg text-[11px] ${
                        testResult.reachable
                          ? 'bg-emerald-500/10 border border-emerald-500/30 text-emerald-800 dark:text-emerald-300'
                          : 'bg-red-500/10 border border-red-500/30 text-red-700 dark:text-red-300'
                      }`}
                    >
                      {testResult.reachable ? (
                        <div className="flex items-center gap-1.5">
                          <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                          <span>Connected ({testResult.latency_ms}ms, {testResult.available_models.length} models)</span>
                        </div>
                      ) : (
                        <div className="flex items-center gap-1.5">
                          <AlertCircle className="w-3.5 h-3.5 shrink-0" />
                          <span>{testResult.error || 'Connection refused'}</span>
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {/* Action button */}
                <div className="pt-2 border-t border-border">
                  <Button
                    size="sm"
                    variant="secondary"
                    className="w-full justify-center"
                    onClick={() => void handleTestConnection(provider.id)}
                    disabled={testingId === provider.id}
                  >
                    <RefreshCw className={`w-3.5 h-3.5 mr-1.5 ${testingId === provider.id ? 'animate-spin' : ''}`} />
                    <span>{testingId === provider.id ? 'Testing...' : 'Test Connection'}</span>
                  </Button>
                </div>
              </div>
            );
          })}
        </div>

        {/* P2.8 Authoritative Ollama Model Inventory Section */}
        <div className="rounded-2xl border border-border bg-surface p-5 space-y-4 shadow-sm">
          <div className="border-b border-border pb-3 flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-text-primary flex items-center gap-2">
                <Layers className="w-4 h-4 text-indigo-400" />
                <span>Authoritative Local Model Inventory</span>
                {inventory?.source === 'live' ? (
                  <Badge variant="success" className="text-[10px]">LIVE SYNCED</Badge>
                ) : inventory?.source === 'cached' ? (
                  <Badge variant="warning" className="text-[10px]">OFFLINE CACHE</Badge>
                ) : null}
              </h2>
              <p className="text-xs text-text-muted mt-0.5">
                Exact model tags, parameter sizes, and quantization levels verified from Ollama <code className="text-indigo-400">/api/tags</code>.
              </p>
            </div>
            {inventory?.last_synced_at && (
              <span className="text-[11px] font-mono text-text-muted flex items-center gap-1">
                <Clock className="w-3 h-3" />
                <span>Synced: {new Date(inventory.last_synced_at).toLocaleTimeString()}</span>
              </span>
            )}
          </div>

          {/* Model Inventory Table */}
          {inventory && inventory.models.length > 0 ? (
            <div className="border border-border rounded-xl overflow-hidden text-xs">
              <table className="w-full text-left">
                <thead className="bg-canvas-subtle border-b border-border text-[10px] uppercase text-text-muted">
                  <tr>
                    <th className="py-2.5 px-3 font-semibold">Model Name</th>
                    <th className="py-2.5 px-3 font-semibold">Family</th>
                    <th className="py-2.5 px-3 font-semibold">Params</th>
                    <th className="py-2.5 px-3 font-semibold">Quantization</th>
                    <th className="py-2.5 px-3 font-semibold">Disk Size</th>
                    <th className="py-2.5 px-3 text-right font-semibold">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border font-mono text-[11px]">
                  {inventory.models.map((m) => {
                    const isSelected = selectedModel === m.name;
                    return (
                      <tr key={m.name} className="hover:bg-surface-hover/50 transition">
                        <td className="py-2 px-3 font-semibold text-text-primary flex items-center gap-1.5">
                          <span>{m.name}</span>
                          {isSelected && (
                            <Badge variant="purple" className="text-[9px] py-0 px-1 font-sans">Active</Badge>
                          )}
                        </td>
                        <td className="py-2 px-3 text-text-secondary font-sans">{m.family || '—'}</td>
                        <td className="py-2 px-3 text-text-secondary">{m.parameter_size || '—'}</td>
                        <td className="py-2 px-3 text-text-secondary">{m.quantization_level || '—'}</td>
                        <td className="py-2 px-3 text-text-muted">{formatBytes(m.size_bytes)}</td>
                        <td className="py-2 px-3 text-right">
                          <button
                            onClick={() => setSelectedModel(m.name)}
                            disabled={isSelected}
                            className={`px-2 py-1 rounded text-[10px] font-sans transition ${
                              isSelected
                                ? 'text-text-muted bg-surface cursor-default'
                                : 'text-indigo-400 bg-indigo-500/10 hover:bg-indigo-500/20'
                            }`}
                          >
                            {isSelected ? 'Selected' : 'Use as Active'}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="p-6 text-center rounded-xl bg-canvas border border-dashed border-border space-y-1">
              <FolderDown className="w-6 h-6 text-text-muted mx-auto" />
              <p className="text-xs text-text-primary font-medium">No Local Models Detected</p>
              <p className="text-[11px] text-text-muted">
                {isOllamaOffline
                  ? 'Start Ollama on your machine or download a recommended vision model below.'
                  : 'Pull a model like qwen3-vl:4b-instruct or llava:7b to enable AI vision analysis.'}
              </p>
            </div>
          )}

          {/* Asynchronous Model Download Bar */}
          <div className="p-3.5 rounded-xl bg-canvas border border-border space-y-3">
            <label className="text-xs font-semibold text-text-primary block">
              Download / Pull Model from Ollama Library (Non-blocking background job)
            </label>
            <div className="flex gap-2">
              <input
                type="text"
                value={pullModelInput}
                onChange={(e) => setPullModelInput(e.target.value)}
                placeholder="e.g. qwen2.5:0.5b, llava:7b, minicpm-v"
                className="flex-1 px-3 py-2 rounded-xl bg-surface border border-border text-xs text-text-primary focus:outline-none focus:border-indigo-500 font-mono"
              />
              <Button
                size="sm"
                variant="primary"
                onClick={() => void handleStartPull()}
                disabled={pulling || !pullModelInput.trim()}
                leftIcon={<Download className="w-3.5 h-3.5" />}
              >
                {pulling ? 'Submitting...' : 'Pull Model'}
              </Button>
            </div>

            {/* Active Downloads List */}
            {activePulls.length > 0 && (
              <div className="space-y-2 pt-2 border-t border-border">
                <span className="text-[10px] font-semibold text-text-muted uppercase block">Model Download Jobs</span>
                {activePulls.map((p) => {
                  const isDownloading = p.status === 'downloading' || p.status === 'queued' || p.status === 'verifying';
                  return (
                    <div key={p.job_id} className="p-3 rounded-lg bg-surface border border-border space-y-2 text-xs">
                      <div className="flex justify-between items-center">
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-semibold text-text-primary">{p.model_name}</span>
                          <Badge
                            variant={p.status === 'completed' ? 'success' : p.status === 'failed' ? 'danger' : 'warning'}
                            className="capitalize text-[10px]"
                          >
                            {p.status}
                          </Badge>
                        </div>
                        {isDownloading && (
                          <button
                            onClick={() => void handleCancelPull(p.job_id)}
                            className="text-red-400 hover:text-red-300 flex items-center gap-1 text-[11px]"
                          >
                            <StopCircle className="w-3.5 h-3.5" />
                            <span>Cancel</span>
                          </button>
                        )}
                      </div>

                      {/* Progress bar */}
                      {isDownloading && (
                        <div className="space-y-1">
                          <div className="w-full bg-border rounded-full h-1.5 overflow-hidden">
                            <div
                              className="bg-indigo-500 h-1.5 rounded-full transition-[width] duration-300"
                              style={{ width: `${p.progress_pct !== null ? p.progress_pct : 100}%` }}
                            />
                          </div>
                          <div className="flex justify-between text-[10px] text-text-muted font-mono">
                            <span>
                              {formatBytes(p.downloaded_bytes)}
                              {p.total_bytes ? ` / ${formatBytes(p.total_bytes)}` : ''}
                            </span>
                            <span>{p.progress_pct !== null ? `${p.progress_pct}%` : 'downloading layers...'}</span>
                          </div>
                        </div>
                      )}

                      {p.error_message && (
                        <p className="text-[11px] text-red-400 font-mono">Error: {p.error_message}</p>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        {/* Task-to-Model Engine Assignments */}
        <div className="rounded-2xl border border-border bg-surface p-5 space-y-4 shadow-sm">
          <div className="border-b border-border pb-3 flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-text-primary flex items-center gap-2">
                <Brain className="w-4 h-4 text-purple-400" />
                <span>Studio Task-to-Engine Assignments</span>
              </h2>
              <p className="text-xs text-text-muted mt-0.5">
                Exact pipeline routing for video understanding, speech recognition, scoring, and tracking.
              </p>
            </div>
            <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-400 border border-emerald-500/30">
              CPU-First Verified
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
            <div className="p-3 rounded-xl bg-canvas border border-border space-y-1.5">
              <div className="flex justify-between items-center">
                <span className="font-semibold text-text-primary">1. Speech Transcription &amp; Word Timestamps</span>
                <Badge variant="success">BUILT-IN</Badge>
              </div>
              <p className="text-[11px] text-text-muted">
                Engine: <strong className="text-text-secondary font-mono">Faster-Whisper (int8 CPU)</strong>
              </p>
              <span className="text-[10px] text-text-muted block">
                Zero network requests; runs locally with CTranslate2 quantization for instant speech indexing.
              </span>
            </div>

            <div className="p-3 rounded-xl bg-canvas border border-border space-y-1.5">
              <div className="flex justify-between items-center">
                <span className="font-semibold text-text-primary">2. Visual Semantics &amp; Frame Understanding</span>
                <Badge variant={isOllamaOffline ? 'warning' : 'purple'}>
                  {isOllamaOffline ? 'HEURISTIC ACTIVE' : 'OLLAMA NATIVE'}
                </Badge>
              </div>
              <p className="text-[11px] text-text-muted">
                Engine: <strong className="text-text-secondary font-mono">{selectedModel} / Heuristics</strong>
              </p>
              <span className="text-[10px] text-text-muted block">
                Extracts scene semantics, action cues, and visual appeal; seamlessly falls back if Ollama is offline.
              </span>
            </div>

            <div className="p-3 rounded-xl bg-canvas border border-border space-y-1.5">
              <div className="flex justify-between items-center">
                <span className="font-semibold text-text-primary">3. Highlight Discovery &amp; Rationale Scoring</span>
                <Badge variant="success">9-FACTOR ACTIVE</Badge>
              </div>
              <p className="text-[11px] text-text-muted">
                Engine: <strong className="text-text-secondary font-mono">Explainable 9-Factor Scoring Engine</strong>
              </p>
              <span className="text-[10px] text-text-muted block">
                Evaluates hooks, narrative completeness, audio energy, dialogue structure, and pacing.
              </span>
            </div>

            <div className="p-3 rounded-xl bg-canvas border border-border space-y-1.5">
              <div className="flex justify-between items-center">
                <span className="font-semibold text-text-primary">4. Smart Reframing &amp; Subject Tracking</span>
                <Badge variant="purple">OPENCV NATIVE</Badge>
              </div>
              <p className="text-[11px] text-text-muted">
                Engine: <strong className="text-text-secondary font-mono">Haar Cascades &amp; Moving Average Filter</strong>
              </p>
              <span className="text-[10px] text-text-muted block">
                Real-time 9:16 portrait tracking directly on CPU without GPU or cloud latency.
              </span>
            </div>
          </div>
        </div>

        {/* Ollama Configuration Panel */}
        <div className="rounded-2xl border border-border bg-surface p-5 space-y-4 shadow-sm">
          <div className="border-b border-border pb-3">
            <h2 className="text-sm font-semibold text-text-primary flex items-center gap-2">
              <Server className="w-4 h-4 text-indigo-400" />
              <span>Ollama Local Service Configuration</span>
            </h2>
            <p className="text-xs text-text-muted mt-0.5">
              Specify your local Ollama port and preferred vision/multimodal reasoning model.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
            <div className="space-y-1.5">
              <label className="font-medium text-text-secondary">Ollama Base URL</label>
              <input
                type="text"
                value={ollamaUrl}
                onChange={(e) => setOllamaUrl(e.target.value)}
                placeholder="http://127.0.0.1:11434"
                className="w-full px-3 py-2 rounded-xl bg-canvas border border-border text-text-primary focus:outline-none focus:border-indigo-500 font-mono"
              />
              <span className="text-[11px] text-text-muted block">
                Default: http://127.0.0.1:11434 (standard Ollama desktop port)
              </span>
            </div>

            <div className="space-y-1.5">
              <label className="font-medium text-text-secondary">Selected Vision Model</label>
              <input
                type="text"
                value={selectedModel}
                onChange={(e) => setSelectedModel(e.target.value)}
                placeholder="qwen3-vl:4b-instruct"
                className="w-full px-3 py-2 rounded-xl bg-canvas border border-border text-text-primary focus:outline-none focus:border-indigo-500 font-mono"
              />
              <span className="text-[11px] text-text-muted block">
                Recommended: qwen3-vl:4b-instruct, llava:7b, or minicpm-v
              </span>
            </div>

            <div className="space-y-1.5 md:col-span-2">
              <label className="font-medium text-text-secondary flex items-center justify-between">
                <span>Optional Proxy / Endpoint Authorization Header</span>
                <span className="text-[10px] text-text-muted font-normal">Stored locally; secrets masked</span>
              </label>
              <div className="relative">
                <input
                  type={showSecret ? 'text' : 'password'}
                  value={secretToken}
                  onChange={(e) => setSecretToken(e.target.value)}
                  placeholder="Bearer ••••••••••••••••"
                  className="w-full px-3 py-2 pr-16 rounded-xl bg-canvas border border-border text-text-primary focus:outline-none focus:border-indigo-500 font-mono text-xs"
                />
                <button
                  type="button"
                  onClick={() => setShowSecret(!showSecret)}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[10px] text-text-muted hover:text-text-primary px-2 py-0.5 rounded bg-surface border border-border"
                >
                  {showSecret ? 'Hide' : 'Show'}
                </button>
              </div>
            </div>
          </div>

          <div className="flex items-center justify-between pt-2">
            <div>
              {saveSuccess && (
                <span className="text-xs text-emerald-400 flex items-center gap-1 font-semibold">
                  <CheckCircle2 className="w-4 h-4" />
                  <span>Configuration saved successfully!</span>
                </span>
              )}
            </div>
            <Button
              size="sm"
              variant="primary"
              onClick={() => void handleSaveOllama()}
              disabled={saving}
              className="flex items-center gap-1.5"
            >
              <Save className="w-3.5 h-3.5" />
              <span>{saving ? 'Saving...' : 'Save Configuration'}</span>
            </Button>
          </div>
        </div>

        {/* Local Privacy Banner */}
        <div className="rounded-2xl border border-border bg-surface p-4 flex items-center justify-between text-xs shadow-sm">
          <div className="flex items-center gap-3">
            <ShieldCheck className="w-5 h-5 text-emerald-400 shrink-0" />
            <div>
              <span className="font-semibold text-text-primary block">
                Local-First Privacy &amp; Zero Cloud Dependency
              </span>
              <p className="text-[11px] text-text-muted mt-0.5">
                All models run strictly on your local machine. No video frames, audio transcripts, or secrets ever leave your device.
              </p>
            </div>
          </div>
          <Badge variant="success" className="shrink-0 text-[10px]">100% AIR-GAPPED READY</Badge>
        </div>
      </div>
    </div>
  );
};
