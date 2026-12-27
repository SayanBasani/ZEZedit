import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  ExternalLink,
  Facebook,
  FileVideo,
  HelpCircle,
  History,
  Instagram,
  Loader2,
  Radio,
  RefreshCw,
  RotateCcw,
  Server,
  Shield,
  Upload,
  User,
  X,
  Youtube,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import {
  fetchPublishingJobDetail,
  retryPublishJob,
  syncPublishJob,
} from '../../services/apiClient';
import { PublishingJobDetailResponse } from '../../types/social';

interface PublicationDetailModalProps {
  isOpen: boolean;
  onClose: () => void;
  publicationId: string | null;
  onRetrySuccess?: () => void;
}

export const PublicationDetailModal: React.FC<PublicationDetailModalProps> = ({
  isOpen,
  onClose,
  publicationId,
  onRetrySuccess,
}) => {
  const [detail, setDetail] = useState<PublishingJobDetailResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<boolean>(false);
  const [currentId, setCurrentId] = useState<string | null>(publicationId);

  useEffect(() => {
    setCurrentId(publicationId);
  }, [publicationId]);

  useEffect(() => {
    if (!isOpen || !currentId) {
      setDetail(null);
      setError(null);
      setActionNotice(null);
      return;
    }

    let isMounted = true;
    setLoading(true);
    setError(null);

    fetchPublishingJobDetail(currentId)
      .then((res) => {
        if (isMounted) {
          setDetail(res);
        }
      })
      .catch((err) => {
        if (isMounted) {
          setError(err instanceof Error ? err.message : 'Failed to load publication details.');
        }
      })
      .finally(() => {
        if (isMounted) {
          setLoading(false);
        }
      });

    return () => {
      isMounted = false;
    };
  }, [isOpen, currentId]);

  if (!isOpen) return null;

  const handleSync = async () => {
    if (!detail) return;
    setBusyAction(true);
    setActionNotice(null);
    setError(null);
    try {
      const syncRes = await syncPublishJob(detail.job.id);
      setActionNotice(syncRes.message);
      // Reload details
      const fresh = await fetchPublishingJobDetail(detail.job.id);
      setDetail(fresh);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sync failed against remote platform.');
    } finally {
      setBusyAction(false);
    }
  };

  const handleRetry = async () => {
    if (!detail) return;
    setBusyAction(true);
    setActionNotice(null);
    setError(null);
    try {
      await retryPublishJob(detail.job.id);
      setActionNotice('Job successfully queued for retry.');
      onRetrySuccess?.();
      const fresh = await fetchPublishingJobDetail(detail.job.id);
      setDetail(fresh);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Retry request failed.');
    } finally {
      setBusyAction(false);
    }
  };

  const renderPlatformLogo = (platform: string, size = 'w-5 h-5') => {
    if (platform === 'youtube') return <Youtube className={`${size} text-red-400`} />;
    if (platform === 'instagram') return <Instagram className={`${size} text-pink-400`} />;
    return <Facebook className={`${size} text-blue-400`} />;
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

  const formatFileSize = (bytes?: number | null) => {
    if (!bytes) return 'Unknown size';
    const mb = bytes / (1024 * 1024);
    return `${mb.toFixed(2)} MB`;
  };

  return (
    <div
      data-testid="publication-detail-modal"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-xs overflow-y-auto"
    >
      <div className="w-full max-w-3xl my-8 rounded-2xl border border-border bg-surface shadow-2xl flex flex-col max-h-[92vh] overflow-hidden text-text-secondary">
        {/* Header */}
        <div className="p-4 border-b border-border flex items-center justify-between bg-canvas/80">
          <div className="flex items-center gap-3">
            {detail && renderPlatformLogo(detail.job.platform, 'w-6 h-6')}
            <div>
              <h2 className="text-sm font-bold text-text-primary flex items-center gap-2">
                <span>Publication Lifecycle Audit</span>
                {detail && (
                  <Badge variant={statusBadgeVariant(detail.job.status)} className="text-[10px] uppercase font-mono">
                    {detail.job.status}
                  </Badge>
                )}
                {detail?.job.is_intentional_reupload && (
                  <Badge variant="warning" className="text-[9px]">
                    Intentional Re-upload
                  </Badge>
                )}
              </h2>
              <p className="text-[11px] text-text-muted font-mono">
                ID: {currentId}
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-text-muted hover:text-text-primary hover:bg-surface-hover transition"
            aria-label="Close dialog"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Content */}
        <div className="flex-1 overflow-y-auto p-5 space-y-5 text-xs">
          {loading && (
            <div className="py-16 text-center space-y-3">
              <Loader2 className="w-8 h-8 animate-spin mx-auto text-indigo-400" />
              <p className="text-text-muted">Loading publication lifecycle details...</p>
            </div>
          )}

          {error && (
            <div className="p-3 rounded-lg bg-red-950/60 border border-red-800/60 text-red-200 flex items-center gap-2">
              <AlertCircle className="w-4 h-4 text-red-400 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {actionNotice && (
            <div className="p-3 rounded-lg bg-emerald-950/60 border border-emerald-800/60 text-emerald-200 flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
              <span>{actionNotice}</span>
            </div>
          )}

          {!loading && detail && (
            <>
              {/* 4-Dimensional Status Matrix */}
              <div className="p-4 rounded-xl bg-canvas border border-border space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-bold text-text-primary flex items-center gap-1.5">
                    <Radio className="w-3.5 h-3.5 text-indigo-400" />
                    4-Dimensional Status Model
                  </h3>
                  {detail.job.last_synced_at && (
                    <span className="text-[10px] text-text-muted flex items-center gap-1 font-mono">
                      <Clock className="w-3 h-3" />
                      Synced: {new Date(detail.job.last_synced_at).toLocaleTimeString()}
                    </span>
                  )}
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                  <div className="p-2.5 rounded-lg bg-surface border border-border/80">
                    <div className="text-[10px] text-text-muted flex items-center gap-1">
                      <Upload className="w-2.5 h-2.5" /> 1. Upload Job
                    </div>
                    <Badge variant={statusBadgeVariant(detail.job.status)} className="mt-1 text-[10px] font-mono">
                      {detail.job.status}
                    </Badge>
                  </div>

                  <div className="p-2.5 rounded-lg bg-surface border border-border/80">
                    <div className="text-[10px] text-text-muted flex items-center gap-1">
                      <Server className="w-2.5 h-2.5" /> 2. Processing
                    </div>
                    <Badge
                      variant={statusBadgeVariant(detail.job.remote_processing_status)}
                      className="mt-1 text-[10px] font-mono"
                    >
                      {detail.job.remote_processing_status}
                    </Badge>
                  </div>

                  <div className="p-2.5 rounded-lg bg-surface border border-border/80">
                    <div className="text-[10px] text-text-muted flex items-center gap-1">
                      <Radio className="w-2.5 h-2.5" /> 3. Publication
                    </div>
                    <Badge
                      variant={statusBadgeVariant(detail.job.remote_publication_status)}
                      className="mt-1 text-[10px] font-mono"
                    >
                      {detail.job.remote_publication_status}
                    </Badge>
                  </div>

                  <div className="p-2.5 rounded-lg bg-surface border border-border/80">
                    <div className="text-[10px] text-text-muted flex items-center gap-1">
                      <Shield className="w-2.5 h-2.5" /> 4. Visibility
                    </div>
                    <Badge
                      variant={visibilityBadgeVariant(detail.job.visibility_status)}
                      className="mt-1 text-[10px] font-mono capitalize"
                    >
                      {detail.job.visibility_status}
                    </Badge>
                  </div>
                </div>

                {/* Published URL Link */}
                {detail.job.published_url && (
                  <div className="pt-2 border-t border-border/80 flex items-center justify-between flex-wrap gap-2">
                    <span className="text-[11px] text-emerald-400 font-medium flex items-center gap-1.5">
                      <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                      Live Remote Publication
                    </span>
                    <a
                      href={detail.job.published_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-[11px] text-indigo-400 hover:text-indigo-300 hover:underline px-2.5 py-1 rounded-md bg-surface border border-border"
                    >
                      <span>Open on {detail.job.platform.toUpperCase()}</span>
                      <ExternalLink className="w-3 h-3" />
                    </a>
                  </div>
                )}
              </div>

              {/* Retry Eligibility & Remediation Banner */}
              <div
                data-testid="retry-eligibility-card"
                className={`p-4 rounded-xl border ${
                  detail.retry_eligibility.eligible
                    ? 'bg-emerald-950/20 border-emerald-800/40'
                    : 'bg-canvas border-border'
                } space-y-2.5`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    {detail.retry_eligibility.eligible ? (
                      <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                    ) : (
                      <HelpCircle className="w-4 h-4 text-amber-400" />
                    )}
                    <h4 className="font-bold text-text-primary">
                      Retry Eligibility: {detail.retry_eligibility.eligible ? 'Eligible' : 'Not Eligible'}
                    </h4>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={busyAction}
                      onClick={handleSync}
                      className="text-[11px]"
                      leftIcon={busyAction ? <Loader2 className="w-3 h-3 animate-spin" /> : <RefreshCw className="w-3 h-3" />}
                    >
                      Sync Remote Status
                    </Button>
                    {detail.retry_eligibility.eligible && (
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={busyAction}
                        onClick={handleRetry}
                        className="text-xs !bg-indigo-600 hover:!bg-indigo-500 !text-white !border-indigo-500/40"
                        leftIcon={busyAction ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RotateCcw className="w-3.5 h-3.5" />}
                      >
                        Retry Publishing
                      </Button>
                    )}
                  </div>
                </div>
                <p className="text-[11px] text-text-secondary">
                  <strong className="text-text-primary">Reason:</strong> {detail.retry_eligibility.reason}
                </p>
                <p className="text-[11px] text-text-muted">
                  <strong className="text-text-secondary">Recommended Action:</strong> {detail.retry_eligibility.recommended_action}
                </p>
              </div>

              {/* Error Details if any */}
              {detail.job.error_message && (
                <div className="p-3 rounded-xl bg-red-950/30 border border-red-900/40 space-y-1">
                  <div className="flex items-center gap-1.5 text-red-400 font-bold">
                    <AlertCircle className="w-3.5 h-3.5" />
                    <span>Error Code: {detail.job.error_code || 'FAILURE'}</span>
                    {detail.job.error_category && (
                      <Badge variant="danger" className="text-[9px]">
                        {detail.job.error_category}
                      </Badge>
                    )}
                  </div>
                  <p className="text-[11px] text-red-200">{detail.job.error_message}</p>
                </div>
              )}

              {/* Export and Account Details Grid */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {/* Export Card */}
                <div className="p-3.5 rounded-xl bg-canvas border border-border space-y-2">
                  <h4 className="font-bold text-text-primary flex items-center gap-1.5">
                    <FileVideo className="w-3.5 h-3.5 text-indigo-400" />
                    Video Export Details
                  </h4>
                  <div className="space-y-1 text-[11px] text-text-secondary">
                    <div>
                      <span className="text-text-muted">Title:</span> {detail.job.export_title || detail.export.title || 'Untitled'}
                    </div>
                    <div>
                      <span className="text-text-muted">Filename:</span> {detail.job.export_filename || detail.export.output_filename || 'Unknown'}
                    </div>
                    <div>
                      <span className="text-text-muted">Duration:</span> {detail.job.export_duration_seconds ? `${detail.job.export_duration_seconds.toFixed(1)}s` : 'Unknown'}
                    </div>
                    <div>
                      <span className="text-text-muted">Size:</span> {formatFileSize(detail.job.export_file_size_bytes || detail.export.file_size_bytes)}
                    </div>
                    {detail.export.sha256 && (
                      <div className="truncate">
                        <span className="text-text-muted">SHA256:</span>{' '}
                        <span className="font-mono text-[10px] text-text-muted">{detail.export.sha256}</span>
                      </div>
                    )}
                  </div>
                </div>

                {/* Account Card */}
                <div className="p-3.5 rounded-xl bg-canvas border border-border space-y-2">
                  <h4 className="font-bold text-text-primary flex items-center gap-1.5">
                    <User className="w-3.5 h-3.5 text-indigo-400" />
                    Destination Account
                  </h4>
                  <div className="space-y-1 text-[11px] text-text-secondary">
                    <div>
                      <span className="text-text-muted">Platform:</span>{' '}
                      <span className="capitalize">{detail.job.platform}</span>
                    </div>
                    <div>
                      <span className="text-text-muted">Account Name:</span>{' '}
                      {detail.job.account_name || detail.account?.account_name || 'Direct Publication'}
                    </div>
                    {detail.job.user_label && (
                      <div>
                        <span className="text-text-muted">Custom Label:</span> {detail.job.user_label}
                      </div>
                    )}
                    {detail.account?.account_id && (
                      <div>
                        <span className="text-text-muted">Channel ID:</span>{' '}
                        <span className="font-mono text-[10px] text-text-muted">{detail.account.account_id}</span>
                      </div>
                    )}
                    <div>
                      <span className="text-text-muted">Retries:</span> {detail.job.retry_count}
                    </div>
                  </div>
                </div>
              </div>

              {/* Audit Lifecycle Timeline */}
              <div className="p-4 rounded-xl bg-canvas border border-border space-y-3">
                <h4 className="font-bold text-text-primary flex items-center gap-1.5">
                  <History className="w-3.5 h-3.5 text-indigo-400" />
                  Audit Lifecycle Timeline ({detail.audit_lifecycle.length} checkpoints)
                </h4>

                <div className="space-y-2 relative border-l-2 border-border ml-2 pl-4">
                  {detail.audit_lifecycle.map((ev, i) => (
                    <div key={i} className="relative group">
                      <div className="absolute -left-[21px] top-1 w-2.5 h-2.5 rounded-full bg-indigo-500 border-2 border-surface" />
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-white capitalize text-[11px]">
                          {ev.stage.replace(/_/g, ' ')}
                        </span>
                        <span className="text-[10px] text-text-muted font-mono">
                          {ev.timestamp ? new Date(ev.timestamp).toLocaleTimeString() : ''}
                        </span>
                      </div>
                      <p className="text-[11px] text-text-muted mt-0.5">{ev.message}</p>
                    </div>
                  ))}
                </div>
              </div>

              {/* Previous Attempts for this Export & Platform */}
              {detail.previous_attempts.length > 0 && (
                <div className="p-4 rounded-xl bg-canvas border border-border space-y-3">
                  <h4 className="font-bold text-text-primary flex items-center gap-1.5">
                    <History className="w-3.5 h-3.5 text-indigo-400" />
                    Other Publication Attempts for this Video ({detail.previous_attempts.length})
                  </h4>

                  <div className="space-y-2 max-h-44 overflow-y-auto pr-1">
                    {detail.previous_attempts.map((att) => (
                      <div
                        key={att.id}
                        className="p-2.5 rounded-lg bg-surface border border-border flex items-center justify-between gap-2 text-[11px]"
                      >
                        <div className="flex items-center gap-2">
                          {renderPlatformLogo(att.platform, 'w-4 h-4')}
                          <div>
                            <div className="font-semibold text-text-primary">
                              {att.id} • {new Date(att.created_at).toLocaleDateString()} {new Date(att.created_at).toLocaleTimeString()}
                            </div>
                            <div className="text-[10px] text-text-muted">
                              Stage: {att.current_stage} {att.is_intentional_reupload && '• Re-upload'}
                            </div>
                          </div>
                        </div>

                        <div className="flex items-center gap-2">
                          <Badge variant={statusBadgeVariant(att.status)} className="text-[9px]">
                            {att.status}
                          </Badge>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => setCurrentId(att.id)}
                            className="text-[10px] h-6 px-2"
                          >
                            Inspect
                          </Button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>

        {/* Modal Footer */}
        <div className="p-3 border-t border-border bg-canvas/80 flex items-center justify-end">
          <Button variant="outline" size="sm" onClick={onClose} className="text-xs">
            Close
          </Button>
        </div>
      </div>
    </div>
  );
};
