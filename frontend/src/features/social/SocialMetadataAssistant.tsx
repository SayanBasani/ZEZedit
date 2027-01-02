import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { confirmDialog } from '../../components/system/FeedbackDialog';
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Copy,
  Facebook,
  Instagram,
  Link2,
  Loader2,
  Lock,
  RefreshCw,
  RotateCcw,
  Save,
  ShieldAlert,
  Sparkles,
  Unlock,
  Youtube,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import {
  acknowledgeSocialMetadataReview,
  fetchSocialMetadataDrafts,
  generateSocialMetadata,
  regenerateSocialMetadata,
  restoreSocialMetadataRecommended,
  reviewSocialMetadata,
  selectSocialMetadataVariant,
  updateSocialMetadataDraft,
} from '../../services/apiClient';
import { MetadataReviewStatus, RiskReviewIssue, SocialMetadataDraftResponse } from '../../types/social';

interface SocialMetadataAssistantProps {
  projectId: string;
  exportId: string;
  selectedPlatforms: Array<'youtube' | 'instagram' | 'facebook'>;
  onApplyToPublishingForm?: (metadata: Record<string, any>, platform: string) => void;
  onDraftsChange?: (draftsByPlatform: Record<string, SocialMetadataDraftResponse>) => void;
  activePlatform?: 'youtube' | 'instagram' | 'facebook';
  onActivePlatformChange?: (platform: 'youtube' | 'instagram' | 'facebook') => void;
}

const ALL_PLATFORMS: Array<'youtube' | 'instagram' | 'facebook'> = [
  'youtube',
  'instagram',
  'facebook',
];

