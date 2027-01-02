import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Eye,
  ExternalLink,
  Facebook,
  HelpCircle,
  History,
  Instagram,
  Loader2,
  Radio,
  RefreshCw,
  RotateCcw,
  Server,
  Upload,
  XCircle,
  Youtube,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { FilterBar } from '../../components/ui/FilterBar';
import { Tooltip } from '../../components/ui/Tooltip';
import { sharedPollingCoordinator } from '../../services/pollingCoordinator';
import {
  cancelPublishJob,
  fetchPublishRequestStatus,
  fetchPublishingHistory,
  reconcilePublishJob,
  retryPublishJob,
  syncPublishJob,
  syncPublishRequest,
} from '../../services/apiClient';
import {
  PublishJobResponse,
  PublishRequestResponse,
  PublishingHistoryItemResponse,
} from '../../types/social';
import { PublicationDetailModal } from './PublicationDetailModal';

export interface PublishingDashboardProps {
  request?: PublishRequestResponse | null;
  onRequestUpdated?: (updated: PublishRequestResponse) => void;
  onOpenManualFallback?: (platform: string) => void;
}

const ACTIVE_JOB_STATUSES = new Set([
  'queued',
  'validating',
  'uploading',
  'processing',
  'publishing',
]);

const PAGE_SIZE = 10;

const formatPlatformName = (platform: string) => {
  if (platform === 'youtube') return 'YouTube';
  if (platform === 'instagram') return 'Instagram';
  if (platform === 'facebook') return 'Facebook';
  return platform.charAt(0).toUpperCase() + platform.slice(1);
};

