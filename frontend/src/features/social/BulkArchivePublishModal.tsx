import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  Eye,
  Loader2,
  Lock,
  RefreshCw,
  Send,
  ShieldCheck,
  Sparkles,
  Unlock,
  X,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { sharedPollingCoordinator } from '../../services/pollingCoordinator';
import {
  bulkGenerateSocialMetadata,
  bulkValidateSocialMetadata,
  cancelBulkJob,
  createBulkBatch,
  fetchBulkBatch,
  fetchSocialAccounts,
  fetchYouTubeDailyQuota,
  generateIndependentMetadataFields,
  generateSocialMetadata,
  retryBulkJob,
  YouTubeDailyQuotaStatus,
} from '../../services/apiClient';
import { PublicationBatchResponse, SocialAccountResponse } from '../../types/social';

export interface ArchiveSelectedVideo {
  id: string;
  project_id: string;
  title: string;
  duration_seconds?: number;
  aspect_ratio?: string;
}

type PlatformKey = 'youtube' | 'facebook' | 'instagram';

type FieldStatusKind = 'not_requested' | 'generating' | 'generated' | 'failed' | 'manual' | 'needs_review';

interface PlatformDraftState {
  title: string;
  description: string;
  caption: string;
  tagsText: string;
  hashtagsText: string;
  thumbnailRef?: string | null;
  privacy: 'private' | 'unlisted' | 'public';
  lockedFields: Set<string>;
  provenance: Record<string, 'generated' | 'inherited' | 'manual'>;
  fieldStatuses: Record<'title' | 'description' | 'tags' | 'thumbnail', FieldStatusKind>;
  fieldErrors: Record<string, string>;
  generated: boolean;
}

interface VideoUnifiedDraft {
  activeTab: PlatformKey;
  youtube: PlatformDraftState;
  facebook: PlatformDraftState;
  instagram: PlatformDraftState;
  error?: string | null;
}

const INTERVAL_PRESETS = [
  { minutes: 30, label: '30 min' },
  { minutes: 60, label: '1 hour' },
  { minutes: 90, label: '1.5 hours' },
  { minutes: 360, label: '6 hours' },
  { minutes: 1440, label: '1 day' },
  { minutes: 2880, label: '2 days' },
];