export const SocialMetadataAssistant: React.FC<SocialMetadataAssistantProps> = ({
  projectId,
  exportId,
  selectedPlatforms,
  onApplyToPublishingForm,
  onDraftsChange,
  activePlatform: activePlatformProp,
  onActivePlatformChange,
}) => {
  const activePlatforms =
    selectedPlatforms.length > 0 ? selectedPlatforms : ALL_PLATFORMS;

  const [internalActiveTab, setInternalActiveTab] = useState<'youtube' | 'instagram' | 'facebook'>(
    activePlatforms[0] || 'youtube'
  );
  const activeTab = activePlatformProp || internalActiveTab;
  const setActiveTab = (plat: 'youtube' | 'instagram' | 'facebook') => {
    setInternalActiveTab(plat);
    onActivePlatformChange?.(plat);
  };
  const [draftsByPlatform, setDraftsByPlatform] = useState<
    Record<string, SocialMetadataDraftResponse>
  >({});
  const [localEdits, setLocalEdits] = useState<Record<string, Record<string, any>>>({});
  const [appliedPlatforms, setAppliedPlatforms] = useState<Record<string, boolean>>({});
  const [newTagInput, setNewTagInput] = useState('');
  const [topic, setTopic] = useState('');
  const [tone, setTone] = useState('');
  const [audience, setAudience] = useState('');
  const [metadataLanguage, setMetadataLanguage] = useState('');
  const [parentVideoTitle, setParentVideoTitle] = useState('');
  const [lockedFieldsByPlatform, setLockedFieldsByPlatform] = useState<Record<string, string[]>>({});

  const [loading, setLoading] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const [runAiReview, setRunAiReview] = useState(false);
  const [expandedIssues, setExpandedIssues] = useState<Record<string, boolean>>({});
  const [dismissedSuggestions, setDismissedSuggestions] = useState<Record<string, boolean>>({});
  const [regenField, setRegenField] = useState<string | null>(null);
  const [copiedField, setCopiedField] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (!activePlatformProp && !activePlatforms.includes(activeTab)) {
      setActiveTab(activePlatforms[0]);
    }
  }, [activePlatforms, activeTab, activePlatformProp]);

  const onDraftsChangeRef = React.useRef(onDraftsChange);
  useEffect(() => {
    onDraftsChangeRef.current = onDraftsChange;
  }, [onDraftsChange]);

  const loadDrafts = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await fetchSocialMetadataDrafts(exportId);
      const map: Record<string, SocialMetadataDraftResponse> = {};
      const edits: Record<string, Record<string, any>> = {};
      const locks: Record<string, string[]> = {};
      list.forEach((d) => {
        map[d.platform] = d;
        edits[d.platform] = { ...d.current };
        if (d.locked_fields) locks[d.platform] = d.locked_fields;
      });
      setDraftsByPlatform(map);
      setLocalEdits(edits);
      setLockedFieldsByPlatform((prev) => ({ ...prev, ...locks }));
      onDraftsChangeRef.current?.(map);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load saved metadata drafts.');
    } finally {
      setLoading(false);
    }
  }, [exportId]);

  useEffect(() => {
    void loadDrafts();
  }, [loadDrafts]);

  const showNotice = (msg: string) => {
    setNotice(msg);
    setTimeout(() => setNotice(null), 3500);
  };

  const applyDraft = (draft: SocialMetadataDraftResponse) => {
    setDraftsByPlatform((prev) => {
      const updated = { ...prev, [draft.platform]: draft };
      onDraftsChangeRef.current?.(updated);
      return updated;
    });
    setLocalEdits((prev) => ({ ...prev, [draft.platform]: { ...draft.current } }));
    if (draft.locked_fields) {
      setLockedFieldsByPlatform((prev) => ({ ...prev, [draft.platform]: draft.locked_fields || [] }));
    }
  };

  const handleApplyToForm = (platform: string) => {
    const payload = localEdits[platform] || draftsByPlatform[platform]?.current || {};
    onApplyToPublishingForm?.(payload, platform);
    setAppliedPlatforms((prev) => ({ ...prev, [platform]: true }));
    showNotice(`Applied ${platform} metadata draft to Publishing Form.`);
  };

  const handleGenerateAll = async () => {
    setGenerating(true);
    setError(null);
    try {
      const generated = await generateSocialMetadata({
        project_id: projectId,
        export_id: exportId,
        platforms: activePlatforms,
        topic: topic.trim() || undefined,
        tone: tone.trim() || undefined,
        audience: audience.trim() || undefined,
        metadata_language: metadataLanguage || undefined,
        parent_video_title: parentVideoTitle.trim() || undefined,
        locked_fields: lockedFieldsByPlatform[activeTab] || [],
        force_overwrite: false,
      });
      generated.forEach(applyDraft);
      showNotice('Platform-specific metadata generated from clip evidence.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Metadata generation failed.');
    } finally {
      setGenerating(false);
    }
  };

  const handleSaveDraft = async (platform: string) => {
    setSaving(true);
    setError(null);
    try {
      const locks = lockedFieldsByPlatform[platform] || [];
      const updated = await updateSocialMetadataDraft(exportId, platform, {
        project_id: projectId,
        metadata: localEdits[platform] || {},
        ...(locks.length > 0 ? { locked_fields: locks } : {}),
      });
      applyDraft(updated);
      showNotice(`Saved ${platform} metadata draft.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save draft.');
    } finally {
      setSaving(false);
    }
  };

  const handleSelectVariant = async (
    platform: string,
    variantId: 'recommended' | 'alt_1' | 'alt_2' | 'alt_3' | string
  ) => {
    setError(null);
    try {
      const updated = await selectSocialMetadataVariant(exportId, platform, {
        project_id: projectId,
        variant_id: variantId as any,
      });
      applyDraft(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to switch variant.');
    }
  };

  const handleRegeneratePlatform = async (platform: string, forceOverwrite = false) => {
    setGenerating(true);
    setError(null);
    try {
      const updated = await regenerateSocialMetadata(exportId, platform, {
        project_id: projectId,
        topic: topic.trim() || undefined,
        tone: tone.trim() || undefined,
        audience: audience.trim() || undefined,
        metadata_language: metadataLanguage || undefined,
        parent_video_title: parentVideoTitle.trim() || undefined,
        locked_fields: lockedFieldsByPlatform[platform] || [],
        force_overwrite: forceOverwrite,
      });
      applyDraft(updated);
      showNotice(`Regenerated ${platform} metadata.`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Regeneration failed.';
      if (msg.includes('manual user edits') && !forceOverwrite) {
        const confirmed = await confirmDialog({
          title: 'Overwrite Manual Edits',
          message: 'This platform has manual edits. Replace them with a newly generated draft?',
          confirmLabel: 'Replace',
          destructive: true,
        });
        if (confirmed) {
          await handleRegeneratePlatform(platform, true);
          return;
        }
      } else {
        setError(msg);
      }
    } finally {
      setGenerating(false);
    }
  };

  const handleRegenerateField = async (platform: string, fieldName: string) => {
    setRegenField(fieldName);
    setError(null);
    try {
      const locks = lockedFieldsByPlatform[platform] || [];
      const updated = await regenerateSocialMetadata(exportId, platform, {
        project_id: projectId,
        field_name: fieldName,
        topic: topic.trim() || undefined,
        tone: tone.trim() || undefined,
        audience: audience.trim() || undefined,
        ...(metadataLanguage ? { metadata_language: metadataLanguage } : {}),
        ...(parentVideoTitle.trim() ? { parent_video_title: parentVideoTitle.trim() } : {}),
        ...(locks.length > 0 ? { locked_fields: locks } : {}),
      });
      applyDraft(updated);
      showNotice(`Regenerated ${fieldName} for ${platform}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to regenerate ${fieldName}.`);
    } finally {
      setRegenField(null);
    }
  };

  const handleRestoreRecommended = async (platform: string) => {
    setError(null);
    try {
      const restored = await restoreSocialMetadataRecommended(exportId, platform, projectId);
      applyDraft(restored);
      showNotice(`Restored recommended draft for ${platform}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to restore recommended version.');
    }
  };

  const handleCopy = (val: string, fieldKey: string) => {
    void navigator.clipboard.writeText(val);
    setCopiedField(fieldKey);
    setTimeout(() => setCopiedField(null), 1800);
  };

  const updateLocalField = (platform: string, field: string, value: any) => {
    setLocalEdits((prev) => ({
      ...prev,
      [platform]: {
        ...(prev[platform] || {}),
        [field]: value,
      },
    }));
  };

  const currentDraft = draftsByPlatform[activeTab];
  const currentFields = localEdits[activeTab] || currentDraft?.current || {};

  const currentTags = useMemo(() => {
    const raw = (localEdits[activeTab]?.tags ?? currentFields.tags) || [];
    return Array.isArray(raw) ? raw.map(String) : [];
  }, [localEdits, activeTab, currentFields]);

  const toggleFieldLock = (platform: string, fieldName: string) => {
    setLockedFieldsByPlatform((prev) => {
      const curr = prev[platform] || [];
      const next = curr.includes(fieldName)
        ? curr.filter((f) => f !== fieldName)
        : [...curr, fieldName];
      return { ...prev, [platform]: next };
    });
  };

  const tagsBudgetUsed = useMemo(() => {
    return currentTags.map((t) => (t.includes(' ') ? `"${t}"` : t)).join(',').length;
  }, [currentTags]);

  const handleAddTag = () => {
    const trimmed = newTagInput.trim().replace(/^#/, '');
    if (!trimmed) return;
    if (currentTags.includes(trimmed)) {
      setNewTagInput('');
      return;
    }
    const updated = [...currentTags, trimmed];
    updateLocalField(activeTab, 'tags', updated);
    setNewTagInput('');
  };

  const handleRemoveTag = (idx: number) => {
    const updated = currentTags.filter((_, i) => i !== idx);
    updateLocalField(activeTab, 'tags', updated);
  };

  const isActiveDraftDirty = useMemo(() => {
    if (!currentDraft) return false;
    return JSON.stringify(localEdits[activeTab] || {}) !== JSON.stringify(currentDraft.current || {});
  }, [activeTab, currentDraft, localEdits]);

  const overallSummary = useMemo(() => {
    let warnings = 0;
    let needsReview = 0;
    let blocked = 0;
    let overall: MetadataReviewStatus = 'passed';
    activePlatforms.forEach((plat) => {
      const d = draftsByPlatform[plat];
      if (!d) return;
      const v = d.validation;
      warnings += v.warning_count ?? v.warnings.length + v.risk_issues.filter((i) => i.severity === 'warning').length;
      needsReview += v.needs_review_count ?? v.risk_issues.filter((i) => i.severity === 'needs_review').length;
      blocked += v.blocked_count ?? (v.errors.length || (v.status === 'blocked' ? 1 : 0));
      if (v.status === 'blocked') overall = 'blocked';
      else if (v.status === 'needs_review' && overall !== 'blocked') overall = 'needs_review';
      else if (v.status === 'warning' && overall === 'passed') overall = 'warning';
    });
    return { overall, warnings, needsReview, blocked };
  }, [activePlatforms, draftsByPlatform]);

  const handleRerunReview = async (platform: string) => {
    setReviewing(true);
    setError(null);
    try {
      // Save unsaved edits first if dirty so review evaluates the user's current text
      if (isActiveDraftDirty) {
        const saved = await updateSocialMetadataDraft(exportId, platform, {
          project_id: projectId,
          metadata: localEdits[platform] || {},
        });
        applyDraft(saved);
      }
      const reviewed = await reviewSocialMetadata(exportId, platform, {
        project_id: projectId,
        run_ai_review: runAiReview,
        force_refresh: true,
      });
      applyDraft(reviewed);
      showNotice(`Re-ran content safety & policy review for ${platform}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to run risk review.');
    } finally {
      setReviewing(false);
    }
  };

  const handleToggleAcknowledge = async (platform: string, acknowledged: boolean) => {
    setError(null);
    try {
      const updated = await acknowledgeSocialMetadataReview(exportId, platform, {
        project_id: projectId,
        acknowledged,
      });
      applyDraft(updated);
      showNotice(
        acknowledged
          ? `Recorded human-review acknowledgement for ${platform}.`
          : `Cleared acknowledgement for ${platform}.`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update acknowledgement.');
    }
  };

  const handleAcceptSuggestion = (platform: string, issue: RiskReviewIssue, key: string) => {
    if (!issue.suggested_replacement) return;
    const field = issue.affected_field && issue.affected_field !== 'general' && issue.affected_field !== 'evidence'
      ? issue.affected_field
      : platform === 'instagram'
      ? 'caption'
      : 'description';
    if (field === 'hashtags') {
      const tags = issue.suggested_replacement.split(/[\s,]+/).map((s) => s.trim()).filter(Boolean);
      updateLocalField(platform, 'hashtags', tags);
    } else {
      updateLocalField(platform, field, issue.suggested_replacement);
    }
    setDismissedSuggestions((prev) => ({ ...prev, [key]: true }));
    showNotice(`Applied suggested edit to ${field}. Save draft to re-verify.`);
  };

  const handleDismissSuggestion = (key: string) => {
    setDismissedSuggestions((prev) => ({ ...prev, [key]: true }));
  };

  const toggleIssueExpanded = (key: string) => {
    setExpandedIssues((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const renderStatusLabel = (status?: MetadataReviewStatus) => {
    if (status === 'passed') return 'No issues detected in the checks performed';
    if (status === 'blocked') return 'Blocked (Deterministic rule)';
    if (status === 'needs_review') return 'Needs Human Review';
    return 'Advisory Warning';
  };

  const renderPlatformIcon = (plat: string) => {
    if (plat === 'youtube') return <Youtube className="w-3.5 h-3.5 text-red-400" />;
    if (plat === 'instagram') return <Instagram className="w-3.5 h-3.5 text-pink-400" />;
    return <Facebook className="w-3.5 h-3.5 text-blue-400" />;
  };

  const reviewBadgeVariant = (status?: string) => {
    if (status === 'passed') return 'success';
    if (status === 'blocked') return 'danger';
    return 'warning';
  };

  return (
    <div className="space-y-4">
      {/* Header + Optional Context + Generate */}
      <div className="p-3.5 rounded-xl bg-canvas border border-border space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-xs font-bold text-text-primary flex items-center gap-1.5">
              <Sparkles className="w-3.5 h-3.5 text-indigo-400" />
              AI Social Metadata Assistant
            </h3>
            <p className="text-[11px] text-text-muted">
              Generates platform-specific titles, captions, and hashtags strictly from this clip&apos;s cached transcript &amp; visual evidence.
            </p>
          </div>
          <Button
            variant="primary"
            size="sm"
            disabled={generating || loading}
            onClick={() => void handleGenerateAll()}
            className="text-xs"
            leftIcon={
              generating ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Sparkles className="w-3.5 h-3.5" />
              )
            }
          >
            {generating ? 'Generating...' : 'Generate AI Metadata'}
          </Button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
          <input
            type="text"
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            placeholder="Optional topic focus..."
            className="px-2.5 py-1.5 text-xs rounded-lg bg-surface border border-border text-text-primary placeholder-text-muted"
          />
          <input
            type="text"
            value={tone}
            onChange={(e) => setTone(e.target.value)}
            placeholder="Optional tone (e.g. informative)"
            className="px-2.5 py-1.5 text-xs rounded-lg bg-surface border border-border text-text-primary placeholder-text-muted"
          />
          <input
            type="text"
            value={audience}
            onChange={(e) => setAudience(e.target.value)}
            placeholder="Optional target audience"
            className="px-2.5 py-1.5 text-xs rounded-lg bg-surface border border-border text-text-primary placeholder-text-muted"
          />
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          <select
            aria-label="Metadata language"
            value={metadataLanguage}
            onChange={(e) => setMetadataLanguage(e.target.value)}
            className="px-2.5 py-1.5 text-xs rounded-lg bg-surface border border-border text-text-primary"
          >
            <option value="">Language: Auto (from clip transcript)</option>
            <option value="en">Language: English (en)</option>
            <option value="bn">Language: Bengali / বাংলা (bn)</option>
            <option value="hi">Language: Hindi / हिन्दी (hi)</option>
          </select>
          <input
            type="text"
            value={parentVideoTitle}
            onChange={(e) => setParentVideoTitle(e.target.value)}
            placeholder="Optional original/parent video title (user-confirmed)"
            className="px-2.5 py-1.5 text-xs rounded-lg bg-surface border border-border text-text-primary placeholder-text-muted"
          />
        </div>
      </div>

      {notice && (
        <div className="p-2.5 rounded-lg bg-emerald-950/60 border border-emerald-800/50 text-emerald-200 text-xs flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {error && (
        <div className="p-2.5 rounded-lg bg-red-950/60 border border-red-800/50 text-red-200 text-xs flex items-center gap-2">
          <AlertCircle className="w-4 h-4 text-red-400 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Platform Tabs */}
      <div className="flex flex-wrap items-center gap-2 border-b border-border pb-2">
        {activePlatforms.map((plat) => {
          const draft = draftsByPlatform[plat];
          const isSelected = activeTab === plat;
          return (
            <button
              key={plat}
              type="button"
              onClick={() => setActiveTab(plat)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-2 border transition ${
                isSelected
                  ? 'border-indigo-500 bg-indigo-950/40 text-white'
                  : 'border-border bg-surface text-text-muted hover:text-text-primary'
              }`}
            >
              {renderPlatformIcon(plat)}
              <span className="capitalize">{plat}</span>
              {draft && (
                <Badge
                  variant={reviewBadgeVariant(draft.validation.status)}
                  className="text-[9px] font-mono"
                >
                  {draft.is_user_edited ? 'Edited' : draft.validation.status}
                </Badge>
              )}
            </button>
          );
        })}
      </div>

      {/* Active Platform Editor */}
      {!currentDraft ? (
        <div className="p-6 rounded-xl bg-canvas border border-border text-center text-xs text-text-muted">
          Click <strong>Generate AI Metadata</strong> above to create a clip-grounded draft for{' '}
          <span className="capitalize font-semibold text-text-primary">{activeTab}</span>.
        </div>
      ) : (
        <div className="space-y-4">
          {/* Source Facts vs AI Suggestions Header */}
          <div className="p-3 rounded-xl bg-canvas border border-border text-[11px] space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Badge variant={currentDraft.is_user_edited ? 'info' : 'purple'} className="text-[10px]">
                  {currentDraft.is_user_edited ? 'User-Edited Draft' : 'AI-Generated Draft'}
                </Badge>
                <Badge variant={reviewBadgeVariant(currentDraft.validation.status)} className="text-[10px] font-mono">
                  Review: {currentDraft.validation.status}
                </Badge>
                <Badge variant="default" className="text-[10px] font-mono border-border text-text-secondary">
                  Mode: {currentDraft.generation_mode === 'ai_model' ? `Ollama (${currentDraft.model_name || 'AI'})` : 'Grounded Fallback'}
                </Badge>
              </div>
              <div className="flex items-center gap-1.5">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => void handleRestoreRecommended(activeTab)}
                  className="text-[11px]"
                  leftIcon={<RotateCcw className="w-3 h-3" />}
                >
                  Restore Recommended
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={generating}
                  onClick={() => void handleRegeneratePlatform(activeTab)}
                  className="text-[11px]"
                  leftIcon={<RefreshCw className="w-3 h-3" />}
                >
                  Regenerate {activeTab}
                </Button>
              </div>
            </div>

            <div className="text-text-secondary font-medium">
              <strong className="text-indigo-300">Evidence Grounding:</strong>{' '}
              {currentDraft.grounding_summary || currentDraft.evidence.evidence_summary || (
                `${currentDraft.evidence.clip_start_time.toFixed(1)}s–${currentDraft.evidence.clip_end_time.toFixed(1)}s • ${currentDraft.evidence.transcript_segments.length} transcript segment(s) • ${currentDraft.evidence.scene_descriptions.length} scene observation(s)`
              )}
            </div>
            {currentDraft.evidence.missing_evidence.length > 0 && (
              <div className="text-amber-300">
                <strong>Missing Evidence Notice:</strong> {currentDraft.evidence.missing_evidence.join('; ')}
              </div>
            )}

            {/* Parent Relationship & Quality Indicators (YT-06.2) */}
            {activeTab === 'youtube' && (
              <div className="pt-2 border-t border-border/80 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 text-[11px] text-text-secondary">
                    <Link2 className="w-3.5 h-3.5 text-text-muted" />
                    <span>Parent Video:</span>
                    <Badge
                      variant={
                        currentDraft.evidence.parent_relationship_status === 'verified' ||
                        currentDraft.evidence.parent_relationship_status === 'user_confirmed'
                          ? 'success'
                          : 'default'
                      }
                      className="text-[10px]"
                    >
                      {currentDraft.evidence.parent_relationship_status || 'unavailable'}
                    </Badge>
                    {currentDraft.evidence.parent_video_title && (
                      <span className="text-text-secondary font-medium truncate max-w-[260px]">
                        {currentDraft.evidence.parent_video_title}
                      </span>
                    )}
                  </div>
                  {currentDraft.generation_latency_ms != null && (
                    <span className="text-[10px] font-mono text-text-muted tabular-nums">
                      {currentDraft.generation_latency_ms.toFixed(1)} ms
                    </span>
                  )}
                </div>

                {currentDraft.quality_indicators && (
                  <div className="flex flex-wrap items-center gap-2 text-[10px] text-text-secondary tabular-nums">
                    <span className="px-2 py-0.5 rounded bg-surface border border-border">
                      Quality: <strong>{currentDraft.quality_indicators.overall_score}/100</strong>
                    </span>
                    <span className="px-2 py-0.5 rounded bg-surface border border-border">
                      Grounding: {currentDraft.quality_indicators.content_grounding}%
                    </span>
                    <span className="px-2 py-0.5 rounded bg-surface border border-border">
                      Tag Relevance: {currentDraft.quality_indicators.tag_relevance}%
                    </span>
                    <span className="px-2 py-0.5 rounded bg-surface border border-border">
                      Language: {currentDraft.quality_indicators.language_consistency}%
                    </span>
                  </div>
                )}

                <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                  <span className="text-text-muted">Lock fields:</span>
                  {(['title', 'description', 'tags', 'hashtags'] as const).map((lf) => {
                    const isLocked = (lockedFieldsByPlatform[activeTab] || []).includes(lf);
                    return (
                      <button
                        key={lf}
                        type="button"
                        onClick={() => toggleFieldLock(activeTab, lf)}
                        className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border transition ${
                          isLocked
                            ? 'bg-amber-950/50 border-amber-600/50 text-amber-200'
                            : 'bg-surface border-border text-text-muted hover:text-text-secondary'
                        }`}
                      >
                        {isLocked ? <Lock className="w-2.5 h-2.5" /> : <Unlock className="w-2.5 h-2.5" />}
                        <span className="capitalize">{lf}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          {/* Variant Selector & Alternative Title Angles */}
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="text-text-muted text-[11px]">Active Style Variant:</span>
              <button
                type="button"
                onClick={() => void handleSelectVariant(activeTab, 'recommended')}
                className={`px-2.5 py-1 rounded-md text-[11px] border transition ${
                  currentDraft.active_variant_id === 'recommended'
                    ? 'border-indigo-500 bg-indigo-950/40 text-text-primary font-semibold'
                    : 'border-border bg-surface text-text-muted hover:text-text-primary'
                }`}
              >
                Recommended (Clear &amp; Informative)
              </button>
              {currentDraft.alternatives.map((alt) => (
                <button
                  key={alt.variant_id}
                  type="button"
                  onClick={() =>
                    void handleSelectVariant(activeTab, alt.variant_id as any)
                  }
                  className={`px-2.5 py-1 rounded-md text-[11px] border transition ${
                    currentDraft.active_variant_id === alt.variant_id
                      ? 'border-indigo-500 bg-indigo-950/40 text-text-primary font-semibold'
                      : 'border-border bg-surface text-text-muted hover:text-text-primary'
                  }`}
                >
                  {alt.style_label}
                </button>
              ))}
            </div>

            {/* Alternative Title Hook Angles */}
            {currentDraft.alternatives && currentDraft.alternatives.length > 0 && (
              <div className="p-3.5 rounded-xl bg-surface border border-border space-y-2.5">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-1.5">
                    <Sparkles className="w-3.5 h-3.5 text-indigo-400" />
                    <span className="text-xs font-bold text-text-primary">Alternative Title Angles (Hooks)</span>
                  </div>
                  <span className="text-[10px] text-text-muted">Click to select an angle</span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                  {currentDraft.alternatives.map((alt) => {
                    const altTitle = String(alt.metadata.title || alt.metadata.caption || '');
                    const isSelected = (currentFields.title || currentFields.caption) === altTitle;
                    return (
                      <div
                        key={alt.variant_id}
                        className={`p-2.5 rounded-lg border text-left transition flex flex-col justify-between ${
                          isSelected
                            ? 'border-indigo-500 bg-indigo-950/40 shadow-xs'
                            : 'border-border bg-canvas/80 hover:border-border'
                        }`}
                      >
                        <div className="space-y-1">
                          <div className="flex items-center justify-between">
                            <Badge variant="purple" className="text-[9px]">
                              {alt.style_label}
                            </Badge>
                            <span className={`text-[10px] font-mono ${altTitle.length > 70 ? 'text-amber-400' : 'text-text-muted'}`}>
                              {altTitle.length}/100
                            </span>
                          </div>
                          <p className="text-xs text-text-secondary font-medium line-clamp-2">
                            "{altTitle}"
                          </p>
                        </div>
                        <button
                          type="button"
                          onClick={() => {
                            if (activeTab === 'youtube') {
                              updateLocalField('youtube', 'title', altTitle);
                            } else if (activeTab === 'instagram') {
                              updateLocalField('instagram', 'caption', altTitle);
                            } else {
                              updateLocalField('facebook', 'description', altTitle);
                            }
                            void handleSelectVariant(activeTab, alt.variant_id as any);
                          }}
                          className={`mt-2 w-full py-1 text-[11px] font-medium rounded border transition text-center ${
                            isSelected
                              ? 'bg-indigo-600/30 text-indigo-300 border-indigo-500/40'
                              : 'bg-surface-hover text-text-secondary hover:text-text-primary border-border hover:bg-surface-hover'
                          }`}
                        >
                          {isSelected ? '✓ Selected' : 'Select This Angle'}
                        </button>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          {/* Platform-Specific Editable Fields */}
          <div className="space-y-3">
            {activeTab === 'youtube' && (
              <>
                <FieldEditor
                  label="YouTube Shorts Title"
                  value={String(currentFields.title || '')}
                  maxChars={100}
                  advisoryFold={70}
                  advisoryNote="May truncate on mobile"
                  onChange={(v) => updateLocalField('youtube', 'title', v)}
                  onCopy={() => handleCopy(String(currentFields.title || ''), 'yt_title')}
                  copied={copiedField === 'yt_title'}
                  onRegenerate={() => void handleRegenerateField('youtube', 'title')}
                  regenerating={regenField === 'title'}
                />
                <FieldEditor
                  label="Description"
                  value={String(currentFields.description || '')}
                  maxChars={5000}
                  multiline
                  onChange={(v) => updateLocalField('youtube', 'description', v)}
                  onCopy={() => handleCopy(String(currentFields.description || ''), 'yt_desc')}
                  copied={copiedField === 'yt_desc'}
                  onRegenerate={() => void handleRegenerateField('youtube', 'description')}
                  regenerating={regenField === 'description'}
                />
                <div className="space-y-1">
                  <FieldEditor
                    label="Pinned Comment Suggestion (optional)"
                    value={String(currentFields.pinned_comment_suggestion || '')}
                    maxChars={1000}
                    onChange={(v) => updateLocalField('youtube', 'pinned_comment_suggestion', v)}
                    onCopy={() =>
                      handleCopy(String(currentFields.pinned_comment_suggestion || ''), 'yt_pin')
                    }
                    copied={copiedField === 'yt_pin'}
                    onRegenerate={() =>
                      void handleRegenerateField('youtube', 'pinned_comment_suggestion')
                    }
                    regenerating={regenField === 'pinned_comment_suggestion'}
                  />
                  <p className="text-[10px] text-text-muted italic">
                    Note: YouTube video upload API does not automatically pin comments. You can copy this comment and pin it via YouTube Studio after publishing.
                  </p>
                </div>

                {/* YouTube Video Tags (Chips UI & 500-char budget) */}
                <div className="p-3.5 rounded-xl bg-surface border border-border space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5">
                      <span className="text-xs font-bold text-text-primary">YouTube Video Tags</span>
                      <span className="text-[10px] text-text-muted">(Distinct from Hashtags)</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className={`text-[11px] font-mono ${tagsBudgetUsed > 500 ? 'text-red-400 font-bold' : tagsBudgetUsed > 450 ? 'text-amber-400' : 'text-text-muted'}`}>
                        {tagsBudgetUsed} / 500 chars budget
                      </span>
                      <button
                        type="button"
                        onClick={() => void handleRegenerateField('youtube', 'tags')}
                        disabled={regenField === 'tags'}
                        className="text-indigo-400 hover:text-indigo-300 flex items-center gap-1 text-[11px]"
                        title="Regenerate Tags"
                      >
                        <RefreshCw className={`w-3 h-3 ${regenField === 'tags' ? 'animate-spin' : ''}`} />
                        <span>Regen Tags</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => handleCopy(currentTags.join(', '), 'yt_all_tags')}
                        className="px-2 py-0.5 text-[10px] rounded bg-surface-hover text-text-secondary hover:text-text-primary border border-border transition"
                      >
                        {copiedField === 'yt_all_tags' ? 'Copied Tags!' : 'Copy Tags'}
                      </button>
                    </div>
                  </div>
                  <p className="text-[10px] text-text-muted italic">
                    "Tags can be useful if the content of your video is commonly misspelled. Otherwise, tags play a minimal role in your video's discovery." — YouTube Help
                  </p>
                  {/* Tags chips */}
                  <div className="flex flex-wrap gap-1.5 min-h-[32px] p-2 rounded-lg bg-canvas border border-border">
                    {currentTags.length === 0 ? (
                      <span className="text-[11px] text-text-muted">No tags added yet. Enter keywords below.</span>
                    ) : (
                      currentTags.map((tag, idx) => (
                        <span
                          key={idx}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] bg-indigo-950/60 border border-indigo-700/50 text-indigo-200"
                        >
                          <span>{tag}</span>
                          <button
                            type="button"
                            onClick={() => handleRemoveTag(idx)}
                            className="text-indigo-400 hover:text-red-300 ml-0.5"
                          >
                            ×
                          </button>
                        </span>
                      ))
                    )}
                  </div>
                  {/* Add tag input */}
                  <div className="flex items-center gap-2">
                    <input
                      type="text"
                      value={newTagInput}
                      onChange={(e) => setNewTagInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          handleAddTag();
                        }
                      }}
                      placeholder="Add tag (e.g. coffee brewing) and press Enter..."
                      className="flex-1 px-2.5 py-1.5 text-xs rounded-lg bg-canvas border border-border text-text-primary placeholder-text-muted focus:outline-none focus:border-indigo-500"
                    />
                    <Button
                      variant="outline"
                      size="sm"
                      type="button"
                      onClick={handleAddTag}
                      className="text-xs"
                    >
                      Add Tag
                    </Button>
                  </div>
                </div>
              </>
            )}

            {activeTab === 'instagram' && (
              <>
                <FieldEditor
                  label="Instagram Reels Caption"
                  value={String(currentFields.caption || '')}
                  maxChars={2200}
                  advisoryFold={125}
                  advisoryNote="Fold at 125 chars"
                  multiline
                  onChange={(v) => updateLocalField('instagram', 'caption', v)}
                  onCopy={() => handleCopy(String(currentFields.caption || ''), 'ig_caption')}
                  copied={copiedField === 'ig_caption'}
                  onRegenerate={() => void handleRegenerateField('instagram', 'caption')}
                  regenerating={regenField === 'caption'}
                />
                <FieldEditor
                  label="Accessibility Alt Description (optional)"
                  value={String(currentFields.accessibility_description || '')}
                  maxChars={1000}
                  onChange={(v) =>
                    updateLocalField('instagram', 'accessibility_description', v)
                  }
                  onCopy={() =>
                    handleCopy(String(currentFields.accessibility_description || ''), 'ig_alt')
                  }
                  copied={copiedField === 'ig_alt'}
                  onRegenerate={() =>
                    void handleRegenerateField('instagram', 'accessibility_description')
                  }
                  regenerating={regenField === 'accessibility_description'}
                />
              </>
            )}

            {activeTab === 'facebook' && (
              <FieldEditor
                label="Facebook Reels Description"
                value={String(currentFields.description || '')}
                maxChars={63206}
                advisoryFold={480}
                advisoryNote="Fold at 480 chars"
                multiline
                onChange={(v) => updateLocalField('facebook', 'description', v)}
                onCopy={() => handleCopy(String(currentFields.description || ''), 'fb_desc')}
                copied={copiedField === 'fb_desc'}
                onRegenerate={() => void handleRegenerateField('facebook', 'description')}
                regenerating={regenField === 'description'}
              />
            )}

            {/* Hashtags Field (All Platforms) */}
            <FieldEditor
              label="Hashtags (space or comma separated)"
              value={
                Array.isArray(currentFields.hashtags)
                  ? currentFields.hashtags.join(' ')
                  : String(currentFields.hashtags || '')
              }
              onChange={(v) =>
                updateLocalField(
                  activeTab,
                  'hashtags',
                  v
                    .split(/[\s,]+/)
                    .map((s) => s.trim())
                    .filter(Boolean)
                )
              }
              onCopy={() =>
                handleCopy(
                  Array.isArray(currentFields.hashtags)
                    ? currentFields.hashtags.join(' ')
                    : String(currentFields.hashtags || ''),
                  `${activeTab}_tags`
                )
              }
              copied={copiedField === `${activeTab}_tags`}
              onRegenerate={() => void handleRegenerateField(activeTab, 'hashtags')}
              regenerating={regenField === 'hashtags'}
            />

            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-border">
              <div className="flex items-center gap-2">
                {appliedPlatforms[activeTab] ? (
                  <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-emerald-950/60 border border-emerald-800/50 text-[11px] text-emerald-300 font-medium">
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                    Applied to Publishing Form
                  </span>
                ) : (
                  <span className="text-[11px] text-text-muted">
                    Draft is ready to review and apply
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  type="button"
                  onClick={() => handleApplyToForm(activeTab)}
                  className="text-xs bg-indigo-600/20 text-indigo-300 border border-indigo-500/40 hover:bg-indigo-600/30"
                  leftIcon={appliedPlatforms[activeTab] ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Sparkles className="w-3.5 h-3.5 text-indigo-400" />}
                >
                  {appliedPlatforms[activeTab] ? `Re-apply to Form (${activeTab})` : `Apply to Publishing Form (${activeTab})`}
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  disabled={saving}
                  onClick={() => void handleSaveDraft(activeTab)}
                  className="text-xs"
                  leftIcon={
                    saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />
                  }
                >
                  {saving ? 'Saving...' : `Save ${activeTab} Draft`}
                </Button>
              </div>
            </div>
          </div>

          {/* Validation & Risk Review Panel (Stage 5) */}
          <div className="p-3.5 rounded-xl bg-canvas border border-border space-y-3 text-xs">
            {/* Overall Summary across selected platforms */}
            <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-border">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-bold text-text-primary flex items-center gap-1.5">
                  <ShieldAlert className="w-3.5 h-3.5 text-amber-400" />
                  Content Safety &amp; Policy Review
                </span>
                <Badge variant={reviewBadgeVariant(overallSummary.overall)} className="text-[10px] font-mono">
                  Overall: {renderStatusLabel(overallSummary.overall)}
                </Badge>
              </div>
              <div className="flex flex-wrap items-center gap-2 text-[11px]">
                <span className="text-amber-300 font-mono">Warnings: {overallSummary.warnings}</span>
                <span className="text-orange-300 font-mono">Human Review: {overallSummary.needsReview}</span>
                <span className="text-red-400 font-mono">Blocked: {overallSummary.blocked}</span>
              </div>
            </div>

            {/* Active Platform Controls & Re-run Review */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant={reviewBadgeVariant(currentDraft.validation.status)} className="text-[10px] font-mono">
                  {activeTab}: {renderStatusLabel(currentDraft.validation.status)}
                </Badge>
                {currentDraft.validation.review_mode && (
                  <span className="text-[10px] text-text-muted font-mono">
                    Mode: {currentDraft.validation.review_mode}
                  </span>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <label className="flex items-center gap-1.5 text-[11px] text-text-secondary cursor-pointer">
                  <input
                    type="checkbox"
                    checked={runAiReview}
                    onChange={(e) => setRunAiReview(e.target.checked)}
                    className="rounded border-border bg-surface"
                  />
                  <span>AI-assisted check</span>
                </label>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={reviewing}
                  onClick={() => void handleRerunReview(activeTab)}
                  className="text-[11px]"
                  leftIcon={
                    reviewing ? (
                      <Loader2 className="w-3 h-3 animate-spin" />
                    ) : (
                      <RefreshCw className="w-3 h-3" />
                    )
                  }
                >
                  {reviewing ? 'Reviewing...' : 'Re-run Review'}
                </Button>
              </div>
            </div>

            {/* Stale Review Warning when user has unsaved edits */}
            {isActiveDraftDirty && (
              <div className="p-2 rounded-lg bg-amber-950/40 border border-amber-800/50 text-amber-200 text-[11px] flex items-center gap-2">
                <AlertTriangle className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                <span>
                  Review is stale: you have unsaved metadata edits. Save draft or click <strong>Re-run Review</strong> to update.
                </span>
              </div>
            )}

            {currentDraft.validation.status === 'passed' &&
              currentDraft.validation.risk_issues.length === 0 &&
              currentDraft.validation.warnings.length === 0 &&
              currentDraft.validation.errors.length === 0 && (
                <div className="p-2 rounded-lg bg-surface border border-border text-text-secondary text-[11px]">
                  No issues detected in the checks performed.
                </div>
              )}

            {/* Structured Explainable Risk Issues */}
            {currentDraft.validation.risk_issues.map((issue, i) => {
              const issueKey = issue.issue_id || `${activeTab}-${issue.code}-${i}`;
              const isExpanded = Boolean(expandedIssues[issueKey]);
              const showReplacement =
                Boolean(issue.suggested_replacement) && !dismissedSuggestions[issueKey];
              return (
                <div
                  key={issueKey}
                  className="p-2.5 rounded-lg bg-surface border border-border text-[11px] space-y-1.5"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => toggleIssueExpanded(issueKey)}
                      className="flex items-start gap-1.5 text-left font-semibold text-amber-200 hover:text-text-primary"
                    >
                      {isExpanded ? (
                        <ChevronDown className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                      ) : (
                        <ChevronRight className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                      )}
                      <span>{issue.short_explanation || issue.message}</span>
                    </button>
                    <div className="flex items-center gap-1.5 shrink-0">
                      {issue.affected_field && (
                        <Badge variant="default" className="text-[9px] font-mono">
                          {issue.affected_field}
                        </Badge>
                      )}
                      <Badge variant={reviewBadgeVariant(issue.severity)} className="text-[9px] font-mono">
                        {issue.severity}
                      </Badge>
                    </div>
                  </div>

                  {isExpanded && (
                    <div className="pl-5 space-y-1 text-text-secondary border-l border-border">
                      {issue.rule_id && (
                        <div className="text-[10px] text-text-muted font-mono">
                          Rule: {issue.rule_id} • Category: {issue.category || 'general'} • Confidence:{' '}
                          {issue.confidence || 'medium'} ({issue.rule_source_type || 'internal_heuristic'})
                        </div>
                      )}
                      {issue.matched_text && (
                        <div>
                          <span className="text-text-muted">Matched text:</span>{' '}
                          <code className="px-1 py-0.5 rounded bg-canvas text-amber-300">
                            {issue.matched_text}
                          </code>
                        </div>
                      )}
                      {issue.evidence_reference && (
                        <div>
                          <span className="text-text-muted">Evidence:</span> {issue.evidence_reference}
                        </div>
                      )}
                      {issue.reason && (
                        <div>
                          <span className="text-text-muted">Reason:</span> {issue.reason}
                        </div>
                      )}
                      {(issue.suggested_remediation || issue.suggestion) && (
                        <div className="text-emerald-300">
                          <span className="text-text-muted">Remediation:</span>{' '}
                          {issue.suggested_remediation || issue.suggestion}
                        </div>
                      )}
                      {issue.source_url && (
                        <div className="text-[10px] text-text-muted">
                          Policy Reference: {issue.source_url}
                          {issue.verified_date ? ` (verified ${issue.verified_date})` : ''}
                        </div>
                      )}
                    </div>
                  )}

                  {showReplacement && (
                    <div className="pl-5 flex flex-wrap items-center gap-2 pt-1">
                      <span className="text-[10px] text-text-muted">Suggested edit:</span>
                      <code className="text-[10px] px-1.5 py-0.5 rounded bg-canvas text-emerald-300 max-w-full truncate">
                        {issue.suggested_replacement}
                      </code>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => handleAcceptSuggestion(activeTab, issue, issueKey)}
                        className="text-[10px] py-0.5 px-2"
                      >
                        Accept Suggestion
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => handleDismissSuggestion(issueKey)}
                        className="text-[10px] py-0.5 px-2"
                      >
                        Reject
                      </Button>
                    </div>
                  )}
                </div>
              );
            })}

            {/* Human-Review Acknowledgement */}
            {(currentDraft.validation.needs_review_count ?? 0) > 0 &&
              currentDraft.validation.status !== 'blocked' && (
                <div className="p-2.5 rounded-lg bg-surface border border-border flex flex-wrap items-center justify-between gap-2">
                  <div className="text-[11px] text-text-secondary">
                    {currentDraft.validation.acknowledged_by_user && !isActiveDraftDirty
                      ? 'Human-review items acknowledged for this draft version (does not guarantee platform approval).'
                      : 'Human review is recommended for flagged items above.'}
                  </div>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={isActiveDraftDirty}
                    onClick={() =>
                      void handleToggleAcknowledge(
                        activeTab,
                        !(currentDraft.validation.acknowledged_by_user && !isActiveDraftDirty)
                      )
                    }
                    className="text-[11px]"
                  >
                    {currentDraft.validation.acknowledged_by_user && !isActiveDraftDirty
                      ? 'Clear Acknowledgement'
                      : 'Acknowledge Human-Review Items'}
                  </Button>
                </div>
              )}

            <div className="text-[10px] text-text-muted pt-1 border-t border-border">
              {currentDraft.validation.disclaimer}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

interface FieldEditorProps {
  label: string;
  value: string;
  maxChars?: number;
  advisoryFold?: number;
  advisoryNote?: string;
  multiline?: boolean;
  onChange: (val: string) => void;
  onCopy: () => void;
  copied: boolean;
  onRegenerate: () => void;
  regenerating: boolean;
}

const FieldEditor: React.FC<FieldEditorProps> = ({
  label,
  value,
  maxChars,
  advisoryFold,
  advisoryNote,
  multiline,
  onChange,
  onCopy,
  copied,
  onRegenerate,
  regenerating,
}) => {
  const overLimit = maxChars !== undefined && value.length > maxChars;
  const overFold = advisoryFold !== undefined && value.length > advisoryFold && !overLimit;
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label className="text-xs font-semibold text-text-secondary">{label}</label>
        <div className="flex items-center gap-2 text-[11px]">
          {overFold && advisoryNote && (
            <span className="text-amber-400 font-mono text-[10px]">{advisoryNote}</span>
          )}
          {maxChars !== undefined && (
            <span className={`font-mono ${overLimit ? 'text-red-400 font-bold' : overFold ? 'text-amber-400' : 'text-text-muted'}`}>
              {value.length} / {maxChars}
            </span>
          )}
          <button
            type="button"
            onClick={onRegenerate}
            disabled={regenerating}
            className="text-indigo-400 hover:text-indigo-300 flex items-center gap-1"
            title={`Regenerate ${label}`}
          >
            <RefreshCw className={`w-3 h-3 ${regenerating ? 'animate-spin' : ''}`} />
            <span>Regen</span>
          </button>
          <button
            type="button"
            onClick={onCopy}
            className="text-text-muted hover:text-text-primary flex items-center gap-1"
            title={`Copy ${label}`}
          >
            {copied ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
            <span>{copied ? 'Copied' : 'Copy'}</span>
          </button>
        </div>
      </div>

      {multiline ? (
        <textarea
          rows={3}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className={`w-full px-3 py-2 text-xs rounded-lg bg-canvas border text-text-primary focus:outline-none ${
            overLimit ? 'border-red-500' : 'border-border focus:border-indigo-500'
          }`}
        />
      ) : (
        <input
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className={`w-full px-3 py-2 text-xs rounded-lg bg-canvas border text-text-primary focus:outline-none ${
            overLimit ? 'border-red-500' : 'border-border focus:border-indigo-500'
          }`}
        />
      )}
    </div>
  );
};
