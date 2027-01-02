import { ApiErrorEnvelope, HealthResponse, SystemInfoResponse } from '../types/health';
import { formatBinaryBytes } from '../utils/formatters';
import {
  AnalysisRunItem,
  AudioAnalysisItem,
  SampledFrameItem,
  TemporalContextPayload,
  TranscriptCorrectionItem,
  TranscriptPayload,
  VideoSceneItem,
  VisualObservationItem,
} from '../types/analysis';
import {
  CandidateItem,
  CandidateClipEdit,
  CandidateClipEditSavePayload,
  CandidateGenerationRunItem,
  DiscoverHighlightsOptions,
  HighlightsOverview,
  NoveltyHistoryResponse,
  UpdateCandidatePayload,
} from '../types/highlights';
import {
  CropPreviewData,
  ReframingPlanItem,
  ReframingRevisionItem,
  RenderResultPayload,
} from '../types/reframing';
import {
  AppSettingsData,
  BulkDeleteProjectsResponse,
  ProjectDeletionPreviewResponse,
  JobItem,
  JobListResponse,
  MediaAssetItem,
  MediaAssetListResponse,
  MediaBatchUploadItemResult,
  MediaBatchUploadResponse,
  MediaDeduplicationStats,
  MediaImportLocalPayload,
  MediaListQueryParams,
  MediaStorageStats,
  ProjectCreatePayload,
  ProjectItem,
  ProjectListResponse,
  UploadProgressInfo,
  UploadProgressOptions,
  UploadTransferState,
} from '../types/projects';

export type {
  MediaBatchUploadItemResult,
  MediaBatchUploadResponse,
  MediaDeduplicationStats,
  UploadProgressInfo,
  UploadProgressOptions,
  UploadTransferState,
};
import {
  AddCandidateClipRequest,
  AddCandidatesBatchRequest,
  AddTextOverlayRequest,
  AIConversation,
  AIEditingPlan,
  AIMessage,
  CaptionPreset,
  CreateTimelineRequest,
  CreateTransitionRequest,
  InsertClipRequest,
  LinkClipsRequest,
  MoveClipRequest,
  ReorderClipsRequest,
  RippleDeleteClipRequest,
  RippleTrimClipRequest,
  SplitClipRequest,
  SupportedTransitionPreset,
  TimelineClip,
  TimelineHistoryResponse,
  TimelineRecord,
  TimelineRenderRequest,
  TimelineTrack,
  TimelineTransition,
  TimelineValidationResult,
  TrimClipRequest,
  UnlinkClipRequest,
  UpdateClipPropsRequest,
  UpdateTrackRequest,
  UpdateTransitionRequest,
  VideoEffectPreset,
  ApplyMotionPresetRequest,
  CreateKeyframeRequest,
  MotionGraphicsPreset,
  SetSpeedCurveRequest,
  UpdateKeyframeRequest,
  WaveformResponse,
} from '../types/timeline';
import {
  CharacterCandidate,
  CharacterExportPayload,
  CharacterProfile,
  ConfirmCandidateRequest,
  ExtractionJobConfig,
  ExtractionJobStatus,
  MergeCandidatesRequest,
  SplitCandidateRequest,
  UpdateProfileRequest,
} from '../types/character';
import {
  BackupItem,
  CleanupAuditItem,
  CleanupExecution,
  CleanupPreview,
  DbIntegrityReport,
  MaintenanceCleanupExecution,
  MaintenanceCleanupPreview,
  MediaIntegrityResult,
  MediaReconcileResult,
  MediaRelinkResult,
  RecoveryStatus,
  StorageBreakdown,
  StorageQuotaSettings,
  StorageQuotaStatus,
} from '../types/system';

const API_BASE = '/api/v1';

export class ApiClientError extends Error {
  code: string;
  requestId: string | null;

  constructor(message: string, code = 'REQUEST_FAILED', requestId: string | null = null) {
    super(message);
    this.name = 'ApiClientError';
    this.code = code;
    this.requestId = requestId;
  }
}

export const DEFAULT_UPLOAD_TIMEOUT_MS = 300_000; // 5 min baseline for uploads
const MIN_UPLOAD_TIMEOUT_MS = 120_000; // 2 min floor
const MAX_UPLOAD_TIMEOUT_MS = 1_800_000; // 30 min ceiling for huge 4K/MKV sources

/**
 * Compute a bounded upload timeout proportional to payload size (assuming >= 128 KB/s floor).
 */
export function computeUploadTimeoutMs(totalBytes: number, overrideMs?: number): number {
  if (typeof overrideMs === 'number' && Number.isFinite(overrideMs) && overrideMs > 0) {
    return overrideMs;
  }
  if (!totalBytes || totalBytes <= 0) return DEFAULT_UPLOAD_TIMEOUT_MS;
  const scaled = Math.ceil(totalBytes / (128 * 1024)) * 1000;
  return Math.min(MAX_UPLOAD_TIMEOUT_MS, Math.max(MIN_UPLOAD_TIMEOUT_MS, scaled));
}

async function fetchWithUploadTimeout(
  url: string,
  init: RequestInit,
  timeoutMs: number,
  externalSignal?: AbortSignal
): Promise<Response> {
  const controller = new AbortController();
  let timedOut = false;
  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener('abort', onExternalAbort, { once: true });
    }
  }
  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError' && timedOut) {
      throw new ApiClientError(`Upload timed out after ${Math.round(timeoutMs / 1000)}s`, 'TIMEOUT');
    }
    throw err;
  } finally {
    window.clearTimeout(timer);
    if (externalSignal) {
      externalSignal.removeEventListener('abort', onExternalAbort);
    }
  }
}

async function request<T>(endpoint: string, options?: RequestInit, timeoutMs = 10000): Promise<T> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  const isFormData = typeof FormData !== 'undefined' && options?.body instanceof FormData;

  try {
    const response = await fetch(`${API_BASE}${endpoint}`, {
      ...options,
      headers: {
        Accept: 'application/json',
        ...(isFormData ? {} : { 'Content-Type': 'application/json' }),
        ...(options?.headers || {}),
      },
      signal: controller.signal,
    });

    if (!response.ok) {
      let code = `HTTP_${response.status}`;
      let message = `${response.status} ${response.statusText}`;
      let requestId: string | null = null;
      try {
        const body = (await response.json()) as Partial<ApiErrorEnvelope> & {
          detail?: string | { code?: string; message?: string };
        };
        if (body.error) {
          code = body.error.code || code;
          message = body.error.message || message;
          requestId = body.error.request_id || null;
        } else if (typeof body.detail === 'string' && body.detail.trim()) {
          message = body.detail;
        } else if (body.detail && typeof body.detail === 'object') {
          code = body.detail.code || code;
          message = body.detail.message || message;
        }
      } catch {
        // Fallback
      }
      throw new ApiClientError(message, code, requestId);
    }

    if (response.status === 204) {
      return {} as T;
    }

    return (await response.json()) as T;
  } catch (err) {
    if (err instanceof ApiClientError) {
      throw err;
    }
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new ApiClientError(`Request timed out after ${timeoutMs / 1000}s`, 'TIMEOUT');
    }
    throw new ApiClientError(
      err instanceof Error ? err.message : 'Unable to reach backend API',
      'NETWORK_ERROR'
    );
  } finally {
    window.clearTimeout(timer);
  }
}

// ==================== HEALTH & SYSTEM ====================
export function fetchHealth(): Promise<HealthResponse> {
  return request<HealthResponse>('/health', undefined, 12000);
}

export function fetchSystemInfo(): Promise<SystemInfoResponse> {
  return request<SystemInfoResponse>('/system/info', undefined, 8000);
}

// ==================== PROJECTS ====================
export function fetchProjects(includeArchived = false): Promise<ProjectListResponse> {
  return request<ProjectListResponse>(`/projects?include_archived=${includeArchived}`);
}

