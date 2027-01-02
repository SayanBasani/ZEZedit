import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Clock,
  FileText,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  ScrollText,
  Trash2,
  Video,
  X,
  XCircle,
} from 'lucide-react';
import { SystemLogsModal } from './SystemLogsModal';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { FilterBar } from '../../components/ui/FilterBar';
import { Tooltip } from '../../components/ui/Tooltip';
import { confirmDialog } from '../../components/system/FeedbackDialog';
import { useDebouncedValue } from '../../hooks/useDebouncedValue';
import {
  cancelJob,
  deleteJob,
  deleteJobHistory,
  fetchJobLogs,
  fetchJobs,
  fetchQueueStats,
  pauseJob,
  restartJob,
  resumeJob,
  retryJob,
} from '../../services/apiClient';
import { sharedPollingCoordinator, usePageVisibility } from '../../services/pollingCoordinator';
import { JobItem, ProjectItem } from '../../types/projects';
import { JobLogs, QueueStats } from '../../types/system';

export interface WorkingQueueViewProps {
  projects?: ProjectItem[];
  onOpenProject?: (projectId: string) => void;
  onOpenVideo?: (assetId: string) => void;
  filterMediaAssetId?: string;
}

type StatusFilter = 'all' | 'running' | 'paused' | 'queued' | 'completed' | 'failed' | 'cancelled';

type CategoryFilter =
  | 'all'
  | 'media'
  | 'analysis'
  | 'generation'
  | 'rendering'
  | 'storage';

function categorizeJobType(jobType: string): CategoryFilter {
  const jt = (jobType || '').toLowerCase();
  if (jt.includes('upload') || jt.includes('proxy') || jt.includes('thumbnail') || jt.includes('validate') || jt.includes('ingest')) {
    return 'media';
  }
  if (jt.includes('analysis') || jt.includes('whisper') || jt.includes('scene') || jt.includes('frame') || jt.includes('audio') || jt.includes('speech')) {
    return 'analysis';
  }
  if (jt.includes('highlight') || jt.includes('candidate') || jt.includes('short') || jt.includes('script')) {
    return 'generation';
  }
  if (jt.includes('export') || jt.includes('render') || jt.includes('reframe') || jt.includes('transcode') || jt.includes('video_transformation') || jt.includes('stylizer') || jt.includes('voice')) {
    return 'rendering';
  }
  if (jt.includes('social_publish')) {
    return 'media';
  }
  if (jt.includes('cleanup') || jt.includes('storage') || jt.includes('clear') || jt.includes('backup')) {
    return 'storage';
  }
  return 'all';
}

function formatDuration(startedAt?: string | null, completedAt?: string | null): string {
  if (!startedAt) return '—';
  const start = new Date(startedAt).getTime();
  const end = completedAt ? new Date(completedAt).getTime() : Date.now();
  const diffSec = Math.max(0, Math.round((end - start) / 1000));
  if (diffSec < 60) return `${diffSec}s`;
  const mins = Math.floor(diffSec / 60);
  const remSec = diffSec % 60;
  return `${mins}m ${remSec}s`;
}

function formatTimeOnly(isoString?: string | null): string {
  if (!isoString) return '—';
  try {
    return new Date(isoString).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  } catch {
    return isoString.slice(11, 19);
  }
}

function resolveJobVideoAssetId(job: JobItem | null | undefined): string | null {
  if (!job) return null;
  if (job.job_type !== 'social_publish' && job.media_asset_id) {
    return job.media_asset_id;
  }
  const cfg = (job.input_config || {}) as Record<string, unknown>;
  if (typeof cfg.media_asset_id === 'string' && cfg.media_asset_id.trim()) {
    return cfg.media_asset_id.trim();
  }
  if (Array.isArray(cfg.media_asset_ids) && typeof cfg.media_asset_ids[0] === 'string' && cfg.media_asset_ids[0].trim()) {
    return cfg.media_asset_ids[0].trim();
  }
  return null;
}

