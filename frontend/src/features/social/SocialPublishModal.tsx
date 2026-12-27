import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  Globe,
  Info,
  Loader2,
  Save,
  Send,
  Share2,
  Sparkles,
  Tag,
  X,
  Youtube,
  Instagram,
  Facebook,
} from 'lucide-react';
import { Button } from '../../components/ui/Button';
import { Badge } from '../../components/ui/Badge';
import {
  checkPublishDuplicates,
  confirmManualSocialUpload,
  fetchManualFallbackData,
  fetchSocialPlatforms,
  fetchSocialReviewContract,
  getExportDownloadUrl,
  listExportPublishRequests,
  publishVideoToSocial,
  submitMultiPublishRequest,
  updateSocialMetadataDraft,
} from '../../services/apiClient';
import { ExportItem } from '../../types/exports';
import {
  DuplicateCheckResponse,
  ExportReviewContractResponse,
  ManualFallbackDataResponse,
  PublishRequestResponse,
  SocialAccountResponse,
  SocialMetadataDraftResponse,
  SocialPlatformInfo,
  SocialPublishResponse,
} from '../../types/social';
import { DestinationSelector } from './DestinationSelector';
import { PublishingDashboard } from './PublishingDashboard';
import { SocialMetadataAssistant } from './SocialMetadataAssistant';
import { PublicationDetailModal } from './PublicationDetailModal';

interface SocialPublishModalProps {
  isOpen: boolean;
  onClose: () => void;
  projectId: string;
  video: ExportItem | null;
}

interface PlatformFormState {
  title: string;
  description: string;
  caption: string;
  tags: string[];
  hashtags: string[];
  pinnedComment: string;
  privacyStatus: string;
  audience: string;
  categoryId: string;
  defaultLanguage: string;
  containsSyntheticMedia: boolean;
  accessibilityDescription: string;
}

const YOUTUBE_CATEGORIES = [
  { id: '22', label: 'People & Blogs' },
  { id: '24', label: 'Entertainment' },
  { id: '27', label: 'Education' },
  { id: '28', label: 'Science & Technology' },
  { id: '20', label: 'Gaming' },
  { id: '23', label: 'Comedy' },
  { id: '26', label: 'Howto & Style' },
  { id: '10', label: 'Music' },
  { id: '25', label: 'News & Politics' },
];

const YOUTUBE_LANGUAGES = [
  { code: 'en', label: 'English (en)' },
  { code: 'bn', label: 'Bengali / বাংলা (bn)' },
  { code: 'hi', label: 'Hindi / हिन्दी (hi)' },
  { code: 'es', label: 'Spanish (es)' },
  { code: 'fr', label: 'French (fr)' },
  { code: 'de', label: 'German (de)' },
  { code: 'ja', label: 'Japanese (ja)' },
];

const createDefaultFormState = (defaultTitle: string): Record<string, PlatformFormState> => ({
  youtube: {
    title: defaultTitle,
    description: `${defaultTitle}\n\nEdited and rendered with ZEZEdit 2.0 Studio.\n\n#Shorts`,
    caption: '',
    tags: ['Shorts', 'ZEZEdit', 'Video'],
    hashtags: ['#Shorts'],
    pinnedComment: '',
    privacyStatus: 'private',
    audience: 'not_for_kids',
    categoryId: '22',
    defaultLanguage: 'en',
    containsSyntheticMedia: false,
    accessibilityDescription: '',
  },
  instagram: {
    title: '',
    description: '',
    caption: `${defaultTitle}\n\nCreated with ZEZEdit 2.0.\n\n#Reels`,
    tags: [],
    hashtags: ['#Reels'],
    pinnedComment: '',
    privacyStatus: 'public',
    audience: 'general',
    categoryId: '22',
    defaultLanguage: 'en',
    containsSyntheticMedia: false,
    accessibilityDescription: defaultTitle,
  },
  facebook: {
    title: '',
    description: `${defaultTitle} — Created with ZEZEdit 2.0.\n\n#Reels`,
    caption: '',
    tags: [],
    hashtags: ['#Reels'],
    pinnedComment: '',
    privacyStatus: 'public',
    audience: 'general',
    categoryId: '22',
    defaultLanguage: 'en',
    containsSyntheticMedia: false,
    accessibilityDescription: '',
  },
});