export function createProject(payload: ProjectCreatePayload): Promise<ProjectItem> {
  return request<ProjectItem>('/projects', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function fetchProject(projectId: string): Promise<ProjectItem> {
  return request<ProjectItem>(`/projects/${projectId}`);
}

export function archiveProject(projectId: string): Promise<ProjectItem> {
  return request<ProjectItem>(`/projects/${projectId}/archive`, { method: 'POST' });
}

export function restoreProject(projectId: string): Promise<ProjectItem> {
  return request<ProjectItem>(`/projects/${projectId}/restore`, { method: 'POST' });
}

export function deleteProject(projectId: string): Promise<void> {
  return request<void>(`/projects/${projectId}?confirmation=true`, { method: 'DELETE' });
}

export function previewBulkDeleteProjects(projectIds: string[]): Promise<ProjectDeletionPreviewResponse> {
  return request<ProjectDeletionPreviewResponse>('/projects/bulk-delete-preview', {
    method: 'POST',
    body: JSON.stringify({ project_ids: projectIds }),
  });
}

export function previewSingleProjectDeletion(projectId: string): Promise<ProjectDeletionPreviewResponse> {
  return request<ProjectDeletionPreviewResponse>(`/projects/${projectId}/deletion-preview`);
}

export function bulkDeleteProjects(
  projectIds: string[]
): Promise<BulkDeleteProjectsResponse> {
  return request<BulkDeleteProjectsResponse>(
    `/projects/bulk-delete`,
    {
      method: 'POST',
      body: JSON.stringify({ project_ids: projectIds, confirmation: true }),
    }
  );
}


// ==================== MEDIA ASSETS ====================
function buildMediaQueryParams(params?: MediaListQueryParams): string {
  if (!params) return '';
  const query = new URLSearchParams();
  if (params.media_type && params.media_type !== 'all') query.set('media_type', params.media_type);
  if (params.availability && params.availability !== 'all') query.set('availability', params.availability);
  if (params.proxy_status && params.proxy_status !== 'all') query.set('proxy_status', params.proxy_status);
  if (params.search && params.search.trim()) query.set('search', params.search.trim());
  if (params.resolution && params.resolution !== 'all') query.set('resolution', params.resolution);
  if (params.format && params.format !== 'all') query.set('format', params.format);
  if (params.video_codec && params.video_codec !== 'all') query.set('video_codec', params.video_codec);
  if (params.duration_min !== undefined) query.set('duration_min', String(params.duration_min));
  if (params.duration_max !== undefined) query.set('duration_max', String(params.duration_max));
  if (params.date_from) query.set('date_from', params.date_from);
  if (params.date_to) query.set('date_to', params.date_to);
  if (params.integrity_status && params.integrity_status !== 'all') query.set('integrity_status', params.integrity_status);
  if (params.analysis_status && params.analysis_status !== 'all') query.set('analysis_status', params.analysis_status);
  if (params.missing_thumbnail !== undefined) query.set('missing_thumbnail', String(params.missing_thumbnail));
  if (params.sort_by) query.set('sort_by', params.sort_by);
  if (params.sort_order) query.set('sort_order', params.sort_order);
  if (params.page !== undefined) query.set('page', String(params.page));
  if (params.page_size !== undefined) query.set('page_size', String(params.page_size));

  const q = query.toString();
  return q ? `?${q}` : '';
}

export function fetchAllMedia(params?: MediaListQueryParams): Promise<MediaAssetListResponse> {
  return request<MediaAssetListResponse>(`/media${buildMediaQueryParams(params)}`);
}

export function fetchProjectMedia(
  projectId: string,
  params?: MediaListQueryParams
): Promise<MediaAssetListResponse> {
  if (!projectId || projectId === 'all') {
    return fetchAllMedia(params);
  }
  return request<MediaAssetListResponse>(`/projects/${projectId}/media${buildMediaQueryParams(params)}`);
}

export function fetchMediaAsset(assetId: string, projectId?: string): Promise<MediaAssetItem> {
  if (projectId && projectId !== 'all') {
    return request<MediaAssetItem>(`/projects/${projectId}/media/${assetId}`);
  }
  return request<MediaAssetItem>(`/media/${assetId}`);
}

export function importLocalMedia(
  projectId: string,
  payload: MediaImportLocalPayload
): Promise<MediaAssetItem> {
  if (!projectId || projectId === 'all') {
    return request<MediaAssetItem>(`/media/import-local`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }
  return request<MediaAssetItem>(`/projects/${projectId}/media/import-local`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function isUploadRetryable(status: number | null, code?: string | null): boolean {
  if (status === null || status === 0) return true; // network error / timeout / aborted
  if ([408, 429, 500, 502, 503, 504].includes(status)) return true;
  if (
    code === 'NETWORK_ERROR' ||
    code === 'TIMEOUT' ||
    code === 'ABORTED' ||
    code === 'TOO_MANY_CONCURRENT_UPLOADS' ||
    code === 'DATABASE_REGISTRATION_FAILED' ||
    code === 'PUBLICATION_FAILED' ||
    code === 'BYTE_COUNT_MISMATCH' ||
    code === 'CHECKSUM_MISMATCH'
  ) {
    return true;
  }
  return false;
}

export function formatBytes(bytes: number | null | undefined, decimals = 1): string {
  return formatBinaryBytes(bytes, decimals, true);
}

export async function uploadMediaFile(
  projectId: string,
  file: File,
  generateProxy = false,
  generateThumbnail = true,
  options?: UploadProgressOptions
): Promise<MediaAssetItem> {
  const attemptId = options?.attemptId || `att_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
  const attemptCount = options?.attemptCount || 1;

  const formData = new FormData();
  formData.append('file', file);

  const queryParams = new URLSearchParams({
    generate_proxy: String(generateProxy),
    generate_thumbnail: String(generateThumbnail),
  });
  if (options?.testDelaySeconds && options.testDelaySeconds > 0) {
    queryParams.set('test_delay_seconds', String(options.testDelaySeconds));
  }
  if (options?.testFailureCode && options.testFailureCode > 0) {
    queryParams.set('test_failure_code', String(options.testFailureCode));
  }
  if (options?.testFailRegistration) {
    queryParams.set('test_fail_registration', 'true');
  }
  if (options?.testFailPublication) {
    queryParams.set('test_fail_publication', 'true');
  }
  if (options?.expectedSize) {
    queryParams.set('expected_size', String(options.expectedSize));
  }
  if (options?.expectedSha256) {
    queryParams.set('expected_sha256', options.expectedSha256);
  }
  if (attemptId) {
    queryParams.set('attempt_id', attemptId);
  }

  const endpoint = (!projectId || projectId === 'all')
    ? `${API_BASE}/media/upload?${queryParams.toString()}`
    : `${API_BASE}/projects/${projectId}/media/upload?${queryParams.toString()}`;

  // Fallback to fetch if XMLHttpRequest is unavailable in test environment
  const uploadTimeoutMs = computeUploadTimeoutMs(file.size, (options as { timeoutMs?: number } | undefined)?.timeoutMs);
  if (typeof XMLHttpRequest === 'undefined') {
    const res = await fetchWithUploadTimeout(
      endpoint,
      {
        method: 'POST',
        body: formData,
      },
      uploadTimeoutMs,
      options?.signal
    );
    if (!res.ok) {
      let msg = `Upload failed with status ${res.status}`;
      let code = `HTTP_${res.status}`;
      try {
        const err = await res.json();
        if (err.error?.message) msg = err.error.message;
        if (err.error?.code) code = err.error.code;
        if (err.detail) msg = typeof err.detail === 'string' ? err.detail : JSON.stringify(err.detail);
      } catch {}
      const retryable = isUploadRetryable(res.status, code);
      if (options?.onProgress) {
        options.onProgress({
          filename: file.name,
          loaded: 0,
          total: file.size > 0 ? file.size : null,
          percentage: 0,
          state: 'error',
          error: msg,
          attemptId,
          attemptCount,
          retryable,
        });
      }
      throw new ApiClientError(msg, code);
    }
    const asset = (await res.json()) as MediaAssetItem;
    if (options?.onProgress) {
      options.onProgress({
        filename: file.name,
        loaded: file.size,
        total: file.size,
        percentage: 100,
        state: 'completed',
        mediaAsset: asset,
        attemptId,
        attemptCount,
        retryable: false,
      });
    }
    return asset;
  }

  return new Promise<MediaAssetItem>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    let lastLoaded = 0;
    let isFinished = false;

    const emit = (
      loaded: number,
      total: number | null,
      state: UploadTransferState,
      error?: string | null,
      asset?: MediaAssetItem | null,
      retryable?: boolean
    ) => {
      // Stale callback protection: if options specify attemptId and it doesn't match active attempt, discard
      if (options?.attemptId && options.attemptId !== attemptId) return;
      if (!options?.onProgress) return;
      let percentage: number | null = null;
      if (total !== null && total > 0) {
        percentage = Math.min(100, Math.max(0, (loaded / total) * 100));
      }
      options.onProgress({
        filename: file.name,
        loaded,
        total,
        percentage,
        state,
        error: error || null,
        mediaAsset: asset || null,
        attemptId,
        attemptCount,
        retryable: retryable ?? (state === 'completed' ? false : isUploadRetryable(null)),
      });
    };

    const initialTotal = file.size > 0 ? file.size : null;
    emit(0, initialTotal, 'uploading', null, null, false);

    if (options?.testNetworkError) {
      setTimeout(() => {
        isFinished = true;
        try { xhr.abort(); } catch {}
        const netErr = new ApiClientError('Network error during upload', 'NETWORK_ERROR');
        emit(0, initialTotal, 'failed', 'Network error during upload', null, true);
        reject(netErr);
      }, 150);
      return;
    }

    if (options?.signal) {
      if (options.signal.aborted) {
        isFinished = true;
        try { xhr.abort(); } catch {}
        const abortErr = new ApiClientError('Upload was aborted', 'ABORTED');
        emit(0, initialTotal, 'aborted', 'Upload was aborted', null, true);
        reject(abortErr);
        return;
      }
      options.signal.addEventListener('abort', () => {
        if (isFinished) return;
        isFinished = true;
        try { xhr.abort(); } catch {}
        const abortErr = new ApiClientError('Upload was aborted', 'ABORTED');
        emit(lastLoaded, initialTotal, 'aborted', 'Upload was aborted', null, true);
        reject(abortErr);
      }, { once: true });
    }

    if (xhr.upload) {
      xhr.upload.onprogress = (event: ProgressEvent) => {
        if (isFinished) return;
        if (options?.attemptId && options.attemptId !== attemptId) return;
        const computable = Boolean(event.lengthComputable && event.total > 0);
        const currentLoaded = Math.max(lastLoaded, event.loaded);
        lastLoaded = currentLoaded;
        const currentTotal = computable ? event.total : (file.size > 0 ? file.size : null);

        if (currentTotal !== null && currentLoaded >= currentTotal) {
          emit(currentTotal, currentTotal, 'processing', null, null, false);
        } else {
          emit(currentLoaded, currentTotal, 'uploading', null, null, false);
        }
      };
    }

    xhr.onload = () => {
      if (isFinished) return;
      if (options?.attemptId && options.attemptId !== attemptId) return;
      isFinished = true;
      const status = xhr.status;
      if (status >= 200 && status < 300) {
        try {
          const data = JSON.parse(xhr.responseText) as MediaAssetItem;
          const finalTotal = Math.max(lastLoaded, file.size > 0 ? file.size : lastLoaded);
          emit(finalTotal, finalTotal, 'completed', null, data, false);
          resolve(data);
        } catch {
          const parseErr = new ApiClientError('Failed to parse upload response', 'PARSE_ERROR');
          emit(lastLoaded, file.size > 0 ? file.size : null, 'error', parseErr.message, null, false);
          reject(parseErr);
        }
      } else {
        let msg = `Upload failed with status ${status}`;
        let code = `HTTP_${status}`;
        try {
          const errObj = JSON.parse(xhr.responseText);
          if (errObj.error?.message) msg = errObj.error.message;
          if (errObj.error?.code) code = errObj.error.code;
          if (errObj.detail) msg = typeof errObj.detail === 'string' ? errObj.detail : JSON.stringify(errObj.detail);
        } catch {}
        const retryable = isUploadRetryable(status, code);
        const apiErr = new ApiClientError(msg, code);
        emit(lastLoaded, file.size > 0 ? file.size : null, 'error', msg, null, retryable);
        reject(apiErr);
      }
    };

    xhr.onerror = () => {
      if (isFinished) return;
      if (options?.attemptId && options.attemptId !== attemptId) return;
      isFinished = true;
      const netErr = new ApiClientError('Network error during upload', 'NETWORK_ERROR');
      emit(lastLoaded, file.size > 0 ? file.size : null, 'error', 'Network error during upload', null, true);
      reject(netErr);
    };

    xhr.ontimeout = () => {
      if (isFinished) return;
      if (options?.attemptId && options.attemptId !== attemptId) return;
      isFinished = true;
      const timeoutErr = new ApiClientError('Upload request timed out', 'TIMEOUT');
      emit(lastLoaded, file.size > 0 ? file.size : null, 'error', 'Upload request timed out', null, true);
      reject(timeoutErr);
    };

    xhr.onabort = () => {
      if (isFinished) return;
      if (options?.attemptId && options.attemptId !== attemptId) return;
      isFinished = true;
      const abortErr = new ApiClientError('Upload was aborted', 'ABORTED');
      emit(lastLoaded, initialTotal, 'aborted', 'Upload was aborted', null, true);
      reject(abortErr);
    };

    xhr.open('POST', endpoint);
    xhr.timeout = uploadTimeoutMs;
    if (attemptId) {
      try { xhr.setRequestHeader('X-Upload-Attempt-Id', attemptId); } catch {}
    }
    if (options?.expectedSize) {
      try { xhr.setRequestHeader('X-Expected-File-Size', String(options.expectedSize)); } catch {}
    }
    if (options?.expectedSha256) {
      try { xhr.setRequestHeader('X-Expected-Sha256', options.expectedSha256); } catch {}
    }
    xhr.send(formData);
  });
}

export async function uploadMediaBatch(
  projectId: string,
  files: File[],
  generateProxy = false,
  generateThumbnail = true,
  options?: UploadProgressOptions
): Promise<MediaBatchUploadResponse> {
  const attemptId = options?.attemptId || `batch_att_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
  const attemptCount = options?.attemptCount || 1;

  const formData = new FormData();
  let totalBytes = 0;
  for (const file of files) {
    formData.append('files', file);
    totalBytes += file.size;
  }

  const queryParams = new URLSearchParams({
    generate_proxy: String(generateProxy),
    generate_thumbnail: String(generateThumbnail),
  });
  if (options?.testDelaySeconds && options.testDelaySeconds > 0) {
    queryParams.set('test_delay_seconds', String(options.testDelaySeconds));
  }
  if (options?.testFailureCode && options.testFailureCode > 0) {
    queryParams.set('test_failure_code', String(options.testFailureCode));
  }
  if (options?.testFailRegistration) {
    queryParams.set('test_fail_registration', 'true');
  }
  if (options?.testFailPublication) {
    queryParams.set('test_fail_publication', 'true');
  }
  if (options?.expectedSize) {
    queryParams.set('expected_size', String(options.expectedSize));
  }
  if (options?.expectedSha256) {
    queryParams.set('expected_sha256', options.expectedSha256);
  }
  if (attemptId) {
    queryParams.set('attempt_id', attemptId);
  }

  const endpoint = (!projectId || projectId === 'all')
    ? `${API_BASE}/media/batch-upload?${queryParams.toString()}`
    : `${API_BASE}/projects/${projectId}/media/batch-upload?${queryParams.toString()}`;

  // Fallback to fetch if XMLHttpRequest is unavailable
  const batchTimeoutMs = computeUploadTimeoutMs(totalBytes, (options as { timeoutMs?: number } | undefined)?.timeoutMs);
  if (typeof XMLHttpRequest === 'undefined') {
    const res = await fetchWithUploadTimeout(
      endpoint,
      {
        method: 'POST',
        body: formData,
      },
      batchTimeoutMs,
      options?.signal
    );
    if (!res.ok) {
      let msg = `Batch upload failed with status ${res.status}`;
      try {
        const err = await res.json();
        if (err.error?.message) msg = err.error.message;
      } catch {}
      throw new ApiClientError(msg, `HTTP_${res.status}`);
    }
    const data = (await res.json()) as MediaBatchUploadResponse;
    if (options?.onProgress) {
      options.onProgress({
        filename: `${files.length} files`,
        loaded: totalBytes,
        total: totalBytes,
        percentage: 100,
        state: 'completed',
        attemptId,
        attemptCount,
        retryable: false,
      });
    }
    return data;
  }

  return new Promise<MediaBatchUploadResponse>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    let lastLoaded = 0;
    let isFinished = false;

    const emit = (
      loaded: number,
      total: number | null,
      state: UploadTransferState,
      error?: string | null,
      retryable?: boolean
    ) => {
      if (options?.attemptId && options.attemptId !== attemptId) return;
      if (!options?.onProgress) return;
      let percentage: number | null = null;
      if (total !== null && total > 0) {
        percentage = Math.min(100, Math.max(0, (loaded / total) * 100));
      }
      options.onProgress({
        filename: `${files.length} files`,
        loaded,
        total,
        percentage,
        state,
        error: error || null,
        attemptId,
        attemptCount,
        retryable: retryable ?? (state === 'completed' ? false : isUploadRetryable(null)),
      });
    };

    const initialTotal = totalBytes > 0 ? totalBytes : null;
    emit(0, initialTotal, 'uploading', null, false);

    if (options?.signal) {
      if (options.signal.aborted) {
        isFinished = true;
        try { xhr.abort(); } catch {}
        const abortErr = new ApiClientError('Batch upload was aborted', 'ABORTED');
        emit(0, initialTotal, 'cancelled', 'Batch upload was aborted', true);
        reject(abortErr);
        return;
      }
      options.signal.addEventListener('abort', () => {
        if (isFinished) return;
        isFinished = true;
        try { xhr.abort(); } catch {}
        const abortErr = new ApiClientError('Batch upload was aborted', 'ABORTED');
        emit(lastLoaded, initialTotal, 'cancelled', 'Batch upload was aborted', true);
        reject(abortErr);
      }, { once: true });
    }

    if (xhr.upload) {
      xhr.upload.onprogress = (event: ProgressEvent) => {
        if (isFinished) return;
        if (options?.attemptId && options.attemptId !== attemptId) return;
        const computable = Boolean(event.lengthComputable && event.total > 0);
        const currentLoaded = Math.max(lastLoaded, event.loaded);
        lastLoaded = currentLoaded;
        const currentTotal = computable ? event.total : (totalBytes > 0 ? totalBytes : null);

        if (currentTotal !== null && currentLoaded >= currentTotal) {
          emit(currentTotal, currentTotal, 'processing', null, false);
        } else {
          emit(currentLoaded, currentTotal, 'uploading', null, false);
        }
      };
    }

    xhr.onload = () => {
      if (isFinished) return;
      if (options?.attemptId && options.attemptId !== attemptId) return;
      isFinished = true;
      const status = xhr.status;
      if (status >= 200 && status < 300) {
        try {
          const data = JSON.parse(xhr.responseText) as MediaBatchUploadResponse;
          const finalTotal = Math.max(lastLoaded, totalBytes > 0 ? totalBytes : lastLoaded);
          emit(finalTotal, finalTotal, 'completed', null, false);
          resolve(data);
        } catch {
          const parseErr = new ApiClientError('Failed to parse batch response', 'PARSE_ERROR');
          emit(lastLoaded, totalBytes > 0 ? totalBytes : null, 'failed', parseErr.message, false);
          reject(parseErr);
        }
      } else {
        let msg = `Batch upload failed with status ${status}`;
        let code = `HTTP_${status}`;
        try {
          const errObj = JSON.parse(xhr.responseText);
          if (errObj.error?.message) msg = errObj.error.message;
          if (errObj.error?.code) code = errObj.error.code;
          if (errObj.detail) msg = typeof errObj.detail === 'string' ? errObj.detail : JSON.stringify(errObj.detail);
        } catch {}
        const retryable = isUploadRetryable(status, code);
        const apiErr = new ApiClientError(msg, code);
        emit(lastLoaded, totalBytes > 0 ? totalBytes : null, 'failed', msg, retryable);
        reject(apiErr);
      }
    };

    xhr.onerror = () => {
      if (isFinished) return;
      if (options?.attemptId && options.attemptId !== attemptId) return;
      isFinished = true;
      const netErr = new ApiClientError('Network error during batch upload', 'NETWORK_ERROR');
      emit(lastLoaded, totalBytes > 0 ? totalBytes : null, 'failed', 'Network error during batch upload', true);
      reject(netErr);
    };

    xhr.ontimeout = () => {
      if (isFinished) return;
      if (options?.attemptId && options.attemptId !== attemptId) return;
      isFinished = true;
      const timeoutErr = new ApiClientError('Batch upload timed out', 'TIMEOUT');
      emit(lastLoaded, totalBytes > 0 ? totalBytes : null, 'failed', 'Batch upload timed out', true);
      reject(timeoutErr);
    };

    xhr.onabort = () => {
      if (isFinished) return;
      if (options?.attemptId && options.attemptId !== attemptId) return;
      isFinished = true;
      const abortErr = new ApiClientError('Batch upload was aborted', 'ABORTED');
      emit(lastLoaded, initialTotal, 'cancelled', 'Batch upload was aborted', true);
      reject(abortErr);
    };

    xhr.open('POST', endpoint);
    xhr.timeout = batchTimeoutMs;
    if (attemptId) {
      try { xhr.setRequestHeader('X-Upload-Attempt-Id', attemptId); } catch {}
    }
    if (options?.expectedSize) {
      try { xhr.setRequestHeader('X-Expected-File-Size', String(options.expectedSize)); } catch {}
    }
    if (options?.expectedSha256) {
      try { xhr.setRequestHeader('X-Expected-Sha256', options.expectedSha256); } catch {}
    }
    xhr.send(formData);
  });
}

export function generateProxy(
  projectId: string,
  assetId: string,
  profile = '480p'
): Promise<MediaAssetItem> {
  return request<MediaAssetItem>(`/projects/${projectId}/media/${assetId}/proxy`, {
    method: 'POST',
    body: JSON.stringify({ profile }),
  });
}

export function regenerateThumbnail(
  projectId: string,
  assetId: string
): Promise<MediaAssetItem> {
  return request<MediaAssetItem>(`/projects/${projectId}/media/${assetId}/thumbnail/regenerate`, {
    method: 'POST',
  });
}

export function relinkMedia(
  projectId: string,
  assetId: string,
  newStoragePath: string,
  force = false,
  expectedSha256?: string
): Promise<MediaRelinkResult> {
  const endpoint = (!projectId || projectId === 'all')
    ? `/media/${assetId}/relink`
    : `/projects/${projectId}/media/${assetId}/relink`;
  return request<MediaRelinkResult>(endpoint, {
    method: 'POST',
    body: JSON.stringify({ new_storage_path: newStoragePath, force, expected_sha256: expectedSha256 }),
  });
}

export function inspectRelinkCandidate(
  projectId: string,
  assetId: string,
  newStoragePath: string
): Promise<{ match_status: 'exact' | 'compatible' | 'mismatch'; warnings: string[]; comparison: Record<string, any> }> {
  const endpoint = (!projectId || projectId === 'all')
    ? `/media/${assetId}/relink/inspect`
    : `/projects/${projectId}/media/${assetId}/relink/inspect`;
  return request(endpoint, {
    method: 'POST',
    body: JSON.stringify({ new_storage_path: newStoragePath }),
  });
}

export async function relinkMediaWithUpload(
  projectId: string,
  assetId: string,
  file: File,
  force = false,
  expectedSha256?: string,
  options?: {
    signal?: AbortSignal;
    onProgress?: (progress: { loaded: number; total: number | null; percentage: number | null }) => void;
  }
): Promise<MediaRelinkResult> {
  const formData = new FormData();
  formData.append('file', file);
  formData.append('force', String(force));
  if (expectedSha256) {
    formData.append('expected_sha256', expectedSha256);
  }

  const endpoint = (!projectId || projectId === 'all')
    ? `${API_BASE}/media/${assetId}/relink/upload`
    : `${API_BASE}/projects/${projectId}/media/${assetId}/relink/upload`;

  const relinkTimeoutMs = computeUploadTimeoutMs(file.size, (options as { timeoutMs?: number } | undefined)?.timeoutMs);
  if (typeof XMLHttpRequest === 'undefined') {
    const res = await fetchWithUploadTimeout(
      endpoint,
      {
        method: 'POST',
        body: formData,
      },
      relinkTimeoutMs,
      options?.signal
    );
    if (!res.ok) {
      let msg = `Relink upload failed with status ${res.status}`;
      try {
        const err = await res.json();
        if (err.message) msg = err.message;
        else if (err.detail) msg = typeof err.detail === 'string' ? err.detail : JSON.stringify(err.detail);
      } catch {}
      throw new Error(msg);
    }
    return res.json();
  }

  return new Promise<MediaRelinkResult>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', endpoint);
    xhr.timeout = relinkTimeoutMs;
    xhr.responseType = 'json';

    if (options?.signal) {
      options.signal.addEventListener('abort', () => {
        xhr.abort();
        reject(new Error('Relink upload cancelled'));
      });
    }

    if (xhr.upload && options?.onProgress) {
      xhr.upload.onprogress = (evt) => {
        if (evt.lengthComputable) {
          const pct = (evt.loaded / evt.total) * 100;
          options.onProgress?.({ loaded: evt.loaded, total: evt.total, percentage: pct });
        } else {
          options.onProgress?.({ loaded: evt.loaded, total: null, percentage: null });
        }
      };
    }

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(xhr.response);
      } else {
        const resp = xhr.response;
        let msg = `Relink upload failed with status ${xhr.status}`;
        if (resp && typeof resp === 'object') {
          if (resp.message) msg = resp.message;
          else if (resp.detail) msg = typeof resp.detail === 'string' ? resp.detail : JSON.stringify(resp.detail);
        }
        reject(new Error(msg));
      }
    };

    xhr.onerror = () => reject(new Error('Network error during relink upload'));
    xhr.ontimeout = () => reject(new ApiClientError(`Relink upload timed out after ${Math.round(relinkTimeoutMs / 1000)}s`, 'TIMEOUT'));
    xhr.onabort = () => reject(new Error('Relink upload cancelled'));
    xhr.send(formData);
  });
}

export function reconcileMissingMedia(
  projectId: string = 'all'
): Promise<MediaReconcileResult> {
  const endpoint = (!projectId || projectId === 'all')
    ? `/media/reconcile-availability`
    : `/projects/${projectId}/media/reconcile-availability`;
  return request<MediaReconcileResult>(endpoint, { method: 'POST' });
}

export function getDeduplicationStats(projectId = 'all'): Promise<MediaDeduplicationStats> {
  const endpoint = (!projectId || projectId === 'all')
    ? `/media/deduplication/stats`
    : `/projects/${projectId}/media/deduplication/stats`;
  return request<MediaDeduplicationStats>(endpoint);
}

export function reconcileReferenceCounts(projectId = 'all'): Promise<{
  total_stored_files: number;
  updated_counts: number;
  orphaned_files: number;
  reconciled_at: string;
}> {
  const endpoint = (!projectId || projectId === 'all')
    ? `/media/deduplication/reconcile`
    : `/projects/${projectId}/media/deduplication/reconcile`;
  return request(endpoint, { method: 'POST' });
}

export function markMediaMissing(
  projectId: string,
  assetId: string
): Promise<MediaAssetItem> {
  const endpoint = (!projectId || projectId === 'all')
    ? `/media/${assetId}/mark-missing`
    : `/projects/${projectId}/media/${assetId}/mark-missing`;
  return request<MediaAssetItem>(endpoint, { method: 'POST' });
}

export function checkAssetIntegrity(
  projectId: string,
  assetId: string
): Promise<MediaIntegrityResult> {
  return request<MediaIntegrityResult>(`/projects/${projectId}/media/${assetId}/integrity`);
}

export function checkProjectMediaIntegrity(
  projectId: string
): Promise<{
  project_id: string;
  total_assets: number;
  online_count: number;
  missing_count: number;
  corrupted_count: number;
  all_healthy: boolean;
  assets: MediaIntegrityResult[];
  checked_at: string;
}> {
  return request(`/projects/${projectId}/media/check-integrity`, {
    method: 'POST',
  });
}

export function deleteMediaAsset(
  projectId: string,
  assetId: string,
  deleteSource = false,
  forceWithExports = false
): Promise<void> {
  return request<void>(
    `/projects/${projectId}/media/${assetId}?delete_source=${deleteSource}&force_with_exports=${forceWithExports}`,
    { method: 'DELETE' }
  );
}

export function fetchMediaStats(projectId: string): Promise<MediaStorageStats> {
  return request<MediaStorageStats>(`/projects/${projectId}/media/storage-stats`);
}

export function getThumbnailUrl(projectId: string, assetId: string): string {
  if (!projectId || projectId === 'all') {
    return `${API_BASE}/media/${assetId}/thumbnail`;
  }
  return `${API_BASE}/projects/${projectId}/media/${assetId}/thumbnail`;
}

export function getGlobalThumbnailUrl(assetId: string): string {
  return `${API_BASE}/media/${assetId}/thumbnail`;
}

export function getProxyUrl(projectId: string, assetId: string): string {
  return `${API_BASE}/projects/${projectId}/media/${assetId}/proxy`;
}

// ==================== JOBS / PROCESSES ====================
export interface FetchJobsParams {
  projectId?: string;
  mediaAssetId?: string;
  status?: string;
  jobType?: string;
  search?: string;
  limit?: number;
}

export function fetchJobs(params?: FetchJobsParams | string): Promise<JobListResponse> {
  if (typeof params === 'string') {
    const q = params ? `?project_id=${params}` : '';
    return request<JobListResponse>(`/jobs${q}`);
  }
  const searchParams = new URLSearchParams();
  if (params?.projectId && params.projectId !== 'all') searchParams.set('project_id', params.projectId);
  if (params?.mediaAssetId) searchParams.set('media_asset_id', params.mediaAssetId);
  if (params?.status && params.status !== 'all') searchParams.set('status', params.status);
  if (params?.jobType && params.jobType !== 'all') searchParams.set('job_type', params.jobType);
  if (params?.search) searchParams.set('search', params.search);
  if (params?.limit) searchParams.set('limit', String(params.limit));

  const qs = searchParams.toString();
  return request<JobListResponse>(`/jobs${qs ? `?${qs}` : ''}`);
}

export function fetchJob(jobId: string): Promise<JobItem> {
  return request<JobItem>(`/jobs/${jobId}`);
}

export function cancelJob(jobId: string): Promise<JobItem> {
  return request<JobItem>(`/jobs/${jobId}/cancel`, { method: 'POST' });
}

export function pauseJob(jobId: string): Promise<JobItem> {
  return request<JobItem>(`/jobs/${jobId}/pause`, { method: 'POST' });
}

export function resumeJob(jobId: string): Promise<JobItem> {
  return request<JobItem>(`/jobs/${jobId}/resume`, { method: 'POST' });
}

export function restartJob(jobId: string): Promise<JobItem> {
  return request<JobItem>(`/jobs/${jobId}/restart`, { method: 'POST' });
}

