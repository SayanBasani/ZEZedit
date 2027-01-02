import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  Cpu,
  Download,
  HardDrive,
  Layers,
  RefreshCw,
  ShieldCheck,
  Terminal,
  Wrench,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { DependencyToolsManager } from './DependencyToolsManager';
import { Tooltip } from '../../components/ui/Tooltip';
import { formatBytesDetailed as formatBytes } from '../../utils/formatters';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import {
  fetchHardwareCapabilities,
  fetchManagedEnvironments,
  fetchSetupDependencies,
  fetchSetupDiagnostics,
  fetchSetupProfiles,
  fetchUnifiedDiagnostics,
  updateResourceProfile,
} from '../../services/apiClient';
import { UnifiedDiagnosticsResponse } from '../../types/system';
import {
  DependencyCheckItem,
  HardwareCapabilitiesResponse,
  ManagedEnvironmentStatus,
  SetupDiagnosticsResponse,
  SetupProfileSummary,
} from '../../types/setup';

export const SetupDiagnosticsView: React.FC = () => {
  const [diagnostics, setDiagnostics] = useState<SetupDiagnosticsResponse | null>(null);
  const [dependencies, setDependencies] = useState<DependencyCheckItem[]>([]);
  const [environments, setEnvironments] = useState<ManagedEnvironmentStatus[]>([]);
  const [profiles, setProfiles] = useState<SetupProfileSummary[]>([]);
  const [capabilities, setCapabilities] = useState<HardwareCapabilitiesResponse | null>(null);
  const [savingProfile, setSavingProfile] = useState<boolean>(false);
  const [selectedProfile, setSelectedProfile] = useState<string>('all');
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [copiedNotice, setCopiedNotice] = useState<boolean>(false);
  const [unifiedDiag, setUnifiedDiag] = useState<UnifiedDiagnosticsResponse | null>(null);
  const [showAdvanced, setShowAdvanced] = useState<boolean>(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [diag, deps, envs, profs, caps, udiag] = await Promise.all([
        fetchSetupDiagnostics(),
        fetchSetupDependencies(),
        fetchManagedEnvironments(),
        fetchSetupProfiles(),
        fetchHardwareCapabilities(true).catch(() => null),
        fetchUnifiedDiagnostics().catch(() => null),
      ]);
      setDiagnostics(diag);
      setDependencies(deps);
      setEnvironments(envs);
      setProfiles(profs);
      setCapabilities(caps);
      setUnifiedDiag(udiag);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load setup diagnostics.');
    } finally {
      setLoading(false);
    }
  }, []);

  const handleSelectResourceProfile = async (
    prof: 'auto' | 'lite' | 'balanced' | 'performance'
  ) => {
    setSavingProfile(true);
    try {
      const updated = await updateResourceProfile({ profile: prof });
      setCapabilities((prev) => (prev ? { ...prev, active_limits: updated } : prev));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update resource profile.');
    } finally {
      setSavingProfile(false);
    }
  };

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const filteredDeps =
    selectedProfile === 'all'
      ? dependencies
      : dependencies.filter((d) => d.profile === selectedProfile);

  const handleCopyReport = async () => {
    if (!diagnostics) return;
    const payload = JSON.stringify(
      {
        diagnostics,
        profiles: profiles.map((p) => ({ id: p.id, name: p.name, target: p.target_environment })),
        environments,
        dependencies,
      },
      null,
      2
    );
    try {
      await navigator.clipboard.writeText(payload);
      setCopiedNotice(true);
      setTimeout(() => setCopiedNotice(false), 2500);
    } catch {
      // Fallback: download JSON
      handleExportReport();
    }
  };

  const handleExportReport = () => {
    if (!diagnostics) return;
    const payload = JSON.stringify({ diagnostics, profiles, environments, dependencies }, null, 2);
    const blob = new Blob([payload], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `zezedit-setup-diagnostics-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="p-4 sm:p-6 max-w-6xl mx-auto space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold text-text-primary flex items-center gap-2">
            <Wrench className="w-5 h-5 text-indigo-600 dark:text-indigo-400 shrink-0" />
            ZEZ Setup &amp; Runtime Diagnostics
            <Tooltip content="At-a-glance health dashboard. Expand Technical Details below for packages, isolated environments, and setup logs." side="bottom">
              <span className="inline-flex items-center justify-center w-4 h-4 rounded-full border border-border text-[10px] text-text-muted cursor-help">?</span>
            </Tooltip>
          </h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void loadAll()}
            disabled={loading}
            aria-label="Refresh setup diagnostics"
          >
            <RefreshCw className={`w-3.5 h-3.5 mr-1.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </Button>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void handleCopyReport()}
            disabled={!diagnostics}
            aria-label="Copy diagnostic report JSON"
          >
            <Copy className="w-3.5 h-3.5 mr-1.5" />
            {copiedNotice ? 'Copied!' : 'Copy Report'}
          </Button>
          <Button
            variant="primary"
            size="sm"
            onClick={handleExportReport}
            disabled={!diagnostics}
            aria-label="Export diagnostic report JSON"
          >
            <Download className="w-3.5 h-3.5 mr-1.5" />
            Export JSON
          </Button>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="p-3 rounded-lg bg-red-500/10 border border-red-500/30 text-xs text-red-700 dark:text-red-300 flex items-center gap-2"
        >
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* At-a-Glance Plain-English Health Cards (ZE-20.3) */}
      {(capabilities || diagnostics || unifiedDiag) && (
        <div
          data-testid="diagnostics-summary-cards"
          className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs"
        >
          <Card className="p-4 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium text-text-primary flex items-center gap-1.5">
                <Terminal className="w-4 h-4 text-indigo-400" />
                Core Runtime
              </span>
              <Badge
                variant={
                  (capabilities?.ffmpeg.ffmpeg_available ?? unifiedDiag?.tooling.ffmpeg_available ?? Boolean(diagnostics?.ffmpeg_version))
                    ? 'success'
                    : 'danger'
                }
              >
                {(capabilities?.ffmpeg.ffmpeg_available ?? unifiedDiag?.tooling.ffmpeg_available ?? Boolean(diagnostics?.ffmpeg_version))
                  ? 'Ready'
                  : 'Missing'}
              </Badge>
            </div>
            <p className="text-[11px] text-text-secondary">
              Video engine:{' '}
              <span className="font-mono text-text-primary">
                {capabilities?.ffmpeg.active_encoder_family || 'CPU'}
              </span>
              {diagnostics?.node_version ? ` · Node ${diagnostics.node_version}` : ''}
            </p>
          </Card>

          <Card className="p-4 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium text-text-primary flex items-center gap-1.5">
                <Cpu className="w-4 h-4 text-indigo-400" />
                AI &amp; Voice Engines
              </span>
              <Badge variant={capabilities?.ollama.service_reachable ? 'success' : 'default'}>
                {capabilities?.ollama.service_reachable ? 'Ollama Ready' : 'Offline Mode'}
              </Badge>
            </div>
            <p className="text-[11px] text-text-secondary">
              {capabilities?.ollama.installed_models?.length
                ? `${capabilities.ollama.installed_models.length} local LLM model(s) detected`
                : 'CPU-safe local processing active'}
            </p>
          </Card>

          <Card className="p-4 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium text-text-primary flex items-center gap-1.5">
                <HardDrive className="w-4 h-4 text-indigo-400" />
                Storage &amp; Database
              </span>
              <Badge
                variant={
                  unifiedDiag
                    ? unifiedDiag.overall_status === 'healthy'
                      ? 'success'
                      : unifiedDiag.overall_status === 'degraded'
                      ? 'warning'
                      : 'danger'
                    : diagnostics?.database_integrity_ok
                    ? 'success'
                    : 'warning'
                }
              >
                {unifiedDiag
                  ? unifiedDiag.overall_status
                  : diagnostics?.database_integrity_ok
                  ? 'Healthy'
                  : 'Check'}
              </Badge>
            </div>
            <p className="text-[11px] text-text-secondary">
              {diagnostics
                ? `${formatBytes(diagnostics.disk_free_bytes)} free disk · ${formatBytes(diagnostics.ram_available_bytes)} free RAM`
                : unifiedDiag
                ? `${unifiedDiag.job_queue.active_jobs} active / ${unifiedDiag.job_queue.queued_jobs} queued jobs`
                : 'Checking storage...'}
            </p>
            {diagnostics && diagnostics.disk_total_bytes > 0 && diagnostics.ram_total_bytes > 0 && (
              <div className="space-y-1.5 pt-1">
                {(() => {
                  const diskUsedPct = Math.min(100, Math.max(0, Math.round(((diagnostics.disk_total_bytes - diagnostics.disk_free_bytes) / diagnostics.disk_total_bytes) * 100)));
                  const ramUsedPct = Math.min(100, Math.max(0, Math.round(((diagnostics.ram_total_bytes - diagnostics.ram_available_bytes) / diagnostics.ram_total_bytes) * 100)));
                  return (
                    <>
                      <Tooltip content={`Disk used: ${diskUsedPct}% (${formatBytes(diagnostics.disk_total_bytes - diagnostics.disk_free_bytes)} / ${formatBytes(diagnostics.disk_total_bytes)})`} side="top" className="w-full">
                        <div className="w-full flex items-center gap-2 text-[10px] font-mono text-text-muted">
                          <span className="w-8">Disk</span>
                          <div className="flex-1 h-1.5 rounded-full bg-surface-hover overflow-hidden">
                            <div className={`h-full rounded-full ${diskUsedPct > 85 ? 'bg-red-500' : diskUsedPct > 70 ? 'bg-amber-500' : 'bg-emerald-500'}`} style={{ width: `${diskUsedPct}%` }} />
                          </div>
                          <span className="w-8 text-right tabular-nums">{diskUsedPct}%</span>
                        </div>
                      </Tooltip>
                      <Tooltip content={`RAM used: ${ramUsedPct}% (${formatBytes(diagnostics.ram_total_bytes - diagnostics.ram_available_bytes)} / ${formatBytes(diagnostics.ram_total_bytes)})`} side="top" className="w-full">
                        <div className="w-full flex items-center gap-2 text-[10px] font-mono text-text-muted">
                          <span className="w-8">RAM</span>
                          <div className="flex-1 h-1.5 rounded-full bg-surface-hover overflow-hidden">
                            <div className={`h-full rounded-full ${ramUsedPct > 85 ? 'bg-red-500' : ramUsedPct > 70 ? 'bg-amber-500' : 'bg-indigo-500'}`} style={{ width: `${ramUsedPct}%` }} />
                          </div>
                          <span className="w-8 text-right tabular-nums">{ramUsedPct}%</span>
                        </div>
                      </Tooltip>
                    </>
                  );
                })()}
              </div>
            )}
          </Card>
        </div>
      )}

      {/* Adaptive Resource Manager, FFmpeg Filters & Ollama Status (Phase 15) */}
      {capabilities && (
        <Card className="p-4 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
            <div>
              <h2 className="text-sm font-medium text-text-primary flex items-center gap-2">
                <Cpu className="w-4 h-4 text-text-muted" />
                Adaptive Resource Profile &amp; Verified Capabilities
              </h2>
              <p className="text-xs text-text-secondary mt-0.5">
                Active: <strong className="text-text-primary uppercase">{capabilities.active_limits.profile}</strong>
                {capabilities.active_limits.auto_selected ? ' (Auto-selected)' : ' (Manual)'} · Recommended:{' '}
                <span className="uppercase font-mono">{capabilities.recommended_profile}</span> ·{' '}
                {capabilities.active_limits.rationale}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              {(['auto', 'lite', 'balanced', 'performance'] as const).map((prof) => {
                const isActive =
                  (prof === 'auto' && capabilities.active_limits.auto_selected) ||
                  (!capabilities.active_limits.auto_selected && capabilities.active_limits.profile === prof);
                return (
                  <Button
                    key={prof}
                    size="sm"
                    variant={isActive ? 'primary' : 'secondary'}
                    disabled={savingProfile}
                    onClick={() => void handleSelectResourceProfile(prof)}
                  >
                    {prof === 'auto' ? 'Auto' : prof.charAt(0).toUpperCase() + prof.slice(1)}
                  </Button>
                );
              })}
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
            <div className="p-3 rounded-lg bg-canvas border border-border space-y-2">
              <div className="font-medium text-text-primary">FFmpeg Audio Filters (Live Verified)</div>
              <div className="flex flex-wrap gap-1.5">
                {Object.values(capabilities.ffmpeg.filters).map((flt) => (
                  <Badge key={flt.name} variant={flt.verified ? 'success' : 'warning'}>
                    {flt.name}: {flt.verified ? 'verified' : 'unavailable'}
                  </Badge>
                ))}
              </div>
              <div className="text-[11px] text-text-muted">
                Active encoder family: <span className="font-mono">{capabilities.ffmpeg.active_encoder_family}</span>
              </div>
            </div>

            <div className="p-3 rounded-lg bg-canvas border border-border space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="font-medium text-text-primary">Ollama &amp; Inference Runtimes</span>
                <Badge variant={capabilities.ollama.service_reachable ? 'success' : 'default'}>
                  {capabilities.ollama.service_reachable ? 'Ollama Reachable' : 'Ollama Offline'}
                </Badge>
              </div>
              <p className="text-[11px] text-text-secondary">{capabilities.ollama.status_note}</p>
              <div className="flex flex-wrap gap-1.5 pt-1">
                {capabilities.inference_providers.map((ip) => (
                  <Badge key={ip.provider_id} variant={ip.verified ? 'success' : 'default'}>
                    {ip.provider_id}{ip.version ? ` ${ip.version}` : ''}
                  </Badge>
                ))}
              </div>
            </div>
          </div>
        </Card>
      )}

      {/* Compact Safety & Privacy Line */}
      <div className="flex items-start gap-2 px-3 py-2 rounded-lg border border-emerald-500/20 bg-emerald-500/5 text-[11px] text-text-secondary">
        <ShieldCheck className="w-3.5 h-3.5 text-emerald-400 mt-0.5 shrink-0" />
        <span>
          <strong className="text-text-primary">Privacy-safe:</strong> Optional AI weights are never auto-downloaded, and exported diagnostic reports exclude <code>.env</code> secrets and OAuth tokens.
        </span>
      </div>

      {/* Unified Database & Queue Health Summary */}
      {unifiedDiag && (
        <Card className="p-4 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-medium text-text-primary flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-emerald-400" />
              Database &amp; System Health
            </h2>
            <Badge
              variant={
                unifiedDiag.overall_status === 'healthy'
                  ? 'success'
                  : unifiedDiag.overall_status === 'degraded'
                  ? 'warning'
                  : 'danger'
              }
              className="capitalize text-[10px]"
            >
              {unifiedDiag.overall_status}
            </Badge>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs font-mono text-text-secondary">
            <div className="p-2 rounded bg-canvas-subtle border border-border">
              <span className="text-[10px] text-text-muted block uppercase font-sans">SQLite PRAGMA</span>
              <span>{unifiedDiag.database.integrity_check} ({unifiedDiag.database.journal_mode})</span>
            </div>
            <div className="p-2 rounded bg-canvas-subtle border border-border">
              <span className="text-[10px] text-text-muted block uppercase font-sans">Foreign Keys</span>
              <span>{unifiedDiag.database.foreign_keys_enabled ? 'Enabled' : 'Disabled'}</span>
            </div>
            <div className="p-2 rounded bg-canvas-subtle border border-border">
              <span className="text-[10px] text-text-muted block uppercase font-sans">FFmpeg</span>
              <span>{unifiedDiag.tooling.ffmpeg_available ? 'Ready' : 'Missing'}</span>
            </div>
            <div className="p-2 rounded bg-canvas-subtle border border-border">
              <span className="text-[10px] text-text-muted block uppercase font-sans">Active / Queued Jobs</span>
              <span>{unifiedDiag.job_queue.active_jobs} / {unifiedDiag.job_queue.queued_jobs}</span>
            </div>
          </div>
        </Card>
      )}

      {/* Collapsible Technical Details Toggle (ZE-20.3) */}
      <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-border">
        <div>
          <span className="text-xs font-medium text-text-primary block">
            Technical Details &amp; Dependency Checks
          </span>
          <span className="text-[11px] text-text-muted">
            Hardware specs, runtime versions, packages ({dependencies.length}), isolated environments ({environments.length}), and setup logs.
          </span>
        </div>
        <Button
          variant="secondary"
          size="sm"
          onClick={() => setShowAdvanced((prev) => !prev)}
          data-testid="toggle-diagnostics-technical"
          className="text-xs"
        >
          {showAdvanced ? 'Hide Technical Details' : 'Show Technical Details'}
        </Button>
      </div>

      {showAdvanced && (
        <div className="space-y-6">
          {/* 1. System Overview */}
      {diagnostics && (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          <Card className="p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-text-muted flex items-center gap-1.5">
                <Cpu className="w-3.5 h-3.5" /> System &amp; Hardware
              </span>
              <Badge variant={diagnostics.database_integrity_ok ? 'success' : 'warning'}>
                DB {diagnostics.database_integrity_ok ? 'OK' : 'Check'}
              </Badge>
            </div>
            <div className="text-xs space-y-1 text-text-secondary font-mono">
              <div>OS: {diagnostics.os_version}</div>
              <div>Arch: {diagnostics.architecture} ({diagnostics.logical_processors} threads)</div>
              <div>
                RAM: {formatBytes(diagnostics.ram_available_bytes)} free /{' '}
                {formatBytes(diagnostics.ram_total_bytes)}
              </div>
              <div>
                Disk: {formatBytes(diagnostics.disk_free_bytes)} free /{' '}
                {formatBytes(diagnostics.disk_total_bytes)}
              </div>
            </div>
          </Card>

          <Card className="p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-text-muted flex items-center gap-1.5">
                <Terminal className="w-3.5 h-3.5" /> Runtimes
              </span>
              <Badge variant={diagnostics.env_file_present ? 'info' : 'warning'}>
                {diagnostics.env_file_present ? '.env preserved' : 'No .env'}
              </Badge>
            </div>
            <div className="text-xs space-y-1 text-text-secondary font-mono">
              <div>
                Python:{' '}
                {diagnostics.python_interpreters[0]?.version || 'Not detected'}
              </div>
              <div>Node: {diagnostics.node_version || 'Not detected'}</div>
              <div>npm: {diagnostics.npm_version || 'Not detected'}</div>
              <div>FFmpeg: {diagnostics.ffmpeg_version || 'Not detected'}</div>
            </div>
          </Card>

          <Card className="p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-text-muted flex items-center gap-1.5">
                <HardDrive className="w-3.5 h-3.5" /> GPU &amp; Acceleration
              </span>
              <Badge
                variant={
                  diagnostics.gpu_capabilities.heavy_local_diffusion_compatible
                    ? 'success'
                    : 'default'
                }
              >
                {diagnostics.gpu_capabilities.nvidia_gpu_detected ? 'NVIDIA GPU' : 'CPU / iGPU'}
              </Badge>
            </div>
            <div className="text-xs space-y-1 text-text-secondary">
              <div className="font-mono">
                Intel QSV: {diagnostics.gpu_capabilities.intel_qsv_available ? 'Available' : 'No'} |
                CUDA Runtime:{' '}
                {diagnostics.gpu_capabilities.cuda_runtime_available
                  ? diagnostics.gpu_capabilities.cuda_version
                  : 'No'}
              </div>
              <p className="text-[11px] text-text-muted">
                {diagnostics.gpu_capabilities.compatibility_note}
              </p>
            </div>
          </Card>
        </div>
      )}

      {/* 2. Installation Profiles */}
      <Card className="p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-text-primary flex items-center gap-2">
            <Layers className="w-4 h-4 text-indigo-400" />
            Installation Profiles
          </h2>
          <div className="flex flex-wrap gap-1.5">
            <button
              type="button"
              onClick={() => setSelectedProfile('all')}
              className={`px-2.5 py-1 rounded text-xs border transition-colors ${
                selectedProfile === 'all'
                  ? 'bg-indigo-600/20 border-indigo-500 text-indigo-300'
                  : 'bg-surface border-border text-text-muted hover:text-text-primary'
              }`}
            >
              All ({dependencies.length})
            </button>
            {profiles.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => setSelectedProfile(p.id)}
                className={`px-2.5 py-1 rounded text-xs border transition-colors ${
                  selectedProfile === p.id
                    ? 'bg-indigo-600/20 border-indigo-500 text-indigo-300'
                    : 'bg-surface border-border text-text-muted hover:text-text-primary'
                }`}
              >
                {p.id}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
          {profiles.map((p) => (
            <div
              key={p.id}
              className="p-3 rounded-lg bg-canvas border border-border space-y-1.5"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-text-primary">{p.name}</span>
                <Badge variant={p.required ? 'info' : 'default'}>
                  {p.required ? 'Required' : 'Optional'}
                </Badge>
              </div>
              <p className="text-[11px] text-text-muted">{p.description}</p>
              <div className="text-[11px] font-mono text-text-secondary">
                Target: {p.target_environment}
              </div>
              <div className="text-[11px] text-text-muted">{p.hardware_notes}</div>
            </div>
          ))}
        </div>
      </Card>

      {/* 3. Dependency Health */}
      <Card className="p-4 space-y-3">
        <h2 className="text-sm font-semibold text-text-primary">Dependency Health</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-text-muted border-b border-border">
              <tr>
                <th className="py-2 pr-3">Package / Tool</th>
                <th className="py-2 pr-3">Profile</th>
                <th className="py-2 pr-3">Required</th>
                <th className="py-2 pr-3">Installed</th>
                <th className="py-2 pr-3">Status</th>
                <th className="py-2">Notes / Repair</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {filteredDeps.map((dep) => (
                <tr key={`${dep.profile}-${dep.name}`} className="text-text-secondary">
                  <td className="py-2 pr-3 font-mono font-medium text-text-primary">{dep.name}</td>
                  <td className="py-2 pr-3">{dep.profile}</td>
                  <td className="py-2 pr-3 font-mono">{dep.required_version}</td>
                  <td className="py-2 pr-3 font-mono">{dep.installed_version || '—'}</td>
                  <td className="py-2 pr-3">
                    <Badge
                      variant={
                        dep.status === 'ok'
                          ? 'success'
                          : dep.status === 'optional_missing' || dep.status === 'unverified'
                          ? 'warning'
                          : 'danger'
                      }
                    >
                      {dep.status}
                    </Badge>
                  </td>
                  <td className="py-2 text-[11px] text-text-muted">
                    {dep.repair_hint || `Isolated to ${dep.target_environment}`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {/* 4. Managed Environments & Logs */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card className="p-4 space-y-3">
          <h2 className="text-sm font-semibold text-text-primary">
            Isolated AI Environments (<code>envs/</code>)
          </h2>
          <div className="space-y-2">
            {environments.map((env) => (
              <div
                key={env.name}
                className="p-3 rounded-lg bg-canvas border border-border flex items-start justify-between gap-3"
              >
                <div className="space-y-0.5 text-xs">
                  <div className="font-mono font-semibold text-text-primary">{env.name}</div>
                  <div className="text-[11px] font-mono text-text-muted break-all">{env.path}</div>
                  <div className="text-[11px] text-text-secondary">
                    Python: {env.python_version || 'Not installed'} (requires{' '}
                    {env.expected_python_spec})
                  </div>
                  {env.notes && <div className="text-[11px] text-text-muted">{env.notes}</div>}
                </div>
                <Badge
                  variant={
                    env.health_status === 'healthy'
                      ? 'success'
                      : env.health_status === 'not_installed'
                      ? 'default'
                      : 'warning'
                  }
                >
                  {env.health_status}
                </Badge>
              </div>
            ))}
          </div>
        </Card>

        <Card className="p-4 space-y-3">
          <h2 className="text-sm font-semibold text-text-primary flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-400" />
            Recent Setup Logs (<code>storage/logs/setup/</code>)
          </h2>
          {diagnostics && diagnostics.recent_setup_logs.length > 0 ? (
            <ul className="space-y-1.5 text-xs font-mono text-text-secondary">
              {diagnostics.recent_setup_logs.map((logName) => (
                <li key={logName} className="p-2 rounded bg-canvas border border-border">
                  {logName}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-xs text-text-muted">
              No setup logs recorded yet. Run <code>.\setup.ps1 -Check</code> or{' '}
              <code>.\setup.ps1 -Diagnostics</code> from the project root.
            </p>
          )}
        </Card>
      </div>
        </div>
      )}

      {/* Dependency & External Tool Manager (ZE-29.2) */}
      <DependencyToolsManager />
    </div>
  );
};