export const WorkingQueueView: React.FC<WorkingQueueViewProps> = ({
  projects: _projects = [],
  onOpenProject: _onOpenProject,
  onOpenVideo,
  filterMediaAssetId,
}) => {
  const [jobs, setJobs] = useState<JobItem[]>([]);
  const [stats, setStats] = useState<QueueStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [categoryFilter, setCategoryFilter] = useState<CategoryFilter>('all');
  const [selectedVideoId, setSelectedVideoId] = useState<string>(filterMediaAssetId || 'all');
  const [searchQuery, setSearchQuery] = useState('');
  const [autoRefresh, setAutoRefresh] = useState(true);

  // Selected process details
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [selectedJob, setSelectedJob] = useState<JobItem | null>(null);
  const [jobLogs, setJobLogs] = useState<JobLogs | null>(null);
  const [logsLoading, setLogsLoading] = useState(false);

  // Action status feedback
  const [actionMessage, setActionMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null);
  const [actionPendingId, setActionPendingId] = useState<string | null>(null);
  const [systemLogsOpen, setSystemLogsOpen] = useState(false);
  const [systemLogsJobId, setSystemLogsJobId] = useState<string>('');

  const loadData = useCallback(async () => {
    try {
      const [jobsRes, statsRes] = await Promise.all([
        fetchJobs({
          mediaAssetId: selectedVideoId !== 'all' ? selectedVideoId : undefined,
          status: statusFilter !== 'all' ? statusFilter : undefined,
          search: searchQuery.trim() || undefined,
        }),
        fetchQueueStats().catch(() => null),
      ]);
      setJobs(jobsRes.items || []);
      setStats(statsRes);
    } catch {
      // ignore network errors on poll
    } finally {
      setLoading(false);
    }
  }, [selectedVideoId, statusFilter, searchQuery]);

  const isPageVisible = usePageVisibility();
  const hasActiveQueueWork = jobs.some(
    (j) =>
      j.status === 'running' ||
      (j.status === 'queued' && j.job_type !== 'social_publish'),
  );

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    if (!autoRefresh || !isPageVisible || !hasActiveQueueWork) return;
    const unsub = sharedPollingCoordinator.subscribe(
      'working-queue-refresh',
      {
        intervalMs: 3000,
        maxBackoffMs: 30000,
        pauseWhenHidden: true,
        shouldPoll: () => autoRefresh && isPageVisible && hasActiveQueueWork,
        fetcher: async () => {
          await loadData();
          return true;
        },
        onData: () => {},
      },
      false,
    );
    return () => unsub();
  }, [loadData, autoRefresh, isPageVisible, hasActiveQueueWork]);

  // Keep selectedJob synced with updated list
  useEffect(() => {
    if (selectedJobId) {
      const found = jobs.find((j) => j.id === selectedJobId);
      if (found) setSelectedJob(found);
    }
  }, [jobs, selectedJobId]);

  const handleOpenDetails = async (job: JobItem) => {
    setSelectedJobId(job.id);
    setSelectedJob(job);
    setLogsLoading(true);
    setActionMessage(null);
    try {
      const logsData = await fetchJobLogs(job.id);
      setJobLogs(logsData);
    } catch (err) {
      setActionMessage({
        type: 'error',
        text: err instanceof Error ? err.message : 'Failed to load process logs',
      });
    } finally {
      setLogsLoading(false);
    }
  };

  const handleCancel = async (jobId: string) => {
    setActionPendingId(jobId);
    try {
      await cancelJob(jobId);
      setActionMessage({ type: 'success', text: `Process ${jobId} cancellation requested.` });
      await loadData();
      if (selectedJobId === jobId) {
        const logsData = await fetchJobLogs(jobId).catch(() => null);
        if (logsData) setJobLogs(logsData);
      }
    } catch (err) {
      setActionMessage({
        type: 'error',
        text: err instanceof Error ? err.message : 'Cancellation failed',
      });
    } finally {
      setActionPendingId(null);
    }
  };

  const handlePause = async (jobId: string) => {
    setActionPendingId(jobId);
    try {
      await pauseJob(jobId);
      setActionMessage({ type: 'success', text: `Process ${jobId} paused.` });
      await loadData();
      if (selectedJobId === jobId) {
        const logsData = await fetchJobLogs(jobId).catch(() => null);
        if (logsData) setJobLogs(logsData);
      }
    } catch (err) {
      setActionMessage({
        type: 'error',
        text: err instanceof Error ? err.message : 'Pause failed',
      });
    } finally {
      setActionPendingId(null);
    }
  };

  const handleResume = async (jobId: string) => {
    setActionPendingId(jobId);
    try {
      await resumeJob(jobId);
      setActionMessage({ type: 'success', text: `Process ${jobId} resumed.` });
      await loadData();
      if (selectedJobId === jobId) {
        const logsData = await fetchJobLogs(jobId).catch(() => null);
        if (logsData) setJobLogs(logsData);
      }
    } catch (err) {
      setActionMessage({
        type: 'error',
        text: err instanceof Error ? err.message : 'Resume failed',
      });
    } finally {
      setActionPendingId(null);
    }
  };

  const handleRestart = async (jobId: string) => {
    setActionPendingId(jobId);
    try {
      const res = await restartJob(jobId);
      setActionMessage({ type: 'success', text: `Restarted process -> ${res.id} (from 0%).` });
      await loadData();
      if (selectedJobId === jobId) {
        setSelectedJobId(res.id);
        void handleOpenDetails(res);
      }
    } catch (err) {
      setActionMessage({
        type: 'error',
        text: err instanceof Error ? err.message : 'Restart failed',
      });
    } finally {
      setActionPendingId(null);
    }
  };

  const handleRetry = async (jobId: string, newAttempt = true) => {
    setActionPendingId(jobId);
    try {
      const res = await retryJob(jobId, newAttempt);
      setActionMessage({
        type: 'success',
        text: newAttempt
          ? `Created new attempt process ${res.id} (linked to ${jobId}).`
          : `Restarted process ${jobId}.`,
      });
      await loadData();
      if (selectedJobId === jobId) {
        setSelectedJobId(res.id);
        void handleOpenDetails(res);
      }
    } catch (err) {
      setActionMessage({
        type: 'error',
        text: err instanceof Error ? err.message : 'Retry failed',
      });
    } finally {
      setActionPendingId(null);
    }
  };

  const handleDeleteRecord = async (jobId: string) => {
    const confirmed = await confirmDialog({
      title: 'Delete Process Record',
      message: `Delete record for process ${jobId}? Associated video media will NOT be deleted.`,
      confirmLabel: 'Delete',
      destructive: true,
    });
    if (!confirmed) {
      return;
    }
    setActionPendingId(jobId);
    try {
      await deleteJob(jobId);
      setActionMessage({ type: 'success', text: `Process record ${jobId} deleted.` });
      if (selectedJobId === jobId) {
        setSelectedJobId(null);
        setSelectedJob(null);
        setJobLogs(null);
      }
      await loadData();
    } catch (err) {
      setActionMessage({
        type: 'error',
        text: err instanceof Error ? err.message : 'Failed to delete process record',
      });
    } finally {
      setActionPendingId(null);
    }
  };

  const handleClearHistory = async () => {
    const confirmed = await confirmDialog({
      title: 'Clear Completed History',
      message: 'Delete all completed and cancelled process records? Active jobs will remain unaffected.',
      confirmLabel: 'Clear History',
      destructive: true,
    });
    if (!confirmed) {
      return;
    }
    setLoading(true);
    try {
      const res = await deleteJobHistory('completed');
      setActionMessage({
        type: 'success',
        text: `Cleared ${res.deleted_count} finished process records from history.`,
      });
      await loadData();
    } catch (err) {
      setActionMessage({
        type: 'error',
        text: err instanceof Error ? err.message : 'Failed to clear process history',
      });
    } finally {
      setLoading(false);
    }
  };

  // Video Options Map
  const videoOptions = useMemo(() => {
    const map = new Map<string, string>();
    for (const j of jobs) {
      if (j.media_asset_id) {
        map.set(j.media_asset_id, j.video_title || `Video ${j.media_asset_id.slice(0, 8)}...`);
      }
    }
    return Array.from(map.entries()).map(([id, title]) => ({ id, title }));
  }, [jobs]);

  // Debounced search query
  const debouncedSearchQuery = useDebouncedValue(searchQuery, 150);

  // Filtering
  const filteredJobs = useMemo(() => {
    return jobs.filter((job) => {
      // Category filter
      if (categoryFilter !== 'all') {
        const cat = categorizeJobType(job.job_type);
        if (cat !== categoryFilter) return false;
      }
      // Status filter
      if (statusFilter !== 'all') {
        if (statusFilter === 'running' && job.status !== 'running') return false;
        if (statusFilter === 'paused' && job.status !== 'paused') return false;
        if (statusFilter === 'queued' && !['queued', 'pending'].includes(job.status)) return false;
        if (statusFilter === 'completed' && job.status !== 'completed') return false;
        if (statusFilter === 'failed' && !['failed', 'interrupted'].includes(job.status)) return false;
        if (statusFilter === 'cancelled' && !['cancelled', 'cancelling'].includes(job.status)) return false;
      }
      // Video filter
      if (selectedVideoId !== 'all') {
        if (job.media_asset_id !== selectedVideoId) return false;
      }
      // Text search
      if (debouncedSearchQuery.trim()) {
        const q = debouncedSearchQuery.toLowerCase();
        const matchesId = job.id.toLowerCase().includes(q);
        const matchesType = job.job_type.toLowerCase().includes(q);
        const matchesStage = (job.current_stage || '').toLowerCase().includes(q);
        const matchesVideo = (job.video_title || '').toLowerCase().includes(q);
        const matchesAssetId = (job.media_asset_id || '').toLowerCase().includes(q);
        if (!matchesId && !matchesType && !matchesStage && !matchesVideo && !matchesAssetId) {
          return false;
        }
      }
      return true;
    });
  }, [jobs, categoryFilter, statusFilter, selectedVideoId, debouncedSearchQuery]);

  return (
    <div className="flex-1 flex flex-col h-full bg-canvas-subtle text-text-primary overflow-hidden select-none">
      {/* Top Header */}
      <div className="p-4 border-b border-border bg-surface flex flex-wrap items-center justify-between gap-3 shrink-0">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <Activity className="w-5 h-5 text-indigo-600 dark:text-indigo-400 shrink-0" />
            <h1 className="text-lg font-semibold tracking-tight text-text-primary">Processes</h1>
            <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-canvas-subtle border border-border text-text-secondary">
              Central Process Manager
            </span>
            <span className="sr-only">Working Queue &amp; Jobs</span>
          </div>
          <p className="text-xs text-text-secondary mt-0.5">
            Monitor real-time task execution, control lifecycle (cancel, retry, clean), and trace worker logs across all videos.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="ghost"
            onClick={() => setAutoRefresh(!autoRefresh)}
            className={`text-xs ${autoRefresh ? 'text-indigo-600 dark:text-indigo-400' : 'text-text-secondary'}`}
            title={autoRefresh ? 'Live updates active (polling every 3s)' : 'Live updates paused'}
          >
            <Clock className="w-3.5 h-3.5 mr-1" />
            <span>{autoRefresh ? 'Live' : 'Paused'}</span>
          </Button>

          <Button
            size="sm"
            variant="ghost"
            onClick={() => void loadData()}
            className="flex items-center gap-1.5 text-xs text-text-secondary hover:text-text-primary"
            disabled={loading}
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>Refresh</span>
          </Button>

          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              setSystemLogsJobId('');
              setSystemLogsOpen(true);
            }}
            className="flex items-center gap-1.5 text-xs"
            title="View, filter, and download all structured system logs"
          >
            <ScrollText className="w-3.5 h-3.5" />
            <span>View All Logs</span>
          </Button>

          <Button
            size="sm"
            variant="outline"
            onClick={handleClearHistory}
            className="flex items-center gap-1.5 text-xs hover:border-red-500/50"
            title="Remove completed and cancelled process records"
          >
            <Trash2 className="w-3.5 h-3.5" />
            <span>Clear Completed History</span>
          </Button>
        </div>
      </div>

      {/* Action Message Alert */}
      {actionMessage && (
        <div
          className={`px-4 py-2 text-xs flex items-center justify-between shrink-0 border-b ${
            actionMessage.type === 'error'
              ? 'bg-red-500/10 border-red-500/30 text-red-700 dark:text-red-400'
              : 'bg-emerald-500/10 border-emerald-500/30 text-emerald-700 dark:text-emerald-400'
          }`}
        >
          <div className="flex items-center gap-2">
            {actionMessage.type === 'error' ? (
              <AlertCircle className="w-4 h-4 shrink-0" />
            ) : (
              <CheckCircle2 className="w-4 h-4 shrink-0" />
            )}
            <span>{actionMessage.text}</span>
          </div>
          <button
            onClick={() => setActionMessage(null)}
            className="p-1 hover:opacity-75 transition-opacity"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex-1 overflow-y-auto p-4 sm:p-5 space-y-4">
        {/* Metric Summary Cards */}
        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3">
          <div
            onClick={() => setStatusFilter('all')}
            className={`p-3.5 rounded-xl bg-surface border cursor-pointer transition-colors ${
              statusFilter === 'all' ? 'border-indigo-500 ring-1 ring-indigo-500/20' : 'border-border hover:border-border-focus'
            }`}
          >
            <div className="text-[11px] font-medium text-text-secondary">Total Processes</div>
            <div className="text-2xl font-semibold font-mono tabular-nums mt-1 text-text-primary">
              {stats?.total_jobs ?? jobs.length}
            </div>
          </div>

          <div
            onClick={() => setStatusFilter('running')}
            className={`p-3.5 rounded-xl bg-surface border cursor-pointer transition-colors ${
              statusFilter === 'running' ? 'border-indigo-500 ring-1 ring-indigo-500/20' : 'border-border hover:border-border-focus'
            }`}
          >
            <div className="text-[11px] font-medium text-indigo-600 dark:text-indigo-400 flex items-center gap-1.5">
              <Activity className="w-3.5 h-3.5" />
              <span>Running</span>
            </div>
            <div className="text-2xl font-semibold font-mono tabular-nums mt-1 text-indigo-600 dark:text-indigo-400">
              {stats?.running ?? jobs.filter((j) => j.status === 'running').length}
            </div>
          </div>

          <div
            onClick={() => setStatusFilter('paused')}
            className={`p-3.5 rounded-xl bg-surface border cursor-pointer transition-colors ${
              statusFilter === 'paused' ? 'border-amber-500 ring-1 ring-amber-500/20' : 'border-border hover:border-border-focus'
            }`}
          >
            <div className="text-[11px] font-medium text-amber-700 dark:text-amber-400 flex items-center gap-1.5">
              <Pause className="w-3.5 h-3.5" />
              <span>Paused</span>
            </div>
            <div className="text-2xl font-semibold font-mono tabular-nums mt-1 text-amber-700 dark:text-amber-400">
              {stats?.paused ?? jobs.filter((j) => j.status === 'paused').length}
            </div>
          </div>

          <div
            onClick={() => setStatusFilter('queued')}
            className={`p-3.5 rounded-xl bg-surface border cursor-pointer transition-colors ${
              statusFilter === 'queued' ? 'border-amber-500 ring-1 ring-amber-500/20' : 'border-border hover:border-border-focus'
            }`}
          >
            <div className="text-[11px] font-medium text-amber-700 dark:text-amber-400 flex items-center gap-1.5">
              <Clock className="w-3.5 h-3.5" />
              <span>Queued</span>
            </div>
            <div className="text-2xl font-semibold font-mono tabular-nums mt-1 text-amber-700 dark:text-amber-400">
              {stats?.queued ?? jobs.filter((j) => ['queued', 'pending'].includes(j.status)).length}
            </div>
          </div>

          <div
            onClick={() => setStatusFilter('completed')}
            className={`p-3.5 rounded-xl bg-surface border cursor-pointer transition-colors ${
              statusFilter === 'completed' ? 'border-emerald-500 ring-1 ring-emerald-500/20' : 'border-border hover:border-border-focus'
            }`}
          >
            <div className="text-[11px] font-medium text-emerald-700 dark:text-emerald-400 flex items-center gap-1.5">
              <CheckCircle2 className="w-3.5 h-3.5" />
              <span>Completed</span>
            </div>
            <div className="text-2xl font-semibold font-mono tabular-nums mt-1 text-emerald-700 dark:text-emerald-400">
              {stats?.completed ?? jobs.filter((j) => j.status === 'completed').length}
            </div>
          </div>

          <div
            onClick={() => setStatusFilter('failed')}
            className={`p-3.5 rounded-xl bg-surface border cursor-pointer transition-colors ${
              statusFilter === 'failed' ? 'border-red-500 ring-1 ring-red-500/20' : 'border-border hover:border-border-focus'
            }`}
          >
            <div className="text-[11px] font-medium text-red-700 dark:text-red-400 flex items-center gap-1.5">
              <AlertCircle className="w-3.5 h-3.5" />
              <span>Failed</span>
            </div>
            <div className="text-2xl font-semibold font-mono tabular-nums mt-1 text-red-700 dark:text-red-400">
              {stats?.failed ?? jobs.filter((j) => ['failed', 'interrupted'].includes(j.status)).length}
            </div>
          </div>

          <div
            onClick={() => setStatusFilter('cancelled')}
            className={`p-3.5 rounded-xl bg-surface border cursor-pointer transition-colors ${
              statusFilter === 'cancelled' ? 'border-border-focus ring-1 ring-border-focus/30' : 'border-border hover:border-border-focus'
            }`}
          >
            <div className="text-[11px] font-medium text-text-secondary flex items-center gap-1.5">
              <XCircle className="w-3.5 h-3.5" />
              <span>Cancelled</span>
            </div>
            <div className="text-2xl font-semibold font-mono tabular-nums mt-1 text-text-secondary">
              {stats?.cancelled ?? jobs.filter((j) => ['cancelled', 'cancelling'].includes(j.status)).length}
            </div>
          </div>
        </div>

        {/* Visual Queue Bar Distribution & Task Types */}
        {jobs.length > 0 && (
          <div className="p-3.5 rounded-xl bg-surface border border-border space-y-2.5 shadow-xs">
            <div className="flex flex-wrap justify-between items-center gap-2 text-xs">
              <span className="font-medium text-text-secondary text-[11px]">
                Queue Status &amp; Task Type Distribution
              </span>
              <span className="text-text-muted text-[11px] font-mono tabular-nums">
                {jobs.filter((j) => j.status === 'running').length} active worker(s) / {jobs.length} total
              </span>
            </div>

            <div className="h-2 w-full bg-surface-hover rounded-full flex overflow-hidden">
              <div
                style={{ width: `${((stats?.running ?? 0) / Math.max(stats?.total_jobs ?? 1, 1)) * 100}%` }}
                className="bg-indigo-500 transition-[width] duration-300"
                title={`Running: ${stats?.running ?? 0}`}
              />
              <div
                style={{ width: `${((stats?.queued ?? 0) / Math.max(stats?.total_jobs ?? 1, 1)) * 100}%` }}
                className="bg-amber-500 transition-[width] duration-300"
                title={`Queued: ${stats?.queued ?? 0}`}
              />
              <div
                style={{ width: `${((stats?.completed ?? 0) / Math.max(stats?.total_jobs ?? 1, 1)) * 100}%` }}
                className="bg-emerald-500 transition-[width] duration-300"
                title={`Completed: ${stats?.completed ?? 0}`}
              />
              <div
                style={{ width: `${((stats?.failed ?? 0) / Math.max(stats?.total_jobs ?? 1, 1)) * 100}%` }}
                className="bg-red-500 transition-[width] duration-300"
                title={`Failed: ${stats?.failed ?? 0}`}
              />
              <div
                style={{ width: `${((stats?.cancelled ?? 0) / Math.max(stats?.total_jobs ?? 1, 1)) * 100}%` }}
                className="bg-text-muted/40 transition-[width] duration-300"
                title={`Cancelled: ${stats?.cancelled ?? 0}`}
              />
            </div>

            {stats?.by_type && Object.keys(stats.by_type).length > 0 && (
              <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-border text-[11px]">
                <span className="font-medium text-text-muted">Task types:</span>
                {Object.entries(stats.by_type).map(([jtype, count]) => (
                  <span
                    key={jtype}
                    className="px-2 py-0.5 rounded-md bg-canvas-subtle border border-border text-text-secondary font-mono tabular-nums flex items-center gap-1.5"
                  >
                    <span>{jtype.replace(/_/g, ' ')}</span>
                    <strong className="text-indigo-600 dark:text-indigo-400 font-semibold">{count}</strong>
                  </span>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Filters, Categories & Search Toolbar */}
        <div className="space-y-3 pt-1">
          {/* Category Tabs */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-1.5 flex-wrap">
              <span className="text-[10px] font-medium text-text-muted mr-1">
                Category:
              </span>
              {(
                [
                  { id: 'all', label: 'All' },
                  { id: 'media', label: 'Media' },
                  { id: 'analysis', label: 'Analysis' },
                  { id: 'generation', label: 'Generation' },
                  { id: 'rendering', label: 'Rendering' },
                  { id: 'storage', label: 'Storage' },
                ] as Array<{ id: CategoryFilter; label: string }>
              ).map((cat) => (
                <button
                  key={cat.id}
                  onClick={() => setCategoryFilter(cat.id)}
                  className={`px-2.5 py-1 rounded-md text-xs font-medium transition ${
                    categoryFilter === cat.id
                      ? 'bg-indigo-600 text-white shadow-sm'
                      : 'bg-surface border border-border text-text-secondary hover:text-text-primary hover:border-border-focus'
                  }`}
                >
                  {cat.label}
                </button>
              ))}
            </div>

            {/* Video Selector */}
            {videoOptions.length > 0 && (
              <div className="flex items-center gap-1.5">
                <Video className="w-3.5 h-3.5 text-text-muted" />
                <select
                  value={selectedVideoId}
                  onChange={(e) => setSelectedVideoId(e.target.value)}
                  className="bg-surface border border-border rounded-lg text-xs text-text-primary px-2.5 py-1 focus:outline-none focus:border-indigo-500 max-w-[220px] truncate"
                >
                  <option value="all">All Videos ({videoOptions.length})</option>
                  {videoOptions.map((opt) => (
                    <option key={opt.id} value={opt.id}>
                      {opt.title}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>

          {/* Status Tabs and Search Input */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-1.5 flex-wrap">
              <span className="text-[10px] font-medium text-text-muted mr-1">
                Status:
              </span>
              {(['all', 'running', 'paused', 'queued', 'completed', 'failed', 'cancelled'] as StatusFilter[]).map((st) => (
                <button
                  key={st}
                  onClick={() => setStatusFilter(st)}
                  className={`px-2.5 py-1 rounded-md text-xs font-medium capitalize transition ${
                    statusFilter === st
                      ? 'bg-surface-active text-text-primary border border-border-focus'
                      : 'bg-surface border border-border text-text-secondary hover:text-text-primary'
                  }`}
                >
                  {st}
                </button>
              ))}
            </div>

            <FilterBar
              data-testid="working-queue-filter-bar"
              searchValue={searchQuery}
              onSearchChange={setSearchQuery}
              searchPlaceholder="Search by ID, type, video, or stage..."
              filterGroups={[
                {
                  id: 'category',
                  label: 'Category',
                  value: categoryFilter,
                  options: [
                    { value: 'all', label: 'All' },
                    { value: 'media', label: 'Media' },
                    { value: 'analysis', label: 'Analysis' },
                    { value: 'generation', label: 'Generation' },
                    { value: 'rendering', label: 'Rendering' },
                    { value: 'storage', label: 'Storage' },
                  ],
                  onChange: (val) => setCategoryFilter(val as CategoryFilter),
                },
                {
                  id: 'status',
                  label: 'Status',
                  value: statusFilter,
                  options: [
                    { value: 'all', label: 'All' },
                    { value: 'running', label: 'Running' },
                    { value: 'paused', label: 'Paused' },
                    { value: 'queued', label: 'Queued' },
                    { value: 'completed', label: 'Completed' },
                    { value: 'failed', label: 'Failed' },
                    { value: 'cancelled', label: 'Cancelled' },
                  ],
                  onChange: (val) => setStatusFilter(val as StatusFilter),
                },
                ...(videoOptions.length > 0
                  ? [
                      {
                        id: 'video',
                        label: 'Video',
                        value: selectedVideoId,
                        options: [
                          { value: 'all', label: `All Videos (${videoOptions.length})` },
                          ...videoOptions.map((opt) => ({ value: opt.id, label: opt.title })),
                        ],
                        onChange: (val: string) => setSelectedVideoId(val),
                      },
                    ]
                  : []),
              ]}
              onResetAll={() => {
                setSearchQuery('');
                setCategoryFilter('all');
                setStatusFilter('all');
                setSelectedVideoId('all');
              }}
              resultCount={`${filteredJobs.length} / ${jobs.length}`}
            />
          </div>
        </div>

        {/* Processes Table */}
        <div className="rounded-xl border border-border bg-surface overflow-hidden shadow-sm">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="border-b border-border bg-surface-hover text-text-secondary uppercase text-[10px] font-semibold tracking-wider">
                  <th className="py-2 px-2">Process ID</th>
                  <th className="py-2 px-2">Type</th>
                  <th className="py-2 px-2">Video / Scope</th>
                  <th className="py-2 px-2">Status</th>
                  <th className="py-2 px-2">Progress</th>
                  <th className="py-2 px-2">Stage</th>
                  <th className="py-2 px-2">Duration</th>
                  <th className="py-2 px-2 hidden xl:table-cell">Created</th>
                  <th className="py-2 px-2 text-right sticky right-0 bg-surface-hover border-l border-border/50 z-10">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {filteredJobs.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="py-12 text-center text-text-muted">
                      <div className="flex flex-col items-center justify-center gap-2">
                        <Activity className="w-6 h-6 text-text-muted/60" />
                        <span>No processes found matching the selected filters.</span>
                      </div>
                    </td>
                  </tr>
                ) : (
                  filteredJobs.map((job) => {
                    const isRunning = job.status === 'running';
                    const isPaused = job.status === 'paused';
                    const isFailed = ['failed', 'interrupted'].includes(job.status);
                    const isCancelled = ['cancelled', 'cancelling'].includes(job.status);
                    const isCompleted = job.status === 'completed';
                    const isQueued = ['queued', 'pending'].includes(job.status);
                    const durationText = formatDuration(job.started_at, job.completed_at);

                    return (
                      <tr
                        key={job.id}
                        onClick={() => void handleOpenDetails(job)}
                        className={`hover:bg-surface-hover transition cursor-pointer group ${
                          selectedJobId === job.id ? 'bg-surface-hover' : ''
                        }`}
                      >
                        {/* Process ID & Lineage */}
                        <td className="py-2 px-2 font-mono font-medium text-text-primary">
                          <div className="flex items-center gap-1">
                            <span className="truncate max-w-[96px]" title={job.id}>
                              {job.id}
                            </span>
                            {job.retry_count > 0 && (
                              <span
                                className="px-1.5 py-0.2 rounded bg-amber-500/10 border border-amber-500/30 text-[10px] text-amber-400 font-sans"
                                title={`Retry attempt #${job.retry_count}`}
                              >
                                R{job.retry_count}
                              </span>
                            )}
                            {job.parent_job_id && (
                              <span
                                className="px-1.5 py-0.2 rounded bg-indigo-500/10 border border-indigo-500/30 text-[10px] text-indigo-400 font-sans truncate max-w-[60px]"
                                title={`Parent process: ${job.parent_job_id}`}
                              >
                                child
                              </span>
                            )}
                          </div>
                        </td>

                        {/* Process Type */}
                        <td className="py-2 px-2 font-medium text-text-primary whitespace-nowrap">
                          <span className="capitalize">
                            {job.job_type.replace(/_/g, ' ')}
                          </span>
                        </td>

                        {/* Video / Scope */}
                        <td className="py-2 px-2 text-text-secondary truncate max-w-[140px]">
                          {(() => {
                            const vidId = resolveJobVideoAssetId(job);
                            if (vidId && onOpenVideo) {
                              return (
                                <button
                                  type="button"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    onOpenVideo(vidId);
                                  }}
                                  className="text-text-primary hover:text-brand hover:underline truncate max-w-full text-left"
                                  title={`Open video ${job.video_title || vidId}`}
                                >
                                  {job.video_title || `${vidId.slice(0, 8)}...`}
                                </button>
                              );
                            }
                            if (job.video_title) {
                              return (
                                <span className="text-text-primary" title={job.video_title}>
                                  {job.video_title}
                                </span>
                              );
                            }
                            if (job.media_asset_id) {
                              return (
                                <span className="font-mono text-[11px] text-text-muted">
                                  {job.media_asset_id.slice(0, 8)}...
                                </span>
                              );
                            }
                            return <span className="text-text-muted">System</span>;
                          })()}
                        </td>

                        {/* Status */}
                        <td className="py-2 px-2 whitespace-nowrap">
                          <Badge
                            variant={
                              isRunning
                                ? 'purple'
                                : isCompleted
                                ? 'success'
                                : isFailed
                                ? 'danger'
                                : isCancelled
                                ? 'default'
                                : 'warning'
                            }
                          >
                            {job.status.toUpperCase()}
                          </Badge>
                        </td>

                        {/* Progress */}
                        <td className="py-2 px-2 w-24">
                          {(() => {
                            const displayPct = isCompleted ? 100 : Math.min(100, Math.max(0, job.progress_pct || 0));
                            return (
                              <div className="space-y-1">
                                <div className="flex justify-between text-[10px] text-text-secondary font-mono">
                                  <span>{Math.round(displayPct)}%</span>
                                  {job.estimated_remaining_seconds && !isCompleted ? (
                                    <span>~{Math.round(job.estimated_remaining_seconds)}s</span>
                                  ) : null}
                                </div>
                                <div className="h-1.5 w-full bg-surface-hover rounded-full overflow-hidden">
                                  <div
                                    className={`h-full transition-all duration-300 ${
                                      isRunning
                                        ? 'bg-indigo-500'
                                        : isPaused
                                        ? 'bg-amber-500'
                                        : isCompleted
                                        ? 'bg-emerald-500'
                                        : isFailed
                                        ? 'bg-red-500'
                                        : 'bg-text-muted/40'
                                    }`}
                                    style={{ width: `${displayPct}%` }}
                                  />
                                </div>
                              </div>
                            );
                          })()}
                        </td>

                        {/* Current Stage */}
                        <td className="py-2 px-2 font-mono text-text-secondary text-[11px] truncate max-w-[110px]" title={job.current_stage || undefined}>
                          {job.current_stage || '—'}
                        </td>

                        {/* Duration */}
                        <td className="py-2 px-2 font-mono text-text-secondary text-[11px] whitespace-nowrap">
                          {durationText}
                        </td>

                        {/* Created At */}
                        <td className="py-2 px-2 font-mono text-text-muted text-[11px] whitespace-nowrap hidden xl:table-cell">
                          {formatTimeOnly(job.created_at)}
                        </td>

                        {/* Actions */}
                        <td className="py-2 px-2 text-right sticky right-0 bg-surface group-hover:bg-surface-hover border-l border-border/50 z-10 whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                          <div className="flex items-center justify-end gap-1">
                            {/* 1-Click Open Video Button (ZE-29.8) */}
                            {(() => {
                              const vidId = resolveJobVideoAssetId(job);
                              if (!vidId || !onOpenVideo) return null;
                              return (
                                <Tooltip content="Open Video (works while rendering)">
                                  <Button
                                    size="sm"
                                    variant="ghost"
                                    onClick={() => onOpenVideo(vidId)}
                                    aria-label="Open Video"
                                    title="Open Video"
                                    className="p-1.5 h-auto text-xs text-brand hover:text-text-primary"
                                  >
                                    <Video className="w-3.5 h-3.5" />
                                  </Button>
                                </Tooltip>
                              );
                            })()}

                            {/* Inspect Logs Button */}
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => void handleOpenDetails(job)}
                              title="Inspect Details & Logs"
                              className="p-1.5 h-auto text-xs text-text-secondary hover:text-text-primary"
                            >
                              <FileText className="w-3.5 h-3.5" />
                            </Button>

                            {/* Pause Process Button */}
                            {(isRunning || isQueued) && (
                              <Tooltip content="Pause Process (Suspends child FFmpeg / pauses pipeline)">
                                <Button
                                  size="sm"
                                  variant="secondary"
                                  onClick={() => void handlePause(job.id)}
                                  disabled={actionPendingId === job.id}
                                  aria-label="Pause Process"
                                  className="p-1.5 h-auto text-xs text-amber-600 dark:text-amber-400 hover:text-amber-500"
                                >
                                  <Pause className="w-3.5 h-3.5" />
                                </Button>
                              </Tooltip>
                            )}

                            {/* Play / Resume Process Button */}
                            {isPaused && (
                              <Tooltip content="Resume Process (Continues from saved checkpoint)">
                                <Button
                                  size="sm"
                                  variant="secondary"
                                  onClick={() => void handleResume(job.id)}
                                  disabled={actionPendingId === job.id}
                                  aria-label="Resume Process"
                                  className="p-1.5 h-auto text-xs text-emerald-600 dark:text-emerald-400 hover:text-emerald-500"
                                >
                                  <Play className="w-3.5 h-3.5" />
                                </Button>
                              </Tooltip>
                            )}

                            {/* Restart Fresh Attempt Button */}
                            {(isRunning || isQueued || isPaused || isCompleted) && (
                              <Tooltip content="Restart Fresh (Stops active attempt and restarts from 0%)">
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  onClick={() => void handleRestart(job.id)}
                                  disabled={actionPendingId === job.id}
                                  aria-label="Restart Process"
                                  className="p-1.5 h-auto text-xs text-text-secondary hover:text-text-primary"
                                >
                                  <RotateCcw className="w-3.5 h-3.5" />
                                </Button>
                              </Tooltip>
                            )}

                            {/* Cancel Process Button */}
                            {(isRunning || isQueued || isPaused) && (
                              <Tooltip content="Cancel Process (Terminates worker subprocess tree)">
                                <Button
                                  size="sm"
                                  variant="danger"
                                  onClick={() => void handleCancel(job.id)}
                                  disabled={actionPendingId === job.id}
                                  title="Stop / Cancel Process (Terminates worker subprocess tree)"
                                  aria-label="Cancel Process"
                                  className="p-1.5 h-auto text-xs"
                                >
                                  <X className="w-3.5 h-3.5" />
                                </Button>
                              </Tooltip>
                            )}

                            {/* Retry Process Button */}
                            {(isFailed || isCancelled) && (
                              <Button
                                size="sm"
                                variant="secondary"
                                onClick={() => void handleRetry(job.id, true)}
                                disabled={actionPendingId === job.id}
                                title="Retry Process (Creates new attempt linked to this run)"
                                className="p-1.5 h-auto text-xs text-text-secondary hover:text-text-primary"
                              >
                                <RotateCcw className="w-3.5 h-3.5" />
                              </Button>
                            )}

                            {/* Delete Record Button */}
                            {(isCompleted || isFailed || isCancelled) && (
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => void handleDeleteRecord(job.id)}
                                disabled={actionPendingId === job.id}
                                title="Delete Process Record (Does not delete source video or media)"
                                className="p-1.5 h-auto text-xs text-text-muted hover:text-red-400"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* Process Details & Logs Drawer */}
      {selectedJobId && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70 backdrop-blur-sm animate-in fade-in duration-150">
          <div className="w-full max-w-3xl bg-surface border border-border rounded-2xl shadow-2xl overflow-hidden flex flex-col max-h-[85vh]">
            {/* Drawer Header */}
            <div className="p-4 border-b border-border flex items-center justify-between gap-3 bg-surface-hover relative z-10 shrink-0">
              <div className="min-w-0">
                <h3 className="text-sm font-semibold text-text-primary flex items-center gap-2">
                  <Activity className="w-4 h-4 text-indigo-400 shrink-0" />
                  <span className="truncate">Process Details & Execution Trace</span>
                </h3>
                <div className="flex items-center gap-2 mt-0.5 font-mono text-xs text-text-secondary truncate">
                  <span>ID: {selectedJobId}</span>
                  {selectedJob?.parent_job_id && (
                    <span className="text-indigo-400">
                      (retry of {selectedJob.parent_job_id})
                    </span>
                  )}
                </div>
              </div>
              <div className="flex items-center gap-1.5 relative z-10 shrink-0">
                {(() => {
                  const vidId = resolveJobVideoAssetId(selectedJob);
                  if (!vidId || !onOpenVideo) return null;
                  return (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => onOpenVideo(vidId)}
                      className="h-7 px-2 text-xs flex items-center gap-1"
                    >
                      <Video className="w-3.5 h-3.5" />
                      <span>Open Video</span>
                    </Button>
                  );
                })()}
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setSystemLogsJobId(selectedJobId);
                    setSystemLogsOpen(true);
                  }}
                  className="h-7 px-2 text-xs flex items-center gap-1"
                  title="Filter all structured system logs by this job ID"
                >
                  <ScrollText className="w-3.5 h-3.5" />
                  <span>All Logs</span>
                </Button>
                <button
                  onClick={() => setSelectedJobId(null)}
                  className="p-1.5 text-text-secondary hover:text-text-primary rounded-lg transition"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>

            {/* Drawer Body */}
            <div className="p-4 overflow-y-auto flex-1 space-y-4 text-xs font-mono">
              {logsLoading ? (
                <div className="py-12 text-center text-text-secondary flex items-center justify-center gap-2">
                  <RefreshCw className="w-4 h-4 animate-spin text-indigo-400" />
                  <span>Loading process execution logs...</span>
                </div>
              ) : (
                <>
                  {/* Metadata Grid */}
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 p-3.5 bg-surface-hover rounded-xl border border-border">
                    <div>
                      <span className="text-text-muted block text-[10px] uppercase font-sans font-semibold">
                        Task Type
                      </span>
                      <span className="text-text-primary font-medium capitalize mt-0.5 block truncate">
                        {(selectedJob?.job_type || jobLogs?.job_type || '—').replace(/_/g, ' ')}
                      </span>
                    </div>

                    <div>
                      <span className="text-text-muted block text-[10px] uppercase font-sans font-semibold">
                        Status
                      </span>
                      <div className="mt-0.5">
                        <Badge
                          variant={
                            (selectedJob?.status || jobLogs?.status) === 'running'
                              ? 'purple'
                              : (selectedJob?.status || jobLogs?.status) === 'completed'
                              ? 'success'
                              : ['failed', 'interrupted'].includes(selectedJob?.status || jobLogs?.status || '')
                              ? 'danger'
                              : 'default'
                          }
                        >
                          {(selectedJob?.status || jobLogs?.status || 'UNKNOWN').toUpperCase()}
                        </Badge>
                      </div>
                    </div>

                    <div>
                      <span className="text-text-muted block text-[10px] uppercase font-sans font-semibold">
                        Progress
                      </span>
                      <span className="text-text-primary font-medium mt-0.5 block">
                        {(selectedJob?.status || jobLogs?.status) === 'completed'
                          ? '100%'
                          : `${Math.round(selectedJob?.progress_pct ?? jobLogs?.progress_percent ?? 0)}%`}
                      </span>
                    </div>

                    <div>
                      <span className="text-text-muted block text-[10px] uppercase font-sans font-semibold">
                        Stage
                      </span>
                      <span className="text-text-primary font-medium mt-0.5 block truncate">
                        {selectedJob?.current_stage || jobLogs?.current_stage || '—'}
                      </span>
                    </div>
                  </div>

                  {/* Video & Timestamps Card */}
                  <div className="p-3 bg-canvas-subtle rounded-xl border border-border space-y-2 text-[11px]">
                    {selectedJob?.video_title && (
                      <div className="flex items-center justify-between pb-1.5 border-b border-border">
                        <span className="text-text-muted font-sans font-medium">Video Title:</span>
                        <span className="text-text-primary font-sans font-medium">{selectedJob.video_title}</span>
                      </div>
                    )}
                    {selectedJob?.media_asset_id && (
                      <div className="flex items-center justify-between pb-1.5 border-b border-border">
                        <span className="text-text-muted font-sans font-medium">Media Asset ID:</span>
                        <span className="text-text-secondary font-mono">{selectedJob.media_asset_id}</span>
                      </div>
                    )}
                    <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 pt-1 font-mono text-[10px] text-text-secondary">
                      <div>
                        <span className="text-text-muted block">Created:</span>
                        <span>{selectedJob?.created_at || '—'}</span>
                      </div>
                      <div>
                        <span className="text-text-muted block">Started:</span>
                        <span>{selectedJob?.started_at || '—'}</span>
                      </div>
                      <div>
                        <span className="text-text-muted block">Completed:</span>
                        <span>{selectedJob?.completed_at || '—'}</span>
                      </div>
                    </div>
                  </div>

                  {/* Error Details if any */}
                  {(selectedJob?.error_message || jobLogs?.error_message) && (
                    <div className="p-3 bg-red-500/10 border border-red-500/30 rounded-xl text-red-400 text-xs font-sans">
                      <span className="font-bold block text-[10px] text-red-300">
                        Error Information:
                      </span>
                      <p className="mt-1 font-mono text-[11px] leading-relaxed">
                        {selectedJob?.error_message || jobLogs?.error_message}
                      </p>
                    </div>
                  )}

                  {/* Result Metadata / Outputs if any */}
                  {selectedJob?.result_metadata && Object.keys(selectedJob.result_metadata).length > 0 && (
                    <div className="space-y-1">
                      <span className="text-text-muted block text-[10px] uppercase font-sans font-semibold">
                        Result Outputs & Metadata:
                      </span>
                      <pre className="p-3 bg-canvas-subtle border border-border rounded-xl text-[11px] text-text-secondary overflow-x-auto">
                        {JSON.stringify(selectedJob.result_metadata, null, 2)}
                      </pre>
                    </div>
                  )}

                  {/* Log Trace Viewer */}
                  <div className="space-y-1">
                    <div className="flex items-center justify-between text-[10px] font-sans text-text-muted">
                      <span className="uppercase font-semibold">Execution Log Trace:</span>
                      <span>{jobLogs?.logs?.length || 0} entries</span>
                    </div>
                    <div className="p-3 bg-canvas-subtle border border-border rounded-xl space-y-1 max-h-56 overflow-y-auto text-[11px]">
                      {jobLogs?.logs && jobLogs.logs.length > 0 ? (
                        jobLogs.logs.map((logLine, idx) => (
                          <div key={idx} className="text-text-secondary leading-relaxed font-mono">
                            {logLine}
                          </div>
                        ))
                      ) : (
                        <div className="py-4 text-center text-text-muted">No log lines recorded.</div>
                      )}
                    </div>
                  </div>
                </>
              )}
            </div>

            {/* Drawer Footer Controls */}
            <div className="p-3 border-t border-border flex items-center justify-between bg-surface-hover">
              <div className="flex items-center gap-2">
                {selectedJob && (selectedJob.status === 'running' || selectedJob.status === 'queued') && (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => void handlePause(selectedJob.id)}
                    disabled={actionPendingId === selectedJob.id}
                    leftIcon={<Pause className="w-3.5 h-3.5" />}
                  >
                    Pause
                  </Button>
                )}

                {selectedJob && selectedJob.status === 'paused' && (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => void handleResume(selectedJob.id)}
                    disabled={actionPendingId === selectedJob.id}
                    leftIcon={<Play className="w-3.5 h-3.5" />}
                  >
                    Resume
                  </Button>
                )}

                {selectedJob && (selectedJob.status === 'running' || selectedJob.status === 'queued' || selectedJob.status === 'paused') && (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => void handleRestart(selectedJob.id)}
                    disabled={actionPendingId === selectedJob.id}
                    leftIcon={<RotateCcw className="w-3.5 h-3.5" />}
                  >
                    Restart
                  </Button>
                )}

                {selectedJob && (selectedJob.status === 'running' || selectedJob.status === 'queued' || selectedJob.status === 'paused') && (
                  <Button
                    size="sm"
                    variant="danger"
                    onClick={() => void handleCancel(selectedJob.id)}
                    disabled={actionPendingId === selectedJob.id}
                    leftIcon={<X className="w-3.5 h-3.5" />}
                  >
                    Cancel Process
                  </Button>
                )}

                {selectedJob && (['failed', 'interrupted', 'cancelled'].includes(selectedJob.status)) && (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => void handleRetry(selectedJob.id, true)}
                    disabled={actionPendingId === selectedJob.id}
                    leftIcon={<RotateCcw className="w-3.5 h-3.5" />}
                  >
                    Retry Attempt
                  </Button>
                )}

                {selectedJob && (['completed', 'failed', 'cancelled'].includes(selectedJob.status)) && (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => void handleDeleteRecord(selectedJob.id)}
                    disabled={actionPendingId === selectedJob.id}
                    className="text-text-muted hover:text-red-400"
                    leftIcon={<Trash2 className="w-3.5 h-3.5" />}
                  >
                    Delete Record
                  </Button>
                )}
              </div>

              <Button size="sm" variant="secondary" onClick={() => setSelectedJobId(null)}>
                Close
              </Button>
            </div>
          </div>
        </div>
      )}

      <SystemLogsModal
        open={systemLogsOpen}
        onClose={() => setSystemLogsOpen(false)}
        initialJobId={systemLogsJobId}
      />
    </div>
  );
};

// Parity alias export
export const ProcessesManagerView = WorkingQueueView;