export function retryJob(jobId: string, newAttempt = false): Promise<JobItem> {
  return request<JobItem>(`/jobs/${jobId}/retry?new_attempt=${newAttempt}`, { method: 'POST' });
}

export function deleteJob(jobId: string): Promise<{ status: string; deleted_job_id: string }> {
  return request<{ status: string; deleted_job_id: string }>(`/jobs/${jobId}`, { method: 'DELETE' });
}

export function deleteJobHistory(status?: string): Promise<{ status: string; deleted_count: number }> {
  const q = status ? `?status=${status}` : '';
  return request<{ status: string; deleted_count: number }>(`/jobs/history${q}`, { method: 'DELETE' });
}

// ==================== SETTINGS ====================
export function fetchAppSettings(): Promise<AppSettingsData> {
  return request<AppSettingsData>('/settings');
}

export function updateAppSettings(updates: Partial<AppSettingsData>): Promise<AppSettingsData> {
  return request<AppSettingsData>('/settings', {
    method: 'PATCH',
    body: JSON.stringify(updates),
  });
}

export function fetchStorageBreakdown(force = false): Promise<StorageBreakdown> {
  return request<StorageBreakdown>(force ? '/maintenance/breakdown?force=true' : '/maintenance/breakdown');
}

export function previewCacheCleanup(): Promise<CleanupPreview> {
  return request<CleanupPreview>('/storage/cleanup/preview', { method: 'POST' });
}

export function executeCacheCleanup(confirmationToken: string): Promise<CleanupExecution> {
  return request<CleanupExecution>('/storage/cleanup/execute', {
    method: 'POST',
    body: JSON.stringify({ confirmation_token: confirmationToken }),
  });
}

export function fetchMaintenanceBreakdown(force = false): Promise<StorageBreakdown> {
  return fetchStorageBreakdown(force);
}

export function previewMaintenanceCleanup(categories?: string[]): Promise<MaintenanceCleanupPreview> {
  const query = categories && categories.length > 0 ? `?categories=${categories.join('&categories=')}` : '';
  return request<MaintenanceCleanupPreview>(`/maintenance/cleanup-preview${query}`, { method: 'POST' });
}

export function executeMaintenanceCleanup(candidateIds?: string[], categories?: string[]): Promise<MaintenanceCleanupExecution> {
  return request<MaintenanceCleanupExecution>('/maintenance/cleanup-execute', {
    method: 'POST',
    body: JSON.stringify({ candidate_ids: candidateIds, selected_categories: categories }),
  });
}

export function fetchStorageQuotas(): Promise<StorageQuotaStatus> {
  return request<StorageQuotaStatus>('/maintenance/quotas');
}

export function updateStorageQuotas(updates: Partial<StorageQuotaSettings>): Promise<StorageQuotaSettings> {
  return request<StorageQuotaSettings>('/maintenance/quotas', {
    method: 'PATCH',
    body: JSON.stringify(updates),
  });
}

export function executeAutoPrune(force = false): Promise<{ executed: boolean; message?: string; deleted_count?: number; bytes_reclaimed?: number }> {
  return request<{ executed: boolean; message?: string; deleted_count?: number; bytes_reclaimed?: number }>(`/maintenance/auto-prune?force=${force}`, {
    method: 'POST',
  });
}

export function recoverStaleArtifacts(): Promise<{
  status: string;
  recovered_files_count: number;
  bytes_reclaimed: number;
  formatted_bytes_reclaimed: string;
  missing_media_detected: number;
  timestamp: string;
}> {
  return request<{
    status: string;
    recovered_files_count: number;
    bytes_reclaimed: number;
    formatted_bytes_reclaimed: string;
    missing_media_detected: number;
    timestamp: string;
  }>('/maintenance/recover-stale-artifacts', {
    method: 'POST',
  });
}

export function fetchCleanupHistory(limit = 50, offset = 0): Promise<CleanupAuditItem[]> {
  return request<CleanupAuditItem[]>(`/maintenance/cleanup-history?limit=${limit}&offset=${offset}`);
}

export interface ClearAllDataResult {
  status: string;
  message?: string;
  before_bytes?: number;
  after_bytes?: number;
  reclaimed_bytes?: number;
  freed_bytes?: number;
  actual_reclaimed_bytes?: number;
  formatted_reclaimed_space?: string;
  deleted_files_count: number;
  purged_tables_count?: number;
  source_videos_deleted?: number;
  generated_clips_deleted?: number;
  extracted_frames_deleted?: number;
  thumbnails_deleted?: number;
  analysis_records_deleted?: number;
  temp_files_deleted?: number;
  remaining_managed_user_files?: number;
  cleared_categories?: string[];
  truncated_tables?: string[];
  timestamp?: string;
}

export interface UserDataCleanupPreview {
  total_managed_user_bytes?: number;
  estimated_reclaimable_bytes: number;
  formatted_reclaimable_space?: string;
  categories: Record<string, any>;
  source_videos_count?: number;
  video_count?: number;
  generated_clips_count?: number;
  clip_count?: number;
  analysis_artifacts_count?: number;
  frame_count?: number;
  temp_files_count?: number;
  temp_file_count?: number;
  active_jobs_count: number;
  active_jobs?: Array<{
    id: string;
    job_type: string;
    status: string;
    current_stage: string;
  }>;
  warning?: string | null;
  required_confirmation_text?: string;
  confirmation_prompt?: string;
  storage_root?: string;
  generated_at?: string;
}

export function fetchUserDataCleanupPreview(): Promise<UserDataCleanupPreview> {
  return request<UserDataCleanupPreview>('/storage/cleanup-preview');
}

export function clearAllData(confirmation = 'DELETE'): Promise<ClearAllDataResult> {
  return request<ClearAllDataResult>('/storage/clear-all-data', {
    method: 'POST',
    body: JSON.stringify({ confirmation }),
  });
}

export function clearAllUserData(confirmation = 'DELETE ALL USER DATA'): Promise<ClearAllDataResult> {
  return request<ClearAllDataResult>('/storage/clear-all-user-data', {
    method: 'POST',
    body: JSON.stringify({ confirmation }),
  });
}

export function deleteMediaAssetGlobal(
  assetId: string,
  deleteSource = false,
  forceWithExports = false
): Promise<void> {
  return request<void>(
    `/media/${assetId}?delete_source=${deleteSource}&force_with_exports=${forceWithExports}`,
    { method: 'DELETE' }
  );
}

export function refreshMediaMetadata(assetId: string, projectId?: string): Promise<MediaAssetItem> {
  const url = projectId && projectId !== 'all'
    ? `/projects/${projectId}/media/${assetId}/refresh-metadata`
    : `/media/${assetId}/refresh-metadata`;
  return request<MediaAssetItem>(url, { method: 'POST' });
}

export function regenerateThumbnailGlobal(assetId: string, projectId?: string): Promise<MediaAssetItem> {
  const url = projectId && projectId !== 'all'
    ? `/projects/${projectId}/media/${assetId}/thumbnail/regenerate`
    : `/media/${assetId}/thumbnail/regenerate`;
  return request<MediaAssetItem>(url, { method: 'POST' });
}

export function updateMediaAssetGlobal(
  assetId: string,
  updates: Partial<MediaAssetItem>
): Promise<MediaAssetItem> {
  return request<MediaAssetItem>(`/media/${assetId}`, {
    method: 'PATCH',
    body: JSON.stringify(updates),
  });
}

export function getStreamMediaUrl(assetId: string): string {
  return `${API_BASE}/media/${assetId}/stream`;
}

export function fetchBackups(): Promise<BackupItem[]> {
  return request<BackupItem[]>('/backups');
}

export function createBackup(label = 'manual'): Promise<{
  backup_filename: string;
  backup_path: string;
  file_size_bytes: number;
  created_at: string;
  integrity_verified: boolean;
}> {
  return request('/backups', {
    method: 'POST',
    body: JSON.stringify({ label }),
  });
}

export function restoreBackup(backupFilename: string): Promise<{
  restored_from: string;
  safety_snapshot: string;
  restored_at: string;
  status: string;
}> {
  return request('/backups/restore', {
    method: 'POST',
    body: JSON.stringify({ backup_filename: backupFilename }),
  });
}

export function fetchDbIntegrity(): Promise<DbIntegrityReport> {
  return request<DbIntegrityReport>('/system/db-integrity');
}

export function fetchRecoveryStatus(): Promise<RecoveryStatus> {
  return request<RecoveryStatus>('/system/recovery-status');
}

// ==================== VIDEO ANALYSIS ====================
function _analysisBase(projectId?: string, assetId?: string): string {
  return projectId ? `/projects/${projectId}/media/${assetId}` : `/media/${assetId}`;
}

export function startMediaAnalysis(
  projectId: string,
  assetId: string,
  profile: 'fast' | 'balanced' | 'detailed' = 'balanced',
  config: Record<string, unknown> = {},
  runSynchronously = false,
  forceReanalysis = false
): Promise<AnalysisRunItem> {
  return request<AnalysisRunItem>(`${_analysisBase(projectId, assetId)}/analysis`, {
    method: 'POST',
    body: JSON.stringify({
      profile,
      config,
      run_synchronously: runSynchronously,
      force_reanalysis: forceReanalysis,
    }),
  });
}

export function fetchAnalysisRuns(projectId: string, assetId: string): Promise<AnalysisRunItem[]> {
  return request<AnalysisRunItem[]>(`${_analysisBase(projectId, assetId)}/analysis`);
}

export function fetchAnalysisRun(projectId: string, assetId: string, runId: string): Promise<AnalysisRunItem> {
  return request<AnalysisRunItem>(`${_analysisBase(projectId, assetId)}/analysis/${runId}`);
}

export function fetchAnalysisTranscript(projectId: string, assetId: string, runId: string): Promise<TranscriptPayload> {
  return request<TranscriptPayload>(`${_analysisBase(projectId, assetId)}/analysis/${runId}/transcript`);
}

export function fetchAnalysisScenes(projectId: string, assetId: string, runId: string): Promise<VideoSceneItem[]> {
  return request<VideoSceneItem[]>(`${_analysisBase(projectId, assetId)}/analysis/${runId}/scenes`);
}

export function fetchAnalysisFrames(projectId: string, assetId: string, runId: string): Promise<SampledFrameItem[]> {
  return request<SampledFrameItem[]>(`${_analysisBase(projectId, assetId)}/analysis/${runId}/frames`);
}

export function fetchAnalysisObservations(projectId: string, assetId: string, runId: string): Promise<VisualObservationItem[]> {
  return request<VisualObservationItem[]>(`${_analysisBase(projectId, assetId)}/analysis/${runId}/visual-observations`);
}

export function fetchAudioAnalysis(projectId: string, assetId: string, runId: string): Promise<AudioAnalysisItem | null> {
  return request<AudioAnalysisItem | null>(`${_analysisBase(projectId, assetId)}/analysis/${runId}/audio`);
}

export function fetchAnalysisContext(
  projectId: string,
  assetId: string,
  runId: string,
  timestamp: number,
  window = 15.0
): Promise<TemporalContextPayload> {
  return request<TemporalContextPayload>(
    `${_analysisBase(projectId, assetId)}/analysis/${runId}/context?timestamp=${timestamp}&window=${window}`
  );
}

export function cancelAnalysisRun(projectId: string, assetId: string, runId: string): Promise<{ message: string; run_id: string; status: string }> {
  return request<{ message: string; run_id: string; status: string }>(
    `${_analysisBase(projectId, assetId)}/analysis/${runId}/cancel`,
    { method: 'POST' }
  );
}

export function fetchAnalysisTelemetry(
  projectId: string,
  assetId: string,
  runId: string
): Promise<{
  run_id: string;
  job_id?: string;
  media_asset_id: string;
  project_id: string;
  status: string;
  profile: string;
  progress_pct: number;
  current_stage: string;
  error_message?: string;
  started_at?: string;
  completed_at?: string;
  source_signature?: string;
  stage_details?: Record<string, any>;
  job?: Record<string, any>;
}> {
  return request(`${_analysisBase(projectId, assetId)}/analysis/${runId}/telemetry`);
}

export function retryAnalysisRun(
  projectId: string,
  assetId: string,
  runId: string
): Promise<{ run_id: string; job_id?: string; status: string }> {
  return request(`${_analysisBase(projectId, assetId)}/analysis/${runId}/retry`, { method: 'POST' });
}

export function fetchAnalysisCacheInfo(
  projectId: string,
  assetId: string,
  runId: string
): Promise<{
  run_id: string;
  media_asset_id: string;
  status: string;
  persisted_signature?: string;
  current_signature: string;
  is_cache_valid: boolean;
  records: Record<string, number>;
}> {
  return request(`${_analysisBase(projectId, assetId)}/analysis/${runId}/cache`);
}

export function getFrameImageUrl(projectId: string, assetId: string, frameId: string): string {
  const base = projectId ? `${API_BASE}/projects/${projectId}/media/${assetId}` : `${API_BASE}/media/${assetId}`;
  return `${base}/analysis/frame-image/${frameId}`;
}

export function getSceneThumbnailUrl(projectId: string, assetId: string, sceneId: string): string {
  const base = projectId ? `${API_BASE}/projects/${projectId}/media/${assetId}` : `${API_BASE}/media/${assetId}`;
  return `${base}/analysis/scene-thumbnail/${sceneId}`;
}

export function fetchTranscriptCorrections(projectId: string, assetId: string): Promise<TranscriptCorrectionItem[]> {
  return request<TranscriptCorrectionItem[]>(`${_analysisBase(projectId, assetId)}/transcript/corrections`);
}

