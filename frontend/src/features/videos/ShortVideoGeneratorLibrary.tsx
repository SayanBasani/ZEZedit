import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { notifyToast } from '../../components/system/FeedbackDialog';
import {
  AlertCircle,
  AlertTriangle,
  AudioLines,
  Check,
  ChevronLeft,
  ChevronRight,
  Clock,
  Copy,
  Film,
  HardDrive,
  Info,
  Layers,
  Loader2,
  Music,
  Play,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Trash2,
  Upload,
  Video,
  Wand2,
  X,
} from 'lucide-react';
import { Button } from '../../components/ui/Button';
import {
  formatBytes,
  formatClockPadded as formatDuration,
  formatCompactDuration,
} from '../../utils/formatters';
import { Card } from '../../components/ui/Card';
import { FilterBar } from '../../components/ui/FilterBar';
import { Tooltip } from '../../components/ui/Tooltip';
import { EmptyState, Skeleton } from '../../components/ui/States';
import {
  deleteMediaAssetGlobal,
  fetchAllMedia,
  getGlobalThumbnailUrl,
  getStreamMediaUrl,
  isUploadRetryable,
  reconcileMissingMedia,
  refreshMediaMetadata,
  regenerateThumbnailGlobal,
  uploadMediaBatch,
  uploadMediaFile,
} from '../../services/apiClient';
import { MediaAssetItem, UploadProgressInfo } from '../../types/projects';
import { UploadProgressPanel, UploadItem } from './UploadProgressPanel';
import { MediaRelinkModal } from '../media/MediaRelinkModal';

export interface ShortVideoGeneratorLibraryProps {
  onOpenDashboard: (asset: MediaAssetItem) => void;
  onSelectVideo?: (asset: MediaAssetItem) => void;
  onOpenMultiVideoStudio?: (assetIds: string[]) => void;
}

const SUPPORTED_VIDEO_EXTENSIONS = ['.mp4', '.mov', '.mkv', '.avi', '.webm', '.flv', '.wmv'];

