import React, { useEffect, useState } from 'react';
import { confirmDialog } from '../../components/system/FeedbackDialog';
import {
  AlertOctagon,
  AlertTriangle,
  Archive,
  CheckCircle2,
  CheckSquare,
  Clock,
  Cpu,
  Database,
  Download,
  FolderLock,
  HardDrive,
  Layers,
  RefreshCw,
  RotateCcw,
  Save,
  Server,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Square,
  Sun,
  Trash2,
  Wrench,
  Zap,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { formatBytesDetailed as formatBytes } from '../../utils/formatters';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Dialog } from '../../components/ui/Dialog';
import { Tooltip } from '../../components/ui/Tooltip';
import { THEME_OPTIONS, useTheme } from '../../context/ThemeContext';
import { AIProviderManager } from '../providers/AIProviderManager';
import { OfflineVoiceModelsCard } from './OfflineVoiceModelsCard';
import { DependencyToolsManager } from '../setup/DependencyToolsManager';
import { LogRetentionCard } from './LogRetentionCard';
import {
  clearAllUserData,
  createBackup,
  executeCacheCleanup,
  executeMaintenanceCleanup,
  fetchAppSettings,
  fetchBackups,
  fetchCleanupHistory,
  fetchDbIntegrity,
  fetchRecoveryStatus,
  fetchStorageBreakdown,
  fetchStorageQuotas,
  fetchUnifiedDiagnostics,
  fetchUserDataCleanupPreview,
  previewCacheCleanup,
  previewMaintenanceCleanup,
  probeHardwareAcceleration,
  recoverStaleArtifacts,
  restoreBackup,
  updateAppSettings,
  updateStorageQuotas,
} from '../../services/apiClient';
import { AppSettingsData } from '../../types/projects';
import {
  BackupItem,
  CleanupAuditItem,
  CleanupPreview,
  DbIntegrityReport,
  MaintenanceCleanupExecution,
  MaintenanceCleanupPreview,
  RecoveryStatus,
  StorageBreakdown,
  StorageQuotaStatus,
  UnifiedDiagnosticsResponse,
} from '../../types/system';

type SettingsTab = 'general' | 'performance' | 'storage' | 'backups' | 'providers' | 'tools' | 'diagnostics';

export interface SettingsManagerProps {
  initialTab?: SettingsTab;
}