export function saveTranscriptCorrection(
  projectId: string,
  assetId: string,
  payload: { segment_id?: string; start_time: number; end_time: number; original_text: string; corrected_text: string }
): Promise<TranscriptCorrectionItem> {
  return request<TranscriptCorrectionItem>(`${_analysisBase(projectId, assetId)}/transcript/corrections`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function deleteTranscriptCorrection(
  projectId: string,
  assetId: string,
  correctionId: string
): Promise<{ message: string; correction_id: string }> {
  return request<{ message: string; correction_id: string }>(
    `${_analysisBase(projectId, assetId)}/transcript/corrections/${correctionId}`,
    { method: 'DELETE' }
  );
}

// ==================== HIGHLIGHT DISCOVERY & REVIEW ====================
export function discoverHighlights(
  projectId: string,
  assetId: string,
  options: DiscoverHighlightsOptions = {}
): Promise<CandidateItem[]> {
  return request<CandidateItem[]>(
    `/projects/${projectId}/media/${assetId}/highlights/discover`,
    {
      method: 'POST',
      body: JSON.stringify(options),
    },
    300000
  );
}

export function generateMoreHighlights(
  projectId: string,
  assetId: string,
  options: DiscoverHighlightsOptions = {}
): Promise<CandidateItem[]> {
  return request<CandidateItem[]>(
    `/projects/${projectId}/media/${assetId}/highlights/generate-more`,
    {
      method: 'POST',
      body: JSON.stringify(options),
    },
    300000
  );
}

export function fetchCandidateGenerationRuns(
  projectId: string,
  assetId: string
): Promise<CandidateGenerationRunItem[]> {
  return request<CandidateGenerationRunItem[]>(
    `/projects/${projectId}/media/${assetId}/highlights/runs`
  );
}

export function fetchCandidateGenerationRun(
  projectId: string,
  assetId: string,
  runId: string
): Promise<CandidateGenerationRunItem> {
  return request<CandidateGenerationRunItem>(
    `/projects/${projectId}/media/${assetId}/highlights/runs/${runId}`
  );
}

export function fetchCandidateNoveltyHistory(
  projectId: string,
  assetId: string
): Promise<NoveltyHistoryResponse> {
  return request<NoveltyHistoryResponse>(
    `/projects/${projectId}/media/${assetId}/highlights/history`
  );
}

export function fetchProjectHighlights(
  projectId: string,
  reviewStatus?: string,
  category?: string,
  search?: string
): Promise<HighlightsOverview> {
  const params = new URLSearchParams();
  if (reviewStatus) params.append('review_status', reviewStatus);
  if (category) params.append('category', category);
  if (search) params.append('search', search);

  const qs = params.toString();
  return request<HighlightsOverview>(`/projects/${projectId}/highlights${qs ? `?${qs}` : ''}`);
}

export function fetchMediaHighlights(
  projectId: string,
  assetId: string,
  reviewStatusOrOptions?: string | {
    review_status?: string;
    generation_run_id?: string;
    limit?: number;
    offset?: number;
    min_score?: number;
    min_duration?: number;
    max_duration?: number;
    category?: string;
    sort_by?: string;
    order?: string;
  },
  generationRunId?: string,
  filters: {
    limit?: number;
    offset?: number;
    min_score?: number;
    min_duration?: number;
    max_duration?: number;
    category?: string;
    sort_by?: string;
    order?: string;
  } = {}
): Promise<CandidateItem[]> {
  const params = new URLSearchParams();
  if (typeof reviewStatusOrOptions === 'object' && reviewStatusOrOptions !== null) {
    const opts = reviewStatusOrOptions;
    if (opts.review_status) params.append('review_status', opts.review_status);
    if (opts.generation_run_id) params.append('generation_run_id', opts.generation_run_id);
    if (opts.limit !== undefined) params.append('limit', opts.limit.toString());
    if (opts.offset !== undefined) params.append('offset', opts.offset.toString());
    if (opts.min_score !== undefined) params.append('min_score', opts.min_score.toString());
    if (opts.min_duration !== undefined) params.append('min_duration', opts.min_duration.toString());
    if (opts.max_duration !== undefined) params.append('max_duration', opts.max_duration.toString());
    if (opts.category) params.append('category', opts.category);
    if (opts.sort_by) params.append('sort_by', opts.sort_by);
    if (opts.order) params.append('order', opts.order);
  } else {
    if (reviewStatusOrOptions) params.append('review_status', reviewStatusOrOptions);
    if (generationRunId) params.append('generation_run_id', generationRunId);
    if (filters.limit !== undefined) params.append('limit', filters.limit.toString());
    if (filters.offset !== undefined) params.append('offset', filters.offset.toString());
    if (filters.min_score !== undefined) params.append('min_score', filters.min_score.toString());
    if (filters.min_duration !== undefined) params.append('min_duration', filters.min_duration.toString());
    if (filters.max_duration !== undefined) params.append('max_duration', filters.max_duration.toString());
    if (filters.category) params.append('category', filters.category);
    if (filters.sort_by) params.append('sort_by', filters.sort_by);
    if (filters.order) params.append('order', filters.order);
  }
  const qs = params.toString();
  return request<CandidateItem[]>(`/projects/${projectId}/media/${assetId}/highlights${qs ? `?${qs}` : ''}`);
}

export function fetchMediaRecommendations(
  projectId: string,
  assetId: string,
  optionsOrLimit: number | { limit?: number; offset?: number; min_score?: number } = {}
): Promise<CandidateItem[]> {
  const params = new URLSearchParams();
  const opts = typeof optionsOrLimit === 'number' ? { limit: optionsOrLimit } : optionsOrLimit;
  if (opts.limit !== undefined) params.append('limit', opts.limit.toString());
  if (opts.offset !== undefined) params.append('offset', opts.offset.toString());
  if (opts.min_score !== undefined) params.append('min_score', opts.min_score.toString());
  const qs = params.toString();
  return request<CandidateItem[]>(
    `/projects/${projectId}/media/${assetId}/highlights/recommendations${qs ? `?${qs}` : ''}`
  );
}

export function fetchCandidateDetails(
  projectId: string,
  candidateId: string
): Promise<CandidateItem> {
  return request<CandidateItem>(`/projects/${projectId}/highlights/${candidateId}`);
}

export function updateCandidate(
  projectId: string,
  candidateId: string,
  updates: UpdateCandidatePayload
): Promise<CandidateItem> {
  return request<CandidateItem>(`/projects/${projectId}/highlights/${candidateId}`, {
    method: 'PATCH',
    body: JSON.stringify(updates),
  });
}

export function approveCandidate(projectId: string, candidateId: string): Promise<CandidateItem> {
  return request<CandidateItem>(`/projects/${projectId}/highlights/${candidateId}/approve`, {
    method: 'POST',
  });
}

export function rejectCandidate(
  projectId: string,
  candidateId: string,
  reason?: string
): Promise<CandidateItem> {
  const qs = reason ? `?reason=${encodeURIComponent(reason)}` : '';
  return request<CandidateItem>(`/projects/${projectId}/highlights/${candidateId}/reject${qs}`, {
    method: 'POST',
  });
}

export function restoreCandidate(projectId: string, candidateId: string): Promise<CandidateItem> {
  return request<CandidateItem>(`/projects/${projectId}/highlights/${candidateId}/restore`, {
    method: 'POST',
  });
}

export function deleteCandidate(
  projectId: string,
  candidateId: string
): Promise<{ status: string; candidate_id: string }> {
  return request<{ status: string; candidate_id: string }>(
    `/projects/${projectId}/highlights/${candidateId}`,
    { method: 'DELETE' }
  );
}

export function queueCandidateRender(
  projectId: string,
  candidateId: string,
  queued = true
): Promise<CandidateItem> {
  return request<CandidateItem>(
    `/projects/${projectId}/highlights/${candidateId}/queue-render?queued=${queued}`,
    { method: 'POST' }
  );
}

export function bulkReviewCandidates(
  projectId: string,
  candidateIds: string[],
  action: 'approve' | 'reject' | 'restore',
  rejectionReason?: string
): Promise<{ updated_count: number; candidate_ids: string[]; action: string }> {
  return request<{ updated_count: number; candidate_ids: string[]; action: string }>(
    `/projects/${projectId}/highlights/bulk-review`,
    {
      method: 'POST',
      body: JSON.stringify({
        candidate_ids: candidateIds,
        action,
        rejection_reason: rejectionReason,
      }),
    }
  );
}

export function fetchCandidateAlternatives(
  projectId: string,
  candidateId: string
): Promise<CandidateItem[]> {
  return request<CandidateItem[]>(`/projects/${projectId}/highlights/${candidateId}/alternatives`);
}

export function fetchCandidateEdit(
  projectId: string,
  mediaAssetId: string,
  candidateId: string
): Promise<CandidateClipEdit> {
  return request<CandidateClipEdit>(
    `/projects/${projectId}/media/${mediaAssetId}/candidates/${candidateId}/edit`
  );
}

export function saveCandidateEdit(
  projectId: string,
  mediaAssetId: string,
  candidateId: string,
  payload: CandidateClipEditSavePayload
): Promise<CandidateClipEdit> {
  return request<CandidateClipEdit>(
    `/projects/${projectId}/media/${mediaAssetId}/candidates/${candidateId}/edit`,
    {
      method: 'PUT',
      body: JSON.stringify(payload),
    }
  );
}

export function resetCandidateEdit(
  projectId: string,
  mediaAssetId: string,
  candidateId: string
): Promise<CandidateClipEdit> {
  return request<CandidateClipEdit>(
    `/projects/${projectId}/media/${mediaAssetId}/candidates/${candidateId}/edit/reset`,
    {
      method: 'POST',
    }
  );
}

export function trackCandidateSubjects(
  projectId: string,
  mediaAssetId: string,
  candidateId: string,
  targetAspectRatio: string = '9:16'
): Promise<CandidateClipEdit> {
  return request<CandidateClipEdit>(
    `/projects/${projectId}/media/${mediaAssetId}/candidates/${candidateId}/edit/track`,
    {
      method: 'POST',
      body: JSON.stringify({ target_aspect_ratio: targetAspectRatio }),
    }
  );
}

// ==================== SMART REFRAMING & PORTRAIT COMPOSITION ====================
export function analyzeReframing(
  projectId: string,
  mediaAssetId: string,
  options: {
    candidate_id?: string;
    target_aspect_ratio?: string;
    framing_strategy?: string;
    base_zoom?: number;
    headroom_factor?: number;
    smoothing_window?: number;
    pinned_subject_id?: string;
  } = {}
): Promise<ReframingPlanItem> {
  return request<ReframingPlanItem>(
    `/projects/${projectId}/media/${mediaAssetId}/reframing/analyze`,
    {
      method: 'POST',
      body: JSON.stringify(options),
    },
    60000
  );
}

export function fetchReframingPlan(
  projectId: string,
  planId: string
): Promise<ReframingPlanItem> {
  return request<ReframingPlanItem>(`/projects/${projectId}/reframing/${planId}`);
}

export function fetchCropPreview(
  projectId: string,
  planId: string,
  timestamp: number
): Promise<CropPreviewData> {
  return request<CropPreviewData>(
    `/projects/${projectId}/reframing/${planId}/preview?timestamp=${timestamp}`
  );
}

export function saveCropOverrides(
  projectId: string,
  planId: string,
  overrides: Array<{
    timestamp: number;
    crop_x?: number;
    crop_y?: number;
    zoom?: number;
    headroom?: number;
    target_center_x?: number;
    target_center_y?: number;
    action?: string;
  }>,
  revisionLabel?: string
): Promise<ReframingPlanItem> {
  return request<ReframingPlanItem>(`/projects/${projectId}/reframing/${planId}/overrides`, {
    method: 'POST',
    body: JSON.stringify({
      manual_overrides: overrides,
      revision_label: revisionLabel,
    }),
  });
}

export function fetchReframingRevisions(
  projectId: string,
  planId: string
): Promise<ReframingRevisionItem[]> {
  return request<ReframingRevisionItem[]>(`/projects/${projectId}/reframing/${planId}/revisions`);
}

export function restoreReframingRevision(
  projectId: string,
  planId: string,
  revisionId: string
): Promise<ReframingPlanItem> {
  return request<ReframingPlanItem>(
    `/projects/${projectId}/reframing/${planId}/revisions/${revisionId}/restore`,
    { method: 'POST' }
  );
}

export function renderReframingRevision(
  projectId: string,
  planId: string,
  revisionId?: string
): Promise<RenderResultPayload> {
  return request<RenderResultPayload>(
    `/projects/${projectId}/reframing/${planId}/render`,
    {
      method: 'POST',
      body: JSON.stringify({ revision_id: revisionId }),
    },
    120000
  );
}

export function getRenderedVideoUrl(
  projectId: string,
  planId: string,
  revisionId?: string
): string {
  const qs = revisionId ? `?revision_id=${revisionId}` : '';
  return `${API_BASE}/projects/${projectId}/reframing/${planId}/video${qs}`;
}

export function globalAnalyzeReframing(
  mediaAssetId: string,
  options: {
    candidate_id?: string;
    target_aspect_ratio?: string;
    framing_strategy?: string;
    base_zoom?: number;
    headroom_factor?: number;
    smoothing_window?: number;
    pinned_subject_id?: string;
    start_time?: number;
    end_time?: number;
  } = {}
): Promise<ReframingPlanItem> {
  return request<ReframingPlanItem>(
    `/media/${mediaAssetId}/reframing/analyze`,
    {
      method: 'POST',
      body: JSON.stringify(options),
    },
    60000
  );
}

export function fetchMediaReframingPlans(
  mediaAssetId: string,
  projectId?: string
): Promise<ReframingPlanItem[]> {
  const path = projectId
    ? `/projects/${projectId}/media/${mediaAssetId}/reframing/plans`
    : `/media/${mediaAssetId}/reframing/plans`;
  return request<ReframingPlanItem[]>(path);
}

export function globalFetchReframingPlan(planId: string): Promise<ReframingPlanItem> {
  return request<ReframingPlanItem>(`/reframing/${planId}`);
}

export function globalFetchCropPreview(
  planId: string,
  timestamp: number
): Promise<CropPreviewData> {
  return request<CropPreviewData>(`/reframing/${planId}/preview?timestamp=${timestamp}`);
}

export function globalSaveCropOverrides(
  planId: string,
  overrides: Array<{
    timestamp: number;
    crop_x?: number;
    crop_y?: number;
    zoom?: number;
    headroom?: number;
    target_center_x?: number;
    target_center_y?: number;
    action?: string;
  }>,
  revisionLabel?: string
): Promise<ReframingPlanItem> {
  return request<ReframingPlanItem>(`/reframing/${planId}/overrides`, {
    method: 'POST',
    body: JSON.stringify({
      manual_overrides: overrides,
      revision_label: revisionLabel,
    }),
  });
}

export function globalRenderReframingRevision(
  planId: string,
  revisionId?: string
): Promise<RenderResultPayload> {
  return request<RenderResultPayload>(
    `/reframing/${planId}/render`,
    {
      method: 'POST',
      body: JSON.stringify({ revision_id: revisionId }),
    },
    120000
  );
}

export function getGlobalRenderedVideoUrl(planId: string, revisionId?: string): string {
  const qs = revisionId ? `?revision_id=${revisionId}` : '';
  return `${API_BASE}/reframing/${planId}/video${qs}`;
}

// ==================== RENDERING ENGINE, EXPORT & SHORTS ====================
import {
  BulkDeleteExportsResponse,
  BulkExportDownloadInfoResponse,
  ExportBatchRecord,
  ExportDeletionPreviewResponse,
  ExportItem,
  ExportPresetItem,
  MultiTargetExportPayload,
  RenderExportPayload,
  StreamTopology,
} from '../types/exports';

export function fetchExportPresets(projectId: string): Promise<ExportPresetItem[]> {
  return request<ExportPresetItem[]>(`/projects/${projectId}/exports/presets`);
}

export function submitExportRender(
  projectId: string,
  payload: RenderExportPayload,
  runSynchronously: boolean = false
): Promise<{ export_id: string; job_id: string; status: string; output_filename: string }> {
  const qs = runSynchronously ? '?run_synchronously=true' : '';
  return request<{ export_id: string; job_id: string; status: string; output_filename: string }>(
    `/projects/${projectId}/exports/render${qs}`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    runSynchronously ? 180000 : 30000
  );
}

export function submitExportPreview(
  projectId: string,
  payload: RenderExportPayload
): Promise<{ export_id: string; job_id: string; status: string; preview_result: any }> {
  return request<{ export_id: string; job_id: string; status: string; preview_result: any }>(
    `/projects/${projectId}/exports/preview`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    90000
  );
}

export interface FetchExportsOptions {
  candidateId?: string;
  mediaAssetId?: string;
  timelineId?: string;
  batchId?: string;
  search?: string;
  status?: string;
  aspectRatio?: string;
  sortBy?: string;
  limit?: number;
  offset?: number;
}

export function fetchProjectExports(
  projectId: string,
  candidateIdOrOptions?: string | FetchExportsOptions,
  mediaAssetId?: string,
  extraOptions?: FetchExportsOptions
): Promise<{ items: ExportItem[]; count: number; total?: number; offset?: number; limit?: number }> {
  const params = new URLSearchParams();
  let opts: FetchExportsOptions = {};

  if (typeof candidateIdOrOptions === 'object' && candidateIdOrOptions !== null) {
    opts = candidateIdOrOptions;
  } else {
    if (candidateIdOrOptions) opts.candidateId = candidateIdOrOptions;
    if (mediaAssetId) opts.mediaAssetId = mediaAssetId;
    if (extraOptions) opts = { ...opts, ...extraOptions };
  }

  if (opts.candidateId) params.set('candidate_id', opts.candidateId);
  if (opts.mediaAssetId) params.set('media_asset_id', opts.mediaAssetId);
  if (opts.timelineId) params.set('timeline_id', opts.timelineId);
  if (opts.batchId) params.set('batch_id', opts.batchId);
  if (opts.search) params.set('search', opts.search);
  if (opts.status) params.set('status', opts.status);
  if (opts.aspectRatio) params.set('aspect_ratio', opts.aspectRatio);
  if (opts.sortBy) params.set('sort_by', opts.sortBy);
  params.set('limit', String(opts.limit !== undefined ? opts.limit : 200));
  if (opts.offset !== undefined) params.set('offset', String(opts.offset));

  const qs = params.toString() ? `?${params.toString()}` : '';
  return request<{ items: ExportItem[]; count: number; total?: number; offset?: number; limit?: number }>(
    `/projects/${projectId}/exports${qs}`
  );
}

export function submitMultiTargetBatch(
  projectId: string,
  payload: MultiTargetExportPayload,
  runSynchronously: boolean = false
): Promise<ExportBatchRecord> {
  const qs = runSynchronously ? '?run_synchronously=true' : '';
  return request<ExportBatchRecord>(
    `/projects/${projectId}/exports/multi-target-batch${qs}`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    runSynchronously ? 300000 : 30000
  );
}

export function fetchExportBatches(
  projectId: string,
  limit: number = 50,
  offset: number = 0
): Promise<ExportBatchRecord[]> {
  return request<ExportBatchRecord[]>(
    `/projects/${projectId}/exports/batches?limit=${limit}&offset=${offset}`
  );
}

export function fetchExportBatchDetails(
  projectId: string,
  batchId: string
): Promise<ExportBatchRecord> {
  return request<ExportBatchRecord>(
    `/projects/${projectId}/exports/batches/${batchId}`
  );
}

export function cancelExportBatch(
  projectId: string,
  batchId: string
): Promise<{ batch_id: string; status: string }> {
  return request<{ batch_id: string; status: string }>(
    `/projects/${projectId}/exports/batches/${batchId}/cancel`,
    { method: 'POST' }
  );
}

export function retryExportBatch(
  projectId: string,
  batchId: string,
  runSynchronously: boolean = false
): Promise<ExportBatchRecord> {
  const qs = runSynchronously ? '?run_synchronously=true' : '';
  return request<ExportBatchRecord>(
    `/projects/${projectId}/exports/batches/${batchId}/retry${qs}`,
    { method: 'POST' },
    runSynchronously ? 300000 : 30000
  );
}

export function fetchExportTopology(
  projectId: string,
  exportId: string
): Promise<StreamTopology> {
  return request<StreamTopology>(
    `/projects/${projectId}/exports/${exportId}/topology`
  );
}

export function fetchExportDetails(projectId: string, exportId: string): Promise<ExportItem> {
  return request<ExportItem>(`/projects/${projectId}/exports/${exportId}`);
}

export function cancelExportRender(
  projectId: string,
  exportId: string
): Promise<{ export_id: string; job_id: string; status: string }> {
  return request<{ export_id: string; job_id: string; status: string }>(
    `/projects/${projectId}/exports/${exportId}/cancel`,
    { method: 'POST' }
  );
}

export function deleteExport(
  projectId: string,
  exportId: string
): Promise<{ export_id: string; deleted: boolean }> {
  return request<{ export_id: string; deleted: boolean }>(
    `/projects/${projectId}/exports/${exportId}`,
    { method: 'DELETE' }
  );
}

export function previewBulkDeleteExports(
  projectId: string,
  exportIds: string[]
): Promise<ExportDeletionPreviewResponse> {
  return request<ExportDeletionPreviewResponse>(`/projects/${projectId}/exports/bulk-delete-preview`, {
    method: 'POST',
    body: JSON.stringify({ export_ids: exportIds }),
  });
}

export function previewSingleExportDeletion(
  projectId: string,
  exportId: string
): Promise<ExportDeletionPreviewResponse> {
  return request<ExportDeletionPreviewResponse>(`/projects/${projectId}/exports/${exportId}/deletion-preview`);
}

export function getBulkDownloadInfo(
  projectId: string,
  exportIds: string[]
): Promise<BulkExportDownloadInfoResponse> {
  return request<BulkExportDownloadInfoResponse>(`/projects/${projectId}/exports/bulk-download-info`, {
    method: 'POST',
    body: JSON.stringify({ export_ids: exportIds }),
  });
}

export function getCrossProjectBulkDownloadInfo(
  exportIds: string[]
): Promise<BulkExportDownloadInfoResponse> {
  return request<BulkExportDownloadInfoResponse>(`/exports/bulk-download-info`, {
    method: 'POST',
    body: JSON.stringify({ export_ids: exportIds }),
  });
}

export const fetchCrossProjectBulkDownloadInfo = getCrossProjectBulkDownloadInfo;

export function bulkDeleteExports(
  projectId: string,
  exportIds: string[]
): Promise<BulkDeleteExportsResponse> {
  return request<BulkDeleteExportsResponse>(
    `/projects/${projectId}/exports/bulk-delete`,
    {
      method: 'POST',
      body: JSON.stringify({ export_ids: exportIds }),
    }
  );
}

export async function downloadExportsZip(projectId: string, exportIds: string[]): Promise<void> {
  const response = await fetch(`${API_BASE}/projects/${projectId}/exports/download-zip`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ export_ids: exportIds }),
  });
  if (!response.ok) {
    const errorData = await response.json().catch(() => ({}));
    throw new ApiClientError(
      (errorData as any)?.detail || 'Failed to download ZIP archive',
      'ZIP_DOWNLOAD_FAILED'
    );
  }
  const blob = await response.blob();
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `zezedit_project_${projectId.slice(0, 8)}_videos.zip`;
  document.body.appendChild(a);
  a.click();
  window.URL.revokeObjectURL(url);
  document.body.removeChild(a);
}

export async function downloadCrossProjectExportsZip(exportIds: string[]): Promise<void> {
  const response = await fetch(`${API_BASE}/exports/download-zip`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ export_ids: exportIds }),
  });
  if (!response.ok) {
    const errorData = await response.json().catch(() => ({}));
    throw new ApiClientError(
      (errorData as any)?.detail || 'Failed to download ZIP archive',
      'ZIP_DOWNLOAD_FAILED'
    );
  }
  const disposition = response.headers.get('Content-Disposition');
  let filename = `zezedit_bulk_videos_${exportIds.length}.zip`;
  if (disposition && disposition.includes('filename=')) {
    const match = disposition.match(/filename="?([^"]+)"?/);
    if (match && match[1]) filename = match[1];
  }
  const blob = await response.blob();
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  window.URL.revokeObjectURL(url);
  document.body.removeChild(a);
}


export function getExportVideoUrl(projectId: string, exportId: string): string {
  return `${API_BASE}/projects/${projectId}/exports/${exportId}/video`;
}

export function getExportDownloadUrl(projectId: string, exportId: string): string {
  return `${API_BASE}/projects/${projectId}/exports/${exportId}/download`;
}

export function fetchSwapSongSuggestions(
  projectId: string,
  exportId: string
): Promise<import('../types/exports').SwapSongSuggestionsResponse> {
  return request<import('../types/exports').SwapSongSuggestionsResponse>(
    `/projects/${projectId}/exports/${exportId}/swap-song/suggestions`,
    {},
    60000
  );
}

export function swapExportSong(
  projectId: string,
  exportId: string,
  payload: import('../types/exports').SwapSongRequest
): Promise<import('../types/exports').SwapSongResult> {
  return request<import('../types/exports').SwapSongResult>(
    `/projects/${projectId}/exports/${exportId}/swap-song`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    60000
  );
}

// ==================== TIMELINE & AI VIDEO EDITOR ====================

export function fetchTimeline(projectId: string): Promise<TimelineRecord> {
  return request<TimelineRecord>(`/projects/${projectId}/timeline`);
}

