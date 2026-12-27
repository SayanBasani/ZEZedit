import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  CheckCircle2,
  Cpu,
  Download,
  HardDrive,
  Mic,
  Play,
  RefreshCw,
  ShieldCheck,
  Trash2,
  Volume2,
} from 'lucide-react';
import { Card } from '../../components/ui/Card';
import { Button } from '../../components/ui/Button';
import { Badge } from '../../components/ui/Badge';
import { Tooltip } from '../../components/ui/Tooltip';
import {
  deleteKokoroVoiceModel,
  downloadKokoroVoiceModel,
  fetchOfflineVoiceModelsStatus,
  previewTtsVoice,
  verifyKokoroVoiceModel,
} from '../../services/apiClient';
import { OfflineVoiceModelsStatus } from '../../types/creativeStudio';
import { formatBytes } from '../../utils/formatters';

export const OfflineVoiceModelsCard: React.FC = () => {
  const [status, setStatus] = useState<OfflineVoiceModelsStatus | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<boolean>(false);

  const [selectedVoice, setSelectedVoice] = useState<string>('am_michael');
  const [deliveryStyle, setDeliveryStyle] = useState<string>('storytelling');
  const [previewText, setPreviewText] = useState<string>(
    'Watch closely. This offline neural voice adjusts pacing and emotion naturally!'
  );
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const loadStatus = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchOfflineVoiceModelsStatus();
      setStatus(res);
    } catch (err: any) {
      setError(err?.message || 'Failed to inspect offline voice and AI models.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  const handleVerify = async () => {
    setBusyAction('verify');
    setError(null);
    setNotice(null);
    try {
      const res = await verifyKokoroVoiceModel();
      if (res.ok) {
        setNotice(`Checksums verified cleanly (${formatBytes(res.total_bytes)} on disk).`);
      } else {
        setError('One or more Kokoro-82M files are missing or failed checksum verification.');
      }
      await loadStatus();
    } catch (err: any) {
      setError(err?.message || 'Checksum verification failed.');
    } finally {
      setBusyAction(null);
    }
  };

  const handleDownload = async () => {
    setBusyAction('download');
    setError(null);
    setNotice(null);
    try {
      const res = await downloadKokoroVoiceModel(false);
      setNotice(
        `Kokoro-82M v1.0 ready (${formatBytes(Number(res.total_bytes || 0))} verified locally).`
      );
      await loadStatus();
    } catch (err: any) {
      setError(err?.message || 'Model download failed.');
    } finally {
      setBusyAction(null);
    }
  };

  const handleDelete = async () => {
    setBusyAction('delete');
    setError(null);
    setNotice(null);
    setConfirmDelete(false);
    try {
      const res = await deleteKokoroVoiceModel();
      setNotice(`Removed Kokoro-82M weights (${formatBytes(res.freed_bytes)} reclaimed).`);
      await loadStatus();
    } catch (err: any) {
      setError(err?.message || 'Failed to delete model weights.');
    } finally {
      setBusyAction(null);
    }
  };

  const handlePreview = async (voiceId?: string) => {
    const vid = voiceId || selectedVoice;
    setSelectedVoice(vid);
    setBusyAction(`preview:${vid}`);
    setError(null);
    try {
      const url = await previewTtsVoice({
        text: previewText.trim() || 'Welcome to ZezEdit offline neural voice preview.',
        provider_id: status?.kokoro.ready ? 'kokoro_onnx' : undefined,
        voice_id: vid,
        delivery_style: deliveryStyle,
      });
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      setPreviewUrl(url);
      window.setTimeout(() => {
        audioRef.current?.play()?.catch(() => {});
      }, 60);
    } catch (err: any) {
      setError(err?.message || 'Voice preview failed.');
    } finally {
      setBusyAction(null);
    }
  };

  const kokoro = status?.kokoro;
  const maleVoices = (kokoro?.voices || []).filter((v) => v.gender === 'male');
  const femaleVoices = (kokoro?.voices || []).filter((v) => v.gender === 'female');

  return (
    <Card className="space-y-4" data-testid="offline-voice-models-card">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-3">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-indigo-500/15 border border-indigo-500/35 flex items-center justify-center text-indigo-700 dark:text-indigo-300">
            <Volume2 className="w-4 h-4" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold text-text-primary">
                Offline Voice &amp; AI Models
              </h2>
              <Badge variant={kokoro?.ready ? 'success' : 'warning'} className="text-[10px]">
                {loading ? 'Checking...' : kokoro?.ready ? 'Kokoro-82M Ready' : 'Weights Missing'}
              </Badge>
            </div>
            <p className="text-xs text-text-muted mt-0.5">
              Unified local model inventory for 100% offline neural narration, speech-to-text, and Ollama LLMs.
            </p>
          </div>
        </div>
        <Button
          size="sm"
          variant="outline"
          disabled={loading || busyAction !== null}
          onClick={() => void loadStatus()}
          leftIcon={<RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />}
        >
          Refresh
        </Button>
      </div>

      {notice && (
        <div className="px-3 py-2 rounded-lg bg-emerald-500/10 border border-emerald-500/35 text-xs text-emerald-800 dark:text-emerald-300 flex items-center gap-2">
          <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
          <span>{notice}</span>
        </div>
      )}
      {error && (
        <div className="px-3 py-2 rounded-lg bg-red-500/10 border border-red-500/35 text-xs text-red-700 dark:text-red-300">
          {error}
        </div>
      )}

      {/* Kokoro-82M Offline Neural Voice Row */}
      <div className="p-3.5 rounded-xl bg-canvas border border-border space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="space-y-0.5">
            <div className="flex items-center gap-2">
              <span className="text-xs font-semibold text-text-primary">
                {kokoro?.display_name || 'Kokoro-82M v1.0 (Offline Neural TTS)'}
              </span>
              <span className="text-[10px] font-mono text-text-muted">
                {kokoro?.license || 'Apache-2.0'} · 100% Offline CPU
              </span>
            </div>
            <p className="text-[11px] text-text-secondary flex items-center gap-1.5">
              <HardDrive className="w-3 h-3 text-text-muted" />
              {kokoro
                ? `${formatBytes(kokoro.size_bytes)} on disk · ${kokoro.voice_count} male/female neural voices`
                : 'Inspecting local weights...'}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="outline"
              disabled={!kokoro?.weights_ready || busyAction !== null}
              onClick={() => void handleVerify()}
              data-testid="kokoro-verify-btn"
              leftIcon={<ShieldCheck className="w-3.5 h-3.5" />}
            >
              {busyAction === 'verify' ? 'Verifying...' : 'Verify'}
            </Button>
            {!kokoro?.weights_ready && (
              <Button
                size="sm"
                variant="primary"
                disabled={busyAction !== null}
                onClick={() => void handleDownload()}
                data-testid="kokoro-download-btn"
                leftIcon={<Download className="w-3.5 h-3.5" />}
              >
                {busyAction === 'download' ? 'Downloading...' : 'Download (~337 MB)'}
              </Button>
            )}
            {kokoro?.weights_ready && !confirmDelete && (
              <Button
                size="sm"
                variant="outline"
                disabled={busyAction !== null}
                onClick={() => setConfirmDelete(true)}
                data-testid="kokoro-delete-btn"
                leftIcon={<Trash2 className="w-3.5 h-3.5 text-red-400" />}
              >
                Delete
              </Button>
            )}
            {confirmDelete && (
              <div className="flex items-center gap-1.5">
                <Button
                  size="sm"
                  variant="danger"
                  disabled={busyAction !== null}
                  onClick={() => void handleDelete()}
                  data-testid="kokoro-confirm-delete-btn"
                >
                  Confirm Delete
                </Button>
                <Button size="sm" variant="outline" onClick={() => setConfirmDelete(false)}>
                  Cancel
                </Button>
              </div>
            )}
          </div>
        </div>

        {/* Live Offline Voice Preview Controls */}
        {kokoro?.ready && (
          <div className="pt-2.5 border-t border-border space-y-2.5">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <input
                type="text"
                value={previewText}
                onChange={(e) => setPreviewText(e.target.value)}
                placeholder="Type a short line to preview..."
                className="sm:col-span-2 h-8 rounded-lg bg-surface border border-border px-2.5 text-xs text-text-primary"
                data-testid="kokoro-preview-input"
              />
              <select
                value={deliveryStyle}
                onChange={(e) => setDeliveryStyle(e.target.value)}
                className="h-8 rounded-lg bg-surface border border-border px-2 text-xs text-text-primary"
                data-testid="kokoro-preview-delivery"
              >
                <option value="storytelling">Storytelling</option>
                <option value="dramatic">Dramatic</option>
                <option value="hype">Energetic / Hype</option>
                <option value="sad">Emotional / Sad</option>
                <option value="suspense">Suspense</option>
                <option value="conversational">Conversational</option>
              </select>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 text-xs">
              <div className="space-y-1">
                <span className="text-[11px] font-medium text-text-secondary">Male Voices</span>
                <div className="flex flex-wrap gap-1.5">
                  {maleVoices.map((v) => (
                    <Tooltip key={v.voice_id} content={`${v.display_name} · ${v.language}`} side="top">
                      <button
                        type="button"
                        disabled={busyAction !== null}
                        onClick={() => void handlePreview(v.voice_id)}
                        data-testid={`preview-voice-${v.voice_id}`}
                        className={`px-2 py-1 rounded-lg border text-[11px] flex items-center gap-1 transition-colors cursor-pointer ${
                          selectedVoice === v.voice_id
                            ? 'bg-indigo-500/15 border-indigo-500/50 text-indigo-700 dark:text-indigo-200'
                            : 'bg-surface border-border text-text-secondary hover:text-text-primary'
                        }`}
                      >
                        <Play className="w-2.5 h-2.5" />
                        {v.display_name.split(' ')[0]}
                      </button>
                    </Tooltip>
                  ))}
                </div>
              </div>
              <div className="space-y-1">
                <span className="text-[11px] font-medium text-text-secondary">Female Voices</span>
                <div className="flex flex-wrap gap-1.5">
                  {femaleVoices.map((v) => (
                    <Tooltip key={v.voice_id} content={`${v.display_name} · ${v.language}`} side="top">
                      <button
                        type="button"
                        disabled={busyAction !== null}
                        onClick={() => void handlePreview(v.voice_id)}
                        data-testid={`preview-voice-${v.voice_id}`}
                        className={`px-2 py-1 rounded-lg border text-[11px] flex items-center gap-1 transition-colors cursor-pointer ${
                          selectedVoice === v.voice_id
                            ? 'bg-indigo-500/15 border-indigo-500/50 text-indigo-700 dark:text-indigo-200'
                            : 'bg-surface border-border text-text-secondary hover:text-text-primary'
                        }`}
                      >
                        <Play className="w-2.5 h-2.5" />
                        {v.display_name.split(' ')[0]}
                      </button>
                    </Tooltip>
                  ))}
                </div>
              </div>
            </div>

            {previewUrl && (
              <audio
                ref={audioRef}
                controls
                src={previewUrl}
                className="w-full h-8 mt-1"
                data-testid="kokoro-preview-audio"
              />
            )}
          </div>
        )}
      </div>

      {/* Compact Local AI Summary Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs">
        <div className="p-2.5 rounded-lg bg-canvas border border-border space-y-0.5">
          <div className="flex items-center justify-between gap-1">
            <span className="font-medium text-text-primary flex items-center gap-1.5">
              <Cpu className="w-3.5 h-3.5 text-sky-600 dark:text-sky-400" />
              Ollama LLMs
            </span>
            <Badge variant={status?.ollama.online ? 'success' : 'default'} className="text-[10px]">
              {status?.ollama.online ? `${status.ollama.models.length} local` : 'Offline'}
            </Badge>
          </div>
          <p className="text-[10px] text-text-muted truncate">
            {status?.ollama.online && status.ollama.models.length > 0
              ? status.ollama.models.join(', ')
              : 'Managed in AI Providers above'}
          </p>
        </div>

        <div className="p-2.5 rounded-lg bg-canvas border border-border space-y-0.5">
          <div className="flex items-center justify-between gap-1">
            <span className="font-medium text-text-primary flex items-center gap-1.5">
              <Mic className="w-3.5 h-3.5 text-emerald-400" />
              Faster-Whisper
            </span>
            <Badge variant={status?.whisper.ready ? 'success' : 'warning'} className="text-[10px]">
              {status?.whisper.ready ? 'Ready' : 'Missing'}
            </Badge>
          </div>
          <p className="text-[10px] text-text-muted">Offline speech-to-text transcription</p>
        </div>

        <div className="p-2.5 rounded-lg bg-canvas border border-border space-y-0.5">
          <div className="flex items-center justify-between gap-1">
            <span className="font-medium text-text-primary flex items-center gap-1.5">
              <Volume2 className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400" />
              Windows SAPI
            </span>
            <Badge variant={status?.windows_sapi.ready ? 'default' : 'warning'} className="text-[10px]">
              {status?.windows_sapi.ready ? 'Fallback' : 'N/A'}
            </Badge>
          </div>
          <p className="text-[10px] text-text-muted">Built-in backup if Kokoro is removed</p>
        </div>
      </div>
    </Card>
  );
};