export const ShortVideoGeneratorLibrary: React.FC<ShortVideoGeneratorLibraryProps> = ({
  onOpenDashboard,
  onOpenMultiVideoStudio,
}) => {
  const [videos, setVideos] = useState<MediaAssetItem[]>([]);
  const [selectedAssetIds, setSelectedAssetIds] = useState<string[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [fetchError, setFetchError] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [viewMode, setViewMode] = useState<'grid' | 'list'>('grid');

  // Filter & Pagination States
  const [page, setPage] = useState<number>(1);
  const [pageSize, setPageSize] = useState<number>(12);
  const [totalCount, setTotalCount] = useState<number>(0);
  const [totalPages, setTotalPages] = useState<number>(1);
  const [resolutionFilter, setResolutionFilter] = useState<string>('all');
  const [formatFilter, setFormatFilter] = useState<string>('all');
  const [codecFilter, setCodecFilter] = useState<string>('all');
  const [analysisFilter, setAnalysisFilter] = useState<string>('all');
  const [integrityFilter, setIntegrityFilter] = useState<string>('all');
  const [sortBy, setSortBy] = useState<string>('created_at');
  const [sortOrder, setSortOrder] = useState<'desc' | 'asc'>('desc');

  // Asset Inspection & Safe Deletion Modals
  const [selectedAssetForDetail, setSelectedAssetForDetail] = useState<MediaAssetItem | null>(null);
  const [assetPendingDelete, setAssetPendingDelete] = useState<MediaAssetItem | null>(null);
  const [deleteConflictError, setDeleteConflictError] = useState<string | null>(null);
  const [isDeleting, setIsDeleting] = useState<boolean>(false);
  const [thumbVersion, setThumbVersion] = useState<number>(Date.now());
  const [isRefreshingMetadata, setIsRefreshingMetadata] = useState<boolean>(false);
  const [isRegeneratingThumb, setIsRegeneratingThumb] = useState<boolean>(false);
  const [copiedSha, setCopiedSha] = useState<boolean>(false);

  // Relink & Drive Reconnection States
  const [relinkTargetAsset, setRelinkTargetAsset] = useState<MediaAssetItem | null>(null);
  const [isReconcilingDrives, setIsReconcilingDrives] = useState<boolean>(false);
  const [reconcileToast, setReconcileToast] = useState<string | null>(null);

  // Direct Ingestion State
  const [isDragging, setIsDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadProgressText, setUploadProgressText] = useState('');
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadItems, setUploadItems] = useState<UploadItem[]>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const currentRunIdRef = useRef<symbol | null>(null);

  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
    };
  }, []);

  const handleCancelUpload = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }
  };

  const handleCheckReconnectedDrives = async () => {
    setIsReconcilingDrives(true);
    setReconcileToast(null);
    try {
      const res = await reconcileMissingMedia('default');
      if (res.restored_count > 0) {
        setReconcileToast(`External media reconnected! Restored ${res.restored_count} media file(s).`);
        loadVideos();
      } else {
        setReconcileToast('Reconnected drives check complete: no missing files were restored.');
      }
      setTimeout(() => setReconcileToast(null), 5000);
    } catch (err: any) {
      setReconcileToast(`Drive check failed: ${err?.message || 'Error occurred'}`);
      setTimeout(() => setReconcileToast(null), 5000);
    } finally {
      setIsReconcilingDrives(false);
    }
  };

  // Debounce search query
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(searchQuery);
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [searchQuery]);

  const loadVideos = useCallback(async () => {
    setLoading(true);
    setFetchError(null);
    try {
      const res = await fetchAllMedia({
        media_type: 'video',
        search: debouncedSearch.trim() || undefined,
        resolution: resolutionFilter !== 'all' ? resolutionFilter : undefined,
        format: formatFilter !== 'all' ? formatFilter : undefined,
        video_codec: codecFilter !== 'all' ? codecFilter : undefined,
        analysis_status: analysisFilter !== 'all' ? analysisFilter : undefined,
        integrity_status: integrityFilter !== 'all' ? integrityFilter : undefined,
        sort_by: sortBy,
        sort_order: sortOrder,
        page,
        page_size: pageSize,
      });
      setVideos(res.items || []);
      setTotalCount(res.total ?? (res.items || []).length);
      setTotalPages(res.total_pages ?? Math.max(1, Math.ceil((res.total ?? (res.items || []).length) / pageSize)));
    } catch (err: any) {
      setFetchError(err.message || 'Failed to load videos.');
    } finally {
      setLoading(false);
    }
  }, [debouncedSearch, resolutionFilter, formatFilter, codecFilter, analysisFilter, integrityFilter, sortBy, sortOrder, page, pageSize]);

  useEffect(() => {
    void loadVideos();
  }, [loadVideos]);

  // Handle Drag & Drop
  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(true);
  };

  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
  };

  const uploadFiles = async (files: File[]) => {
    if (files.length === 0) return;
    setUploadError(null);

    // Cancel any previous upload in flight
    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;
    const runId = Symbol();
    currentRunIdRef.current = runId;

    // Single video upload flow
    if (files.length === 1) {
      const file = files[0];
      const fileName = file.name.toLowerCase();
      const isVideo =
        file.type.startsWith('video/') ||
        SUPPORTED_VIDEO_EXTENSIONS.some((ext) => fileName.endsWith(ext));

      if (!isVideo) {
        setUploadError(
          `"${file.name}" is not a recognized video file. Please upload an MP4, MOV, MKV, or WebM video.`
        );
        return;
      }

      const initialAttemptId = `att_${Date.now()}_0_${Math.random().toString(36).slice(2, 8)}`;
      const item: UploadItem = {
        id: `${Date.now()}_0`,
        file,
        loaded: 0,
        total: file.size > 0 ? file.size : null,
        percentage: file.size > 0 ? 0 : null,
        state: 'uploading',
        error: null,
        attemptId: initialAttemptId,
        attemptCount: 1,
        retryable: true,
      };

      setUploadItems([item]);
      setUploading(true);
      setUploadProgressText(`Uploading "${file.name}"...`);

      try {
        const testDelay = typeof window !== 'undefined' ? (window as any).__ZEZ_TEST_DELAY_SECONDS__ : undefined;
        const testFailCode = typeof window !== 'undefined' ? (window as any).__ZEZ_TEST_FAILURE_CODE__ : undefined;
        const testFailReg = typeof window !== 'undefined' ? (window as any).__ZEZ_TEST_FAIL_REGISTRATION__ : undefined;
        const testNetErr = typeof window !== 'undefined' ? (window as any).__ZEZ_TEST_NETWORK_ERROR__ : undefined;
        const asset = await uploadMediaFile('all', file, false, true, {
          signal: controller.signal,
          testDelaySeconds: testDelay,
          testFailureCode: testFailCode,
          testFailRegistration: testFailReg,
          testNetworkError: testNetErr,
          attemptId: initialAttemptId,
          attemptCount: 1,
          onProgress: (p: UploadProgressInfo) => {
            if (typeof window !== 'undefined') {
              (window as any).__ZEZ_LAST_PROGRESS__ = p;
            }
            if (currentRunIdRef.current !== runId) return;
            setUploadItems((prev) =>
              prev.map((it) =>
                it.file === file
                  ? {
                      ...it,
                      loaded: p.loaded,
                      total: p.total,
                      percentage: p.percentage,
                      state: p.state,
                      error: p.error,
                      mediaAsset: p.mediaAsset,
                      attemptId: p.attemptId ?? it.attemptId,
                      attemptCount: p.attemptCount ?? it.attemptCount,
                      retryable: p.retryable ?? it.retryable,
                    }
                  : it
              )
            );
            if (p.state === 'processing') {
              setUploadProgressText(`Processing "${file.name}" on server...`);
            } else if (p.percentage !== null) {
              setUploadProgressText(`Uploading "${file.name}" (${p.percentage.toFixed(1)}%)...`);
            }
          },
        });

        if (currentRunIdRef.current !== runId) return;
        setUploadItems((prev) =>
          prev.map((it) =>
            it.file === file
              ? {
                  ...it,
                  state: 'completed',
                  loaded: Math.max(it.loaded, it.total ?? file.size),
                  percentage: 100,
                  mediaAsset: asset,
                  retryable: false,
                }
              : it
          )
        );
        setUploadProgressText('Video indexed successfully!');
        await loadVideos();
        // Auto-open video dashboard for single video upload
        onOpenDashboard(asset);
      } catch (err: any) {
        if (currentRunIdRef.current !== runId) return;
        const isAbort = controller.signal.aborted || err.code === 'ABORTED';
        const retryable = isAbort ? true : isUploadRetryable(err.status ?? null, err.code);
        setUploadItems((prev) =>
          prev.map((it) =>
            it.file === file
              ? {
                  ...it,
                  state: isAbort ? 'cancelled' : 'failed',
                  error: isAbort ? 'Upload cancelled' : (err.message || 'Upload failed'),
                  retryable,
                }
              : it
          )
        );
        setUploadError(isAbort ? 'Upload cancelled.' : (err.message || 'Failed to upload video. Please try again.'));
      } finally {
        if (currentRunIdRef.current === runId) {
          setUploading(false);
          setTimeout(() => setUploadProgressText(''), 3000);
        }
      }
      return;
    }

    // Multiple video batch upload flow (multipart batch request with accurate aggregate progress)
    const initialItems: UploadItem[] = files.map((file, idx) => ({
      id: `${Date.now()}_${idx}`,
      file,
      loaded: 0,
      total: file.size > 0 ? file.size : null,
      percentage: file.size > 0 ? 0 : null,
      state: 'queued',
      error: null,
      attemptId: `att_${Date.now()}_${idx}_${Math.random().toString(36).slice(2, 8)}`,
      attemptCount: 1,
      retryable: true,
    }));

    setUploadItems(initialItems);
    setUploading(true);
    setUploadProgressText(`Uploading ${files.length} videos into media library...`);

    try {
      const testDelay = typeof window !== 'undefined' ? (window as any).__ZEZ_TEST_DELAY_SECONDS__ : undefined;
      const testFailCode = typeof window !== 'undefined' ? (window as any).__ZEZ_TEST_FAILURE_CODE__ : undefined;
      const testFailReg = typeof window !== 'undefined' ? (window as any).__ZEZ_TEST_FAIL_REGISTRATION__ : undefined;
      const batchRes = await uploadMediaBatch('all', files, false, true, {
        signal: controller.signal,
        testDelaySeconds: testDelay,
        testFailureCode: testFailCode,
        testFailRegistration: testFailReg,
        onProgress: (p: UploadProgressInfo) => {
          if (typeof window !== 'undefined') {
            (window as any).__ZEZ_LAST_PROGRESS__ = p;
          }
          if (currentRunIdRef.current !== runId) return;
          setUploadItems((prev) =>
            prev.map((it) => ({
              ...it,
              state: p.state === 'processing' ? 'processing' : 'uploading',
            }))
          );
          if (p.state === 'processing') {
            setUploadProgressText(`Processing ${files.length} videos on server...`);
          } else if (p.percentage !== null) {
            setUploadProgressText(`Uploading ${files.length} videos (${p.percentage.toFixed(1)}%)...`);
          }
        },
      });

      if (currentRunIdRef.current !== runId) return;

      setUploadItems((prev) =>
        prev.map((it) => {
          const resItem = batchRes.items.find((bi) => bi.filename === it.file.name);
          if (resItem) {
            const retryable = resItem.success ? false : isUploadRetryable(null, resItem.error_code);
            return {
              ...it,
              state: resItem.success ? 'completed' : 'failed',
              error: resItem.success ? null : (resItem.error || 'Failed'),
              mediaAsset: resItem.asset || null,
              loaded: it.total ?? it.file.size,
              percentage: resItem.success ? 100 : it.percentage,
              retryable,
            };
          }
          return { ...it, state: 'completed', loaded: it.total ?? it.file.size, percentage: 100, retryable: false };
        })
      );

      await loadVideos();

      if (batchRes.failed > 0) {
        const failedItems = batchRes.items.filter((item) => !item.success);
        const errDetails = failedItems
          .map((item) => `"${item.filename}": ${item.error || 'Failed'}`)
          .join(', ');
        setUploadError(
          `Batch completed: ${batchRes.succeeded} uploaded, ${batchRes.failed} failed (${errDetails}).`
        );
      } else {
        setUploadProgressText(`Successfully uploaded all ${batchRes.succeeded} videos!`);
      }
    } catch (err: any) {
      if (currentRunIdRef.current !== runId) return;
      const isAbort = controller.signal.aborted || err.code === 'ABORTED';
      const retryable = isAbort ? true : isUploadRetryable(err.status ?? null, err.code);
      setUploadItems((prev) =>
        prev.map((it) => ({
          ...it,
          state: isAbort ? 'cancelled' : 'failed',
          error: isAbort ? 'Upload cancelled' : (err.message || 'Batch upload failed'),
          retryable,
        }))
      );
      setUploadError(isAbort ? 'Upload cancelled.' : (err.message || 'Batch upload failed. Please try again.'));
    } finally {
      if (currentRunIdRef.current === runId) {
        setUploading(false);
        setTimeout(() => setUploadProgressText(''), 3500);
      }
    }
  };

  const handleRetryItem = async (itemId: string) => {
    // Duplicate submission guard: if already uploading or completed, do nothing
    const targetItem = uploadItems.find((it) => it.id === itemId);
    if (!targetItem) return;
    if (
      targetItem.state === 'uploading' ||
      targetItem.state === 'retrying' ||
      targetItem.state === 'processing' ||
      targetItem.state === 'completed'
    ) {
      return;
    }

    // Check if the in-memory File object is present
    if (!targetItem.file || !(targetItem.file instanceof File)) {
      setUploadItems((prev) =>
        prev.map((it) =>
          it.id === itemId
            ? {
                ...it,
                state: 'failed',
                error: 'File reference was lost on page reload. Please re-select the file.',
                retryable: false,
              }
            : it
        )
      );
      return;
    }

    const nextAttemptCount = (targetItem.attemptCount || 1) + 1;
    const nextAttemptId = `att_${Date.now()}_retry_${Math.random().toString(36).slice(2, 8)}`;
    const controller = new AbortController();
    abortControllerRef.current = controller;
    const runId = Symbol();
    currentRunIdRef.current = runId;

    setUploadItems((prev) =>
      prev.map((it) =>
        it.id === itemId
          ? {
              ...it,
              state: 'retrying',
              loaded: 0,
              percentage: 0,
              error: null,
              attemptId: nextAttemptId,
              attemptCount: nextAttemptCount,
              retryable: true,
            }
          : it
      )
    );
    setUploading(true);
    setUploadProgressText(`Retrying upload for "${targetItem.file.name}" (Attempt ${nextAttemptCount})...`);

    try {
      const testDelay = typeof window !== 'undefined' ? (window as any).__ZEZ_TEST_DELAY_SECONDS__ : undefined;
      const testFailCode = typeof window !== 'undefined' ? (window as any).__ZEZ_TEST_FAILURE_CODE__ : undefined;
      const testFailReg = typeof window !== 'undefined' ? (window as any).__ZEZ_TEST_FAIL_REGISTRATION__ : undefined;
      const testNetErr = typeof window !== 'undefined' ? (window as any).__ZEZ_TEST_NETWORK_ERROR__ : undefined;
      const asset = await uploadMediaFile('all', targetItem.file, false, true, {
        signal: controller.signal,
        testDelaySeconds: testDelay,
        testFailureCode: testFailCode,
        testFailRegistration: testFailReg,
        testNetworkError: testNetErr,
        attemptId: nextAttemptId,
        attemptCount: nextAttemptCount,
        onProgress: (p: UploadProgressInfo) => {
          if (typeof window !== 'undefined') {
            (window as any).__ZEZ_LAST_PROGRESS__ = p;
          }
          if (currentRunIdRef.current !== runId) return;
          setUploadItems((prev) =>
            prev.map((it) =>
              it.id === itemId
                ? {
                    ...it,
                    loaded: p.loaded,
                    total: p.total,
                    percentage: p.percentage,
                    state: p.state,
                    error: p.error,
                    mediaAsset: p.mediaAsset,
                    retryable: p.retryable ?? it.retryable,
                  }
                : it
            )
          );
          if (p.state === 'processing') {
            setUploadProgressText(`Processing "${targetItem.file.name}" on server...`);
          } else if (p.percentage !== null) {
            setUploadProgressText(`Uploading "${targetItem.file.name}" (${p.percentage.toFixed(1)}%)...`);
          }
        },
      });

      if (currentRunIdRef.current !== runId) return;
      setUploadItems((prev) =>
        prev.map((it) =>
          it.id === itemId
            ? {
                ...it,
                state: 'completed',
                loaded: Math.max(it.loaded, it.total ?? targetItem.file.size),
                percentage: 100,
                mediaAsset: asset,
                retryable: false,
              }
            : it
        )
      );
      setUploadProgressText('Video indexed successfully!');
      await loadVideos();
      if (uploadItems.length === 1) {
        onOpenDashboard(asset);
      }
    } catch (err: any) {
      if (currentRunIdRef.current !== runId) return;
      const isAbort = controller.signal.aborted || err.code === 'ABORTED';
      const retryable = isAbort ? true : isUploadRetryable(err.status ?? null, err.code);
      setUploadItems((prev) =>
        prev.map((it) =>
          it.id === itemId
            ? {
                ...it,
                state: isAbort ? 'cancelled' : 'failed',
                error: isAbort ? 'Upload cancelled' : (err.message || 'Upload failed'),
                retryable,
              }
            : it
        )
      );
      setUploadError(isAbort ? 'Upload cancelled.' : (err.message || 'Failed to upload video. Please try again.'));
    } finally {
      if (currentRunIdRef.current === runId) {
        setUploading(false);
        setTimeout(() => setUploadProgressText(''), 3000);
      }
    }
  };

  const handleDrop = async (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);

    const files = Array.from(e.dataTransfer.files);
    if (files.length === 0) return;
    await uploadFiles(files);
  };

  const handleFileSelect = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files ? Array.from(e.target.files) : [];
    if (files.length === 0) return;
    await uploadFiles(files);
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const handleInitiateDelete = (asset: MediaAssetItem) => {
    setAssetPendingDelete(asset);
    setDeleteConflictError(null);
  };

  const handleConfirmDelete = async (forceWithExports = false) => {
    if (!assetPendingDelete) return;
    setIsDeleting(true);
    try {
      await deleteMediaAssetGlobal(assetPendingDelete.id, false, forceWithExports);
      setAssetPendingDelete(null);
      setDeleteConflictError(null);
      await loadVideos();
    } catch (err: any) {
      setDeleteConflictError(err.message || 'Failed to delete asset.');
    } finally {
      setIsDeleting(false);
    }
  };

  const handleRefreshMetadata = async (asset: MediaAssetItem) => {
    setIsRefreshingMetadata(true);
    try {
      const updated = await refreshMediaMetadata(asset.id);
      setSelectedAssetForDetail(updated);
      setVideos((prev) => prev.map((v) => (v.id === updated.id ? updated : v)));
    } catch (err: any) {
      notifyToast(`Metadata refresh failed: ${err.message || 'Unknown error'}`, 'error', 'Refresh Failed');
    } finally {
      setIsRefreshingMetadata(false);
    }
  };

  const handleRegenerateThumbnail = async (asset: MediaAssetItem) => {
    setIsRegeneratingThumb(true);
    try {
      const updated = await regenerateThumbnailGlobal(asset.id);
      setThumbVersion(Date.now());
      setSelectedAssetForDetail(updated);
      setVideos((prev) => prev.map((v) => (v.id === updated.id ? updated : v)));
    } catch (err: any) {
      notifyToast(`Thumbnail generation failed: ${err.message || 'Unknown error'}`, 'error', 'Thumbnail Error');
    } finally {
      setIsRegeneratingThumb(false);
    }
  };

  const handleResetFilters = () => {
    setSearchQuery('');
    setDebouncedSearch('');
    setResolutionFilter('all');
    setFormatFilter('all');
    setCodecFilter('all');
    setAnalysisFilter('all');
    setIntegrityFilter('all');
    setSortBy('created_at');
    setSortOrder('desc');
    setPage(1);
  };

  const hasActiveFilters =
    searchQuery.trim() !== '' ||
    resolutionFilter !== 'all' ||
    formatFilter !== 'all' ||
    codecFilter !== 'all' ||
    analysisFilter !== 'all' ||
    integrityFilter !== 'all' ||
    sortBy !== 'created_at' ||
    sortOrder !== 'desc';

  const libraryMetrics = useMemo(() => {
    const analyzedCount = videos.filter((v) => v.analysis_status === 'completed').length;
    const totalDur = videos.reduce((acc, v) => acc + (v.duration_seconds || 0), 0);
    return {
      analyzedCount,
      totalDurLabel: formatCompactDuration(totalDur),
    };
  }, [videos]);

  const toggleAssetSelection = (assetId: string) => {
    setSelectedAssetIds((prev) =>
      prev.includes(assetId) ? prev.filter((id) => id !== assetId) : [...prev, assetId]
    );
  };

  return (
    <div className="p-6 max-w-7xl mx-auto space-y-6">
      {/* Studio Hub Hero Header Banner */}
      <div className="rounded-2xl bg-surface border border-border p-5 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)] flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="space-y-1.5 min-w-0">
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-canvas-subtle border border-border text-indigo-600 dark:text-indigo-400 flex items-center justify-center shrink-0">
              <Sparkles className="w-4 h-4" />
            </div>
            <h1 className="text-xl font-semibold text-text-primary tracking-tight">
              Short Video Generator
            </h1>
            <Tooltip content="33 Creative Styles & batch AI rendering ready" side="bottom">
              <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-emerald-500/10 border border-emerald-500/30 text-[11px] font-medium text-emerald-700 dark:text-emerald-300 cursor-default">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-600 dark:bg-emerald-400" />
                33 Styles
              </span>
            </Tooltip>
          </div>
          <p className="text-xs text-text-muted">Central video library</p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <div className="hidden sm:flex items-center gap-3 px-3 py-1.5 rounded-xl bg-canvas-subtle border border-border text-xs">
            <Tooltip content="Total source videos in library" side="bottom">
              <div className="flex items-center gap-1.5 cursor-default">
                <Film className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400" />
                <span className="font-mono tabular-nums font-semibold text-text-primary">{totalCount}</span>
              </div>
            </Tooltip>
            <span className="w-px h-3.5 bg-border" />
            <Tooltip content="Videos fully analyzed with Whisper & scene cuts" side="bottom">
              <div className="flex items-center gap-1.5 cursor-default">
                <Check className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                <span className="font-mono tabular-nums font-semibold text-text-primary">{libraryMetrics.analyzedCount}</span>
              </div>
            </Tooltip>
            <span className="w-px h-3.5 bg-border" />
            <Tooltip content="Total footage duration" side="bottom">
              <div className="flex items-center gap-1.5 cursor-default">
                <Clock className="w-3.5 h-3.5 text-sky-600 dark:text-sky-400" />
                <span className="font-mono tabular-nums font-semibold text-text-primary">{libraryMetrics.totalDurLabel}</span>
              </div>
            </Tooltip>
          </div>

          {onOpenMultiVideoStudio && selectedAssetIds.length > 0 && (
            <Tooltip content="Open selected videos together in Multi-Video Studio" side="bottom">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => onOpenMultiVideoStudio(selectedAssetIds)}
                leftIcon={<Layers className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400" />}
              >
                Combine ({selectedAssetIds.length})
              </Button>
            </Tooltip>
          )}
          <Tooltip content="Refresh video library" side="bottom">
            <Button
              variant="outline"
              size="sm"
              onClick={loadVideos}
              isLoading={loading}
              aria-label="Refresh"
              leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
            >
              Refresh
            </Button>
          </Tooltip>
          <Button
            variant="primary"
            size="sm"
            isLoading={uploading}
            onClick={() => fileInputRef.current?.click()}
            leftIcon={<Upload className="w-3.5 h-3.5" />}
          >
            {uploading ? 'Uploading...' : 'Upload Video'}
          </Button>
          <input
            ref={fileInputRef}
            type="file"
            accept="video/*,.mp4,.mov,.mkv,.avi,.webm"
            multiple
            className="hidden"
            onChange={handleFileSelect}
          />
        </div>
      </div>

      {fetchError && (
        <div className="p-3 bg-red-500/10 border border-red-500/30 rounded-lg text-xs text-red-400 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{fetchError}</span>
          </div>
          <Button size="sm" variant="ghost" onClick={loadVideos}>Retry</Button>
        </div>
      )}

      {/* Real Byte-Accurate Upload Progress Panel */}
      {uploadItems.length > 0 && (
        <UploadProgressPanel
          items={uploadItems}
          isUploading={uploading}
          onCancel={handleCancelUpload}
          onDismiss={() => setUploadItems([])}
          onRetryItem={handleRetryItem}
        />
      )}

      {/* Direct Video Ingestion Drop Zone */}
      <div
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        className={`relative border border-dashed rounded-2xl p-5 sm:p-6 transition-[border-color,background-color] duration-150 text-center overflow-hidden ${
          isDragging
            ? 'border-indigo-500 bg-indigo-500/10'
            : 'border-border bg-surface hover:border-indigo-500/60 hover:bg-surface-hover/30'
        }`}
      >
        {uploading ? (
          <div className="py-6 flex flex-col items-center justify-center space-y-3 max-w-md mx-auto">
            <Loader2 className="w-6 h-6 text-indigo-600 dark:text-indigo-400 animate-spin" />
            <div className="space-y-1.5 w-full">
              <p className="text-sm font-medium text-text-primary">{uploadProgressText || 'Uploading...'}</p>
              {(() => {
                const tot = uploadItems.reduce((s, it) => s + (it.total ?? it.file.size ?? 0), 0);
                const lod = uploadItems.reduce((s, it) => s + Math.min(it.total ?? it.file.size ?? it.loaded, it.loaded), 0);
                const pct = tot > 0 ? Math.min(100, Math.round((lod / tot) * 1000) / 10) : 0;
                const remMb = Math.max(0, (tot - lod) / (1024 * 1024));
                return (
                  <>
                    <div className="w-full h-2.5 rounded-full bg-surface-hover overflow-hidden border border-border">
                      <div
                        className="h-full bg-indigo-600 dark:bg-indigo-500 transition-[width] duration-150 rounded-full"
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                    <p className="text-xs font-mono tabular-nums text-text-secondary">
                      {pct.toFixed(1)}% completed • {remMb.toFixed(1)} MB left
                    </p>
                  </>
                );
              })()}
              <p className="text-xs text-text-muted">
                Extracting metadata, creating proxy, and registering into video dashboard...
              </p>
            </div>
          </div>
        ) : (
          <div className="py-1 sm:py-2 flex flex-col sm:flex-row items-center justify-between gap-4 px-2">
            <div className="flex items-center gap-3.5 text-left">
              <div className="w-11 h-11 rounded-xl bg-canvas-subtle border border-border text-indigo-600 dark:text-indigo-400 flex items-center justify-center shrink-0">
                <Upload className="w-5 h-5" />
              </div>
              <div>
                <p className="text-sm font-medium text-text-primary">
                  Drop video here or{' '}
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    className="text-indigo-600 dark:text-indigo-400 underline underline-offset-2 hover:opacity-80 font-medium"
                  >
                    browse
                  </button>
                </p>
                <p className="text-[11px] text-text-muted font-mono">
                  MP4 · MOV · MKV · WebM
                </p>
              </div>
            </div>
            <div className="flex flex-wrap items-center justify-center gap-1.5 text-[11px] font-mono text-text-secondary">
              <Tooltip content="Automatic Whisper transcription & scene cut detection" side="top">
                <span className="px-2.5 py-1 rounded-lg bg-canvas-subtle border border-border flex items-center gap-1.5 cursor-default">
                  <AudioLines className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                  AI Ready
                </span>
              </Tooltip>
              <Tooltip content="33 Creative Styles & batch short generation" side="top">
                <span className="px-2.5 py-1 rounded-lg bg-canvas-subtle border border-border flex items-center gap-1.5 cursor-default">
                  <Wand2 className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400" />
                  33 Styles
                </span>
              </Tooltip>
              <Tooltip content="Supports vertical 9:16, square 1:1, and landscape 16:9 exports" side="top">
                <span className="px-2.5 py-1 rounded-lg bg-canvas-subtle border border-border cursor-default">
                  9:16 · 1:1 · 16:9
                </span>
              </Tooltip>
            </div>
          </div>
        )}

        {uploadError && (
          <div className="mt-3 p-2.5 bg-red-500/10 border border-red-500/30 rounded-lg text-xs text-red-700 dark:text-red-400 flex items-center justify-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{uploadError}</span>
          </div>
        )}
      </div>

      {/* Video Search & Filtering Bar (Linear / Frame.io single-row toolbar) */}
      <FilterBar
        data-testid="library-filter-bar"
        searchValue={searchQuery}
        onSearchChange={(val) => {
          setSearchQuery(val);
          setPage(1);
        }}
        searchPlaceholder="Search by title, filename, or ID"
        filterGroups={[
          {
            id: 'resolution',
            label: 'Resolution',
            value: resolutionFilter,
            onChange: (v) => {
              setResolutionFilter(v);
              setPage(1);
            },
            options: [
              { value: 'all', label: 'All Resolutions' },
              { value: '4k', label: '4K (2160p)' },
              { value: '1440p', label: '1440p' },
              { value: '1080p', label: '1080p (Full HD)' },
              { value: '720p', label: '720p (HD)' },
              { value: '480p', label: '480p (SD)' },
              { value: '360p', label: '360p' },
            ],
          },
          {
            id: 'format',
            label: 'Format',
            value: formatFilter,
            onChange: (v) => {
              setFormatFilter(v);
              setPage(1);
            },
            options: [
              { value: 'all', label: 'All Formats' },
              { value: 'mp4', label: 'MP4' },
              { value: 'mkv', label: 'MKV' },
              { value: 'mov', label: 'MOV' },
              { value: 'webm', label: 'WebM' },
            ],
          },
          {
            id: 'codec',
            label: 'Video Codec',
            value: codecFilter,
            onChange: (v) => {
              setCodecFilter(v);
              setPage(1);
            },
            options: [
              { value: 'all', label: 'All Codecs' },
              { value: 'h264', label: 'H.264 / AVC' },
              { value: 'hevc', label: 'HEVC / H.265' },
              { value: 'vp9', label: 'VP9' },
              { value: 'av1', label: 'AV1' },
            ],
          },
          {
            id: 'analysis',
            label: 'Analysis',
            value: analysisFilter,
            onChange: (v) => {
              setAnalysisFilter(v);
              setPage(1);
            },
            options: [
              { value: 'all', label: 'All' },
              { value: 'completed', label: 'Completed' },
              { value: 'processing', label: 'Processing' },
              { value: 'none', label: 'Not Started' },
              { value: 'failed', label: 'Failed' },
            ],
          },
          {
            id: 'integrity',
            label: 'Integrity',
            value: integrityFilter,
            onChange: (v) => {
              setIntegrityFilter(v);
              setPage(1);
            },
            options: [
              { value: 'all', label: 'All' },
              { value: 'verified', label: 'Verified' },
              { value: 'online', label: 'Online' },
              { value: 'missing', label: 'Missing' },
              { value: 'corrupted', label: 'Corrupted' },
            ],
          },
        ]}
        sort={{
          value: `${sortBy}:${sortOrder}`,
          onChange: (val) => {
            const [sb, so] = val.split(':');
            setSortBy(sb);
            setSortOrder(so as any);
            setPage(1);
          },
          options: [
            { value: 'created_at:desc', label: 'Newest' },
            { value: 'created_at:asc', label: 'Oldest' },
            { value: 'original_filename:asc', label: 'Name A–Z' },
            { value: 'original_filename:desc', label: 'Name Z–A' },
            { value: 'file_size_bytes:desc', label: 'Largest' },
            { value: 'file_size_bytes:asc', label: 'Smallest' },
            { value: 'duration_seconds:desc', label: 'Longest' },
            { value: 'duration_seconds:asc', label: 'Shortest' },
            { value: 'resolution:desc', label: 'Highest Res' },
          ],
        }}
        viewMode={{
          value: viewMode,
          onChange: setViewMode,
        }}
        resultCount={loading ? 'Loading…' : `${videos.length} / ${totalCount}`}
        onResetAll={handleResetFilters}
        rightSlot={
          <Button
            size="sm"
            variant="outline"
            onClick={handleCheckReconnectedDrives}
            isLoading={isReconcilingDrives}
            leftIcon={<HardDrive className="w-3.5 h-3.5 text-text-muted" />}
            title="Scan drives to automatically reconnect missing media files"
            className="h-9"
          >
            Check Drives
          </Button>
        }
      />

      {/* Reconnect Drives Feedback Toast */}
      {reconcileToast && (
        <div className="p-3 bg-indigo-500/10 border border-indigo-500/30 rounded-xl text-xs text-indigo-700 dark:text-indigo-300 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <HardDrive className="w-4 h-4 text-indigo-600 dark:text-indigo-400 shrink-0" />
            <span>{reconcileToast}</span>
          </div>
          <button onClick={() => setReconcileToast(null)} className="hover:text-text-primary text-text-muted">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Videos List / Grid */}
      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {[1, 2, 3, 4, 5, 6].map((i) => (
            <Card key={i} className="p-4 space-y-3">
              <Skeleton className="h-40 w-full rounded-xl" />
              <Skeleton className="h-4 w-3/4 rounded" />
              <Skeleton className="h-3 w-1/2 rounded" />
            </Card>
          ))}
        </div>
      ) : videos.length === 0 ? (
        <EmptyState
          icon={<Video className="w-10 h-10 text-text-muted" />}
          title={hasActiveFilters ? 'No matching videos found' : 'No videos in your library yet'}
          description={
            hasActiveFilters
              ? 'Try adjusting your search query or relaxing your filter selections.'
              : 'Upload or drop a video file above to start analyzing interesting moments and generating shorts.'
          }
          actionText={hasActiveFilters ? 'Reset Filters' : 'Upload First Video'}
          onAction={hasActiveFilters ? handleResetFilters : () => fileInputRef.current?.click()}
        />
      ) : viewMode === 'grid' ? (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5">
          {videos.map((video) => {
            const thumbUrl = `${getGlobalThumbnailUrl(video.id)}?v=${thumbVersion}`;
            const title = (video.metadata?.title as string) || video.original_filename;
            const resLabel = video.resolution_label || (video.width && video.height ? `${video.width}x${video.height}` : null);
            const containerFmt = video.container_format?.toUpperCase() || video.file_extension?.replace('.', '').toUpperCase();
            const isChecked = selectedAssetIds.includes(video.id);

            return (
              <Card
                key={video.id}
                className={`group min-w-0 overflow-hidden rounded-xl bg-surface hover:bg-surface-hover/50 transition-colors duration-150 flex flex-col justify-between ${
                  isChecked ? 'border-indigo-500 ring-1 ring-indigo-500/40' : 'border-border hover:border-border-focus'
                }`}
              >
                <div>
                  {/* Thumbnail / Video Header */}
                  <div
                    className="relative aspect-video bg-canvas-subtle overflow-hidden cursor-pointer"
                    onClick={() => setSelectedAssetForDetail(video)}
                  >
                    {/* Multi-select checkbox when multi-video studio available */}
                    {onOpenMultiVideoStudio && video.media_type === 'video' && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          toggleAssetSelection(video.id);
                        }}
                        aria-label={`Select ${title} for multi-video studio`}
                        className={`absolute bottom-2 left-2 z-20 w-5 h-5 rounded border flex items-center justify-center transition-colors ${
                          isChecked
                            ? 'bg-indigo-600 border-indigo-400 text-white'
                            : 'bg-black/75 border-white/50 text-transparent opacity-80 group-hover:opacity-100 hover:border-indigo-400'
                        }`}
                      >
                        <Check className="w-3 h-3" />
                      </button>
                    )}

                    {/* Fallback placeholder revealed only if thumbnail fails/missing */}
                    <div className="absolute inset-0 z-0 flex flex-col items-center justify-center bg-canvas-subtle text-text-muted pointer-events-none">
                      {video.media_type === 'audio' ? (
                        <Music className="w-8 h-8 opacity-75 text-indigo-600 dark:text-indigo-400" />
                      ) : (
                        <Film className="w-8 h-8 opacity-50" />
                      )}
                    </div>

                    <img
                      src={thumbUrl}
                      alt={video.original_filename}
                      className="relative z-10 w-full h-full object-cover bg-canvas-subtle"
                      onError={(e) => {
                        (e.target as HTMLElement).style.display = 'none';
                      }}
                    />

                    {/* Missing file overlay on thumbnail */}
                    {video.availability_status === 'missing' && (
                      <div className="absolute inset-0 bg-black/80 flex flex-col items-center justify-center p-3 text-center space-y-1.5 z-10">
                        <AlertTriangle className="w-8 h-8 text-amber-400" />
                        <span className="text-xs font-bold text-amber-300 font-mono tracking-wider">
                          FILE MISSING
                        </span>
                        <span className="text-[10px] text-white/75">Click to inspect or relink</span>
                      </div>
                    )}

                    {/* Hover Play / Inspect overlay (Frame.io calm scrim) */}
                    <div className="absolute inset-0 z-10 bg-black/35 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center pointer-events-none">
                      <div className="w-10 h-10 rounded-full bg-white/90 text-black flex items-center justify-center shadow-md">
                        <Play className="w-4 h-4 ml-0.5 fill-current" />
                      </div>
                    </div>

                    {/* Quiet duration stamp */}
                    <div className="absolute bottom-2 right-2 z-20 px-1.5 py-0.5 rounded bg-black/75 font-mono tabular-nums text-[10px] text-white">
                      {formatDuration(video.duration_seconds)}
                    </div>

                    {/* Subtle top-left status dot (only when noteworthy) */}
                    {video.analysis_status === 'processing' && (
                      <div className="absolute top-2 left-2 z-20 px-2 py-0.5 rounded bg-black/75 text-[10px] font-medium text-white inline-flex items-center gap-1.5">
                        <span className="w-1.5 h-1.5 rounded-full bg-indigo-400" />
                        Analyzing
                      </div>
                    )}
                    {video.integrity_status === 'corrupted' && (
                      <div className="absolute top-2 left-2 z-20 px-2 py-0.5 rounded bg-red-600/90 text-[10px] font-medium text-white">
                        Corrupted
                      </div>
                    )}
                  </div>

                  {/* Calm 2-line Frame.io metadata block */}
                  <div className="px-3.5 py-2.5 space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <Tooltip content={video.original_filename} side="top" className="min-w-0 flex-1">
                        <h3
                          className="text-[13px] font-medium text-text-primary truncate cursor-pointer"
                          onClick={() => setSelectedAssetForDetail(video)}
                        >
                          {title}
                        </h3>
                      </Tooltip>
                      {video.reference_count && video.reference_count > 1 && (
                        <span className="text-[10px] font-mono text-text-muted shrink-0">
                          Shared ({video.reference_count})
                        </span>
                      )}
                    </div>

                    <div className="flex items-center gap-1.5 text-[11px] font-mono tabular-nums text-text-muted truncate">
                      {resLabel && <span>{resLabel}</span>}
                      {resLabel && <span>·</span>}
                      <span>{formatBytes(video.file_size_bytes)}</span>
                      {video.video_codec && (
                        <>
                          <span>·</span>
                          <span>{video.video_codec}</span>
                        </>
                      )}
                      {containerFmt && (
                        <>
                          <span>·</span>
                          <span>{containerFmt}</span>
                        </>
                      )}
                      {video.fps && (
                        <>
                          <span>·</span>
                          <span>{Math.round(video.fps)}fps</span>
                        </>
                      )}
                      {video.analysis_status === 'completed' && (
                        <span className="ml-auto w-1.5 h-1.5 rounded-full bg-emerald-500 shrink-0" title="AI analysis completed" />
                      )}
                    </div>
                  </div>
                </div>

                {/* Card Actions (Icon + Hover Tooltip) */}
                <div className="px-3.5 py-2.5 bg-canvas-subtle/60 border-t border-border/60 flex items-center justify-between gap-2">
                  {video.availability_status === 'missing' ? (
                    <Button
                      variant="outline"
                      size="sm"
                      className="flex-1 text-amber-700 dark:text-amber-400 border-amber-500/30 hover:bg-amber-500/10"
                      onClick={() => setRelinkTargetAsset(video)}
                      leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
                    >
                      Relink File
                    </Button>
                  ) : (
                    <Button
                      variant="primary"
                      size="sm"
                      className="flex-1"
                      aria-label="Open Video Dashboard"
                      onClick={() => onOpenDashboard(video)}
                      leftIcon={<Play className="w-3.5 h-3.5 fill-current" />}
                    >
                      Open Studio
                    </Button>
                  )}
                  {video.availability_status === 'missing' && (
                    <Tooltip content="Open Video Dashboard (Metadata & Scripts)" side="top">
                      <Button
                        variant="ghost"
                        size="sm"
                        className="text-text-muted hover:text-text-primary p-2"
                        aria-label="Open Video Dashboard (Metadata & Scripts)"
                        onClick={() => onOpenDashboard(video)}
                      >
                        <Film className="w-4 h-4" />
                      </Button>
                    </Tooltip>
                  )}
                  <Tooltip content="Inspect Technical Specs" side="top">
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-text-muted hover:text-text-primary p-2"
                      title="Inspect Technical Specs"
                      aria-label="Inspect Technical Specs"
                      onClick={() => setSelectedAssetForDetail(video)}
                    >
                      <Info className="w-4 h-4" />
                    </Button>
                  </Tooltip>
                  <Tooltip content="Delete Video" side="top">
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-text-muted hover:text-red-600 dark:hover:text-red-400 hover:bg-red-500/10 p-2"
                      title="Delete Video"
                      aria-label="Delete Video"
                      onClick={() => handleInitiateDelete(video)}
                    >
                      <Trash2 className="w-4 h-4" />
                    </Button>
                  </Tooltip>
                </div>
              </Card>
            );
          })}
        </div>
      ) : (
        /* List View */
        <div className="space-y-2">
          {videos.map((video) => {
            const title = (video.metadata?.title as string) || video.original_filename;
            const resLabel = video.resolution_label || (video.width && video.height ? `${video.width}x${video.height}` : null);
            return (
              <div
                key={video.id}
                className="p-3 bg-surface border border-border rounded-xl flex items-center justify-between gap-4 hover:border-border-focus hover:bg-surface-hover transition"
              >
                <div
                  className="flex items-center gap-3 cursor-pointer min-w-0 flex-1"
                  onClick={() => setSelectedAssetForDetail(video)}
                >
                  <div className="w-20 h-12 bg-canvas-subtle rounded-lg overflow-hidden shrink-0 relative">
                    <img
                      src={`${getGlobalThumbnailUrl(video.id)}?v=${thumbVersion}`}
                      alt=""
                      className="w-full h-full object-cover"
                      onError={(e) => {
                        (e.target as HTMLElement).style.display = 'none';
                      }}
                    />
                    {video.availability_status === 'missing' && (
                      <div className="absolute inset-0 bg-black/75 flex items-center justify-center">
                        <AlertTriangle className="w-4 h-4 text-amber-400" />
                      </div>
                    )}
                    <span className="absolute bottom-1 right-1 px-1 text-[9px] font-mono bg-black/80 rounded text-white">
                      {formatDuration(video.duration_seconds)}
                    </span>
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <p className="text-xs font-semibold text-text-primary truncate">
                        {title}
                      </p>
                      {video.availability_status === 'missing' && (
                        <span className="px-1.5 py-0.5 rounded bg-amber-500/20 border border-amber-500/40 text-[9px] font-mono text-amber-700 dark:text-amber-300 font-bold">
                          MISSING FILE
                        </span>
                      )}
                      {resLabel && (
                        <span className="px-1.5 py-0.5 rounded bg-black/70 text-[9px] font-mono text-white/90">
                          {resLabel}
                        </span>
                      )}
                      {video.reference_count && video.reference_count > 1 && (
                        <span className="px-1.5 py-0.2 rounded bg-blue-500/20 border border-blue-500/40 text-[9px] font-mono text-blue-300">
                          Shared ({video.reference_count})
                        </span>
                      )}
                    </div>
                    <p className="text-[10px] text-text-muted font-mono truncate mt-0.5">
                      {video.original_filename} • {formatBytes(video.file_size_bytes)} • {video.video_codec || 'H.264'}
                      {video.fps ? ` • ${Math.round(video.fps)}fps` : ''}
                      {video.integrity_status ? ` • ${video.integrity_status}` : ''}
                    </p>
                  </div>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  {video.availability_status === 'missing' ? (
                    <Button
                      size="sm"
                      variant="outline"
                      className="text-amber-400 border-amber-500/30 hover:bg-amber-500/10"
                      onClick={() => setRelinkTargetAsset(video)}
                      leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
                    >
                      Relink File
                    </Button>
                  ) : (
                    <Button
                      size="sm"
                      variant="primary"
                      onClick={() => onOpenDashboard(video)}
                      leftIcon={<Film className="w-3.5 h-3.5" />}
                    >
                      Open Video Dashboard
                    </Button>
                  )}
                  {video.availability_status === 'missing' && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => onOpenDashboard(video)}
                      title="Open Video Dashboard (Metadata & Scripts)"
                    >
                      <Film className="w-3.5 h-3.5" />
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => setSelectedAssetForDetail(video)}
                    leftIcon={<Info className="w-3.5 h-3.5" />}
                  >
                    Inspect
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => handleInitiateDelete(video)}
                    className="p-1.5 text-text-muted hover:text-red-400 hover:bg-red-500/10 transition"
                    title="Delete Video"
                  >
                    <Trash2 className="w-4 h-4" />
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Pagination Controls */}
      {totalPages > 1 && (
        <div className="flex items-center justify-between border-t border-border pt-4 text-xs text-text-muted">
          <div className="flex items-center gap-2">
            <span>Rows per page:</span>
            <select
              value={pageSize}
              onChange={(e) => {
                setPageSize(Number(e.target.value));
                setPage(1);
              }}
              className="bg-surface border border-border text-text-primary rounded px-2 py-1 focus:outline-none"
            >
              <option value="12">12</option>
              <option value="24">24</option>
              <option value="48">48</option>
            </select>
          </div>

          <div className="flex items-center gap-3">
            <span>
              Page {page} of {totalPages} ({totalCount} total)
            </span>
            <div className="flex items-center gap-1">
              <Button
                variant="outline"
                size="sm"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="p-1.5"
                title="Previous Page"
              >
                <ChevronLeft className="w-4 h-4" />
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="p-1.5"
                title="Next Page"
              >
                <ChevronRight className="w-4 h-4" />
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Media Detail & Playback Inspection Modal */}
      {selectedAssetForDetail && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-sm animate-in fade-in duration-200">
          <div className="bg-surface border border-border rounded-2xl max-w-3xl w-full max-h-[90vh] overflow-y-auto shadow-2xl flex flex-col">
            {/* Modal Header */}
            <div className="p-4 border-b border-border flex items-center justify-between sticky top-0 bg-surface/95 backdrop-blur z-10">
              <div className="min-w-0 pr-4">
                <h2 className="text-sm font-semibold text-text-primary truncate">
                  {selectedAssetForDetail.original_filename}
                </h2>
                <p className="text-[11px] text-text-muted font-mono truncate">
                  ID: {selectedAssetForDetail.id}
                </p>
              </div>
              <button
                onClick={() => setSelectedAssetForDetail(null)}
                className="p-1.5 rounded-lg text-text-muted hover:text-text-primary hover:bg-surface-hover"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Modal Body */}
            <div className="p-6 space-y-6 flex-1">
              {/* HTML5 Native Video Player with HTTP 206 Byte-Range Seeking */}
              {selectedAssetForDetail.availability_status === 'missing' ? (
                <div className="relative aspect-video rounded-xl overflow-hidden bg-black border border-amber-500/30 flex flex-col items-center justify-center p-6 text-center space-y-3 shadow-inner">
                  <div className="w-12 h-12 rounded-full bg-amber-500/10 border border-amber-500/20 flex items-center justify-center text-amber-400">
                    <AlertTriangle className="w-6 h-6" />
                  </div>
                  <div>
                    <h4 className="text-sm font-semibold text-text-primary">Source Video Missing From Storage</h4>
                    <p className="text-xs text-text-muted mt-1 max-w-md">
                      The physical file could not be found. Project metadata, candidate clips, and scripts are preserved.
                    </p>
                  </div>
                  <p className="text-[11px] font-mono text-white/80 bg-black/60 px-3 py-1.5 rounded-lg border border-white/15 truncate max-w-lg" title={selectedAssetForDetail.storage_path}>
                    Location: {selectedAssetForDetail.storage_path}
                  </p>
                  <div className="flex items-center gap-2 pt-1">
                    <Button
                      variant="primary"
                      size="sm"
                      onClick={() => {
                        const target = selectedAssetForDetail;
                        setSelectedAssetForDetail(null);
                        setRelinkTargetAsset(target);
                      }}
                      leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
                    >
                      Relink Source Video
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={handleCheckReconnectedDrives}
                      isLoading={isReconcilingDrives}
                      leftIcon={<HardDrive className="w-3.5 h-3.5" />}
                    >
                      Check Drives
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="relative aspect-video rounded-xl overflow-hidden bg-black border border-border shadow-inner">
                  <video
                    key={`${selectedAssetForDetail.id}-${thumbVersion}`}
                    src={getStreamMediaUrl(selectedAssetForDetail.id)}
                    controls
                    preload="metadata"
                    className="w-full h-full object-contain"
                  />
                </div>
              )}

              {/* Stream Topology Grid */}
              <div className="space-y-3">
                <h3 className="text-xs font-semibold text-text-secondary uppercase tracking-wider">
                  Stream Topology & Technical Specifications
                </h3>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                  <div className="p-3 bg-surface-active/50 border border-border rounded-xl">
                    <p className="text-[10px] text-text-muted">Resolution & Aspect</p>
                    <p className="text-xs font-mono font-medium text-text-primary mt-0.5">
                      {selectedAssetForDetail.resolution_label ||
                        (selectedAssetForDetail.width && selectedAssetForDetail.height
                          ? `${selectedAssetForDetail.width}x${selectedAssetForDetail.height}`
                          : 'Unknown')}
                      {selectedAssetForDetail.aspect_ratio ? ` (${selectedAssetForDetail.aspect_ratio})` : ''}
                    </p>
                  </div>

                  <div className="p-3 bg-surface-active/50 border border-border rounded-xl">
                    <p className="text-[10px] text-text-muted">Video Codec</p>
                    <p className="text-xs font-mono font-medium text-text-primary mt-0.5">
                      {selectedAssetForDetail.video_codec || 'Unknown'}
                    </p>
                  </div>

                  <div className="p-3 bg-surface-active/50 border border-border rounded-xl">
                    <p className="text-[10px] text-text-muted">Audio Codec & Channels</p>
                    <p className="text-xs font-mono font-medium text-text-primary mt-0.5">
                      {selectedAssetForDetail.audio_codec || 'None'}
                      {selectedAssetForDetail.audio_stream_count
                        ? ` (${selectedAssetForDetail.audio_stream_count} stream${
                            selectedAssetForDetail.audio_stream_count > 1 ? 's' : ''
                          })`
                        : ''}
                    </p>
                  </div>

                  <div className="p-3 bg-surface-active/50 border border-border rounded-xl">
                    <p className="text-[10px] text-text-muted">Duration & Framerate</p>
                    <p className="text-xs font-mono font-medium text-text-primary mt-0.5">
                      {formatDuration(selectedAssetForDetail.duration_seconds)}
                      {selectedAssetForDetail.fps ? ` • ${Math.round(selectedAssetForDetail.fps)} fps` : ''}
                    </p>
                  </div>

                  <div className="p-3 bg-surface-active/50 border border-border rounded-xl">
                    <p className="text-[10px] text-text-muted">Container Format</p>
                    <p className="text-xs font-mono font-medium text-text-primary mt-0.5 uppercase">
                      {selectedAssetForDetail.container_format ||
                        selectedAssetForDetail.file_extension?.replace('.', '') ||
                        'MP4'}
                    </p>
                  </div>

                  <div className="p-3 bg-surface-active/50 border border-border rounded-xl">
                    <p className="text-[10px] text-text-muted">Pixel Format / Bitrate</p>
                    <p className="text-xs font-mono font-medium text-text-primary mt-0.5">
                      {selectedAssetForDetail.pixel_format || 'yuv420p'}
                      {selectedAssetForDetail.bitrate
                        ? ` • ${(selectedAssetForDetail.bitrate / 1000000).toFixed(1)} Mbps`
                        : ''}
                    </p>
                  </div>
                </div>

                {/* Subtitles & Audio Languages if present */}
                {(selectedAssetForDetail.audio_languages?.length || selectedAssetForDetail.subtitle_languages?.length) ? (
                  <div className="p-3 bg-surface-active/40 border border-border rounded-xl text-xs space-y-1">
                    {selectedAssetForDetail.audio_languages?.length ? (
                      <p className="text-text-muted">
                        <strong className="text-text-secondary">Audio Languages:</strong>{' '}
                        {selectedAssetForDetail.audio_languages.join(', ')}
                      </p>
                    ) : null}
                    {selectedAssetForDetail.subtitle_languages?.length ? (
                      <p className="text-text-muted">
                        <strong className="text-text-secondary">Subtitles:</strong>{' '}
                        {selectedAssetForDetail.subtitle_languages.join(', ')}
                      </p>
                    ) : null}
                  </div>
                ) : null}
              </div>

              {/* Integrity & File Contract */}
              <div className="space-y-3">
                <h3 className="text-xs font-semibold text-text-secondary uppercase tracking-wider">
                  Integrity & Persistence Contract
                </h3>
                <div className="space-y-2 text-xs font-mono bg-surface-active/30 border border-border rounded-xl p-3">
                  <div className="flex items-center justify-between py-1 border-b border-border/50">
                    <span className="text-text-muted">File Size:</span>
                    <span className="text-text-primary">
                      {formatBytes(selectedAssetForDetail.file_size_bytes)} (
                      {selectedAssetForDetail.file_size_bytes?.toLocaleString()} bytes)
                    </span>
                  </div>

                  <div className="flex items-center justify-between py-1 border-b border-border/50">
                    <span className="text-text-muted">SHA-256 Checksum:</span>
                    <div className="flex items-center gap-2">
                      <span className="text-text-primary truncate max-w-xs" title={selectedAssetForDetail.sha256 || ''}>
                        {selectedAssetForDetail.sha256 || 'Pending check'}
                      </span>
                      {selectedAssetForDetail.sha256 && (
                        <button
                          onClick={() => {
                            navigator.clipboard.writeText(selectedAssetForDetail.sha256 || '');
                            setCopiedSha(true);
                            setTimeout(() => setCopiedSha(false), 2000);
                          }}
                          className="p-1 hover:text-text-primary text-text-muted"
                          title="Copy SHA-256"
                        >
                          {copiedSha ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                        </button>
                      )}
                    </div>
                  </div>

                  <div className="flex items-center justify-between py-1 border-b border-border/50">
                    <span className="text-text-muted">Upload Attempt ID:</span>
                    <span className="text-text-primary">
                      {selectedAssetForDetail.upload_attempt_id || 'N/A'}
                    </span>
                  </div>

                  <div className="flex items-center justify-between py-1 border-b border-border/50">
                    <span className="text-text-muted">Integrity Status:</span>
                    <span className="text-text-primary capitalize">
                      {selectedAssetForDetail.integrity_status || 'verified'}
                    </span>
                  </div>

                  <div className="flex items-center justify-between py-1 border-b border-border/50">
                    <span className="text-text-muted">Reference Count:</span>
                    <span className="text-text-primary">
                      {selectedAssetForDetail.reference_count || 1} {selectedAssetForDetail.reference_count && selectedAssetForDetail.reference_count > 1 ? '(Shared Asset)' : '(Standalone)'}
                    </span>
                  </div>

                  <div className="flex items-center justify-between py-1 border-b border-border/50">
                    <span className="text-text-muted">Physical Storage Path:</span>
                    <span className="text-text-primary truncate max-w-sm" title={selectedAssetForDetail.storage_path}>
                      {selectedAssetForDetail.storage_path}
                    </span>
                  </div>

                  {selectedAssetForDetail.relinked_at && (
                    <div className="flex items-center justify-between py-1 border-b border-border/50">
                      <span className="text-text-muted">Last Relinked:</span>
                      <span className="text-indigo-400">
                        {new Date(selectedAssetForDetail.relinked_at).toLocaleString()} ({selectedAssetForDetail.relink_match_status || 'verified'})
                      </span>
                    </div>
                  )}

                  {selectedAssetForDetail.previous_storage_path && (
                    <div className="flex items-center justify-between py-1">
                      <span className="text-text-muted">Previous Path:</span>
                      <span className="text-text-muted truncate max-w-sm" title={selectedAssetForDetail.previous_storage_path}>
                        {selectedAssetForDetail.previous_storage_path}
                      </span>
                    </div>
                  )}
                </div>
              </div>
            </div>

            {/* Modal Footer */}
            <div className="p-4 border-t border-border bg-surface flex flex-wrap items-center justify-between gap-3 sticky bottom-0">
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => handleRefreshMetadata(selectedAssetForDetail)}
                  isLoading={isRefreshingMetadata}
                  leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
                >
                  Refresh Metadata
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => handleRegenerateThumbnail(selectedAssetForDetail)}
                  isLoading={isRegeneratingThumb}
                  leftIcon={<Sparkles className="w-3.5 h-3.5" />}
                >
                  Regenerate Thumbnail
                </Button>
              </div>

              <div className="flex items-center gap-2">
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => {
                    const asset = selectedAssetForDetail;
                    setSelectedAssetForDetail(null);
                    onOpenDashboard(asset);
                  }}
                  leftIcon={<Film className="w-3.5 h-3.5" />}
                >
                  Open Video Edit Dashboard
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setSelectedAssetForDetail(null)}
                >
                  Close
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Dependency-Safe Delete Confirmation Modal */}
      {assetPendingDelete && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-sm animate-in fade-in duration-200">
          <div className="bg-surface border border-border rounded-2xl max-w-md w-full shadow-2xl p-6 space-y-4">
            <div className="flex items-center gap-3 text-red-400">
              <ShieldAlert className="w-6 h-6 shrink-0" />
              <h2 className="text-base font-semibold text-text-primary">Delete Media Asset</h2>
            </div>

            <div className="text-xs text-text-secondary leading-relaxed space-y-2">
              <p>
                Are you sure you want to permanently delete{' '}
                <strong className="text-text-primary font-mono">{assetPendingDelete.original_filename}</strong>?
              </p>
              {assetPendingDelete.reference_count && assetPendingDelete.reference_count > 1 ? (
                <div className="p-2.5 bg-blue-500/10 border border-blue-500/30 rounded-xl text-blue-300 text-[11px] leading-relaxed">
                  <strong>Shared Asset Notice:</strong> This video content is shared by {assetPendingDelete.reference_count} assets. Deleting this asset will remove this record; the underlying physical video file is retained on disk for the other {assetPendingDelete.reference_count - 1} reference(s).
                </div>
              ) : (
                <p className="text-text-muted">
                  This will reclaim its managed storage and delete associated proxies and thumbnails.
                </p>
              )}
            </div>

            {deleteConflictError && (
              <div className="p-3 bg-red-500/10 border border-red-500/30 rounded-xl text-xs text-red-400 space-y-2">
                <p className="font-medium flex items-center gap-1.5">
                  <AlertCircle className="w-4 h-4 shrink-0" />
                  <span>Dependency Conflict</span>
                </p>
                <p className="text-[11px] leading-relaxed">{deleteConflictError}</p>
              </div>
            )}

            <div className="flex flex-col gap-2 pt-2">
              {deleteConflictError && deleteConflictError.includes('export') ? (
                <Button
                  variant="danger"
                  size="sm"
                  className="w-full"
                  isLoading={isDeleting}
                  onClick={() => handleConfirmDelete(true)}
                >
                  Force Delete Video & Dependent Exports
                </Button>
              ) : (
                <Button
                  variant="danger"
                  size="sm"
                  className="w-full"
                  isLoading={isDeleting}
                  onClick={() => handleConfirmDelete(false)}
                >
                  Confirm Delete
                </Button>
              )}
              <Button
                variant="outline"
                size="sm"
                className="w-full"
                disabled={isDeleting}
                onClick={() => {
                  setAssetPendingDelete(null);
                  setDeleteConflictError(null);
                }}
              >
                Cancel
              </Button>
            </div>
          </div>
        </div>
      )}
      {/* Relink Modal */}
      <MediaRelinkModal
        isOpen={!!relinkTargetAsset}
        onClose={() => setRelinkTargetAsset(null)}
        asset={relinkTargetAsset}
        onSuccess={() => {
          loadVideos();
          setRelinkTargetAsset(null);
        }}
      />
    </div>
  );
};