function computeYouTubeTagsSerializedLen(tagsText: string): number {
  const tags = tagsText
    .split(',')
    .map((t) => t.trim().replace(/^#/, ''))
    .filter(Boolean);
  if (tags.length === 0) return 0;
  return tags.map((t) => (t.includes(' ') ? `"${t}"` : t)).join(',').length;
}

function emptyPlatformDraft(title: string): PlatformDraftState {
  return {
    title,
    description: '',
    caption: '',
    tagsText: '',
    hashtagsText: '',
    thumbnailRef: null,
    privacy: 'public',
    lockedFields: new Set(),
    provenance: {},
    fieldStatuses: {
      title: 'not_requested',
      description: 'not_requested',
      tags: 'not_requested',
      thumbnail: 'not_requested',
    },
    fieldErrors: {},
    generated: false,
  };
}

function qualityBadgeVariant(status: string): 'success' | 'warning' | 'danger' | 'info' | 'default' {
  if (status === 'ready') return 'success';
  if (status === 'invalid') return 'danger';
  if (status === 'needs_edit' || status === 'warning') return 'warning';
  return 'default';
}

function canonicalizeTimezone(tz: string): string {
  const clean = (tz || '').trim();
  if (!clean) return 'UTC';
  if (clean.toLowerCase() === 'asia/calcutta' || clean.toLowerCase() === 'calcutta') {
    return 'Asia/Kolkata';
  }
  return clean;
}

const ACTIVE_BATCH_STORAGE_KEY = 'zezedit_active_bulk_batch_id';

export const BulkArchivePublishModal: React.FC<{
  isOpen: boolean;
  onClose: () => void;
  videos: ArchiveSelectedVideo[];
  onSuccess?: (batchId: string) => void;
}> = ({ isOpen, onClose, videos, onSuccess }) => {
  const detectedTz = useMemo(() => {
    try {
      return canonicalizeTimezone(Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC');
    } catch {
      return 'UTC';
    }
  }, []);

  const formatLocalDateTimeInput = (dt: Date) => {
    const pad = (n: number) => String(n).padStart(2, '0');
    return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
  };

  const defaultUpcomingStart = () =>
    formatLocalDateTimeInput(new Date(Math.ceil((Date.now() + 90_000) / 60_000) * 60_000));

  const [accounts, setAccounts] = useState<SocialAccountResponse[]>([]);
  const [selectedAccountIds, setSelectedAccountIds] = useState<Set<string>>(new Set());
  const [scheduleMode, setScheduleMode] = useState<'immediate' | 'sequential'>('sequential');
  const [uploadStrategy, setUploadStrategy] = useState<'local_queue' | 'youtube_native_publish_at'>('youtube_native_publish_at');
  const [intervalMinutes, setIntervalMinutes] = useState<number>(90);
  const [startAt, setStartAt] = useState<string>(() => defaultUpcomingStart());
  const [startAtEdited, setStartAtEdited] = useState<boolean>(false);
  const [timezone, setTimezone] = useState<string>(detectedTz);

  // Shared context controls
  const [topicInput, setTopicInput] = useState<string>('');
  const [customSection, setCustomSection] = useState<string>('');
  const [language, setLanguage] = useState<string>('en');
  const [drafts, setDrafts] = useState<Record<string, VideoUnifiedDraft>>({});
  const [qualityResults, setQualityResults] = useState<Record<string, any>>({});
  const [overallQuality, setOverallQuality] = useState<string | null>(null);
  const [showPreview, setShowPreview] = useState(false);

  const [loadingAccounts, setLoadingAccounts] = useState(false);
  const [generatingAll, setGeneratingAll] = useState(false);
  const [regeneratingId, setRegeneratingId] = useState<string | null>(null);
  const [validating, setValidating] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [showFinalConfirm, setShowFinalConfirm] = useState(false);
  const [activeBatch, setActiveBatch] = useState<PublicationBatchResponse | null>(null);
  const [submissionKey, setSubmissionKey] = useState<string>(() => `archive_bulk_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`);
  const [retryingFieldKey, setRetryingFieldKey] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [ytQuota, setYtQuota] = useState<YouTubeDailyQuotaStatus | null>(null);

  const bulkBatchId = activeBatch?.id ?? null;
  const hasActiveBulkJobs = Boolean(
    activeBatch?.jobs.some((j) => ['scheduled', 'publishing', 'queued'].includes(j.status))
  );
  useEffect(() => {
    if (!isOpen || !bulkBatchId || !hasActiveBulkJobs) return;
    const unsub = sharedPollingCoordinator.subscribe(
      `bulk-batch:${bulkBatchId}`,
      {
        intervalMs: 2500,
        maxBackoffMs: 30000,
        pauseWhenHidden: true,
        shouldPoll: () => isOpen && hasActiveBulkJobs,
        fetcher: () => fetchBulkBatch(bulkBatchId),
        onData: (b) => setActiveBatch(b),
      },
      false,
    );
    return () => unsub();
  }, [isOpen, bulkBatchId, hasActiveBulkJobs]);

  useEffect(() => {
    if (!isOpen) return;
    if (!activeBatch) {
      try {
        const savedBatchId = window.sessionStorage?.getItem(ACTIVE_BATCH_STORAGE_KEY);
        if (savedBatchId) {
          void fetchBulkBatch(savedBatchId)
            .then((b) => setActiveBatch(b))
            .catch(() => {
              try {
                window.sessionStorage?.removeItem(ACTIVE_BATCH_STORAGE_KEY);
              } catch {}
            });
        }
      } catch {}
    }
    setErrorMsg(null);
    setSuccessMsg(null);
    setDrafts((prev) => {
      const next: Record<string, VideoUnifiedDraft> = { ...prev };
      for (const v of videos) {
        if (!next[v.id]) {
          next[v.id] = {
            activeTab: 'youtube',
            youtube: emptyPlatformDraft(v.title || 'Short Clip'),
            facebook: emptyPlatformDraft(v.title || 'Short Clip'),
            instagram: emptyPlatformDraft(v.title || 'Short Clip'),
            error: null,
          };
        }
      }
      return next;
    });

    setLoadingAccounts(true);
    fetchYouTubeDailyQuota()
      .then((q) => setYtQuota(q))
      .catch(() => setYtQuota(null));
    fetchSocialAccounts()
      .then((list) => {
        const eligible = list.filter((a) => a.connection_status === 'connected');
        setAccounts(list);
        setSelectedAccountIds(new Set(eligible.map((a) => a.id)));
      })
      .catch((err: any) => {
        setErrorMsg(err?.message || 'Failed to load connected social accounts.');
      })
      .finally(() => setLoadingAccounts(false));
  }, [isOpen, videos]);

  if (!isOpen) return null;

  const toggleAccount = (id: string) => {
    setSelectedAccountIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const applyDraftFromResponse = (
    videoId: string,
    platform: PlatformKey,
    m: Record<string, any>,
    fieldStatusesFromApi?: Record<string, any>
  ) => {
    setDrafts((prev) => {
      const curVideo = prev[videoId];
      if (!curVideo) return prev;
      const curPlat = curVideo[platform];
      const locked = curPlat.lockedFields;
      const isProtected = (f: string) =>
        locked.has(f) || curPlat.provenance[f] === 'manual';

      const nextTitle = isProtected('title')
        ? curPlat.title
        : String(m.title ?? curPlat.title);
      const nextDesc = isProtected('description')
        ? curPlat.description
        : String(m.description ?? curPlat.description);
      const nextCaption = isProtected('caption')
        ? curPlat.caption
        : String(m.caption ?? curPlat.caption);
      const nextTags = isProtected('tags')
        ? curPlat.tagsText
        : Array.isArray(m.tags)
        ? m.tags.join(', ')
        : curPlat.tagsText;
      const nextHashtags = isProtected('hashtags')
        ? curPlat.hashtagsText
        : Array.isArray(m.hashtags)
        ? m.hashtags.join(' ')
        : curPlat.hashtagsText;
      const nextThumb = isProtected('thumbnail')
        ? curPlat.thumbnailRef
        : m.thumbnail_ref ?? m.cover_frame_ref ?? curPlat.thumbnailRef ?? null;

      const apiDescStatus = fieldStatusesFromApi?.description?.status;
      const descOk = nextDesc.trim().length >= 10 && apiDescStatus !== 'failed';
      const nextStatuses: PlatformDraftState['fieldStatuses'] = {
        title: isProtected('title')
          ? 'manual'
          : nextTitle.trim()
          ? 'generated'
          : 'failed',
        description: isProtected('description')
          ? 'manual'
          : descOk
          ? 'generated'
          : 'failed',
        tags: isProtected('tags') ? 'manual' : 'generated',
        thumbnail: nextThumb ? 'generated' : 'needs_review',
      };
      const nextErrors: Record<string, string> = { ...curPlat.fieldErrors };
      if (nextStatuses.description === 'failed') {
        nextErrors.description =
          fieldStatusesFromApi?.description?.error_message ||
          'Description generation returned empty or insufficient text.';
      } else {
        delete nextErrors.description;
      }
      if (nextStatuses.title === 'failed') {
        nextErrors.title = 'Title is empty.';
      } else {
        delete nextErrors.title;
      }

      const nextPlat: PlatformDraftState = {
        ...curPlat,
        title: nextTitle,
        description: nextDesc,
        caption: nextCaption,
        tagsText: nextTags,
        hashtagsText: nextHashtags,
        thumbnailRef: nextThumb,
        provenance: {
          ...curPlat.provenance,
          title: isProtected('title') ? 'manual' : 'generated',
          description: isProtected('description') ? 'manual' : 'generated',
          caption: isProtected('caption') ? 'manual' : 'generated',
          tags: isProtected('tags') ? 'manual' : 'generated',
          hashtags: isProtected('hashtags') ? 'manual' : 'generated',
        },
        fieldStatuses: nextStatuses,
        fieldErrors: nextErrors,
        generated: true,
      };
      return { ...prev, [videoId]: { ...curVideo, [platform]: nextPlat, error: null } };
    });
  };

  const handleGenerateAllMetadata = async () => {
    if (videos.length === 0) return;
    setGeneratingAll(true);
    setErrorMsg(null);
    try {
      const activePlatforms = Array.from(
        new Set(
          accounts
            .filter((a) => selectedAccountIds.has(a.id))
            .map((a) => a.platform as PlatformKey)
        )
      );
      const platformsToGen: PlatformKey[] =
        activePlatforms.length > 0 ? activePlatforms : ['youtube'];
      const res = await bulkGenerateSocialMetadata({
        items: videos.map((v) => ({ project_id: v.project_id, export_id: v.id })),
        platforms: platformsToGen,
        topic: topicInput.trim() || undefined,
        publishing_context: customSection.trim() || undefined,
        metadata_language: language,
        force_overwrite: true,
      });
      const qMap: Record<string, any> = {};
      for (const itemRes of res.results || []) {
        if (itemRes.success && itemRes.drafts) {
          for (const plat of ['youtube', 'facebook', 'instagram'] as PlatformKey[]) {
            const d = itemRes.drafts[plat];
            const m = d?.current || d?.recommended;
            const fs = itemRes.field_statuses?.[plat];
            if (m) applyDraftFromResponse(itemRes.export_id, plat, m, fs);
            if (itemRes.quality?.[plat]) {
              qMap[`${itemRes.export_id}:${plat}`] = itemRes.quality[plat];
            }
          }
        } else if (!itemRes.success) {
          setDrafts((prev) => ({
            ...prev,
            [itemRes.export_id]: {
              ...prev[itemRes.export_id],
              error: itemRes.error_message || 'Generation failed for this clip.',
            },
          }));
        }
      }
      setQualityResults(qMap);
      if (res.failed > 0) {
        setErrorMsg(`${res.succeeded} succeeded, ${res.failed} failed (partial results preserved).`);
      }
    } catch (err: any) {
      setErrorMsg(err?.message || 'Bulk metadata generation failed.');
    } finally {
      setGeneratingAll(false);
    }
  };

  const handleRegenerateSingle = async (v: ArchiveSelectedVideo) => {
    setRegeneratingId(v.id);
    try {
      const res = await generateSocialMetadata({
        project_id: v.project_id,
        export_id: v.id,
        platforms: ['youtube', 'facebook', 'instagram'],
        topic: topicInput.trim() || undefined,
        publishing_context: customSection.trim() || undefined,
        metadata_language: language,
        force_overwrite: true,
      });
      for (const d of res) {
        const m = d.current || d.recommended;
        if (m) applyDraftFromResponse(v.id, d.platform, m);
      }
    } catch (err: any) {
      setDrafts((prev) => ({
        ...prev,
        [v.id]: { ...prev[v.id], error: err?.message || 'Regeneration failed.' },
      }));
    } finally {
      setRegeneratingId(null);
    }
  };

  const handleRetryField = async (
    v: ArchiveSelectedVideo,
    plat: PlatformKey,
    field: 'title' | 'description' | 'tags' | 'thumbnail'
  ) => {
    const key = `${v.id}:${plat}:${field}`;
    setRetryingFieldKey(key);
    try {
      const pd = drafts[v.id]?.[plat] || emptyPlatformDraft(v.title);
      const manualValues: Record<string, any> = {};
      if (field !== 'title' && pd.provenance.title === 'manual') manualValues.title = pd.title;
      if (field !== 'description' && pd.provenance.description === 'manual') manualValues.description = pd.description;
      if (field !== 'tags' && pd.provenance.tags === 'manual') {
        manualValues.tags = pd.tagsText.split(',').map((t) => t.trim()).filter(Boolean);
      }
      const res = await generateIndependentMetadataFields({
        project_id: v.project_id,
        export_id: v.id,
        platform: plat,
        requested_fields: [field],
        topic: topicInput.trim() || undefined,
        publishing_context: customSection.trim() || undefined,
        metadata_language: language,
        manual_values: manualValues,
        locked_fields: Array.from(pd.lockedFields).filter((f) => f !== field),
        overwrite_manual: true,
      });
      const fRes = res.fields?.[field];
      setDrafts((prev) => {
        const curV = prev[v.id];
        if (!curV) return prev;
        const curP = curV[plat];
        const nextErrors = { ...curP.fieldErrors };
        if (fRes?.status === 'failed') {
          nextErrors[field] = fRes.error_message || `Failed to generate ${field}.`;
        } else {
          delete nextErrors[field];
        }
        return {
          ...prev,
          [v.id]: {
            ...curV,
            [plat]: {
              ...curP,
              title: field === 'title' && fRes?.value ? String(fRes.value) : curP.title,
              description: field === 'description' && fRes?.value !== undefined ? String(fRes.value || '') : curP.description,
              tagsText: field === 'tags' && Array.isArray(fRes?.value) ? fRes.value.join(', ') : curP.tagsText,
              thumbnailRef: field === 'thumbnail' ? fRes?.value ?? curP.thumbnailRef : curP.thumbnailRef,
              fieldStatuses: {
                ...curP.fieldStatuses,
                [field]: (fRes?.status as FieldStatusKind) || 'failed',
              },
              fieldErrors: nextErrors,
            },
          },
        };
      });
    } catch (err: any) {
      setDrafts((prev) => {
        const curV = prev[v.id];
        if (!curV) return prev;
        const curP = curV[plat];
        return {
          ...prev,
          [v.id]: {
            ...curV,
            [plat]: {
              ...curP,
              fieldStatuses: { ...curP.fieldStatuses, [field]: 'failed' },
              fieldErrors: { ...curP.fieldErrors, [field]: err?.message || `Retry failed for ${field}.` },
            },
          },
        };
      });
    } finally {
      setRetryingFieldKey(null);
    }
  };

  const buildPlatformPayload = (v: ArchiveSelectedVideo, plat: PlatformKey): Record<string, any> => {
    const p = drafts[v.id]?.[plat] || emptyPlatformDraft(v.title);
    const hashtags = p.hashtagsText
      .split(/\s+/)
      .map((h) => h.trim())
      .filter(Boolean);
    if (plat === 'youtube') {
      const tags = p.tagsText
        .split(',')
        .map((t) => t.trim())
        .filter(Boolean);
      return { title: p.title, description: p.description, tags, hashtags };
    }
    if (plat === 'instagram') {
      return { caption: p.caption || p.description, hashtags };
    }
    return { description: p.description, hashtags };
  };

  const handleValidateQuality = async () => {
    if (videos.length === 0) return;
    setValidating(true);
    try {
      const items = videos.flatMap((v) =>
        (['youtube', 'facebook', 'instagram'] as PlatformKey[]).map((plat) => ({
          export_id: v.id,
          platform: plat,
          metadata: buildPlatformPayload(v, plat),
        }))
      );
      const res = await bulkValidateSocialMetadata({ items });
      const qMap: Record<string, any> = {};
      for (const r of res.results || []) {
        qMap[`${r.export_id}:${r.platform}`] = r;
      }
      setQualityResults(qMap);
      setOverallQuality(res.overall_status || null);
    } catch (err: any) {
      setErrorMsg(err?.message || 'Quality validation failed.');
    } finally {
      setValidating(false);
    }
  };

  const toggleLock = (videoId: string, plat: PlatformKey, field: string) => {
    setDrafts((prev) => {
      const curV = prev[videoId];
      if (!curV) return prev;
      const curP = curV[plat];
      const nextLocks = new Set(curP.lockedFields);
      if (nextLocks.has(field)) nextLocks.delete(field);
      else nextLocks.add(field);
      return {
        ...prev,
        [videoId]: { ...curV, [plat]: { ...curP, lockedFields: nextLocks } },
      };
    });
  };

  const updateField = (
    videoId: string,
    plat: PlatformKey,
    field: 'title' | 'description' | 'caption' | 'tagsText' | 'hashtagsText' | 'privacy',
    value: string
  ) => {
    setDrafts((prev) => {
      const curV = prev[videoId];
      if (!curV) return prev;
      const curP = curV[plat];
      const provKey = field === 'tagsText' ? 'tags' : field === 'hashtagsText' ? 'hashtags' : field;
      const nextStatuses = { ...curP.fieldStatuses };
      if (provKey === 'title' || provKey === 'description' || provKey === 'tags') {
        nextStatuses[provKey] = 'manual';
      }
      const nextErrors = { ...curP.fieldErrors };
      delete nextErrors[provKey];
      return {
        ...prev,
        [videoId]: {
          ...curV,
          [plat]: {
            ...curP,
            [field]: value,
            provenance: { ...curP.provenance, [provKey]: 'manual' },
            fieldStatuses: nextStatuses,
            fieldErrors: nextErrors,
          },
        },
      };
    });
  };

  const handleSubmit = async () => {
    const selectedAccounts = accounts.filter((a) => selectedAccountIds.has(a.id));
    if (selectedAccounts.length === 0 || videos.length === 0) {
      setErrorMsg('Select at least one connected social account and one video.');
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const items = videos.flatMap((v) =>
        selectedAccounts.map((acc) => {
          const plat = acc.platform as PlatformKey;
          const p = drafts[v.id]?.[plat] || emptyPlatformDraft(v.title);
          return {
            project_id: v.project_id,
            export_id: v.id,
            account_id: acc.id,
            platform: plat,
            privacy_status: p.privacy,
            metadata: buildPlatformPayload(v, plat),
          };
        })
      );

      const effectiveStartAt =
        scheduleMode === 'sequential'
          ? startAtEdited
            ? startAt
            : defaultUpcomingStart()
          : undefined;
      const batch = await createBulkBatch({
        name: `Archive Share (${videos.length} videos)`,
        idempotency_key: submissionKey,
        schedule_mode: scheduleMode,
        interval_minutes: scheduleMode === 'sequential' ? Math.max(1, intervalMinutes) : undefined,
        timezone: canonicalizeTimezone(timezone),
        start_at: effectiveStartAt,
        upload_strategy: scheduleMode === 'sequential' ? uploadStrategy : 'local_queue',
        confirmed_by_user: true,
        items,
      });
      setActiveBatch(batch);
      try {
        window.sessionStorage?.setItem(ACTIVE_BATCH_STORAGE_KEY, batch.id);
      } catch {}
      setShowFinalConfirm(false);
      setSuccessMsg(`Batch ${batch.id} submitted with ${batch.jobs.length} publication job(s).`);
      onSuccess?.(batch.id);
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to queue bulk social publishing.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 overflow-y-auto">
      <div className="w-full max-w-5xl rounded-2xl border border-border bg-surface shadow-2xl overflow-hidden my-auto max-h-[92vh] flex flex-col">
        <div className="flex items-center justify-between px-5 py-4 border-b border-border">
          <div>
            <h2 className="text-base font-bold text-text-primary flex items-center gap-2">
              <Send className="w-4 h-4 text-indigo-400" />
              Share &amp; Bulk Schedule Selected Videos ({videos.length})
            </h2>
            <p className="text-xs text-text-secondary">
              Unified YouTube, Facebook &amp; Instagram metadata with field locks, quality diagnostics, and interval scheduling.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close bulk publish modal"
            className="p-1.5 rounded-lg text-text-muted hover:text-text-primary hover:bg-surface-subtle"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 space-y-5 overflow-y-auto flex-1">
          {errorMsg && (
            <div className="p-3 rounded-xl border border-red-500/30 bg-red-500/10 text-xs text-red-300 flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}
          {successMsg && (
            <div className="p-3 rounded-xl border border-emerald-500/30 bg-emerald-500/10 text-xs text-emerald-300 flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 shrink-0" />
              <span>{successMsg}</span>
            </div>
          )}

          {!activeBatch && (
            <>
          {/* 1. Social Accounts */}
          <div className="p-3.5 rounded-xl border border-border bg-canvas space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-text-primary">
                1. Social Accounts (Default: All Connected)
              </span>
              {loadingAccounts && <Loader2 className="w-3.5 h-3.5 animate-spin text-text-muted" />}
            </div>
            {accounts.length === 0 ? (
              <p className="text-xs text-text-muted">
                No connected social accounts found. Connect YouTube, Facebook, or Instagram in Social Accounts first.
              </p>
            ) : (
              <div className="flex flex-wrap gap-2">
                {accounts.map((acc) => (
                  <label
                    key={acc.id}
                    className={`flex items-center gap-2 px-3 py-1.5 rounded-lg border text-xs cursor-pointer ${
                      selectedAccountIds.has(acc.id)
                        ? 'border-indigo-500 bg-indigo-500/15 text-text-primary'
                        : 'border-border bg-surface text-text-secondary'
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={selectedAccountIds.has(acc.id)}
                      onChange={() => toggleAccount(acc.id)}
                    />
                    <span className="capitalize font-medium">{acc.platform}</span>
                    <span className="text-text-muted">({acc.account_name})</span>
                  </label>
                ))}
              </div>
            )}
            {ytQuota &&
              accounts.some((a) => selectedAccountIds.has(a.id) && a.platform === 'youtube') && (
                <div
                  className={`mt-2 p-2.5 rounded-lg border text-[11px] flex items-start gap-2 ${
                    videos.length > ytQuota.remaining_today
                      ? 'border-amber-500/40 bg-amber-500/10 text-amber-200'
                      : 'border-border bg-surface text-text-secondary'
                  }`}
                >
                  <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5 text-amber-400" />
                  <div>
                    <span className="font-semibold text-text-primary">
                      YouTube Daily API Quota: {ytQuota.remaining_today} / {ytQuota.daily_upload_cap} uploads remaining today
                    </span>{' '}
                    <span className="text-text-muted">
                      (10,000 units/day ÷ 1,600 units per upload).
                    </span>
                    {videos.length > ytQuota.remaining_today && (
                      <p className="mt-0.5 text-amber-200/90">
                        You selected {videos.length} videos. ZEZEdit will upload up to {ytQuota.remaining_today} today and automatically schedule the remaining {videos.length - ytQuota.remaining_today} after the next daily quota reset to prevent limit failures.
                      </p>
                    )}
                  </div>
                </div>
              )}
          </div>

          {/* 2. Upload Timing */}
          <div className="p-3.5 rounded-xl border border-border bg-canvas space-y-3">
            <span className="text-xs font-semibold text-text-primary flex items-center gap-1.5">
              <CalendarClock className="w-4 h-4 text-indigo-400" />
              2. Upload Timing &amp; Interval
            </span>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => setScheduleMode('immediate')}
                className={`px-3 py-1.5 rounded-lg border text-xs ${
                  scheduleMode === 'immediate'
                    ? 'border-indigo-500 bg-indigo-500/15 text-text-primary font-semibold'
                    : 'border-border bg-surface text-text-secondary'
                }`}
              >
                Upload All at Once (Now)
              </button>
              <button
                type="button"
                onClick={() => setScheduleMode('sequential')}
                className={`px-3 py-1.5 rounded-lg border text-xs ${
                  scheduleMode === 'sequential'
                    ? 'border-indigo-500 bg-indigo-500/15 text-text-primary font-semibold'
                    : 'border-border bg-surface text-text-secondary'
                }`}
              >
                Auto-Schedule with Time Interval
              </button>
            </div>

            {scheduleMode === 'sequential' && (
              <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  {INTERVAL_PRESETS.map((p) => (
                    <button
                      key={p.minutes}
                      type="button"
                      onClick={() => setIntervalMinutes(p.minutes)}
                      className={`px-2.5 py-1 rounded text-[11px] border ${
                        intervalMinutes === p.minutes
                          ? 'border-indigo-500 bg-indigo-500/20 text-text-primary font-semibold'
                          : 'border-border bg-surface text-text-secondary'
                      }`}
                    >
                      {p.label}
                    </button>
                  ))}
                  <label className="flex items-center gap-1.5 text-[11px] text-text-secondary ml-2">
                    <span>Custom (min):</span>
                    <input
                      type="number"
                      min={1}
                      max={43200}
                      value={intervalMinutes}
                      onChange={(e) => setIntervalMinutes(Math.max(1, Number(e.target.value) || 30))}
                      className="w-20 px-2 py-1 rounded bg-surface border border-border text-text-primary"
                    />
                  </label>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                  <label className="space-y-1">
                    <span className="text-[11px] text-text-muted">First Video Schedule Time</span>
                    <input
                      type="datetime-local"
                      value={startAt}
                      onChange={(e) => {
                        setStartAt(e.target.value);
                        setStartAtEdited(true);
                      }}
                      className="w-full px-2.5 py-1.5 rounded-lg bg-surface border border-border text-text-primary"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="text-[11px] text-text-muted">Timezone</span>
                    <input
                      type="text"
                      value={timezone}
                      onChange={(e) => setTimezone(e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded-lg bg-surface border border-border text-text-primary"
                    />
                  </label>
                </div>
                <label className="flex items-start gap-2 pt-1 text-[11px] text-text-secondary cursor-pointer">
                  <input
                    type="checkbox"
                    checked={uploadStrategy === 'youtube_native_publish_at'}
                    onChange={(e) =>
                      setUploadStrategy(e.target.checked ? 'youtube_native_publish_at' : 'local_queue')
                    }
                    className="mt-0.5 rounded border-border"
                  />
                  <span>
                    <strong className="text-text-primary">Upload all now &amp; schedule on YouTube (publishAt)</strong> — uploads immediately as private so YouTube publishes automatically at each interval even if ZEZEdit is closed.
                  </span>
                </label>
              </div>
            )}
          </div>

          {/* 3. Shared Context + Generation & Quality Diagnostics */}
          <div className="p-3.5 rounded-xl border border-border bg-canvas space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold text-text-primary flex items-center gap-1.5">
                <Sparkles className="w-4 h-4 text-amber-400" />
                3. Shared Context &amp; Unified Multi-Platform SEO
              </span>
              <div className="flex flex-wrap items-center gap-2">
                {overallQuality && (
                  <Badge variant={qualityBadgeVariant(overallQuality)}>
                    Quality: {overallQuality}
                  </Badge>
                )}
                <Button
                  variant="outline"
                  size="sm"
                  disabled={validating}
                  onClick={() => void handleValidateQuality()}
                  leftIcon={<ShieldCheck className="w-3.5 h-3.5" />}
                >
                  Check Quality
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setShowPreview((p) => !p)}
                  leftIcon={<Eye className="w-3.5 h-3.5" />}
                >
                  {showPreview ? 'Hide Preview' : 'Preview Payloads'}
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  disabled={generatingAll}
                  onClick={() => void handleGenerateAllMetadata()}
                  leftIcon={
                    generatingAll ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />
                  }
                >
                  {generatingAll ? 'Generating...' : 'Generate Metadata for All'}
                </Button>
              </div>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-xs">
              <input
                type="text"
                value={topicInput}
                onChange={(e) => setTopicInput(e.target.value)}
                placeholder="Optional topic / game / creator focus..."
                className="px-3 py-1.5 rounded-lg bg-surface border border-border text-text-primary"
              />
              <input
                type="text"
                value={customSection}
                onChange={(e) => setCustomSection(e.target.value)}
                placeholder="Specific section to include in every description (links, credits, CTA)..."
                className="px-3 py-1.5 rounded-lg bg-surface border border-border text-text-primary"
              />
              <select
                aria-label="Metadata Language"
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
                className="px-3 py-1.5 rounded-lg bg-surface border border-border text-text-primary"
              >
                <option value="en">Language: English (en)</option>
                <option value="bn">Language: Bengali (bn)</option>
                <option value="hi">Language: Hindi (hi)</option>
              </select>
            </div>
          </div>

          {/* 4. Per-Video Platform Tabs, Locks & Diagnostics */}
          <div className="space-y-3">
            {videos.map((v, idx) => {
              const vd = drafts[v.id] || {
                activeTab: 'youtube' as PlatformKey,
                youtube: emptyPlatformDraft(v.title),
                facebook: emptyPlatformDraft(v.title),
                instagram: emptyPlatformDraft(v.title),
              };
              const activePlat = vd.activeTab;
              const pd = vd[activePlat];
              const qRes = qualityResults[`${v.id}:${activePlat}`];
              const ytTagChars = computeYouTubeTagsSerializedLen(pd.tagsText);

              return (
                <div key={v.id} className="p-3.5 rounded-xl border border-border bg-canvas space-y-2.5 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-text-muted">#{idx + 1}</span>
                      <span className="font-semibold text-text-primary">{v.title}</span>
                      {pd.generated && <Badge variant="success">Auto-SEO Ready</Badge>}
                      {qRes && (
                        <Badge variant={qualityBadgeVariant(qRes.status)}>{qRes.status}</Badge>
                      )}
                    </div>
                    <div className="flex items-center gap-2">
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={regeneratingId === v.id}
                        onClick={() => void handleRegenerateSingle(v)}
                        leftIcon={
                          <RefreshCw
                            className={`w-3 h-3 ${regeneratingId === v.id ? 'animate-spin' : ''}`}
                          />
                        }
                      >
                        Regenerate Unlocked
                      </Button>
                      <select
                        aria-label={`Privacy for ${v.title}`}
                        value={pd.privacy}
                        onChange={(e) => updateField(v.id, activePlat, 'privacy', e.target.value)}
                        className="px-2 py-1 rounded bg-surface border border-border text-text-primary"
                      >
                        <option value="private">Private (Default)</option>
                        <option value="unlisted">Unlisted</option>
                        <option value="public">Public</option>
                      </select>
                    </div>
                  </div>

                  {vd.error && <p className="text-red-300 text-[11px]">{vd.error}</p>}

                  {/* Platform Tabs */}
                  <div className="flex items-center gap-1.5 border-b border-border pb-2">
                    {(['youtube', 'facebook', 'instagram'] as PlatformKey[]).map((plat) => (
                      <button
                        key={plat}
                        type="button"
                        onClick={() =>
                          setDrafts((prev) => ({
                            ...prev,
                            [v.id]: { ...vd, activeTab: plat },
                          }))
                        }
                        className={`px-3 py-1 rounded-md text-[11px] capitalize font-medium transition ${
                          activePlat === plat
                            ? 'bg-indigo-600 text-white'
                            : 'bg-surface text-text-secondary hover:text-text-primary border border-border'
                        }`}
                      >
                        {plat}
                      </button>
                    ))}
                  </div>

                  {activePlat === 'youtube' && (
                    <div className="space-y-2">
                      <div className="flex items-center justify-between text-[10px] text-text-muted">
                        <span>
                          Title ({pd.title.length}/100) • Source: {pd.provenance.title || 'generated'}
                        </span>
                        <button
                          type="button"
                          onClick={() => toggleLock(v.id, 'youtube', 'title')}
                          className="flex items-center gap-1 text-text-secondary hover:text-text-primary"
                        >
                          {pd.lockedFields.has('title') ? <Lock className="w-3 h-3 text-amber-400" /> : <Unlock className="w-3 h-3" />}
                          {pd.lockedFields.has('title') ? 'Locked' : 'Lock'}
                        </button>
                      </div>
                      <input
                        type="text"
                        value={pd.title}
                        onChange={(e) => updateField(v.id, 'youtube', 'title', e.target.value)}
                        placeholder="YouTube title..."
                        className="w-full px-2.5 py-1.5 rounded-lg bg-surface border border-border text-text-primary"
                      />
                    </div>
                  )}

                  {activePlat !== 'instagram' ? (
                    <div className="space-y-1">
                      <div className="flex items-center justify-between text-[10px] text-text-muted">
                        <span className="flex items-center gap-1.5">
                          <span>
                            Description ({pd.description.length}/
                            {activePlat === 'youtube' ? '5000 bytes' : '63206 chars'})
                          </span>
                          {pd.fieldStatuses.description !== 'not_requested' && (
                            <Badge
                              variant={
                                pd.fieldStatuses.description === 'failed'
                                  ? 'danger'
                                  : pd.fieldStatuses.description === 'manual'
                                  ? 'info'
                                  : 'success'
                              }
                            >
                              {pd.fieldStatuses.description}
                            </Badge>
                          )}
                        </span>
                        <div className="flex items-center gap-2">
                          {pd.fieldStatuses.description === 'failed' && (
                            <button
                              type="button"
                              onClick={() => void handleRetryField(v, activePlat, 'description')}
                              disabled={retryingFieldKey === `${v.id}:${activePlat}:description`}
                              className="text-red-300 hover:text-red-200 underline"
                            >
                              {retryingFieldKey === `${v.id}:${activePlat}:description` ? 'Retrying...' : 'Retry Description'}
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => toggleLock(v.id, activePlat, 'description')}
                            className="flex items-center gap-1 text-text-secondary hover:text-text-primary"
                          >
                            {pd.lockedFields.has('description') ? <Lock className="w-3 h-3 text-amber-400" /> : <Unlock className="w-3 h-3" />}
                            {pd.lockedFields.has('description') ? 'Locked' : 'Lock'}
                          </button>
                        </div>
                      </div>
                      {pd.fieldErrors.description && (
                        <div className="text-[11px] text-red-300">{pd.fieldErrors.description}</div>
                      )}
                      <textarea
                        rows={2}
                        value={pd.description}
                        onChange={(e) => updateField(v.id, activePlat, 'description', e.target.value)}
                        placeholder={`${activePlat} description...`}
                        className="w-full px-2.5 py-1.5 rounded-lg bg-surface border border-border text-text-primary"
                      />
                    </div>
                  ) : (
                    <div className="space-y-1">
                      <div className="flex items-center justify-between text-[10px] text-text-muted">
                        <span>Instagram Caption ({pd.caption.length}/2200 chars, 125 fold advisory)</span>
                        <button
                          type="button"
                          onClick={() => toggleLock(v.id, 'instagram', 'caption')}
                          className="flex items-center gap-1 text-text-secondary hover:text-text-primary"
                        >
                          {pd.lockedFields.has('caption') ? <Lock className="w-3 h-3 text-amber-400" /> : <Unlock className="w-3 h-3" />}
                          {pd.lockedFields.has('caption') ? 'Locked' : 'Lock'}
                        </button>
                      </div>
                      <textarea
                        rows={2}
                        value={pd.caption}
                        onChange={(e) => updateField(v.id, 'instagram', 'caption', e.target.value)}
                        placeholder="Instagram Reel caption..."
                        className="w-full px-2.5 py-1.5 rounded-lg bg-surface border border-border text-text-primary"
                      />
                    </div>
                  )}

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    {activePlat === 'youtube' && (
                      <div>
                        <div className="flex justify-between text-[10px] text-text-muted mb-0.5">
                          <span>Tags (serialized YouTube budget)</span>
                          <span className={ytTagChars > 500 ? 'text-red-400 font-semibold' : ''}>
                            {ytTagChars} / 500 chars
                          </span>
                        </div>
                        <input
                          type="text"
                          value={pd.tagsText}
                          onChange={(e) => updateField(v.id, 'youtube', 'tagsText', e.target.value)}
                          placeholder="comma-separated tags..."
                          className="w-full px-2.5 py-1 rounded bg-surface border border-border text-text-primary"
                        />
                      </div>
                    )}
                    <div>
                      <div className="flex justify-between text-[10px] text-text-muted mb-0.5">
                        <span>Hashtags</span>
                        <span>{pd.hashtagsText.split(/\s+/).filter(Boolean).length}</span>
                      </div>
                      <input
                        type="text"
                        value={pd.hashtagsText}
                        onChange={(e) => updateField(v.id, activePlat, 'hashtagsText', e.target.value)}
                        placeholder="#tag1 #tag2..."
                        className="w-full px-2.5 py-1 rounded bg-surface border border-border text-text-primary"
                      />
                    </div>
                  </div>

                  {qRes?.issues?.length > 0 && (
                    <div className="p-2 rounded bg-surface border border-border text-[11px] space-y-0.5">
                      {qRes.issues.map((iss: any, i: number) => (
                        <div key={i} className={iss.severity === 'error' ? 'text-red-300' : 'text-amber-300'}>
                          • {iss.message}
                        </div>
                      ))}
                    </div>
                  )}

                  {showPreview && (
                    <pre className="p-2 rounded bg-surface border border-border text-[10px] text-text-secondary overflow-x-auto">
                      {JSON.stringify(buildPlatformPayload(v, activePlat), null, 2)}
                    </pre>
                  )}
                </div>
              );
            })}
          </div>

          {/* 5. Final Batch Review & Explicit Confirmation */}
          {showFinalConfirm && (
            <div className="p-4 rounded-xl border border-amber-500/40 bg-amber-500/5 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-xs font-semibold text-amber-200 flex items-center gap-1.5">
                  <AlertTriangle className="w-4 h-4" />
                  Final Batch Review ({videos.length} Video(s) · {scheduleMode === 'immediate' ? 'Immediate Upload' : `Scheduled every ${intervalMinutes}m`})
                </h3>
                <button
                  type="button"
                  onClick={() => setShowFinalConfirm(false)}
                  className="text-xs text-text-secondary hover:text-text-primary"
                >
                  Back to Edit
                </button>
              </div>
              <div className="space-y-2 max-h-56 overflow-y-auto">
                {videos.map((v) => {
                  const yt = drafts[v.id]?.youtube || emptyPlatformDraft(v.title);
                  return (
                    <div key={v.id} className="p-2.5 rounded-lg bg-surface border border-border text-xs space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium text-text-primary truncate">{v.title}</span>
                        <Badge variant={yt.privacy === 'public' ? 'warning' : 'default'}>
                          Visibility: {yt.privacy.toUpperCase()}
                        </Badge>
                      </div>
                      <div className="text-[11px] text-text-secondary">
                        <strong>Title:</strong> {yt.title}
                      </div>
                      <div className="text-[11px] text-text-secondary line-clamp-2">
                        <strong>Description:</strong> {yt.description || '(Empty)'}
                      </div>
                      <div className="text-[11px] text-text-muted">
                        <strong>Tags:</strong> {yt.tagsText || '(None)'} · <strong>Thumbnail:</strong> {yt.thumbnailRef ? 'Extracted frame ready' : 'Auto frame'}
                      </div>
                    </div>
                  );
                })}
              </div>
              <div className="flex items-center justify-end gap-2">
                <Button variant="outline" size="sm" onClick={() => setShowFinalConfirm(false)}>
                  Cancel Review
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  disabled={submitting}
                  onClick={() => void handleSubmit()}
                >
                  {submitting ? 'Submitting...' : `Confirm & Submit ${videos.length} Video(s)`}
                </Button>
              </div>
            </div>
          )}
            </>
          )}

          {/* 6. Real Backend Upload Progress & Per-Video Status (Dedicated Progress View) */}
          {activeBatch && (
            <div className="p-4 rounded-xl border border-border bg-canvas space-y-4">
              {(() => {
                const jobs = activeBatch.jobs || [];
                const completed = jobs.filter((j) => ['published', 'scheduled_on_platform'].includes(j.status)).length;
                const uploading = jobs.filter((j) => j.status === 'publishing').length;
                const failed = jobs.filter((j) => ['failed', 'blocked', 'requires_user_action', 'outcome_unknown'].includes(j.status)).length;
                const waiting = jobs.filter((j) => ['scheduled', 'queued'].includes(j.status)).length;
                const remaining = waiting + uploading;
                const overallPct = jobs.length > 0 ? Math.round(((completed + failed) / jobs.length) * 100) : 0;
                const activeJob = jobs.find((j) => j.status === 'publishing') || jobs.find((j) => ['scheduled', 'queued'].includes(j.status));
                return (
                  <div className="space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="font-semibold text-text-primary">
                        Batch Progress ({activeBatch.id}) · {overallPct}%
                      </span>
                      <span className="text-text-secondary tabular-nums">
                        Timezone: {activeBatch.timezone}
                      </span>
                    </div>
                    <div className="w-full h-2 rounded-full bg-surface overflow-hidden">
                      <div
                        className="h-full bg-indigo-500 transition-all duration-300"
                        style={{ width: `${Math.max(4, overallPct)}%` }}
                      />
                    </div>
                    <div className="grid grid-cols-2 sm:grid-cols-6 gap-2 text-[11px]">
                      <div className="p-2 rounded-lg bg-surface border border-border">Total: <strong>{jobs.length}</strong></div>
                      <div className="p-2 rounded-lg bg-surface border border-border text-emerald-300">Completed: <strong>{completed}</strong></div>
                      <div className="p-2 rounded-lg bg-surface border border-border text-indigo-300">Uploading: <strong>{uploading}</strong></div>
                      <div className="p-2 rounded-lg bg-surface border border-border">Waiting: <strong>{waiting}</strong></div>
                      <div className="p-2 rounded-lg bg-surface border border-border text-rose-300">Failed: <strong>{failed}</strong></div>
                      <div className="p-2 rounded-lg bg-surface border border-border">Remaining: <strong>{remaining}</strong></div>
                    </div>
                    {activeJob && (
                      <div className="text-xs text-text-secondary">
                        Current: <strong className="text-text-primary">{activeJob.export_title || activeJob.export_id}</strong> ({activeJob.platform}) · Stage: {activeJob.status}
                      </div>
                    )}
                  </div>
                );
              })()}
              <div className="space-y-2">
                {activeBatch.jobs.map((job) => {
                  const stageLabel =
                    job.status === 'published'
                      ? 'Published'
                      : job.status === 'scheduled_on_platform'
                      ? 'Scheduled on Platform'
                      : job.status === 'publishing'
                      ? (job.total_bytes || 0) > 0
                        ? 'Platform Upload Transfer'
                        : 'Platform Upload (Indeterminate)'
                      : job.status === 'scheduled' || job.status === 'queued'
                      ? job.scheduled_at_utc
                        ? `Waiting in Queue (Scheduled ${new Date(job.scheduled_at_utc).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })})`
                        : 'Waiting in Queue'
                      : job.status === 'outcome_unknown'
                      ? 'Outcome Unknown (Reconcile)'
                      : 'Failed';
                  return (
                  <div key={job.id} className="p-2.5 rounded-lg bg-surface border border-border text-xs space-y-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium text-text-primary truncate">
                        {job.export_title || job.export_id} ({job.platform})
                      </span>
                      <Badge
                        variant={
                          job.status === 'published' || job.status === 'scheduled_on_platform'
                            ? 'success'
                            : job.status === 'failed' || job.status === 'outcome_unknown'
                            ? 'danger'
                            : 'info'
                        }
                      >
                        {job.status}
                      </Badge>
                    </div>
                    <div className="text-[11px] text-text-muted">Stage: {stageLabel}</div>
                    {(job.total_bytes || 0) > 0 ? (
                      <div className="space-y-1">
                        <div className="text-[11px] text-text-secondary tabular-nums">
                          Uploaded {job.bytes_uploaded || 0} / {job.total_bytes} bytes ({job.progress_percent ?? 0}%)
                        </div>
                        <div className="w-full h-1.5 rounded-full bg-canvas overflow-hidden">
                          <div className="h-full bg-indigo-500" style={{ width: `${Math.min(100, job.progress_percent ?? 0)}%` }} />
                        </div>
                      </div>
                    ) : job.status === 'publishing' ? (
                      <div className="w-full h-1.5 rounded-full bg-canvas overflow-hidden">
                        <div className="h-full w-1/3 bg-indigo-400 animate-pulse" />
                      </div>
                    ) : null}
                    {(job.remote_media_id || job.published_url) && (
                      <div className="text-[11px] text-emerald-300 flex flex-wrap items-center gap-2">
                        {job.remote_media_id && <span>Remote ID: <code className="font-mono">{job.remote_media_id}</code></span>}
                        {job.published_url && (
                          <a href={job.published_url} target="_blank" rel="noreferrer" className="underline">
                            Open on {job.platform}
                          </a>
                        )}
                      </div>
                    )}
                    {job.last_error_message && (
                      <div className="text-[11px] text-red-300">{job.last_error_message}</div>
                    )}
                    <div className="flex items-center gap-2">
                      {['failed', 'outcome_unknown', 'blocked', 'requires_user_action'].includes(job.status) && (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() =>
                            void retryBulkJob(job.id).then(() =>
                              fetchBulkBatch(activeBatch.id).then((b) => setActiveBatch(b))
                            )
                          }
                        >
                          Retry Upload
                        </Button>
                      )}
                      {job.status === 'scheduled' && (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() =>
                            void cancelBulkJob(job.id).then(() =>
                              fetchBulkBatch(activeBatch.id).then((b) => setActiveBatch(b))
                            )
                          }
                        >
                          Cancel
                        </Button>
                      )}
                    </div>
                  </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 px-5 py-3.5 border-t border-border bg-surface">
          <Button variant="outline" size="sm" onClick={onClose}>
            Close
          </Button>
          {activeBatch ? (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setActiveBatch(null);
                setSuccessMsg(null);
                setSubmissionKey(`archive_bulk_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`);
                try {
                  window.sessionStorage?.removeItem(ACTIVE_BATCH_STORAGE_KEY);
                } catch {}
              }}
            >
              Start New Batch
            </Button>
          ) : !showFinalConfirm ? (
            <Button
              variant="primary"
              size="sm"
              disabled={submitting || selectedAccountIds.size === 0 || videos.length === 0}
              onClick={() => setShowFinalConfirm(true)}
              leftIcon={<Send className="w-3.5 h-3.5" />}
            >
              {scheduleMode === 'immediate'
                ? `Review & Publish ${videos.length} Video(s)`
                : `Review & Schedule ${videos.length} Video(s) (${intervalMinutes}m interval)`}
            </Button>
          ) : null}
        </div>
      </div>
    </div>
  );
};