export const SocialPublishModal: React.FC<SocialPublishModalProps> = ({
  isOpen,
  onClose,
  projectId,
  video,
}) => {
  const [platforms, setPlatforms] = useState<SocialPlatformInfo[]>([]);
  const [selectedPlatform, setSelectedPlatform] = useState<string>('youtube');
  const [, setLoadingPlatforms] = useState(false);

  // Authoritative publishing metadata form state per platform
  const [formData, setFormData] = useState<Record<string, PlatformFormState>>(() =>
    createDefaultFormState('ZEZEdit Video Short')
  );
  const [formDirty, setFormDirty] = useState<Record<string, boolean>>({});
  const [draftAppliedStatus, setDraftAppliedStatus] = useState<Record<string, 'applied' | 'saved' | 'idle'>>({});
  const [savingSection3Draft, setSavingSection3Draft] = useState(false);
  const [newSection3TagInput, setNewSection3TagInput] = useState('');

  // Fallback single-publish states for backward compatibility and simulation
  const [isTestMode, setIsTestMode] = useState(false);
  const [isPublishing, setIsPublishing] = useState(false);
  const [publishResult, setPublishResult] = useState<SocialPublishResponse | null>(null);
  const [publishError, setPublishError] = useState<string | null>(null);

  // Manual fallback state
  const [manualData, setManualData] = useState<ManualFallbackDataResponse | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [selectedAccounts, setSelectedAccounts] = useState<SocialAccountResponse[]>([]);
  const [showMetadataAssistant, setShowMetadataAssistant] = useState(true);

  // Stage 6 multi-destination publishing state
  const [reviewContract, setReviewContract] = useState<ExportReviewContractResponse | null>(null);
  const [confirmedExternalSend, setConfirmedExternalSend] = useState(false);
  const [publishMode, setPublishMode] = useState<'now' | 'schedule'>('now');
  const [scheduleLocalDateTime, setScheduleLocalDateTime] = useState<string>('');
  const localTimeZone = useMemo(
    () => (typeof Intl !== 'undefined' ? Intl.DateTimeFormat().resolvedOptions().timeZone : 'Local'),
    []
  );
  const scheduleIsoUtc = useMemo(() => {
    if (publishMode !== 'schedule' || !scheduleLocalDateTime) return null;
    const d = new Date(scheduleLocalDateTime);
    if (Number.isNaN(d.getTime())) return null;
    return d.toISOString();
  }, [publishMode, scheduleLocalDateTime]);
  const scheduleValidationError = useMemo(() => {
    if (publishMode !== 'schedule') return null;
    if (!scheduleLocalDateTime) return 'Select a future date and time to schedule YouTube publication.';
    const d = new Date(scheduleLocalDateTime);
    if (Number.isNaN(d.getTime())) return 'Invalid scheduled date/time.';
    if (d.getTime() <= Date.now()) return 'Scheduled time must be strictly in the future.';
    return null;
  }, [publishMode, scheduleLocalDateTime]);
  const [acknowledgedNeedsReview, setAcknowledgedNeedsReview] = useState(false);
  const [activePublishRequest, setActivePublishRequest] = useState<PublishRequestResponse | null>(null);
  const [submittingMulti, setSubmittingMulti] = useState(false);
  const [multiError, setMultiError] = useState<string | null>(null);
  const [manualConfirmNotice, setManualConfirmNotice] = useState<string | null>(null);

  // Duplicate Video Upload Detection state (Stage 8 Part B)
  const [duplicateCheck, setDuplicateCheck] = useState<DuplicateCheckResponse | null>(null);
  const [allowReupload, setAllowReupload] = useState(false);
  const [inspectingMatchId, setInspectingMatchId] = useState<string | null>(null);

  // Check for duplicate uploads across connected platforms
  useEffect(() => {
    if (!isOpen || !video) {
      setDuplicateCheck(null);
      setAllowReupload(false);
      return;
    }
    let cancelled = false;
    checkPublishDuplicates(video.id, projectId)
      .then((res) => {
        if (!cancelled) {
          setDuplicateCheck(res);
        }
      })
      .catch((err) => {
        console.warn('Failed to check duplicate uploads:', err);
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen, video?.id, projectId]);

  const handleDestinationSelectionChange = useCallback(
    (_ids: string[], accounts: SocialAccountResponse[]) => {
      setSelectedAccounts(accounts);
    },
    []
  );

  const selectedPlatforms = useMemo(
    () =>
      Array.from(
        new Set(selectedAccounts.map((a) => a.platform))
      ) as Array<'youtube' | 'instagram' | 'facebook'>,
    [selectedAccounts]
  );

  // When selected destinations change, if current selectedPlatform is not among them, default to the first selected platform
  const prevSelectedPlatformsRef = useRef<string[]>([]);
  useEffect(() => {
    const prev = prevSelectedPlatformsRef.current;
    const changed =
      prev.length !== selectedPlatforms.length ||
      prev.some((p, i) => p !== selectedPlatforms[i]);
    if (changed) {
      prevSelectedPlatformsRef.current = selectedPlatforms;
      if (selectedPlatforms.length > 0 && !selectedPlatforms.includes(selectedPlatform as any)) {
        setSelectedPlatform(selectedPlatforms[0]);
      }
    }
  }, [selectedPlatforms]);

  // Synchronize draft metadata directly into the authoritative publishing form
  const applyDraftToPublishingForm = useCallback(
    (metadata: Record<string, any>, platform: string) => {
      setFormData((prev) => {
        const current = prev[platform] || createDefaultFormState('')[platform as 'youtube' | 'instagram' | 'facebook'];
        const updated: PlatformFormState = { ...current };

        if (platform === 'youtube') {
          if (metadata.title !== undefined) updated.title = String(metadata.title || '');
          if (metadata.description !== undefined) updated.description = String(metadata.description || '');
          if (Array.isArray(metadata.tags)) updated.tags = metadata.tags.map(String);
          if (Array.isArray(metadata.hashtags)) updated.hashtags = metadata.hashtags.map(String);
          if (metadata.pinned_comment_suggestion !== undefined)
            updated.pinnedComment = String(metadata.pinned_comment_suggestion || '');
          if (metadata.category_id || metadata.recommended_category_id)
            updated.categoryId = String(metadata.category_id || metadata.recommended_category_id);
          if (metadata.default_language) updated.defaultLanguage = String(metadata.default_language);
          if (metadata.made_for_kids !== undefined)
            updated.audience = metadata.made_for_kids ? 'made_for_kids' : 'not_for_kids';
          if (metadata.contains_synthetic_media !== undefined)
            updated.containsSyntheticMedia = Boolean(metadata.contains_synthetic_media);
        } else if (platform === 'instagram') {
          if (metadata.caption !== undefined) updated.caption = String(metadata.caption || '');
          else if (metadata.title !== undefined) updated.caption = String(metadata.title || '');
          if (Array.isArray(metadata.hashtags)) updated.hashtags = metadata.hashtags.map(String);
          if (metadata.accessibility_description !== undefined)
            updated.accessibilityDescription = String(metadata.accessibility_description || '');
        } else if (platform === 'facebook') {
          if (metadata.description !== undefined) updated.description = String(metadata.description || '');
          else if (metadata.title !== undefined) updated.description = String(metadata.title || '');
          if (Array.isArray(metadata.hashtags)) updated.hashtags = metadata.hashtags.map(String);
        }

        return { ...prev, [platform]: updated };
      });

      setDraftAppliedStatus((prev) => ({ ...prev, [platform]: 'applied' }));
      setFormDirty((prev) => ({ ...prev, [platform]: false }));
    },
    []
  );

  const formDirtyRef = React.useRef(formDirty);
  useEffect(() => {
    formDirtyRef.current = formDirty;
  }, [formDirty]);

  // Handle drafts loaded or updated in the assistant
  const handleDraftsChange = useCallback(
    (draftsMap: Record<string, SocialMetadataDraftResponse>) => {
      Object.entries(draftsMap).forEach(([plat, draft]) => {
        // If the user hasn't made dirty edits on this platform form, populate it with the draft
        if (!formDirtyRef.current[plat] && draft.current) {
          applyDraftToPublishingForm(draft.current, plat);
        }
      });
    },
    [applyDraftToPublishingForm]
  );

  useEffect(() => {
    if (!isOpen || !video) return;

    const defaultTitle = video.title || 'ZEZEdit Video Short';
    setFormData(createDefaultFormState(defaultTitle));
    setFormDirty({});
    setDraftAppliedStatus({});
    setPublishResult(null);
    setPublishError(null);
    setMultiError(null);
    setConfirmedExternalSend(false);
    setAcknowledgedNeedsReview(false);
    setManualConfirmNotice(null);
    setCopiedKey(null);

    setLoadingPlatforms(true);
    const pPlats = fetchSocialPlatforms();
    if (pPlats && typeof pPlats.then === 'function') {
      pPlats
        .then((data) => {
          setPlatforms(data);
        })
        .catch((err) => {
          console.error('Failed to load social platforms:', err);
        })
        .finally(() => {
          setLoadingPlatforms(false);
        });
    } else {
      setLoadingPlatforms(false);
    }

    const pReqs = listExportPublishRequests(video.id);
    if (pReqs && typeof pReqs.then === 'function') {
      pReqs
        .then((reqs) => {
          if (reqs && reqs.length > 0) {
            setActivePublishRequest(reqs[0]);
          } else {
            setActivePublishRequest(null);
          }
        })
        .catch(() => {});
    }
  }, [isOpen, video]);

  useEffect(() => {
    if (!isOpen || !video || selectedAccounts.length === 0) {
      setReviewContract(null);
      return;
    }
    const plats = Array.from(new Set(selectedAccounts.map((a) => a.platform)));
    fetchSocialReviewContract(video.id, projectId, plats)
      .then((res) => setReviewContract(res))
      .catch(() => setReviewContract(null));
  }, [isOpen, video, projectId, selectedAccounts]);

  const currentPlatformForm = formData[selectedPlatform] || createDefaultFormState('')[selectedPlatform as any] || {
    title: '',
    description: '',
    caption: '',
    tags: [],
    hashtags: [],
    pinnedComment: '',
    privacyStatus: selectedPlatform === 'youtube' ? 'private' : 'public',
    audience: 'not_for_kids',
    categoryId: '22',
    defaultLanguage: 'en',
    containsSyntheticMedia: false,
    accessibilityDescription: '',
  };

  // Update manual fallback data when platform or text changes
  useEffect(() => {
    if (!isOpen || !video) return;
    const curTitle = currentPlatformForm.title || video.title || 'ZEZEdit Short';
    const curCaption =
      selectedPlatform === 'instagram'
        ? currentPlatformForm.caption
        : currentPlatformForm.description;
    const pFallback = fetchManualFallbackData({
      project_id: projectId,
      export_id: video.id,
      platform: selectedPlatform,
      custom_title: curTitle,
      custom_caption: curCaption,
    });
    if (pFallback && typeof pFallback.then === 'function') {
      pFallback
        .then((res) => setManualData(res))
        .catch((err) => console.error('Failed to fetch fallback data:', err));
    }
  }, [isOpen, video, projectId, selectedPlatform, currentPlatformForm.title, currentPlatformForm.description, currentPlatformForm.caption]);

  const activePlatform = platforms.find((p) => p.platform === selectedPlatform);

  const handleCopy = (text: string, key: string) => {
    void navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 2000);
  };

  const updatePlatformFormField = (field: keyof PlatformFormState, value: any) => {
    setFormData((prev) => ({
      ...prev,
      [selectedPlatform]: {
        ...(prev[selectedPlatform] || currentPlatformForm),
        [field]: value,
      },
    }));
    setFormDirty((prev) => ({ ...prev, [selectedPlatform]: true }));
    setDraftAppliedStatus((prev) => ({ ...prev, [selectedPlatform]: 'idle' }));
  };

  const handleAddSection3Tag = () => {
    const trimmed = newSection3TagInput.trim().replace(/^#/, '');
    if (!trimmed) return;
    const existing = currentPlatformForm.tags || [];
    if (existing.includes(trimmed)) {
      setNewSection3TagInput('');
      return;
    }
    updatePlatformFormField('tags', [...existing, trimmed]);
    setNewSection3TagInput('');
  };

  const handleRemoveSection3Tag = (index: number) => {
    const existing = currentPlatformForm.tags || [];
    updatePlatformFormField(
      'tags',
      existing.filter((_, i) => i !== index)
    );
  };

  const tagsBudgetUsed = useMemo(() => {
    const tags = currentPlatformForm.tags || [];
    if (tags.length === 0) return 0;
    return tags.map((t) => (t.includes(' ') ? `"${t}"` : t)).join(',').length;
  }, [currentPlatformForm.tags]);

  const descriptionUtf8Bytes = useMemo(() => {
    const desc = currentPlatformForm.description || '';
    if (typeof TextEncoder !== 'undefined') {
      return new TextEncoder().encode(desc).length;
    }
    return desc.length;
  }, [currentPlatformForm.description]);

  // Save the Section 3 form metadata directly to backend SQLite draft
  const handleSaveSection3Draft = async (platformToSave = selectedPlatform) => {
    if (!video) return;
    setSavingSection3Draft(true);
    try {
      const cur = formData[platformToSave] || currentPlatformForm;
      const metadataPayload: Record<string, any> = {};

      if (platformToSave === 'youtube') {
        metadataPayload.title = cur.title;
        metadataPayload.description = cur.description;
        metadataPayload.tags = cur.tags;
        metadataPayload.hashtags = cur.hashtags;
        metadataPayload.pinned_comment_suggestion = cur.pinnedComment;
        metadataPayload.category_id = cur.categoryId || '22';
        metadataPayload.default_language = cur.defaultLanguage || 'en';
        metadataPayload.made_for_kids = cur.audience === 'made_for_kids';
        metadataPayload.contains_synthetic_media = Boolean(cur.containsSyntheticMedia);
      } else if (platformToSave === 'instagram') {
        metadataPayload.caption = cur.caption || cur.description;
        metadataPayload.hashtags = cur.hashtags;
        metadataPayload.accessibility_description = cur.accessibilityDescription;
      } else {
        metadataPayload.description = cur.description;
        metadataPayload.hashtags = cur.hashtags;
      }

      await updateSocialMetadataDraft(video.id, platformToSave, {
        project_id: projectId,
        metadata: metadataPayload,
      });

      setFormDirty((prev) => ({ ...prev, [platformToSave]: false }));
      setDraftAppliedStatus((prev) => ({ ...prev, [platformToSave]: 'saved' }));

      // Refresh review contract
      const plats = selectedPlatforms.length > 0 ? selectedPlatforms : [platformToSave as any];
      const freshContract = await fetchSocialReviewContract(video.id, projectId, plats);
      setReviewContract(freshContract);
    } catch (err) {
      console.error('Failed to save Section 3 draft to database:', err);
    } finally {
      setSavingSection3Draft(false);
    }
  };

  const handleConfirmMultiPublish = async () => {
    if (!video || selectedAccounts.length === 0 || !confirmedExternalSend) return;
    setSubmittingMulti(true);
    setMultiError(null);
    try {
      // 1. Automatically save any unsaved Section 3 edits so the coordinator receives exact user data!
      for (const plat of selectedPlatforms) {
        if (formDirty[plat]) {
          await handleSaveSection3Draft(plat);
        }
      }

      // 2. Build per-account privacy settings from form state
      const privacySettings: Record<string, string> = {};
      selectedAccounts.forEach((acc) => {
        privacySettings[acc.id] =
          acc.platform === 'youtube' && publishMode === 'schedule'
            ? 'private'
            : formData[acc.platform]?.privacyStatus || (acc.platform === 'youtube' ? 'private' : 'public');
      });

      const idemKey =
        typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
          ? crypto.randomUUID()
          : `pub_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;

      const req = await submitMultiPublishRequest({
        project_id: projectId,
        export_id: video.id,
        selected_account_ids: selectedAccounts.map((a) => a.id),
        idempotency_key: idemKey,
        confirmed_by_user: true,
        privacy_settings: privacySettings,
        acknowledged_warnings: acknowledgedNeedsReview,
        allow_reupload: allowReupload,
        publish_at: scheduleIsoUtc || undefined,
      });
      setActivePublishRequest(req);
    } catch (err) {
      setMultiError(err instanceof Error ? err.message : 'Multi-destination publishing failed.');
    } finally {
      setSubmittingMulti(false);
    }
  };

  const handleConfirmManualUpload = async () => {
    if (!video) return;
    try {
      await confirmManualSocialUpload({
        project_id: projectId,
        export_id: video.id,
        platform: selectedPlatform as 'youtube' | 'instagram' | 'facebook',
      });
      setManualConfirmNotice(`Recorded manual upload for ${selectedPlatform}.`);
    } catch (err) {
      setPublishError(err instanceof Error ? err.message : 'Failed to record manual upload.');
    }
  };

  const handlePublish = async () => {
    if (!video) return;
    setIsPublishing(true);
    setPublishError(null);
    setPublishResult(null);
    try {
      if (formDirty[selectedPlatform]) {
        await handleSaveSection3Draft(selectedPlatform);
      }
      const cur = currentPlatformForm;
      const res = await publishVideoToSocial({
        project_id: projectId,
        export_id: video.id,
        platform: selectedPlatform,
        title: cur.title,
        caption: selectedPlatform === 'instagram' ? cur.caption : cur.description,
        tags: cur.tags,
        privacy_status: cur.privacyStatus,
        is_test_mode: isTestMode,
        allow_reupload: allowReupload,
      });
      if (res.status === 'failed') {
        setPublishError(res.error_message || 'Publishing failed on the social platform.');
      } else {
        setPublishResult(res);
      }
    } catch (err) {
      setPublishError(err instanceof Error ? err.message : 'Social publishing failed.');
    } finally {
      setIsPublishing(false);
    }
  };

  const renderPlatformIcon = (plat: string) => {
    switch (plat) {
      case 'youtube':
        return <Youtube className="w-4 h-4 text-red-400" />;
      case 'instagram':
        return <Instagram className="w-4 h-4 text-pink-400" />;
      case 'facebook':
        return <Facebook className="w-4 h-4 text-blue-400" />;
      default:
        return <Globe className="w-4 h-4 text-text-muted" />;
    }
  };

  const hasInvalidYoutubeTitleChars =
    selectedPlatform === 'youtube' &&
    (currentPlatformForm.title.includes('<') || currentPlatformForm.title.includes('>'));

  if (!isOpen || !video) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-xs overflow-y-auto">
      <div className="w-full max-w-4xl my-8 rounded-2xl border border-border bg-canvas shadow-2xl flex flex-col max-h-[92vh] overflow-hidden">
        {/* Modal Header */}
        <div className="p-4 border-b border-border flex items-center justify-between bg-surface/80">
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-lg bg-surface-hover text-text-secondary border border-border/80">
              <Share2 className="w-4 h-4 stroke-[1.5]" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-zinc-100 flex items-center gap-2 flex-wrap">
                Social Media Publishing Studio
                <Badge variant="default" className="text-[11px] font-mono tabular-nums">
                  {video.target_aspect_ratio} • {video.target_width}x{video.target_height}
                </Badge>
                <Badge variant="default" className="text-[11px] font-mono tabular-nums">
                  {video.duration_seconds.toFixed(1)}s • {(video.file_size_bytes / (1024 * 1024)).toFixed(1)} MB
                </Badge>
              </h2>
              <p className="text-xs text-text-muted">
                Review metadata, confirm privacy, and publish exports to connected accounts
              </p>
            </div>
          </div>
          <button
            type="button"
            aria-label="Close publishing studio"
            onClick={onClose}
            className="p-2 rounded-lg text-text-muted hover:text-zinc-100 hover:bg-surface-hover transition-colors"
          >
            <X className="w-4 h-4 stroke-[1.5]" />
          </button>
        </div>

        {/* Modal Body: 4 Sequential Sections */}
        <div className="flex-1 overflow-y-auto p-6 space-y-6">
          {/* SECTION 1: Select Publishing Destinations */}
          <div className="p-4 rounded-xl bg-surface/60 border border-border space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
              <div className="flex items-center gap-2">
                <span className="flex items-center justify-center w-5 h-5 rounded-full bg-surface-hover border border-border text-text-secondary text-[11px] font-semibold tabular-nums">
                  1
                </span>
                <h3 className="text-xs font-semibold text-zinc-100">Select Publishing Destinations</h3>
              </div>
              <Badge variant={selectedAccounts.length > 0 ? 'success' : 'default'} className="text-[11px] tabular-nums">
                {selectedAccounts.length > 0
                  ? `Selected destinations: ${selectedAccounts.length} account${selectedAccounts.length === 1 ? '' : 's'}`
                  : '0 destinations selected (select below)'}
              </Badge>
            </div>

            <DestinationSelector
              onSelectionChange={handleDestinationSelectionChange}
            />
          </div>

          {/* SECTION 2: AI Content Assistant */}
          <div className="p-4 rounded-xl bg-surface/60 border border-border space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
              <div className="flex items-center gap-2">
                <span className="flex items-center justify-center w-5 h-5 rounded-full bg-surface-hover border border-border text-text-secondary text-[11px] font-semibold tabular-nums">
                  2
                </span>
                <div>
                  <h3 className="text-xs font-semibold text-zinc-100 flex items-center gap-1.5">
                    <Sparkles className="w-4 h-4 stroke-[1.5] text-text-muted" />
                    AI Content Assistant — Generate your publishing details
                  </h3>
                  <p className="text-[11px] text-text-muted">
                    Analyze video evidence and generate title hooks, descriptions, tags, and pinned comments
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setShowMetadataAssistant((v) => !v)}
                  className="text-xs text-text-secondary hover:text-zinc-100 hover:underline px-2 py-1 rounded-lg hover:bg-surface-hover transition-colors"
                >
                  {showMetadataAssistant ? 'Hide Assistant' : 'Open Metadata Assistant'}
                </button>
              </div>
            </div>

            {showMetadataAssistant && (
              <SocialMetadataAssistant
                projectId={projectId}
                exportId={video.id}
                selectedPlatforms={selectedPlatforms}
                activePlatform={selectedPlatform as any}
                onActivePlatformChange={(p) => setSelectedPlatform(p)}
                onApplyToPublishingForm={applyDraftToPublishingForm}
                onDraftsChange={handleDraftsChange}
              />
            )}
          </div>

          {/* SECTION 3: Actual Publishing Metadata (Authoritative Form) */}
          <div className="p-4 rounded-xl bg-surface border border-border space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2.5">
              <div className="flex items-center gap-2">
                <span className="flex items-center justify-center w-5 h-5 rounded-full bg-indigo-600 text-white text-[11px] font-bold">
                  3
                </span>
                <div>
                  <h3 className="text-xs font-bold text-text-primary flex items-center gap-2">
                    Actual Publishing Metadata
                    <span className="text-[10px] text-text-muted font-normal">
                      (Authoritative Payload)
                    </span>
                  </h3>
                  <p className="text-[11px] text-text-muted">
                    This form holds the final metadata that will actually be published to the selected social platforms.
                  </p>
                </div>
              </div>

              {/* Status and Save draft action */}
              <div className="flex items-center gap-2">
                {draftAppliedStatus[selectedPlatform] === 'applied' && !formDirty[selectedPlatform] && (
                  <Badge variant="success" className="text-[10px]">
                    ✓ Draft Applied
                  </Badge>
                )}
                {formDirty[selectedPlatform] && (
                  <Badge variant="warning" className="text-[10px]">
                    Unsaved Edits
                  </Badge>
                )}
                <Button
                  variant="outline"
                  size="sm"
                  disabled={savingSection3Draft}
                  onClick={() => void handleSaveSection3Draft(selectedPlatform)}
                  className="text-xs"
                  leftIcon={
                    savingSection3Draft ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <Save className="w-3.5 h-3.5" />
                    )
                  }
                >
                  {savingSection3Draft ? 'Saving...' : `Save ${selectedPlatform} Draft`}
                </Button>
              </div>
            </div>

            {/* Platform Selector Tabs for Section 3 */}
            <div className="grid grid-cols-3 gap-2.5">
              {(['youtube', 'instagram', 'facebook'] as const).map((plat) => {
                const isSelected = selectedPlatform === plat;
                const platInfo = platforms.find((p) => p.platform === plat);
                return (
                  <button
                    key={plat}
                    type="button"
                    onClick={() => {
                      setSelectedPlatform(plat);
                      setPublishResult(null);
                      setPublishError(null);
                    }}
                    className={`p-2.5 rounded-xl border text-left transition flex items-center justify-between ${
                      isSelected
                        ? 'border-indigo-500 bg-indigo-950/40 shadow-xs'
                        : 'border-border bg-canvas/60 hover:border-border'
                    }`}
                  >
                    <div className="flex items-center gap-2">
                      {renderPlatformIcon(plat)}
                      <div>
                        <div className="text-xs font-bold text-text-primary">
                          {plat === 'youtube'
                            ? 'YouTube Shorts'
                            : plat === 'instagram'
                            ? 'Instagram Reels'
                            : 'Facebook Reels'}
                        </div>
                        <div className="text-[10px] text-text-muted">
                          {platInfo?.is_connected ? (
                            <span className="text-emerald-400 font-medium">Connected</span>
                          ) : (
                            <span>Manual / API</span>
                          )}
                        </div>
                      </div>
                    </div>
                    {isSelected && <div className="w-2 h-2 rounded-full bg-indigo-400" />}
                  </button>
                );
              })}
            </div>

            {/* Platform Form Fields */}
            {selectedPlatform === 'youtube' && (
              <div className="space-y-3.5">
                {/* YouTube Title */}
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <label className="text-xs font-semibold text-text-secondary">
                      YouTube Shorts Title
                    </label>
                    <span
                      className={`text-[11px] font-mono ${
                        currentPlatformForm.title.length > 100
                          ? 'text-red-400 font-bold'
                          : currentPlatformForm.title.length > 70
                          ? 'text-amber-400'
                          : 'text-text-muted'
                      }`}
                    >
                      {currentPlatformForm.title.length} / 100 chars
                    </span>
                  </div>
                  <input
                    type="text"
                    value={currentPlatformForm.title}
                    onChange={(e) => updatePlatformFormField('title', e.target.value)}
                    placeholder="Enter punchy Shorts title..."
                    className={`w-full px-3 py-2 text-xs rounded-lg bg-canvas border ${
                      hasInvalidYoutubeTitleChars || currentPlatformForm.title.length > 100
                        ? 'border-red-500 focus:border-red-500'
                        : 'border-border focus:border-indigo-500'
                    } text-white placeholder-text-muted focus:outline-none`}
                  />
                  {hasInvalidYoutubeTitleChars && (
                    <p className="mt-1 text-[11px] text-red-400 flex items-center gap-1">
                      <AlertCircle className="w-3 h-3 shrink-0" />
                      YouTube titles cannot contain &apos;&lt;&apos; or &apos;&gt;&apos; characters.
                    </p>
                  )}
                  {currentPlatformForm.title.length > 70 && currentPlatformForm.title.length <= 100 && (
                    <p className="mt-1 text-[10px] text-amber-400">
                      Title exceeds 70 characters and may truncate in mobile Shorts feeds.
                    </p>
                  )}
                </div>

                {/* YouTube Description */}
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <label className="text-xs font-semibold text-text-secondary">
                      Description
                    </label>
                    <span
                      className={`text-[11px] font-mono ${
                        descriptionUtf8Bytes > 5000 ? 'text-red-400 font-bold' : 'text-text-muted'
                      }`}
                    >
                      {descriptionUtf8Bytes} / 5,000 UTF-8 bytes ({currentPlatformForm.description.length} chars)
                    </span>
                  </div>
                  <textarea
                    rows={4}
                    value={currentPlatformForm.description}
                    onChange={(e) => updatePlatformFormField('description', e.target.value)}
                    placeholder="Write detailed description with context..."
                    className="w-full px-3 py-2 text-xs rounded-lg bg-canvas border border-border text-text-primary placeholder-text-muted focus:outline-none focus:border-indigo-500"
                  />
                </div>

                {/* YouTube Tags (Chips UI with 500-char budget) */}
                <div className="p-3.5 rounded-xl bg-canvas border border-border space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5">
                      <Tag className="w-3.5 h-3.5 text-indigo-400" />
                      <span className="text-xs font-bold text-text-primary">YouTube Video Tags</span>
                      <span className="text-[10px] text-text-muted">(Distinct from Hashtags)</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <span
                        className={`text-[11px] font-mono ${
                          tagsBudgetUsed > 500
                            ? 'text-red-400 font-bold'
                            : tagsBudgetUsed > 450
                            ? 'text-amber-400'
                            : 'text-text-muted'
                        }`}
                      >
                        {(currentPlatformForm.tags || []).length} tags · {tagsBudgetUsed} / 500 chars ({Math.max(0, 500 - tagsBudgetUsed)} remaining)
                      </span>
                      <button
                        type="button"
                        onClick={() => handleCopy((currentPlatformForm.tags || []).join(', '), 'sec3_yt_tags')}
                        className="px-2 py-0.5 text-[10px] rounded bg-surface-hover text-text-secondary hover:text-text-primary border border-border transition"
                      >
                        {copiedKey === 'sec3_yt_tags' ? 'Copied Tags!' : 'Copy Tags'}
                      </button>
                    </div>
                  </div>
                  <p className="text-[10px] text-text-muted italic">
                    &quot;Tags can be useful if the content of your video is commonly misspelled. Otherwise, tags play a minimal role in your video&apos;s discovery.&quot; — YouTube Help
                  </p>
                  {/* Chips Container */}
                  <div className="flex flex-wrap gap-1.5 min-h-[32px] p-2 rounded-lg bg-surface border border-border">
                    {(currentPlatformForm.tags || []).length === 0 ? (
                      <span className="text-[11px] text-text-muted">No tags added. Enter keywords below.</span>
                    ) : (
                      (currentPlatformForm.tags || []).map((t, idx) => (
                        <span
                          key={idx}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] bg-indigo-950/60 border border-indigo-700/50 text-indigo-200"
                        >
                          <span>{t}</span>
                          <button
                            type="button"
                            onClick={() => handleRemoveSection3Tag(idx)}
                            className="text-indigo-400 hover:text-red-300 ml-0.5 font-bold"
                          >
                            ×
                          </button>
                        </span>
                      ))
                    )}
                  </div>
                  {/* Add Tag Input */}
                  <div className="flex items-center gap-2">
                    <input
                      type="text"
                      value={newSection3TagInput}
                      onChange={(e) => setNewSection3TagInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          handleAddSection3Tag();
                        }
                      }}
                      placeholder="Add YouTube tag keyword and press Enter..."
                      className="flex-1 px-2.5 py-1.5 text-xs rounded-lg bg-surface border border-border text-text-primary placeholder-text-muted focus:outline-none focus:border-indigo-500"
                    />
                    <Button
                      variant="outline"
                      size="sm"
                      type="button"
                      onClick={handleAddSection3Tag}
                      className="text-xs"
                    >
                      Add Tag
                    </Button>
                  </div>
                </div>

                {/* Pinned Comment Suggestion */}
                <div className="p-3.5 rounded-xl bg-canvas border border-border space-y-2">
                  <div className="flex items-center justify-between">
                    <label className="text-xs font-semibold text-text-secondary flex items-center gap-1.5">
                      <Sparkles className="w-3.5 h-3.5 text-indigo-400" />
                      Pinned Comment Suggestion
                    </label>
                    <button
                      type="button"
                      onClick={() => handleCopy(currentPlatformForm.pinnedComment, 'pinned_comment')}
                      className="px-2 py-0.5 text-[10px] rounded bg-surface-hover text-text-secondary hover:text-text-primary border border-border transition"
                    >
                      {copiedKey === 'pinned_comment' ? 'Copied Comment!' : 'Copy Comment'}
                    </button>
                  </div>
                  <textarea
                    rows={2}
                    value={currentPlatformForm.pinnedComment}
                    onChange={(e) => updatePlatformFormField('pinnedComment', e.target.value)}
                    placeholder="Suggest a conversation-starter comment to pin..."
                    className="w-full px-3 py-2 text-xs rounded-lg bg-surface border border-border text-text-primary placeholder-text-muted focus:outline-none focus:border-indigo-500"
                  />
                  <p className="text-[10px] text-text-muted italic">
                    Note: YouTube&apos;s official video upload API does not automatically pin comments. You can copy this comment and pin it via YouTube Studio after publishing.
                  </p>
                </div>

                {/* Category, Language & Synthetic Content Declarations */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                  <div>
                    <label htmlFor="ytCategorySelect" className="text-xs font-semibold text-text-secondary block mb-1">
                      YouTube Category
                    </label>
                    <select
                      id="ytCategorySelect"
                      value={currentPlatformForm.categoryId || '22'}
                      onChange={(e) => updatePlatformFormField('categoryId', e.target.value)}
                      className="w-full px-2.5 py-1.5 text-xs rounded-lg bg-canvas border border-border text-text-primary focus:outline-none focus:border-indigo-500"
                    >
                      {YOUTUBE_CATEGORIES.map((cat) => (
                        <option key={cat.id} value={cat.id}>
                          {cat.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label htmlFor="ytLanguageSelect" className="text-xs font-semibold text-text-secondary block mb-1">
                      Video Language
                    </label>
                    <select
                      id="ytLanguageSelect"
                      value={currentPlatformForm.defaultLanguage || 'en'}
                      onChange={(e) => updatePlatformFormField('defaultLanguage', e.target.value)}
                      className="w-full px-2.5 py-1.5 text-xs rounded-lg bg-canvas border border-border text-text-primary focus:outline-none focus:border-indigo-500"
                    >
                      {YOUTUBE_LANGUAGES.map((lang) => (
                        <option key={lang.code} value={lang.code}>
                          {lang.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <label className="flex items-center gap-2 text-xs text-text-secondary cursor-pointer pt-1">
                  <input
                    type="checkbox"
                    checked={Boolean(currentPlatformForm.containsSyntheticMedia)}
                    onChange={(e) => updatePlatformFormField('containsSyntheticMedia', e.target.checked)}
                    className="rounded text-indigo-600 bg-canvas border-border"
                  />
                  <span>Contains altered or synthetic content (YouTube disclosure)</span>
                </label>

                {/* Privacy & Audience Options */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                  <div>
                    <label className="text-xs font-semibold text-text-secondary block mb-1">
                      Privacy Status
                    </label>
                    <div className="flex items-center gap-3 text-xs">
                      {(['public', 'unlisted', 'private'] as const).map((st) => (
                        <label key={st} className="flex items-center gap-1.5 cursor-pointer text-text-secondary capitalize">
                          <input
                            type="radio"
                            name="ytPrivacyStatus"
                            value={st}
                            checked={currentPlatformForm.privacyStatus === st}
                            onChange={(e) => updatePlatformFormField('privacyStatus', e.target.value)}
                            className="text-indigo-600 bg-canvas border-border"
                          />
                          {st}
                        </label>
                      ))}
                    </div>
                  </div>

                  <div>
                    <label className="text-xs font-semibold text-text-secondary block mb-1">
                      Audience
                    </label>
                    <div className="flex items-center gap-3 text-xs">
                      <label className="flex items-center gap-1.5 cursor-pointer text-text-secondary">
                        <input
                          type="radio"
                          name="ytAudience"
                          value="not_for_kids"
                          checked={currentPlatformForm.audience === 'not_for_kids'}
                          onChange={(e) => updatePlatformFormField('audience', e.target.value)}
                          className="text-indigo-600 bg-canvas border-border"
                        />
                        Not made for kids
                      </label>
                      <label className="flex items-center gap-1.5 cursor-pointer text-text-secondary">
                        <input
                          type="radio"
                          name="ytAudience"
                          value="made_for_kids"
                          checked={currentPlatformForm.audience === 'made_for_kids'}
                          onChange={(e) => updatePlatformFormField('audience', e.target.value)}
                          className="text-indigo-600 bg-canvas border-border"
                        />
                        Made for kids
                      </label>
                    </div>
                  </div>
                </div>
                {/* Native YouTube Schedule (Phase 2) */}
                <div className="p-3 rounded-lg bg-canvas/80 border border-border space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-text-secondary">
                      Publication Timing (Timezone: {localTimeZone})
                    </span>
                    <div className="flex items-center gap-3 text-xs">
                      <label className="flex items-center gap-1.5 cursor-pointer text-text-secondary">
                        <input
                          type="radio"
                          name="ytPublishMode"
                          value="now"
                          checked={publishMode === 'now'}
                          onChange={() => setPublishMode('now')}
                          className="text-indigo-600 bg-canvas border-border"
                        />
                        Publish now
                      </label>
                      <label className="flex items-center gap-1.5 cursor-pointer text-text-secondary">
                        <input
                          type="radio"
                          name="ytPublishMode"
                          value="schedule"
                          checked={publishMode === 'schedule'}
                          onChange={() => {
                            setPublishMode('schedule');
                            updatePlatformFormField('privacyStatus', 'private');
                          }}
                          className="text-indigo-600 bg-canvas border-border"
                        />
                        Schedule for later
                      </label>
                    </div>
                  </div>
                  {publishMode === 'schedule' && (
                    <div className="space-y-1.5 pt-1">
                      <input
                        type="datetime-local"
                        aria-label="Scheduled YouTube publish date and time"
                        value={scheduleLocalDateTime}
                        onChange={(e) => setScheduleLocalDateTime(e.target.value)}
                        className="w-full sm:w-auto px-2.5 py-1.5 text-xs rounded-lg bg-surface border border-border text-text-primary focus:outline-none focus:border-indigo-500"
                      />
                      <p className="text-[11px] text-text-muted">
                        YouTube native scheduling (`status.publishAt`) uploads the video as <strong>private</strong> and publishes it at the selected UTC time
                        {scheduleIsoUtc ? ` (${scheduleIsoUtc})` : ''}.
                      </p>
                      {scheduleValidationError && (
                        <p className="text-[11px] text-red-400">{scheduleValidationError}</p>
                      )}
                    </div>
                  )}
                </div>
              </div>
            )}

            {selectedPlatform === 'instagram' && (
              <div className="space-y-3.5">
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <label className="text-xs font-semibold text-text-secondary">
                      Instagram Reels Caption
                    </label>
                    <span
                      className={`text-[11px] font-mono ${
                        currentPlatformForm.caption.length > 2200 ? 'text-red-400 font-bold' : 'text-text-muted'
                      }`}
                    >
                      {currentPlatformForm.caption.length} / 2,200 chars
                    </span>
                  </div>
                  <textarea
                    rows={4}
                    value={currentPlatformForm.caption}
                    onChange={(e) => updatePlatformFormField('caption', e.target.value)}
                    placeholder="Write engaging caption for Reels..."
                    className="w-full px-3 py-2 text-xs rounded-lg bg-canvas border border-border text-text-primary placeholder-text-muted focus:outline-none focus:border-indigo-500"
                  />
                </div>

                <div>
                  <label className="text-xs font-semibold text-text-secondary block mb-1">
                    Accessibility Alt Description (optional)
                  </label>
                  <textarea
                    rows={2}
                    value={currentPlatformForm.accessibilityDescription}
                    onChange={(e) => updatePlatformFormField('accessibilityDescription', e.target.value)}
                    placeholder="Visual description for screen readers..."
                    className="w-full px-3 py-2 text-xs rounded-lg bg-canvas border border-border text-text-primary placeholder-text-muted focus:outline-none focus:border-indigo-500"
                  />
                </div>

                <div className="p-2.5 rounded-lg bg-canvas border border-border text-[11px] text-text-muted flex items-center gap-1.5">
                  <Info className="w-3.5 h-3.5 text-indigo-400 shrink-0" />
                  <span>Note: YouTube tags are not sent to Instagram. Instagram relies on caption keywords and hashtags.</span>
                </div>
              </div>
            )}

            {selectedPlatform === 'facebook' && (
              <div className="space-y-3.5">
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <label className="text-xs font-semibold text-text-secondary">
                      Facebook Reels Description
                    </label>
                    <span
                      className={`text-[11px] font-mono ${
                        currentPlatformForm.description.length > 63206 ? 'text-red-400 font-bold' : 'text-text-muted'
                      }`}
                    >
                      {currentPlatformForm.description.length} / 63,206 chars
                    </span>
                  </div>
                  <textarea
                    rows={4}
                    value={currentPlatformForm.description}
                    onChange={(e) => updatePlatformFormField('description', e.target.value)}
                    placeholder="Write detailed post description for Facebook..."
                    className="w-full px-3 py-2 text-xs rounded-lg bg-canvas border border-border text-text-primary placeholder-text-muted focus:outline-none focus:border-indigo-500"
                  />
                </div>

                <div className="p-2.5 rounded-lg bg-canvas border border-border text-[11px] text-text-muted flex items-center gap-1.5">
                  <Info className="w-3.5 h-3.5 text-indigo-400 shrink-0" />
                  <span>Note: YouTube tags are not sent to Facebook. Direct chunked streaming to rupload.facebook.com is used.</span>
                </div>
              </div>
            )}
          </div>

          {/* DUPLICATE VIDEO UPLOAD DETECTION (Stage 8 Part B) */}
          {duplicateCheck && duplicateCheck.has_duplicates && (
            <div
              data-testid="duplicate-upload-warning-card"
              className="p-4 rounded-xl bg-amber-950/40 border border-amber-600/40 space-y-3"
            >
              <div className="flex flex-wrap items-start justify-between gap-2 border-b border-amber-800/30 pb-2.5">
                <div className="flex items-center gap-2">
                  <div className="flex items-center justify-center w-7 h-7 rounded-lg bg-amber-500/20 text-amber-400">
                    <AlertTriangle className="w-4 h-4" />
                  </div>
                  <div>
                    <h3 className="text-xs font-bold text-text-primary flex items-center gap-1.5">
                      {duplicateCheck.exact_matches.length > 0
                        ? 'Previous Upload Found'
                        : 'Possible Previous Upload Found'}
                    </h3>
                    <p className="text-[11px] text-amber-200/80">
                      This video or similar content has previous publication history across connected platforms. A previous upload never automatically prevents you from uploading again.
                    </p>
                  </div>
                </div>

                <Badge
                  variant={duplicateCheck.exact_matches.length > 0 ? 'warning' : 'info'}
                  className="text-[10px] font-semibold"
                >
                  {duplicateCheck.exact_matches.length > 0 ? 'Exact File Match' : 'Similar Content'}
                </Badge>
              </div>

              {/* List of matched previous publications */}
              <div className="space-y-2 max-h-56 overflow-y-auto pr-1">
                {duplicateCheck.matches.map((match, idx) => (
                  <div
                    key={`${match.publication_id || idx}-${match.platform}`}
                    data-testid="duplicate-match-item"
                    className="p-3 rounded-lg bg-canvas/80 border border-border flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs"
                  >
                    <div className="flex items-start sm:items-center gap-2.5">
                      {renderPlatformIcon(match.platform)}
                      <div>
                        <div className="font-semibold text-text-primary flex items-center gap-1.5 flex-wrap">
                          <span>{match.title || video?.title || 'Untitled Short'}</span>
                          <span className="text-[10px] text-text-muted font-normal">
                            ({match.match_reason})
                          </span>
                        </div>
                        <div className="text-[11px] text-text-muted flex flex-wrap items-center gap-x-2 gap-y-0.5 mt-0.5">
                          <span className="capitalize text-text-secondary font-medium">
                            {match.platform}
                          </span>
                          {match.account_name && (
                            <>
                              <span>•</span>
                              <span>Account: {match.account_name}</span>
                            </>
                          )}
                          {match.published_at && (
                            <>
                              <span>•</span>
                              <span>
                                {new Date(match.published_at).toLocaleDateString(undefined, {
                                  year: 'numeric',
                                  month: 'short',
                                  day: 'numeric',
                                })}
                              </span>
                            </>
                          )}
                          {match.remote_id && (
                            <>
                              <span>•</span>
                              <span className="font-mono text-[10px]">ID: {match.remote_id}</span>
                            </>
                          )}
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-2 shrink-0 self-end sm:self-center">
                      <Badge
                        variant={
                          match.status === 'published'
                            ? 'success'
                            : match.status === 'failed'
                            ? 'danger'
                            : 'warning'
                        }
                        className="text-[10px]"
                      >
                        {match.status}
                      </Badge>

                      {match.publication_id && (
                        <button
                          type="button"
                          onClick={() => setInspectingMatchId(match.publication_id)}
                          className="inline-flex items-center gap-1 text-xs text-text-secondary hover:text-zinc-100 hover:bg-surface-hover px-2.5 py-1 rounded-lg bg-surface border border-border transition-colors"
                        >
                          Inspect Lifecycle
                        </button>
                      )}

                      {(match.post_url || (match.platform === 'youtube' && match.remote_id)) && (
                        <a
                          href={match.post_url || `https://youtube.com/shorts/${match.remote_id}`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-xs text-text-secondary hover:text-text-primary hover:bg-surface-hover px-2.5 py-1 rounded-lg bg-surface border border-border transition-colors"
                        >
                          <ExternalLink className="w-3.5 h-3.5 stroke-[1.5]" />
                          <span>View Previous Upload</span>
                        </a>
                      )}
                    </div>
                  </div>
                ))}
              </div>

              {/* Action Choices: View Previous, Continue Uploading Again, Cancel */}
              <div className="pt-3 border-t border-amber-500/20 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  {!allowReupload ? (
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      onClick={() => {
                        setAllowReupload(true);
                      }}
                      className="text-xs !bg-amber-500 hover:!bg-amber-400 !text-zinc-950 font-semibold !border-amber-400/60"
                      leftIcon={<Check className="w-4 h-4 stroke-[1.5]" />}
                    >
                      Continue Uploading Again
                    </Button>
                  ) : (
                    <div className="flex items-center gap-2">
                      <span className="inline-flex items-center gap-1.5 text-xs text-emerald-300 font-medium bg-emerald-950/60 border border-emerald-700/40 px-2.5 py-1 rounded-lg">
                        <CheckCircle2 className="w-4 h-4 stroke-[1.5]" />
                        Re-upload Approved
                      </span>
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setAllowReupload(false);
                        }}
                        className="text-xs text-text-muted hover:text-zinc-100"
                      >
                        Reset Choice
                      </Button>
                    </div>
                  )}

                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={onClose}
                    className="text-xs"
                  >
                    Cancel
                  </Button>
                </div>

                <div className="text-[11px] text-text-muted">
                  {allowReupload
                    ? 'A fresh upload job will be created upon confirmation'
                    : 'Re-uploading requires your explicit approval above'}
                </div>
              </div>
            </div>
          )}

          {/* SECTION 4: Review and Confirmation */}
          <div className="p-4 rounded-xl bg-surface border border-indigo-500/30 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2.5">
              <div className="flex items-center gap-2">
                <span className="flex items-center justify-center w-5 h-5 rounded-full bg-indigo-600 text-white text-[11px] font-bold">
                  4
                </span>
                <div>
                  <h3 className="text-xs font-bold text-text-primary flex items-center gap-1.5">
                    <CheckCircle2 className="w-3.5 h-3.5 text-indigo-400" />
                    Final Publishing Confirmation ({selectedAccounts.length} destination{selectedAccounts.length === 1 ? '' : 's'})
                  </h3>
                  <p className="text-[11px] text-text-muted">
                    Verify destination accounts, metadata summary, and safety reviews before publishing.
                  </p>
                </div>
              </div>

              {reviewContract && (
                <Badge
                  variant={
                    reviewContract.any_blocked
                      ? 'danger'
                      : reviewContract.any_needs_review || reviewContract.any_stale
                      ? 'warning'
                      : 'success'
                  }
                  className="text-[10px] font-mono"
                >
                  Safety Review: {reviewContract.overall_status}
                  {reviewContract.any_stale ? ' (stale)' : ''}
                </Badge>
              )}
            </div>

            {/* Selected Accounts Summary */}
            {selectedAccounts.length > 0 ? (
              <div className="space-y-2">
                <div className="text-[11px] font-semibold text-text-secondary">
                  Target Destination Accounts:
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  {selectedAccounts.map((acc) => (
                    <div
                      key={acc.id}
                      className="p-2.5 rounded-lg bg-canvas border border-border flex items-center justify-between text-xs"
                    >
                      <div className="flex items-center gap-2">
                        {renderPlatformIcon(acc.platform)}
                        <div>
                          <div className="font-semibold text-text-primary">
                            {acc.user_label || acc.account_name}
                          </div>
                          <div className="text-[10px] text-text-muted capitalize">
                            {acc.platform} • Privacy: {formData[acc.platform]?.privacyStatus || (acc.platform === 'youtube' ? 'private' : 'public')}
                          </div>
                        </div>
                      </div>
                      <Badge variant="success" className="text-[9px]">
                        Ready
                      </Badge>
                    </div>
                  ))}
                </div>
              </div>
            ) : (
              <div className="p-3 rounded-lg bg-amber-950/40 border border-amber-800/40 text-amber-200 text-xs flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0 text-amber-400" />
                <span>No destination accounts selected. Select at least one account in Section 1 above to enable publishing.</span>
              </div>
            )}

            {/* Metadata Summary Card */}
            <div className="p-3 rounded-lg bg-canvas border border-border space-y-1.5 text-xs">
              <div className="font-semibold text-text-secondary">
                Authoritative Metadata Summary ({selectedPlatform}):
              </div>
              <div className="text-[11px] text-text-secondary">
                <strong className="text-text-muted">Post Title/Hook:</strong>{' '}
                {currentPlatformForm.title || currentPlatformForm.caption || '(No title)'}
              </div>
              {selectedPlatform === 'youtube' && (
                <div className="text-[11px] text-text-secondary">
                  <strong className="text-text-muted">YouTube Tags:</strong>{' '}
                  {(currentPlatformForm.tags || []).length} keywords ({tagsBudgetUsed}/500 chars budget)
                </div>
              )}
              <div className="text-[11px] text-text-secondary">
                <strong className="text-text-muted">Description Length:</strong>{' '}
                {(selectedPlatform === 'instagram' ? currentPlatformForm.caption : currentPlatformForm.description).length} characters
              </div>
            </div>

            {/* Safety Review Warnings & Blocking Notices */}
            {reviewContract?.any_blocked && (
              <div className="p-2.5 rounded-lg bg-red-950/60 border border-red-800/50 text-red-200 text-[11px]">
                Publishing is blocked by a safety or policy rule. Please resolve the blocking issue before publishing.
              </div>
            )}

            {reviewContract?.any_stale && (
              <div className="p-2.5 rounded-lg bg-amber-950/50 border border-amber-800/50 text-amber-200 text-[11px]">
                Metadata or clip evidence changed since the last safety review. Click &quot;Save Draft&quot; in Section 3 to re-evaluate review.
              </div>
            )}

            {reviewContract?.any_needs_review && !reviewContract.any_blocked && (
              <label className="flex items-start gap-2 text-[11px] text-amber-200 cursor-pointer">
                <input
                  type="checkbox"
                  checked={acknowledgedNeedsReview}
                  onChange={(e) => setAcknowledgedNeedsReview(e.target.checked)}
                  className="mt-0.5 rounded border-border bg-surface"
                />
                <span>
                  I have reviewed the flagged human-review items (acknowledgement does not guarantee platform approval or copyright clearance).
                </span>
              </label>
            )}

            {/* Mandatory User Confirmation Checkbox */}
            <label className="flex items-start gap-2 text-[11px] text-text-secondary cursor-pointer">
              <input
                type="checkbox"
                checked={confirmedExternalSend}
                onChange={(e) => setConfirmedExternalSend(e.target.checked)}
                className="mt-0.5 rounded border-border bg-surface"
              />
              <span>
                I confirm sending this video and platform metadata to the selected external social platforms.
              </span>
            </label>

            {multiError && (
              <div className="p-2.5 rounded-lg bg-red-950/60 border border-red-800/50 text-red-200 text-xs flex items-center gap-2">
                <AlertCircle className="w-4 h-4 shrink-0 text-red-400" />
                <span>{multiError}</span>
              </div>
            )}

            {duplicateCheck?.has_duplicates && !allowReupload && (
              <div
                data-testid="duplicate-block-notice"
                className="p-2.5 rounded-lg bg-amber-950/60 border border-amber-800/50 text-amber-200 text-xs flex items-center gap-2"
              >
                <AlertTriangle className="w-4 h-4 shrink-0 text-amber-400" />
                <span>
                  Previous upload detected. Click <strong>&quot;Continue Uploading Again&quot;</strong> in the warning card above to authorize re-uploading.
                </span>
              </div>
            )}

            {/* Primary Action: Confirm & Publish */}
            <Button
              variant="primary"
              size="sm"
              disabled={
                submittingMulti ||
                selectedAccounts.length === 0 ||
                !confirmedExternalSend ||
                Boolean(reviewContract?.any_blocked) ||
                Boolean(reviewContract?.any_stale) ||
                Boolean(scheduleValidationError) ||
                (Boolean(duplicateCheck?.has_duplicates) && !allowReupload)
              }
              onClick={() => void handleConfirmMultiPublish()}
              className="w-full text-xs"
              leftIcon={
                submittingMulti ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Send className="w-3.5 h-3.5" />
                )
              }
            >
              {submittingMulti
                ? 'Creating Publishing Jobs...'
                : `Confirm & Publish to ${selectedAccounts.length} Selected Account${selectedAccounts.length === 1 ? '' : 's'}`}
            </Button>
          </div>

          {/* Publishing Results & Alerts */}
          {publishError && (
            <div className="p-3 rounded-xl bg-red-950/60 border border-red-800/50 text-red-200 text-xs flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 text-red-400" />
              <span>{publishError}</span>
            </div>
          )}

          {publishResult && (
            <div className="p-4 rounded-xl bg-emerald-950/60 border border-emerald-800/50 text-emerald-200 text-xs space-y-2">
              <div className="flex items-center gap-2 font-semibold text-emerald-300">
                <CheckCircle2 className="w-4 h-4 stroke-[1.5]" />
                <span>Published to {activePlatform?.name || selectedPlatform}</span>
              </div>
              {publishResult.post_url && (
                <div className="flex items-center gap-2">
                  <span className="text-text-muted">Post URL:</span>
                  <a
                    href={publishResult.post_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-text-secondary hover:underline flex items-center gap-1"
                  >
                    {publishResult.post_url}
                    <ExternalLink className="w-3.5 h-3.5 stroke-[1.5]" />
                  </a>
                </div>
              )}
            </div>
          )}

          {/* Stage 6: Multi-Destination Publishing Dashboard (if submitted or recovered) */}
          {activePublishRequest && (
            <PublishingDashboard
              request={activePublishRequest}
              onRequestUpdated={setActivePublishRequest}
              onOpenManualFallback={(plat) => setSelectedPlatform(plat)}
            />
          )}

          {/* Alternative: Direct Single-Platform Publish & Test Simulation */}
          <div className="p-4 rounded-xl bg-surface/60 border border-border space-y-3">
            <div className="flex items-center justify-between gap-4">
              <div>
                <h4 className="text-xs font-semibold text-zinc-100">
                  Alternative: Direct Single-Platform Publish &amp; Test Simulation
                </h4>
                <p className="text-[11px] text-text-muted">
                  {activePlatform?.is_connected
                    ? `Publish directly to ${activePlatform.name} (${activePlatform.connected_account_name || 'Connected'}) without batch queues`
                    : 'Account not connected. Enable Test/Simulation Mode to verify publishing flow'}
                </p>
              </div>

              <label className="text-xs text-text-secondary flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={isTestMode}
                  onChange={(e) => setIsTestMode(e.target.checked)}
                  className="rounded bg-canvas border-border text-indigo-500"
                />
                <span>Test Mode (Simulated)</span>
              </label>
            </div>

            <Button
              variant="primary"
              size="sm"
              disabled={
                isPublishing ||
                (!activePlatform?.is_connected && !isTestMode) ||
                (Boolean(duplicateCheck?.has_duplicates) && !allowReupload)
              }
              onClick={handlePublish}
              className="w-full text-xs"
              leftIcon={isPublishing ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4 stroke-[1.5]" />}
            >
              {isPublishing
                ? `Publishing to ${activePlatform?.name}...`
                : activePlatform?.is_connected
                ? `Publish Now to ${activePlatform.name}`
                : isTestMode
                ? `Simulate Publish to ${activePlatform?.name || selectedPlatform}`
                : 'Connect Account or Enable Test Mode to Publish'}
            </Button>
          </div>

          {/* Prominent Manual Fallback Workflow */}
          <div className="p-4 rounded-xl bg-surface/60 border border-border space-y-3">
            <div className="flex items-center justify-between border-b border-border pb-3">
              <div className="flex items-center gap-2">
                <Globe className="w-4 h-4 stroke-[1.5] text-text-muted" />
                <span className="text-xs font-semibold text-zinc-100">
                  Manual Upload / Share Fallback (Universal)
                </span>
              </div>
              <Badge variant="default" className="text-[11px]">
                Always Supported
              </Badge>
            </div>

            <p className="text-[11px] text-text-muted">
              When direct API keys are unavailable or if you prefer to use platform-native audio and interactive stickers:
            </p>

            {/* Quick Action Buttons */}
            <div className="grid grid-cols-1 sm:grid-cols-4 gap-2">
              {/* Download MP4 */}
              <a
                href={getExportDownloadUrl(projectId, video.id)}
                download={video.output_filename}
                className="flex items-center justify-center gap-1.5 px-3 py-2 text-xs font-semibold rounded-lg bg-zinc-100 hover:bg-white text-zinc-950 transition-colors text-center"
              >
                <Download className="w-4 h-4 stroke-[1.5]" />
                <span>1. Download MP4</span>
              </a>

              {/* Copy Title */}
              <button
                type="button"
                onClick={() => handleCopy(manualData?.title || currentPlatformForm.title, 'title')}
                className="flex items-center justify-center gap-1.5 px-3 py-2 text-xs rounded-lg bg-surface-hover hover:bg-surface-hover text-text-secondary border border-border transition-colors"
              >
                {copiedKey === 'title' ? <Check className="w-4 h-4 stroke-[1.5] text-emerald-400" /> : <Copy className="w-4 h-4 stroke-[1.5]" />}
                <span>{copiedKey === 'title' ? 'Title copied' : 'Copy Title'}</span>
              </button>

              {/* Copy Caption */}
              <button
                type="button"
                onClick={() => handleCopy(manualData?.caption || currentPlatformForm.description || currentPlatformForm.caption, 'caption')}
                className="flex items-center justify-center gap-1.5 px-3 py-2 text-xs rounded-lg bg-surface-hover hover:bg-surface-hover text-text-secondary border border-border transition-colors"
              >
                {copiedKey === 'caption' ? <Check className="w-4 h-4 stroke-[1.5] text-emerald-400" /> : <Copy className="w-4 h-4 stroke-[1.5]" />}
                <span>{copiedKey === 'caption' ? 'Caption copied' : 'Copy Caption'}</span>
              </button>

              {/* Copy Hashtags */}
              <button
                type="button"
                onClick={() => handleCopy(manualData?.hashtags_text || (currentPlatformForm.hashtags || []).join(' ') || '#Shorts #viral', 'tags')}
                className="flex items-center justify-center gap-1.5 px-3 py-2 text-xs rounded-lg bg-surface-hover hover:bg-surface-hover text-text-secondary border border-border transition-colors"
              >
                {copiedKey === 'tags' ? <Check className="w-4 h-4 stroke-[1.5] text-emerald-400" /> : <Copy className="w-4 h-4 stroke-[1.5]" />}
                <span>{copiedKey === 'tags' ? 'Tags copied' : 'Copy Hashtags'}</span>
              </button>
            </div>

            {/* Launch Official Upload Portal + Explicit Manual Confirmation */}
            {activePlatform && (
              <div className="pt-2 flex flex-col sm:flex-row items-center justify-between gap-2 border-t border-border">
                <span className="text-[11px] text-text-muted">
                  Ready to post? Launch the official studio in your browser:
                </span>
                <div className="flex flex-wrap items-center gap-2">
                  <a
                    href={activePlatform.manual_upload_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="px-3 py-1.5 text-xs font-semibold rounded-lg bg-surface-hover hover:bg-surface-hover text-indigo-400 hover:text-indigo-300 border border-border transition flex items-center gap-1.5"
                  >
                    <span>Open {activePlatform.name} Studio</span>
                    <ExternalLink className="w-3.5 h-3.5" />
                  </a>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => void handleConfirmManualUpload()}
                    className="text-xs"
                  >
                    Confirm Manual Upload Completed
                  </Button>
                </div>
              </div>
            )}
            {manualConfirmNotice && (
              <div className="p-2 rounded bg-emerald-950/50 border border-emerald-800/50 text-emerald-200 text-[11px]">
                {manualConfirmNotice}
              </div>
            )}

            {/* Step-by-Step Instructions */}
            {manualData?.upload_guidance && (
              <div className="pt-2 text-[11px] text-text-muted space-y-1">
                <div className="font-semibold text-text-secondary">Quick Upload Checklist:</div>
                {manualData.upload_guidance.map((step, idx) => (
                  <div key={idx} className="flex items-start gap-1.5">
                    <span className="text-indigo-400">•</span>
                    <span>{step}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Modal Footer */}
        <div className="p-4 border-t border-border bg-canvas/60 flex items-center justify-end">
          <Button variant="secondary" size="sm" onClick={onClose} className="text-xs">
            Close
          </Button>
        </div>
      </div>

      <PublicationDetailModal
        isOpen={Boolean(inspectingMatchId)}
        publicationId={inspectingMatchId}
        onClose={() => setInspectingMatchId(null)}
      />
    </div>
  );
};
