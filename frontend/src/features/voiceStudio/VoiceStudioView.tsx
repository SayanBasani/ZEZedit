import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  AudioLines,
  CheckCircle2,
  Loader2,
  Mic,
  RefreshCw,
  ShieldCheck,
  Sliders,
  XCircle,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import {
  cancelVoiceJob,
  createVoiceJob,
  fetchAllMedia,
  fetchVoiceJobs,
  fetchVoiceProfiles,
  fetchVoiceProviders,
  inspectVoiceAudio,
  runVoicePreflight,
} from '../../services/apiClient';
import { MediaAssetItem } from '../../types/projects';
import {
  AudioInspectionResponse,
  VoiceJobResponse,
  VoicePreflightResponse,
  VoiceProfileResponse,
  VoiceProviderInfo,
} from '../../types/voiceStudio';

function providerBadgeVariant(status: string): 'success' | 'warning' | 'danger' | 'info' | 'default' {
  if (status === 'available_verified') return 'success';
  if (status === 'unsupported_hardware') return 'danger';
  if (status === 'missing_weights' || status === 'missing_dependencies') return 'warning';
  return 'default';
}

function jobBadgeVariant(status: string): 'success' | 'warning' | 'danger' | 'info' | 'default' {
  if (status === 'completed') return 'success';
  if (status === 'failed') return 'danger';
  if (status === 'cancelled') return 'warning';
  return 'info';
}

export interface VoiceStudioViewProps {
  initialProviders?: VoiceProviderInfo[];
  initialProfiles?: VoiceProfileResponse[];
  initialAssets?: MediaAssetItem[];
  initialInspection?: AudioInspectionResponse;
  initialJobs?: VoiceJobResponse[];
}