export const PublishingDashboard: React.FC<PublishingDashboardProps> = ({
  request,
  onRequestUpdated,
  onOpenManualFallback,
}) => {
  const [activeTab, setActiveTab] = useState<'active' | 'history'>(request ? 'active' : 'history');
  const [busyJobId, setBusyJobId] = useState<string | null>(null);
  const [isSyncingAll, setIsSyncingAll] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);

  // History state
  const [historyItems, setHistoryItems] = useState<PublishingHistoryItemResponse[]>([]);
  const [totalCount, setTotalCount] = useState<number>(0);
  const [loadingHistory, setLoadingHistory] = useState<boolean>(false);
  const [platformFilter, setPlatformFilter] = useState<string>('all');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [debouncedSearch, setDebouncedSearch] = useState<string>('');
  const [page, setPage] = useState<number>(0);
  const [inspectingPublicationId, setInspectingPublicationId] = useState<string | null>(null);

  // Debounce search input
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(searchQuery);
      setPage(0);
    }, 300);
    return () => clearTimeout(timer);
  }, [searchQuery]);

  // Load history data
  const loadHistoryData = useCallback(async () => {
    setLoadingHistory(true);
    try {
      const res = await fetchPublishingHistory({
        platform: platformFilter === 'all' ? undefined : platformFilter,
        status: statusFilter === 'all' ? undefined : statusFilter,
        search: debouncedSearch.trim() ? debouncedSearch.trim() : undefined,
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
      });
      setHistoryItems(res.items);
      setTotalCount(res.total_count);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to load publishing history.');
    } finally {
      setLoadingHistory(false);
    }
  }, [platformFilter, statusFilter, debouncedSearch, page]);

  useEffect(() => {
    if (activeTab === 'history') {
      void loadHistoryData();
    }
  }, [activeTab, loadHistoryData]);

  // Active Request Polling via sharedPollingCoordinator
  const hasActiveJobs = Boolean(request?.jobs?.some((j) => ACTIVE_JOB_STATUSES.has(j.status)));

  useEffect(() => {
    if (!hasActiveJobs || !request?.id || !onRequestUpdated) return;
    const reqId = request.id;
    const unsub = sharedPollingCoordinator.subscribe(
      `publish-request:${reqId}`,
      {
        intervalMs: 2500,
        maxBackoffMs: 30000,
        pauseWhenHidden: true,
        shouldPoll: () => hasActiveJobs,
        fetcher: () => fetchPublishRequestStatus(reqId),
        onData: (updated) => onRequestUpdated(updated),
      },
      false,
    );
    return () => unsub();
  }, [hasActiveJobs, request?.id, onRequestUpdated]);

  const refreshActiveRequest = async () => {
    if (!request?.id || !onRequestUpdated) return;
    try {
      const updated = await fetchPublishRequestStatus(request.id);
      onRequestUpdated(updated);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to refresh status.');
    }
  };

  const handleSyncAll = async () => {
    if (!request?.id || !onRequestUpdated) return;
    setIsSyncingAll(true);
    setActionError(null);
    setActionSuccess(null);
    try {
      const res = await syncPublishRequest(request.id);
      onRequestUpdated(res.request);
      setActionSuccess(res.message);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Remote status sync failed.');
    } finally {
      setIsSyncingAll(false);
    }
  };

  const handleSyncJob = async (jobId: string) => {
    setBusyJobId(jobId);
    setActionError(null);
    setActionSuccess(null);
    try {
      const res = await syncPublishJob(jobId);
      setActionSuccess(res.message);
      if (activeTab === 'active') {
        await refreshActiveRequest();
      } else {
        await loadHistoryData();
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Sync failed for this job.');
    } finally {
      setBusyJobId(null);
    }
  };

  const handleRetry = async (jobId: string) => {
    setBusyJobId(jobId);
    setActionError(null);
    try {
      await retryPublishJob(jobId);
      setActionSuccess('Publication successfully submitted for retry.');
      if (activeTab === 'active') {
        await refreshActiveRequest();
      } else {
        await loadHistoryData();
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Retry failed.');
    } finally {
      setBusyJobId(null);
    }
  };

  const handleReconcile = async (jobId: string) => {
    setBusyJobId(jobId);
    setActionError(null);
    try {
      await reconcilePublishJob(jobId);
      if (activeTab === 'active') {
        await refreshActiveRequest();
      } else {
        await loadHistoryData();
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Reconciliation failed.');
    } finally {
      setBusyJobId(null);
    }
  };

  const handleCancel = async (jobId: string) => {
    setBusyJobId(jobId);
    setActionError(null);
    try {
      await cancelPublishJob(jobId);
      if (activeTab === 'active') {
        await refreshActiveRequest();
      } else {
        await loadHistoryData();
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Cancellation failed.');
    } finally {
      setBusyJobId(null);
    }
  };

  const statusBadgeVariant = (status: string) => {
    if (status === 'published' || status === 'processed') return 'success';
    if (status === 'failed' || status === 'rejected' || status === 'processing_failed' || status === 'deleted')
      return 'danger';
    if (status === 'cancelled' || status === 'not_submitted' || status === 'not_applicable')
      return 'default';
    if (status === 'outcome_unknown' || status === 'requires_user_action' || status === 'unknown')
      return 'warning';
    return 'info';
  };

  const visibilityBadgeVariant = (vis: string) => {
    if (vis === 'public') return 'success';
    if (vis === 'unlisted') return 'info';
    if (vis === 'private' || vis === 'restricted') return 'warning';
    return 'default';
  };

  const renderIcon = (platform: string) => {
    if (platform === 'youtube') return <Youtube className="w-4 h-4 text-red-600 dark:text-red-400" />;
    if (platform === 'instagram') return <Instagram className="w-4 h-4 text-pink-600 dark:text-pink-400" />;
    return <Facebook className="w-4 h-4 text-blue-600 dark:text-blue-400" />;
  };

  const totalPages = Math.ceil(totalCount / PAGE_SIZE);

  return (
    <div
      data-testid="publishing-dashboard"
      className="p-4 sm:p-5 rounded-xl bg-surface border border-border space-y-4 shadow-xs"
    >
      {/* Navigation & Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-3">
        <div className="flex items-center gap-2">
          {request && (
            <div className="flex rounded-lg bg-canvas-subtle p-0.5 border border-border">
              <button
                type="button"
                onClick={() => setActiveTab('active')}
                className={`px-3 py-1 rounded-md text-xs font-medium transition-colors ${
                  activeTab === 'active'
                    ? 'bg-indigo-600 text-white'
                    : 'text-text-secondary hover:text-text-primary'
                }`}
              >
                Active Request
              </button>
              <button
                type="button"
                onClick={() => setActiveTab('history')}
                className={`px-3 py-1 rounded-md text-xs font-medium transition-colors ${
                  activeTab === 'history'
                    ? 'bg-indigo-600 text-white'
                    : 'text-text-secondary hover:text-text-primary'
                }`}
              >
                All Publishing History
              </button>
            </div>
          )}

          {!request && (
            <div>
              <h3 className="text-sm font-semibold text-text-primary flex items-center gap-2">
                <History className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
                Publishing History &amp; Publication Management
                <Tooltip content="Audit publishing records, verify remote statuses, inspect failures, and safely retry jobs." side="bottom">
                  <span className="inline-flex items-center justify-center w-4 h-4 rounded-full border border-border text-[10px] font-normal text-text-muted cursor-help">?</span>
                </Tooltip>
              </h3>
            </div>
          )}
        </div>

        <div className="flex items-center gap-2">
          {activeTab === 'active' && request && (
            <>
              <Button
                variant="outline"
                size="sm"
                onClick={() => void refreshActiveRequest()}
                className="text-[11px]"
                leftIcon={<RefreshCw className={`w-3 h-3 ${hasActiveJobs ? 'animate-spin' : ''}`} />}
              >
                Refresh
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={isSyncingAll}
                onClick={() => void handleSyncAll()}
                className="text-[11px]"
                leftIcon={isSyncingAll ? <Loader2 className="w-3 h-3 animate-spin" /> : <Radio className="w-3 h-3" />}
              >
                Sync Remote Platforms
              </Button>
            </>
          )}

          {activeTab === 'history' && (
            <Button
              variant="outline"
              size="sm"
              disabled={loadingHistory}
              onClick={() => void loadHistoryData()}
              className="text-[11px]"
              leftIcon={<RefreshCw className={`w-3 h-3 ${loadingHistory ? 'animate-spin' : ''}`} />}
            >
              Refresh History
            </Button>
          )}
        </div>
      </div>

      {actionSuccess && (
        <div className="p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-700 dark:text-emerald-200 text-xs flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
          <span>{actionSuccess}</span>
        </div>
      )}

      {actionError && (
        <div className="p-2.5 rounded-lg bg-red-500/10 border border-red-500/30 text-red-700 dark:text-red-200 text-xs flex items-center gap-2">
          <AlertCircle className="w-4 h-4 text-red-600 dark:text-red-400 shrink-0" />
          <span>{actionError}</span>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODE 1: ACTIVE REQUEST VIEW                                               */}
      {/* ========================================================================= */}
      {activeTab === 'active' && request && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h4 className="text-xs font-semibold text-text-primary flex items-center gap-2">
                Multi-Destination Publishing Progress
                <Badge variant={statusBadgeVariant(request.overall_status)} className="text-[10px] font-mono">
                  {request.overall_status}
                </Badge>
              </h4>
              <p className="text-[11px] text-text-secondary">
                Request {request.id} • Confirmed {new Date(request.confirmed_at).toLocaleString()}
              </p>
            </div>
          </div>

          <div className="space-y-3">
            {request.jobs.map((job: PublishJobResponse) => (
              <div
                key={job.id}
                className="p-3 rounded-xl bg-canvas-subtle border border-border space-y-2.5 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    {renderIcon(job.platform)}
                    <span className="font-semibold text-text-primary">
                      {job.user_label || job.account_name || job.account_id}
                    </span>
                    <span className="text-[10px] text-text-secondary capitalize">({job.platform})</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-[10px] text-text-muted font-mono">
                      Stage: {job.current_stage}
                    </span>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setInspectingPublicationId(job.id)}
                      className="h-6 px-2 text-[10px]"
                    >
                      Inspect
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={busyJobId === job.id}
                      onClick={() => void handleSyncJob(job.id)}
                      className="h-6 px-2 text-[10px] text-indigo-600 dark:text-indigo-400"
                      leftIcon={busyJobId === job.id ? <Loader2 className="w-2.5 h-2.5 animate-spin" /> : <Radio className="w-2.5 h-2.5" />}
                    >
                      Sync
                    </Button>
                  </div>
                </div>

                {/* 4-Dimensional Status Matrix */}
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 p-2.5 rounded-lg bg-surface border border-border text-[11px]">
                  <div>
                    <span className="text-[10px] text-text-muted flex items-center gap-1">
                      <Upload className="w-2.5 h-2.5" /> Upload Job
                    </span>
                    <Badge variant={statusBadgeVariant(job.status)} className="mt-0.5 text-[10px] font-mono">
                      {job.status}
                    </Badge>
                  </div>
                  <div>
                    <span className="text-[10px] text-text-muted flex items-center gap-1">
                      <Server className="w-2.5 h-2.5" /> Remote Processing
                    </span>
                    <Badge
                      variant={statusBadgeVariant(job.remote_processing_status || 'not_submitted')}
                      className="mt-0.5 text-[10px] font-mono"
                    >
                      {job.remote_processing_status || 'not_submitted'}
                    </Badge>
                  </div>
                  <div>
                    <span className="text-[10px] text-text-muted flex items-center gap-1">
                      <Radio className="w-2.5 h-2.5" /> Remote Publication
                    </span>
                    <Badge
                      variant={statusBadgeVariant(job.remote_publication_status || 'not_published')}
                      className="mt-0.5 text-[10px] font-mono"
                    >
                      {job.remote_publication_status || 'not_published'}
                    </Badge>
                  </div>
                  <div>
                    <span className="text-[10px] text-text-muted flex items-center gap-1">
                      <Eye className="w-2.5 h-2.5" /> Visibility
                    </span>
                    <Badge
                      variant={visibilityBadgeVariant(job.visibility_status || job.privacy_status || 'unknown')}
                      className="mt-0.5 text-[10px] font-mono capitalize"
                    >
                      {job.visibility_status || job.privacy_status || 'unknown'}
                    </Badge>
                  </div>
                </div>

                {job.platform === 'youtube' &&
                  job.visibility_status &&
                  job.visibility_status !== 'unknown' &&
                  job.privacy_status &&
                  job.visibility_status !== job.privacy_status && (
                    <div className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-800 dark:text-amber-200 text-[11px] flex items-start gap-2">
                      <AlertCircle className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
                      <div>
                        <p className="font-semibold">
                          Privacy mismatch detected: requested &quot;{job.privacy_status}&quot;, but YouTube reports &quot;{job.visibility_status}&quot;.
                        </p>
                        <p className="text-[10px] text-amber-700 dark:text-amber-300/90 mt-0.5">
                          Unverified Google Cloud Testing apps restrict uploads to private, or the remote video was changed in YouTube Studio. Verify visibility in YouTube Studio before sharing.
                        </p>
                      </div>
                    </div>
                  )}

                {job.status === 'requires_user_action' &&
                  (job.error_code?.includes('AUTH') ||
                    job.error_code?.includes('TOKEN') ||
                    job.error_code?.includes('SCOPE')) && (
                    <div className="p-2 rounded bg-indigo-950/50 border border-indigo-700/50 text-indigo-200 text-[11px] flex items-start gap-2">
                      <AlertCircle className="w-3.5 h-3.5 text-indigo-400 shrink-0 mt-0.5" />
                      <div>
                        <p className="font-semibold">YouTube account reconnection required</p>
                        <p className="text-[10px] text-indigo-300 mt-0.5">
                          Open <strong>Social Accounts</strong> in the sidebar and click <strong>Reconnect</strong> on your YouTube channel, then retry this job.
                        </p>
                      </div>
                    </div>
                  )}

                {job.publish_at && (
                  <div className="p-2 rounded bg-indigo-950/40 border border-indigo-800/40 text-indigo-200 text-[11px]">
                    Scheduled for: <strong>{new Date(job.publish_at).toLocaleString()}</strong> ({job.publish_at})
                  </div>
                )}

                {job.quota_reset_required && (
                  <div className="p-2 rounded bg-red-950/50 border border-red-800/50 text-red-200 text-[11px]">
                    YouTube daily API quota exhausted{job.api_operation ? ` during ${job.api_operation}` : ''}. Wait for daily quota reset before retrying, or use Manual Fallback.
                  </div>
                )}

                {!job.quota_reset_required && job.next_retry_at && (
                  <div className="p-2 rounded bg-amber-950/40 border border-amber-800/40 text-amber-200 text-[11px]">
                    Next retry window: {new Date(job.next_retry_at).toLocaleString()}
                    {job.retry_reason ? ` — ${job.retry_reason}` : ''}
                  </div>
                )}

                {job.last_synced_at && (
                  <div
                    data-testid="last-synced-at"
                    className="text-[10px] text-text-muted flex items-center gap-1 font-mono"
                  >
                    <Clock className="w-2.5 h-2.5" />
                    Last verified with {formatPlatformName(job.platform)}: {new Date(job.last_synced_at).toLocaleTimeString()}
                  </div>
                )}

                {job.upload_progress_pct !== null && job.upload_progress_pct !== undefined && job.status === 'uploading' && (
                  <div className="space-y-1">
                    <div className="w-full h-1.5 bg-surface-hover rounded-full overflow-hidden">
                      <div
                        className="h-full bg-indigo-500 transition-all"
                        style={{ width: `${Math.min(100, Math.max(0, job.upload_progress_pct))}%` }}
                      />
                    </div>
                    <div className="text-[10px] text-text-secondary font-mono">
                      {job.upload_progress_pct.toFixed(1)}% ({job.upload_bytes_sent} / {job.upload_total_bytes} bytes)
                    </div>
                  </div>
                )}

                {ACTIVE_JOB_STATUSES.has(job.status) && job.status !== 'uploading' && (
                  <div className="text-[11px] text-indigo-300 flex items-center gap-1.5">
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    <span>Waiting for platform {job.current_stage}...</span>
                  </div>
                )}

                {job.status === 'published' && (
                  <div className="flex flex-wrap items-center justify-between gap-2 text-emerald-300 text-[11px]">
                    <span className="flex items-center gap-1.5">
                      <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                      Published successfully
                    </span>
                    {job.published_url && (
                      <a
                        href={job.published_url}
                        target="_blank"
                        rel="noreferrer"
                        className="text-indigo-400 hover:text-indigo-300 inline-flex items-center gap-1 font-medium"
                      >
                        Open Published Post <ExternalLink className="w-3 h-3" />
                      </a>
                    )}
                  </div>
                )}

                {job.sync_error && (
                  <div className="p-2 rounded bg-amber-950/40 border border-amber-800/40 text-amber-200 text-[11px] flex items-center gap-2">
                    <AlertCircle className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                    <span>Sync note: {job.sync_error}</span>
                  </div>
                )}

                {job.error_message && (
                  <div className="p-2 rounded bg-red-950/40 border border-red-900/40 text-red-200 text-[11px] space-y-0.5">
                    <div className="font-semibold">
                      {job.error_category || 'error'}: {job.error_code}
                    </div>
                    <div>{job.error_message}</div>
                  </div>
                )}

                <div className="flex flex-wrap items-center gap-2 pt-1">
                  {job.can_retry && (
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={busyJobId === job.id}
                      onClick={() => void handleRetry(job.id)}
                      className="text-[11px]"
                      leftIcon={<RotateCcw className="w-3 h-3" />}
                    >
                      Retry Destination
                    </Button>
                  )}
                  {job.can_reconcile && (
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={busyJobId === job.id}
                      onClick={() => void handleReconcile(job.id)}
                      className="text-[11px]"
                      leftIcon={<HelpCircle className="w-3 h-3" />}
                    >
                      Reconcile Remote Status
                    </Button>
                  )}
                  {job.can_cancel && (
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={busyJobId === job.id}
                      onClick={() => void handleCancel(job.id)}
                      className="text-[11px]"
                      leftIcon={<XCircle className="w-3 h-3" />}
                    >
                      Cancel Queued
                    </Button>
                  )}
                  {job.manual_fallback_recommended && onOpenManualFallback && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => onOpenManualFallback(job.platform)}
                      className="text-[11px]"
                    >
                      Use Manual Upload Fallback
                    </Button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ========================================================================= */}
      {/* MODE 2: PUBLISHING HISTORY VIEW                                           */}
      {/* ========================================================================= */}
      {activeTab === 'history' && (
        <div data-testid="publishing-history-view" className="space-y-4">
          {/* Controls: Search & Filters (Linear single-row toolbar) */}
          <FilterBar
            data-testid="publishing-history-filter-bar"
            searchValue={searchQuery}
            onSearchChange={setSearchQuery}
            searchPlaceholder="Search video title, account, ID, or link"
            filterGroups={[
              {
                id: 'platform',
                label: 'Platform',
                value: platformFilter,
                onChange: (val) => {
                  setPlatformFilter(val);
                  setPage(0);
                },
                options: [
                  { value: 'all', label: 'All Platforms' },
                  { value: 'youtube', label: 'YouTube' },
                  { value: 'instagram', label: 'Instagram' },
                  { value: 'facebook', label: 'Facebook' },
                ],
              },
              {
                id: 'status',
                label: 'Status',
                value: statusFilter,
                onChange: (val) => {
                  setStatusFilter(val);
                  setPage(0);
                },
                options: [
                  { value: 'all', label: 'All Statuses' },
                  { value: 'published', label: 'Published' },
                  { value: 'failed', label: 'Failed' },
                  { value: 'outcome_unknown', label: 'Outcome Unknown' },
                  { value: 'cancelled', label: 'Cancelled' },
                  { value: 'processing', label: 'Processing' },
                  { value: 'manual_fallback', label: 'Manual Fallback' },
                ],
              },
            ]}
            resultCount={loadingHistory ? 'Loading…' : `${totalCount} records`}
            onResetAll={() => {
              setSearchQuery('');
              setPlatformFilter('all');
              setStatusFilter('all');
              setPage(0);
            }}
          />

          {/* Table / List */}
          {loadingHistory ? (
            <div className="py-12 text-center space-y-2">
              <Loader2 className="w-6 h-6 animate-spin mx-auto text-indigo-400" />
              <p className="text-xs text-text-secondary">Loading publication history...</p>
            </div>
          ) : historyItems.length === 0 ? (
            <div className="p-8 text-center rounded-xl bg-surface border border-border space-y-2">
              <History className="w-8 h-8 mx-auto text-slate-600" />
              <h4 className="text-xs font-semibold text-text-primary">No Publication Records Found</h4>
              <p className="text-[11px] text-text-secondary">
                {debouncedSearch || platformFilter !== 'all' || statusFilter !== 'all'
                  ? 'No publishing activities matched your filter criteria.'
                  : 'You have not initiated any publishing attempts yet.'}
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {historyItems.map((item) => (
                <div
                  key={item.id}
                  data-testid="history-item-row"
                  className="p-3.5 rounded-lg bg-surface border border-border space-y-2.5 text-xs transition hover:border-border"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2.5">
                      {renderIcon(item.platform)}
                      <div>
                        <div className="font-semibold text-text-primary flex items-center gap-2 flex-wrap">
                          <span>{item.export_title || item.export_filename || 'Untitled Short'}</span>
                          {item.is_intentional_reupload && (
                            <Badge variant="warning" className="text-[9px]">
                              Re-upload
                            </Badge>
                          )}
                        </div>
                        <div className="text-[10px] text-text-secondary flex items-center gap-2 mt-0.5">
                          <span className="capitalize">{item.platform}</span>
                          <span>•</span>
                          <span>{item.user_label || item.account_name || 'Direct Channel'}</span>
                          <span>•</span>
                          <span>{new Date(item.created_at).toLocaleDateString()} {new Date(item.created_at).toLocaleTimeString()}</span>
                          <span>•</span>
                          <span className="font-mono">{item.id}</span>
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => setInspectingPublicationId(item.id)}
                        className="text-[11px] h-7 px-2.5"
                      >
                        Inspect Lifecycle
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={busyJobId === item.id}
                        onClick={() => void handleSyncJob(item.id)}
                        className="text-[11px] h-7 px-2 text-indigo-400 hover:text-indigo-300"
                        leftIcon={busyJobId === item.id ? <Loader2 className="w-2.5 h-2.5 animate-spin" /> : <Radio className="w-2.5 h-2.5" />}
                      >
                        Sync
                      </Button>
                      {item.can_retry && (
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={busyJobId === item.id}
                          onClick={() => void handleRetry(item.id)}
                          className="text-[11px] h-7 px-2.5"
                          leftIcon={<RotateCcw className="w-3 h-3" />}
                        >
                          Retry
                        </Button>
                      )}
                    </div>
                  </div>

                  {/* 4D Status Pills */}
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 p-2 rounded-md bg-canvas-subtle border border-border text-[11px]">
                    <div>
                      <span className="text-[10px] text-text-muted">Upload Status:</span>
                      <Badge variant={statusBadgeVariant(item.status)} className="mt-0.5 text-[10px] font-mono">
                        {item.status}
                      </Badge>
                    </div>
                    <div>
                      <span className="text-[10px] text-text-muted">Remote Processing:</span>
                      <Badge
                        variant={statusBadgeVariant(item.remote_processing_status)}
                        className="mt-0.5 text-[10px] font-mono"
                      >
                        {item.remote_processing_status}
                      </Badge>
                    </div>
                    <div>
                      <span className="text-[10px] text-text-muted">Remote Publication:</span>
                      <Badge
                        variant={statusBadgeVariant(item.remote_publication_status)}
                        className="mt-0.5 text-[10px] font-mono"
                      >
                        {item.remote_publication_status}
                      </Badge>
                    </div>
                    <div>
                      <span className="text-[10px] text-text-muted">Visibility:</span>
                      <Badge
                        variant={visibilityBadgeVariant(item.visibility_status)}
                        className="mt-0.5 text-[10px] font-mono capitalize"
                      >
                        {item.visibility_status}
                      </Badge>
                    </div>
                  </div>

                  {/* Links / Errors */}
                  {item.published_url && (
                    <div className="flex items-center justify-between text-[11px] text-emerald-400">
                      <span className="flex items-center gap-1">
                        <CheckCircle2 className="w-3 h-3 text-emerald-400" />
                        Live on {formatPlatformName(item.platform)}
                      </span>
                      <a
                        href={item.published_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-indigo-400 hover:text-indigo-300 hover:underline"
                      >
                        Open Live Post <ExternalLink className="w-3 h-3" />
                      </a>
                    </div>
                  )}

                  {item.error_message && (
                    <div className="p-2 rounded bg-red-950/30 border border-red-900/40 text-red-200 text-[11px]">
                      <span className="font-semibold text-red-400">
                        {item.error_code || 'Error'}:
                      </span>{' '}
                      {item.error_message}
                    </div>
                  )}
                </div>
              ))}

              {/* Pagination Controls */}
              <div className="flex items-center justify-between pt-2 border-t border-border text-xs text-text-secondary">
                <span>
                  Showing {page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, totalCount)} of {totalCount} records
                </span>
                <div className="flex items-center gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={page === 0}
                    onClick={() => setPage((p) => Math.max(0, p - 1))}
                    className="h-7 text-xs"
                    leftIcon={<ChevronLeft className="w-3 h-3" />}
                  >
                    Previous
                  </Button>
                  <span className="text-xs font-mono text-text-secondary">
                    Page {page + 1} of {Math.max(1, totalPages)}
                  </span>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={page + 1 >= totalPages}
                    onClick={() => setPage((p) => p + 1)}
                    className="h-7 text-xs"
                    rightIcon={<ChevronRight className="w-3 h-3" />}
                  >
                    Next
                  </Button>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Detail Lifecycle Audit Modal */}
      <PublicationDetailModal
        isOpen={Boolean(inspectingPublicationId)}
        publicationId={inspectingPublicationId}
        onClose={() => setInspectingPublicationId(null)}
        onRetrySuccess={() => {
          if (activeTab === 'history') {
            void loadHistoryData();
          } else {
            void refreshActiveRequest();
          }
        }}
      />
    </div>
  );
};
