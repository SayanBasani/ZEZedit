import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Bookmark,
  Check,
  Download,
  Film,
  Layers,
  Loader2,
  Mic,
  Music,
  Pause,
  Play,
  RotateCcw,
  Search,
  Sliders,
  Sparkles,
  Star,
  Trash2,
  Upload,
  User,
  Wand2,
  X,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Tooltip } from '../../components/ui/Tooltip';
import { useDebouncedValue } from '../../hooks/useDebouncedValue';
import { sharedPollingCoordinator } from '../../services/pollingCoordinator';
import {
  AspectMiniFrame,
  StylePreviewThumb,
} from '../../components/creative/StylePreviewThumb';
import {
  analyzeMusicTrack,
  applyCreativePreset,
  createCreativePreset,
  deleteCreativePreset,
  extractMusicFromVideo,
  fetchCreativePresets,
  fetchCreativeStyles,
  fetchJob,
  fetchPresenterPresets,
  fetchProjectMedia,
  fetchProjectMusicTracks,
  fetchTtsProviders,
  getExportDownloadUrl,
  getExportVideoUrl,
  getGlobalThumbnailUrl,
  getMediaEntityTimeline,
  getStreamMediaUrl,
  listProjectCreativePlans,
  overrideMediaEntity,
  previewCustomPrompt,
  renderTimeline,
  retryJob,
  updateCreativePreset,
  uploadProjectMusic,
  generateCreativeStyle,
} from '../../services/apiClient';
import {
  CATEGORY_TABS,
  STORY_THEMES,
  CHARACTER_THEMES,
  EMOTIONAL_THEMES,
  HIGHLIGHT_CATEGORIES,
  MOOD_PRESETS,
  CANVAS_PRESETS,
  StyleFilterId,
  matchesStyleFilterAndQuery,
  fmtSecondsTenths as fmtTime,
  buildCssColorFilter,
} from '../../constants/creativeStyles';
import {
  CreativeEditingPlan,
  CreativeGenerateResponse,
  CreativePresetRecord,
  EditingPlanSegment,
  EntityTimelineItem,
  MusicTrackAnalysis,
  MusicTrackRecord,
  ParsedPromptPlan,
  PresenterPreset,
  StyleSpec,
  TtsProviderInfo,
} from '../../types/creativeStudio';
import { JobItem, MediaAssetItem, ProjectItem } from '../../types/projects';
import { humanizeToken } from '../../utils/formatters';

export interface CreativeStudioViewProps {
  projects: ProjectItem[];
  selectedProjectId: string;
  initialAssetId?: string | null;
  embedded?: boolean;
  fallbackMediaAssets?: MediaAssetItem[];
  isVideoAnalyzed?: boolean;
  onAnalyzeVideo?: () => void;
  onSelectProject: (projectId: string) => void;
  onOpenTimeline?: (projectId: string) => void;
  onOpenProcessQueue?: () => void;
  onOpenFullStudio?: () => void;
  onOpenGeneratedVideos?: () => void;
  onRenderQueued?: (job: JobItem) => void;
  onRenderComplete?: (exportId: string, job: JobItem) => void;
}

type StudioTab = 'styles' | 'prompt' | 'presets' | 'plans';