export const VoiceStudioView: React.FC<VoiceStudioViewProps> = ({
  initialProviders,
  initialProfiles,
  initialAssets,
  initialInspection,
  initialJobs,
}) => {
  const [providers, setProviders] = useState<VoiceProviderInfo[]>(initialProviders || []);
  const [profiles, setProfiles] = useState<VoiceProfileResponse[]>(initialProfiles || []);
  const [assets, setAssets] = useState<MediaAssetItem[]>(initialAssets || []);
  const [jobs, setJobs] = useState<VoiceJobResponse[]>(initialJobs || []);
  const [inspection, setInspection] = useState<AudioInspectionResponse | null>(
    initialInspection || null
  );

  const [selectedAssetId, setSelectedAssetId] = useState<string>(initialAssets?.[0]?.id || '');
  const [selectedProviderId, setSelectedProviderId] = useState<string>(
    initialProviders?.[0]?.provider_id || ''
  );
  const [selectedProfileId, setSelectedProfileId] = useState<string>(initialProfiles?.[0]?.id || '');
  const [speakerLabel, setSpeakerLabel] = useState<string>('speaker_0');
  const [mode, setMode] = useState<'preview' | 'full' | 'extract_only'>('preview');
  const [authConfirmed, setAuthConfirmed] = useState<boolean>(false);
  const [authStatement] = useState<string>('');
  const [voiceGain, setVoiceGain] = useState<number>(1.0);
  const [bgGain, setBgGain] = useState<number>(1.0);
  const [targetLufs] = useState<number>(-16);
  const [preserveBg, setPreserveBg] = useState<boolean>(true);
  const [remuxVideo, setRemuxVideo] = useState<boolean>(true);
  const [preflight, setPreflight] = useState<VoicePreflightResponse | null>(null);

  const [loading, setLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadAll = async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [provRes, profRes, mediaRes, jobRes] = await Promise.all([
        fetchVoiceProviders(),
        fetchVoiceProfiles(),
        fetchAllMedia(),
        fetchVoiceJobs(),
      ]);
      setProviders(provRes);
      setProfiles(profRes);
      const validAssets = (mediaRes.items || []).filter(
        (a) => a.media_type === 'video' || a.media_type === 'audio'
      );
      setAssets(validAssets);
      setJobs(jobRes);
      if (!selectedAssetId && validAssets.length) setSelectedAssetId(validAssets[0].id);
      if (!selectedProviderId && provRes.length) setSelectedProviderId(provRes[0].provider_id);
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to load Voice Studio.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!initialProviders) {
      void loadAll();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const selectedAsset = useMemo(
    () => assets.find((a) => a.id === selectedAssetId) || null,
    [assets, selectedAssetId]
  );
  const selectedProvider = useMemo(
    () => providers.find((p) => p.provider_id === selectedProviderId) || null,
    [providers, selectedProviderId]
  );

  const canStart = Boolean(
    selectedAsset &&
      selectedProvider &&
      preflight?.eligible &&
      (mode === 'extract_only' ||
        (authConfirmed && selectedProvider.availability_status === 'available_verified'))
  );

  const handleInspectAudio = async () => {
    if (!selectedAsset) return;
    setErrorMsg(null);
    try {
      const res = await inspectVoiceAudio(selectedAsset.project_id, selectedAsset.id);
      setInspection(res);
    } catch (err: any) {
      setErrorMsg(err?.message || 'Audio inspection failed.');
    }
  };

  const handlePreflight = async () => {
    if (!selectedAsset || !selectedProvider) return;
    setErrorMsg(null);
    try {
      const res = await runVoicePreflight({
        project_id: selectedAsset.project_id,
        source_asset_id: selectedAsset.id,
        provider_id: selectedProvider.provider_id,
        mode,
        voice_profile_id: selectedProfileId || null,
        selected_speaker_label: speakerLabel,
        authorization_confirmed: authConfirmed,
        authorization_statement: authStatement,
        voice_gain: voiceGain,
        background_gain: bgGain,
        target_lufs: targetLufs,
        preserve_background: preserveBg,
      });
      setPreflight(res);
    } catch (err: any) {
      setErrorMsg(err?.message || 'Voice Studio preflight failed.');
    }
  };

  const handleStartJob = async () => {
    if (!selectedAsset || !selectedProvider || !canStart) return;
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const created = await createVoiceJob({
        project_id: selectedAsset.project_id,
        source_asset_id: selectedAsset.id,
        provider_id: selectedProvider.provider_id,
        mode,
        voice_profile_id: selectedProfileId || null,
        selected_speaker_label: speakerLabel,
        authorization_confirmed: authConfirmed,
        authorization_statement: authStatement,
        voice_gain: voiceGain,
        background_gain: bgGain,
        target_lufs: targetLufs,
        preserve_background: preserveBg,
        remux_to_video: remuxVideo,
        idempotency_key: `vs_${selectedAsset.id}_${mode}_${Date.now()}`,
      });
      setJobs((prev) => [created, ...prev]);
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to start Voice Studio job.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancel = async (jobId: string) => {
    setErrorMsg(null);
    try {
      const updated = await cancelVoiceJob(jobId);
      setJobs((prev) => prev.map((j) => (j.id === jobId ? updated : j)));
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to cancel Voice Studio job.');
    }
  };

  return (
    <div className="space-y-6">
      <div className="p-4 rounded-xl bg-surface border border-border flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-bold text-text-primary flex items-center gap-2">
            <Mic className="w-4 h-4 text-indigo-400" />
            ZEZ Voice Studio (Audio Processing &amp; Authorized Voice Conversion)
          </h2>
          <p className="text-xs text-text-muted mt-0.5">
            Extract, inspect, separate, and transform authorized speaker audio with EBU R128 loudness normalization, source preservation, and ZEZ Publish asset registration.
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => void loadAll()}
          disabled={loading}
          leftIcon={<RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />}
        >
          Refresh
        </Button>
      </div>

      {errorMsg && (
        <div className="p-3 rounded-lg bg-red-950/60 border border-red-800/60 text-xs text-red-200 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 text-red-400 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* 1. Input & Audio Inspection */}
        <div className="p-4 rounded-xl bg-surface border border-border space-y-3">
          <h3 className="text-xs font-bold uppercase tracking-wider text-text-secondary flex items-center gap-2">
            <AudioLines className="w-4 h-4 text-indigo-400" />
            1. Source Asset &amp; Audio Inspection
          </h3>
          {assets.length === 0 ? (
            <div className="p-3 rounded-lg bg-canvas border border-border text-xs text-text-muted">
              No video or audio assets found. Import a media asset in Projects first.
            </div>
          ) : (
            <div className="flex flex-col sm:flex-row gap-2">
              <select
                aria-label="Voice Studio Source Asset"
                value={selectedAssetId}
                onChange={(e) => {
                  setSelectedAssetId(e.target.value);
                  setInspection(null);
                  setPreflight(null);
                }}
                className="flex-1 rounded-lg bg-canvas border border-border px-3 py-2 text-xs text-text-secondary"
              >
                {assets.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.original_filename} ({a.media_type})
                  </option>
                ))}
              </select>
              <Button variant="outline" size="sm" onClick={() => void handleInspectAudio()}>
                Inspect Audio
              </Button>
            </div>
          )}

          {inspection && (
            <div className="p-3 rounded-lg bg-canvas border border-border text-[11px] text-text-secondary space-y-1">
              <div className="font-semibold text-text-primary">
                Original Source Audio: {inspection.has_audio ? `${inspection.codec || 'audio'} • ${inspection.sample_rate || '?'} Hz • ${inspection.channels || '?'} ch` : 'No Audio Stream'}
              </div>
              <div className="font-mono text-text-muted">
                Duration: {inspection.duration_seconds}s • Silences: {inspection.silence_segments_count} • Peak: {inspection.max_volume_db ?? '?'} dB • Mean: {inspection.mean_volume_db ?? '?'} dB
              </div>
              {inspection.warnings.map((w, idx) => (
                <div key={idx} className="text-amber-300">{w}</div>
              ))}
            </div>
          )}
        </div>

        {/* 2. Audio & Voice Providers */}
        <div className="p-4 rounded-xl bg-surface border border-border space-y-3">
          <h3 className="text-xs font-bold uppercase tracking-wider text-text-secondary">
            2. Voice &amp; Separation Providers
          </h3>
          <div className="space-y-2">
            {providers.map((prov) => (
              <button
                key={prov.provider_id}
                type="button"
                onClick={() => {
                  setSelectedProviderId(prov.provider_id);
                  setPreflight(null);
                }}
                className={`w-full text-left p-3 rounded-lg border transition space-y-1 text-xs ${
                  prov.provider_id === selectedProviderId
                    ? 'border-indigo-500 bg-indigo-950/25'
                    : 'border-border bg-canvas'
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-bold text-text-primary">{prov.display_name}</span>
                  <div className="flex items-center gap-1.5">
                    <Badge variant="default">{prov.capability}</Badge>
                    <Badge variant={providerBadgeVariant(prov.availability_status)}>
                      {prov.availability_status}
                    </Badge>
                  </div>
                </div>
                <div className="text-[11px] text-text-muted">{prov.availability_reason}</div>
                <div className="text-[10px] font-mono text-text-muted">
                  License: {prov.license_name} • Env: {prov.required_env} (Python {prov.required_python})
                </div>
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* 3. Authorization, Mixing & Execution */}
      <div className="p-4 rounded-xl bg-surface border border-border space-y-4">
        <h3 className="text-xs font-bold uppercase tracking-wider text-text-secondary flex items-center gap-2">
          <Sliders className="w-4 h-4 text-indigo-400" />
          3. Speaker Selection, Authorization &amp; Mixing Controls
        </h3>

        <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
          <div>
            <label className="block text-[11px] text-text-muted mb-1">Processing Mode</label>
            <select
              aria-label="Voice Processing Mode"
              value={mode}
              onChange={(e) => {
                setMode(e.target.value as 'preview' | 'full' | 'extract_only');
                setPreflight(null);
              }}
              className="w-full rounded bg-canvas border border-border px-2.5 py-1.5 text-text-secondary"
            >
              <option value="extract_only">Extract &amp; Normalize Audio Only (CPU)</option>
              <option value="preview">Voice Conversion Preview (5s)</option>
              <option value="full">Full Voice Conversion</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] text-text-muted mb-1">Target Speaker</label>
            <input
              type="text"
              value={speakerLabel}
              onChange={(e) => setSpeakerLabel(e.target.value)}
              className="w-full rounded bg-canvas border border-border px-2.5 py-1.5 text-text-secondary"
            />
          </div>
          <div>
            <label className="block text-[11px] text-text-muted mb-1">Authorized Voice Profile</label>
            <select
              aria-label="Authorized Voice Profile"
              value={selectedProfileId}
              onChange={(e) => setSelectedProfileId(e.target.value)}
              className="w-full rounded bg-canvas border border-border px-2.5 py-1.5 text-text-secondary"
            >
              <option value="">None (Speaker Track Only)</option>
              {profiles.map((vp) => (
                <option key={vp.id} value={vp.id}>
                  {vp.name} ({vp.owner_authorized ? 'Authorized' : 'Unverified'})
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-1">
            <label className="block text-[11px] text-text-muted">
              Voice Gain: {voiceGain.toFixed(2)} • BG: {bgGain.toFixed(2)} • {targetLufs} LUFS
            </label>
            <div className="flex gap-2">
              <input
                type="range"
                min={0}
                max={2}
                step={0.1}
                value={voiceGain}
                onChange={(e) => setVoiceGain(Number(e.target.value))}
                className="w-1/2"
              />
              <input
                type="range"
                min={0}
                max={2}
                step={0.1}
                value={bgGain}
                onChange={(e) => setBgGain(Number(e.target.value))}
                className="w-1/2"
              />
            </div>
          </div>
        </div>

        <div className="p-3 rounded-lg bg-canvas border border-border space-y-2 text-xs">
          <div className="font-semibold text-text-primary flex items-center gap-1.5">
            <ShieldCheck className="w-4 h-4 text-emerald-400" />
            Voice Transformation Authorization Safeguard
          </div>
          <label className="flex items-center gap-2 text-text-secondary cursor-pointer">
            <input
              type="checkbox"
              checked={authConfirmed}
              onChange={(e) => setAuthConfirmed(e.target.checked)}
            />
            I confirm I own or have explicit authorization from the speaker/voice owner to transform this audio, and will not impersonate another person.
          </label>
          <div className="flex flex-wrap gap-4 text-[11px] text-text-secondary">
            <label className="flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={preserveBg}
                onChange={(e) => setPreserveBg(e.target.checked)}
              />
              Preserve Music &amp; Ambience
            </label>
            <label className="flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={remuxVideo}
                onChange={(e) => setRemuxVideo(e.target.checked)}
              />
              Remux into New Video Output
            </label>
          </div>
        </div>

        {preflight && (
          <div
            className={`p-3 rounded-lg border text-xs space-y-1 ${
              preflight.eligible
                ? 'bg-emerald-950/40 border-emerald-800/50 text-emerald-200'
                : 'bg-amber-950/40 border-amber-800/50 text-amber-200'
            }`}
          >
            <div className="font-semibold flex items-center gap-2">
              {preflight.eligible ? (
                <CheckCircle2 className="w-4 h-4 text-emerald-400" />
              ) : (
                <AlertTriangle className="w-4 h-4 text-amber-400" />
              )}
              <span>
                Preflight: {preflight.eligible ? 'Ready' : `Blocked (${preflight.blocker_code})`}
              </span>
            </div>
            {preflight.blocker_message && <div>{preflight.blocker_message}</div>}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-end gap-2 pt-2 border-t border-border">
          <Button
            variant="outline"
            size="sm"
            disabled={!selectedAsset || !selectedProvider}
            onClick={() => void handlePreflight()}
          >
            Run Preflight Check
          </Button>
          <Button
            variant="primary"
            size="sm"
            disabled={!canStart || submitting}
            onClick={() => void handleStartJob()}
            leftIcon={submitting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Mic className="w-3.5 h-3.5" />}
          >
            Start Voice Studio Job
          </Button>
        </div>
      </div>

      {/* 4. Jobs & Exported Outputs */}
      <div className="p-4 rounded-xl bg-surface border border-border space-y-3">
        <h3 className="text-xs font-bold uppercase tracking-wider text-text-secondary">
          4. Voice Studio Jobs &amp; Registered Outputs ({jobs.length})
        </h3>
        {jobs.length === 0 ? (
          <div className="p-3 rounded-lg bg-canvas border border-border text-xs text-text-muted">
            No Voice Studio jobs yet.
          </div>
        ) : (
          <div className="space-y-2">
            {jobs.map((job) => {
              const canCancel = !['completed', 'failed', 'cancelled'].includes(job.status);
              return (
                <div
                  key={job.id}
                  className="p-3 rounded-lg bg-canvas border border-border flex flex-col md:flex-row md:items-center justify-between gap-3 text-xs"
                >
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-bold text-text-primary">{job.model_id}</span>
                      <Badge variant={jobBadgeVariant(job.status)}>{job.status}</Badge>
                      <span className="text-text-muted font-mono">
                        {job.mode} • {job.progress_pct.toFixed(0)}% ({job.current_stage})
                      </span>
                    </div>
                    {job.error_message && <div className="text-amber-300">{job.error_message}</div>}
                    {job.status === 'completed' && job.output_asset_id && (
                      <div className="text-emerald-300">
                        Registered output asset ({job.output_asset_id})
                        {job.output_export_id ? ` & ZEZ Publish export (${job.output_export_id})` : ''}. Original source preserved.
                      </div>
                    )}
                  </div>
                  {canCancel && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => void handleCancel(job.id)}
                      leftIcon={<XCircle className="w-3.5 h-3.5" />}
                    >
                      Cancel
                    </Button>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