export const SettingsManager: React.FC<SettingsManagerProps> = ({ initialTab = 'general' }) => {
  const { theme, setTheme } = useTheme();
  const [activeTab, setActiveTab] = useState<SettingsTab>(initialTab);

  useEffect(() => {
    setActiveTab(initialTab);
  }, [initialTab]);
  const [settings, setSettings] = useState<AppSettingsData | null>(null);
  const [storageData, setStorageData] = useState<StorageBreakdown | null>(null);
  const [backups, setBackups] = useState<BackupItem[]>([]);
  const [recoveryStatus, setRecoveryStatus] = useState<RecoveryStatus | null>(null);
  const [dbIntegrity, setDbIntegrity] = useState<DbIntegrityReport | null>(null);

  const [loading, setLoading] = useState<boolean>(true);
  const [saving, setSaving] = useState<boolean>(false);
  const [successToast, setSuccessToast] = useState<string | null>(null);
  const [errorToast, setErrorToast] = useState<string | null>(null);

  // Form states
  const [proxyRes, setProxyRes] = useState('480p');
  const [maxThreads, setMaxThreads] = useState(4);
  const [maxJobs, setMaxJobs] = useState(1);
  const [memoryLimitMb, setMemoryLimitMb] = useState(8192);
  const [defaultExportRes, setDefaultExportRes] = useState('1080x1920');
  const [accelerationMode, setAccelerationMode] = useState<string>('cpu');
  const [probingHw, setProbingHw] = useState<boolean>(false);

  // Storage Cleanup states
  const [cleanupPreview, setCleanupPreview] = useState<CleanupPreview | null>(null);
  const [tokenInput, setTokenInput] = useState('');
  const [cleaning, setCleaning] = useState(false);

  // P1.9 Storage Quota states
  const [quotaStatus, setQuotaStatus] = useState<StorageQuotaStatus | null>(null);
  const [storageLimitGb, setStorageLimitGb] = useState<string>('');
  const [genVideoLimitGb, setGenVideoLimitGb] = useState<string>('');
  const [tempStorageLimitGb, setTempStorageLimitGb] = useState<string>('');
  const [warningThresholdPct, setWarningThresholdPct] = useState<number>(85);
  const [autoPruneEnabled, setAutoPruneEnabled] = useState<boolean>(false);
  const [autoPruneRetentionHours, setAutoPruneRetentionHours] = useState<number>(24);
  const [savingQuotas, setSavingQuotas] = useState<boolean>(false);

  // P1.9 Maintenance Cleanup & Candidate states
  const [maintPreview, setMaintPreview] = useState<MaintenanceCleanupPreview | null>(null);
  const [selectedCleanupCategories, setSelectedCleanupCategories] = useState<string[]>([
    'orphaned_uploads',
    'abandoned_ffmpeg',
    'failed_renders',
    'expired_temp_files',
  ]);
  const [maintCleaning, setMaintCleaning] = useState<boolean>(false);
  const [maintResult, setMaintResult] = useState<MaintenanceCleanupExecution | null>(null);
  const [cleanupHistory, setCleanupHistory] = useState<CleanupAuditItem[]>([]);
  const [recoveringStale, setRecoveringStale] = useState<boolean>(false);

  // Clear All Data states
  const [clearAllModalOpen, setClearAllModalOpen] = useState(false);
  const [clearAllInput, setClearAllInput] = useState('');
  const [clearingAll, setClearingAll] = useState(false);
  const [userDataPreview, setUserDataPreview] = useState<any>(null);
  const [loadingPreview, setLoadingPreview] = useState(false);

  // Backup states
  const [backupLabel, setBackupLabel] = useState('manual');
  const [creatingBackup, setCreatingBackup] = useState(false);
  const [restoringFilename, setRestoringFilename] = useState<string | null>(null);
  const [backupFilter, setBackupFilter] = useState<'all' | 'manual' | 'auto'>('all');

  // P2.8 Unified System Diagnostics state
  const [unifiedDiag, setUnifiedDiag] = useState<UnifiedDiagnosticsResponse | null>(null);
  const [loadingDiag, setLoadingDiag] = useState<boolean>(false);

  // Essential vs Advanced UI toggles
  const [showAdvancedPaths, setShowAdvancedPaths] = useState<boolean>(false);
  const [showAdvancedPerf, setShowAdvancedPerf] = useState<boolean>(true);
  const [showAdvancedStorage, setShowAdvancedStorage] = useState<boolean>(true);

  const handleRefreshUnifiedDiag = async () => {
    setLoadingDiag(true);
    try {
      const diag = await fetchUnifiedDiagnostics();
      setUnifiedDiag(diag);
    } catch {
      // Ignored
    } finally {
      setLoadingDiag(false);
    }
  };

  const loadData = async (forceRefresh = false) => {
    setLoading(true);
    setErrorToast(null);
    try {
      const [s, st, bk, rec, dbi, q, hist, udiag] = await Promise.all([
        fetchAppSettings(),
        fetchStorageBreakdown(forceRefresh).catch(() => null),
        fetchBackups().catch(() => []),
        fetchRecoveryStatus().catch(() => null),
        fetchDbIntegrity().catch(() => null),
        fetchStorageQuotas().catch(() => null),
        fetchCleanupHistory(20).catch(() => []),
        fetchUnifiedDiagnostics().catch(() => null),
      ]);
      setSettings(s);
      setStorageData(st);
      setBackups(bk);
      setRecoveryStatus(rec);
      setDbIntegrity(dbi);
      setUnifiedDiag(udiag);
      if (q && q.quota_settings) {
        setQuotaStatus(q);
        const qs = q.quota_settings;
        setStorageLimitGb(qs.storage_limit_bytes ? (qs.storage_limit_bytes / (1024 * 1024 * 1024)).toString() : '');
        setGenVideoLimitGb(qs.generated_video_limit_bytes ? (qs.generated_video_limit_bytes / (1024 * 1024 * 1024)).toString() : '');
        setTempStorageLimitGb(qs.temp_storage_limit_bytes ? (qs.temp_storage_limit_bytes / (1024 * 1024 * 1024)).toString() : '');
        setWarningThresholdPct(qs.warning_threshold_percent || 85);
        setAutoPruneEnabled(qs.auto_prune_enabled || false);
        setAutoPruneRetentionHours(qs.auto_prune_retention_hours || 24);
      }
      setCleanupHistory(hist);
      setRecoveryStatus(rec);
      setDbIntegrity(dbi);

      setProxyRes(s.proxy_resolution || '480p');
      setMaxThreads(s.cpu_processing_limits?.max_threads || 4);
      setMaxJobs(s.cpu_processing_limits?.max_concurrent_jobs || 1);
      setMemoryLimitMb(s.memory_limits_mb || 8192);
      setDefaultExportRes(s.default_export_preferences?.resolution || '1080x1920');
      setAccelerationMode(s.default_export_preferences?.acceleration_mode || 'cpu');
    } catch (err) {
      setErrorToast(err instanceof Error ? err.message : 'Failed to load settings');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadData();
  }, []);

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setErrorToast(null);
    setSuccessToast(null);
    try {
      const updated = await updateAppSettings({
        proxy_resolution: proxyRes,
        memory_limits_mb: Number(memoryLimitMb),
        cpu_processing_limits: {
          max_threads: Number(maxThreads),
          max_concurrent_jobs: Number(maxJobs),
        },
        default_export_preferences: {
          resolution: defaultExportRes,
          codec: 'libx264',
          acceleration_mode: accelerationMode,
        },
      });
      setSettings(updated);
      setSuccessToast('Settings saved successfully.');
      setTimeout(() => setSuccessToast(null), 3000);
    } catch (err) {
      setErrorToast(err instanceof Error ? err.message : 'Failed to save settings');
    } finally {
      setSaving(false);
    }
  };

  const handleProbeHardware = async () => {
    if (probingHw) return;
    setProbingHw(true);
    setErrorToast(null);
    setSuccessToast(null);
    try {
      const res = await probeHardwareAcceleration();
      const gpuName = res.gpus?.[0]?.name || 'Encoders probed';
      setSuccessToast(`Hardware probe complete: ${gpuName}`);
      await handleRefreshUnifiedDiag();
    } catch (err) {
      setErrorToast(err instanceof Error ? err.message : 'Hardware probe failed');
    } finally {
      setProbingHw(false);
    }
  };

  const handlePreviewCleanup = async () => {
    setErrorToast(null);
    try {
      const prev = await previewCacheCleanup();
      setCleanupPreview(prev);
      setTokenInput('');
    } catch (err) {
      setErrorToast(err instanceof Error ? err.message : 'Failed to preview cache cleanup');
    }
  };

  const handleExecuteCleanup = async () => {
    if (!cleanupPreview) return;
    if (tokenInput.trim() !== cleanupPreview.confirmation_token) {
      setErrorToast('Confirmation token does not match preview.');
      return;
    }
    setCleaning(true);
    setErrorToast(null);
    try {
      const res = await executeCacheCleanup(cleanupPreview.confirmation_token);
      setSuccessToast(`Cache cleaned: ${res.deleted_files_count} files removed, freed ${formatBytes(res.freed_bytes)}.`);
      setCleanupPreview(null);
      void loadData();
      window.dispatchEvent(new CustomEvent('zezedit:workspace-mutated'));
    } catch (err) {
      setErrorToast(err instanceof Error ? err.message : 'Failed to execute cache cleanup');
    } finally {
      setCleaning(false);
    }
  };

  const handleSaveQuotas = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    setSavingQuotas(true);
    setErrorToast(null);
    try {
      const storageBytes = storageLimitGb.trim() ? Math.round(parseFloat(storageLimitGb) * 1024 * 1024 * 1024) : null;
      const genBytes = genVideoLimitGb.trim() ? Math.round(parseFloat(genVideoLimitGb) * 1024 * 1024 * 1024) : null;
      const tempBytes = tempStorageLimitGb.trim() ? Math.round(parseFloat(tempStorageLimitGb) * 1024 * 1024 * 1024) : null;

      await updateStorageQuotas({
        storage_limit_bytes: storageBytes,
        generated_video_limit_bytes: genBytes,
        temp_storage_limit_bytes: tempBytes,
        warning_threshold_percent: warningThresholdPct,
        auto_prune_enabled: autoPruneEnabled,
        auto_prune_retention_hours: autoPruneRetentionHours,
        auto_prune_categories: selectedCleanupCategories,
      });

      const [updatedStatus, updatedBreakdown] = await Promise.all([
        fetchStorageQuotas().catch(() => null),
        fetchStorageBreakdown().catch(() => null),
      ]);
      if (updatedStatus) setQuotaStatus(updatedStatus);
      if (updatedBreakdown) setStorageData(updatedBreakdown);
      setSuccessToast('Storage quotas and pruning policies saved successfully');
    } catch (err) {
      setErrorToast(err instanceof Error ? err.message : 'Failed to save storage quotas');
    } finally {
      setSavingQuotas(false);
    }
  };

  const handlePreviewMaintenanceCleanup = async () => {
    setMaintCleaning(true);
    setErrorToast(null);
    try {
      const prev = await previewMaintenanceCleanup(selectedCleanupCategories);
      setMaintPreview(prev);
    } catch (err) {
      setErrorToast(err instanceof Error ? err.message : 'Failed to preview maintenance cleanup');
    } finally {
      setMaintCleaning(false);
    }
  };

  const handleExecuteMaintenanceCleanup = async () => {
    if (!maintPreview) return;
    setMaintCleaning(true);
    setErrorToast(null);
    try {
      const eligibleCandidateIds = maintPreview.candidates
        .filter((c) => !c.is_blocked && selectedCleanupCategories.includes(c.category))
        .map((c) => c.candidate_id);

      const res = await executeMaintenanceCleanup(
        eligibleCandidateIds,
        selectedCleanupCategories
      );

      setMaintResult(res);
      setMaintPreview(null);
      const [updatedSt, updatedHist] = await Promise.all([
        fetchStorageBreakdown().catch(() => null),
        fetchCleanupHistory(20).catch(() => []),
      ]);
      if (updatedSt) setStorageData(updatedSt);
      setCleanupHistory(updatedHist);
      setSuccessToast(`Safely deleted ${res.deleted_count} files, reclaiming ${formatBytes(res.bytes_reclaimed)}.`);
    } catch (err) {
      setErrorToast(err instanceof Error ? err.message : 'Failed to execute maintenance cleanup');
    } finally {
      setMaintCleaning(false);
    }
  };

  const handleRecoverStale = async () => {
    setRecoveringStale(true);
    setErrorToast(null);
    try {
      const res = await recoverStaleArtifacts();
      const [updatedSt, updatedHist] = await Promise.all([
        fetchStorageBreakdown().catch(() => null),
        fetchCleanupHistory(20).catch(() => []),
      ]);
      if (updatedSt) setStorageData(updatedSt);
      setCleanupHistory(updatedHist);
      setSuccessToast(`Recovered ${res.recovered_files_count} stale artifacts (${res.formatted_bytes_reclaimed} reclaimed).`);
    } catch (err) {
      setErrorToast(err instanceof Error ? err.message : 'Failed to recover stale artifacts');
    } finally {
      setRecoveringStale(false);
    }
  };

  const handleOpenClearAllModal = async () => {
    setClearAllInput('');
    setClearAllModalOpen(true);
    setLoadingPreview(true);
    try {
      const prev = await fetchUserDataCleanupPreview();
      setUserDataPreview(prev);
    } catch {
      setUserDataPreview(null);
    } finally {
      setLoadingPreview(false);
    }
  };

  const handleExecuteClearAll = async () => {
    const trimmed = clearAllInput.trim().toUpperCase();
    if (trimmed !== 'DELETE ALL USER DATA' && trimmed !== 'DELETE') {
      setErrorToast("Please type 'DELETE ALL USER DATA' or 'DELETE' to confirm total reset.");
      return;
    }
    setClearingAll(true);
    setErrorToast(null);
    try {
      const res = await clearAllUserData(clearAllInput.trim());
      setClearAllModalOpen(false);
      setClearAllInput('');
      setUserDataPreview(null);
      const freedText = res.formatted_reclaimed_space || `${res.actual_reclaimed_bytes ?? 0} B`;
      const tablesText = res.purged_tables_count !== undefined ? `${res.purged_tables_count} database tables purged` : 'tables cleared';
      setSuccessToast(
        `Total Storage Reclamation Complete: Reclaimed ${freedText} (${res.deleted_files_count} files removed, ${tablesText}).`
      );
      void loadData();
      window.dispatchEvent(new CustomEvent('zezedit:workspace-mutated'));
    } catch (err) {
      setErrorToast(err instanceof Error ? err.message : 'Failed to clear user data');
    } finally {
      setClearingAll(false);
    }
  };

  const handleCreateBackup = async () => {
    setCreatingBackup(true);
    setErrorToast(null);
    try {
      const res = await createBackup(backupLabel || 'manual');
      setSuccessToast(`Backup snapshot '${res.backup_filename}' created and verified.`);
      setBackupLabel('manual');
      void loadData();
      window.dispatchEvent(new CustomEvent('zezedit:workspace-mutated'));
    } catch (err) {
      setErrorToast(err instanceof Error ? err.message : 'Failed to create backup');
    } finally {
      setCreatingBackup(false);
    }
  };

  const handleRestoreBackup = async (filename: string) => {
    const confirmed = await confirmDialog({
      title: 'Restore Backup',
      message: `Are you sure you want to restore '${filename}'? An automatic safety snapshot will be created before restoring.`,
      confirmLabel: 'Restore',
      destructive: true,
    });
    if (!confirmed) {
      return;
    }
    setRestoringFilename(filename);
    setErrorToast(null);
    try {
      const res = await restoreBackup(filename);
      setSuccessToast(`Restored successfully from '${res.restored_from}'. Pre-restore safety copy saved to '${res.safety_snapshot}'.`);
      void loadData();
      window.dispatchEvent(new CustomEvent('zezedit:workspace-mutated'));
    } catch (err) {
      setErrorToast(err instanceof Error ? err.message : 'Failed to restore backup');
    } finally {
      setRestoringFilename(null);
    }
  };

  const handleRefreshIntegrity = async () => {
    try {
      const dbi = await fetchDbIntegrity();
      setDbIntegrity(dbi);
      setSuccessToast('Database diagnostics refreshed.');
      setTimeout(() => setSuccessToast(null), 2500);
    } catch (err) {
      setErrorToast(err instanceof Error ? err.message : 'Failed to check database integrity');
    }
  };

  return (
    <div className="max-w-5xl mx-auto p-4 sm:p-6 space-y-5 sm:space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-4">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold text-text-primary tracking-tight">Studio Settings</h1>
          <p className="text-xs text-text-muted mt-0.5">
            Themes · AI · Hardware · Storage · Backups
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => void loadData(true)}
          disabled={loading}
          leftIcon={<RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />}
        >
          Refresh
        </Button>
      </div>

      {/* Notifications */}
      {successToast && (
        <div className="p-3 bg-emerald-500/10 border border-emerald-500/30 rounded-xl text-emerald-700 dark:text-emerald-400 text-xs flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{successToast}</span>
        </div>
      )}
      {errorToast && (
        <div className="p-3 bg-red-500/10 border border-red-500/30 rounded-xl text-red-700 dark:text-red-400 text-xs flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{errorToast}</span>
        </div>
      )}

      {/* Tabs Navigation (Responsive scroll + clean studio pill styling) */}
      <div className="flex items-center gap-1 border-b border-border pb-2 overflow-x-auto">
        {[
          { id: 'general', label: 'General', icon: Sun },
          { id: 'providers', label: 'AI Providers', icon: Server },
          { id: 'tools', label: 'Tools & Dependencies', icon: Download },
          { id: 'performance', label: 'Processing & Performance', icon: Cpu },
          { id: 'storage', label: 'Storage Management', icon: HardDrive },
          { id: 'backups', label: 'Backups & Recovery', icon: Archive },
          { id: 'diagnostics', label: 'Diagnostics', icon: Wrench },
        ].map((tab) => {
          const Icon = tab.icon;
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id as SettingsTab)}
              className={`h-[34px] flex items-center gap-2 px-3 rounded-lg text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                isActive
                  ? 'border border-border bg-surface-active text-text-primary'
                  : 'border border-transparent text-text-secondary hover:text-text-primary hover:bg-surface-hover'
              }`}
            >
              <Icon className={`w-3.5 h-3.5 ${isActive ? 'text-indigo-600 dark:text-indigo-400' : 'text-text-muted'}`} />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {/* TAB CONTENT 1: GENERAL */}
      {activeTab === 'general' && (
        <form onSubmit={handleSaveSettings} className="space-y-6">
          <Card className="space-y-4">
            <div className="flex items-center gap-2 border-b border-border pb-2.5">
              <Sun className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
              <h2 className="text-xs font-semibold text-text-primary">
                Appearance &amp; Theme
              </h2>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3">
              {THEME_OPTIONS.map((opt) => (
                <Tooltip key={opt.id} content={opt.description} side="top" className="w-full">
                  <button
                    type="button"
                    onClick={() => setTheme(opt.id)}
                    className={`w-full p-2.5 rounded-xl border text-left transition-colors space-y-2 ${
                      theme === opt.id
                        ? 'border-brand bg-brand-subtle text-text-primary ring-1 ring-brand/40'
                        : 'border-border bg-canvas-subtle hover:border-border-focus text-text-secondary'
                    }`}
                  >
                    {/* Mini App Window Theme Preview */}
                    <div
                      className="w-full h-12 rounded-lg border overflow-hidden flex flex-col"
                      style={{
                        background: opt.swatchBg,
                        borderColor: opt.swatchBorder,
                      }}
                      aria-hidden="true"
                    >
                      <div className="h-2.5 w-full border-b flex items-center gap-1 px-1.5" style={{ borderColor: opt.swatchBorder }}>
                        <span className="w-1 h-1 rounded-full bg-indigo-400" />
                        <span className="w-1 h-1 rounded-full opacity-40 bg-current" />
                      </div>
                      <div className="flex-1 flex">
                        <div className="w-4 border-r opacity-50" style={{ borderColor: opt.swatchBorder }} />
                        <div className="flex-1 p-1.5 flex items-center gap-1">
                          <span className="h-3 flex-1 rounded-sm border opacity-70" style={{ borderColor: opt.swatchBorder }} />
                          <span className="h-3 w-3 rounded-sm bg-indigo-500/80 shrink-0" />
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center justify-between gap-1.5 px-0.5">
                      <span className="text-xs font-semibold block truncate text-text-primary">
                        {opt.label}
                      </span>
                      {theme === opt.id && (
                        <CheckCircle2 className="w-3.5 h-3.5 text-brand shrink-0" />
                      )}
                    </div>
                  </button>
                </Tooltip>
              ))}
            </div>
          </Card>

          <Card className="space-y-4">
            <div className="flex items-center gap-2 border-b border-border pb-2.5">
              <Zap className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
              <h2 className="text-xs font-semibold text-text-primary">
                Video Workspace Defaults
              </h2>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="space-y-1">
                <label className="block text-xs font-medium text-text-secondary">
                  Proxy Scrub Resolution
                </label>
                <select
                  value={proxyRes}
                  onChange={(e) => setProxyRes(e.target.value)}
                  className="w-full bg-canvas-subtle border border-border rounded-lg text-xs text-text-primary px-3 py-2"
                >
                  <option value="360p">360p (Fastest, lowest memory)</option>
                  <option value="480p">480p (Standard balanced)</option>
                  <option value="720p">720p (High clarity preview)</option>
                </select>
              </div>

              <div className="space-y-1">
                <label className="block text-xs font-medium text-text-secondary">
                  Default Export Preset
                </label>
                <select
                  value={defaultExportRes}
                  onChange={(e) => setDefaultExportRes(e.target.value)}
                  className="w-full bg-canvas-subtle border border-border rounded-lg text-xs text-text-primary px-3 py-2"
                >
                  <option value="1080x1920">1080x1920 (9:16 Vertical Short)</option>
                  <option value="1920x1080">1920x1080 (16:9 Landscape Video)</option>
                  <option value="1080x1080">1080x1080 (1:1 Square)</option>
                </select>
              </div>
            </div>
          </Card>

          <Card className="space-y-3">
            <div className="flex items-center justify-between border-b border-border pb-2.5">
              <div className="flex items-center gap-2">
                <FolderLock className="w-4 h-4 text-emerald-700 dark:text-emerald-400" />
                <h2 className="text-xs font-semibold text-text-primary">
                  Protected Storage Boundary
                </h2>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setShowAdvancedPaths((prev) => !prev)}
                className="text-xs h-7 px-2"
              >
                {showAdvancedPaths ? 'Hide System Paths' : 'Show System Paths'}
              </Button>
            </div>
            {showAdvancedPaths ? (
              <div className="text-xs space-y-1.5 font-mono text-text-muted">
                <p className="truncate">Storage Root: {settings?.storage_root || 'Loading...'}</p>
                <p className="truncate">Temp Path: {settings?.temporary_storage_location || 'Loading...'}</p>
                <p className="text-text-secondary text-[11px] pt-1 font-sans">
                  Storage root is restricted to prevent directory traversal and accidental drive root writes.
                </p>
              </div>
            ) : (
              <p className="text-xs text-text-muted">
                Managed workspace paths are active and protected. Expand to inspect exact folder locations.
              </p>
            )}
          </Card>

          <div className="flex justify-end">
            <Button type="submit" isLoading={saving} leftIcon={<Save className="w-4 h-4" />}>
              Save General Settings
            </Button>
          </div>
        </form>
      )}

      {/* TAB CONTENT 2: PROCESSING & PERFORMANCE */}
      {activeTab === 'performance' && (
        <form onSubmit={handleSaveSettings} className="space-y-6">
          <Card className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="space-y-0.5">
              <h2 className="text-xs font-semibold text-text-primary">
                Active Processing Profile
              </h2>
              <p className="text-xs text-text-muted font-mono">
                {maxThreads} FFmpeg threads · {maxJobs} concurrent job · {memoryLimitMb} MB RAM · {accelerationMode.toUpperCase()}
              </p>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => setShowAdvancedPerf((prev) => !prev)}
              className="text-xs h-7 px-2 self-start sm:self-auto"
            >
              {showAdvancedPerf ? 'Hide Advanced Tuning' : 'Show Advanced Tuning'}
            </Button>
          </Card>

          {showAdvancedPerf && (
            <>
          <Card className="space-y-4">
            <div className="flex items-center gap-2 border-b border-border pb-2.5">
              <Cpu className="w-4 h-4 text-brand" />
              <h2 className="text-xs font-semibold text-text-primary">
                CPU-First Hardware Limits
              </h2>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <div className="space-y-1">
                <label className="block text-xs font-medium text-text-secondary">
                  Max FFmpeg Threads
                </label>
                <input
                  type="number"
                  min="1"
                  max="16"
                  value={maxThreads}
                  onChange={(e) => setMaxThreads(Number(e.target.value))}
                  className="w-full bg-canvas-subtle border border-border rounded-lg text-xs text-text-primary px-3 py-2"
                />
                <span className="text-[10px] text-text-muted">
                  Default: 4 threads for Intel Core i3-1220P to prevent UI freeze.
                </span>
              </div>

              <div className="space-y-1">
                <label className="block text-xs font-medium text-text-secondary">
                  Max Concurrent Jobs
                </label>
                <input
                  type="number"
                  min="1"
                  max="4"
                  value={maxJobs}
                  onChange={(e) => setMaxJobs(Number(e.target.value))}
                  className="w-full bg-canvas-subtle border border-border rounded-lg text-xs text-text-primary px-3 py-2"
                />
                <span className="text-[10px] text-text-muted">
                  Default: 1 (single-job queue prevents CPU thermal throttling).
                </span>
              </div>

              <div className="space-y-1">
                <label className="block text-xs font-medium text-text-secondary">
                  RAM Budget (MB)
                </label>
                <input
                  type="number"
                  min="2048"
                  max="32768"
                  step="1024"
                  value={memoryLimitMb}
                  onChange={(e) => setMemoryLimitMb(Number(e.target.value))}
                  className="w-full bg-canvas-subtle border border-border rounded-lg text-xs text-text-primary px-3 py-2"
                />
                <span className="text-[10px] text-text-muted">
                  Default: 8192 MB bounded buffer budget.
                </span>
              </div>
            </div>
          </Card>

          <Card className="space-y-3">
            <div className="flex items-center gap-2 border-b border-border pb-2.5">
              <Zap className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
              <h2 className="text-xs font-semibold text-text-primary">
                Priority Dispatch Rules &amp; Resource Guard
              </h2>
            </div>
            <div className="text-xs text-text-secondary space-y-2">
              <p>The persistent job orchestrator executes tasks according to strict CPU-first priorities:</p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11px] font-mono">
                <div className="p-2.5 bg-canvas-subtle rounded-lg border border-border">
                  <span className="text-brand font-semibold block">1. Timeline &amp; Preview (Priority 200)</span>
                  <span className="text-text-muted">Interactive scrub, proxy streaming, waveform generation.</span>
                </div>
                <div className="p-2.5 bg-canvas-subtle rounded-lg border border-border">
                  <span className="text-indigo-600 dark:text-indigo-400 font-semibold block">2. Shorts Export &amp; Render (Priority 150)</span>
                  <span className="text-text-muted">High-priority batch video transcoding and burn-in.</span>
                </div>
                <div className="p-2.5 bg-canvas-subtle rounded-lg border border-border">
                  <span className="text-amber-700 dark:text-amber-400 font-semibold block">3. Video Analysis &amp; AI (Priority 100)</span>
                  <span className="text-text-muted">Scene detection, Whisper speech-to-text, frame sampling.</span>
                </div>
                <div className="p-2.5 bg-canvas-subtle rounded-lg border border-border">
                  <span className="text-emerald-700 dark:text-emerald-400 font-semibold block">4. Background &amp; Relink (Priority 50)</span>
                  <span className="text-text-muted">Integrity checks, metadata sync, pre-cache generation.</span>
                </div>
              </div>
              <p className="text-[11px] text-text-muted pt-1">
                Resource Pressure Guard: Automatically halts dispatch of new heavy tasks if CPU usage exceeds 95% or RAM usage exceeds 92%.
              </p>
            </div>
          </Card>

          {/* Hardware Acceleration & Video Encoding Card */}
          <Card className="space-y-4">
            <div className="flex items-center justify-between border-b border-border pb-2.5">
              <div className="flex items-center gap-2">
                <Zap className="w-4 h-4 text-purple-400" />
                <h2 className="text-xs font-semibold text-text-primary">
                  Hardware Acceleration &amp; Video Encoding
                </h2>
              </div>
              <Badge
                variant={accelerationMode === 'cpu' ? 'default' : 'purple'}
                className="font-mono text-[10px] uppercase"
              >
                {accelerationMode === 'cpu' ? 'Software (CPU)' : `${accelerationMode} Mode`}
              </Badge>
            </div>

            <div className="text-xs text-text-secondary space-y-3">
              <p className="text-[11px] text-text-muted">
                Configure primary video export transcoding pipeline. Unsupported hardware modes are automatically detected and disabled to guarantee bitstream integrity and prevent export failures.
              </p>

              <div className="space-y-2">
                {(() => {
                  const isFamilyVerified = (fam: string) => {
                    if (!unifiedDiag?.hardware_acceleration) return false;
                    return (unifiedDiag.hardware_acceleration.probes || []).some(
                      (p) => p.family.toLowerCase() === fam.toLowerCase() && p.status === 'verified'
                    );
                  };

                  const modes = [
                    {
                      id: 'cpu',
                      label: 'CPU (Default)',
                      desc: 'Pure software encoding via libx264/libx265. Maximum bitstream determinism and 100% universal compatibility.',
                      supported: true,
                      badge: 'Universal',
                    },
                    {
                      id: 'auto',
                      label: 'Auto (Recommended)',
                      desc: 'Automatically dispatches to the fastest verified hardware encoder (falls back to CPU if unavailable or busy).',
                      supported: true,
                      badge: 'Adaptive',
                    },
                    {
                      id: 'qsv',
                      label: 'Intel Quick Sync (QSV)',
                      desc: 'Intel integrated/discrete GPU hardware ASIC (h264_qsv, hevc_qsv). Ultra-fast encoding with low CPU load.',
                      supported: isFamilyVerified('qsv'),
                      badge: 'Intel GPU',
                    },
                    {
                      id: 'nvenc',
                      label: 'NVIDIA (NVENC)',
                      desc: 'NVIDIA NVENC dedicated hardware encoder (h264_nvenc, hevc_nvenc).',
                      supported: isFamilyVerified('nvenc'),
                      badge: 'NVIDIA GPU',
                    },
                    {
                      id: 'amf',
                      label: 'AMD (AMF)',
                      desc: 'AMD Advanced Media Framework hardware encoder (h264_amf, hevc_amf).',
                      supported: isFamilyVerified('amf'),
                      badge: 'AMD GPU',
                    },
                  ];

                  return modes.map((mode) => (
                    <label
                      key={mode.id}
                      className={`flex items-start gap-3 p-3 rounded-lg border transition cursor-pointer ${
                        accelerationMode === mode.id
                          ? 'bg-brand/10 border-brand/50 text-text-primary'
                          : mode.supported
                          ? 'bg-canvas-subtle border-border hover:bg-surface-hover text-text-secondary'
                          : 'bg-canvas-subtle/50 border-border/40 opacity-60 cursor-not-allowed text-text-muted'
                      }`}
                    >
                      <input
                        type="radio"
                        name="accelerationMode"
                        value={mode.id}
                        disabled={!mode.supported}
                        checked={accelerationMode === mode.id}
                        onChange={(e) => setAccelerationMode(e.target.value)}
                        className="mt-0.5 text-brand focus:ring-brand"
                      />
                      <div className="flex-1 space-y-0.5">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-semibold text-text-primary flex items-center gap-1.5">
                            {mode.label}
                            {mode.supported ? (
                              <Badge variant="default" className="text-[9px] py-0">
                                {mode.badge}
                              </Badge>
                            ) : (
                              <Badge variant="danger" className="text-[9px] py-0">
                                Unsupported Hardware
                              </Badge>
                            )}
                          </span>
                        </div>
                        <p className="text-[11px] text-text-muted">{mode.desc}</p>
                      </div>
                    </label>
                  ));
                })()}
              </div>
            </div>
          </Card>

          <div className="flex justify-end">
            <Button type="submit" isLoading={saving} leftIcon={<Save className="w-4 h-4" />}>
              Save Performance Settings
            </Button>
          </div>
            </>
          )}
        </form>
      )}

      {/* TAB CONTENT 3: STORAGE MANAGEMENT */}
      {activeTab === 'storage' && (
        <div className="space-y-6">
          {/* Low Storage or Quota Warning Banners */}
          {storageData?.is_low_storage && (
            <div className="p-4 bg-red-500/10 border border-red-500/30 rounded-xl text-red-700 dark:text-red-400 text-xs flex items-center gap-3">
              <ShieldAlert className="w-5 h-5 shrink-0" />
              <div>
                <p className="font-semibold">Low Physical Disk Storage Warning: Less than 5 GB Free</p>
                <p className="text-text-muted mt-0.5">
                  Your system has {formatBytes(storageData.free_disk_space_bytes)} available. Run safe cleanup below or move exports to free disk space.
                </p>
              </div>
            </div>
          )}

          {quotaStatus?.is_exceeded && (
            <div className="p-4 bg-red-500/10 border border-red-500/30 rounded-xl text-red-700 dark:text-red-400 text-xs flex items-center gap-3">
              <ShieldAlert className="w-5 h-5 shrink-0" />
              <div>
                <p className="font-semibold">Storage Quota Exceeded</p>
                <ul className="list-disc pl-4 mt-0.5 space-y-0.5 text-text-secondary">
                  {quotaStatus.warning_reasons.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              </div>
            </div>
          )}

          {quotaStatus?.is_warning && !quotaStatus?.is_exceeded && (
            <div className="p-4 bg-amber-500/10 border border-amber-500/30 rounded-xl text-amber-700 dark:text-amber-400 text-xs flex items-center gap-3">
              <AlertTriangle className="w-5 h-5 shrink-0" />
              <div>
                <p className="font-semibold">Storage Quota Warning Threshold Reached</p>
                <ul className="list-disc pl-4 mt-0.5 space-y-0.5 text-text-secondary">
                  {quotaStatus.warning_reasons.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              </div>
            </div>
          )}

          {/* Disk Overview */}
          <Card className="space-y-4">
            <div className="flex items-center justify-between border-b border-border pb-2.5">
              <div className="flex items-center gap-2">
                <HardDrive className="w-4 h-4 text-brand" />
                <h2 className="text-xs font-semibold text-text-primary">
                  Disk Space Overview
                </h2>
              </div>
              <div className="flex items-center gap-2">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={async () => {
                    const [st, q] = await Promise.all([
                      fetchStorageBreakdown().catch(() => null),
                      fetchStorageQuotas().catch(() => null),
                    ]);
                    if (st) setStorageData(st);
                    if (q) setQuotaStatus(q);
                  }}
                  className="text-xs h-7 px-2"
                  leftIcon={<RefreshCw className="w-3 h-3" />}
                >
                  Refresh Storage Usage
                </Button>
                <Badge variant={storageData?.is_low_storage ? 'warning' : 'success'}>
                  {storageData?.is_low_storage ? 'Storage Low' : 'Storage Healthy'}
                </Badge>
              </div>
            </div>

            {(() => {
              const totalDisk = storageData?.total_disk_space_bytes || 0;
              const usedDisk = storageData?.used_disk_space_bytes || 0;
              const freeDisk = storageData?.free_disk_space_bytes || 0;
              const usedPct = totalDisk > 0 ? Math.min(100, Math.round((usedDisk / totalDisk) * 100)) : 0;
              const radius = 36;
              const circ = 2 * Math.PI * radius;
              const dashOffset = circ - (usedPct / 100) * circ;
              const ringColor = usedPct >= 90 ? '#ef4444' : usedPct >= 75 ? '#f59e0b' : '#6366f1';

              return (
                <div className="grid grid-cols-1 sm:grid-cols-12 gap-4 items-center">
                  {/* Visual SVG Donut Gauge */}
                  <div className="sm:col-span-3 flex items-center justify-center">
                    <Tooltip content={`${usedPct}% of disk capacity in use`} side="right">
                      <div className="relative w-24 h-24 flex items-center justify-center">
                        <svg className="w-24 h-24 -rotate-90" viewBox="0 0 88 88" aria-hidden="true">
                          <circle cx="44" cy="44" r={radius} fill="none" stroke="var(--color-border)" strokeWidth="8" />
                          <circle
                            cx="44"
                            cy="44"
                            r={radius}
                            fill="none"
                            stroke={ringColor}
                            strokeWidth="8"
                            strokeLinecap="round"
                            strokeDasharray={circ}
                            strokeDashoffset={dashOffset}
                          />
                        </svg>
                        <div className="absolute inset-0 flex flex-col items-center justify-center">
                          <span className="text-sm font-semibold font-mono tabular-nums text-text-primary">
                            {usedPct}%
                          </span>
                          <span className="text-[9px] text-text-muted">used</span>
                        </div>
                      </div>
                    </Tooltip>
                  </div>

                  {/* 3 Metric Cards */}
                  <div className="sm:col-span-9 grid grid-cols-1 sm:grid-cols-3 gap-3">
                    <div className="p-3 bg-canvas-subtle rounded-xl border border-border">
                      <span className="text-[10px] text-text-muted block">Total Disk Capacity</span>
                      <span className="text-sm font-semibold font-mono tabular-nums text-text-primary">
                        {formatBytes(totalDisk)}
                      </span>
                    </div>
                    <div className="p-3 bg-canvas-subtle rounded-xl border border-border">
                      <span className="text-[10px] text-text-muted block">Free Disk Space</span>
                      <span className="text-sm font-semibold font-mono tabular-nums text-emerald-700 dark:text-emerald-400">
                        {formatBytes(freeDisk)}
                      </span>
                    </div>
                    <div className="p-3 bg-canvas-subtle rounded-xl border border-border">
                      <span className="text-[10px] text-text-muted block">Used Disk Space</span>
                      <span className="text-sm font-semibold font-mono tabular-nums text-text-secondary">
                        {formatBytes(usedDisk)}
                      </span>
                    </div>
                  </div>
                </div>
              );
            })()}

            {/* Quota Progress Bars */}
            {quotaStatus && quotaStatus.quota_settings && (
              <div className="pt-2 border-t border-border space-y-3">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium text-text-secondary">Storage Quota Tracking &amp; Utilization</span>
                  {quotaStatus.quota_settings.storage_limit_bytes && (
                    <span className="font-mono text-text-muted">
                      {formatBytes(quotaStatus.total_usage_bytes)} / {formatBytes(quotaStatus.quota_settings.storage_limit_bytes)} ({quotaStatus.total_utilization_pct || 0}%)
                    </span>
                  )}
                </div>

                {quotaStatus.quota_settings.storage_limit_bytes && (
                  <div className="space-y-1">
                    <div className="w-full bg-border/40 rounded-full h-2 overflow-hidden">
                      <div
                        className={`h-full transition-[width] duration-300 ${
                          (quotaStatus.total_utilization_pct || 0) >= 100
                            ? 'bg-red-500'
                            : (quotaStatus.total_utilization_pct || 0) >= quotaStatus.quota_settings.warning_threshold_percent
                            ? 'bg-amber-500'
                            : 'bg-brand'
                        }`}
                        style={{ width: `${Math.min(quotaStatus.total_utilization_pct || 0, 100)}%` }}
                      />
                    </div>
                  </div>
                )}
              </div>
            )}
          </Card>

          {/* Advanced Storage Details Toggle */}
          <div className="flex items-center justify-between pt-1">
            <span className="text-xs font-medium text-text-secondary">
              Advanced Storage Breakdown, Quotas &amp; Audit History
            </span>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => setShowAdvancedStorage((prev) => !prev)}
              className="text-xs h-7 px-2"
            >
              {showAdvancedStorage ? 'Hide Advanced Details' : 'Show Advanced Details'}
            </Button>
          </div>

          {showAdvancedStorage && (
            <>
          {/* Categorized Breakdown */}
          <Card className="space-y-4">
            <div className="flex items-center justify-between border-b border-border pb-2.5">
              <div className="flex items-center gap-2">
                <Layers className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
                <h2 className="text-xs font-semibold text-text-primary">
                  Managed Storage Category Breakdown
                </h2>
              </div>
              {Boolean(storageData?.categories?.canonical_shared_media_bytes) && (
                <Badge variant="purple">
                  Deduplication Active
                </Badge>
              )}
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              {[
                { label: 'Source Media', bytes: storageData?.categories.source_media_bytes || 0, desc: 'Original imported video assets' },
                { label: 'Canonical Shared Media', bytes: storageData?.categories.canonical_shared_media_bytes || 0, desc: 'Deduplicated physical assets' },
                { label: 'Logical Assets (Virtual)', bytes: storageData?.categories.logical_media_assets_bytes || 0, desc: 'Total references across projects' },
                { label: 'Generated Shorts', bytes: storageData?.categories.generated_video_bytes || 0, desc: 'AI-generated vertical clips' },
                { label: 'Rendered Exports', bytes: storageData?.categories.rendered_exports_bytes || storageData?.categories.exports_bytes || 0, desc: 'Completed burn-in exports' },
                { label: 'Extracted Audio', bytes: storageData?.categories.extracted_audio_bytes || 0, desc: '16kHz mono Whisper tracks' },
                { label: 'Keyframes & Thumbs', bytes: storageData?.categories.keyframes_and_thumbnails_bytes || storageData?.categories.thumbnails_bytes || 0, desc: 'Thumbnails & sampled frames' },
                { label: 'Analysis & Transcripts', bytes: storageData?.categories.transcripts_and_analysis_bytes || storageData?.categories.extracted_frames_bytes || 0, desc: 'AI scenes & dialogue data' },
                { label: 'Temporary Uploads', bytes: storageData?.categories.temporary_uploads_bytes || 0, desc: 'Staged chunk buffers' },
                { label: 'Temporary Renders', bytes: storageData?.categories.temporary_rendering_bytes || 0, desc: 'FFmpeg scratch & sub workspaces' },
                { label: 'Database & Backups', bytes: storageData?.categories.database_and_backups_bytes || storageData?.categories.database_bytes || 0, desc: 'SQLite DB & snapshots' },
                { label: 'Proxies & Cache', bytes: storageData?.categories.proxies_bytes || 0, desc: 'Fast scrub transcodes' },
              ].map((c) => (
                <div key={c.label} className="p-3 bg-canvas-subtle rounded-xl border border-border">
                  <span className="text-xs font-semibold text-text-primary block">{c.label}</span>
                  <span className="text-sm font-mono text-brand font-medium block mt-0.5">
                    {formatBytes(c.bytes)}
                  </span>
                  <span className="text-[10px] text-text-muted block mt-1">{c.desc}</span>
                </div>
              ))}
            </div>
          </Card>

          {/* Safe Disposable Cache Cleanup */}
          <Card className="space-y-4">
            <div className="flex items-center justify-between border-b border-border pb-2.5">
              <div className="flex items-center gap-2">
                <Trash2 className="w-4 h-4 text-amber-700 dark:text-amber-400" />
                <h2 className="text-xs font-semibold text-text-primary">
                  Safe Disposable Cache Cleanup
                </h2>
              </div>
              <Button
                variant="outline"
                size="sm"
                onClick={handlePreviewCleanup}
                leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
              >
                Preview Cleanup
              </Button>
            </div>

            <p className="text-xs text-text-secondary leading-relaxed">
              Safe cache cleanup strictly targets temporary files in the <span className="font-mono text-text-primary">temp/</span> folder.
              It <strong className="text-text-primary">never touches</strong> source videos, project timelines, rendered exports, or the database.
            </p>

            {cleanupPreview && (
              <div className="p-4 bg-canvas-subtle border border-amber-500/30 rounded-xl space-y-4">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-text-primary">Cleanup Preview Assessment</span>
                  <Badge variant="warning">
                    {cleanupPreview.eligible_files_count} files ({formatBytes(cleanupPreview.total_bytes_to_free)})
                  </Badge>
                </div>

                <div className="text-[11px] text-text-muted space-y-1">
                  <p>Eligible for removal: {cleanupPreview.eligible_files_count} transient files.</p>
                  <p className="text-emerald-700 dark:text-emerald-400">
                    Protected rules: {cleanupPreview.protected_categories.join(', ')}.
                  </p>
                </div>

                {cleanupPreview.eligible_files_count > 0 ? (
                  <div className="space-y-3 pt-2 border-t border-border">
                    <p className="text-xs text-text-secondary">
                      To confirm deletion of {formatBytes(cleanupPreview.total_bytes_to_free)}, enter the confirmation token below:
                    </p>
                    <div className="flex items-center gap-3">
                      <div className="font-mono text-xs bg-canvas px-3 py-1.5 rounded-lg border border-border select-all text-text-primary">
                        {cleanupPreview.confirmation_token}
                      </div>
                      <input
                        type="text"
                        placeholder="Enter token to confirm"
                        value={tokenInput}
                        onChange={(e) => setTokenInput(e.target.value.toUpperCase())}
                        className="bg-canvas border border-border rounded-lg text-xs font-mono text-text-primary px-3 py-1.5 w-44"
                      />
                      <Button
                        variant="danger"
                        size="sm"
                        isLoading={cleaning}
                        onClick={handleExecuteCleanup}
                        disabled={tokenInput.trim() !== cleanupPreview.confirmation_token}
                        leftIcon={<Trash2 className="w-3.5 h-3.5" />}
                      >
                        Execute Safe Cleanup
                      </Button>
                    </div>
                  </div>
                ) : (
                  <p className="text-xs text-emerald-700 dark:text-emerald-400">No disposable cache files found. Storage is clean.</p>
                )}
              </div>
            )}
          </Card>

          {/* Section: Storage Quotas & Automatic Pruning Configuration Form */}
          <Card className="space-y-4">
            <div className="flex items-center gap-2 border-b border-border pb-2.5">
              <Sliders className="w-4 h-4 text-emerald-700 dark:text-emerald-400" />
              <h2 className="text-xs font-semibold text-text-primary">
                Storage Quotas &amp; Automatic Pruning Policies
              </h2>
            </div>

            <form onSubmit={handleSaveQuotas} className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                <div>
                  <label className="block text-xs font-medium text-text-secondary mb-1">
                    Overall Storage Limit (GB)
                  </label>
                  <input
                    type="number"
                    step="0.5"
                    min="1"
                    placeholder="Unlimited"
                    value={storageLimitGb}
                    onChange={(e) => setStorageLimitGb(e.target.value)}
                    className="w-full bg-canvas-subtle border border-border rounded-lg text-xs text-text-primary px-3 py-2"
                  />
                  <span className="text-[10px] text-text-muted mt-0.5 block">Leave blank for unlimited.</span>
                </div>

                <div>
                  <label className="block text-xs font-medium text-text-secondary mb-1">
                    Generated Video Limit (GB)
                  </label>
                  <input
                    type="number"
                    step="0.5"
                    min="1"
                    placeholder="Unlimited"
                    value={genVideoLimitGb}
                    onChange={(e) => setGenVideoLimitGb(e.target.value)}
                    className="w-full bg-canvas-subtle border border-border rounded-lg text-xs text-text-primary px-3 py-2"
                  />
                  <span className="text-[10px] text-text-muted mt-0.5 block">AI shorts &amp; clips quota.</span>
                </div>

                <div>
                  <label className="block text-xs font-medium text-text-secondary mb-1">
                    Temporary Storage Limit (GB)
                  </label>
                  <input
                    type="number"
                    step="0.5"
                    min="0.5"
                    placeholder="Unlimited"
                    value={tempStorageLimitGb}
                    onChange={(e) => setTempStorageLimitGb(e.target.value)}
                    className="w-full bg-canvas-subtle border border-border rounded-lg text-xs text-text-primary px-3 py-2"
                  />
                  <span className="text-[10px] text-text-muted mt-0.5 block">Uploads &amp; render staging buffer.</span>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-2 border-t border-border">
                <div>
                  <label className="block text-xs font-medium text-text-secondary mb-1">
                    Warning Threshold Percentage ({warningThresholdPct}%)
                  </label>
                  <input
                    type="range"
                    min="50"
                    max="95"
                    step="5"
                    value={warningThresholdPct}
                    onChange={(e) => setWarningThresholdPct(Number(e.target.value))}
                    className="w-full accent-brand cursor-pointer"
                  />
                  <div className="flex justify-between text-[10px] text-text-muted mt-1">
                    <span>50%</span>
                    <span>80%</span>
                    <span>85% (Default)</span>
                    <span>95%</span>
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-medium text-text-secondary mb-1">
                    Automatic Pruning Retention (Hours)
                  </label>
                  <input
                    type="number"
                    min="1"
                    max="720"
                    value={autoPruneRetentionHours}
                    onChange={(e) => setAutoPruneRetentionHours(Number(e.target.value))}
                    className="w-full bg-canvas-subtle border border-border rounded-lg text-xs text-text-primary px-3 py-2"
                  />
                  <span className="text-[10px] text-text-muted mt-0.5 block">
                    Stale temporary files older than this will be eligible for pruning.
                  </span>
                </div>
              </div>

              <div className="pt-2 border-t border-border">
                <label className="flex items-center gap-2 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={autoPruneEnabled}
                    onChange={(e) => setAutoPruneEnabled(e.target.checked)}
                    className="rounded border-border text-brand focus:ring-brand"
                  />
                  <span className="text-xs font-medium text-text-primary">
                    Enable Automatic Pruning of Stale Temporary Files
                  </span>
                </label>
                <p className="text-[11px] text-text-muted mt-1 pl-6">
                  Disabled by default. When enabled, only transient files exceeding the retention window are safely removed. Original source media and active projects are strictly protected.
                </p>
              </div>

              <div className="flex justify-end pt-2">
                <Button
                  type="submit"
                  size="sm"
                  onClick={handleSaveQuotas}
                  isLoading={savingQuotas}
                  leftIcon={<Save className="w-3.5 h-3.5" />}
                >
                  Save Quotas &amp; Policies
                </Button>
              </div>
            </form>
          </Card>

          {/* Section: Granular Maintenance Cleanup & Stale Artifacts */}
          <Card className="space-y-4">
            <div className="flex items-center justify-between border-b border-border pb-2.5">
              <div className="flex items-center gap-2">
                <Trash2 className="w-4 h-4 text-amber-700 dark:text-amber-400" />
                <h2 className="text-xs font-semibold text-text-primary">
                  Safe Maintenance Cleanup &amp; Crash Recovery
                </h2>
              </div>
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  isLoading={recoveringStale}
                  onClick={handleRecoverStale}
                  leftIcon={<Shield className="w-3.5 h-3.5 text-brand" />}
                >
                  Recover Stale Artifacts
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={handlePreviewMaintenanceCleanup}
                  leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
                >
                  Scan Cleanup Candidates
                </Button>
              </div>
            </div>

            <p className="text-xs text-text-secondary leading-relaxed">
              Scan for orphaned upload chunks, abandoned FFmpeg temporary files, and failed renders.
              Original source media and canonical shared assets with active references are <strong className="text-text-primary">strictly protected</strong>.
            </p>

            {/* Category selection filters */}
            <div className="flex flex-wrap gap-2 pt-2 border-t border-border">
              {[
                { id: 'orphaned_uploads', label: 'Orphaned Uploads (.part, .uploading)' },
                { id: 'abandoned_ffmpeg', label: 'Abandoned Render Workspaces' },
                { id: 'failed_renders', label: 'Failed Render Outputs' },
                { id: 'expired_temp_files', label: 'Expired Temp Files' },
              ].map((cat) => {
                const isSelected = selectedCleanupCategories.includes(cat.id);
                return (
                  <button
                    key={cat.id}
                    type="button"
                    onClick={() => {
                      setSelectedCleanupCategories((prev) =>
                        isSelected ? prev.filter((c) => c !== cat.id) : [...prev, cat.id]
                      );
                    }}
                    className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-medium border transition ${
                      isSelected
                        ? 'border-brand bg-brand-subtle text-text-primary'
                        : 'border-border bg-canvas-subtle text-text-muted hover:border-border-focus'
                    }`}
                  >
                    {isSelected ? <CheckSquare className="w-3.5 h-3.5 text-brand" /> : <Square className="w-3.5 h-3.5" />}
                    <span>{cat.label}</span>
                  </button>
                );
              })}
            </div>

            {/* Candidates Preview Table */}
            {maintPreview && (
              <div className="p-4 bg-canvas-subtle border border-amber-500/30 rounded-xl space-y-4">
                <div className="flex items-center justify-between">
                  <div>
                    <span className="text-xs font-semibold text-text-primary block">
                      Discovered Cleanup Candidates ({maintPreview.total_candidates} total)
                    </span>
                    <span className="text-[11px] text-text-muted">
                      Eligible: {maintPreview.eligible_candidates_count} ({formatBytes(maintPreview.total_eligible_bytes)}) |
                      Protected/Blocked: {maintPreview.blocked_candidates_count} ({formatBytes(maintPreview.total_blocked_bytes)})
                    </span>
                  </div>
                  <Badge variant="warning">
                    {formatBytes(maintPreview.total_eligible_bytes)} Reclaimable
                  </Badge>
                </div>

                {maintPreview.candidates && maintPreview.candidates.length > 0 ? (
                  <div className="space-y-3 pt-2 border-t border-border">
                    <div className="overflow-x-auto max-h-60 overflow-y-auto">
                      <table className="w-full text-left text-xs font-mono">
                        <thead>
                          <tr className="border-b border-border text-text-muted text-[10px] uppercase">
                            <th className="py-2 px-2">Path</th>
                            <th className="py-2 px-2">Category</th>
                            <th className="py-2 px-2">Size</th>
                            <th className="py-2 px-2">Status</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border">
                          {maintPreview.candidates.map((c) => (
                            <tr key={c.candidate_id} className="hover:bg-surface/50">
                              <td className="py-1.5 px-2 text-text-primary truncate max-w-xs" title={c.relative_path}>
                                {c.relative_path}
                              </td>
                              <td className="py-1.5 px-2 text-text-secondary">{c.category}</td>
                              <td className="py-1.5 px-2 font-semibold text-text-primary">{formatBytes(c.size_bytes)}</td>
                              <td className="py-1.5 px-2">
                                {c.is_blocked ? (
                                  <Badge variant="danger" size="sm">
                                    Protected: {c.protection_reason || 'Active reference'}
                                  </Badge>
                                ) : (
                                  <Badge variant="success" size="sm">
                                    Eligible
                                  </Badge>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>

                    <div className="flex items-center justify-between pt-2 border-t border-border">
                      <span className="text-[11px] text-text-muted">
                        Preview generated at {new Date(maintPreview.generated_at).toLocaleTimeString()}.
                      </span>
                      <Button
                        variant="danger"
                        size="sm"
                        onClick={handleExecuteMaintenanceCleanup}
                        isLoading={maintCleaning}
                        disabled={maintPreview.eligible_candidates_count === 0}
                        leftIcon={<Trash2 className="w-3.5 h-3.5" />}
                      >
                        Execute Safe Cleanup ({formatBytes(maintPreview.total_eligible_bytes)})
                      </Button>
                    </div>
                  </div>
                ) : (
                  <p className="text-xs text-emerald-700 dark:text-emerald-400">No removable files found. Storage is clean.</p>
                )}
              </div>
            )}

            {/* Execution Result Banner */}
            {maintResult && (
              <div className="p-3.5 bg-emerald-500/10 border border-emerald-500/30 rounded-xl text-xs space-y-1 text-emerald-700 dark:text-emerald-400">
                <div className="flex items-center gap-2 font-semibold">
                  <CheckCircle2 className="w-4 h-4 shrink-0" />
                  <span>Cleanup Completed Successfully</span>
                </div>
                <p className="text-text-secondary">
                  Deleted {maintResult.deleted_count} files, reclaiming {formatBytes(maintResult.bytes_reclaimed)}.
                  {maintResult.skipped_count > 0 && ` (${maintResult.skipped_count} items skipped/protected)`}
                </p>
              </div>
            )}
          </Card>

          {/* ZE-29.8: System Logs Retention, Cleanup & Diagnostic Bundle */}
          <LogRetentionCard />

          {/* Section: Cleanup Audit History */}
          <Card className="space-y-4">
            <div className="flex items-center justify-between border-b border-border pb-2.5">
              <div className="flex items-center gap-2">
                <Clock className="w-4 h-4 text-brand" />
                <h2 className="text-xs font-semibold text-text-primary">
                  Recent Storage Cleanup Audit History
                </h2>
              </div>
              <Button
                variant="ghost"
                size="sm"
                onClick={async () => {
                  const hist = await fetchCleanupHistory(20).catch(() => []);
                  setCleanupHistory(hist);
                }}
                className="text-xs h-7 px-2"
                leftIcon={<RefreshCw className="w-3 h-3" />}
              >
                Refresh Log
              </Button>
            </div>

            {cleanupHistory && cleanupHistory.length > 0 ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs font-mono">
                  <thead>
                    <tr className="border-b border-border text-text-muted text-[10px] uppercase">
                      <th className="py-2 px-2">Operation ID</th>
                      <th className="py-2 px-2">Timestamp</th>
                      <th className="py-2 px-2">Category</th>
                      <th className="py-2 px-2">Files Deleted</th>
                      <th className="py-2 px-2">Bytes Reclaimed</th>
                      <th className="py-2 px-2">Type</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {cleanupHistory.map((item) => (
                      <tr key={item.id} className="hover:bg-canvas-subtle/50">
                        <td className="py-2 px-2 text-text-primary font-medium">{item.operation_id}</td>
                        <td className="py-2 px-2 text-text-muted font-sans text-[11px]">
                          {new Date(item.timestamp).toLocaleString()}
                        </td>
                        <td className="py-2 px-2 text-text-secondary">{item.cleanup_category}</td>
                        <td className="py-2 px-2 text-text-primary">{item.files_deleted}</td>
                        <td className="py-2 px-2 text-emerald-700 dark:text-emerald-400 font-semibold">{formatBytes(item.bytes_reclaimed)}</td>
                        <td className="py-2 px-2">
                          <Badge variant={item.is_automatic ? 'purple' : 'default'} size="sm">
                            {item.is_automatic ? 'Automatic' : 'Manual'}
                          </Badge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="text-xs text-text-muted italic py-2">No storage cleanup operations recorded yet.</p>
            )}
          </Card>
            </>
          )}

          {/* CLEAR ALL DATA / TOTAL STORAGE RECLAMATION */}
          <Card className="space-y-4 border-red-500/30 bg-red-500/5">
            <div className="flex items-center justify-between border-b border-red-500/20 pb-2.5">
              <div className="flex items-center gap-2">
                <AlertOctagon className="w-4 h-4 text-red-700 dark:text-red-400" />
                <h2 className="text-xs font-semibold text-red-700 dark:text-red-400">
                  Complete User Data Deletion &amp; Storage Reclamation
                </h2>
              </div>
              <Badge variant="danger">High Impact</Badge>
            </div>

            <p className="text-xs text-text-secondary leading-relaxed">
              Permanently stop all running background tasks, delete all managed videos, proxies, thumbnails, extracted frames, candidate clips, scripts, timelines, exports, and temporary files, purge user database tables, and compact the SQLite database file to reclaim physical disk space. External original videos on your drive outside the managed storage directory are safely preserved.
            </p>

            <div className="pt-2 flex items-center justify-between">
              <div className="text-[11px] text-text-muted">
                Requires typing confirmation: <span className="font-mono text-red-700 dark:text-red-400 font-semibold">DELETE ALL USER DATA</span>
              </div>
              <Button
                variant="danger"
                size="sm"
                onClick={handleOpenClearAllModal}
                leftIcon={<Trash2 className="w-3.5 h-3.5" />}
              >
                Clear All Data...
              </Button>
            </div>
          </Card>
        </div>
      )}

      {/* CLEAR ALL DATA CONFIRMATION MODAL WITH PREVIEW */}
      <Dialog
        isOpen={clearAllModalOpen}
        onClose={() => !clearingAll && setClearAllModalOpen(false)}
        title="Confirm Complete User Data Deletion & Storage Reclamation"
      >
        <div className="space-y-4 p-4 text-text-primary">
          <div className="p-3 bg-red-500/10 border border-red-500/30 rounded-lg flex items-start gap-3">
            <AlertOctagon className="w-5 h-5 text-red-700 dark:text-red-400 shrink-0 mt-0.5" />
            <div className="text-xs space-y-1">
              <p className="font-semibold text-red-700 dark:text-red-400">Warning: This action permanently wipes all user data.</p>
              <p className="text-text-secondary">
                All managed videos, proxies, thumbnails, frames, short clips, timelines, exports, and database records will be erased. The SQLite database will be truncated and compacted (VACUUM).
              </p>
            </div>
          </div>

          {/* Cleanup Assessment Preview */}
          {loadingPreview ? (
            <div className="p-4 bg-canvas-subtle rounded-xl border border-border text-center text-xs text-text-muted flex items-center justify-center gap-2">
              <RefreshCw className="w-3.5 h-3.5 animate-spin text-brand" />
              <span>Inspecting storage usage &amp; counting files...</span>
            </div>
          ) : userDataPreview ? (
            <div className="p-3.5 bg-canvas-subtle rounded-xl border border-border space-y-3">
              <div className="flex items-center justify-between text-xs font-semibold text-text-primary">
                <span>Storage Cleanup Assessment</span>
                <span className="text-emerald-700 dark:text-emerald-400 font-mono">
                  ~{userDataPreview.formatted_reclaimable_space} reclaimable
                </span>
              </div>

              {userDataPreview.active_jobs_count > 0 && (
                <div className="p-2.5 bg-amber-500/10 border border-amber-500/30 rounded-lg text-amber-700 dark:text-amber-400 text-xs flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 shrink-0" />
                  <span>
                    Warning: {userDataPreview.active_jobs_count} running process(es) will be stopped and terminated immediately.
                  </span>
                </div>
              )}

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-center text-xs">
                <div className="p-2 bg-surface rounded-lg border border-border">
                  <span className="text-text-muted text-[10px] uppercase block">Videos</span>
                  <span className="font-mono font-bold text-text-primary mt-0.5 block">
                    {userDataPreview.video_count}
                  </span>
                </div>
                <div className="p-2 bg-surface rounded-lg border border-border">
                  <span className="text-text-muted text-[10px] uppercase block">Short Clips</span>
                  <span className="font-mono font-bold text-text-primary mt-0.5 block">
                    {userDataPreview.clip_count}
                  </span>
                </div>
                <div className="p-2 bg-surface rounded-lg border border-border">
                  <span className="text-text-muted text-[10px] uppercase block">Frames</span>
                  <span className="font-mono font-bold text-text-primary mt-0.5 block">
                    {userDataPreview.frame_count}
                  </span>
                </div>
                <div className="p-2 bg-surface rounded-lg border border-border">
                  <span className="text-text-muted text-[10px] uppercase block">Temp Files</span>
                  <span className="font-mono font-bold text-text-primary mt-0.5 block">
                    {userDataPreview.temp_file_count}
                  </span>
                </div>
              </div>
            </div>
          ) : null}

          <div className="text-xs space-y-2">
            <label className="block text-text-secondary">
              To proceed, please type <span className="font-mono text-red-700 dark:text-red-400 font-bold">DELETE ALL USER DATA</span> in capital letters:
            </label>
            <input
              type="text"
              value={clearAllInput}
              onChange={(e) => setClearAllInput(e.target.value)}
              placeholder="Type DELETE ALL USER DATA to confirm"
              className="w-full bg-canvas border border-border focus:border-red-500 rounded-lg text-sm font-mono text-text-primary px-3 py-2 outline-none"
              autoFocus
            />
          </div>

          <div className="flex justify-end gap-3 pt-3 border-t border-border">
            <Button
              variant="ghost"
              size="sm"
              disabled={clearingAll}
              onClick={() => setClearAllModalOpen(false)}
            >
              Cancel
            </Button>
            <Button
              variant="danger"
              size="sm"
              isLoading={clearingAll}
              disabled={
                clearAllInput.trim().toUpperCase() !== 'DELETE ALL USER DATA' &&
                clearAllInput.trim().toUpperCase() !== 'DELETE'
              }
              onClick={handleExecuteClearAll}
              leftIcon={<Trash2 className="w-3.5 h-3.5" />}
            >
              Permanently Reclaim All User Data
            </Button>
          </div>
        </div>
      </Dialog>

      {/* TAB CONTENT 4: BACKUPS & RECOVERY */}
      {activeTab === 'backups' && (
        <div className="space-y-5">
          {/* Top Studio Grid: Create Snapshot + Recovery Readiness */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-stretch">
            {/* Create Backup */}
            <Card className="lg:col-span-5 p-4 rounded-2xl border border-border bg-surface flex flex-col justify-between space-y-4">
              <div className="space-y-3">
                <div className="flex items-center justify-between border-b border-border pb-2.5">
                  <div className="flex items-center gap-2">
                    <Archive className="w-4 h-4 text-indigo-600 dark:text-indigo-400 shrink-0" />
                    <h2 className="text-xs font-semibold text-text-primary">
                      Create Database Backup Snapshot
                    </h2>
                  </div>
                </div>

                <div className="space-y-2.5">
                  <label className="block text-[11px] text-text-secondary">
                    Snapshot label
                  </label>
                  <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
                    <input
                      type="text"
                      placeholder="e.g. milestone_edit, pre_render"
                      value={backupLabel}
                      onChange={(e) => setBackupLabel(e.target.value)}
                      className="h-9 bg-canvas border border-border rounded-lg text-xs text-text-primary placeholder:text-text-muted px-3 flex-1 focus:outline-none focus:border-border-focus"
                    />
                    <Button
                      variant="primary"
                      size="sm"
                      className="h-9 shrink-0"
                      isLoading={creatingBackup}
                      onClick={handleCreateBackup}
                      leftIcon={<Download className="w-3.5 h-3.5" />}
                    >
                      Create Backup
                    </Button>
                  </div>
                </div>
              </div>

              <p className="text-[11px] text-text-muted leading-relaxed">
                Creates a consistent, hot SQLite WAL backup verified with{' '}
                <span className="font-mono text-text-secondary">PRAGMA integrity_check</span>.
              </p>
            </Card>

            {/* Recovery Overview */}
            <Card className="lg:col-span-7 p-4 rounded-2xl border border-border bg-surface flex flex-col justify-between space-y-4">
              <div className="flex items-center justify-between gap-2 border-b border-border pb-2.5">
                <div className="flex items-center gap-2">
                  <RotateCcw className="w-4 h-4 text-indigo-600 dark:text-indigo-400 shrink-0" />
                  <h2 className="text-xs font-semibold text-text-primary">
                    Crash Recovery &amp; Project Health
                  </h2>
                </div>
                <Badge variant={recoveryStatus?.recovery_ready ? 'success' : 'default'}>
                  {recoveryStatus?.recovery_ready ? 'Recovery Ready' : 'Inspecting'}
                </Badge>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
                <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1 min-w-0">
                  <span className="text-[11px] text-text-muted block">Last verified backup</span>
                  <span className="font-medium text-text-primary block truncate" title={recoveryStatus?.last_backup?.backup_filename || 'No backups yet'}>
                    {recoveryStatus?.last_backup?.backup_filename || 'No backups yet'}
                  </span>
                  <span className="text-[11px] font-mono tabular-nums text-text-muted block">
                    {recoveryStatus?.last_backup ? formatBytes(recoveryStatus.last_backup.file_size_bytes) : 'Create a snapshot'}
                  </span>
                </div>

                <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1 min-w-0">
                  <span className="text-[11px] text-text-muted block">Interrupted jobs</span>
                  <span className={`text-lg font-semibold font-mono tabular-nums block ${(recoveryStatus?.interrupted_jobs_count || 0) > 0 ? 'text-amber-700 dark:text-amber-400' : 'text-text-primary'}`}>
                    {recoveryStatus?.interrupted_jobs_count || 0}
                  </span>
                  <span className="text-[11px] text-text-muted block">
                    Checkpoints preserved
                  </span>
                </div>

                <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1 min-w-0">
                  <span className="text-[11px] text-text-muted block">Missing media assets</span>
                  <span className={`text-lg font-semibold font-mono tabular-nums block ${(recoveryStatus?.missing_media_count || 0) > 0 ? 'text-amber-700 dark:text-amber-400' : 'text-text-primary'}`}>
                    {recoveryStatus?.missing_media_count || 0}
                  </span>
                  <span className="text-[11px] text-text-muted block">
                    Relink in Media Library
                  </span>
                </div>
              </div>
            </Card>
          </div>

          {/* Existing Backups Table */}
          {(() => {
            const classifyBackup = (b: BackupItem) => {
              const name = b.backup_filename.toLowerCase();
              if (name.startsWith('pre_migration_')) {
                return { kind: 'auto' as const, label: 'Auto Migration', variant: 'default' as const };
              }
              if (b.is_safety_snapshot || name.includes('pre_restore')) {
                return { kind: 'auto' as const, label: 'Auto Safety', variant: 'warning' as const };
              }
              if (name.includes('pre_test') || name.includes('live_test') || name.includes('live_m20') || name.startsWith('zezedit_')) {
                return { kind: 'auto' as const, label: 'Stage Snapshot', variant: 'default' as const };
              }
              return { kind: 'manual' as const, label: 'Manual', variant: 'purple' as const };
            };
            const manualCount = backups.filter((b) => classifyBackup(b).kind === 'manual').length;
            const autoCount = backups.length - manualCount;
            const visibleBackups =
              backupFilter === 'all'
                ? backups
                : backups.filter((b) => classifyBackup(b).kind === backupFilter);

            return (
          <Card className="p-4 rounded-2xl border border-border bg-surface space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-border pb-3">
              <div className="flex items-center gap-2.5">
                <Clock className="w-4 h-4 text-emerald-700 dark:text-emerald-400 shrink-0" />
                <h2 className="text-xs font-semibold text-text-primary tabular-nums">
                  Existing Backups ({backups.length})
                </h2>
              </div>
              <div className="inline-flex flex-wrap items-center gap-0.5 p-0.5 rounded-xl bg-canvas-subtle border border-border text-[11px]">
                {(
                  [
                    { id: 'all', label: `All (${backups.length})` },
                    { id: 'manual', label: `Manual (${manualCount})` },
                    { id: 'auto', label: `Auto / Migration (${autoCount})` },
                  ] as const
                ).map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() => setBackupFilter(f.id)}
                    className={`px-2.5 py-1 rounded-lg transition-colors tabular-nums ${
                      backupFilter === f.id
                        ? 'bg-surface border border-border text-text-primary font-medium shadow-2xs'
                        : 'border border-transparent text-text-secondary hover:text-text-primary'
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            </div>

            <p className="text-[11px] text-text-muted leading-relaxed">
              Only <span className="font-mono text-text-primary">zezedit.db</span> is active while running. Automatic{' '}
              <span className="font-mono text-text-secondary">pre_migration_*</span> snapshots are safety copies saved during database upgrades.
            </p>

            {visibleBackups.length === 0 ? (
              <div className="py-8 px-4 rounded-xl bg-canvas-subtle border border-dashed border-border text-center text-xs text-text-muted">
                No backups match the selected filter.
              </div>
            ) : (
              <div className="overflow-x-auto rounded-xl border border-border">
                <table className="w-full text-left text-xs">
                  <thead className="bg-canvas-subtle">
                    <tr className="border-b border-border text-text-muted text-[11px] font-medium">
                      <th className="py-2.5 px-3">Filename</th>
                      <th className="py-2.5 px-3">Type</th>
                      <th className="py-2.5 px-3">Size</th>
                      <th className="py-2.5 px-3">Created</th>
                      <th className="py-2.5 px-3">Integrity</th>
                      <th className="py-2.5 px-3 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {visibleBackups.map((b) => {
                      const info = classifyBackup(b);
                      return (
                      <tr key={b.backup_filename} className="hover:bg-surface-hover/60 transition-colors">
                        <td className="py-2.5 px-3 font-mono text-text-primary text-[11px] truncate max-w-xs" title={b.backup_filename}>
                          {b.backup_filename}
                        </td>
                        <td className="py-2.5 px-3">
                          <Badge variant={info.variant}>{info.label}</Badge>
                        </td>
                        <td className="py-2.5 px-3 font-mono tabular-nums text-text-secondary">{formatBytes(b.file_size_bytes)}</td>
                        <td className="py-2.5 px-3 font-mono tabular-nums text-[11px] text-text-muted whitespace-nowrap">
                          {new Date(b.created_at).toLocaleString()}
                        </td>
                        <td className="py-2.5 px-3">
                          <Badge variant={b.integrity_verified ? 'success' : 'danger'}>
                            {b.integrity_verified ? 'Verified OK' : 'Check Failed'}
                          </Badge>
                        </td>
                        <td className="py-2.5 px-3 text-right">
                          <Button
                            variant="outline"
                            size="sm"
                            isLoading={restoringFilename === b.backup_filename}
                            onClick={() => handleRestoreBackup(b.backup_filename)}
                            leftIcon={<RotateCcw className="w-3 h-3" />}
                          >
                            Restore
                          </Button>
                        </td>
                      </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
            );
          })()}
        </div>
      )}

      {/* TAB CONTENT 5: AI PROVIDERS */}
      {activeTab === 'providers' && (
        <div className="space-y-6">
          <AIProviderManager />
          <OfflineVoiceModelsCard />
        </div>
      )}

      {/* TAB CONTENT: TOOLS & DEPENDENCIES (ZE-29.2) */}
      {activeTab === 'tools' && (
        <div className="space-y-6">
          <DependencyToolsManager />
        </div>
      )}

      {/* TAB CONTENT 6: DIAGNOSTICS */}
      {activeTab === 'diagnostics' && (
        <div className="space-y-6">
          {/* Top Status & Controls */}
          <Card className="space-y-3">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-border pb-3">
              <div>
                <div className="flex items-center gap-2">
                  <ShieldCheck className="w-4 h-4 text-emerald-700 dark:text-emerald-400" />
                  <h2 className="text-sm font-semibold text-text-primary">
                    Unified System Diagnostics &amp; Environment Verification
                  </h2>
                  <Badge
                    variant={
                      unifiedDiag?.overall_status === 'healthy'
                        ? 'success'
                        : unifiedDiag?.overall_status === 'degraded'
                        ? 'warning'
                        : 'danger'
                    }
                    className="capitalize text-[10px]"
                  >
                    {unifiedDiag?.overall_status || 'checking...'}
                  </Badge>
                </div>
                <p className="text-xs text-text-muted mt-0.5">
                  Consolidated read-only inspection of host hardware, FFmpeg/FFprobe binaries, 11 storage buckets, SQLite PRAGMAs, and background jobs.
                </p>
              </div>

              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={async () => {
                    await handleRefreshIntegrity();
                    await handleRefreshUnifiedDiag();
                  }}
                  disabled={loadingDiag}
                  leftIcon={<RefreshCw className={`w-3.5 h-3.5 ${loadingDiag ? 'animate-spin' : ''}`} />}
                >
                  {loadingDiag ? 'Inspecting...' : 'Refresh Diagnostics'}
                </Button>
              </div>
            </div>

            {unifiedDiag?.timestamp && (
              <span className="text-[11px] font-mono text-text-muted flex items-center gap-1">
                <Clock className="w-3 h-3" />
                <span>Last verified: {new Date(unifiedDiag.timestamp).toLocaleTimeString()}</span>
              </span>
            )}
          </Card>

          {/* 1. Host Hardware Diagnostics Card */}
          <Card className="space-y-4">
            <div className="flex items-center gap-2 border-b border-border pb-2.5">
              <Cpu className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
              <h2 className="text-xs font-semibold text-text-primary">
                Host Hardware &amp; System Resources
              </h2>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
              <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1">
                <span className="text-[10px] text-text-muted uppercase block">CPU Architecture</span>
                <span className="text-xs font-semibold text-text-primary block truncate font-mono">
                  {unifiedDiag?.hardware.cpu_model || 'Detecting...'}
                </span>
                <span className="text-[11px] text-text-muted block">
                  {unifiedDiag?.hardware.cpu_logical_cores} logical / {unifiedDiag?.hardware.cpu_physical_cores || 1} physical cores
                  {unifiedDiag?.hardware.cpu_usage_pct !== null && ` (${unifiedDiag?.hardware.cpu_usage_pct}% used)`}
                </span>
              </div>

              <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1">
                <span className="text-[10px] text-text-muted uppercase block">System RAM</span>
                <span className="text-xs font-semibold text-text-primary block font-mono">
                  {unifiedDiag ? `${formatBytes(unifiedDiag.hardware.ram_total_bytes - unifiedDiag.hardware.ram_available_bytes)} / ${formatBytes(unifiedDiag.hardware.ram_total_bytes)}` : 'Detecting...'}
                </span>
                <div className="w-full bg-border rounded-full h-1.5 overflow-hidden mt-1">
                  <div
                    className={`h-1.5 rounded-full ${
                      (unifiedDiag?.hardware.ram_used_pct || 0) > 85 ? 'bg-red-500' : 'bg-emerald-500'
                    }`}
                    style={{ width: `${unifiedDiag?.hardware.ram_used_pct || 0}%` }}
                  />
                </div>
                <span className="text-[10px] text-text-muted block">
                  {unifiedDiag?.hardware.ram_used_pct}% utilized ({unifiedDiag ? formatBytes(unifiedDiag.hardware.ram_available_bytes) : ''} free)
                </span>
              </div>

              <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1">
                <span className="text-[10px] text-text-muted uppercase block">Operating System &amp; Runtime</span>
                <span className="text-xs font-semibold text-text-primary block truncate font-mono">
                  {unifiedDiag?.hardware.os_platform} ({unifiedDiag?.hardware.os_version})
                </span>
                <span className="text-[11px] text-text-muted block font-mono">
                  Python {unifiedDiag?.hardware.python_version} • App v{unifiedDiag?.hardware.app_version}
                </span>
              </div>
            </div>
          </Card>

          {/* 2. Media Tooling Diagnostics Card */}
          <Card className="space-y-4">
            <div className="flex items-center gap-2 border-b border-border pb-2.5">
              <Zap className="w-4 h-4 text-amber-700 dark:text-amber-400" />
              <h2 className="text-xs font-semibold text-text-primary">
                Media Processing Tooling (FFmpeg / FFprobe)
              </h2>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-text-primary">FFmpeg Video Encoder</span>
                  <Badge variant={unifiedDiag?.tooling.ffmpeg_available ? 'success' : 'danger'}>
                    {unifiedDiag?.tooling.ffmpeg_available ? 'Available' : 'Missing'}
                  </Badge>
                </div>
                <p className="text-[11px] font-mono text-text-muted truncate">
                  Path: {unifiedDiag?.tooling.ffmpeg_path || 'Not detected in PATH'}
                </p>
                <div className="flex flex-wrap gap-1">
                  {unifiedDiag?.tooling.ffmpeg_acceleration_flags.map((flag) => (
                    <span key={flag} className="px-1.5 py-0.5 rounded bg-surface border border-border text-[10px] font-mono text-text-secondary">
                      {flag}
                    </span>
                  ))}
                </div>
              </div>

              <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-text-primary">FFprobe Stream Prober</span>
                  <Badge variant={unifiedDiag?.tooling.ffprobe_available ? 'success' : 'danger'}>
                    {unifiedDiag?.tooling.ffprobe_available ? 'Available' : 'Missing'}
                  </Badge>
                </div>
                <p className="text-[11px] font-mono text-text-muted truncate">
                  Path: {unifiedDiag?.tooling.ffprobe_path || 'Not detected in PATH'}
                </p>
                <span className="text-[10px] text-text-muted block">
                  Version: {unifiedDiag?.tooling.ffprobe_version || 'Ready'}
                </span>
              </div>
            </div>
          </Card>

          {/* Hardware Acceleration & GPU Encoders Diagnostics Card */}
          <Card className="space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-border pb-2.5">
              <div className="flex items-center gap-2">
                <Zap className="w-4 h-4 text-purple-400" />
                <h2 className="text-xs font-semibold text-text-primary">
                  Hardware Acceleration &amp; GPU Encoders
                </h2>
                <Badge
                  variant={
                    (unifiedDiag?.hardware_acceleration?.probes || []).some((p) => p.status === 'verified')
                      ? 'success'
                      : 'default'
                  }
                  className="capitalize text-[10px]"
                >
                  {(unifiedDiag?.hardware_acceleration?.probes || []).filter((p) => p.status === 'verified').length > 0
                    ? `${(unifiedDiag?.hardware_acceleration?.probes || []).filter((p) => p.status === 'verified').length} Verified`
                    : 'CPU Software Mode'}
                </Badge>
              </div>

              <Button
                variant="outline"
                size="sm"
                onClick={handleProbeHardware}
                disabled={probingHw}
                leftIcon={<RefreshCw className={`w-3.5 h-3.5 ${probingHw ? 'animate-spin' : ''}`} />}
              >
                {probingHw ? 'Probing Encoders...' : 'Re-Probe Encoders'}
              </Button>
            </div>

            {(() => {
              const primaryGpu = unifiedDiag?.hardware_acceleration?.gpus?.[0];
              const verifiedEncoders = (unifiedDiag?.hardware_acceleration?.probes || []).filter(
                (p) => p.status === 'verified'
              );
              const unsupportedEncoders = (unifiedDiag?.hardware_acceleration?.probes || []).filter(
                (p) => p.status !== 'verified'
              );

              return (
                <>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
                    <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1">
                      <span className="text-[10px] text-text-muted uppercase block">Detected GPU</span>
                      <span className="text-xs font-semibold text-text-primary block truncate font-mono">
                        {primaryGpu?.name || 'No Dedicated GPU Detected'}
                      </span>
                      <span className="text-[11px] text-text-muted block">
                        Vendor: {primaryGpu?.vendor?.toUpperCase() || 'N/A'} • {primaryGpu ? 'GPU Device' : 'Software Only'}
                      </span>
                    </div>

                    <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1">
                      <span className="text-[10px] text-text-muted uppercase block">Driver &amp; Tooling</span>
                      <span className="text-xs font-semibold text-text-primary block font-mono truncate">
                        Driver: {primaryGpu?.driver_version || 'Inbox / OS Default'}
                      </span>
                      <span className="text-[11px] text-text-muted block font-mono">
                        FFmpeg: {unifiedDiag?.tooling.ffmpeg_version || 'Active'}
                      </span>
                    </div>

                    <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1">
                      <span className="text-[10px] text-text-muted uppercase block">Acceleration Status</span>
                      <span className="text-xs font-semibold text-text-primary block font-mono">
                        Preference: <span className="uppercase text-brand">{accelerationMode}</span>
                      </span>
                      <span className="text-[10px] text-text-muted block">
                        Last checked:{' '}
                        {unifiedDiag?.hardware_acceleration?.last_probe_timestamp
                          ? new Date(unifiedDiag.hardware_acceleration.last_probe_timestamp).toLocaleTimeString()
                          : 'At startup'}
                      </span>
                    </div>
                  </div>

                  {/* Verified and Unsupported Encoders Breakdown */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs pt-1">
                    <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-text-primary flex items-center gap-1.5">
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-700 dark:text-emerald-400" />
                          Verified Hardware Encoders
                        </span>
                        <Badge variant="success" className="text-[10px]">
                          {verifiedEncoders.length} Operational
                        </Badge>
                      </div>
                      {verifiedEncoders.length > 0 ? (
                        <div className="space-y-1.5 font-mono text-[11px]">
                          {verifiedEncoders.map((enc) => (
                            <div
                              key={enc.encoder_name}
                              className="flex items-center justify-between p-1.5 rounded bg-surface border border-border/50"
                            >
                              <span className="text-emerald-700 dark:text-emerald-400 font-semibold">{enc.encoder_name}</span>
                              <span className="text-text-muted text-[10px]">
                                {enc.family.toUpperCase()} • {enc.codec.toUpperCase()}
                              </span>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <p className="text-[11px] text-text-muted italic">
                          No hardware-accelerated encoders currently verified. Software fallback (libx264) is active.
                        </p>
                      )}
                    </div>

                    <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-text-primary flex items-center gap-1.5">
                          <AlertTriangle className="w-3.5 h-3.5 text-amber-700 dark:text-amber-400" />
                          Unsupported Encoders
                        </span>
                        <Badge variant="default" className="text-[10px]">
                          {unsupportedEncoders.length} Skipped
                        </Badge>
                      </div>
                      {unsupportedEncoders.length > 0 ? (
                        <div className="space-y-1.5 font-mono text-[11px]">
                          {unsupportedEncoders.map((enc) => (
                            <div
                              key={enc.encoder_name}
                              className="flex items-center justify-between p-1.5 rounded bg-surface border border-border/50"
                            >
                              <span className="text-text-secondary">{enc.encoder_name}</span>
                              <span
                                className="text-amber-700 dark:text-amber-400/80 text-[10px] truncate max-w-[140px]"
                                title={enc.diagnostic_reason || enc.status}
                              >
                                {enc.diagnostic_reason || enc.status}
                              </span>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <p className="text-[11px] text-text-muted italic">
                          All probed encoder families are supported.
                        </p>
                      )}
                    </div>
                  </div>
                </>
              );
            })()}
          </Card>

          {/* 3. Managed Storage Directories (11 Categories) */}
          <Card className="space-y-4">
            <div className="flex items-center justify-between border-b border-border pb-2.5">
              <div className="flex items-center gap-2">
                <HardDrive className="w-4 h-4 text-emerald-700 dark:text-emerald-400" />
                <h2 className="text-xs font-semibold text-text-primary">
                  Managed Storage Subdirectories (11 Categories)
                </h2>
              </div>
              <div className="flex items-center gap-3 text-xs font-mono text-text-muted">
                <span>Managed: <strong className="text-text-primary">{formatBytes(unifiedDiag?.total_managed_storage_bytes || 0)}</strong></span>
                <span>Free Disk: <strong className="text-text-primary">{formatBytes(unifiedDiag?.free_disk_space_bytes || 0)}</strong></span>
              </div>
            </div>

            <div className="border border-border rounded-xl overflow-hidden text-xs">
              <table className="w-full text-left">
                <thead className="bg-canvas-subtle border-b border-border text-[10px] uppercase text-text-muted">
                  <tr>
                    <th className="py-2.5 px-3 font-semibold">Category</th>
                    <th className="py-2.5 px-3 font-semibold">Logical Purpose</th>
                    <th className="py-2.5 px-3 font-semibold">Files</th>
                    <th className="py-2.5 px-3 font-semibold">Used Size</th>
                    <th className="py-2.5 px-3 text-right font-semibold">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border font-mono text-[11px]">
                  {unifiedDiag?.storage_directories && unifiedDiag.storage_directories.length > 0 ? (
                    unifiedDiag.storage_directories.map((dir) => (
                      <tr key={dir.category} className="hover:bg-surface-hover/50 transition">
                        <td className="py-2 px-3 font-semibold text-text-primary capitalize">{dir.category}</td>
                        <td className="py-2 px-3 text-text-secondary font-sans">{dir.logical_name}</td>
                        <td className="py-2 px-3 text-text-secondary">{dir.file_count}</td>
                        <td className="py-2 px-3 text-text-muted">{formatBytes(dir.size_bytes)}</td>
                        <td className="py-2 px-3 text-right">
                          <Badge variant={dir.is_writable ? 'success' : dir.exists ? 'warning' : 'danger'} className="text-[10px]">
                            {dir.scan_error ? 'Scan Error' : dir.is_writable ? 'Writable' : dir.exists ? 'Read-only' : 'Missing'}
                          </Badge>
                        </td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan={5} className="py-4 text-center text-text-muted font-sans">
                        Scanning storage categories...
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </Card>

          {/* 4. SQLite Database PRAGMA & File Diagnostics */}
          <Card className="space-y-4">
            <div className="flex items-center justify-between border-b border-border pb-2.5">
              <div className="flex items-center gap-2">
                <Database className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
                <h2 className="text-xs font-semibold text-text-primary">
                  Database Diagnostics &amp; PRAGMA Verification
                </h2>
              </div>
              <div className="flex items-center gap-2 text-xs font-mono text-text-muted">
                <span>DB: {formatBytes(unifiedDiag?.database.db_size_bytes || 0)}</span>
                {unifiedDiag?.database.wal_size_bytes ? (
                  <span>WAL: {formatBytes(unifiedDiag.database.wal_size_bytes)}</span>
                ) : null}
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1">
                <span className="text-[10px] text-text-muted uppercase block">Integrity Check</span>
                <Badge variant={unifiedDiag?.database.integrity_check === 'ok' ? 'success' : 'danger'}>
                  PRAGMA: {unifiedDiag?.database.integrity_check || dbIntegrity?.integrity_check || 'checking...'}
                </Badge>
              </div>

              <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1">
                <span className="text-[10px] text-text-muted uppercase block">Foreign Key Integrity</span>
                <Badge variant={(unifiedDiag?.database.foreign_key_check === 'ok' || dbIntegrity?.foreign_key_check === 'ok') ? 'success' : 'danger'}>
                  {(unifiedDiag?.database.foreign_key_check === 'ok' || dbIntegrity?.foreign_key_check === 'ok') ? 'FK Valid (0 violations)' : (unifiedDiag?.database.foreign_key_check || dbIntegrity?.foreign_key_check || 'FK Checking...')}
                </Badge>
              </div>

              <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1">
                <span className="text-[10px] text-text-muted uppercase block">Journal Mode</span>
                <Badge variant="default">
                  {unifiedDiag?.database.journal_mode || dbIntegrity?.journal_mode || 'WAL'}
                </Badge>
              </div>
            </div>

            {unifiedDiag?.database.issues && unifiedDiag.database.issues.length > 0 && (
              <div className="p-3 bg-red-500/10 border border-red-500/30 rounded-xl space-y-1">
                <span className="text-xs font-semibold text-red-700 dark:text-red-400 block">Issues Detected:</span>
                {unifiedDiag.database.issues.map((iss, idx) => (
                  <p key={idx} className="text-xs text-red-700 dark:text-red-300 font-mono">• {iss}</p>
                ))}
              </div>
            )}

            {/* Table Row Counts */}
            <div className="pt-2">
              <span className="text-[10px] font-semibold text-text-muted uppercase block mb-2">Database Table Row Counts</span>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                {unifiedDiag?.database.tables ? (
                  Object.entries(unifiedDiag.database.tables).map(([tbl, cnt]) => (
                    <div key={tbl} className="p-2.5 bg-canvas-subtle rounded-lg border border-border">
                      <span className="text-[10px] text-text-muted block truncate font-mono">{tbl}</span>
                      <span className="text-sm font-semibold font-mono text-text-primary">{cnt}</span>
                    </div>
                  ))
                ) : dbIntegrity?.table_counts ? (
                  Object.entries(dbIntegrity.table_counts).map(([tbl, cnt]) => (
                    <div key={tbl} className="p-2.5 bg-canvas-subtle rounded-lg border border-border">
                      <span className="text-[10px] text-text-muted block truncate font-mono">{tbl}</span>
                      <span className="text-sm font-semibold font-mono text-text-primary">{cnt}</span>
                    </div>
                  ))
                ) : null}
              </div>
            </div>
          </Card>

          {/* 5. Background Job Queue Diagnostics */}
          <Card className="space-y-4">
            <div className="flex items-center gap-2 border-b border-border pb-2.5">
              <Clock className="w-4 h-4 text-purple-400" />
              <h2 className="text-xs font-semibold text-text-primary">
                Background Job Queue Telemetry
              </h2>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 text-xs font-mono">
              <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1 text-center">
                <span className="text-[10px] text-text-muted uppercase font-sans block">Total Jobs</span>
                <span className="text-lg font-bold text-text-primary">{unifiedDiag?.job_queue.total_jobs || 0}</span>
              </div>

              <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1 text-center">
                <span className="text-[10px] text-text-muted uppercase font-sans block">Running</span>
                <span className="text-lg font-bold text-indigo-600 dark:text-indigo-400">{unifiedDiag?.job_queue.active_jobs || 0}</span>
              </div>

              <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1 text-center">
                <span className="text-[10px] text-text-muted uppercase font-sans block">Queued</span>
                <span className="text-lg font-bold text-amber-700 dark:text-amber-400">{unifiedDiag?.job_queue.queued_jobs || 0}</span>
              </div>

              <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1 text-center">
                <span className="text-[10px] text-text-muted uppercase font-sans block">Failed</span>
                <span className="text-lg font-bold text-red-700 dark:text-red-400">{unifiedDiag?.job_queue.failed_jobs || 0}</span>
              </div>

              <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-1 text-center">
                <span className="text-[10px] text-text-muted uppercase font-sans block">Model Pulls</span>
                <span className="text-lg font-bold text-emerald-700 dark:text-emerald-400">{unifiedDiag?.job_queue.model_pull_jobs || 0}</span>
              </div>
            </div>
          </Card>
        </div>
      )}
    </div>
  );
};