export const CreativeStudioView: React.FC<CreativeStudioViewProps> = ({
  projects,
  selectedProjectId,
  initialAssetId,
  embedded = false,
  fallbackMediaAssets,
  isVideoAnalyzed = true,
  onAnalyzeVideo,
  onSelectProject,
  onOpenTimeline,
  onOpenProcessQueue,
  onOpenFullStudio,
  onOpenGeneratedVideos,
  onRenderQueued,
  onRenderComplete,
}) => {
  const activeProjectId = useMemo(() => {
    if (selectedProjectId && selectedProjectId !== 'all' && projects.some((p) => p.id === selectedProjectId)) {
      return selectedProjectId;
    }
    return projects[0]?.id || '';
  }, [selectedProjectId, projects]);

  const [studioTab, setStudioTab] = useState<StudioTab>('styles');
  const [categoryFilter, setCategoryFilter] = useState<StyleFilterId>('all');
  const [styleQuery, setStyleQuery] = useState<string>('');
  const [stylesCatalog, setStylesCatalog] = useState<StyleSpec[]>([]);
  const [selectedStyleId, setSelectedStyleId] = useState<string>(() => {
    try {
      return window.localStorage.getItem('zezedit.creativeStudio.styleId') || 'multi_clip_storytelling';
    } catch {
      return 'multi_clip_storytelling';
    }
  });
  const [selectedModifiers, setSelectedModifiers] = useState<string[]>([]);

  const [projectMedia, setProjectMedia] = useState<MediaAssetItem[]>([]);
  const [selectedMediaIds, setSelectedMediaIds] = useState<string[]>(() =>
    initialAssetId ? [initialAssetId] : []
  );

  // Contextual style inputs (subtitles OFF strictly by default)
  const [aspectKey, setAspectKey] = useState<'9:16' | '1:1' | '16:9'>('9:16');
  const [targetDurationSec, setTargetDurationSec] = useState<number>(40);
  const [subtitlesEnabled, setSubtitlesEnabled] = useState<boolean>(false);
  const [theme, setTheme] = useState<string>('');
  const [highlightCategory, setHighlightCategory] = useState<string>('best_overall');
  const [moodPreset, setMoodPreset] = useState<string>('dark_cinematic');
  const [characterKey, setCharacterKey] = useState<string>('');
  const [layoutMode, setLayoutMode] = useState<string>('split_vertical');
  const [hookText, setHookText] = useState<string>('');
  const [cutDensity, setCutDensity] = useState<'low' | 'medium' | 'high'>('medium');

  // Voice & Avatar state (Styles 13 / 14)
  const [scriptText, setScriptText] = useState<string>('');
  const [deliveryStyle, setDeliveryStyle] = useState<string>('storytelling');
  const [presenterPresets, setPresenterPresets] = useState<PresenterPreset[]>([]);
  const [avatarEnabled, setAvatarEnabled] = useState<boolean>(true);
  const [presenterId, setPresenterId] = useState<string>('alex_studio');
  const [presenterLayout, setPresenterLayout] = useState<string>('pip_br');
  const [ttsProviders, setTtsProviders] = useState<TtsProviderInfo[]>([]);
  const kokoroReady = useMemo(() => {
    const k = ttsProviders.find((p) => p.provider_id === 'kokoro_onnx');
    return k ? k.availability_status === 'ready' : null;
  }, [ttsProviders]);

  // Music & entities
  const [musicTracks, setMusicTracks] = useState<MusicTrackRecord[]>([]);
  const [selectedMusicId, setSelectedMusicId] = useState<string>('');
  const [musicAnalysis, setMusicAnalysis] = useState<MusicTrackAnalysis | null>(null);
  const [entities, setEntities] = useState<EntityTimelineItem[]>([]);
  const [renameTargetKey, setRenameTargetKey] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState<string>('');

  // Custom prompt & Saved presets
  const [promptText, setPromptText] = useState<string>('');
  const [promptPreview, setPromptPreview] = useState<ParsedPromptPlan | null>(null);
  const [presets, setPresets] = useState<CreativePresetRecord[]>([]);
  const [presetSaveName, setPresetSaveName] = useState<string>('');
  const [showSavePresetBox, setShowSavePresetBox] = useState<boolean>(false);
  const presetInputRef = useRef<HTMLInputElement | null>(null);
  const initialAssetIdRef = useRef<string | null | undefined>(initialAssetId);
  initialAssetIdRef.current = initialAssetId;
  const fallbackMediaRef = useRef<MediaAssetItem[] | undefined>(fallbackMediaAssets);
  fallbackMediaRef.current = fallbackMediaAssets;
  const onRenderQueuedRef = useRef(onRenderQueued);
  onRenderQueuedRef.current = onRenderQueued;
  const onRenderCompleteRef = useRef(onRenderComplete);
  onRenderCompleteRef.current = onRenderComplete;
  const storageScope = useMemo(
    () => (embedded && initialAssetId ? `${activeProjectId}.${initialAssetId}` : activeProjectId),
    [embedded, initialAssetId, activeProjectId]
  );

  const openSavePresetBox = useCallback(() => {
    setShowSavePresetBox(true);
    setTimeout(() => {
      presetInputRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'nearest' });
      presetInputRef.current?.focus?.();
    }, 30);
  }, []);

  // Plans, Pre-Render Preview & Recoverable Render Job
  const [projectPlans, setProjectPlans] = useState<CreativeEditingPlan[]>([]);
  const [activeResponse, setActiveResponse] = useState<CreativeGenerateResponse | null>(null);
  const [activeSegIndex, setActiveSegIndex] = useState<number>(0);
  const [isPreviewPlaying, setIsPreviewPlaying] = useState<boolean>(false);
  const previewVideoRef = useRef<HTMLVideoElement>(null);

  const [renderJob, setRenderJob] = useState<JobItem | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [statusNotice, setStatusNotice] = useState<string | null>(null);
  const musicUploadRef = useRef<HTMLInputElement>(null);

  // Persist style selection locally
  useEffect(() => {
    try {
      window.localStorage.setItem('zezedit.creativeStudio.styleId', selectedStyleId);
    } catch {
      // ignore storage unavailability
    }
  }, [selectedStyleId]);

  // Initial catalog & TTS/presenter metadata
  useEffect(() => {
    let mounted = true;
    Promise.all([
      fetchCreativeStyles().catch(() => []),
      fetchTtsProviders().catch(() => []),
      fetchPresenterPresets().catch(() => []),
    ]).then(([styles, tts, avs]) => {
      if (!mounted) return;
      setStylesCatalog(styles);
      setTtsProviders(tts);
      setPresenterPresets(avs);
    });
    return () => {
      mounted = false;
    };
  }, []);

  // Sync initialAssetId when opened from a Video Dashboard
  useEffect(() => {
    if (initialAssetId) {
      setSelectedMediaIds((prev) => (prev.includes(initialAssetId) ? prev : [initialAssetId, ...prev]));
    }
  }, [initialAssetId]);

  const loadProjectContext = useCallback(async () => {
    if (!activeProjectId) return;
    try {
      const [mediaRes, tracks, presetList, savedPlans] = await Promise.all([
        fetchProjectMedia(activeProjectId).catch(() => ({ items: [] })),
        fetchProjectMusicTracks(activeProjectId, true).catch(() => []),
        fetchCreativePresets(activeProjectId).catch(() => []),
        listProjectCreativePlans(activeProjectId).catch(() => []),
      ]);
      const fetchedVids = (mediaRes.items || []).filter((m) => m.media_type === 'video');
      const fallbackVids = fallbackMediaRef.current || [];
      const vids =
        fetchedVids.length > 0
          ? embedded && initialAssetId
            ? [
                ...fetchedVids.filter((v) => v.id === initialAssetId),
                ...fetchedVids.filter((v) => v.id !== initialAssetId),
              ]
            : fetchedVids
          : fallbackVids;
      const scopedPlans =
        embedded && initialAssetId
          ? savedPlans.filter(
              (pl) =>
                pl.media_asset_id === initialAssetId ||
                pl.segments?.some((seg) => seg.source_media_id === initialAssetId)
            )
          : savedPlans;

      setProjectMedia(vids);
      setMusicTracks(tracks);
      setPresets(presetList);
      setProjectPlans(scopedPlans);

      const initAid = initialAssetIdRef.current;
      setSelectedMediaIds((prev) => {
        if (embedded && initAid) {
          const valid = prev.filter((id) => vids.some((v) => v.id === id));
          if (valid.includes(initAid)) return valid;
          return [initAid, ...valid.filter((id) => id !== initAid)];
        }
        const valid = prev.filter((id) => vids.some((v) => v.id === id));
        if (valid.length > 0) return valid;
        if (initAid && vids.some((v) => v.id === initAid)) return [initAid];
        return vids[0] ? [vids[0].id] : [];
      });

      // Restore persisted Studio state & recoverable render job (per-video when embedded)
      try {
        const savedRaw = window.localStorage.getItem(`zezedit.creativeStudio.lastPlan.${storageScope}`);
        if (savedRaw) {
          const parsed = JSON.parse(savedRaw) as CreativeGenerateResponse;
          if (parsed?.plan?.id) {
            setActiveResponse(parsed);
          } else {
            setActiveResponse(scopedPlans.length > 0 ? { plan: scopedPlans[0], warnings: [] } : null);
          }
        } else if (scopedPlans.length > 0) {
          setActiveResponse({ plan: scopedPlans[0], warnings: [] });
        } else if (embedded) {
          setActiveResponse(null);
        }
        const savedJobId = window.localStorage.getItem(`zezedit.creativeStudio.renderJob.${storageScope}`);
        if (savedJobId) {
          const j = await fetchJob(savedJobId).catch(() => null);
          setRenderJob(j || null);
        } else if (embedded) {
          setRenderJob(null);
        }
      } catch {
        setActiveResponse(scopedPlans.length > 0 ? { plan: scopedPlans[0], warnings: [] } : null);
      }
    } catch {
      // handled per-call
    }
  }, [activeProjectId, embedded, initialAssetId, storageScope]);

  useEffect(() => {
    void loadProjectContext();
  }, [loadProjectContext]);

  // Fetch entity timeline for first selected video
  const primaryMediaId = selectedMediaIds[0] || '';
  useEffect(() => {
    if (!primaryMediaId) {
      setEntities([]);
      return;
    }
    let mounted = true;
    getMediaEntityTimeline(primaryMediaId)
      .then((res) => {
        if (mounted) setEntities(res);
      })
      .catch(() => {
        if (mounted) setEntities([]);
      });
    return () => {
      mounted = false;
    };
  }, [primaryMediaId]);

  // Persist active plan snapshot per project (or per video when embedded) across refreshes
  useEffect(() => {
    if (!storageScope || !activeResponse?.plan) return;
    try {
      window.localStorage.setItem(
        `zezedit.creativeStudio.lastPlan.${storageScope}`,
        JSON.stringify(activeResponse)
      );
    } catch {
      // ignore quota errors
    }
  }, [storageScope, activeResponse]);

  // Poll active render job via sharedPollingCoordinator (pauses while tab is hidden)
  const activeRenderJobId =
    renderJob && (renderJob.status === 'queued' || renderJob.status === 'running') ? renderJob.id : null;
  useEffect(() => {
    if (!activeRenderJobId) return;
    const unsub = sharedPollingCoordinator.subscribe(
      `creative-studio-render:${activeRenderJobId}`,
      {
        intervalMs: 2500,
        maxBackoffMs: 30000,
        pauseWhenHidden: true,
        shouldPoll: () => Boolean(activeRenderJobId),
        fetcher: () => fetchJob(activeRenderJobId),
        onData: (updated) => {
          setRenderJob(updated);
          if (updated.status === 'completed') {
            const expId = (updated as any)?.result_metadata?.export_id;
            onRenderCompleteRef.current?.(expId ? String(expId) : '', updated);
          }
        },
      },
      false,
    );
    return () => unsub();
  }, [activeRenderJobId]);

  const currentStyleSpec = useMemo(
    () => stylesCatalog.find((s) => s.id === selectedStyleId) || null,
    [stylesCatalog, selectedStyleId]
  );

  const modifierSpecs = useMemo(() => {
    if (!currentStyleSpec) return [];
    const compat = new Set(currentStyleSpec.compatible_modifiers);
    return stylesCatalog.filter((s) => s.can_be_modifier && compat.has(s.id));
  }, [stylesCatalog, currentStyleSpec]);

  const debouncedStyleQuery = useDebouncedValue(styleQuery, 180);
  const filteredStyles = useMemo(() => {
    return stylesCatalog.filter((s) => matchesStyleFilterAndQuery(s, categoryFilter, debouncedStyleQuery));
  }, [stylesCatalog, categoryFilter, debouncedStyleQuery]);

  const activePlan = activeResponse?.plan || null;
  const activeSegments: EditingPlanSegment[] = activePlan?.segments || [];
  const currentPreviewSeg = activeSegments[activeSegIndex] || activeSegments[0] || null;
  const previewCssFilter = useMemo(() => buildCssColorFilter(activePlan), [activePlan]);

  // Sync preview <video> to selected segment bounds cleanly
  useEffect(() => {
    const vid = previewVideoRef.current;
    if (!vid || !currentPreviewSeg) return;
    if (Math.abs(vid.currentTime - currentPreviewSeg.source_in) > 0.25) {
      vid.currentTime = currentPreviewSeg.source_in;
    }
  }, [currentPreviewSeg]);

  const handlePreviewTimeUpdate = () => {
    const vid = previewVideoRef.current;
    if (!vid || !currentPreviewSeg) return;
    if (vid.currentTime >= currentPreviewSeg.source_out) {
      if (isPreviewPlaying && activeSegIndex + 1 < activeSegments.length) {
        setActiveSegIndex(activeSegIndex + 1);
      } else {
        vid.pause();
        setIsPreviewPlaying(false);
        vid.currentTime = currentPreviewSeg.source_in;
      }
    }
  };

  const togglePreviewPlay = () => {
    const vid = previewVideoRef.current;
    if (!vid || !currentPreviewSeg) return;
    if (isPreviewPlaying) {
      vid.pause();
      setIsPreviewPlaying(false);
    } else {
      if (vid.currentTime < currentPreviewSeg.source_in || vid.currentTime >= currentPreviewSeg.source_out) {
        vid.currentTime = currentPreviewSeg.source_in;
      }
      void vid.play().then(() => setIsPreviewPlaying(true)).catch(() => {});
    }
  };

  const toggleMediaSelection = (id: string) => {
    setSelectedMediaIds((prev) => {
      if (prev.includes(id)) {
        return prev.length > 1 ? prev.filter((x) => x !== id) : prev;
      }
      return [...prev, id];
    });
  };

  const toggleModifier = (modId: string) => {
    setSelectedModifiers((prev) =>
      prev.includes(modId) ? prev.filter((m) => m !== modId) : [...prev, modId]
    );
  };

  const handleSelectStyle = (spec: StyleSpec) => {
    setSelectedStyleId(spec.id);
    const compat = new Set(spec.compatible_modifiers);
    setSelectedModifiers((prev) => prev.filter((m) => compat.has(m)));
    if (spec.id === 'custom_prompt_edit') {
      setStudioTab('prompt');
    }
  };

  const handleAnalyzeMusic = async (trackId: string) => {
    if (!trackId) {
      setMusicAnalysis(null);
      return;
    }
    setBusyAction('music');
    setStatusError(null);
    try {
      const res = await analyzeMusicTrack(trackId, targetDurationSec);
      setMusicAnalysis(res);
    } catch (err: any) {
      setStatusError(err?.message || 'Music analysis failed.');
    } finally {
      setBusyAction(null);
    }
  };

  const handleUploadMusic = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || !activeProjectId) return;
    setBusyAction('music_upload');
    setStatusError(null);
    try {
      const track = await uploadProjectMusic(activeProjectId, file, file.name.replace(/\.[^.]+$/, ''));
      setMusicTracks((prev) => [track, ...prev]);
      setSelectedMusicId(track.id);
      setStatusNotice(`Imported music track '${track.title}'.`);
      await handleAnalyzeMusic(track.id);
    } catch (err: any) {
      setStatusError(err?.message || 'Failed to upload music.');
    } finally {
      setBusyAction(null);
      e.target.value = '';
    }
  };

  const handleExtractMusicFromVideo = async () => {
    if (!activeProjectId || !primaryMediaId) return;
    setBusyAction('music_extract');
    setStatusError(null);
    try {
      const track = await extractMusicFromVideo(activeProjectId, primaryMediaId);
      setMusicTracks((prev) => [track, ...prev]);
      setSelectedMusicId(track.id);
      setStatusNotice(`Extracted audio track '${track.title}'.`);
      await handleAnalyzeMusic(track.id);
    } catch (err: any) {
      setStatusError(err?.message || 'Failed to extract audio from video.');
    } finally {
      setBusyAction(null);
    }
  };

  const handlePreviewPrompt = async () => {
    if (!promptText.trim()) {
      setStatusError('Enter a creative prompt before interpreting.');
      return;
    }
    setBusyAction('preview_prompt');
    setStatusError(null);
    try {
      const parsed = await previewCustomPrompt({
        prompt_text: promptText.trim(),
        project_id: activeProjectId || undefined,
        media_asset_ids: selectedMediaIds,
        has_music: Boolean(selectedMusicId),
        target_duration_sec: targetDurationSec,
      });
      setPromptPreview(parsed);
      setSubtitlesEnabled(parsed.subtitles_enabled);
    } catch (err: any) {
      setStatusError(err?.message || 'Prompt interpretation failed.');
    } finally {
      setBusyAction(null);
    }
  };

  const handleGenerateSequence = async () => {
    if (!activeProjectId) {
      setStatusError('Create or select a project first.');
      return;
    }
    if (selectedMediaIds.length === 0) {
      setStatusError('Select at least one analyzed source video.');
      return;
    }

    const effectiveStyleId = studioTab === 'prompt' ? 'custom_prompt_edit' : selectedStyleId;
    if (effectiveStyleId === 'custom_prompt_edit' && !promptText.trim()) {
      setStatusError('Custom Prompt-Driven Edit requires a creative instruction.');
      return;
    }

    setBusyAction('generate');
    setStatusError(null);
    setStatusNotice(null);
    setRenderJob(null);

    const canvas = CANVAS_PRESETS[aspectKey];
    try {
      const res = await generateCreativeStyle({
        project_id: activeProjectId,
        media_asset_ids: selectedMediaIds,
        primary_style_id: effectiveStyleId,
        modifier_ids: selectedModifiers,
        overrides: { subtitles_enabled: subtitlesEnabled },
        theme: theme || undefined,
        highlight_category: highlightCategory || undefined,
        character_key: characterKey || undefined,
        mood_preset: moodPreset || undefined,
        layout_mode: layoutMode,
        hook_text: hookText.trim() || undefined,
        cut_density: cutDensity,
        script_text: scriptText.trim() || undefined,
        delivery_style: deliveryStyle,
        avatar_enabled: currentStyleSpec?.requires_avatar ? avatarEnabled : undefined,
        presenter_id: presenterId,
        presenter_layout: presenterLayout,
        music_mode:
          selectedMusicId === '__auto__'
            ? 'auto'
            : selectedMusicId
            ? 'specific'
            : 'none',
        music_track_id:
          selectedMusicId && selectedMusicId !== '__auto__' ? selectedMusicId : undefined,
        prompt_text: effectiveStyleId === 'custom_prompt_edit' ? promptText.trim() : undefined,
        target_duration_sec: targetDurationSec,
        canvas_width: canvas.w,
        canvas_height: canvas.h,
        compile_timeline: true,
        save_to_db: true,
      });

      setActiveResponse(res);
      setActiveSegIndex(0);
      if (res.parsed_prompt) setPromptPreview(res.parsed_prompt);
      if (res.music_analysis) setMusicAnalysis(res.music_analysis);
      setProjectPlans((prev) => [res.plan, ...prev.filter((p) => p.id !== res.plan.id)]);
      setStatusNotice(
        `Compiled ${res.plan.segments.length} segment(s) (${fmtTime(res.plan.total_duration_seconds)}) onto timeline.`
      );
    } catch (err: any) {
      setStatusError(err?.message || 'Sequence generation failed.');
    } finally {
      setBusyAction(null);
    }
  };

  const handleSavePreset = async () => {
    if (!presetSaveName.trim()) {
      setStatusError('Enter a name for the preset.');
      return;
    }
    const effectiveStyleId = studioTab === 'prompt' ? 'custom_prompt_edit' : selectedStyleId;
    if (effectiveStyleId === 'custom_prompt_edit' && !promptText.trim()) {
      setStatusError('Enter custom prompt text before saving a prompt preset.');
      return;
    }
    setBusyAction('save_preset');
    setStatusError(null);
    try {
      const created = await createCreativePreset({
        project_id: activeProjectId || null,
        name: presetSaveName.trim(),
        primary_style_id: effectiveStyleId,
        modifier_ids: selectedModifiers,
        prompt_text: promptText.trim() || undefined,
        config: {
          cut_density: cutDensity,
          mood_preset: moodPreset,
          theme: theme || undefined,
          highlight_category: highlightCategory || undefined,
          layout_mode: layoutMode,
          target_duration_sec: targetDurationSec,
          overrides: { subtitles_enabled: subtitlesEnabled },
        },
        is_favorite: false,
      });
      setPresets((prev) => [created, ...prev]);
      setPresetSaveName('');
      setShowSavePresetBox(false);
      setStatusNotice(`Saved preset '${created.name}'.`);
    } catch (err: any) {
      setStatusError(err?.message || 'Failed to save preset.');
    } finally {
      setBusyAction(null);
    }
  };

  const handleApplyPreset = async (preset: CreativePresetRecord) => {
    if (!activeProjectId || selectedMediaIds.length === 0) {
      setStatusError('Select a project and source video before applying a preset.');
      return;
    }
    setBusyAction(`apply_${preset.id}`);
    setStatusError(null);
    setRenderJob(null);
    const canvas = CANVAS_PRESETS[aspectKey];
    try {
      const res = await applyCreativePreset(preset.id, {
        project_id: activeProjectId,
        media_asset_ids: selectedMediaIds,
        music_mode:
          selectedMusicId === '__auto__'
            ? 'auto'
            : selectedMusicId
            ? 'specific'
            : 'none',
        music_track_id:
          selectedMusicId && selectedMusicId !== '__auto__' ? selectedMusicId : undefined,
        target_duration_sec: targetDurationSec,
        canvas_width: canvas.w,
        canvas_height: canvas.h,
        compile_timeline: true,
        save_to_db: true,
      });
      setActiveResponse(res);
      setActiveSegIndex(0);
      setPresets((prev) =>
        prev.map((p) => (p.id === preset.id ? { ...p, use_count: p.use_count + 1 } : p))
      );
      setProjectPlans((prev) => [res.plan, ...prev.filter((p) => p.id !== res.plan.id)]);
      setStatusNotice(`Applied '${preset.name}' -> ${res.plan.segments.length} editable segment(s).`);
    } catch (err: any) {
      setStatusError(err?.message || 'Failed to apply preset.');
    } finally {
      setBusyAction(null);
    }
  };

  const handleEntityAction = async (
    action: 'rename' | 'exclude' | 'restore',
    charKey: string,
    displayName?: string
  ) => {
    if (!primaryMediaId) return;
    try {
      const updated = await overrideMediaEntity(primaryMediaId, {
        action,
        character_key: charKey,
        display_name: displayName,
      });
      setEntities(updated);
      setRenameTargetKey(null);
      setRenameValue('');
    } catch (err: any) {
      setStatusError(err?.message || 'Entity override failed.');
    }
  };

  const handleRenderFinalVideo = async () => {
    if (!activeProjectId || !activePlan?.timeline_id) {
      setStatusError('Generate an editable sequence first so a timeline exists to render.');
      return;
    }
    setBusyAction('render');
    setStatusError(null);
    const canvas = CANVAS_PRESETS[aspectKey];
    try {
      const submitted = await renderTimeline(activeProjectId, activePlan.timeline_id, {
        preset_id: canvas.preset,
        title: activePlan.title,
        include_audio: true,
        target_aspect_ratio: aspectKey,
      });
      const initialJob = await fetchJob(submitted.job_id);
      setRenderJob(initialJob);
      try {
        window.localStorage.setItem(`zezedit.creativeStudio.renderJob.${storageScope}`, submitted.job_id);
      } catch {
        // ignore
      }
      onRenderQueuedRef.current?.(initialJob);
      setStatusNotice(`Final MP4 render queued (${submitted.job_id}).`);
    } catch (err: any) {
      setStatusError(err?.message || 'Failed to start render job.');
    } finally {
      setBusyAction(null);
    }
  };

  const handleRecoverRenderJob = async () => {
    if (!renderJob || !activeProjectId) return;
    setBusyAction('recover_job');
    setStatusError(null);
    try {
      const newJob = await retryJob(renderJob.id, true);
      setRenderJob(newJob);
      try {
        window.localStorage.setItem(`zezedit.creativeStudio.renderJob.${storageScope}`, newJob.id);
      } catch {
        // ignore
      }
      onRenderQueuedRef.current?.(newJob);
      setStatusNotice(`Recovered render attempt (${newJob.id}) resumed in background.`);
    } catch (err: any) {
      setStatusError(err?.message || 'Job recovery failed.');
    } finally {
      setBusyAction(null);
    }
  };

  const renderedExportId = useMemo(() => {
    const resMeta = (renderJob as any)?.result_metadata;
    return resMeta?.export_id ? String(resMeta.export_id) : null;
  }, [renderJob]);

  return (
    <div
      className={embedded ? 'p-4 sm:p-5 space-y-5' : 'max-w-[1440px] mx-auto p-4 sm:p-6 space-y-5'}
      data-testid="creative-studio-view"
    >
      {/* Top Studio Control Rail */}
      <Card className="p-4 rounded-2xl bg-surface border border-border space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3 min-w-0">
            {!embedded ? (
              <div className="flex items-center gap-2">
                <label className="text-xs font-medium text-text-secondary">Project</label>
                <select
                  value={activeProjectId}
                  onChange={(e) => onSelectProject(e.target.value)}
                  className="h-8 rounded-lg bg-canvas border border-border px-2.5 text-xs text-text-primary focus:border-border-focus focus:outline-none"
                  data-testid="studio-project-select"
                >
                  {projects.length === 0 ? (
                    <option value="">No projects yet</option>
                  ) : (
                    projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))
                  )}
                </select>
              </div>
            ) : (
              <div className="flex items-center gap-2.5">
                <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-text-primary">
                  <Wand2 className="w-4 h-4 text-indigo-600 dark:text-indigo-400 shrink-0" />
                  Creative Studio
                </span>
                {onOpenFullStudio && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={onOpenFullStudio}
                    className="text-xs h-7 px-2.5"
                  >
                    Multi-Video Studio
                  </Button>
                )}
              </div>
            )}

            <div className="inline-flex flex-wrap items-center gap-1 bg-canvas-subtle p-1 rounded-xl border border-border">
              {([
                { id: 'styles', label: '33 Styles' },
                { id: 'prompt', label: 'Custom Prompt' },
                { id: 'presets', label: `Saved Presets (${presets.length})` },
                { id: 'plans', label: `Saved Plans (${projectPlans.length})` },
              ] as const).map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setStudioTab(t.id)}
                  className={`h-7 px-3 rounded-lg text-xs font-medium transition-colors whitespace-nowrap ${
                    studioTab === t.id
                      ? 'bg-surface text-text-primary border border-border shadow-2xs'
                      : 'text-text-secondary hover:text-text-primary border border-transparent'
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>
          </div>

          <span className="text-[11px] font-mono tabular-nums text-text-muted hidden sm:inline">
            {stylesCatalog.length || 33} presets ready
          </span>
        </div>

        {/* Output Format & Timing Bar */}
        <div className="pt-3 border-t border-border/80 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center gap-1.5">
              <span className="text-xs text-text-secondary mr-0.5">Frame</span>
              <div className="inline-flex items-center gap-0.5 p-0.5 rounded-lg bg-canvas-subtle border border-border">
                {(['9:16', '1:1', '16:9'] as const).map((ar) => (
                  <Tooltip
                    key={ar}
                    content={ar === '9:16' ? 'Vertical Short / Reel (9:16)' : ar === '1:1' ? 'Square Feed Post (1:1)' : 'Landscape Video (16:9)'}
                    side="bottom"
                  >
                    <button
                      type="button"
                      onClick={() => setAspectKey(ar)}
                      className={`h-7 px-2.5 rounded-md text-[11px] font-mono tabular-nums inline-flex items-center gap-1.5 transition-colors ${
                        aspectKey === ar
                          ? 'bg-surface border border-border text-text-primary shadow-2xs font-medium'
                          : 'border border-transparent text-text-muted hover:text-text-primary'
                      }`}
                    >
                      <AspectMiniFrame ratio={ar} />
                      {ar}
                    </button>
                  </Tooltip>
                ))}
              </div>
            </div>

            <div className="flex items-center gap-2 text-xs">
              <span className="text-text-secondary">Target</span>
              <input
                type="range"
                min={5}
                max={Math.max(120, targetDurationSec)}
                step={1}
                value={targetDurationSec}
                onChange={(e) => setTargetDurationSec(Math.max(1, Number(e.target.value) || 40))}
                aria-label="Target duration slider"
                className="w-24 sm:w-28 accent-indigo-500 cursor-pointer"
              />
              <div className="inline-flex items-center gap-1">
                <input
                  type="number"
                  min={1}
                  step={1}
                  value={targetDurationSec}
                  onChange={(e) => {
                    const next = parseInt(e.target.value, 10);
                    if (!Number.isNaN(next) && next >= 1) {
                      setTargetDurationSec(next);
                    }
                  }}
                  aria-label="Target duration in seconds"
                  data-testid="studio-target-duration-input"
                  className="w-16 h-7 rounded-lg bg-canvas border border-border px-2 text-right font-mono text-xs tabular-nums text-text-primary focus:border-border-focus focus:outline-none"
                />
                <span className="text-[11px] font-mono text-text-muted">s</span>
              </div>
            </div>
          </div>

          <button
            type="button"
            onClick={() => setSubtitlesEnabled((v) => !v)}
            className={`h-8 px-3 rounded-lg border text-xs font-medium transition-colors ${
              subtitlesEnabled
                ? 'bg-indigo-500/12 border-indigo-500/40 text-indigo-700 dark:text-indigo-300'
                : 'bg-canvas border-border text-text-secondary hover:text-text-primary hover:bg-surface-hover'
            }`}
            data-testid="studio-subtitles-toggle"
          >
            {subtitlesEnabled ? 'Subtitles: ON' : 'Subtitles: OFF (default)'}
          </button>
        </div>
      </Card>

      {embedded && !isVideoAnalyzed && (
        <div className="px-4 py-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-xs text-amber-800 dark:text-amber-200 flex flex-wrap items-center justify-between gap-3">
          <span className="flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0" />
            <span>Analyze this video first to unlock AI scene picking, emotions, and character cluster overrides.</span>
          </span>
          {onAnalyzeVideo && (
            <Button size="sm" variant="outline" onClick={onAnalyzeVideo}>
              Analyze Full Video
            </Button>
          )}
        </div>
      )}

      {statusError && (
        <div className="px-4 py-3 rounded-xl bg-red-500/10 border border-red-500/30 text-xs text-red-700 dark:text-red-300 flex items-center justify-between gap-3">
          <span>{statusError}</span>
          <button
            type="button"
            onClick={() => setStatusError(null)}
            className="text-red-700 dark:text-red-300 hover:text-text-primary font-medium shrink-0"
          >
            Dismiss
          </button>
        </div>
      )}

      {statusNotice && (
        <div className="px-4 py-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-800 dark:text-emerald-300 flex items-center justify-between gap-3">
          <span>{statusNotice}</span>
          <button
            type="button"
            onClick={() => setStatusNotice(null)}
            className="text-emerald-800 dark:text-emerald-300 hover:text-text-primary font-medium shrink-0"
          >
            Dismiss
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        {/* Left Column: Inputs, Styles / Prompt / Presets */}
        <div className="lg:col-span-7 min-w-0 space-y-5">
          {/* Source Footage & Audio Selection */}
          <Card className="p-4 rounded-2xl bg-surface border border-border space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Film className="w-4 h-4 text-text-muted shrink-0" />
                <h3 className="text-xs font-semibold text-text-primary">
                  Source videos
                </h3>
                <span className="px-2 py-0.5 rounded-md bg-canvas-subtle border border-border text-[11px] font-mono tabular-nums text-text-secondary">
                  {selectedMediaIds.length} selected
                </span>
              </div>
              <span className="text-[11px] text-text-muted">
                Multi-source pooling supported
              </span>
            </div>

            {projectMedia.length === 0 ? (
              <p className="text-xs text-text-muted py-2">
                No videos found in this project. Upload or import a video in Short Video Generator first.
              </p>
            ) : (
              <div className="grid grid-cols-1 xl:grid-cols-2 gap-2.5 max-h-48 overflow-y-auto pr-1">
                {projectMedia.map((m) => {
                  const selected = selectedMediaIds.includes(m.id);
                  return (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => toggleMediaSelection(m.id)}
                      className={`p-2 rounded-xl border text-left flex items-center gap-3 transition-colors ${
                        selected
                          ? 'bg-indigo-500/[0.08] border-indigo-500/60 ring-1 ring-indigo-500/20'
                          : 'bg-canvas border-border hover:bg-surface-hover hover:border-border-focus/60'
                      }`}
                    >
                      <img
                        src={getGlobalThumbnailUrl(m.id)}
                        alt={m.original_filename}
                        className="w-16 h-10 rounded-lg object-cover bg-canvas-subtle border border-border/60 shrink-0"
                        onError={(e) => {
                          (e.target as HTMLElement).style.display = 'none';
                        }}
                      />
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <p className="text-xs font-medium text-text-primary truncate flex items-center gap-1.5">
                          <span className="truncate">{m.original_filename}</span>
                          {embedded && m.id === initialAssetId && (
                            <span className="px-1.5 py-0.5 rounded-md bg-indigo-500/15 border border-indigo-500/30 text-indigo-700 dark:text-indigo-300 text-[10px] font-mono shrink-0">
                              Active
                            </span>
                          )}
                        </p>
                        <p className="text-[11px] font-mono tabular-nums text-text-muted">
                          {fmtTime(m.duration_seconds || 0)} · {m.width || 0}×{m.height || 0}
                        </p>
                      </div>
                      <span
                        className={`w-5 h-5 rounded-md flex items-center justify-center shrink-0 transition-colors ${
                          selected
                            ? 'bg-indigo-600 text-white'
                            : 'border border-border bg-surface text-transparent'
                        }`}
                      >
                        <Check className="w-3.5 h-3.5" />
                      </span>
                    </button>
                  );
                })}
              </div>
            )}

            {/* Music & Entity Quick Strip */}
            <div className="pt-3.5 border-t border-border grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-medium text-text-secondary flex items-center gap-1.5 whitespace-nowrap">
                    <Music className="w-3.5 h-3.5 text-text-muted shrink-0" />
                    Music track
                  </span>
                  <div className="flex items-center gap-1">
                    <input
                      ref={musicUploadRef}
                      type="file"
                      accept=".mp3,.wav,.m4a,.flac,.ogg,.aac"
                      className="hidden"
                      onChange={handleUploadMusic}
                    />
                    <button
                      type="button"
                      onClick={() => musicUploadRef.current?.click()}
                      disabled={!activeProjectId || busyAction === 'music_upload'}
                      className="text-[11px] text-text-secondary hover:text-text-primary hover:bg-surface-hover px-2 py-1 rounded-lg border border-border flex items-center gap-1 transition-colors disabled:opacity-50"
                    >
                      <Upload className="w-3 h-3" />
                      Upload
                    </button>
                    <button
                      type="button"
                      onClick={handleExtractMusicFromVideo}
                      disabled={!primaryMediaId || busyAction === 'music_extract'}
                      className="text-[11px] text-text-secondary hover:text-text-primary hover:bg-surface-hover px-2 py-1 rounded-lg border border-border transition-colors disabled:opacity-50"
                    >
                      Extract
                    </button>
                  </div>
                </div>

                <select
                  value={selectedMusicId}
                  onChange={(e) => {
                    const val = e.target.value;
                    setSelectedMusicId(val);
                    if (val && val !== '__auto__') {
                      void handleAnalyzeMusic(val);
                    } else {
                      setMusicAnalysis(null);
                    }
                  }}
                  className="w-full h-8 rounded-lg bg-canvas border border-border px-2.5 text-xs text-text-primary focus:border-border-focus focus:outline-none"
                >
                  <option value="">None (use video audio / optional)</option>
                  <option value="__auto__">Auto (Auto-Attach Best Song)</option>
                  {musicTracks.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.title} ({fmtTime(t.duration_seconds)})
                    </option>
                  ))}
                </select>
                {musicAnalysis && (
                  <p className="text-[11px] font-mono tabular-nums text-text-muted">
                    {Math.round(musicAnalysis.bpm)} BPM · {musicAnalysis.beats.length} beats ·{' '}
                    {musicAnalysis.drops.length} drop(s)
                  </p>
                )}
              </div>

              <div className="space-y-2">
                <span className="text-xs font-medium text-text-secondary flex items-center gap-1.5">
                  <User className="w-3.5 h-3.5 text-text-muted shrink-0" />
                  Detected entities
                  <span className="font-mono text-[11px] tabular-nums text-text-muted">({entities.length})</span>
                </span>
                {entities.length === 0 ? (
                  <p className="text-[11px] text-text-muted">
                    No character clusters indexed yet for the primary clip.
                  </p>
                ) : (
                  <div className="flex flex-wrap gap-1.5 max-h-20 overflow-y-auto">
                    {entities.map((ent) => (
                      <div
                        key={ent.character_key}
                        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-[11px] transition-colors ${
                          characterKey === ent.character_key
                            ? 'bg-indigo-500/12 border-indigo-500/50 text-indigo-700 dark:text-indigo-300'
                            : ent.excluded
                            ? 'opacity-50 bg-canvas border-border text-text-muted'
                            : 'bg-canvas border-border text-text-secondary hover:border-border-focus/60'
                        }`}
                      >
                        {renameTargetKey === ent.character_key ? (
                          <span className="inline-flex items-center gap-1">
                            <input
                              value={renameValue}
                              onChange={(e) => setRenameValue(e.target.value)}
                              className="w-20 bg-surface border border-border rounded px-1.5 py-0.5 text-[11px] text-text-primary"
                              placeholder="Name"
                            />
                            <button
                              type="button"
                              onClick={() => handleEntityAction('rename', ent.character_key, renameValue)}
                              className="text-indigo-600 dark:text-indigo-400 font-medium"
                            >
                              Save
                            </button>
                          </span>
                        ) : (
                          <>
                            <button
                              type="button"
                              onClick={() =>
                                setCharacterKey((prev) =>
                                  prev === ent.character_key ? '' : ent.character_key
                                )
                              }
                            >
                              {ent.display_name} ({ent.appearance_count})
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setRenameTargetKey(ent.character_key);
                                setRenameValue(ent.display_name);
                              }}
                              title="Rename character"
                              className="text-text-muted hover:text-text-primary"
                            >
                              Edit
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                handleEntityAction(
                                  ent.excluded ? 'restore' : 'exclude',
                                  ent.character_key
                                )
                              }
                              title={ent.excluded ? 'Restore' : 'Exclude'}
                              className="text-text-muted hover:text-text-primary"
                            >
                              {ent.excluded ? '+' : '×'}
                            </button>
                          </>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </Card>

          {/* Style Catalog Tab */}
          {studioTab === 'styles' && (
            <Card className="p-4 rounded-2xl bg-surface border border-border space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 pb-3 border-b border-border">
                <div className="flex flex-wrap items-center gap-1">
                  {CATEGORY_TABS.map((cat) => (
                    <button
                      key={cat.id}
                      type="button"
                      onClick={() => setCategoryFilter(cat.id)}
                      className={`h-7 px-2.5 rounded-lg text-xs font-medium transition-colors ${
                        categoryFilter === cat.id
                          ? 'bg-surface-active text-text-primary border border-border'
                          : 'border border-transparent text-text-muted hover:text-text-primary hover:bg-surface-hover'
                      }`}
                    >
                      {cat.label}
                    </button>
                  ))}
                </div>

                <div className="relative w-full sm:w-48 shrink-0">
                  <Search className="w-3.5 h-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-text-muted pointer-events-none" />
                  <input
                    type="text"
                    value={styleQuery}
                    onChange={(e) => setStyleQuery(e.target.value)}
                    placeholder="Filter styles"
                    aria-label="Filter styles"
                    className="w-full h-8 pl-8 pr-7 rounded-lg bg-canvas border border-border text-xs text-text-primary placeholder:text-text-muted focus:border-border-focus focus:outline-none"
                  />
                  {styleQuery && (
                    <button
                      type="button"
                      onClick={() => setStyleQuery('')}
                      aria-label="Clear style filter"
                      className="absolute right-2 top-1/2 -translate-y-1/2 text-text-muted hover:text-text-primary"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  )}
                </div>
              </div>

              {stylesCatalog.length === 0 ? (
                <p className="text-xs text-text-muted py-6 text-center">
                  Loading style presets...
                </p>
              ) : filteredStyles.length === 0 ? (
                <p className="text-xs text-text-muted py-6 text-center">
                  No styles match that filter.
                </p>
              ) : (
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5 max-h-80 overflow-y-auto pr-1 pt-1">
                  {filteredStyles.map((spec) => {
                    const active = spec.id === selectedStyleId;
                    return (
                      <Tooltip
                        key={spec.id}
                        content={spec.description}
                        side="top"
                        className="w-full"
                      >
                        <button
                          type="button"
                          onClick={() => handleSelectStyle(spec)}
                          className={`w-full p-2 rounded-xl border text-left transition-colors space-y-2 ${
                            active
                              ? 'bg-indigo-500/[0.10] border-indigo-500/70 ring-1 ring-indigo-500/30'
                              : 'bg-canvas border-border hover:bg-surface-hover hover:border-border-focus/60'
                          }`}
                        >
                          <StylePreviewThumb style={spec} active={active} />
                          <div className="flex items-center justify-between gap-1.5 px-0.5">
                            <span className="text-xs font-semibold text-text-primary truncate">
                              {spec.name}
                            </span>
                          </div>
                        </button>
                      </Tooltip>
                    );
                  })}
                </div>
              )}

              {currentStyleSpec && (
                <div className="pt-3.5 border-t border-border space-y-3.5">
                  {/* Stackable Modifiers */}
                  {modifierSpecs.length > 0 && (
                    <div className="space-y-2">
                      <span className="text-xs font-medium text-text-secondary flex items-center gap-1.5">
                        <Layers className="w-3.5 h-3.5 text-text-muted shrink-0" />
                        Compatible stackable modifiers
                      </span>
                      <div className="flex flex-wrap gap-1.5">
                        {modifierSpecs.map((m) => {
                          const on = selectedModifiers.includes(m.id);
                          return (
                            <button
                              key={m.id}
                              type="button"
                              onClick={() => toggleModifier(m.id)}
                              className={`h-7 px-2.5 rounded-lg border text-xs font-medium transition-colors ${
                                on
                                  ? 'bg-indigo-500/15 border-indigo-500/45 text-indigo-700 dark:text-indigo-300'
                                  : 'bg-canvas border-border text-text-secondary hover:text-text-primary hover:bg-surface-hover'
                              }`}
                            >
                              + {m.name}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {/* Contextual Style Controls */}
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
                    {(currentStyleSpec.id === 'multi_clip_storytelling' ||
                      currentStyleSpec.id === 'character_edit' ||
                      currentStyleSpec.id === 'emotional_montage') && (
                      <label className="space-y-1">
                        <span className="text-text-secondary block">Theme</span>
                        <select
                          value={theme}
                          onChange={(e) => setTheme(e.target.value)}
                          className="w-full h-8 rounded-lg bg-canvas border border-border px-2.5 text-xs text-text-primary focus:border-border-focus focus:outline-none"
                        >
                          <option value="">Auto</option>
                          {(currentStyleSpec.id === 'multi_clip_storytelling'
                            ? STORY_THEMES
                            : currentStyleSpec.id === 'character_edit'
                            ? CHARACTER_THEMES
                            : EMOTIONAL_THEMES
                          ).map((t) => (
                            <option key={t} value={t}>
                              {humanizeToken(t)}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}

                    {currentStyleSpec.id === 'moment_highlight' && (
                      <label className="space-y-1">
                        <span className="text-text-secondary block">Highlight category</span>
                        <select
                          value={highlightCategory}
                          onChange={(e) => setHighlightCategory(e.target.value)}
                          className="w-full h-8 rounded-lg bg-canvas border border-border px-2.5 text-xs text-text-primary focus:border-border-focus focus:outline-none"
                        >
                          {HIGHLIGHT_CATEGORIES.map((c) => (
                            <option key={c} value={c}>
                              {humanizeToken(c)}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}

                    {(currentStyleSpec.id === 'cinematic_mood' ||
                      currentStyleSpec.id === 'travel_aesthetic' ||
                      selectedModifiers.includes('cinematic_mood')) && (
                      <label className="space-y-1">
                        <span className="text-text-secondary block">Mood color grade</span>
                        <select
                          value={moodPreset}
                          onChange={(e) => setMoodPreset(e.target.value)}
                          className="w-full h-8 rounded-lg bg-canvas border border-border px-2.5 text-xs text-text-primary focus:border-border-focus focus:outline-none"
                        >
                          {MOOD_PRESETS.map((mp) => (
                            <option key={mp} value={mp}>
                              {humanizeToken(mp)}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}

                    {currentStyleSpec.id === 'parallel_comparison' && (
                      <label className="space-y-1">
                        <span className="text-text-secondary block">Split layout</span>
                        <select
                          value={layoutMode}
                          onChange={(e) => setLayoutMode(e.target.value)}
                          className="w-full h-8 rounded-lg bg-canvas border border-border px-2.5 text-xs text-text-primary focus:border-border-focus focus:outline-none"
                        >
                          <option value="split_vertical">Top / bottom split</option>
                          <option value="side_by_side">Side by side</option>
                          <option value="pip">Picture in picture</option>
                          <option value="sequential">Before / after sequential</option>
                        </select>
                      </label>
                    )}

                    <label className="space-y-1">
                      <span className="text-text-secondary block">Cut density</span>
                      <select
                        value={cutDensity}
                        onChange={(e) => setCutDensity(e.target.value as 'low' | 'medium' | 'high')}
                        className="w-full h-8 rounded-lg bg-canvas border border-border px-2.5 text-xs text-text-primary focus:border-border-focus focus:outline-none"
                      >
                        <option value="low">Slow / breathing</option>
                        <option value="medium">Balanced</option>
                        <option value="high">Fast cuts</option>
                      </select>
                    </label>

                    {(currentStyleSpec.id === 'typography_based' ||
                      currentStyleSpec.id === 'trailer_teaser' ||
                      selectedModifiers.includes('typography_based')) && (
                      <label className="space-y-1 sm:col-span-2">
                        <span className="text-text-secondary block">Optional opening hook text</span>
                        <input
                          value={hookText}
                          onChange={(e) => setHookText(e.target.value)}
                          placeholder="Leave blank for none"
                          className="w-full h-8 rounded-lg bg-canvas border border-border px-2.5 text-xs text-text-primary placeholder:text-text-muted focus:border-border-focus focus:outline-none"
                        />
                      </label>
                    )}
                  </div>

                  {/* Style 13 / 14 Conditional AI Voice & Avatar Presenter Setup Card */}
                  {(currentStyleSpec.requires_tts || currentStyleSpec.requires_avatar) && (
                    <div
                      className={`p-3.5 rounded-xl bg-canvas-subtle border space-y-3 ${
                        currentStyleSpec.requires_avatar
                          ? 'border-indigo-500/40'
                          : 'border-sky-500/40'
                      }`}
                      data-testid={
                        currentStyleSpec.requires_avatar
                          ? 'studio-conditional-avatar-card'
                          : 'studio-conditional-voice-card'
                      }
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                        <span className="font-semibold text-text-primary flex items-center gap-1.5">
                          {currentStyleSpec.requires_avatar ? (
                            <User className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400 shrink-0" />
                          ) : (
                            <Mic className="w-3.5 h-3.5 text-sky-600 dark:text-sky-400 shrink-0" />
                          )}
                          {currentStyleSpec.requires_avatar
                            ? 'Avatar Presenter & Face Commentary Setup'
                            : 'AI Voice & Script Commentary Setup'}
                        </span>
                        <div className="flex flex-wrap items-center gap-1.5 text-[10px] font-mono">
                          {currentStyleSpec.requires_avatar && (
                            <button
                              type="button"
                              data-testid="studio-toggle-avatar-enabled"
                              aria-pressed={avatarEnabled}
                              onClick={() => setAvatarEnabled((prev) => !prev)}
                              className={`px-2.5 py-0.5 rounded-full font-sans font-medium border transition-colors cursor-pointer ${
                                avatarEnabled
                                  ? 'bg-indigo-500/15 border-indigo-500/50 text-indigo-700 dark:text-indigo-200'
                                  : 'bg-surface border-border text-text-secondary'
                              }`}
                            >
                              {avatarEnabled ? 'AI Avatar: ON' : 'AI Avatar: OFF'}
                            </button>
                          )}
                          <span className="text-emerald-700 dark:text-emerald-300 tabular-nums">
                            {ttsProviders.filter((p) => p.availability_status === 'available_verified').length}{' '}
                            ready engine(s)
                          </span>
                          <span className="text-text-muted px-1.5 py-0.5 rounded-md bg-surface border border-border">
                            {currentStyleSpec.requires_avatar ? 'Custom Face/Voice: ZE-13.2–4' : 'Ref Voice: ZE-13.4'}
                          </span>
                        </div>
                      </div>

                      <textarea
                        rows={2}
                        value={scriptText}
                        onChange={(e) => setScriptText(e.target.value)}
                        placeholder="Optional narration script (auto-generated from scenes if blank)"
                        className="w-full rounded-lg bg-surface border border-border p-2.5 text-xs text-text-primary placeholder:text-text-muted focus:border-border-focus focus:outline-none"
                      />

                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs">
                        <label className="space-y-1">
                          <span className="text-text-secondary block">Delivery</span>
                          <select
                            value={deliveryStyle}
                            onChange={(e) => setDeliveryStyle(e.target.value)}
                            className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-text-primary focus:border-border-focus focus:outline-none"
                          >
                            <option value="storytelling">Storytelling</option>
                            <option value="dramatic">Dramatic</option>
                            <option value="conversational">Conversational</option>
                            <option value="explanatory">Explanatory</option>
                            <option value="hype">Energetic</option>
                          </select>
                        </label>
                        {currentStyleSpec.requires_avatar && avatarEnabled && (
                          <>
                            <label className="space-y-1">
                              <span className="text-text-secondary block">Presenter preset</span>
                              <select
                                value={presenterId}
                                onChange={(e) => setPresenterId(e.target.value)}
                                className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-text-primary focus:border-border-focus focus:outline-none"
                              >
                                {presenterPresets.map((ap) => (
                                  <option key={ap.presenter_id} value={ap.presenter_id}>
                                    {`${ap.name} — ${
                                      (ap.gender || (ap.presenter_id === 'alex_studio' ? 'male' : 'female')) === 'male'
                                        ? 'Male'
                                        : 'Female'
                                    } · ${
                                      kokoroReady === true
                                        ? 'Kokoro Neural'
                                        : kokoroReady === false
                                        ? 'SAPI Fallback (Robotic)'
                                        : ap.role || 'Host'
                                    }`}
                                  </option>
                                ))}
                              </select>
                            </label>
                            <label className="space-y-1">
                              <span className="text-text-secondary block">Presenter layout</span>
                              <select
                                value={presenterLayout}
                                onChange={(e) => setPresenterLayout(e.target.value)}
                                className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-text-primary focus:border-border-focus focus:outline-none"
                              >
                                <option value="pip_br">Compact corner (bottom-right)</option>
                                <option value="pip_bl">Compact corner (bottom-left)</option>
                                <option value="pip_tr">Compact corner (top-right)</option>
                                <option value="pip_tl">Compact corner (top-left)</option>
                                <option value="split_50_50">50/50 split</option>
                                <option value="side_by_side">Side by side</option>
                                <option value="fullscreen_intro">Fullscreen intro</option>
                                <option value="fullscreen">Fullscreen presenter</option>
                              </select>
                            </label>
                          </>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </Card>
          )}

          {/* Custom Prompt (Style 25) Tab */}
          {studioTab === 'prompt' && (
            <Card className="p-4 rounded-2xl bg-surface border border-border space-y-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Wand2 className="w-4 h-4 text-text-muted shrink-0" />
                  <h3 className="text-xs font-semibold text-text-primary">
                    Custom prompt instruction (Style 25)
                  </h3>
                </div>
                <span className="text-[11px] font-mono text-text-muted">Subtitles stay OFF unless requested</span>
              </div>

              <textarea
                rows={4}
                value={promptText}
                onChange={(e) => setPromptText(e.target.value)}
                placeholder="Describe mood, pacing, focus character, duration, music sync, or captions opt-in (e.g., 25s fast dark noir action compilation with velocity slow mo)"
                className="w-full rounded-xl bg-canvas border border-border p-3 text-xs text-text-primary placeholder:text-text-muted focus:border-border-focus focus:outline-none"
                data-testid="custom-prompt-textarea"
              />

              <div className="flex flex-wrap gap-1.5">
                {[
                  '20s fast cut dark noir action edit with speed ramps',
                  '35s emotional betrayal story with warm cinematic grade',
                  '30s educational explainer keeping original voiceover',
                ].map((sample) => (
                  <button
                    key={sample}
                    type="button"
                    onClick={() => setPromptText(sample)}
                    className="px-2.5 py-1 rounded-lg bg-canvas-subtle border border-border text-[11px] text-text-secondary hover:text-text-primary hover:bg-surface-hover transition-colors"
                  >
                    {sample}
                  </button>
                ))}
              </div>

              <div className="flex flex-wrap items-center gap-2 pt-1">
                <Button
                  size="sm"
                  variant="outline"
                  onClick={handlePreviewPrompt}
                  isLoading={busyAction === 'preview_prompt'}
                  leftIcon={<Sliders className="w-3.5 h-3.5" />}
                  data-testid="preview-prompt-btn"
                >
                  Interpret Prompt
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={openSavePresetBox}
                  leftIcon={<Bookmark className="w-3.5 h-3.5" />}
                >
                  Save as Preset
                </Button>
              </div>

              {promptPreview && (
                <div
                  className="p-3.5 rounded-xl bg-canvas-subtle border border-border text-xs space-y-1.5"
                  data-testid="prompt-preview-result"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-text-muted">Routed style:</span>
                    <span className="font-mono font-medium text-text-primary">
                      {humanizeToken(promptPreview.resolved_delegate_style_id)}
                    </span>
                    {promptPreview.mood_preset && (
                      <Badge variant="default">{humanizeToken(promptPreview.mood_preset)}</Badge>
                    )}
                    <Badge variant={promptPreview.subtitles_enabled ? 'info' : 'default'}>
                      {promptPreview.subtitles_enabled ? 'Captions ON' : 'Captions OFF'}
                    </Badge>
                    <span className="font-mono tabular-nums text-text-muted">{promptPreview.target_duration_sec}s</span>
                  </div>
                  <p className="text-[11px] text-text-secondary">{promptPreview.explanation}</p>
                </div>
              )}
            </Card>
          )}

          {/* Saved Presets Tab */}
          {studioTab === 'presets' && (
            <Card className="p-4 rounded-2xl bg-surface border border-border space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-xs font-semibold text-text-primary">Saved recipes &amp; prompt presets</h3>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={openSavePresetBox}
                  leftIcon={<Bookmark className="w-3.5 h-3.5" />}
                >
                  Save Current
                </Button>
              </div>

              {presets.length === 0 ? (
                <p className="text-xs text-text-muted py-6 text-center">
                  No saved presets yet. Configure a style or prompt and save it as a reusable preset.
                </p>
              ) : (
                <div className="space-y-2 max-h-80 overflow-y-auto pr-1">
                  {presets.map((p) => (
                    <div
                      key={p.id}
                      className="p-3 rounded-xl bg-canvas border border-border hover:border-border-focus/60 flex items-center justify-between gap-3 transition-colors"
                    >
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <button
                            type="button"
                            onClick={async () => {
                              const upd = await updateCreativePreset(p.id, { is_favorite: !p.is_favorite });
                              setPresets((prev) => prev.map((x) => (x.id === p.id ? upd : x)));
                            }}
                            title="Toggle favorite"
                            className="text-text-muted hover:text-amber-500 transition-colors"
                          >
                            <Star
                              className={`w-3.5 h-3.5 ${p.is_favorite ? 'fill-amber-400 text-amber-400' : ''}`}
                            />
                          </button>
                          <span className="text-xs font-medium text-text-primary truncate">{p.name}</span>
                          <span className="text-[11px] font-mono tabular-nums text-text-muted shrink-0">
                            {humanizeToken(p.primary_style_id)} · {p.use_count}{' '}
                            {p.use_count === 1 ? 'use' : 'uses'}
                          </span>
                        </div>
                        {p.prompt_text && (
                          <p className="text-[11px] text-text-muted truncate pl-5">{p.prompt_text}</p>
                        )}
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <Button
                          size="sm"
                          variant="primary"
                          onClick={() => void handleApplyPreset(p)}
                          isLoading={busyAction === `apply_${p.id}`}
                        >
                          Apply
                        </Button>
                        <button
                          type="button"
                          onClick={async () => {
                            await deleteCreativePreset(p.id);
                            setPresets((prev) => prev.filter((x) => x.id !== p.id));
                          }}
                          className="p-1.5 rounded-lg text-text-muted hover:text-red-500 hover:bg-red-500/10 transition-colors"
                          title="Delete preset"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          )}

          {/* Saved Project Plans Tab */}
          {studioTab === 'plans' && (
            <Card className="p-4 rounded-2xl bg-surface border border-border space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-text-primary">Saved creative editing plans</h3>
                <span className="text-[11px] font-mono tabular-nums text-text-muted">{projectPlans.length} saved</span>
              </div>
              {projectPlans.length === 0 ? (
                <p className="text-xs text-text-muted py-6 text-center">
                  No plans generated in this project yet.
                </p>
              ) : (
                <div className="space-y-2 max-h-80 overflow-y-auto pr-1">
                  {projectPlans.map((pl) => (
                    <div
                      key={pl.id}
                      className="p-3 rounded-xl bg-canvas border border-border hover:border-border-focus/60 flex items-center justify-between gap-3 transition-colors"
                    >
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <p className="text-xs font-medium text-text-primary truncate">{pl.title}</p>
                        <p className="text-[11px] font-mono tabular-nums text-text-muted">
                          {pl.style.primary_style_name} · {pl.segments.length} segs · {fmtTime(pl.total_duration_seconds)}
                        </p>
                      </div>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => {
                          setActiveResponse({ plan: pl, warnings: [] });
                          setActiveSegIndex(0);
                        }}
                      >
                        Load Preview
                      </Button>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          )}

          {/* Active Configuration Dock & Primary Generate Action */}
          <Card className="p-4 rounded-2xl bg-surface border border-border space-y-3">
            {showSavePresetBox && (
              <div className="flex flex-wrap items-center gap-2 pb-3 border-b border-border">
                <input
                  ref={presetInputRef}
                  value={presetSaveName}
                  onChange={(e) => setPresetSaveName(e.target.value)}
                  placeholder="Preset name (e.g., Dark Action Beat Sync)"
                  className="flex-1 min-w-[180px] h-8 rounded-lg bg-canvas border border-border px-2.5 text-xs text-text-primary placeholder:text-text-muted focus:border-border-focus focus:outline-none"
                  data-testid="preset-name-input"
                />
                <Button
                  size="sm"
                  variant="outline"
                  onClick={handleSavePreset}
                  isLoading={busyAction === 'save_preset'}
                  data-testid="confirm-save-preset-btn"
                >
                  Save Preset
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setShowSavePresetBox(false)}
                >
                  Cancel
                </Button>
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0 space-y-1">
                <div className="text-xs text-text-primary font-semibold truncate">
                  {studioTab === 'prompt' ? 'Custom Prompt-Driven Edit' : currentStyleSpec?.name || selectedStyleId}
                  {selectedModifiers.length > 0 && (
                    <span className="font-normal text-text-secondary">
                      {' '}
                      + {selectedModifiers.map(humanizeToken).join(', ')}
                    </span>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-1.5 text-[10px] font-mono tabular-nums text-text-muted">
                  <span className="px-1.5 py-0.5 rounded bg-canvas-subtle border border-border">{aspectKey}</span>
                  <span className="px-1.5 py-0.5 rounded bg-canvas-subtle border border-border">{targetDurationSec}s target</span>
                  <span className="px-1.5 py-0.5 rounded bg-canvas-subtle border border-border">
                    {subtitlesEnabled ? 'Captions ON' : 'Captions OFF'}
                  </span>
                </div>
              </div>

              <div className="flex items-center gap-2 shrink-0">
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => (showSavePresetBox ? setShowSavePresetBox(false) : openSavePresetBox())}
                  leftIcon={<Bookmark className="w-3.5 h-3.5" />}
                >
                  Save Recipe
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  onClick={handleGenerateSequence}
                  isLoading={busyAction === 'generate'}
                  leftIcon={<Sparkles className="w-3.5 h-3.5" />}
                  data-testid="generate-creative-sequence-btn"
                >
                  Generate Editable Sequence
                </Button>
              </div>
            </div>
          </Card>
        </div>

        {/* Right Column: Live Pre-Render Sequence Preview & Recoverable Render */}
        <div className="lg:col-span-5 min-w-0 space-y-5 lg:sticky lg:top-4">
          <Card className="p-4 rounded-2xl bg-surface border border-border space-y-4">
            <div className="flex items-center justify-between gap-2 border-b border-border pb-3">
              <div className="min-w-0">
                <h3 className="text-xs font-semibold text-text-primary">Pre-render sequence preview</h3>
                <p className="text-[11px] font-mono tabular-nums text-text-muted mt-0.5 truncate">
                  {activePlan
                    ? `${activePlan.segments.length} segments · ${fmtTime(activePlan.total_duration_seconds)}`
                    : 'Compile any style to preview segments'}
                </p>
              </div>

              {activePlan?.timeline_id && onOpenTimeline && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => onOpenTimeline(activePlan.project_id)}
                  className="shrink-0"
                >
                  Open Timeline Editor
                </Button>
              )}
            </div>

            {activePlan && currentPreviewSeg ? (
              <>
                <div
                  className={`relative bg-black rounded-xl border border-border overflow-hidden flex items-center justify-center ${
                    aspectKey === '9:16'
                      ? 'aspect-[9/16] max-h-[420px] mx-auto'
                      : aspectKey === '1:1'
                      ? 'aspect-square max-h-[380px] mx-auto'
                      : 'aspect-video w-full'
                  }`}
                >
                  <video
                    ref={previewVideoRef}
                    src={getStreamMediaUrl(currentPreviewSeg.source_media_id)}
                    onTimeUpdate={handlePreviewTimeUpdate}
                    onPlay={() => setIsPreviewPlaying(true)}
                    onPause={() => setIsPreviewPlaying(false)}
                    playsInline
                    className="w-full h-full object-contain"
                    style={{ filter: previewCssFilter }}
                    data-testid="creative-preview-video"
                  />
                  <div className="absolute bottom-2.5 left-2.5 right-2.5 flex items-center justify-between bg-black/80 border border-white/10 rounded-lg px-2.5 py-1.5 text-[11px] font-mono tabular-nums text-white">
                    <button
                      type="button"
                      onClick={togglePreviewPlay}
                      className="flex items-center gap-1.5 hover:text-indigo-300 transition-colors"
                    >
                      {isPreviewPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
                      <span>{isPreviewPlaying ? 'Pause' : 'Play Seq'}</span>
                    </button>
                    <span className="truncate ml-2">
                      Seg {activeSegIndex + 1}/{activeSegments.length} · {fmtTime(currentPreviewSeg.source_in)}→
                      {fmtTime(currentPreviewSeg.source_out)}
                    </span>
                  </div>
                </div>

                {/* Style & Signal Summary (2x2 Grid) */}
                <div className="grid grid-cols-2 gap-2.5 text-[11px]">
                  <div className="p-2.5 rounded-xl bg-canvas-subtle border border-border min-w-0">
                    <span className="text-[10px] text-text-muted block">Style</span>
                    <span className="text-text-primary font-medium truncate block">
                      {activePlan.style.primary_style_name}
                    </span>
                  </div>
                  <div className="p-2.5 rounded-xl bg-canvas-subtle border border-border min-w-0">
                    <span className="text-[10px] text-text-muted block">Subtitles</span>
                    <span className="font-mono text-text-primary block">
                      {activePlan.style.subtitles_enabled ? 'ON' : 'OFF (default)'}
                    </span>
                  </div>
                  <div className="p-2.5 rounded-xl bg-canvas-subtle border border-border min-w-0">
                    <span className="text-[10px] text-text-muted block">Pacing</span>
                    <span className="font-mono text-text-primary capitalize block">
                      {activePlan.style.pacing}
                    </span>
                  </div>
                  <div className="p-2.5 rounded-xl bg-canvas-subtle border border-border min-w-0">
                    <span className="text-[10px] text-text-muted block">Layers</span>
                    <span className="font-mono tabular-nums text-text-primary truncate block">
                      {activePlan.voiceover_clips.length} VO · {activePlan.sfx_events.length} SFX ·{' '}
                      {activePlan.text_overlays.length} Text
                    </span>
                  </div>
                </div>

                {/* Segment Storyboard List */}
                <div className="space-y-1.5 max-h-56 overflow-y-auto pr-1">
                  {activeSegments.map((seg, idx) => (
                    <button
                      key={`${seg.source_media_id}_${idx}`}
                      type="button"
                      onClick={() => {
                        setActiveSegIndex(idx);
                        setIsPreviewPlaying(false);
                      }}
                      className={`w-full px-2.5 py-2 rounded-lg border text-left flex items-center justify-between gap-2 text-xs transition-colors ${
                        idx === activeSegIndex
                          ? 'bg-indigo-500/[0.08] border-indigo-500/50 text-text-primary'
                          : 'bg-canvas border-border text-text-secondary hover:bg-surface-hover hover:text-text-primary'
                      }`}
                    >
                      <div className="min-w-0 flex-1 flex items-center gap-2">
                        <span className="text-[10px] font-mono tabular-nums text-text-muted shrink-0">
                          #{idx + 1}
                        </span>
                        <span className="truncate font-medium">{seg.label}</span>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0 font-mono tabular-nums text-[10px] text-text-muted">
                        {seg.transition_in && (
                          <span className="px-1.5 py-0.5 rounded bg-canvas-subtle border border-border">
                            {seg.transition_in}
                          </span>
                        )}
                        {seg.speed_segments?.length > 0 && (
                          <span className="px-1.5 py-0.5 rounded bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 border border-indigo-500/25">
                            ramp
                          </span>
                        )}
                        <span>
                          {seg.source_in.toFixed(1)}–{seg.source_out.toFixed(1)}s
                        </span>
                      </div>
                    </button>
                  ))}
                </div>

                {/* Final Render & Recovery Controls */}
                <div className="pt-3.5 border-t border-border space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <Button
                      variant="primary"
                      size="sm"
                      onClick={handleRenderFinalVideo}
                      isLoading={busyAction === 'render' || renderJob?.status === 'running' || renderJob?.status === 'queued'}
                      disabled={!activePlan.timeline_id}
                      leftIcon={<Download className="w-3.5 h-3.5" />}
                      data-testid="render-final-mp4-btn"
                    >
                      Render Final MP4
                    </Button>

                    {onOpenProcessQueue && (
                      <Button size="sm" variant="ghost" onClick={onOpenProcessQueue}>
                        View Process Queue
                      </Button>
                    )}
                  </div>

                  {renderJob && (
                    <div
                      className="p-3.5 rounded-xl bg-canvas-subtle border border-border text-xs space-y-2.5"
                      data-testid="studio-render-job-card"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-[11px] text-text-secondary truncate">{renderJob.id}</span>
                        <Badge
                          variant={
                            renderJob.status === 'completed'
                              ? 'success'
                              : renderJob.status === 'failed' || renderJob.status === 'interrupted'
                              ? 'danger'
                              : 'info'
                          }
                        >
                          {renderJob.status}
                        </Badge>
                      </div>

                      {(renderJob.status === 'running' || renderJob.status === 'queued') && (
                        <div className="space-y-1.5">
                          <div className="h-1.5 w-full rounded-full bg-surface-active overflow-hidden">
                            <div
                              className="h-full bg-indigo-500 rounded-full transition-[width] duration-300"
                              style={{ width: `${Math.max(5, renderJob.progress_pct || 0)}%` }}
                            />
                          </div>
                          <p className="text-[11px] font-mono tabular-nums text-text-muted flex items-center gap-1.5">
                            <Loader2 className="w-3 h-3 animate-spin shrink-0" />
                            <span>
                              {renderJob.current_stage || 'rendering'} ({Math.round(renderJob.progress_pct || 0)}%)
                            </span>
                          </p>
                        </div>
                      )}

                      {(renderJob.status === 'failed' || renderJob.status === 'interrupted') && (
                        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                          <span className="text-[11px] text-red-700 dark:text-red-300 truncate flex-1">
                            {renderJob.error_message || 'Render interrupted — checkpoint preserved'}
                          </span>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={handleRecoverRenderJob}
                            isLoading={busyAction === 'recover_job'}
                            leftIcon={<RotateCcw className="w-3.5 h-3.5" />}
                            data-testid="recover-render-job-btn"
                          >
                            Recover &amp; Retry
                          </Button>
                        </div>
                      )}

                      {renderJob.status === 'completed' && renderedExportId && (
                        <div className="space-y-2 pt-1">
                          <video
                            src={getExportVideoUrl(activeProjectId, renderedExportId)}
                            controls
                            playsInline
                            className="w-full max-h-56 rounded-lg bg-black border border-border"
                            data-testid="rendered-mp4-player"
                          />
                          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                            <span className="text-emerald-700 dark:text-emerald-400 font-medium">
                              Rendered export verified and ready
                            </span>
                            <div className="flex items-center gap-3">
                              {onOpenGeneratedVideos && (
                                <button
                                  type="button"
                                  onClick={onOpenGeneratedVideos}
                                  className="text-indigo-700 dark:text-indigo-300 hover:underline font-medium"
                                >
                                  Open Generated Videos
                                </button>
                              )}
                              <a
                                href={getExportDownloadUrl(activeProjectId, renderedExportId)}
                                className="text-indigo-700 dark:text-indigo-300 hover:underline font-mono"
                              >
                                Download MP4
                              </a>
                            </div>
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </>
            ) : (
              <div className="py-14 px-4 rounded-xl bg-canvas-subtle border border-dashed border-border text-center text-xs text-text-muted space-y-2">
                <Film className="w-7 h-7 mx-auto opacity-45" />
                <p className="max-w-xs mx-auto leading-relaxed">
                  Select source footage and a creative style or custom prompt, then compile an editable sequence.
                </p>
              </div>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
};

export default CreativeStudioView;