export function createTimeline(
  projectId: string,
  payload: CreateTimelineRequest
): Promise<TimelineRecord> {
  return request<TimelineRecord>(`/projects/${projectId}/timelines`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function updateTimelineSettings(
  projectId: string,
  timelineId: string,
  settings: { name?: string; fps?: number; canvas_width?: number; canvas_height?: number }
): Promise<TimelineRecord> {
  return request<TimelineRecord>(`/projects/${projectId}/timelines/${timelineId}/settings`, {
    method: 'PATCH',
    body: JSON.stringify(settings),
  });
}

export function addTimelineTrack(
  projectId: string,
  timelineId: string,
  track: { name: string; track_type: string; track_subtype?: string; track_order?: number }
): Promise<TimelineTrack> {
  return request<TimelineTrack>(`/projects/${projectId}/timelines/${timelineId}/tracks`, {
    method: 'POST',
    body: JSON.stringify(track),
  });
}

export function updateTimelineTrack(
  projectId: string,
  timelineId: string,
  trackId: string,
  updates: UpdateTrackRequest
): Promise<TimelineTrack> {
  return request<TimelineTrack>(`/projects/${projectId}/timelines/${timelineId}/tracks/${trackId}`, {
    method: 'PATCH',
    body: JSON.stringify(updates),
  });
}

export function deleteTimelineTrack(
  projectId: string,
  timelineId: string,
  trackId: string
): Promise<{ message: string }> {
  return request<{ message: string }>(`/projects/${projectId}/timelines/${timelineId}/tracks/${trackId}`, {
    method: 'DELETE',
  });
}

export function insertTimelineClip(
  projectId: string,
  timelineId: string,
  clip: InsertClipRequest
): Promise<TimelineClip> {
  return request<TimelineClip>(`/projects/${projectId}/timelines/${timelineId}/clips`, {
    method: 'POST',
    body: JSON.stringify(clip),
  });
}

export function moveTimelineClip(
  projectId: string,
  timelineId: string,
  moveReq: MoveClipRequest
): Promise<TimelineClip> {
  return request<TimelineClip>(`/projects/${projectId}/timelines/${timelineId}/clips/move`, {
    method: 'POST',
    body: JSON.stringify(moveReq),
  });
}

export function trimTimelineClip(
  projectId: string,
  timelineId: string,
  trimReq: TrimClipRequest
): Promise<TimelineClip> {
  return request<TimelineClip>(`/projects/${projectId}/timelines/${timelineId}/clips/trim`, {
    method: 'POST',
    body: JSON.stringify(trimReq),
  });
}

export function splitTimelineClip(
  projectId: string,
  timelineId: string,
  splitReq: SplitClipRequest
): Promise<TimelineClip[]> {
  return request<TimelineClip[]>(`/projects/${projectId}/timelines/${timelineId}/clips/split`, {
    method: 'POST',
    body: JSON.stringify(splitReq),
  });
}

export function deleteTimelineClip(
  projectId: string,
  timelineId: string,
  clipId: string
): Promise<{ message: string }> {
  return request<{ message: string }>(`/projects/${projectId}/timelines/${timelineId}/clips/${clipId}`, {
    method: 'DELETE',
  });
}

export function duplicateTimelineClip(
  projectId: string,
  timelineId: string,
  clipId: string
): Promise<TimelineClip> {
  return request<TimelineClip>(`/projects/${projectId}/timelines/${timelineId}/clips/${clipId}/duplicate`, {
    method: 'POST',
  });
}

export function linkTimelineClips(
  projectId: string,
  timelineId: string,
  payload: LinkClipsRequest
): Promise<TimelineClip[]> {
  return request<TimelineClip[]>(`/projects/${projectId}/timelines/${timelineId}/clips/link`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function unlinkTimelineClip(
  projectId: string,
  timelineId: string,
  payload: UnlinkClipRequest
): Promise<TimelineClip> {
  return request<TimelineClip>(`/projects/${projectId}/timelines/${timelineId}/clips/unlink`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function rippleDeleteTimelineClip(
  projectId: string,
  timelineId: string,
  payload: RippleDeleteClipRequest
): Promise<TimelineClip[]> {
  return request<TimelineClip[]>(`/projects/${projectId}/timelines/${timelineId}/clips/ripple-delete`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function rippleTrimTimelineClip(
  projectId: string,
  timelineId: string,
  payload: RippleTrimClipRequest
): Promise<TimelineClip> {
  return request<TimelineClip>(`/projects/${projectId}/timelines/${timelineId}/clips/ripple-trim`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function fetchAudioWaveform(
  mediaAssetId: string,
  projectId?: string,
  sampleRate: number = 100
): Promise<WaveformResponse> {
  const path = projectId
    ? `/projects/${projectId}/media/${mediaAssetId}/audio/waveform?sample_rate=${sampleRate}`
    : `/media/${mediaAssetId}/audio/waveform?sample_rate=${sampleRate}`;
  return request<WaveformResponse>(path);
}

export function generateAudioWaveform(
  mediaAssetId: string,
  projectId?: string,
  sampleRate: number = 100
): Promise<WaveformResponse> {
  const path = projectId
    ? `/projects/${projectId}/media/${mediaAssetId}/audio/waveform/generate?sample_rate=${sampleRate}`
    : `/media/${mediaAssetId}/audio/waveform/generate?sample_rate=${sampleRate}`;
  return request<WaveformResponse>(path, { method: 'POST' });
}

export function addCandidateToTimeline(
  projectId: string,
  timelineId: string,
  payload: AddCandidateClipRequest
): Promise<TimelineClip> {
  return request<TimelineClip>(`/projects/${projectId}/timelines/${timelineId}/clips/from-candidate`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function addCandidatesBatchToTimeline(
  projectId: string,
  timelineId: string,
  payload: AddCandidatesBatchRequest
): Promise<TimelineClip[]> {
  return request<TimelineClip[]>(`/projects/${projectId}/timelines/${timelineId}/clips/from-candidates`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function reorderTimelineClips(
  projectId: string,
  timelineId: string,
  payload: ReorderClipsRequest
): Promise<TimelineClip[]> {
  return request<TimelineClip[]>(`/projects/${projectId}/timelines/${timelineId}/clips/reorder`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function validateTimelineSequence(
  projectId: string,
  timelineId: string
): Promise<TimelineValidationResult> {
  return request<TimelineValidationResult>(`/projects/${projectId}/timelines/${timelineId}/validate`);
}

export function updateTimelineClipProps(
  projectId: string,
  timelineId: string,
  clipId: string,
  props: UpdateClipPropsRequest
): Promise<TimelineClip> {
  return request<TimelineClip>(`/projects/${projectId}/timelines/${timelineId}/clips/${clipId}`, {
    method: 'PATCH',
    body: JSON.stringify(props),
  });
}

export function addTimelineTextOverlay(
  projectId: string,
  timelineId: string,
  overlay: AddTextOverlayRequest
): Promise<TimelineClip> {
  return request<TimelineClip>(`/projects/${projectId}/timelines/${timelineId}/overlays/text`, {
    method: 'POST',
    body: JSON.stringify(overlay),
  });
}

export function fetchCaptionPresets(projectId: string): Promise<CaptionPreset[]> {
  return request<CaptionPreset[]>(`/projects/${projectId}/timeline/captions/presets`);
}

export function generateTimelineCaptions(
  projectId: string,
  timelineId: string,
  payload: {
    source_media_id?: string | null;
    preset_id?: string;
    animation_preset?: string;
    max_words_per_line?: number;
    track_name?: string;
  }
): Promise<{ track: TimelineTrack; clips_count: number; clips: TimelineClip[] }> {
  return request<{ track: TimelineTrack; clips_count: number; clips: TimelineClip[] }>(
    `/projects/${projectId}/timeline/${timelineId}/captions/generate`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export function mergeTimelineCaptions(
  projectId: string,
  timelineId: string,
  clipIds: string[]
): Promise<TimelineClip> {
  return request<TimelineClip>(`/projects/${projectId}/timeline/${timelineId}/captions/merge`, {
    method: 'POST',
    body: JSON.stringify({ clip_ids: clipIds }),
  });
}

export function getExportCaptionSidecarUrl(
  projectId: string,
  timelineId: string,
  format: 'srt' | 'vtt' = 'srt',
  trackId?: string
): string {
  const q = new URLSearchParams({ format });
  if (trackId) q.set('track_id', trackId);
  return `/api/v1/projects/${projectId}/timeline/${timelineId}/captions/export?${q.toString()}`;
}

export function fetchTimelineTransitions(
  projectId: string,
  timelineId: string
): Promise<TimelineTransition[]> {
  return request<TimelineTransition[]>(`/projects/${projectId}/timelines/${timelineId}/transitions`);
}

export function createTimelineTransition(
  projectId: string,
  timelineId: string,
  payload: CreateTransitionRequest
): Promise<TimelineTransition> {
  return request<TimelineTransition>(`/projects/${projectId}/timelines/${timelineId}/transitions`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function updateTimelineTransition(
  projectId: string,
  timelineId: string,
  transitionId: string,
  payload: UpdateTransitionRequest
): Promise<TimelineTransition> {
  return request<TimelineTransition>(`/projects/${projectId}/timelines/${timelineId}/transitions/${transitionId}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

export function deleteTimelineTransition(
  projectId: string,
  timelineId: string,
  transitionId: string
): Promise<{ status: string; transition_id: string }> {
  return request<{ status: string; transition_id: string }>(
    `/projects/${projectId}/timelines/${timelineId}/transitions/${transitionId}`,
    {
      method: 'DELETE',
    }
  );
}

export function fetchVideoEffectPresets(projectId: string): Promise<VideoEffectPreset[]> {
  return request<VideoEffectPreset[]>(`/projects/${projectId}/timeline/effects/presets`);
}

export function fetchSupportedTransitions(projectId: string): Promise<SupportedTransitionPreset[]> {
  return request<SupportedTransitionPreset[]>(`/projects/${projectId}/timeline/transitions/presets`);
}

export function addTimelineKeyframe(
  projectId: string,
  timelineId: string,
  clipId: string,
  payload: CreateKeyframeRequest
): Promise<TimelineClip> {
  return request<TimelineClip>(
    `/projects/${projectId}/timelines/${timelineId}/clips/${clipId}/keyframes`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export function updateTimelineKeyframe(
  projectId: string,
  timelineId: string,
  clipId: string,
  keyframeId: string,
  payload: UpdateKeyframeRequest
): Promise<TimelineClip> {
  return request<TimelineClip>(
    `/projects/${projectId}/timelines/${timelineId}/clips/${clipId}/keyframes/${keyframeId}`,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }
  );
}

export function deleteTimelineKeyframe(
  projectId: string,
  timelineId: string,
  clipId: string,
  keyframeId: string
): Promise<TimelineClip> {
  return request<TimelineClip>(
    `/projects/${projectId}/timelines/${timelineId}/clips/${clipId}/keyframes/${keyframeId}`,
    {
      method: 'DELETE',
    }
  );
}

export function setTimelineSpeedCurve(
  projectId: string,
  timelineId: string,
  clipId: string,
  payload: SetSpeedCurveRequest
): Promise<TimelineClip> {
  return request<TimelineClip>(
    `/projects/${projectId}/timelines/${timelineId}/clips/${clipId}/speed-curve`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export function clearTimelineSpeedCurve(
  projectId: string,
  timelineId: string,
  clipId: string
): Promise<TimelineClip> {
  return request<TimelineClip>(
    `/projects/${projectId}/timelines/${timelineId}/clips/${clipId}/speed-curve`,
    {
      method: 'DELETE',
    }
  );
}

export function applyTimelineMotionPreset(
  projectId: string,
  timelineId: string,
  clipId: string,
  payload: ApplyMotionPresetRequest
): Promise<TimelineClip> {
  return request<TimelineClip>(
    `/projects/${projectId}/timelines/${timelineId}/clips/${clipId}/motion-preset`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export function fetchMotionGraphicsPresets(
  projectId?: string,
  category?: string
): Promise<MotionGraphicsPreset[]> {
  const query = category ? `?category=${encodeURIComponent(category)}` : '';
  if (projectId) {
    return request<MotionGraphicsPreset[]>(`/projects/${projectId}/timeline/motion/presets${query}`);
  }
  return request<MotionGraphicsPreset[]>(`/timeline/motion/presets${query}`);
}

export function fetchTimelineHistory(
  projectId: string,
  timelineId: string
): Promise<TimelineHistoryResponse> {
  return request<TimelineHistoryResponse>(`/projects/${projectId}/timelines/${timelineId}/history`);
}

export function undoTimeline(
  projectId: string,
  timelineId: string
): Promise<TimelineRecord> {
  return request<TimelineRecord>(`/projects/${projectId}/timelines/${timelineId}/history/undo`, {
    method: 'POST',
  });
}

export function redoTimeline(
  projectId: string,
  timelineId: string
): Promise<TimelineRecord> {
  return request<TimelineRecord>(`/projects/${projectId}/timelines/${timelineId}/history/redo`, {
    method: 'POST',
  });
}

export function fetchAIConversation(
  projectId: string,
  timelineId: string
): Promise<AIConversation> {
  return request<AIConversation>(`/projects/${projectId}/timelines/${timelineId}/ai/conversation`);
}

export function sendAIMessage(
  projectId: string,
  timelineId: string,
  msg: { message: string; playhead_time?: number; selected_clip_id?: string; selected_track_id?: string }
): Promise<AIMessage> {
  return request<AIMessage>(`/projects/${projectId}/timelines/${timelineId}/ai/messages`, {
    method: 'POST',
    body: JSON.stringify(msg),
  });
}

export function approveAIPlan(
  projectId: string,
  timelineId: string,
  planId: string
): Promise<TimelineRecord> {
  return request<TimelineRecord>(`/projects/${projectId}/timelines/${timelineId}/ai/plans/${planId}/approve`, {
    method: 'POST',
  });
}

export function rejectAIPlan(
  projectId: string,
  timelineId: string,
  planId: string
): Promise<AIEditingPlan> {
  return request<AIEditingPlan>(`/projects/${projectId}/timelines/${timelineId}/ai/plans/${planId}/reject`, {
    method: 'POST',
  });
}

export function fetchAIPlans(
  projectId: string,
  timelineId: string
): Promise<AIEditingPlan[]> {
  return request<AIEditingPlan[]>(`/projects/${projectId}/timelines/${timelineId}/ai/plans`);
}

export function restoreAIPlan(
  projectId: string,
  timelineId: string,
  planId: string
): Promise<TimelineRecord> {
  return request<TimelineRecord>(`/projects/${projectId}/timelines/${timelineId}/ai/plans/${planId}/restore`, {
    method: 'POST',
  });
}

export function renderTimeline(
  projectId: string,
  timelineId: string,
  renderReq: TimelineRenderRequest
): Promise<{ job_id: string; timeline_id: string; status: string; message: string }> {
  return request<{ job_id: string; timeline_id: string; status: string; message: string }>(
    `/projects/${projectId}/timelines/${timelineId}/render`,
    {
      method: 'POST',
      body: JSON.stringify(renderReq),
    }
  );
}

// --- Milestone 10: Character Extraction Studio & Character Library ---

export function runCharacterExtraction(
  projectId: string,
  config: ExtractionJobConfig
): Promise<ExtractionJobStatus> {
  return request<ExtractionJobStatus>(`/projects/${projectId}/characters/extract`, {
    method: 'POST',
    body: JSON.stringify(config),
  });
}

export function getCharacterExtractionJob(
  projectId: string,
  jobId: string
): Promise<ExtractionJobStatus> {
  return request<ExtractionJobStatus>(`/projects/${projectId}/characters/jobs/${jobId}`);
}

export function getCharacterCandidates(
  projectId: string,
  jobId?: string,
  includeDetached = false
): Promise<CharacterCandidate[]> {
  const params = new URLSearchParams();
  if (jobId) params.append('job_id', jobId);
  if (includeDetached) params.append('include_detached', 'true');
  const qs = params.toString() ? `?${params.toString()}` : '';
  return request<CharacterCandidate[]>(`/projects/${projectId}/characters/candidates${qs}`);
}

export function renameCharacterCandidate(
  projectId: string,
  candidateId: string,
  label: string
): Promise<CharacterCandidate> {
  return request<CharacterCandidate>(`/projects/${projectId}/characters/candidates/${candidateId}`, {
    method: 'PATCH',
    body: JSON.stringify({ label }),
  });
}

export function confirmCharacterCandidate(
  projectId: string,
  candidateId: string,
  data: ConfirmCandidateRequest
): Promise<CharacterProfile> {
  return request<CharacterProfile>(`/projects/${projectId}/characters/candidates/${candidateId}/confirm`, {
    method: 'POST',
    body: JSON.stringify(data),
  });
}

export function mergeCharacterCandidates(
  projectId: string,
  req: MergeCandidatesRequest
): Promise<CharacterCandidate> {
  return request<CharacterCandidate>(`/projects/${projectId}/characters/candidates/merge`, {
    method: 'POST',
    body: JSON.stringify(req),
  });
}

export function splitCharacterCandidate(
  projectId: string,
  candidateId: string,
  req: SplitCandidateRequest
): Promise<CharacterCandidate[]> {
  return request<CharacterCandidate[]>(`/projects/${projectId}/characters/candidates/${candidateId}/split`, {
    method: 'POST',
    body: JSON.stringify(req),
  });
}

export function detachCharacterObservation(
  projectId: string,
  candidateId: string,
  observationId: string
): Promise<CharacterCandidate> {
  return request<CharacterCandidate>(
    `/projects/${projectId}/characters/candidates/${candidateId}/observations/${observationId}`,
    {
      method: 'DELETE',
    }
  );
}

export function rejectCharacterCandidate(
  projectId: string,
  candidateId: string
): Promise<CharacterCandidate> {
  return request<CharacterCandidate>(`/projects/${projectId}/characters/candidates/${candidateId}/reject`, {
    method: 'POST',
  });
}

export function getCharacterLibrary(
  projectId: string,
  query?: string
): Promise<CharacterProfile[]> {
  const qs = query ? `?query=${encodeURIComponent(query)}` : '';
  return request<CharacterProfile[]>(`/projects/${projectId}/characters/library${qs}`);
}

export function getCharacterProfile(
  projectId: string,
  characterId: string
): Promise<CharacterProfile> {
  return request<CharacterProfile>(`/projects/${projectId}/characters/library/${characterId}`);
}

export function updateCharacterProfile(
  projectId: string,
  characterId: string,
  data: UpdateProfileRequest
): Promise<CharacterProfile> {
  return request<CharacterProfile>(`/projects/${projectId}/characters/library/${characterId}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  });
}

export function exportCharacterJson(
  projectId: string,
  characterId: string
): Promise<CharacterExportPayload> {
  return request<CharacterExportPayload>(`/projects/${projectId}/characters/library/${characterId}/export`);
}

// --- Milestone P2.6: Media-Scoped Character Studio API Routes ---

export function runMediaCharacterExtraction(
  mediaAssetId: string,
  sampleIntervalSec = 1.0,
  forceRerun = false
): Promise<ExtractionJobStatus> {
  return request<ExtractionJobStatus>(`/media/${mediaAssetId}/characters/extract`, {
    method: 'POST',
    body: JSON.stringify({
      media_asset_id: mediaAssetId,
      sample_interval_sec: sampleIntervalSec,
      force_rerun: forceRerun,
    }),
  });
}

export function getMediaCharacterJobStatus(
  mediaAssetId: string
): Promise<ExtractionJobStatus | null> {
  return request<ExtractionJobStatus | null>(`/media/${mediaAssetId}/characters/status`);
}

export function getMediaCharacterCandidates(
  mediaAssetId: string,
  includeDetached = false
): Promise<CharacterCandidate[]> {
  const qs = includeDetached ? '?include_detached=true' : '';
  return request<CharacterCandidate[]>(`/media/${mediaAssetId}/characters/candidates${qs}`);
}

export function renameMediaCharacterCandidate(
  mediaAssetId: string,
  candidateId: string,
  label: string
): Promise<CharacterCandidate> {
  return request<CharacterCandidate>(`/media/${mediaAssetId}/characters/candidates/${candidateId}`, {
    method: 'PATCH',
    body: JSON.stringify({ label }),
  });
}

export function confirmMediaCharacterCandidate(
  mediaAssetId: string,
  candidateId: string,
  data: ConfirmCandidateRequest
): Promise<CharacterProfile> {
  return request<CharacterProfile>(`/media/${mediaAssetId}/characters/candidates/${candidateId}/confirm`, {
    method: 'POST',
    body: JSON.stringify(data),
  });
}

export function mergeMediaCharacterCandidates(
  mediaAssetId: string,
  req: MergeCandidatesRequest
): Promise<CharacterCandidate> {
  return request<CharacterCandidate>(`/media/${mediaAssetId}/characters/candidates/merge`, {
    method: 'POST',
    body: JSON.stringify(req),
  });
}

export function splitMediaCharacterCandidate(
  mediaAssetId: string,
  req: SplitCandidateRequest
): Promise<CharacterCandidate[]> {
  return request<CharacterCandidate[]>(`/media/${mediaAssetId}/characters/candidates/split`, {
    method: 'POST',
    body: JSON.stringify(req),
  });
}

export function rejectMediaCharacterCandidate(
  mediaAssetId: string,
  candidateId: string
): Promise<CharacterCandidate> {
  return request<CharacterCandidate>(`/media/${mediaAssetId}/characters/candidates/${candidateId}/reject`, {
    method: 'POST',
  });
}

export function getMediaCharacterLibrary(
  mediaAssetId: string,
  query?: string
): Promise<CharacterProfile[]> {
  const qs = query ? `?query=${encodeURIComponent(query)}` : '';
  return request<CharacterProfile[]>(`/media/${mediaAssetId}/characters/library${qs}`);
}

export function exportMediaCharacterJson(
  mediaAssetId: string,
  characterId: string
): Promise<CharacterExportPayload> {
  return request<CharacterExportPayload>(`/media/${mediaAssetId}/characters/library/${characterId}/export`);
}


// ==================== SYSTEM RESOURCE MONITORING ====================

export function fetchSystemResources(): Promise<import('../types/system').SystemResourceMetrics> {
  return request<import('../types/system').SystemResourceMetrics>('/system/resources');
}


// ==================== WORKING QUEUE & STATS ====================

export function fetchQueueStats(): Promise<import('../types/system').QueueStats> {
  return request<import('../types/system').QueueStats>('/jobs/stats');
}

export function fetchJobLogs(jobId: string): Promise<import('../types/system').JobLogs> {
  return request<import('../types/system').JobLogs>(`/jobs/${jobId}/logs`);
}


// ==================== AI PROVIDERS ====================

export function fetchAIProviders(): Promise<import('../types/system').AIProvider[]> {
  return request<import('../types/system').AIProvider[]>('/ai-providers');
}

export function testAIProvider(
  providerId: string,
  baseUrl?: string
): Promise<import('../types/system').AIProviderTestResult> {
  return request<import('../types/system').AIProviderTestResult>('/ai-providers/test', {
    method: 'POST',
    body: JSON.stringify({ provider_id: providerId, base_url: baseUrl }),
  });
}

export function updateAIProvider(
  providerId: string,
  data: { base_url?: string; active_model?: string }
): Promise<import('../types/system').AIProvider> {
  return request<import('../types/system').AIProvider>(`/ai-providers/${providerId}`, {
    method: 'PATCH',
    body: JSON.stringify(data),
  });
}


// ==================== DOCUMENTATION CENTER ====================

export function fetchDocCategories(): Promise<import('../types/system').DocCategory[]> {
  return request<import('../types/system').DocCategory[]>('/docs/categories');
}

export function fetchDocArticles(
  category?: string,
  query?: string
): Promise<import('../types/system').DocArticle[]> {
  const params = new URLSearchParams();
  if (category) params.append('category', category);
  if (query) params.append('query', query);
  const qs = params.toString() ? `?${params.toString()}` : '';
  return request<import('../types/system').DocArticle[]>(`/docs/articles${qs}`);
}

export function fetchDocArticleDetail(
  articleId: string
): Promise<import('../types/system').DocArticleDetail> {
  return request<import('../types/system').DocArticleDetail>(`/docs/articles/${articleId}`);
}


// ==================== MILESTONE 18 WORKFLOW & BATCH EXPORT ====================

export function fetchVideoWorkflowState(
  projectId: string,
  mediaAssetId: string
): Promise<import('../types/system').VideoWorkflowState> {
  return request<import('../types/system').VideoWorkflowState>(
    `/projects/${projectId}/media/${mediaAssetId}/workflow`
  );
}

export function submitBatchExport(
  projectId: string,
  payload: import('../types/system').BatchExportPayload
): Promise<import('../types/system').BatchExportResponse> {
  return request<import('../types/system').BatchExportResponse>(
    `/projects/${projectId}/exports/batch`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}


// ==================== P2.8 OLLAMA INVENTORY & MODEL PULL ====================

export function fetchOllamaInventory(): Promise<import('../types/system').OllamaInventoryResponse> {
  return request<import('../types/system').OllamaInventoryResponse>('/ai-providers/ollama/inventory');
}

export function syncOllamaInventory(): Promise<import('../types/system').OllamaInventoryResponse> {
  return request<import('../types/system').OllamaInventoryResponse>('/ai-providers/ollama/sync', {
    method: 'POST',
  });
}

export function checkOllamaModelAvailability(
  modelName: string
): Promise<{ model_name: string; available: boolean; source: string; is_stale: boolean; ollama_status: string; model_detail: any; available_models: string[] }> {
  return request(`/ai-providers/ollama/models/${encodeURIComponent(modelName)}/availability`);
}

export function startModelPull(
  modelName: string
): Promise<import('../types/system').ModelPullProgress> {
  return request<import('../types/system').ModelPullProgress>('/ai-providers/ollama/pull', {
    method: 'POST',
    body: JSON.stringify({ model_name: modelName }),
  });
}

export function fetchModelPullStatus(
  jobId: string
): Promise<import('../types/system').ModelPullProgress> {
  return request<import('../types/system').ModelPullProgress>(`/ai-providers/ollama/pull/${jobId}`);
}

export function cancelModelPull(
  jobId: string
): Promise<{ job_id: string; status: string; cancelled: boolean }> {
  return request(`/ai-providers/ollama/pull/${jobId}/cancel`, {
    method: 'POST',
  });
}

export function fetchActiveModelPulls(): Promise<import('../types/system').ModelPullProgress[]> {
  return request<import('../types/system').ModelPullProgress[]>('/ai-providers/ollama/pulls');
}

// ==================== P2.8 UNIFIED DIAGNOSTICS ====================

export function fetchUnifiedDiagnostics(): Promise<import('../types/system').UnifiedDiagnosticsResponse> {
  return request<import('../types/system').UnifiedDiagnosticsResponse>('/health/system-diagnostics');
}

// ==================== P4.1 HARDWARE ACCELERATION ====================

export function fetchHardwareAccelerationDiagnostics(): Promise<import('../types/system').HardwareAccelerationDiagnostics> {
  return request<import('../types/system').HardwareAccelerationDiagnostics>('/health/hardware-acceleration');
}

export function probeHardwareAcceleration(): Promise<import('../types/system').HardwareAccelerationDiagnostics> {
  return request<import('../types/system').HardwareAccelerationDiagnostics>('/health/hardware-acceleration/probe', {
    method: 'POST',
  });
}

// ==================== SOCIAL PUBLISHING & ACCOUNTS ====================

export function fetchSocialPlatforms(): Promise<import('../types/social').SocialPlatformInfo[]> {
  return request<import('../types/social').SocialPlatformInfo[]>('/social/platforms');
}

export function fetchSocialConfigStatus(): Promise<import('../types/social').SocialConfigStatusResponse> {
  return request<import('../types/social').SocialConfigStatusResponse>('/social/config/status');
}

export function fetchYouTubePreflight(): Promise<import('../types/social').YouTubePreflightResponse> {
  return request<import('../types/social').YouTubePreflightResponse>('/social/config/preflight/youtube');
}

export function fetchPlatformPreflight(
  platform: string,
  exportId?: string
): Promise<import('../types/social').PlatformPreflightResponse> {
  const query = exportId ? `?export_id=${encodeURIComponent(exportId)}` : '';
  return request<import('../types/social').PlatformPreflightResponse>(`/social/config/preflight/${platform}${query}`);
}

export function fetchInstagramPreflight(
  exportId?: string
): Promise<import('../types/social').PlatformPreflightResponse> {
  return fetchPlatformPreflight('instagram', exportId);
}

export function fetchFacebookPreflight(
  exportId?: string
): Promise<import('../types/social').PlatformPreflightResponse> {
  return fetchPlatformPreflight('facebook', exportId);
}

export function fetchSocialTroubleshooting(): Promise<import('../types/social').TroubleshootingItem[]> {
  return request<import('../types/social').TroubleshootingItem[]>('/social/troubleshooting');
}

export function startSocialOAuth(
  payload: import('../types/social').OAuthStartRequest
): Promise<import('../types/social').OAuthStartResponse> {
  return request<import('../types/social').OAuthStartResponse>('/social/oauth/start', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function fetchOAuthSessionStatus(
  sessionId: string
): Promise<import('../types/social').OAuthSessionStatusResponse> {
  return request<import('../types/social').OAuthSessionStatusResponse>(`/social/oauth/sessions/${sessionId}`);
}

export function finalizeSocialOAuthSession(
  sessionId: string,
  payload: import('../types/social').OAuthFinalizeRequest
): Promise<import('../types/social').OAuthFinalizeResponse> {
  return request<import('../types/social').OAuthFinalizeResponse>(
    `/social/oauth/sessions/${sessionId}/finalize`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export function fetchSocialAccounts(): Promise<import('../types/social').SocialAccountResponse[]> {
  return request<import('../types/social').SocialAccountResponse[]>('/social/accounts');
}

export function updateSocialAccount(
  accountId: string,
  payload: import('../types/social').SocialAccountUpdateRequest
): Promise<import('../types/social').SocialAccountResponse> {
  return request<import('../types/social').SocialAccountResponse>(`/social/accounts/${accountId}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

export function validateSocialAccount(
  accountId: string
): Promise<import('../types/social').SocialAccountResponse> {
  return request<import('../types/social').SocialAccountResponse>(`/social/accounts/${accountId}/validate`, {
    method: 'POST',
  });
}

export function fetchDestinationPreferences(): Promise<
  import('../types/social').DestinationPreferencesResponse
> {
  return request<import('../types/social').DestinationPreferencesResponse>(
    '/social/destinations/preferences'
  );
}

export function updateDestinationPreferences(payload: {
  preference_mode?: import('../types/social').DestinationPreferenceMode;
  last_selected_account_ids?: string[];
}): Promise<import('../types/social').DestinationPreferencesResponse> {
  return request<import('../types/social').DestinationPreferencesResponse>(
    '/social/destinations/preferences',
    {
      method: 'PUT',
      body: JSON.stringify(payload),
    }
  );
}

export function fetchDestinationSession(): Promise<
  import('../types/social').DestinationSessionResponse
> {
  return request<import('../types/social').DestinationSessionResponse>(
    '/social/destinations/session'
  );
}

export function validateDestinationSelection(
  payload: import('../types/social').DestinationSelectionValidationRequest
): Promise<import('../types/social').DestinationSelectionValidationResponse> {
  return request<import('../types/social').DestinationSelectionValidationResponse>(
    '/social/destinations/validate',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export function generateSocialMetadata(payload: {
  project_id: string;
  export_id: string;
  platforms: Array<'youtube' | 'instagram' | 'facebook'>;
  topic?: string;
  tone?: string;
  audience?: string;
  publishing_context?: string;
  metadata_language?: string;
  parent_video_title?: string;
  parent_video_url?: string;
  locked_fields?: string[];
  force_overwrite?: boolean;
}): Promise<import('../types/social').SocialMetadataDraftResponse[]> {
  return request<import('../types/social').SocialMetadataDraftResponse[]>(
    '/social/metadata/generate',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    20000
  );
}

export function fetchSocialMetadataDrafts(
  exportId: string
): Promise<import('../types/social').SocialMetadataDraftResponse[]> {
  return request<import('../types/social').SocialMetadataDraftResponse[]>(
    `/social/metadata/${exportId}`
  );
}

export function updateSocialMetadataDraft(
  exportId: string,
  platform: string,
  payload: { project_id: string; metadata: Record<string, any>; locked_fields?: string[] }
): Promise<import('../types/social').SocialMetadataDraftResponse> {
  return request<import('../types/social').SocialMetadataDraftResponse>(
    `/social/metadata/${exportId}/${platform}`,
    {
      method: 'PUT',
      body: JSON.stringify(payload),
    }
  );
}

export function selectSocialMetadataVariant(
  exportId: string,
  platform: string,
  payload: { project_id: string; variant_id: 'recommended' | 'alt_1' | 'alt_2' | 'alt_3' }
): Promise<import('../types/social').SocialMetadataDraftResponse> {
  return request<import('../types/social').SocialMetadataDraftResponse>(
    `/social/metadata/${exportId}/${platform}/select-variant`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export function regenerateSocialMetadata(
  exportId: string,
  platform: string,
  payload: {
    project_id: string;
    field_name?: string;
    topic?: string;
    tone?: string;
    audience?: string;
    publishing_context?: string;
    metadata_language?: string;
    parent_video_title?: string;
    parent_video_url?: string;
    locked_fields?: string[];
    force_overwrite?: boolean;
  }
): Promise<import('../types/social').SocialMetadataDraftResponse> {
  return request<import('../types/social').SocialMetadataDraftResponse>(
    `/social/metadata/${exportId}/${platform}/regenerate`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    20000
  );
}

export function restoreSocialMetadataRecommended(
  exportId: string,
  platform: string,
  projectId: string
): Promise<import('../types/social').SocialMetadataDraftResponse> {
  return request<import('../types/social').SocialMetadataDraftResponse>(
    `/social/metadata/${exportId}/${platform}/restore?project_id=${encodeURIComponent(projectId)}`,
    { method: 'POST' }
  );
}

export function reviewSocialMetadata(
  exportId: string,
  platform: string,
  payload: {
    project_id: string;
    run_ai_review?: boolean;
    force_refresh?: boolean;
  }
): Promise<import('../types/social').SocialMetadataDraftResponse> {
  return request<import('../types/social').SocialMetadataDraftResponse>(
    `/social/metadata/${exportId}/${platform}/review`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    20000
  );
}

export function acknowledgeSocialMetadataReview(
  exportId: string,
  platform: string,
  payload: {
    project_id: string;
    acknowledged: boolean;
  }
): Promise<import('../types/social').SocialMetadataDraftResponse> {
  return request<import('../types/social').SocialMetadataDraftResponse>(
    `/social/metadata/${exportId}/${platform}/acknowledge`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export function fetchSocialReviewContract(
  exportId: string,
  projectId: string,
  platforms?: string[]
): Promise<import('../types/social').ExportReviewContractResponse> {
  const query = new URLSearchParams({ project_id: projectId });
  (platforms || []).forEach((p) => query.append('platforms', p));
  return request<import('../types/social').ExportReviewContractResponse>(
    `/social/metadata/${exportId}/review-contract?${query.toString()}`
  );
}

export function connectSocialAccount(
  payload: import('../types/social').SocialAccountConnectRequest
): Promise<import('../types/social').SocialAccountResponse> {
  return request<import('../types/social').SocialAccountResponse>('/social/accounts/connect', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function disconnectSocialAccount(
  accountId: string
): Promise<{ account_id: string; deleted: boolean }> {
  return request<{ account_id: string; deleted: boolean }>(`/social/accounts/${accountId}`, {
    method: 'DELETE',
  });
}

export function publishVideoToSocial(
  payload: import('../types/social').SocialPublishRequest
): Promise<import('../types/social').SocialPublishResponse> {
  return request<import('../types/social').SocialPublishResponse>(
    '/social/publish',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    180000 // 3-minute timeout for synchronous media upload
  );
}

export function fetchManualFallbackData(
  payload: import('../types/social').ManualFallbackDataRequest
): Promise<import('../types/social').ManualFallbackDataResponse> {
  return request<import('../types/social').ManualFallbackDataResponse>('/social/manual-fallback', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function fetchPublicationHistory(
  projectId?: string,
  exportId?: string
): Promise<import('../types/social').SocialPublicationRecord[]> {
  const query = new URLSearchParams();
  if (projectId) query.set('project_id', projectId);
  if (exportId) query.set('export_id', exportId);
  const qStr = query.toString() ? `?${query.toString()}` : '';
  return request<import('../types/social').SocialPublicationRecord[]>(`/social/history${qStr}`);
}

export function checkPublishDuplicates(
  exportId: string,
  projectId?: string
): Promise<import('../types/social').DuplicateCheckResponse> {
  const params = new URLSearchParams({ export_id: exportId });
  if (projectId) {
    params.set('project_id', projectId);
  }
  return request<import('../types/social').DuplicateCheckResponse>(
    `/social/publishing/duplicate-check?${params.toString()}`
  );
}

export function submitMultiPublishRequest(
  payload: import('../types/social').MultiPublishSubmitRequest
): Promise<import('../types/social').PublishRequestResponse> {
  return request<import('../types/social').PublishRequestResponse>(
    '/social/publishing/submit',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    30000 // 30-second timeout for atomic job creation
  );
}

export function fetchPublishRequestStatus(
  requestId: string
): Promise<import('../types/social').PublishRequestResponse> {
  return request<import('../types/social').PublishRequestResponse>(
    `/social/publishing/requests/${requestId}`
  );
}

export function listExportPublishRequests(
  exportId: string
): Promise<import('../types/social').PublishRequestResponse[]> {
  return request<import('../types/social').PublishRequestResponse[]>(
    `/social/publishing/exports/${exportId}/requests`
  );
}

export function retryPublishJob(
  jobId: string
): Promise<import('../types/social').PublishJobResponse> {
  return request<import('../types/social').PublishJobResponse>(
    `/social/publishing/jobs/${jobId}/retry`,
    { method: 'POST' }
  );
}

export function reconcilePublishJob(
  jobId: string
): Promise<import('../types/social').PublishJobResponse> {
  return request<import('../types/social').PublishJobResponse>(
    `/social/publishing/jobs/${jobId}/reconcile`,
    { method: 'POST' }
  );
}

export function syncPublishJob(
  jobId: string
): Promise<import('../types/social').JobSyncResponse> {
  return request<import('../types/social').JobSyncResponse>(
    `/social/publishing/jobs/${jobId}/sync`,
    { method: 'POST' }
  );
}

export function syncPublishRequest(
  requestId: string
): Promise<import('../types/social').RequestSyncResponse> {
  return request<import('../types/social').RequestSyncResponse>(
    `/social/publishing/requests/${requestId}/sync`,
    { method: 'POST' }
  );
}

export function cancelPublishJob(
  jobId: string
): Promise<import('../types/social').PublishJobResponse> {
  return request<import('../types/social').PublishJobResponse>(
    `/social/publishing/jobs/${jobId}/cancel`,
    { method: 'POST' }
  );
}

export function fetchPublishingHistory(params?: {
  project_id?: string;
  export_id?: string;
  platform?: string;
  status?: string;
  account_id?: string;
  search?: string;
  limit?: number;
  offset?: number;
}): Promise<import('../types/social').PublishingHistoryListResponse> {
  const query = new URLSearchParams();
  if (params?.project_id) query.set('project_id', params.project_id);
  if (params?.export_id) query.set('export_id', params.export_id);
  if (params?.platform) query.set('platform', params.platform);
  if (params?.status) query.set('status', params.status);
  if (params?.account_id) query.set('account_id', params.account_id);
  if (params?.search) query.set('search', params.search);
  if (params?.limit !== undefined) query.set('limit', String(params.limit));
  if (params?.offset !== undefined) query.set('offset', String(params.offset));
  const qs = query.toString();
  return request<import('../types/social').PublishingHistoryListResponse>(
    `/social/publishing/history${qs ? `?${qs}` : ''}`
  );
}

export function fetchPublishingJobDetail(
  jobId: string
): Promise<import('../types/social').PublishingJobDetailResponse> {
  return request<import('../types/social').PublishingJobDetailResponse>(
    `/social/publishing/jobs/${jobId}/details`
  );
}

export function checkJobRetryEligibility(
  jobId: string
): Promise<import('../types/social').RetryEligibilityResponse> {
  return request<import('../types/social').RetryEligibilityResponse>(
    `/social/publishing/jobs/${jobId}/retry-eligibility`
  );
}

export function confirmManualSocialUpload(payload: {
  project_id: string;
  export_id: string;
  platform: 'youtube' | 'instagram' | 'facebook';
  account_id?: string;
  notes?: string;
}): Promise<{ publication_id: string; status: string; published_at: string }> {
  return request('/social/publishing/manual-confirm', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

// ==================== STAGE 8B: SOCIAL PLATFORM CONFIGURATION ====================

export function fetchConfigurationCenterStatus(): Promise<import('../types/social').ConfigurationCenterStatusResponse> {
  return request<import('../types/social').ConfigurationCenterStatusResponse>('/social/configuration/status');
}

export function fetchConfigurationPlatforms(): Promise<import('../types/social').PlatformConfigSummary[]> {
  return request<import('../types/social').PlatformConfigSummary[]>('/social/configuration/platforms');
}

export function fetchConfigurationPlatform(platform: string): Promise<import('../types/social').PlatformConfigSummary> {
  return request<import('../types/social').PlatformConfigSummary>(`/social/configuration/platforms/${platform}`);
}

export function savePlatformCredentials(
  platform: string,
  payload: import('../types/social').PlatformCredentialSaveRequest
): Promise<import('../types/social').PlatformConfigSummary> {
  return request<import('../types/social').PlatformConfigSummary>(`/social/configuration/platforms/${platform}`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function togglePlatformConfiguration(
  platform: string,
  payload: import('../types/social').PlatformToggleRequest
): Promise<import('../types/social').PlatformConfigSummary> {
  return request<import('../types/social').PlatformConfigSummary>(`/social/configuration/platforms/${platform}/toggle`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

export function fetchPlatformRemovalImpact(platform: string): Promise<import('../types/social').PlatformRemovalImpactResponse> {
  return request<import('../types/social').PlatformRemovalImpactResponse>(`/social/configuration/platforms/${platform}/removal-impact`);
}

export function removePlatformCredentials(
  platform: string,
  force: boolean = false
): Promise<import('../types/social').PlatformRemovalImpactResponse> {
  return request<import('../types/social').PlatformRemovalImpactResponse>(
    `/social/configuration/platforms/${platform}?force=${force}`,
    { method: 'DELETE' }
  );
}

export function testPlatformConfiguration(platform: string): Promise<import('../types/social').PlatformValidationResponse> {
  return request<import('../types/social').PlatformValidationResponse>(`/social/configuration/platforms/${platform}/test`, {
    method: 'POST',
  });
}

export function importCredentialsFromEnv(
  payload?: import('../types/social').EnvImportRequest
): Promise<import('../types/social').EnvImportResultResponse> {
  return request<import('../types/social').EnvImportResultResponse>('/social/configuration/import-env', {
    method: 'POST',
    body: JSON.stringify(payload || {}),
  });
}

export function fetchConfigurationGuides(): Promise<import('../types/social').SetupGuideSection[]> {
  return request<import('../types/social').SetupGuideSection[]>('/social/configuration/guides');
}

// Phase 1: ZEZ Setup & Dependency Diagnostics
export function fetchSetupDiagnostics(): Promise<import('../types/setup').SetupDiagnosticsResponse> {
  return request<import('../types/setup').SetupDiagnosticsResponse>('/setup/diagnostics');
}

export function fetchSetupDependencies(profile?: string): Promise<import('../types/setup').DependencyCheckItem[]> {
  const qs = profile ? `?profile=${encodeURIComponent(profile)}` : '';
  return request<import('../types/setup').DependencyCheckItem[]>(`/setup/dependencies${qs}`);
}

export function fetchManagedEnvironments(): Promise<import('../types/setup').ManagedEnvironmentStatus[]> {
  return request<import('../types/setup').ManagedEnvironmentStatus[]>('/setup/environments');
}

export function fetchSetupProfiles(): Promise<import('../types/setup').SetupProfileSummary[]> {
  return request<import('../types/setup').SetupProfileSummary[]>('/setup/profiles');
}

// Phase 5: ZEZ Publish Bulk Scheduling
export function validateBulkSchedule(
  items: import('../types/social').BulkScheduleItemInput[]
): Promise<import('../types/social').BulkBatchValidateResponse> {
  return request<import('../types/social').BulkBatchValidateResponse>(
    '/social/publishing/bulk/validate',
    { method: 'POST', body: JSON.stringify({ items }) }
  );
}

export interface YouTubeDailyQuotaStatus {
  daily_upload_cap: number;
  units_per_upload: number;
  daily_quota_units: number;
  used_today: number;
  remaining_today: number;
  used_units: number;
  remaining_units: number;
  window_start_utc: string;
  next_reset_utc: string;
}

export function fetchYouTubeDailyQuota(): Promise<YouTubeDailyQuotaStatus> {
  return request<YouTubeDailyQuotaStatus>('/social/publishing/youtube-quota');
}

export function createBulkBatch(
  payload: import('../types/social').BulkBatchCreateRequest
): Promise<import('../types/social').PublicationBatchResponse> {
  return request<import('../types/social').PublicationBatchResponse>(
    '/social/publishing/bulk/batches',
    { method: 'POST', body: JSON.stringify(payload) }
  );
}

export function listBulkBatches(
  limit = 25
): Promise<import('../types/social').PublicationBatchResponse[]> {
  return request<import('../types/social').PublicationBatchResponse[]>(
    `/social/publishing/bulk/batches?limit=${limit}`
  );
}

export function fetchBulkBatch(
  batchId: string
): Promise<import('../types/social').PublicationBatchResponse> {
  return request<import('../types/social').PublicationBatchResponse>(
    `/social/publishing/bulk/batches/${batchId}`
  );
}

export function pauseBulkBatch(
  batchId: string
): Promise<import('../types/social').PublicationBatchResponse> {
  return request<import('../types/social').PublicationBatchResponse>(
    `/social/publishing/bulk/batches/${batchId}/pause`,
    { method: 'POST' }
  );
}

export function resumeBulkBatch(
  batchId: string
): Promise<import('../types/social').PublicationBatchResponse> {
  return request<import('../types/social').PublicationBatchResponse>(
    `/social/publishing/bulk/batches/${batchId}/resume`,
    { method: 'POST' }
  );
}

export function reorderBulkBatch(
  batchId: string,
  orderedJobIds: string[]
): Promise<import('../types/social').PublicationBatchResponse> {
  return request<import('../types/social').PublicationBatchResponse>(
    `/social/publishing/bulk/batches/${batchId}/reorder`,
    { method: 'POST', body: JSON.stringify({ ordered_job_ids: orderedJobIds }) }
  );
}

export function pauseBulkJob(
  jobId: string
): Promise<import('../types/social').ScheduledPublicationResponse> {
  return request<import('../types/social').ScheduledPublicationResponse>(
    `/social/publishing/bulk/jobs/${jobId}/pause`,
    { method: 'POST' }
  );
}

export function resumeBulkJob(
  jobId: string
): Promise<import('../types/social').ScheduledPublicationResponse> {
  return request<import('../types/social').ScheduledPublicationResponse>(
    `/social/publishing/bulk/jobs/${jobId}/resume`,
    { method: 'POST' }
  );
}

export function cancelBulkJob(
  jobId: string
): Promise<import('../types/social').ScheduledPublicationResponse> {
  return request<import('../types/social').ScheduledPublicationResponse>(
    `/social/publishing/bulk/jobs/${jobId}/cancel`,
    { method: 'POST' }
  );
}

export function rescheduleBulkJob(
  jobId: string,
  scheduledAt: string,
  timezone: string
): Promise<import('../types/social').ScheduledPublicationResponse> {
  return request<import('../types/social').ScheduledPublicationResponse>(
    `/social/publishing/bulk/jobs/${jobId}/reschedule`,
    { method: 'POST', body: JSON.stringify({ scheduled_at: scheduledAt, timezone }) }
  );
}

export function recoverOverdueBulkJob(
  jobId: string,
  action: 'publish_now' | 'reschedule' | 'cancel',
  scheduledAt?: string,
  timezone = 'UTC'
): Promise<import('../types/social').ScheduledPublicationResponse> {
  return request<import('../types/social').ScheduledPublicationResponse>(
    `/social/publishing/bulk/jobs/${jobId}/recover-overdue`,
    {
      method: 'POST',
      body: JSON.stringify({ action, scheduled_at: scheduledAt, timezone }),
    }
  );
}

export function retryBulkJob(
  jobId: string
): Promise<import('../types/social').ScheduledPublicationResponse> {
  return request<import('../types/social').ScheduledPublicationResponse>(
    `/social/publishing/bulk/jobs/${jobId}/retry`,
    { method: 'POST' }
  );
}

// Phase 8: ZEZ Voice Studio
export function fetchVoiceProviders(): Promise<import('../types/voiceStudio').VoiceProviderInfo[]> {
  return request<import('../types/voiceStudio').VoiceProviderInfo[]>('/voice-studio/providers');
}

export function fetchVoiceProfiles(
  projectId?: string
): Promise<import('../types/voiceStudio').VoiceProfileResponse[]> {
  const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : '';
  return request<import('../types/voiceStudio').VoiceProfileResponse[]>(`/voice-studio/profiles${qs}`);
}

export function inspectVoiceAudio(
  projectId: string,
  sourceAssetId: string
): Promise<import('../types/voiceStudio').AudioInspectionResponse> {
  return request<import('../types/voiceStudio').AudioInspectionResponse>('/voice-studio/inspect', {
    method: 'POST',
    body: JSON.stringify({ project_id: projectId, source_asset_id: sourceAssetId }),
  });
}

export function runVoicePreflight(
  payload: import('../types/voiceStudio').VoicePreflightRequest
): Promise<import('../types/voiceStudio').VoicePreflightResponse> {
  return request<import('../types/voiceStudio').VoicePreflightResponse>('/voice-studio/preflight', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function createVoiceJob(
  payload: import('../types/voiceStudio').VoiceJobCreateRequest
): Promise<import('../types/voiceStudio').VoiceJobResponse> {
  return request<import('../types/voiceStudio').VoiceJobResponse>('/voice-studio/jobs', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function fetchVoiceJobs(
  projectId?: string
): Promise<import('../types/voiceStudio').VoiceJobResponse[]> {
  const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : '';
  return request<import('../types/voiceStudio').VoiceJobResponse[]>(`/voice-studio/jobs${qs}`);
}

export function cancelVoiceJob(
  jobId: string
): Promise<import('../types/voiceStudio').VoiceJobResponse> {
  return request<import('../types/voiceStudio').VoiceJobResponse>(`/voice-studio/jobs/${jobId}/cancel`, {
    method: 'POST',
  });
}

// --- Phase 10: Unified Canonical Metadata & Bulk Quality APIs ---

export function fetchUnifiedMetadata(
  exportId: string,
  projectId?: string
): Promise<any> {
  const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : '';
  return request<any>(`/social/metadata/${exportId}/unified${qs}`);
}

export function updateSharedMetadata(
  exportId: string,
  projectId: string,
  shared: Record<string, any>
): Promise<any> {
  return request<any>(`/social/metadata/${exportId}/shared`, {
    method: 'PUT',
    body: JSON.stringify({ project_id: projectId, shared }),
  });
}

export function bulkGenerateSocialMetadata(payload: {
  items: Array<{ project_id: string; export_id: string }>;
  platforms: Array<'youtube' | 'facebook' | 'instagram'>;
  topic?: string;
  publishing_context?: string;
  metadata_language?: string;
  force_overwrite?: boolean;
}): Promise<any> {
  return request<any>(
    '/social/metadata/bulk-generate',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    60000
  );
}

export function bulkValidateSocialMetadata(payload: {
  items: Array<{
    export_id: string;
    platform: 'youtube' | 'facebook' | 'instagram';
    metadata: Record<string, any>;
  }>;
}): Promise<any> {
  return request<any>('/social/metadata/bulk-validate', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

// --- Phase 15: Adaptive Hardware Capabilities & Resource Profile ---

export function fetchHardwareCapabilities(
  verifyFilters = true
): Promise<import('../types/setup').HardwareCapabilitiesResponse> {
  return request<import('../types/setup').HardwareCapabilitiesResponse>(
    `/setup/capabilities?verify_filters=${verifyFilters ? 'true' : 'false'}`
  );
}

export function updateResourceProfile(payload: {
  profile: 'auto' | 'lite' | 'balanced' | 'performance' | 'custom';
  max_concurrent_jobs?: number;
  max_resolution_height?: number;
  prefer_hardware_encoder?: boolean;
  allow_gpu_inference?: boolean;
}): Promise<import('../types/setup').AdaptiveResourceLimits> {
  return request<import('../types/setup').AdaptiveResourceLimits>('/setup/resource-profile', {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

// --- Phase 29 (ZE-29.2): Dependency & External Tool Manager ---

export type ManagedToolCategory = 'python_package' | 'external_cli' | 'model_weight';
export type ManagedToolAction = 'install' | 'upgrade' | 'reinstall' | 'delete';

export interface ManagedToolItem {
  id: string;
  name: string;
  category: ManagedToolCategory;
  description: string;
  installed: boolean;
  status: 'installed' | 'missing' | 'optional_missing' | 'protected';
  version?: string | null;
  path?: string | null;
  size_bytes: number;
  required: boolean;
  protected_from_delete: boolean;
  allowed_actions: ManagedToolAction[];
}

export interface ToolJobStatusResponse {
  job_id: string;
  tool_id: string;
  action: ManagedToolAction;
  status: string;
  progress_pct: number;
  stage_label: string;
  downloaded_mb: number;
  total_mb: number;
  speed_mbps: number;
  eta_seconds?: number | null;
  error_message?: string | null;
  logs: string[];
}

export function fetchManagedTools(): Promise<ManagedToolItem[]> {
  return request<ManagedToolItem[]>('/setup/tools');
}

export function triggerManagedToolAction(
  toolId: string,
  action: ManagedToolAction
): Promise<ToolJobStatusResponse> {
  return request<ToolJobStatusResponse>(`/setup/tools/${encodeURIComponent(toolId)}/action`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  });
}

export function fetchManagedToolJob(jobId: string): Promise<ToolJobStatusResponse> {
  return request<ToolJobStatusResponse>(`/setup/tools/jobs/${encodeURIComponent(jobId)}`);
}

export function cancelManagedToolJob(jobId: string): Promise<ToolJobStatusResponse> {
  return request<ToolJobStatusResponse>(`/setup/tools/jobs/${encodeURIComponent(jobId)}/cancel`, {
    method: 'POST',
  });
}

// --- Phase 16: Independent Per-Field Metadata Generation ---

export function generateIndependentMetadataFields(payload: {
  project_id: string;
  export_id: string;
  platform?: 'youtube' | 'facebook' | 'instagram';
  requested_fields: Array<'title' | 'description' | 'tags' | 'thumbnail'>;
  topic?: string;
  tone?: string;
  audience?: string;
  publishing_context?: string;
  metadata_language?: string;
  manual_values?: Record<string, any>;
  locked_fields?: string[];
  overwrite_manual?: boolean;
}): Promise<any> {
  return request<any>(
    '/social/metadata/generate-fields',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    30000
  );
}

// --- Phase ZE-1 to ZE-9: Unified Creative Studio, Styles, Music & Saved Presets ---

export function fetchCreativeStyles(
  category?: string,
  modifiersOnly = false
): Promise<import('../types/creativeStudio').StyleSpec[]> {
  const params = new URLSearchParams();
  if (category) params.set('category', category);
  if (modifiersOnly) params.set('modifiers_only', 'true');
  const qs = params.toString();
  return request<import('../types/creativeStudio').StyleSpec[]>(
    `/styles${qs ? `?${qs}` : ''}`
  );
}

export function resolveCreativeStyle(payload: {
  primary_style_id: string;
  modifier_ids?: string[];
  overrides?: Record<string, any>;
}): Promise<import('../types/creativeStudio').ResolvedStyleConfig> {
  return request<import('../types/creativeStudio').ResolvedStyleConfig>('/styles/resolve', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function generateCreativeStyle(
  payload: import('../types/creativeStudio').CreativeGenerateRequest
): Promise<import('../types/creativeStudio').CreativeGenerateResponse> {
  return request<import('../types/creativeStudio').CreativeGenerateResponse>(
    '/styles/generate',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    90000
  );
}

export function startCreativeBatchGeneration(
  payload: import('../types/creativeStudio').CreativeBatchRequest
): Promise<import('../types/creativeStudio').CreativeBatchStatusResponse> {
  return request<import('../types/creativeStudio').CreativeBatchStatusResponse>(
    '/styles/generate-batch',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    30000
  );
}

export function fetchCreativeBatchStatus(
  batchJobId: string
): Promise<import('../types/creativeStudio').CreativeBatchStatusResponse> {
  return request<import('../types/creativeStudio').CreativeBatchStatusResponse>(
    `/styles/batches/${batchJobId}`
  );
}

export function listProjectCreativePlans(
  projectId: string
): Promise<import('../types/creativeStudio').CreativeEditingPlan[]> {
  return request<import('../types/creativeStudio').CreativeEditingPlan[]>(
    `/projects/${projectId}/creative-plans`
  );
}

export function searchUniversalMoments(payload: {
  media_asset_ids: string[];
  query?: string;
  emotion?: string;
  action?: string;
  genre?: string;
  limit?: number;
}): Promise<import('../types/creativeStudio').MomentIndexEntry[]> {
  return request<import('../types/creativeStudio').MomentIndexEntry[]>('/styles/moments/search', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function getMediaEntityTimeline(
  mediaAssetId: string
): Promise<import('../types/creativeStudio').EntityTimelineItem[]> {
  return request<import('../types/creativeStudio').EntityTimelineItem[]>(
    `/styles/media/${mediaAssetId}/entities`
  );
}

export function overrideMediaEntity(
  mediaAssetId: string,
  payload: {
    action: 'rename' | 'merge' | 'exclude' | 'restore';
    character_key: string;
    display_name?: string;
    target_character_key?: string;
  }
): Promise<import('../types/creativeStudio').EntityTimelineItem[]> {
  return request<import('../types/creativeStudio').EntityTimelineItem[]>(
    `/styles/media/${mediaAssetId}/entities/override`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export function matchTargetFaceInMedia(
  mediaAssetId: string,
  file: File
): Promise<import('../types/creativeStudio').TargetFaceMatchResponse> {
  const form = new FormData();
  form.append('file', file);
  return request<import('../types/creativeStudio').TargetFaceMatchResponse>(
    `/styles/media/${mediaAssetId}/match-face`,
    {
      method: 'POST',
      body: form,
    }
  );
}

export function previewCustomPrompt(payload: {
  prompt_text: string;
  project_id?: string;
  media_asset_ids?: string[];
  has_music?: boolean;
  target_duration_sec?: number;
}): Promise<import('../types/creativeStudio').ParsedPromptPlan> {
  return request<import('../types/creativeStudio').ParsedPromptPlan>('/styles/prompt/preview', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function fetchCreativePresets(
  projectId?: string
): Promise<import('../types/creativeStudio').CreativePresetRecord[]> {
  const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : '';
  return request<import('../types/creativeStudio').CreativePresetRecord[]>(`/styles/presets${qs}`);
}

export function createCreativePreset(
  payload: import('../types/creativeStudio').CreatePresetRequest
): Promise<import('../types/creativeStudio').CreativePresetRecord> {
  return request<import('../types/creativeStudio').CreativePresetRecord>('/styles/presets', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function updateCreativePreset(
  presetId: string,
  payload: { name?: string; description?: string; is_favorite?: boolean; prompt_text?: string }
): Promise<import('../types/creativeStudio').CreativePresetRecord> {
  return request<import('../types/creativeStudio').CreativePresetRecord>(
    `/styles/presets/${presetId}`,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }
  );
}

export function deleteCreativePreset(presetId: string): Promise<{ deleted: boolean; id: string }> {
  return request<{ deleted: boolean; id: string }>(`/styles/presets/${presetId}`, {
    method: 'DELETE',
  });
}

export function applyCreativePreset(
  presetId: string,
  payload: import('../types/creativeStudio').ApplyPresetRequest
): Promise<import('../types/creativeStudio').CreativeGenerateResponse> {
  return request<import('../types/creativeStudio').CreativeGenerateResponse>(
    `/styles/presets/${presetId}/apply`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    90000
  );
}

export function fetchProjectMusicTracks(
  projectId: string,
  includeGlobal = false
): Promise<import('../types/creativeStudio').MusicTrackRecord[]> {
  const qs = includeGlobal ? '?include_global=true' : '';
  return request<import('../types/creativeStudio').MusicTrackRecord[]>(
    `/projects/${projectId}/music${qs}`
  );
}

export function matchMusicForStyle(
  projectId: string,
  styleId: string,
  targetDurationSec = 20.0,
  options?: {
    preferredMood?: string;
    contextText?: string;
    includeGlobal?: boolean;
    excludeTrackIds?: string[];
  }
): Promise<import('../types/creativeStudio').StyleMusicMatchItem[]> {
  return request<import('../types/creativeStudio').StyleMusicMatchItem[]>(
    `/projects/${projectId}/music/match-style`,
    {
      method: 'POST',
      body: JSON.stringify({
        style_id: styleId,
        target_duration_sec: targetDurationSec,
        preferred_mood: options?.preferredMood,
        context_text: options?.contextText,
        include_global: options?.includeGlobal ?? true,
        exclude_track_ids: options?.excludeTrackIds ?? [],
      }),
    },
    60000
  );
}

export function fetchStyleStickers(
  projectId?: string
): Promise<import('../types/creativeStudio').StickerAssetRecord[]> {
  const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : '';
  return request<import('../types/creativeStudio').StickerAssetRecord[]>(`/styles/stickers${qs}`);
}

export async function uploadStyleSticker(
  projectId: string,
  file: File,
  label?: string
): Promise<import('../types/creativeStudio').StickerAssetRecord> {
  const form = new FormData();
  form.append('project_id', projectId);
  if (label) form.append('label', label);
  form.append('file', file);
  const res = await fetchWithUploadTimeout(
    `${API_BASE}/styles/stickers/upload`,
    {
      method: 'POST',
      body: form,
    },
    computeUploadTimeoutMs(file.size)
  );
  if (!res.ok) {
    throw new ApiClientError(`Sticker upload failed (${res.status})`, `HTTP_${res.status}`);
  }
  return (await res.json()) as import('../types/creativeStudio').StickerAssetRecord;
}

export async function cloneReferenceStyle(
  file: File,
  options: { projectId?: string; presetName?: string; savePreset?: boolean } = {}
): Promise<import('../types/creativeStudio').ReferenceStyleCloneResult> {
  const form = new FormData();
  form.append('file', file);
  if (options.projectId) form.append('project_id', options.projectId);
  if (options.presetName) form.append('preset_name', options.presetName);
  form.append('save_preset', options.savePreset ? 'true' : 'false');
  const res = await fetchWithUploadTimeout(
    `${API_BASE}/styles/clone-reference`,
    {
      method: 'POST',
      body: form,
    },
    computeUploadTimeoutMs(file.size)
  );
  if (!res.ok) {
    throw new ApiClientError(`Reference analysis failed (${res.status})`, `HTTP_${res.status}`);
  }
  return (await res.json()) as import('../types/creativeStudio').ReferenceStyleCloneResult;
}

export async function uploadProjectMusic(
  projectId: string,
  file: File,
  title?: string,
  extras?: {
    artist?: string;
    description?: string;
    tags?: string;
    moodTags?: string;
    userNotes?: string;
    isGlobal?: boolean;
  }
): Promise<import('../types/creativeStudio').MusicTrackRecord> {
  const form = new FormData();
  form.append('file', file);
  if (title) form.append('title', title);
  if (extras?.artist) form.append('artist', extras.artist);
  if (extras?.description) form.append('description', extras.description);
  if (extras?.tags) form.append('tags', extras.tags);
  if (extras?.moodTags) form.append('mood_tags', extras.moodTags);
  if (extras?.userNotes) form.append('user_notes', extras.userNotes);
  if (extras?.isGlobal !== undefined) form.append('is_global', extras.isGlobal ? 'true' : 'false');
  const res = await fetchWithUploadTimeout(
    `${API_BASE}/projects/${projectId}/music/upload`,
    {
      method: 'POST',
      body: form,
    },
    computeUploadTimeoutMs(file.size)
  );
  if (!res.ok) {
    throw new ApiClientError(`Music upload failed (${res.status})`, `HTTP_${res.status}`);
  }
  return (await res.json()) as import('../types/creativeStudio').MusicTrackRecord;
}

export function fetchMusicLibrary(params?: {
  projectId?: string;
  includeGlobal?: boolean;
  mood?: string;
  query?: string;
}): Promise<import('../types/creativeStudio').MusicTrackRecord[]> {
  const qs = new URLSearchParams();
  if (params?.projectId && params.projectId !== 'all') qs.set('project_id', params.projectId);
  if (params?.includeGlobal !== undefined) qs.set('include_global', params.includeGlobal ? 'true' : 'false');
  if (params?.mood && params.mood !== 'all') qs.set('mood', params.mood);
  if (params?.query && params.query.trim()) qs.set('query', params.query.trim());
  const qStr = qs.toString();
  return request<import('../types/creativeStudio').MusicTrackRecord[]>(`/music${qStr ? `?${qStr}` : ''}`);
}

export function updateMusicTrack(
  musicTrackId: string,
  payload: {
    title?: string;
    artist?: string;
    description?: string;
    tags?: string[];
    mood_tags?: string[];
    genre_hint?: string;
    user_notes?: string;
    is_global?: boolean;
  }
): Promise<import('../types/creativeStudio').MusicTrackRecord> {
  return request<import('../types/creativeStudio').MusicTrackRecord>(`/music/${musicTrackId}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

export function deleteMusicTrack(
  musicTrackId: string,
  deleteFile = true
): Promise<import('../types/creativeStudio').MusicTrackDeleteResult> {
  return request<import('../types/creativeStudio').MusicTrackDeleteResult>(
    `/music/${musicTrackId}?delete_file=${deleteFile ? 'true' : 'false'}`,
    { method: 'DELETE' }
  );
}

export function importMusicFromUrl(
  projectId: string,
  payload: {
    url: string;
    title?: string;
    artist?: string;
    description?: string;
    user_notes?: string;
    is_global?: boolean;
  }
): Promise<import('../types/creativeStudio').MusicTrackRecord> {
  return request<import('../types/creativeStudio').MusicTrackRecord>(
    `/projects/${projectId}/music/from-url`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    180000
  );
}

export function extractMusicFromVideo(
  projectId: string,
  mediaAssetId: string,
  title?: string
): Promise<import('../types/creativeStudio').MusicTrackRecord> {
  return request<import('../types/creativeStudio').MusicTrackRecord>(
    `/projects/${projectId}/music/extract-from-video`,
    {
      method: 'POST',
      body: JSON.stringify({ media_asset_id: mediaAssetId, title }),
    },
    60000
  );
}

export function fetchMusicAnalysis(
  musicTrackId: string,
  windowDuration = 20.0
): Promise<import('../types/creativeStudio').MusicTrackAnalysis> {
  return request<import('../types/creativeStudio').MusicTrackAnalysis>(
    `/music/${musicTrackId}/analysis?window_duration=${windowDuration}`,
    {},
    60000
  );
}

export function analyzeMusicTrack(
  musicTrackId: string,
  windowDuration = 30.0,
  forceRefresh = false
): Promise<import('../types/creativeStudio').MusicTrackAnalysis> {
  return request<import('../types/creativeStudio').MusicTrackAnalysis>(
    `/music/${musicTrackId}/analyze?window_duration=${windowDuration}&force_refresh=${forceRefresh ? 'true' : 'false'}`,
    { method: 'POST' },
    60000
  );
}

export function fetchMusicHooks(
  musicTrackId: string
): Promise<import('../types/creativeStudio').MusicHookRecord[]> {
  return request<import('../types/creativeStudio').MusicHookRecord[]>(`/music/${musicTrackId}/hooks`);
}

export function createMusicHook(
  musicTrackId: string,
  payload: {
    label: string;
    start_time: number;
    end_time: number;
    mood_tag?: string;
    prompt_note?: string;
    is_pinned?: boolean;
  }
): Promise<import('../types/creativeStudio').MusicHookRecord> {
  return request<import('../types/creativeStudio').MusicHookRecord>(`/music/${musicTrackId}/hooks`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function updateMusicHook(
  musicTrackId: string,
  hookId: string,
  payload: {
    label?: string;
    start_time?: number;
    end_time?: number;
    mood_tag?: string;
    prompt_note?: string;
    is_pinned?: boolean;
  }
): Promise<import('../types/creativeStudio').MusicHookRecord> {
  return request<import('../types/creativeStudio').MusicHookRecord>(
    `/music/${musicTrackId}/hooks/${hookId}`,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }
  );
}

export function deleteMusicHook(
  musicTrackId: string,
  hookId: string
): Promise<{ deleted: boolean; id: string }> {
  return request<{ deleted: boolean; id: string }>(`/music/${musicTrackId}/hooks/${hookId}`, {
    method: 'DELETE',
  });
}

export function getMusicStreamUrl(musicTrackId: string): string {
  return `${API_BASE}/music/${musicTrackId}/stream`;
}

export function fetchTtsProviders(): Promise<import('../types/creativeStudio').TtsProviderInfo[]> {
  return request<import('../types/creativeStudio').TtsProviderInfo[]>('/voice-studio/tts/providers');
}

export function fetchOfflineVoiceModelsStatus(): Promise<
  import('../types/creativeStudio').OfflineVoiceModelsStatus
> {
  return request<import('../types/creativeStudio').OfflineVoiceModelsStatus>(
    '/voice-studio/tts/models'
  );
}

export function verifyKokoroVoiceModel(): Promise<
  import('../types/creativeStudio').KokoroVerifyResult
> {
  return request<import('../types/creativeStudio').KokoroVerifyResult>(
    '/voice-studio/tts/models/kokoro/verify',
    { method: 'POST' }
  );
}

export function downloadKokoroVoiceModel(force = false): Promise<Record<string, any>> {
  const qs = force ? '?force=true' : '';
  return request<Record<string, any>>(`/voice-studio/tts/models/kokoro/download${qs}`, {
    method: 'POST',
  });
}

export function deleteKokoroVoiceModel(): Promise<{
  deleted: boolean;
  removed_files: string[];
  freed_bytes: number;
}> {
  return request(`/voice-studio/tts/models/kokoro`, { method: 'DELETE' });
}

export async function previewTtsVoice(payload: {
  text?: string;
  provider_id?: string;
  voice_id?: string;
  delivery_style?: string;
  speaking_rate?: number;
}): Promise<string> {
  const res = await fetch(`${API_BASE}/voice-studio/tts/preview`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const errText = await res.text().catch(() => '');
    throw new ApiClientError(errText || `Voice preview failed (${res.status})`, `HTTP_${res.status}`);
  }
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}

export function fetchPresenterPresets(): Promise<import('../types/creativeStudio').PresenterPreset[]> {
  return request<import('../types/creativeStudio').PresenterPreset[]>(
    '/voice-studio/presenter/presets'
  );
}

export function fetchAvatarProviders(): Promise<import('../types/creativeStudio').AvatarProviderCapability[]> {
  return request<import('../types/creativeStudio').AvatarProviderCapability[]>(
    '/voice-studio/presenter/providers'
  );
}

export function fetchPresenterProfiles(
  projectId?: string
): Promise<import('../types/creativeStudio').PresenterProfileRecord[]> {
  const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : '';
  return request<import('../types/creativeStudio').PresenterProfileRecord[]>(
    `/voice-studio/presenters${qs}`
  );
}

export function createPresenterProfile(payload: {
  project_id?: string | null;
  name: string;
  source_type?: 'synthetic_2d' | 'reference_photo' | 'prompt_generated';
  provider_id?: 'synthetic_2d' | 'cpu_photo_rig' | 'local_gpu_portrait' | 'byo_api';
  preset_id?: string | null;
  identity_prompt?: string | null;
  default_layout?: string;
  linked_voice_profile_id?: string | null;
  consent_confirmed?: boolean;
}): Promise<import('../types/creativeStudio').PresenterProfileRecord> {
  return request<import('../types/creativeStudio').PresenterProfileRecord>(
    '/voice-studio/presenters',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

export async function uploadPresenterReferenceImage(
  profileId: string,
  file: File,
  consentConfirmed: boolean
): Promise<import('../types/creativeStudio').PresenterProfileUploadResponse> {
  const form = new FormData();
  form.append('file', file);
  form.append('consent_confirmed', consentConfirmed ? 'true' : 'false');
  const res = await fetchWithUploadTimeout(
    `${API_BASE}/voice-studio/presenters/${profileId}/reference-image`,
    {
      method: 'POST',
      body: form,
    },
    computeUploadTimeoutMs(file.size)
  );
  if (!res.ok) {
    const errText = await res.text().catch(() => '');
    throw new ApiClientError(errText || `Reference photo upload failed (${res.status})`, `HTTP_${res.status}`);
  }
  return (await res.json()) as import('../types/creativeStudio').PresenterProfileUploadResponse;
}

export function getPresenterReferenceImageUrl(profileId: string): string {
  return `${API_BASE}/voice-studio/presenters/${encodeURIComponent(profileId)}/reference-image`;
}

export function deletePresenterProfile(
  profileId: string
): Promise<{ deleted: boolean; id: string }> {
  return request<{ deleted: boolean; id: string }>(
    `/voice-studio/presenters/${encodeURIComponent(profileId)}`,
    { method: 'DELETE' }
  );
}

export async function analyzeReferenceVoice(payload: {
  projectId: string;
  file: File;
  saveProfile: boolean;
  name?: string;
  ownerAuthorized: boolean;
  authorizationNote: string;
}): Promise<import('../types/creativeStudio').ReferenceVoiceAnalysisResult> {
  const form = new FormData();
  form.append('project_id', payload.projectId);
  form.append('file', payload.file);
  form.append('save_profile', payload.saveProfile ? 'true' : 'false');
  if (payload.name) form.append('name', payload.name);
  form.append('owner_authorized', payload.ownerAuthorized ? 'true' : 'false');
  form.append('authorization_note', payload.authorizationNote);
  const res = await fetchWithUploadTimeout(
    `${API_BASE}/voice-studio/profiles/analyze-reference`,
    {
      method: 'POST',
      body: form,
    },
    computeUploadTimeoutMs(payload.file.size)
  );
  if (!res.ok) {
    const errText = await res.text().catch(() => '');
    throw new ApiClientError(errText || `Reference voice analysis failed (${res.status})`, `HTTP_${res.status}`);
  }
  return (await res.json()) as import('../types/creativeStudio').ReferenceVoiceAnalysisResult;
}

export function autoMatchTtsVoice(payload: {
  project_id: string;
  presenter_profile_id?: string;
  voice_profile_id?: string;
}): Promise<import('../types/creativeStudio').AutoMatchVoiceResponse> {
  return request<import('../types/creativeStudio').AutoMatchVoiceResponse>(
    '/voice-studio/tts/auto-match',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

// ==================== SYSTEM OBSERVABILITY LOGS (ZE-29.8) ====================

export interface LogRetentionConfig {
  max_total_mb: number;
  max_age_days: number;
}

export interface SystemLogRecord {
  ts: string;
  level: string;
  module: string;
  message: string;
  job_id?: string;
  plan_id?: string;
  media_asset_id?: string;
  stage?: string;
  duration_ms?: number;
  anomaly?: string;
  exc_type?: string;
  exc_text?: string;
}

export interface SystemLogsResponse {
  items: SystemLogRecord[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  total_bytes: number;
  archive_count: number;
  retention: LogRetentionConfig;
}

export interface LogStatsResponse {
  log_dir: string;
  total_bytes: number;
  archive_count: number;
  file_count: number;
  files: Array<{
    name: string;
    size_bytes: number;
    is_archive: boolean;
    modified_at: string;
  }>;
  retention: LogRetentionConfig;
}

export function fetchSystemLogs(params?: {
  level?: string;
  job_id?: string;
  module?: string;
  search?: string;
  anomalies_only?: boolean;
  include_archives?: boolean;
  page?: number;
  page_size?: number;
}): Promise<SystemLogsResponse> {
  const qs = new URLSearchParams();
  if (params?.level && params.level !== 'ALL') qs.set('level', params.level);
  if (params?.job_id) qs.set('job_id', params.job_id);
  if (params?.module) qs.set('module', params.module);
  if (params?.search) qs.set('search', params.search);
  if (params?.anomalies_only) qs.set('anomalies_only', 'true');
  if (params?.include_archives) qs.set('include_archives', 'true');
  if (params?.page) qs.set('page', String(params.page));
  if (params?.page_size) qs.set('page_size', String(params.page_size));
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  return request<SystemLogsResponse>(`/logs${suffix}`);
}

export function fetchLogStats(): Promise<LogStatsResponse> {
  return request<LogStatsResponse>('/logs/stats');
}

export function updateLogRetention(payload: {
  max_total_mb?: number;
  max_age_days?: number;
}): Promise<{ retention: LogRetentionConfig; pruned_files: number; reclaimed_bytes: number }> {
  return request('/logs/retention', {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

export function clearSystemLogs(confirm = true): Promise<{ cleared_files: number; reclaimed_bytes: number }> {
  return request('/logs/clear', {
    method: 'POST',
    body: JSON.stringify({ confirm }),
  });
}

export async function downloadDiagnosticBundle(): Promise<string> {
  const res = await fetch(`${API_BASE}/logs/export-bundle`);
  if (!res.ok) {
    throw new ApiClientError(`Failed to export diagnostics (${res.status})`, `HTTP_${res.status}`);
  }
  const cd = res.headers.get('Content-Disposition') || '';
  const match = cd.match(/filename="([^"]+)"/);
  const filename = match ? match[1] : `zezedit-diagnostics-${Date.now()}.zip`;
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  return filename;
}










