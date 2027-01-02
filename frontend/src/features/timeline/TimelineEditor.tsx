import React, { useState, useEffect, useRef, useMemo } from 'react';
import { confirmDialog, promptDialog } from '../../components/system/FeedbackDialog';
import {
  Play,
  Pause,
  Scissors,
  Trash2,
  Copy,
  Type,
  Undo2,
  Redo2,
  ZoomIn,
  ZoomOut,
  Film,
  Volume2,
  VolumeX,
  Eye,
  EyeOff,
  Lock,
  Unlock,
  Plus,
  Send,
  Sparkles,
  AlertTriangle,
  Clock,
  Layers,
  Sliders,
  Download,
  FileVideo,
  History,
  RotateCcw,
  X,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  AlertCircle,
  ShieldCheck,
  Link2,
  Unlink,
  Captions,
  FileText,
  Zap,
  Palette,
} from 'lucide-react';

import {
  fetchTimeline,
  addTimelineTrack,
  updateTimelineTrack,
  deleteTimelineTrack,
  insertTimelineClip,
  trimTimelineClip,
  splitTimelineClip,
  deleteTimelineClip,
  duplicateTimelineClip,
  updateTimelineClipProps,
  addTimelineTextOverlay,
  fetchCaptionPresets,
  generateTimelineCaptions,
  mergeTimelineCaptions,
  getExportCaptionSidecarUrl,
  fetchTimelineHistory,
  undoTimeline,
  redoTimeline,
  fetchAIConversation,
  sendAIMessage,
  approveAIPlan,
  rejectAIPlan,
  fetchAIPlans,
  restoreAIPlan,
  renderTimeline,
  fetchProjectMedia,
  addCandidateToTimeline,
  addCandidatesBatchToTimeline,
  reorderTimelineClips,
  validateTimelineSequence,
  fetchProjectHighlights,
  fetchMediaHighlights,
  linkTimelineClips,
  unlinkTimelineClip,
  rippleDeleteTimelineClip,
  fetchAudioWaveform,
  createTimelineTransition,
  updateTimelineTransition,
  deleteTimelineTransition,
  fetchVideoEffectPresets,
  fetchSupportedTransitions,
  addTimelineKeyframe,
  updateTimelineKeyframe,
  deleteTimelineKeyframe,
  setTimelineSpeedCurve,
  clearTimelineSpeedCurve,
  applyTimelineMotionPreset,
  fetchMotionGraphicsPresets,
} from '../../services/apiClient';

import {
  TimelineRecord,
  TimelineTrack,
  TimelineClip,
  AIConversation,
  AIEditingPlan,
  TrackType,
  TimelineValidationResult,
  CaptionPreset,
  CaptionAnimationPreset,
  TransitionType,
  TransitionAlignment,
  VideoProps,
  TimelineTransition,
  VideoEffectPreset,
  SupportedTransitionPreset,
  KeyframeEasing,
  TransformKeyframe,
  MotionGraphicsPreset,
} from '../../types/timeline';
import { CandidateItem } from '../../types/highlights';
import { useToast } from '../../components/system/ToastNotificationCenter';

import { ProjectItem, MediaAssetItem } from '../../types/projects';

const AudioWaveformCanvas: React.FC<{
  mediaAssetId?: string | null;
  projectId?: string;
  duration: number;
  sourceIn: number;
  sourceOut: number;
  width: number;
  height: number;
  volume?: number;
  color?: string;
}> = ({ mediaAssetId, projectId, sourceIn, sourceOut, width, height, volume = 1.0, color = 'rgba(52, 211, 153, 0.45)' }) => {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [peaks, setPeaks] = useState<number[] | null>(null);

  useEffect(() => {
    if (!mediaAssetId) return;
    let isMounted = true;
    fetchAudioWaveform(mediaAssetId, projectId, 100)
      .then((res) => {
        if (isMounted && res.peaks && res.peaks.length > 0) {
          setPeaks(res.peaks);
        }
      })
      .catch(() => {});
    return () => {
      isMounted = false;
    };
  }, [mediaAssetId, projectId]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !peaks || peaks.length === 0 || width <= 0 || height <= 0) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = color;

    const totalPeaks = peaks.length;
    const startIdx = Math.max(0, Math.floor(sourceIn * 100));
    const endIdx = Math.min(totalPeaks, Math.ceil(sourceOut * 100));
    const sliceCount = Math.max(1, endIdx - startIdx);

    const midY = height / 2;
    const barWidth = 2;
    const step = 3;
    const numBars = Math.floor(width / step);

    for (let i = 0; i < numBars; i++) {
      const frac = i / numBars;
      const peakIdx = Math.min(totalPeaks - 1, Math.floor(startIdx + frac * sliceCount));
      const rawAmp = peaks[peakIdx] || 0.0;
      const amp = Math.min(1.0, rawAmp * Math.min(2.0, volume));
      const barHeight = Math.max(2, amp * (height * 0.85));

      const x = i * step;
      const y = midY - barHeight / 2;
      ctx.fillRect(x, y, barWidth, barHeight);
    }
  }, [peaks, sourceIn, sourceOut, width, height, volume, color]);

  if (!mediaAssetId || !peaks || peaks.length === 0) return null;

  return (
    <canvas
      ref={canvasRef}
      width={Math.max(10, Math.round(width))}
      height={Math.max(10, Math.round(height))}
      className="absolute inset-0 pointer-events-none opacity-75"
      data-testid="audio-waveform-canvas"
    />
  );
};

interface TimelineEditorProps {
  currentProject: ProjectItem | null;
}

export const TimelineEditor: React.FC<TimelineEditorProps> = ({ currentProject }) => {
  const [timeline, setTimeline] = useState<TimelineRecord | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  // Playback & Selection
  const [playheadTime, setPlayheadTime] = useState<number>(0.0);
  const [isPlaying, setIsPlaying] = useState<boolean>(false);
  const [selectedClipId, setSelectedClipId] = useState<string | null>(null);
  const [selectedTrackId, setSelectedTrackId] = useState<string | null>(null);
  const [aspectRatio, setAspectRatio] = useState<'9:16' | '16:9'>('9:16');
  const [zoomLevel, setZoomLevel] = useState<number>(50); // pixels per second
  const [snapping, setSnapping] = useState<boolean>(true);
  const [rippleMode, setRippleMode] = useState<boolean>(false);

  // History / Undo / Redo
  const [canUndo, setCanUndo] = useState<boolean>(false);
  const [canRedo, setCanRedo] = useState<boolean>(false);

  // AI Assistant
  const [activeTab, setActiveTab] = useState<'inspector' | 'ai'>('inspector');
  const [aiConversation, setAiConversation] = useState<AIConversation | null>(null);
  const [aiInput, setAiInput] = useState<string>('');
  const [aiLoading, setAiLoading] = useState<boolean>(false);
  const [plans, setPlans] = useState<AIEditingPlan[]>([]);
  const [showVersionDrawer, setShowVersionDrawer] = useState<boolean>(false);
  const [restoringPlanId, setRestoringPlanId] = useState<string | null>(null);
  const toast = useToast();

  // Media picker modal
  const [mediaAssets, setMediaAssets] = useState<MediaAssetItem[]>([]);
  const [showMediaModal, setShowMediaModal] = useState<boolean>(false);
  const [targetTrackForAdd, setTargetTrackForAdd] = useState<string | null>(null);

  // Render modal
  const [renderStatus, setRenderStatus] = useState<string | null>(null);

  // Captions & Subtitle Styler State
  const [captionPresets, setCaptionPresets] = useState<CaptionPreset[]>([]);
  const [selectedPresetId, setSelectedPresetId] = useState<string>('preset_tiktok_gold');
  const [captionMaxWords, setCaptionMaxWords] = useState<number>(4);
  const [selectedMediaForCaptions, setSelectedMediaForCaptions] = useState<string>('');
  const [isGeneratingCaptions, setIsGeneratingCaptions] = useState<boolean>(false);
  const [showCaptionsModal, setShowCaptionsModal] = useState<boolean>(false);

  // Transitions & Visual Effects State (P3.3)
  const [videoEffectPresets, setVideoEffectPresets] = useState<VideoEffectPreset[]>([]);
  const [supportedTransitions, setSupportedTransitions] = useState<SupportedTransitionPreset[]>([]);
  const [showTransitionModal, setShowTransitionModal] = useState<boolean>(false);
  const [activeTransitionPair, setActiveTransitionPair] = useState<{
    fromClip: TimelineClip;
    toClip: TimelineClip;
    existingTransition?: TimelineTransition;
  } | null>(null);
  const [transitionType, setTransitionType] = useState<TransitionType>('dissolve');
  const [transitionDuration, setTransitionDuration] = useState<number>(1.0);
  const [transitionAlignment, setTransitionAlignment] = useState<TransitionAlignment>('center');
  const [savingTransition, setSavingTransition] = useState<boolean>(false);
  const [transitionError, setTransitionError] = useState<string | null>(null);

  // Motion Graphics & Keyframing State (P3.4)
  const [motionPresets, setMotionPresets] = useState<MotionGraphicsPreset[]>([]);
  const [selectedKeyframeId, setSelectedKeyframeId] = useState<string | null>(null);
  const [speedRampPreset, setSpeedRampPreset] = useState<string>('hero');
  const [selectedMotionPresetId, setSelectedMotionPresetId] = useState<string>('mg_preset_lower_third_minimal');
  const [motionTitle, setMotionTitle] = useState<string>('');
  const [motionSubtitle, setMotionSubtitle] = useState<string>('');

  const timelineContainerRef = useRef<HTMLDivElement>(null);
  const animationFrameRef = useRef<number | null>(null);
  const lastTimeRef = useRef<number>(0);

  // ---------------------------------------------------------------------------
  // Data Loading
  // ---------------------------------------------------------------------------

  const loadTimelineData = async () => {
    if (!currentProject) return;
    try {
      setLoading(true);
      setError(null);
      const tl = await fetchTimeline(currentProject.id);
      setTimeline(tl);
      await refreshHistory(tl.id);
      await refreshAIConversation(tl.id);
      await refreshAIPlans(tl.id);

      const mediaRes = await fetchProjectMedia(currentProject.id);
      setMediaAssets(mediaRes.items || []);

      fetchCaptionPresets(currentProject.id).then((ps) => {
        setCaptionPresets(ps || []);
        if (ps && ps.length > 0) setSelectedPresetId(ps[0].id);
      }).catch(() => {});

      fetchVideoEffectPresets(currentProject.id).then((res) => {
        setVideoEffectPresets(res || []);
      }).catch(() => {});

      fetchSupportedTransitions(currentProject.id).then((res) => {
        setSupportedTransitions(res || []);
      }).catch(() => {});

      fetchMotionGraphicsPresets(currentProject.id).then((res) => {
        setMotionPresets(res || []);
        if (res && res.length > 0) setSelectedMotionPresetId(res[0].id);
      }).catch(() => {});
    } catch (err: any) {
      setError(err?.message || 'Failed to load timeline.');
    } finally {
      setLoading(false);
    }
  };

  const refreshHistory = async (timelineId: string) => {
    if (!currentProject) return;
    try {
      const hist = await fetchTimelineHistory(currentProject.id, timelineId);
      setCanUndo(hist.can_undo);
      setCanRedo(hist.can_redo);
    } catch {
      // non-fatal
    }
  };

  const refreshAIConversation = async (timelineId: string) => {
    if (!currentProject) return;
    try {
      const conv = await fetchAIConversation(currentProject.id, timelineId);
      setAiConversation(conv);
    } catch {
      // non-fatal
    }
  };

  const refreshAIPlans = async (timelineId: string) => {
    if (!currentProject) return;
    try {
      const planList = await fetchAIPlans(currentProject.id, timelineId);
      setPlans(planList);
    } catch {
      // non-fatal
    }
  };

  useEffect(() => {
    loadTimelineData();
  }, [currentProject?.id]);

  // ---------------------------------------------------------------------------
  // Playback Loop
  // ---------------------------------------------------------------------------

  useEffect(() => {
    if (isPlaying) {
      lastTimeRef.current = performance.now();
      const tick = (now: number) => {
        const delta = (now - lastTimeRef.current) / 1000;
        lastTimeRef.current = now;
        setPlayheadTime((prev) => {
          const next = prev + delta;
          const maxDur = timeline ? Math.max(10, timeline.duration) : 30;
          if (next >= maxDur) {
            setIsPlaying(false);
            return 0;
          }
          return next;
        });
        animationFrameRef.current = requestAnimationFrame(tick);
      };
      animationFrameRef.current = requestAnimationFrame(tick);
    } else {
      if (animationFrameRef.current) {
        cancelAnimationFrame(animationFrameRef.current);
      }
    }
    return () => {
      if (animationFrameRef.current) {
        cancelAnimationFrame(animationFrameRef.current);
      }
    };
  }, [isPlaying, timeline]);

  const getClipDuration = (c: TimelineClip): number => Math.max(0, c.timeline_end - c.timeline_start);

  // Selected clip object
  const selectedClip = useMemo(() => {
    if (!timeline || !selectedClipId) return null;
    for (const tr of timeline.tracks) {
      const found = tr.clips.find((c) => c.id === selectedClipId);
      if (found) return found;
    }
    return null;
  }, [timeline, selectedClipId]);

  // Live HTML5 Video playback
  const videoRef = useRef<HTMLVideoElement>(null);
  const [isVideoMuted, setIsVideoMuted] = useState<boolean>(true);

  // Active clip at current playhead for live video monitoring
  const activeMediaClip = useMemo(() => {
    if (!timeline) return null;
    if (selectedClip && selectedClip.source_media_id && selectedClip.timeline_start <= playheadTime && playheadTime <= selectedClip.timeline_end) {
      return selectedClip;
    }
    for (const tr of timeline.tracks) {
      if (!tr.is_visible || tr.track_type !== 'video') continue;
      const match = tr.clips.find(
        (c) => c.timeline_start <= playheadTime && playheadTime <= c.timeline_end && c.source_media_id
      );
      if (match) return match;
    }
    return selectedClip?.source_media_id ? selectedClip : null;
  }, [timeline, selectedClip, playheadTime]);

  // Computed CSS filters for real-time video color grading & effect preview (P3.3)
  const videoPreviewFilter = useMemo(() => {
    if (!activeMediaClip || !activeMediaClip.video_props) return undefined;
    const cg = activeMediaClip.video_props.color_grading || {};
    const fx = activeMediaClip.video_props.effects || {};

    const filters: string[] = [];
    if (cg.brightness !== undefined && cg.brightness !== 0) {
      filters.push(`brightness(${Math.max(0, 1 + cg.brightness / 100)})`);
    }
    if (cg.contrast !== undefined && cg.contrast !== 0) {
      filters.push(`contrast(${Math.max(0, 1 + cg.contrast / 100)})`);
    }
    if (cg.saturation !== undefined && cg.saturation !== 0) {
      filters.push(`saturate(${Math.max(0, 1 + cg.saturation / 100)})`);
    }
    if (cg.temperature !== undefined && cg.temperature !== 0) {
      if (cg.temperature > 0) {
        filters.push(`sepia(${Math.min(1, (cg.temperature / 100) * 0.4)})`);
      } else {
        filters.push(`hue-rotate(${cg.temperature * 0.5}deg)`);
      }
    }
    if (fx.is_grayscale) {
      filters.push('grayscale(100%)');
    }
    if (fx.blur && fx.blur > 0) {
      filters.push(`blur(${Math.min(10, fx.blur * 0.3)}px)`);
    }
    return filters.length > 0 ? filters.join(' ') : undefined;
  }, [activeMediaClip]);

  // Real-time CSS Transform calculation for spatial keyframes & preview (P3.4)
  const videoPreviewTransform = useMemo(() => {
    if (!activeMediaClip || activeMediaClip.clip_type !== 'video') return undefined;
    const mp = activeMediaClip.motion_props;
    const tp = activeMediaClip.transform_props;
    const clipLocalT = playheadTime - activeMediaClip.timeline_start;
    const clipDur = getClipDuration(activeMediaClip);
    if (clipLocalT < -0.05 || clipLocalT > clipDur + 0.05) {
      return undefined;
    }

    if (mp && mp.keyframes && mp.keyframes.length > 0) {
      const kfs = [...mp.keyframes].sort((a, b) => a.time_offset - b.time_offset);
      let cur = { x: 0, y: 0, scale: 1, rotation: 0 };
      if (clipLocalT <= kfs[0].time_offset) {
        cur = { x: kfs[0].x, y: kfs[0].y, scale: kfs[0].scale, rotation: kfs[0].rotation };
      } else if (clipLocalT >= kfs[kfs.length - 1].time_offset) {
        const last = kfs[kfs.length - 1];
        cur = { x: last.x, y: last.y, scale: last.scale, rotation: last.rotation };
      } else {
        for (let i = 0; i < kfs.length - 1; i++) {
          const ka = kfs[i];
          const kb = kfs[i + 1];
          if (ka.time_offset <= clipLocalT && clipLocalT <= kb.time_offset) {
            const span = Math.max(1e-4, kb.time_offset - ka.time_offset);
            let p = (clipLocalT - ka.time_offset) / span;
            if (ka.easing === 'ease_in') p = p * p;
            else if (ka.easing === 'ease_out') p = 1 - (1 - p) * (1 - p);
            else if (ka.easing === 'ease_in_out') p = 0.5 * (1 - Math.cos(Math.PI * p));
            cur = {
              x: ka.x + (kb.x - ka.x) * p,
              y: ka.y + (kb.y - ka.y) * p,
              scale: ka.scale + (kb.scale - ka.scale) * p,
              rotation: ka.rotation + (kb.rotation - ka.rotation) * p,
            };
            break;
          }
        }
      }
      return `translate(${cur.x}px, ${cur.y}px) scale(${cur.scale}) rotate(${cur.rotation}deg)`;
    }

    if (tp && (tp.x !== 0 || tp.y !== 0 || tp.scale !== 1 || tp.rotation !== 0)) {
      return `translate(${tp.x}px, ${tp.y}px) scale(${tp.scale}) rotate(${tp.rotation}deg)`;
    }
    return undefined;
  }, [activeMediaClip, playheadTime]);

  const currentKeyframe = useMemo(() => {
    if (!selectedClip || !selectedClip.motion_props?.keyframes) return null;
    if (selectedKeyframeId) {
      const match = selectedClip.motion_props.keyframes.find((k) => k.id === selectedKeyframeId);
      if (match) return match;
    }
    return selectedClip.motion_props.keyframes[0] || null;
  }, [selectedClip, selectedKeyframeId]);

  // P3.4 Keyframe handlers
  const handleAddKeyframe = async () => {
    if (!currentProject || !timeline || !selectedClip) return;
    const clipLocalT = Math.max(0, Math.min(getClipDuration(selectedClip), playheadTime - selectedClip.timeline_start));
    try {
      const updated = await addTimelineKeyframe(currentProject.id, timeline.id, selectedClip.id, {
        time_offset: clipLocalT,
        x: selectedClip.transform_props?.x || 0,
        y: selectedClip.transform_props?.y || 0,
        scale: selectedClip.transform_props?.scale || 1.0,
        rotation: selectedClip.transform_props?.rotation || 0,
        easing: 'linear',
      });
      setTimeline((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          tracks: prev.tracks.map((t) => ({
            ...t,
            clips: t.clips.map((c) => (c.id === updated.id ? updated : c)),
          })),
        };
      });
      const newKf = updated.motion_props?.keyframes?.find((k) => Math.abs(k.time_offset - clipLocalT) < 0.05);
      if (newKf) setSelectedKeyframeId(newKf.id);
      await refreshHistory(timeline.id);
      toast.success(`Keyframe added at ${clipLocalT.toFixed(2)}s`);
    } catch (err: any) {
      toast.error(err?.message || 'Failed to add keyframe');
    }
  };

  const handleUpdateKeyframe = async (keyframeId: string, updates: Partial<TransformKeyframe>) => {
    if (!currentProject || !timeline || !selectedClip) return;
    try {
      const updated = await updateTimelineKeyframe(currentProject.id, timeline.id, selectedClip.id, keyframeId, updates);
      setTimeline((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          tracks: prev.tracks.map((t) => ({
            ...t,
            clips: t.clips.map((c) => (c.id === updated.id ? updated : c)),
          })),
        };
      });
      await refreshHistory(timeline.id);
    } catch (err: any) {
      toast.error(err?.message || 'Failed to update keyframe');
    }
  };

  const handleDeleteKeyframe = async (keyframeId: string) => {
    if (!currentProject || !timeline || !selectedClip) return;
    try {
      const updated = await deleteTimelineKeyframe(currentProject.id, timeline.id, selectedClip.id, keyframeId);
      setTimeline((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          tracks: prev.tracks.map((t) => ({
            ...t,
            clips: t.clips.map((c) => (c.id === updated.id ? updated : c)),
          })),
        };
      });
      setSelectedKeyframeId(null);
      await refreshHistory(timeline.id);
      toast.success('Keyframe deleted');
    } catch (err: any) {
      toast.error(err?.message || 'Failed to delete keyframe');
    }
  };

  const handleApplySpeedCurve = async (presetName: string) => {
    if (!currentProject || !timeline || !selectedClip) return;
    try {
      await setTimelineSpeedCurve(currentProject.id, timeline.id, selectedClip.id, {
        preset_name: presetName,
        sync_linked_audio: true,
      });
      await loadTimelineData();
      toast.success(`Applied speed ramp preset '${presetName}'`);
    } catch (err: any) {
      toast.error(err?.message || 'Failed to apply speed curve');
    }
  };

  const handleClearSpeedCurve = async () => {
    if (!currentProject || !timeline || !selectedClip) return;
    try {
      await clearTimelineSpeedCurve(currentProject.id, timeline.id, selectedClip.id);
      await loadTimelineData();
      toast.success('Reset speed curve to normal playback');
    } catch (err: any) {
      toast.error(err?.message || 'Failed to reset speed curve');
    }
  };

  const handleApplyMotionPreset = async (presetId: string) => {
    if (!currentProject || !timeline || !selectedClip) return;
    try {
      const updated = await applyTimelineMotionPreset(currentProject.id, timeline.id, selectedClip.id, {
        preset_id: presetId,
        title_text: motionTitle || undefined,
        subtitle_text: motionSubtitle || undefined,
      });
      setTimeline((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          tracks: prev.tracks.map((t) => ({
            ...t,
            clips: t.clips.map((c) => (c.id === updated.id ? updated : c)),
          })),
        };
      });
      await refreshHistory(timeline.id);
      toast.success('Applied motion graphics preset');
    } catch (err: any) {
      toast.error(err?.message || 'Failed to apply motion preset');
    }
  };

  // Synchronize HTML5 video element with playhead
  useEffect(() => {
    if (!videoRef.current || !activeMediaClip) return;
    const targetMediaTime =
      activeMediaClip.source_in +
      Math.max(0, (playheadTime - activeMediaClip.timeline_start) * (activeMediaClip.speed || 1.0));
    if (Math.abs(videoRef.current.currentTime - targetMediaTime) > 0.3) {
      videoRef.current.currentTime = targetMediaTime;
    }
    if (isPlaying) {
      videoRef.current.play().catch(() => {});
    } else {
      videoRef.current.pause();
    }
  }, [activeMediaClip, playheadTime, isPlaying]);

  // Sequence Validation Modal
  const [showValidationModal, setShowValidationModal] = useState<boolean>(false);
  const [validationResult, setValidationResult] = useState<TimelineValidationResult | null>(null);
  const [isValidating, setIsValidating] = useState<boolean>(false);

  const handleValidateSequence = async () => {
    if (!currentProject || !timeline) return;
    try {
      setIsValidating(true);
      const res = await validateTimelineSequence(currentProject.id, timeline.id);
      setValidationResult(res);
      setShowValidationModal(true);
    } catch (err: any) {
      toast.error(`Validation error: ${err.message || 'Failed to validate timeline'}`);
    } finally {
      setIsValidating(false);
    }
  };

  // Highlights Candidate Picker Drawer / Modal
  const [showCandidatesModal, setShowCandidatesModal] = useState<boolean>(false);
  const [projectCandidates, setProjectCandidates] = useState<CandidateItem[]>([]);
  const [selectedCandIds, setSelectedCandIds] = useState<Set<string>>(new Set());
  const [loadingCandidates, setLoadingCandidates] = useState<boolean>(false);

  const handleOpenCandidatesPicker = async () => {
    if (!currentProject) return;
    setShowCandidatesModal(true);
    setLoadingCandidates(true);
    try {
      const overview = await fetchProjectHighlights(currentProject.id).catch(() => null);
      if (overview?.candidates && overview.candidates.length > 0) {
        setProjectCandidates(overview.candidates);
      } else if (mediaAssets.length > 0) {
        const cands = await fetchMediaHighlights(currentProject.id, mediaAssets[0].id).catch(() => []);
        setProjectCandidates(cands || []);
      }
    } catch {
      // non-fatal
    } finally {
      setLoadingCandidates(false);
    }
  };

  const handleAddCandidateClip = async (cand: CandidateItem) => {
    if (!currentProject || !timeline) return;
    try {
      const newClip = await addCandidateToTimeline(currentProject.id, timeline.id, {
        candidate_id: cand.id,
      });
      const updated = await fetchTimeline(currentProject.id);
      setTimeline(updated);
      setSelectedClipId(newClip.id);
      await refreshHistory(timeline.id);
      toast.success(`Added "${cand.suggested_title || cand.title || 'Highlight'}" to sequence!`);
    } catch (err: any) {
      toast.error(`Failed to add candidate: ${err.message || 'Unknown error'}`);
    }
  };

  const handleAddBatchCandidates = async () => {
    if (!currentProject || !timeline || selectedCandIds.size === 0) return;
    try {
      const cids = Array.from(selectedCandIds);
      await addCandidatesBatchToTimeline(currentProject.id, timeline.id, {
        candidate_ids: cids,
        auto_sequence: true,
      });
      const updated = await fetchTimeline(currentProject.id);
      setTimeline(updated);
      setSelectedCandIds(new Set());
      setShowCandidatesModal(false);
      await refreshHistory(timeline.id);
      toast.success(`Added ${cids.length} highlights to timeline sequence!`);
    } catch (err: any) {
      toast.error(`Failed to batch add candidates: ${err.message || 'Unknown error'}`);
    }
  };

  // Move clip position in sequence (Move Earlier / Later)
  const handleMoveClip = async (direction: 'left' | 'right') => {
    if (!currentProject || !timeline || !selectedClip) return;
    const tr = timeline.tracks.find((t) => t.id === selectedClip.track_id);
    if (!tr) return;
    const sorted = [...tr.clips].sort((a, b) => a.timeline_start - b.timeline_start);
    const idx = sorted.findIndex((c) => c.id === selectedClip.id);
    if (idx === -1) return;
    const targetIdx = direction === 'left' ? idx - 1 : idx + 1;
    if (targetIdx < 0 || targetIdx >= sorted.length) return;

    const newOrder = [...sorted];
    const temp = newOrder[idx];
    newOrder[idx] = newOrder[targetIdx];
    newOrder[targetIdx] = temp;

    try {
      const reorderedClips = await reorderTimelineClips(currentProject.id, timeline.id, {
        track_id: tr.id,
        clip_ids: newOrder.map((c) => c.id),
        ripple: true,
      });
      setTimeline((prev) =>
        prev
          ? {
              ...prev,
              tracks: prev.tracks.map((t) =>
                t.id === tr.id ? { ...t, clips: reorderedClips } : t
              ),
            }
          : null
      );
      await refreshHistory(timeline.id);
      toast.success(`Moved "${selectedClip.name}" ${direction === 'left' ? 'earlier' : 'later'} in sequence`);
    } catch (err: any) {
      toast.error(`Failed to reorder clips: ${err.message || 'Unknown error'}`);
    }
  };

  // ---------------------------------------------------------------------------
  // Timeline Operations Handlers
  // ---------------------------------------------------------------------------

  const handleUndo = async () => {
    if (!currentProject || !timeline || !canUndo) return;
    try {
      const updated = await undoTimeline(currentProject.id, timeline.id);
      setTimeline(updated);
      await refreshHistory(timeline.id);
    } catch (err: any) {
      toast.error(err?.message || 'Undo failed');
    }
  };

  const handleRedo = async () => {
    if (!currentProject || !timeline || !canRedo) return;
    try {
      const updated = await redoTimeline(currentProject.id, timeline.id);
      setTimeline(updated);
      await refreshHistory(timeline.id);
    } catch (err: any) {
      toast.error(err?.message || 'Redo failed');
    }
  };

  const handleSplitAtPlayhead = async () => {
    if (!currentProject || !timeline) return;
    const targetClip = selectedClip || findClipAtPlayhead();
    if (!targetClip) {
      toast.warning('Please select a clip or move playhead over a clip to split.');
      return;
    }
    if (playheadTime <= targetClip.timeline_start + 0.05 || playheadTime >= targetClip.timeline_end - 0.05) {
      toast.warning('Playhead must be strictly within clip duration to split.');
      return;
    }

    try {
      await splitTimelineClip(currentProject.id, timeline.id, {
        clip_id: targetClip.id,
        split_time: playheadTime,
      });
      const reloaded = await fetchTimeline(currentProject.id);
      setTimeline(reloaded);
      await refreshHistory(timeline.id);
    } catch (err: any) {
      toast.error(err?.message || 'Split failed');
    }
  };

  const handleDeleteSelected = async () => {
    if (!currentProject || !timeline || !selectedClipId) return;
    try {
      if (rippleMode) {
        await rippleDeleteTimelineClip(currentProject.id, timeline.id, {
          clip_id: selectedClipId,
          shift_all_unlocked: true,
        });
        toast.success('Ripple deleted clip (gap closed)');
      } else {
        await deleteTimelineClip(currentProject.id, timeline.id, selectedClipId);
      }
      setSelectedClipId(null);
      const reloaded = await fetchTimeline(currentProject.id);
      setTimeline(reloaded);
      await refreshHistory(timeline.id);
    } catch (err: any) {
      toast.error(err?.message || 'Delete clip failed');
    }
  };

  const handleRippleDeleteSelected = async () => {
    if (!currentProject || !timeline || !selectedClipId) return;
    try {
      await rippleDeleteTimelineClip(currentProject.id, timeline.id, {
        clip_id: selectedClipId,
        shift_all_unlocked: true,
      });
      setSelectedClipId(null);
      const reloaded = await fetchTimeline(currentProject.id);
      setTimeline(reloaded);
      await refreshHistory(timeline.id);
      toast.success('Ripple deleted clip (subsequent clips shifted left)');
    } catch (err: any) {
      toast.error(err?.message || 'Ripple delete failed');
    }
  };

  const handleUnlinkSelected = async () => {
    if (!currentProject || !timeline || !selectedClipId) return;
    try {
      await unlinkTimelineClip(currentProject.id, timeline.id, {
        clip_id: selectedClipId,
      });
      const reloaded = await fetchTimeline(currentProject.id);
      setTimeline(reloaded);
      await refreshHistory(timeline.id);
      toast.success('Clip unlinked successfully');
    } catch (err: any) {
      toast.error(err?.message || 'Unlink failed');
    }
  };

  const handleLinkSelectedPrompt = async () => {
    if (!currentProject || !timeline || !selectedClipId) return;
    const allClips = timeline.tracks.flatMap((t) => t.clips);
    const available = allClips.filter((c) => c.id !== selectedClipId && !c.linked_clip_id);
    if (available.length === 0) {
      toast.warning('No unlinked clips available to pair with.');
      return;
    }
    const choices = available.map((c) => `${c.id} - ${c.name} (${c.timeline_start.toFixed(1)}s)`).join('\n');
    const input = await promptDialog({
      title: 'Link Clips',
      message: `Enter Clip ID to pair with:\n\nAvailable:\n${choices}`,
      defaultValue: available[0].id,
      confirmLabel: 'Link',
    });
    if (!input) return;
    const targetId = input.trim().split(' ')[0];
    try {
      await linkTimelineClips(currentProject.id, timeline.id, {
        clip_a_id: selectedClipId,
        clip_b_id: targetId,
      });
      const reloaded = await fetchTimeline(currentProject.id);
      setTimeline(reloaded);
      await refreshHistory(timeline.id);
      toast.success('Clips linked successfully');
    } catch (err: any) {
      toast.error(err?.message || 'Link failed');
    }
  };

  const handleToggleTrackSolo = async (track: TimelineTrack) => {
    if (!currentProject || !timeline) return;
    try {
      const nextSolo = !track.is_solo;
      const up = await updateTimelineTrack(currentProject.id, timeline.id, track.id, {
        is_solo: nextSolo,
      });
      setTimeline((prev) =>
        prev
          ? {
              ...prev,
              tracks: prev.tracks.map((t) => (t.id === up.id ? { ...t, is_solo: up.is_solo } : t)),
            }
          : null
      );
    } catch (err: any) {
      toast.error(err?.message || 'Toggle track solo failed');
    }
  };

  const handleUpdateTrackVolume = async (track: TimelineTrack, vol: number) => {
    if (!currentProject || !timeline) return;
    try {
      const up = await updateTimelineTrack(currentProject.id, timeline.id, track.id, {
        volume: vol,
      });
      setTimeline((prev) =>
        prev
          ? {
              ...prev,
              tracks: prev.tracks.map((t) => (t.id === up.id ? { ...t, volume: up.volume } : t)),
            }
          : null
      );
    } catch (err: any) {
      console.error('Update track volume error', err);
    }
  };

  const handleUpdateTrackPan = async (track: TimelineTrack, pan: number) => {
    if (!currentProject || !timeline) return;
    try {
      const up = await updateTimelineTrack(currentProject.id, timeline.id, track.id, {
        pan: pan,
      });
      setTimeline((prev) =>
        prev
          ? {
              ...prev,
              tracks: prev.tracks.map((t) => (t.id === up.id ? { ...t, pan: up.pan } : t)),
            }
          : null
      );
    } catch (err: any) {
      console.error('Update track pan error', err);
    }
  };

  const handleToggleTrackDucking = async (track: TimelineTrack) => {
    if (!currentProject || !timeline) return;
    try {
      const nextDucking = !track.ducking_enabled;
      const defaultSource = nextDucking
        ? (timeline.tracks.find((t) => t.id !== track.id && (t.track_type === 'video' || t.track_subtype === 'voiceover'))?.id || null)
        : null;
      const up = await updateTimelineTrack(currentProject.id, timeline.id, track.id, {
        ducking_enabled: nextDucking,
        ducking_source_track_id: defaultSource,
        ducking_target_db: -12.0,
      });
      setTimeline((prev) =>
        prev
          ? {
              ...prev,
              tracks: prev.tracks.map((t) => (t.id === up.id ? { ...t, ducking_enabled: up.ducking_enabled, ducking_source_track_id: up.ducking_source_track_id } : t)),
            }
          : null
      );
      toast.success(nextDucking ? 'Sidechain ducking enabled on track' : 'Ducking disabled');
    } catch (err: any) {
      toast.error(err?.message || 'Toggle ducking failed');
    }
  };

  const handleCloseGapsOnTrack = async (trackId: string) => {
    if (!currentProject || !timeline) return;
    const tr = timeline.tracks.find((t) => t.id === trackId);
    if (!tr || tr.clips.length <= 1) return;
    const sorted = [...tr.clips].sort((a, b) => a.timeline_start - b.timeline_start);
    try {
      const reorderedClips = await reorderTimelineClips(currentProject.id, timeline.id, {
        track_id: trackId,
        clip_ids: sorted.map((c) => c.id),
        ripple: true,
      });
      setTimeline((prev) =>
        prev
          ? {
              ...prev,
              tracks: prev.tracks.map((t) =>
                t.id === trackId ? { ...t, clips: reorderedClips } : t
              ),
            }
          : null
      );
      await refreshHistory(timeline.id);
      toast.success(`Closed all gaps on track "${tr.name}"`);
    } catch (err: any) {
      toast.error(err?.message || 'Close gaps failed');
    }
  };

  const handleDuplicateSelected = async () => {
    if (!currentProject || !timeline || !selectedClipId) return;
    try {
      const dup = await duplicateTimelineClip(currentProject.id, timeline.id, selectedClipId);
      setSelectedClipId(dup.id);
      const reloaded = await fetchTimeline(currentProject.id);
      setTimeline(reloaded);
      await refreshHistory(timeline.id);
    } catch (err: any) {
      toast.error(err?.message || 'Duplicate clip failed');
    }
  };

  const handleAddTextOverlay = async () => {
    if (!currentProject || !timeline) return;
    const text = await promptDialog({
      title: 'Add Text Overlay',
      message: 'Enter text for overlay:',
      defaultValue: 'Highlight Moment',
      confirmLabel: 'Add Overlay',
    });
    if (!text) return;
    try {
      const cl = await addTimelineTextOverlay(currentProject.id, timeline.id, {
        text,
        timeline_start: playheadTime,
        duration: 3.5,
      });
      setSelectedClipId(cl.id);
      const reloaded = await fetchTimeline(currentProject.id);
      setTimeline(reloaded);
      await refreshHistory(timeline.id);
    } catch (err: any) {
      toast.error(err?.message || 'Failed to add text overlay');
    }
  };

  const handleAddTrack = async (type: TrackType) => {
    if (!currentProject || !timeline) return;
    const name = await promptDialog({
      title: `Add ${type.toUpperCase()} Track`,
      message: `Enter ${type} track name:`,
      defaultValue: `${type.toUpperCase()} Track`,
      confirmLabel: 'Add Track',
    });
    if (!name) return;
    try {
      await addTimelineTrack(currentProject.id, timeline.id, {
        name,
        track_type: type,
      });
      const reloaded = await fetchTimeline(currentProject.id);
      setTimeline(reloaded);
    } catch (err: any) {
      toast.error(err?.message || 'Add track failed');
    }
  };

  const handleToggleTrackMute = async (track: TimelineTrack) => {
    if (!currentProject || !timeline) return;
    try {
      await updateTimelineTrack(currentProject.id, timeline.id, track.id, {
        is_muted: !track.is_muted,
      });
      const reloaded = await fetchTimeline(currentProject.id);
      setTimeline(reloaded);
    } catch (err: any) {
      toast.error(err?.message || 'Update track failed');
    }
  };

  const handleToggleTrackLock = async (track: TimelineTrack) => {
    if (!currentProject || !timeline) return;
    try {
      await updateTimelineTrack(currentProject.id, timeline.id, track.id, {
        is_locked: !track.is_locked,
      });
      const reloaded = await fetchTimeline(currentProject.id);
      setTimeline(reloaded);
    } catch (err: any) {
      toast.error(err?.message || 'Update track failed');
    }
  };

  const handleToggleTrackVisibility = async (track: TimelineTrack) => {
    if (!currentProject || !timeline) return;
    try {
      await updateTimelineTrack(currentProject.id, timeline.id, track.id, {
        is_visible: !track.is_visible,
      });
      const reloaded = await fetchTimeline(currentProject.id);
      setTimeline(reloaded);
    } catch (err: any) {
      toast.error(err?.message || 'Update track failed');
    }
  };

  const handleDeleteTrack = async (trackId: string) => {
    if (!currentProject || !timeline) return;
    const confirmed = await confirmDialog({
      title: 'Delete Track',
      message: 'Are you sure you want to delete this track and all its clips?',
      confirmLabel: 'Delete Track',
      destructive: true,
    });
    if (!confirmed) return;
    try {
      await deleteTimelineTrack(currentProject.id, timeline.id, trackId);
      const reloaded = await fetchTimeline(currentProject.id);
      setTimeline(reloaded);
    } catch (err: any) {
      toast.error(err?.message || 'Delete track failed');
    }
  };

  const handleInsertMediaClip = async (media: MediaAssetItem) => {
    if (!currentProject || !timeline || !targetTrackForAdd) return;
    try {
      const dur = Math.min(10.0, Number(media.duration_seconds) || 5.0);
      await insertTimelineClip(currentProject.id, timeline.id, {
        track_id: targetTrackForAdd,
        source_media_id: media.id,
        name: media.original_filename,
        timeline_start: playheadTime,
        duration: dur,
        source_in: 0.0,
      });
      setShowMediaModal(false);
      const reloaded = await fetchTimeline(currentProject.id);
      setTimeline(reloaded);
      await refreshHistory(timeline.id);
    } catch (err: any) {
      toast.error(err?.message || 'Failed to insert media clip');
    }
  };

  const findClipAtPlayhead = (): TimelineClip | null => {
    if (!timeline) return null;
    for (const tr of timeline.tracks) {
      for (const cl of tr.clips) {
        if (cl.timeline_start <= playheadTime && playheadTime <= cl.timeline_end) {
          return cl;
        }
      }
    }
    return null;
  };

  // ---------------------------------------------------------------------------
  // AI Assistant Handlers
  // ---------------------------------------------------------------------------

  const handleSendAIMessage = async (customPrompt?: string) => {
    if (!currentProject || !timeline) return;
    const msgText = customPrompt || aiInput.trim();
    if (!msgText) return;

    try {
      setAiLoading(true);
      setAiInput('');
      await sendAIMessage(currentProject.id, timeline.id, {
        message: msgText,
        playhead_time: playheadTime,
        selected_clip_id: selectedClipId || undefined,
        selected_track_id: selectedTrackId || undefined,
      });

      await refreshAIConversation(timeline.id);
      await refreshAIPlans(timeline.id);
    } catch (err: any) {
      toast.error(err?.message || 'AI message failed');
    } finally {
      setAiLoading(false);
    }
  };

  const handleApprovePlan = async (planId: string) => {
    if (!currentProject || !timeline) return;
    try {
      setAiLoading(true);
      const updated = await approveAIPlan(currentProject.id, timeline.id, planId);
      setTimeline(updated);
      await refreshHistory(timeline.id);
      await refreshAIConversation(timeline.id);
      await refreshAIPlans(timeline.id);
      toast.success('AI editing plan approved & executed');
    } catch (err: any) {
      toast.error(err?.message || 'Plan approval failed');
    } finally {
      setAiLoading(false);
    }
  };

  const handleRejectPlan = async (planId: string) => {
    if (!currentProject || !timeline) return;
    try {
      await rejectAIPlan(currentProject.id, timeline.id, planId);
      await refreshAIConversation(timeline.id);
      await refreshAIPlans(timeline.id);
      toast.info('AI editing plan rejected');
    } catch (err: any) {
      toast.error(err?.message || 'Plan rejection failed');
    }
  };

  const handleRestorePlan = async (planId: string) => {
    if (!currentProject || !timeline) return;
    try {
      setRestoringPlanId(planId);
      const updated = await restoreAIPlan(currentProject.id, timeline.id, planId);
      setTimeline(updated);
      await refreshHistory(timeline.id);
      await refreshAIConversation(timeline.id);
      await refreshAIPlans(timeline.id);
      toast.success('Restored timeline to selected plan version');
    } catch (err: any) {
      toast.error(err?.message || 'Plan restore failed');
    } finally {
      setRestoringPlanId(null);
    }
  };

  // ---------------------------------------------------------------------------
  // Render Execution
  // ---------------------------------------------------------------------------

  const handleRenderTimeline = async () => {
    if (!currentProject || !timeline) return;
    try {
      setRenderStatus('Rendering sequence...');
      const aspectPresetMap: Record<string, string> = {
        '9:16': 'shorts_reels_9_16',
        '16:9': 'landscape_16_9',
        '1:1': 'square_1_1',
        '4:5': 'portrait_4_5',
        '4:3': 'standard_4_3',
        '3:4': 'tall_3_4',
      };
      const res = await renderTimeline(currentProject.id, timeline.id, {
        preset_id: aspectPresetMap[aspectRatio] || 'shorts_reels_9_16',
        title: `${timeline.name} Render`,
      });
      setRenderStatus(`Render job enqueued (${res.job_id}). Inspect in Exports tab.`);
    } catch (err: any) {
      setRenderStatus(`Render failed: ${err?.message || 'Unknown error'}`);
    }
  };

  // ---------------------------------------------------------------------------
  // Captions & Subtitles Handlers (P3.2)
  // ---------------------------------------------------------------------------

  const handleGenerateCaptions = async (presetId?: string, maxWords?: number, mediaAssetId?: string) => {
    if (!currentProject || !timeline) return;
    try {
      setIsGeneratingCaptions(true);
      const res = await generateTimelineCaptions(currentProject.id, timeline.id, {
        preset_id: presetId || selectedPresetId || 'preset_tiktok_gold',
        max_words_per_line: maxWords ?? captionMaxWords,
        source_media_id: mediaAssetId || (selectedMediaForCaptions ? selectedMediaForCaptions : undefined),
      });
      const freshTl = await fetchTimeline(currentProject.id);
      setTimeline(freshTl);
      setShowCaptionsModal(false);
      toast.success(`Created caption track with ${res.clips_count} animated caption clips.`);
    } catch (err: any) {
      toast.error(err?.message || 'Failed to generate captions from transcript.');
    } finally {
      setIsGeneratingCaptions(false);
    }
  };

  const handleMergeCaptions = async (clipId: string) => {
    if (!currentProject || !timeline) return;
    try {
      const res = await mergeTimelineCaptions(currentProject.id, timeline.id, [clipId]);
      const freshTl = await fetchTimeline(currentProject.id);
      setTimeline(freshTl);
      setSelectedClipId(res.id);
      const wordCount = res.content_props?.words ? res.content_props.words.length : 0;
      toast.success(`Merged caption clips successfully (${wordCount} words).`);
    } catch (err: any) {
      toast.error(err?.message || 'Failed to merge caption clips.');
    }
  };

  const handleExportSidecar = (format: 'srt' | 'vtt') => {
    if (!currentProject || !timeline) return;
    const url = getExportCaptionSidecarUrl(currentProject.id, timeline.id, format);
    window.open(url, '_blank');
  };

  // ---------------------------------------------------------------------------
  // Transitions & Video Effects Handlers (P3.3)
  // ---------------------------------------------------------------------------

  const handleOpenTransitionModal = (
    fromClip: TimelineClip,
    toClip: TimelineClip,
    existingTransition?: TimelineTransition
  ) => {
    setActiveTransitionPair({ fromClip, toClip, existingTransition });
    setTransitionType(existingTransition?.transition_type || 'dissolve');
    setTransitionDuration(existingTransition?.duration_seconds || existingTransition?.duration || 1.0);
    setTransitionAlignment(existingTransition?.alignment || 'center');
    setTransitionError(null);
    setShowTransitionModal(true);
  };

  const handleSaveTransition = async () => {
    if (!currentProject || !timeline || !activeTransitionPair) return;
    try {
      setSavingTransition(true);
      setTransitionError(null);
      if (activeTransitionPair.existingTransition) {
        const updated = await updateTimelineTransition(
          currentProject.id,
          timeline.id,
          activeTransitionPair.existingTransition.id,
          {
            transition_type: transitionType,
            duration_seconds: transitionDuration,
            duration: transitionDuration,
            alignment: transitionAlignment,
          }
        );
        setTimeline((prev) =>
          prev
            ? {
                ...prev,
                transitions: (prev.transitions || []).map((t) => (t.id === updated.id ? updated : t)),
              }
            : null
        );
        toast.success('Transition updated');
      } else {
        const created = await createTimelineTransition(
          currentProject.id,
          timeline.id,
          {
            track_id: activeTransitionPair.fromClip.track_id,
            from_clip_id: activeTransitionPair.fromClip.id,
            to_clip_id: activeTransitionPair.toClip.id,
            transition_type: transitionType,
            duration_seconds: transitionDuration,
            duration: transitionDuration,
            alignment: transitionAlignment,
          }
        );
        setTimeline((prev) =>
          prev
            ? {
                ...prev,
                transitions: [...(prev.transitions || []), created],
              }
            : null
        );
        toast.success('Transition created');
      }
      await refreshHistory(timeline.id);
      setShowTransitionModal(false);
    } catch (err: any) {
      setTransitionError(err?.message || 'Failed to save transition');
    } finally {
      setSavingTransition(false);
    }
  };

  const handleDeleteTransition = async () => {
    if (!currentProject || !timeline || !activeTransitionPair?.existingTransition) return;
    try {
      setSavingTransition(true);
      setTransitionError(null);
      await deleteTimelineTransition(
        currentProject.id,
        timeline.id,
        activeTransitionPair.existingTransition.id
      );
      setTimeline((prev) =>
        prev
          ? {
              ...prev,
              transitions: (prev.transitions || []).filter(
                (t) => t.id !== activeTransitionPair.existingTransition!.id
              ),
            }
          : null
      );
      toast.success('Transition removed');
      await refreshHistory(timeline.id);
      setShowTransitionModal(false);
    } catch (err: any) {
      setTransitionError(err?.message || 'Failed to delete transition');
    } finally {
      setSavingTransition(false);
    }
  };

  const handleUpdateVideoProps = async (clipId: string, updatedProps: Partial<VideoProps>) => {
    if (!currentProject || !timeline || !selectedClip) return;
    const currentVideoProps = selectedClip.video_props || {
      color_grading: { brightness: 0, contrast: 0, saturation: 0, gamma: 1.0, temperature: 0, tint: 0 },
      effects: { blur: 0, sharpen: 0, vignette: 0, is_grayscale: false, preset_id: 'default' },
      fade_in: 0,
      fade_out: 0,
    };
    const newVideoProps: VideoProps = {
      ...currentVideoProps,
      ...updatedProps,
      color_grading: {
        ...(currentVideoProps.color_grading || {}),
        ...(updatedProps.color_grading || {}),
      },
      effects: {
        ...(currentVideoProps.effects || {}),
        ...(updatedProps.effects || {}),
      },
    };

    try {
      const up = await updateTimelineClipProps(currentProject.id, timeline.id, clipId, {
        clip_id: clipId,
        video_props: newVideoProps,
      });
      setTimeline((prev) =>
        prev
          ? {
              ...prev,
              tracks: prev.tracks.map((tr) => ({
                ...tr,
                clips: tr.clips.map((c) => (c.id === up.id ? up : c)),
              })),
            }
          : null
      );
      await refreshHistory(timeline.id);
    } catch (err: any) {
      toast.error(err?.message || 'Failed to update video effects');
    }
  };

  const handleApplyVideoPreset = (preset: VideoEffectPreset) => {
    if (!selectedClip) return;
    handleUpdateVideoProps(selectedClip.id, {
      color_grading: preset.color_grading,
      effects: preset.effects,
    });
    toast.success(`Applied preset: ${preset.name}`);
  };

  const handleResetVideoProps = () => {
    if (!selectedClip) return;
    handleUpdateVideoProps(selectedClip.id, {
      color_grading: { brightness: 0, contrast: 0, saturation: 0, gamma: 1.0, temperature: 0, tint: 0 },
      effects: { blur: 0, sharpen: 0, vignette: 0, is_grayscale: false, preset_id: 'default' },
      fade_in: 0,
      fade_out: 0,
    });
    toast.success('Reset video effects & color grading');
  };

  // ---------------------------------------------------------------------------
  // Timecode formatting helper
  // ---------------------------------------------------------------------------

  const formatTimecode = (seconds: number) => {
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    const frames = Math.floor((seconds % 1) * 30);
    return `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}:${frames.toString().padStart(2, '0')}`;
  };

  if (!currentProject) {
    return (
      <div className="flex h-full items-center justify-center p-8 text-text-secondary">
        Please select a project to open the Timeline Editor.
      </div>
    );
  }

  if (loading) {
    return (
      <div className="flex h-full items-center justify-center p-8 text-text-secondary">
        <Clock className="mr-2 h-5 w-5 animate-spin text-indigo-400" />
        Loading sequence and multi-track timeline...
      </div>
    );
  }

  if (error || !timeline) {
    return (
      <div className="flex h-full flex-col items-center justify-center p-8 text-red-400">
        <AlertTriangle className="mb-2 h-8 w-8" />
        <p className="font-semibold">{error || 'Timeline sequence could not be loaded.'}</p>
        <button
          onClick={loadTimelineData}
          className="mt-4 rounded bg-surface-hover px-4 py-2 text-sm text-text-primary hover:bg-surface-active"
        >
          Retry
        </button>
      </div>
    );
  }

  const timelineDuration = Math.max(15, timeline.duration);
  const totalRulerWidth = timelineDuration * zoomLevel;

  return (
    <div className="flex h-full flex-col bg-canvas text-text-primary">
      {/* 1. Header Toolbar */}
      <div className="flex min-h-[56px] shrink-0 flex-wrap items-center justify-between gap-2.5 border-b border-border bg-surface px-4 py-2.5">
        <div className="flex items-center gap-3 min-w-0">
          <div className="flex items-center gap-2 min-w-0">
            <Layers className="h-4 w-4 text-indigo-600 dark:text-indigo-400 shrink-0" />
            <span className="text-sm font-semibold text-text-primary truncate max-w-[240px]" title={timeline.name}>{timeline.name}</span>
            <span className="rounded-md bg-canvas-subtle border border-border px-2 py-0.5 text-[11px] font-mono tabular-nums text-text-secondary shrink-0">
              Rev {timeline.revision}
            </span>
          </div>

          <div className="h-4 w-px bg-border" />

          {/* Timecode readout */}
          <div className="flex items-center gap-1.5 rounded-lg bg-canvas-subtle border border-border px-2.5 py-1 font-mono tabular-nums text-xs text-indigo-700 dark:text-indigo-300">
            <Clock className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400 shrink-0" />
            <span className="font-semibold">{formatTimecode(playheadTime)}</span>
            <span className="text-text-muted">/ {formatTimecode(timeline.duration)}</span>
          </div>
        </div>

        {/* Operation buttons */}
        <div className="flex flex-wrap items-center gap-1.5">
          {/* Undo / Redo */}
          <div className="inline-flex items-center gap-0.5 p-0.5 rounded-lg bg-canvas-subtle border border-border">
            <button
              onClick={handleUndo}
              disabled={!canUndo}
              title="Undo (Ctrl+Z)"
              className={`rounded-md p-1.5 transition-colors ${canUndo ? 'text-text-primary hover:bg-surface-hover' : 'text-text-muted/50 cursor-not-allowed'}`}
            >
              <Undo2 className="h-3.5 w-3.5" />
            </button>
            <button
              onClick={handleRedo}
              disabled={!canRedo}
              title="Redo (Ctrl+Y)"
              className={`rounded-md p-1.5 transition-colors ${canRedo ? 'text-text-primary hover:bg-surface-hover' : 'text-text-muted/50 cursor-not-allowed'}`}
            >
              <Redo2 className="h-3.5 w-3.5" />
            </button>
          </div>

          {/* Edit Actions */}
          <button
            onClick={handleSplitAtPlayhead}
            title="Split Clip at Playhead (S)"
            className="flex h-8 items-center gap-1 rounded-lg bg-canvas-subtle border border-border px-2.5 text-xs font-medium text-text-primary hover:bg-surface-hover transition-colors"
          >
            <Scissors className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
            <span>Split</span>
          </button>
          <button
            onClick={handleDuplicateSelected}
            disabled={!selectedClipId}
            title="Duplicate Selected Clip (D)"
            className={`flex h-8 items-center gap-1 rounded-lg border px-2.5 text-xs font-medium transition-colors ${selectedClipId ? 'bg-canvas-subtle border-border text-text-primary hover:bg-surface-hover' : 'bg-canvas-subtle/50 border-border/60 text-text-muted/60 cursor-not-allowed'}`}
          >
            <Copy className="h-3.5 w-3.5" />
            <span>Duplicate</span>
          </button>
          <button
            onClick={handleDeleteSelected}
            disabled={!selectedClipId}
            title="Delete Selected Clip (Del)"
            className={`flex h-8 items-center gap-1 rounded-lg border px-2.5 text-xs font-medium transition-colors ${selectedClipId ? 'bg-red-500/10 border-red-500/30 text-red-700 dark:text-red-300 hover:bg-red-500/20' : 'bg-canvas-subtle/50 border-border/60 text-text-muted/60 cursor-not-allowed'}`}
          >
            <Trash2 className="h-3.5 w-3.5" />
            <span>Delete</span>
          </button>
          <button
            onClick={handleRippleDeleteSelected}
            disabled={!selectedClipId}
            title="Ripple Delete Selected Clip (Shift+Del)"
            className={`flex h-8 items-center gap-1 rounded-lg border px-2.5 text-xs font-medium transition-colors ${selectedClipId ? 'bg-rose-500/10 border-rose-500/30 text-rose-700 dark:text-rose-300 hover:bg-rose-500/20' : 'bg-canvas-subtle/50 border-border/60 text-text-muted/60 cursor-not-allowed'}`}
            data-testid="timeline-ripple-delete"
          >
            <Trash2 className="h-3.5 w-3.5 text-rose-600 dark:text-rose-400" />
            <span>Ripple Del</span>
          </button>
          {selectedClip && selectedClip.linked_clip_id ? (
            <button
              onClick={handleUnlinkSelected}
              title="Unlink Synchronized Partner Clip"
              className="flex h-8 items-center gap-1 rounded-lg bg-indigo-500/15 border border-indigo-500/35 px-2.5 text-xs font-medium text-indigo-700 dark:text-indigo-300 hover:bg-indigo-500/25 transition-colors"
              data-testid="timeline-unlink-btn"
            >
              <Unlink className="h-3.5 w-3.5" />
              <span>Unlink</span>
            </button>
          ) : selectedClip ? (
            <button
              onClick={handleLinkSelectedPrompt}
              title="Link with Video/Audio Clip"
              className="flex h-8 items-center gap-1 rounded-lg bg-canvas-subtle border border-border px-2.5 text-xs font-medium text-text-primary hover:bg-surface-hover transition-colors"
              data-testid="timeline-link-btn"
            >
              <Link2 className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
              <span>Link</span>
            </button>
          ) : null}
          <button
            onClick={handleAddTextOverlay}
            title="Add Text Overlay"
            className="flex h-8 items-center gap-1 rounded-lg bg-canvas-subtle border border-border px-2.5 text-xs font-medium text-text-primary hover:bg-surface-hover transition-colors"
          >
            <Type className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
            <span>Add Text</span>
          </button>
          <button
            onClick={handleOpenCandidatesPicker}
            title="Add Discovered Highlight Candidates to Sequence"
            className="flex h-8 items-center gap-1 rounded-lg bg-indigo-500/12 border border-indigo-500/30 px-2.5 text-xs font-medium text-indigo-700 dark:text-indigo-300 hover:bg-indigo-500/20 transition-colors"
          >
            <Sparkles className="h-3.5 w-3.5" />
            <span>Add Highlights</span>
          </button>
          <button
            onClick={handleValidateSequence}
            title="Pre-export sequence validation & clip health check"
            disabled={isValidating}
            className="flex h-8 items-center gap-1 rounded-lg bg-canvas-subtle border border-border px-2.5 text-xs font-medium text-text-primary hover:bg-surface-hover transition-colors disabled:opacity-60"
          >
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
            <span>{isValidating ? 'Validating...' : 'Validate Sequence'}</span>
          </button>

          <button
            onClick={() => setShowCaptionsModal(true)}
            title="Generate Animated Karaoke Captions from Speech Transcripts"
            className="flex h-8 items-center gap-1 rounded-lg bg-indigo-500/12 border border-indigo-500/30 px-2.5 text-xs font-medium text-indigo-700 dark:text-indigo-300 hover:bg-indigo-500/20 transition-colors"
            data-testid="timeline-generate-captions-btn"
          >
            <Captions className="h-3.5 w-3.5" />
            <span>Auto Captions</span>
          </button>
          <div className="inline-flex h-8 items-center gap-0.5 bg-canvas-subtle rounded-lg p-0.5 border border-border">
            <button
              onClick={() => handleExportSidecar('srt')}
              title="Export Subtitles as SubRip (.SRT)"
              className="flex h-full items-center gap-1 rounded-md px-2 text-[10px] font-mono text-text-secondary hover:text-text-primary hover:bg-surface-hover transition-colors"
              data-testid="export-sidecar-srt-btn"
            >
              <FileText className="h-3 w-3 text-indigo-600 dark:text-indigo-400" />
              <span>.SRT</span>
            </button>
            <button
              onClick={() => handleExportSidecar('vtt')}
              title="Export Subtitles as WebVTT (.VTT)"
              className="flex h-full items-center gap-1 rounded-md px-2 text-[10px] font-mono text-text-secondary hover:text-text-primary hover:bg-surface-hover transition-colors"
              data-testid="export-sidecar-vtt-btn"
            >
              <FileText className="h-3 w-3 text-sky-600 dark:text-sky-400" />
              <span>.VTT</span>
            </button>
          </div>

          <div className="h-4 w-px bg-border mx-0.5" />

          {/* Render Timeline Button */}
          <button
            onClick={handleRenderTimeline}
            className="flex h-8 items-center gap-1.5 rounded-lg bg-indigo-600 px-3 text-xs font-medium text-white border border-indigo-500/40 shadow-[inset_0_1px_0_rgba(255,255,255,0.16)] hover:bg-indigo-500 transition-colors"
          >
            <Download className="h-3.5 w-3.5" />
            <span>Render Video</span>
          </button>
        </div>
      </div>

      {/* Render status message */}
      {renderStatus && (
        <div className="flex items-center justify-between bg-amber-500/12 border-b border-amber-500/30 px-4 py-1.5 text-xs text-amber-800 dark:text-amber-200">
          <span>{renderStatus}</span>
          <button onClick={() => setRenderStatus(null)} className="hover:text-text-primary font-medium">✕</button>
        </div>
      )}

      {/* 2. Main Middle Workspace: Preview Monitor & Side Panel */}
      <div className="flex flex-col lg:flex-row flex-1 min-h-0 lg:min-h-[300px] border-b border-border overflow-hidden">
        {/* Left: Preview Monitor */}
        <div className="flex flex-1 min-w-0 flex-col items-center justify-between bg-canvas-subtle p-3.5 relative overflow-hidden">
          {/* Aspect Ratio & Controls Header Row */}
          <div className="w-full flex flex-wrap items-center justify-between gap-2 shrink-0 mb-2">
            <div className="inline-flex items-center gap-1 p-0.5 rounded-lg bg-surface border border-border">
              <span className="text-[11px] text-text-muted px-2">Canvas</span>
              <button
                onClick={() => setAspectRatio('9:16')}
                className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${aspectRatio === '9:16' ? 'bg-indigo-600 text-white' : 'text-text-secondary hover:text-text-primary hover:bg-surface-hover'}`}
              >
                9:16 Portrait
              </button>
              <button
                onClick={() => setAspectRatio('16:9')}
                className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${aspectRatio === '16:9' ? 'bg-indigo-600 text-white' : 'text-text-secondary hover:text-text-primary hover:bg-surface-hover'}`}
              >
                16:9 Landscape
              </button>
            </div>
            <span className="text-[11px] font-mono tabular-nums text-text-muted">
              {timeline.canvas_width}×{timeline.canvas_height} · {timeline.fps} fps
            </span>
          </div>

          {/* Canvas Box */}
          <div
            className={`border border-border bg-black rounded-xl shadow-lg relative flex flex-col items-center justify-center overflow-hidden transition-[width,height] duration-200 max-w-full ${
              aspectRatio === '9:16' ? 'h-[240px] sm:h-[280px] aspect-[9/16]' : 'h-[190px] sm:h-[220px] max-w-[391px] aspect-video'
            }`}
          >
            {activeMediaClip?.source_media_id ? (
              <div className="relative w-full h-full flex items-center justify-center bg-black overflow-hidden">
                <video
                  ref={videoRef}
                  src={`/api/v1/media/${activeMediaClip.source_media_id}/stream`}
                  className="w-full h-full object-cover"
                  playsInline
                  muted={isVideoMuted}
                  style={{
                    filter: videoPreviewFilter,
                    transform: videoPreviewTransform,
                  }}
                  data-testid="timeline-preview-video"
                />
                {/* Vignette Overlay preview */}
                {activeMediaClip.video_props?.effects?.vignette && activeMediaClip.video_props.effects.vignette > 0 ? (
                  <div
                    className="absolute inset-0 pointer-events-none"
                    style={{
                      background: `radial-gradient(circle, transparent ${Math.max(15, 100 - activeMediaClip.video_props.effects.vignette)}%, rgba(0,0,0,${Math.min(0.9, (activeMediaClip.video_props.effects.vignette / 100) * 0.85)}) 100%)`,
                    }}
                    data-testid="preview-vignette-overlay"
                  />
                ) : null}
                {/* Active Clip Title pill */}
                <div className="absolute top-2 left-2 bg-black/75 border border-white/10 px-2 py-0.5 rounded-md text-[10px] font-mono text-white/90 truncate max-w-[160px] pointer-events-none">
                  Preview: {activeMediaClip.name}
                </div>
              </div>
            ) : (
              /* Fallback representation when no video clip is at playhead */
              <div className="text-center p-3">
                <Film className="mx-auto h-8 w-8 text-white/30 mb-1.5" />
                <p className="text-[11px] text-white/75 font-mono">
                  {selectedClip ? `Selected: ${selectedClip.name}` : 'Sequence Preview'}
                </p>
                <p className="text-[10px] text-indigo-300 font-mono tabular-nums mt-0.5">
                  {playheadTime.toFixed(2)}s
                </p>
              </div>
            )}

            {/* Simulated overlays on canvas */}
            {timeline.tracks
              .filter((tr) => tr.is_visible && tr.track_type === 'overlay')
              .flatMap((tr) => tr.clips)
              .filter((cl) => cl.timeline_start <= playheadTime && playheadTime <= cl.timeline_end)
              .map((ov) => {
                if (ov.motion_props?.motion_graphics_preset_id || ov.motion_props?.title_text) {
                  const mp = ov.motion_props;
                  return (
                    <div
                      key={ov.id}
                      className="absolute bottom-4 left-3 rounded px-2.5 py-1.5 shadow-lg border border-white/10 pointer-events-none flex flex-col justify-center animate-fadeIn z-20"
                      style={{
                        backgroundColor: mp.bg_color ? `${mp.bg_color}` : 'rgba(17, 24, 39, 0.9)',
                      }}
                      data-testid="canvas-lower-third-overlay"
                    >
                      <span className="font-bold text-xs leading-tight" style={{ color: mp.primary_color || '#FFFFFF' }}>
                        {mp.title_text || ov.content_props?.text || ov.name}
                      </span>
                      {mp.subtitle_text ? (
                        <span className="text-[10px] leading-tight font-medium" style={{ color: mp.accent_color || '#3B82F6' }}>
                          {mp.subtitle_text}
                        </span>
                      ) : null}
                    </div>
                  );
                }

                const words = ov.content_props?.words;
                const hasWords = words && words.length > 0;
                const animPreset = ov.content_props?.animation_preset || 'karaoke_highlight';
                const baseColor = ov.content_props?.color || '#FFFFFF';
                const hlColor = ov.content_props?.highlight_color || '#FFD700';
                const outlineColor = ov.content_props?.outline_color || '#000000';
                const outlineWidth = ov.content_props?.outline_width ?? 2;
                const textShadow = outlineWidth > 0
                  ? `-${outlineWidth}px -${outlineWidth}px 0 ${outlineColor}, ${outlineWidth}px -${outlineWidth}px 0 ${outlineColor}, -${outlineWidth}px ${outlineWidth}px 0 ${outlineColor}, ${outlineWidth}px ${outlineWidth}px 0 ${outlineColor}`
                  : undefined;

                return (
                  <div
                    key={ov.id}
                    className="absolute bottom-6 left-2 right-2 rounded bg-black/60 px-2 py-1 text-center font-bold shadow text-white border border-indigo-500/40 text-xs pointer-events-none"
                    style={{
                      color: baseColor,
                      textShadow,
                      fontSize: ov.content_props?.font_size ? `${Math.max(10, Math.round(ov.content_props.font_size / 2.5))}px` : '12px',
                    }}
                    data-testid="canvas-caption-overlay"
                  >
                    {hasWords ? (
                      <span className="inline-flex flex-wrap justify-center gap-x-1">
                        {words.map((w, wIdx) => {
                          const isActive = playheadTime >= w.start && playheadTime < w.end;
                          const hasPassed = playheadTime >= w.end;
                          const isHighlighted = isActive || (animPreset !== 'none' && hasPassed);

                          let transform = 'scale(1)';
                          if (isActive && animPreset === 'bounce') {
                            transform = 'scale(1.22)';
                          } else if (isActive && animPreset === 'pop') {
                            transform = 'scale(1.3)';
                          }

                          return (
                            <span
                              key={wIdx}
                              style={{
                                color: isHighlighted ? hlColor : baseColor,
                                transform,
                                transition: 'transform 0.08s ease-out, color 0.08s ease-out',
                                display: 'inline-block',
                              }}
                              className={isActive ? 'font-extrabold' : ''}
                              data-active={isActive ? 'true' : undefined}
                              data-testid="karaoke-word-span"
                            >
                              {w.word}
                            </span>
                          );
                        })}
                      </span>
                    ) : (
                      ov.content_props?.text
                    )}
                  </div>
                );
              })}
          </div>

          {/* Transport Controls */}
          <div className="mt-3 inline-flex items-center gap-2.5 px-3 py-1.5 rounded-xl bg-surface border border-border">
            <button
              onClick={() => setIsPlaying(!isPlaying)}
              className="flex h-8 w-8 items-center justify-center rounded-full bg-indigo-600 text-white border border-indigo-500/40 shadow-[inset_0_1px_0_rgba(255,255,255,0.16)] hover:bg-indigo-500 transition-colors"
              data-testid="timeline-play-toggle"
            >
              {isPlaying ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4 ml-0.5" />}
            </button>
            <button
              onClick={() => setIsVideoMuted(!isVideoMuted)}
              title={isVideoMuted ? 'Unmute Preview' : 'Mute Preview'}
              className="p-1.5 rounded-lg text-text-secondary hover:text-text-primary hover:bg-surface-hover transition-colors"
            >
              {isVideoMuted ? <VolumeX className="h-4 w-4" /> : <Volume2 className="h-4 w-4" />}
            </button>
            <span className="text-xs font-mono tabular-nums text-text-primary">
              {playheadTime.toFixed(2)}s
            </span>
          </div>
        </div>

        {/* Right Side Panel: Inspector & AI Assistant */}
        <div className="w-full lg:w-80 xl:w-96 shrink-0 border-t lg:border-t-0 lg:border-l border-border bg-surface flex flex-col min-h-0">
          {/* Tabs */}
          <div className="flex gap-1 p-1.5 border-b border-border bg-canvas-subtle">
            <button
              onClick={() => setActiveTab('inspector')}
              className={`flex-1 py-2 rounded-lg text-xs font-medium transition-colors ${
                activeTab === 'inspector'
                  ? 'bg-surface border border-border text-text-primary shadow-2xs'
                  : 'border border-transparent text-text-secondary hover:text-text-primary'
              }`}
            >
              <Sliders className="inline mr-1.5 h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
              Inspector
            </button>
            <button
              onClick={() => setActiveTab('ai')}
              className={`flex-1 py-2 rounded-lg text-xs font-medium transition-colors ${
                activeTab === 'ai'
                  ? 'bg-surface border border-border text-text-primary shadow-2xs'
                  : 'border border-transparent text-text-secondary hover:text-text-primary'
              }`}
            >
              <Sparkles className="inline mr-1.5 h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
              AI Editor
            </button>
          </div>

          {/* Inspector Tab Content */}
          {activeTab === 'inspector' && (
            <div className="flex-1 overflow-y-auto p-4 space-y-4 text-xs">
              {selectedClip ? (
                <>
                  <div>
                    <label className="text-text-secondary font-semibold block mb-1">Clip Name</label>
                    <input
                      type="text"
                      value={selectedClip.name}
                      onChange={(e) =>
                        updateTimelineClipProps(currentProject.id, timeline.id, selectedClip.id, {
                          name: e.target.value,
                        }).then((up) => {
                          setTimeline((prev) =>
                            prev
                              ? {
                                  ...prev,
                                  tracks: prev.tracks.map((tr) => ({
                                    ...tr,
                                    clips: tr.clips.map((c) => (c.id === up.id ? up : c)),
                                  })),
                                }
                              : null
                          );
                        })
                      }
                      className="w-full rounded bg-surface-hover border border-border px-2 py-1 text-text-primary text-xs"
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <span className="text-text-secondary block mb-0.5">Start Time</span>
                      <span className="font-mono text-text-primary">{selectedClip.timeline_start.toFixed(2)}s</span>
                    </div>
                    <div>
                      <span className="text-text-secondary block mb-0.5">Duration</span>
                      <span className="font-mono text-text-primary">{getClipDuration(selectedClip).toFixed(2)}s</span>
                    </div>
                  </div>

                  {/* Sequence Reordering */}
                  <div className="bg-canvas-subtle p-2.5 rounded-lg border border-border space-y-1.5">
                    <span className="text-text-secondary font-semibold block text-[11px] flex items-center justify-between">
                      <span>Clip Sequencing</span>
                      {selectedClip.candidate_id && (
                        <span className="bg-indigo-500/20 text-indigo-700 dark:text-indigo-300 border border-indigo-500/35 text-[9px] px-1.5 py-0.5 rounded font-mono">
                          Candidate
                        </span>
                      )}
                    </span>
                    <div className="flex gap-2">
                      <button
                        onClick={() => handleMoveClip('left')}
                        className="flex-1 flex items-center justify-center gap-1 bg-surface-hover hover:bg-surface-active border border-border py-1.5 rounded text-text-primary hover:text-text-primary transition"
                        title="Move clip earlier in timeline order"
                      >
                        <ArrowLeft className="h-3 w-3" />
                        <span>Move Left</span>
                      </button>
                      <button
                        onClick={() => handleMoveClip('right')}
                        className="flex-1 flex items-center justify-center gap-1 bg-surface-hover hover:bg-surface-active border border-border py-1.5 rounded text-text-primary hover:text-text-primary transition"
                        title="Move clip later in timeline order"
                      >
                        <span>Move Right</span>
                        <ArrowRight className="h-3 w-3" />
                      </button>
                    </div>
                  </div>

                  {/* Source Trimming */}
                  {selectedClip.clip_type === 'video' && (
                    <div className="grid grid-cols-2 gap-2 bg-canvas-subtle p-2 rounded-lg border border-border">
                      <div>
                        <label className="text-text-secondary block mb-0.5 text-[10px]">Source In (s)</label>
                        <input
                          type="number"
                          step="0.1"
                          value={selectedClip.source_in}
                          onChange={(e) => {
                            const val = parseFloat(e.target.value);
                            if (!isNaN(val)) {
                              trimTimelineClip(currentProject.id, timeline.id, {
                                clip_id: selectedClip.id,
                                new_source_in: val,
                              }).then((up: TimelineClip) => {
                                setTimeline((prev) =>
                                  prev
                                    ? {
                                        ...prev,
                                        tracks: prev.tracks.map((tr) => ({
                                          ...tr,
                                          clips: tr.clips.map((c) => (c.id === up.id ? up : c)),
                                        })),
                                      }
                                    : null
                                );
                              });
                            }
                          }}
                          className="w-full rounded bg-surface border border-border px-1.5 py-0.5 text-xs text-text-primary font-mono"
                        />
                      </div>
                      <div>
                        <label className="text-text-secondary block mb-0.5 text-[10px]">Source Out (s)</label>
                        <input
                          type="number"
                          step="0.1"
                          value={selectedClip.source_out}
                          onChange={(e) => {
                            const val = parseFloat(e.target.value);
                            if (!isNaN(val)) {
                              trimTimelineClip(currentProject.id, timeline.id, {
                                clip_id: selectedClip.id,
                                new_source_out: val,
                              }).then((up: TimelineClip) => {
                                setTimeline((prev) =>
                                  prev
                                    ? {
                                        ...prev,
                                        tracks: prev.tracks.map((tr) => ({
                                          ...tr,
                                          clips: tr.clips.map((c) => (c.id === up.id ? up : c)),
                                        })),
                                      }
                                    : null
                                );
                              });
                            }
                          }}
                          className="w-full rounded bg-surface border border-border px-1.5 py-0.5 text-xs text-text-primary font-mono"
                        />
                      </div>
                    </div>
                  )}

                  {/* Volume Slider */}
                  <div>
                    <div className="flex justify-between text-text-secondary mb-1">
                      <span>Audio Volume</span>
                      <span>{Math.round(selectedClip.volume * 100)}%</span>
                    </div>
                    <input
                      type="range"
                      min="0"
                      max="2"
                      step="0.05"
                      value={selectedClip.volume}
                      onChange={(e) =>
                        updateTimelineClipProps(currentProject.id, timeline.id, selectedClip.id, {
                          volume: parseFloat(e.target.value),
                        }).then((up) => {
                          setTimeline((prev) =>
                            prev
                              ? {
                                  ...prev,
                                  tracks: prev.tracks.map((tr) => ({
                                    ...tr,
                                    clips: tr.clips.map((c) => (c.id === up.id ? up : c)),
                                  })),
                                }
                              : null
                          );
                        })
                      }
                      className="w-full accent-indigo-500"
                    />
                  </div>

                  {/* Audio Fades (In / Out) */}
                  {(selectedClip.clip_type === 'audio' || selectedClip.clip_type === 'video') && (
                    <div className="bg-canvas-subtle p-2.5 rounded-lg border border-border space-y-2">
                      <span className="text-text-secondary font-semibold block text-[11px]">Audio Fades & Pacing</span>
                      <div className="grid grid-cols-2 gap-2">
                        <div>
                          <label className="text-text-secondary block mb-0.5 text-[10px]">Fade In (s)</label>
                          <input
                            type="number"
                            step="0.1"
                            min="0"
                            max={getClipDuration(selectedClip)}
                            value={selectedClip.audio_props?.fade_in || 0.0}
                            onChange={(e) => {
                              const val = Math.max(0, parseFloat(e.target.value) || 0);
                              updateTimelineClipProps(currentProject.id, timeline.id, selectedClip.id, {
                                audio_props: { ...selectedClip.audio_props, fade_in: val },
                              }).then((up) => {
                                setTimeline((prev) =>
                                  prev
                                    ? {
                                        ...prev,
                                        tracks: prev.tracks.map((tr) => ({
                                          ...tr,
                                          clips: tr.clips.map((c) => (c.id === up.id ? up : c)),
                                        })),
                                      }
                                    : null
                                );
                              });
                            }}
                            className="w-full rounded bg-surface border border-border px-1.5 py-0.5 text-xs text-text-primary font-mono"
                            data-testid="clip-fade-in-input"
                          />
                        </div>
                        <div>
                          <label className="text-text-secondary block mb-0.5 text-[10px]">Fade Out (s)</label>
                          <input
                            type="number"
                            step="0.1"
                            min="0"
                            max={getClipDuration(selectedClip)}
                            value={selectedClip.audio_props?.fade_out || 0.0}
                            onChange={(e) => {
                              const val = Math.max(0, parseFloat(e.target.value) || 0);
                              updateTimelineClipProps(currentProject.id, timeline.id, selectedClip.id, {
                                audio_props: { ...selectedClip.audio_props, fade_out: val },
                              }).then((up) => {
                                setTimeline((prev) =>
                                  prev
                                    ? {
                                        ...prev,
                                        tracks: prev.tracks.map((tr) => ({
                                          ...tr,
                                          clips: tr.clips.map((c) => (c.id === up.id ? up : c)),
                                        })),
                                      }
                                    : null
                                );
                              });
                            }}
                            className="w-full rounded bg-surface border border-border px-1.5 py-0.5 text-xs text-text-primary font-mono"
                            data-testid="clip-fade-out-input"
                          />
                        </div>
                      </div>
                    </div>
                  )}

                  {/* Linked Clip Status */}
                  <div className="bg-canvas-subtle p-2.5 rounded-lg border border-border space-y-2">
                    <div className="flex items-center justify-between text-[11px]">
                      <span className="text-text-secondary font-semibold">Clip Linking</span>
                      <span className="text-[10px] font-mono text-text-secondary">
                        {selectedClip.linked_clip_id ? 'Linked' : 'Independent'}
                      </span>
                    </div>
                    {selectedClip.linked_clip_id ? (
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[10px] text-amber-800 dark:text-amber-300 font-mono truncate">
                          🔗 Partner: {selectedClip.linked_clip_id}
                        </span>
                        <button
                          onClick={handleUnlinkSelected}
                          className="px-2 py-1 rounded bg-surface-hover hover:bg-surface-active text-text-primary text-[10px] border border-border"
                        >
                          Unlink
                        </button>
                      </div>
                    ) : (
                      <button
                        onClick={handleLinkSelectedPrompt}
                        className="w-full py-1.5 rounded bg-surface-hover hover:bg-surface-active text-text-primary text-xs border border-border flex items-center justify-center gap-1.5"
                      >
                        <Link2 className="h-3 w-3 text-amber-400" />
                        <span>Pair with Video/Audio Clip</span>
                      </button>
                    )}
                  </div>

                  {/* Speed Slider */}
                  <div>
                    <div className="flex justify-between text-text-secondary mb-1">
                      <span>Playback Speed</span>
                      <span>{selectedClip.speed}x</span>
                    </div>
                    <input
                      type="range"
                      min="0.5"
                      max="2"
                      step="0.1"
                      value={selectedClip.speed}
                      onChange={(e) =>
                        updateTimelineClipProps(currentProject.id, timeline.id, selectedClip.id, {
                          speed: parseFloat(e.target.value),
                        }).then((up) => {
                          setTimeline((prev) =>
                            prev
                              ? {
                                  ...prev,
                                  tracks: prev.tracks.map((tr) => ({
                                    ...tr,
                                    clips: tr.clips.map((c) => (c.id === up.id ? up : c)),
                                  })),
                                }
                              : null
                          );
                        })
                      }
                      className="w-full accent-indigo-500"
                    />
                  </div>

                  {/* Visual Effects & Color Grading (P3.3) */}
                  {selectedClip.clip_type === 'video' && (
                    <div className="border-t border-border pt-3 space-y-3" data-testid="video-effects-inspector">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center space-x-1.5">
                          <Palette className="h-4 w-4 text-indigo-400" />
                          <span className="font-semibold text-indigo-700 dark:text-indigo-300 text-xs">Visual Effects & Color Grading</span>
                        </div>
                        <button
                          type="button"
                          onClick={handleResetVideoProps}
                          className="px-2 py-0.5 rounded bg-surface-hover hover:bg-surface-active text-text-secondary hover:text-text-primary text-[10px] flex items-center space-x-1 border border-border"
                          data-testid="btn-reset-video-effects"
                        >
                          <RotateCcw className="h-2.5 w-2.5" />
                          <span>Reset</span>
                        </button>
                      </div>

                      {/* Style Presets */}
                      <div className="space-y-1">
                        <span className="text-[10px] font-medium text-text-secondary">Effect Presets</span>
                        <div className="flex flex-wrap gap-1">
                          {(videoEffectPresets.length > 0
                            ? videoEffectPresets
                            : [
                                { id: 'default', name: 'Default', description: '', color_grading: { brightness: 0, contrast: 0, saturation: 0, gamma: 1.0, temperature: 0, tint: 0 }, effects: { blur: 0, sharpen: 0, vignette: 0, is_grayscale: false, preset_id: 'default' } },
                                { id: 'cinematic_warm', name: 'Cinematic Warm', description: '', color_grading: { brightness: 5, contrast: 15, saturation: 10, gamma: 1.05, temperature: 25, tint: 5 }, effects: { blur: 0, sharpen: 1.0, vignette: 20, is_grayscale: false, preset_id: 'cinematic_warm' } },
                                { id: 'noir_bw', name: 'Noir B&W', description: '', color_grading: { brightness: 0, contrast: 30, saturation: -100, gamma: 0.95, temperature: 0, tint: 0 }, effects: { blur: 0, sharpen: 1.5, vignette: 35, is_grayscale: true, preset_id: 'noir_bw' } },
                                { id: 'vibrant_punch', name: 'Vibrant Punch', description: '', color_grading: { brightness: 0, contrast: 20, saturation: 35, gamma: 1.0, temperature: 5, tint: 0 }, effects: { blur: 0, sharpen: 1.2, vignette: 10, is_grayscale: false, preset_id: 'vibrant_punch' } },
                                { id: 'moody_cool', name: 'Moody Cool', description: '', color_grading: { brightness: -5, contrast: 10, saturation: -15, gamma: 0.9, temperature: -30, tint: -10 }, effects: { blur: 0, sharpen: 0.8, vignette: 25, is_grayscale: false, preset_id: 'moody_cool' } },
                                { id: 'cyberpunk', name: 'Cyberpunk', description: '', color_grading: { brightness: 5, contrast: 25, saturation: 40, gamma: 1.1, temperature: -20, tint: 30 }, effects: { blur: 0, sharpen: 2.0, vignette: 30, is_grayscale: false, preset_id: 'cyberpunk' } },
                                { id: 'vintage_sepia', name: 'Vintage Sepia', description: '', color_grading: { brightness: -5, contrast: 10, saturation: -40, gamma: 1.0, temperature: 40, tint: 15 }, effects: { blur: 0.5, sharpen: 0, vignette: 30, is_grayscale: false, preset_id: 'vintage_sepia' } },
                                { id: 'soft_focus', name: 'Soft Focus', description: '', color_grading: { brightness: 10, contrast: -10, saturation: -10, gamma: 1.1, temperature: 10, tint: 0 }, effects: { blur: 3.0, sharpen: 0, vignette: 15, is_grayscale: false, preset_id: 'soft_focus' } },
                              ]
                          ).map((preset) => {
                            const isCurrent = (selectedClip.video_props?.effects?.preset_id || 'default') === preset.id;
                            return (
                              <button
                                key={preset.id}
                                type="button"
                                onClick={() => handleApplyVideoPreset(preset as VideoEffectPreset)}
                                className={`px-2 py-0.5 rounded text-[10px] transition border ${
                                  isCurrent
                                    ? 'bg-indigo-500/20 border-indigo-500/60 text-indigo-700 dark:text-indigo-200 font-semibold'
                                    : 'bg-canvas-subtle border-border text-text-secondary hover:text-text-primary hover:bg-surface-active'
                                }`}
                                data-testid={`preset-pill-${preset.id}`}
                              >
                                {preset.name}
                              </button>
                            );
                          })}
                        </div>
                      </div>

                      {/* Color Grading Sliders */}
                      <div className="bg-surface-hover p-2.5 rounded-lg border border-border space-y-2">
                        <span className="text-[10px] font-semibold text-text-secondary block">Color Grading</span>

                        {/* Brightness */}
                        <div>
                          <div className="flex justify-between text-[10px] text-text-secondary mb-0.5">
                            <span>Brightness</span>
                            <span className="font-mono">{selectedClip.video_props?.color_grading?.brightness ?? 0}</span>
                          </div>
                          <input
                            type="range"
                            min="-100"
                            max="100"
                            step="1"
                            value={selectedClip.video_props?.color_grading?.brightness ?? 0}
                            onChange={(e) =>
                              handleUpdateVideoProps(selectedClip.id, {
                                color_grading: {
                                  brightness: parseInt(e.target.value),
                                },
                              })
                            }
                            className="w-full accent-indigo-500 h-1"
                            data-testid="slider-brightness"
                          />
                        </div>

                        {/* Contrast */}
                        <div>
                          <div className="flex justify-between text-[10px] text-text-secondary mb-0.5">
                            <span>Contrast</span>
                            <span className="font-mono">{selectedClip.video_props?.color_grading?.contrast ?? 0}</span>
                          </div>
                          <input
                            type="range"
                            min="-100"
                            max="100"
                            step="1"
                            value={selectedClip.video_props?.color_grading?.contrast ?? 0}
                            onChange={(e) =>
                              handleUpdateVideoProps(selectedClip.id, {
                                color_grading: {
                                  contrast: parseInt(e.target.value),
                                },
                              })
                            }
                            className="w-full accent-indigo-500 h-1"
                            data-testid="slider-contrast"
                          />
                        </div>

                        {/* Saturation */}
                        <div>
                          <div className="flex justify-between text-[10px] text-text-secondary mb-0.5">
                            <span>Saturation</span>
                            <span className="font-mono">{selectedClip.video_props?.color_grading?.saturation ?? 0}</span>
                          </div>
                          <input
                            type="range"
                            min="-100"
                            max="100"
                            step="1"
                            value={selectedClip.video_props?.color_grading?.saturation ?? 0}
                            onChange={(e) =>
                              handleUpdateVideoProps(selectedClip.id, {
                                color_grading: {
                                  saturation: parseInt(e.target.value),
                                },
                              })
                            }
                            className="w-full accent-indigo-500 h-1"
                            data-testid="slider-saturation"
                          />
                        </div>

                        {/* Gamma */}
                        <div>
                          <div className="flex justify-between text-[10px] text-text-secondary mb-0.5">
                            <span>Gamma</span>
                            <span className="font-mono">{(selectedClip.video_props?.color_grading?.gamma ?? 1.0).toFixed(2)}</span>
                          </div>
                          <input
                            type="range"
                            min="0.2"
                            max="2.5"
                            step="0.05"
                            value={selectedClip.video_props?.color_grading?.gamma ?? 1.0}
                            onChange={(e) =>
                              handleUpdateVideoProps(selectedClip.id, {
                                color_grading: {
                                  gamma: parseFloat(e.target.value),
                                },
                              })
                            }
                            className="w-full accent-indigo-500 h-1"
                            data-testid="slider-gamma"
                          />
                        </div>

                        {/* Temperature */}
                        <div>
                          <div className="flex justify-between text-[10px] text-text-secondary mb-0.5">
                            <span>Temperature (Cool ↔ Warm)</span>
                            <span className="font-mono">{selectedClip.video_props?.color_grading?.temperature ?? 0}</span>
                          </div>
                          <input
                            type="range"
                            min="-100"
                            max="100"
                            step="1"
                            value={selectedClip.video_props?.color_grading?.temperature ?? 0}
                            onChange={(e) =>
                              handleUpdateVideoProps(selectedClip.id, {
                                color_grading: {
                                  temperature: parseInt(e.target.value),
                                },
                              })
                            }
                            className="w-full accent-indigo-500 h-1"
                            data-testid="slider-temperature"
                          />
                        </div>

                        {/* Tint */}
                        <div>
                          <div className="flex justify-between text-[10px] text-text-secondary mb-0.5">
                            <span>Tint (Green ↔ Magenta)</span>
                            <span className="font-mono">{selectedClip.video_props?.color_grading?.tint ?? 0}</span>
                          </div>
                          <input
                            type="range"
                            min="-100"
                            max="100"
                            step="1"
                            value={selectedClip.video_props?.color_grading?.tint ?? 0}
                            onChange={(e) =>
                              handleUpdateVideoProps(selectedClip.id, {
                                color_grading: {
                                  tint: parseInt(e.target.value),
                                },
                              })
                            }
                            className="w-full accent-indigo-500 h-1"
                            data-testid="slider-tint"
                          />
                        </div>
                      </div>

                      {/* Stylization & Blur/Vignette */}
                      <div className="bg-surface-hover p-2.5 rounded-lg border border-border space-y-2">
                        <span className="text-[10px] font-semibold text-text-secondary block">Stylization & Effects</span>

                        {/* Grayscale Toggle */}
                        <div className="flex items-center justify-between">
                          <span className="text-[10px] text-text-secondary">Black & White (B&W)</span>
                          <input
                            type="checkbox"
                            checked={Boolean(selectedClip.video_props?.effects?.is_grayscale)}
                            onChange={(e) =>
                              handleUpdateVideoProps(selectedClip.id, {
                                effects: {
                                  is_grayscale: e.target.checked,
                                },
                              })
                            }
                            className="accent-indigo-500 rounded"
                            data-testid="toggle-grayscale"
                          />
                        </div>

                        {/* Blur */}
                        <div>
                          <div className="flex justify-between text-[10px] text-text-secondary mb-0.5">
                            <span>Blur</span>
                            <span className="font-mono">{(selectedClip.video_props?.effects?.blur ?? 0).toFixed(1)}px</span>
                          </div>
                          <input
                            type="range"
                            min="0"
                            max="20"
                            step="0.5"
                            value={selectedClip.video_props?.effects?.blur ?? 0}
                            onChange={(e) =>
                              handleUpdateVideoProps(selectedClip.id, {
                                effects: {
                                  blur: parseFloat(e.target.value),
                                },
                              })
                            }
                            className="w-full accent-indigo-500 h-1"
                            data-testid="slider-blur"
                          />
                        </div>

                        {/* Sharpen */}
                        <div>
                          <div className="flex justify-between text-[10px] text-text-secondary mb-0.5">
                            <span>Sharpen</span>
                            <span className="font-mono">{(selectedClip.video_props?.effects?.sharpen ?? 0).toFixed(1)}</span>
                          </div>
                          <input
                            type="range"
                            min="0"
                            max="5"
                            step="0.2"
                            value={selectedClip.video_props?.effects?.sharpen ?? 0}
                            onChange={(e) =>
                              handleUpdateVideoProps(selectedClip.id, {
                                effects: {
                                  sharpen: parseFloat(e.target.value),
                                },
                              })
                            }
                            className="w-full accent-indigo-500 h-1"
                            data-testid="slider-sharpen"
                          />
                        </div>

                        {/* Vignette */}
                        <div>
                          <div className="flex justify-between text-[10px] text-text-secondary mb-0.5">
                            <span>Vignette</span>
                            <span className="font-mono">{selectedClip.video_props?.effects?.vignette ?? 0}%</span>
                          </div>
                          <input
                            type="range"
                            min="0"
                            max="100"
                            step="1"
                            value={selectedClip.video_props?.effects?.vignette ?? 0}
                            onChange={(e) =>
                              handleUpdateVideoProps(selectedClip.id, {
                                effects: {
                                  vignette: parseInt(e.target.value),
                                },
                              })
                            }
                            className="w-full accent-indigo-500 h-1"
                            data-testid="slider-vignette"
                          />
                        </div>
                      </div>

                      {/* In-Clip Video Fades */}
                      <div className="bg-surface-hover p-2.5 rounded-lg border border-border space-y-2">
                        <span className="text-[10px] font-semibold text-text-secondary block">Video In-Clip Fades</span>
                        <div className="grid grid-cols-2 gap-2">
                          <div>
                            <label className="text-text-secondary block mb-0.5 text-[10px]">Fade In (s)</label>
                            <input
                              type="number"
                              step="0.1"
                              min="0"
                              max={getClipDuration(selectedClip)}
                              value={selectedClip.video_props?.fade_in || 0.0}
                              onChange={(e) => {
                                const val = Math.max(0, parseFloat(e.target.value) || 0);
                                handleUpdateVideoProps(selectedClip.id, {
                                  fade_in: val,
                                });
                              }}
                              className="w-full rounded bg-surface border border-border px-1.5 py-0.5 text-xs text-text-primary font-mono"
                              data-testid="input-video-fade-in"
                            />
                          </div>
                          <div>
                            <label className="text-text-secondary block mb-0.5 text-[10px]">Fade Out (s)</label>
                            <input
                              type="number"
                              step="0.1"
                              min="0"
                              max={getClipDuration(selectedClip)}
                              value={selectedClip.video_props?.fade_out || 0.0}
                              onChange={(e) => {
                                const val = Math.max(0, parseFloat(e.target.value) || 0);
                                handleUpdateVideoProps(selectedClip.id, {
                                  fade_out: val,
                                });
                              }}
                              className="w-full rounded bg-surface border border-border px-1.5 py-0.5 text-xs text-text-primary font-mono"
                              data-testid="input-video-fade-out"
                            />
                          </div>
                        </div>
                      </div>
                    </div>
                  )}

                  {/* Transform, Speed Ramping & Motion Graphics Drawer (P3.4) */}
                  {(selectedClip.clip_type === 'video' || selectedClip.clip_type === 'text' || selectedClip.clip_type === 'overlay') && (
                    <div className="border-t border-border pt-3 space-y-4" data-testid="transform-motion-drawer">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center space-x-1.5">
                          <Sliders className="h-4 w-4 text-cyan-400" />
                          <span className="font-semibold text-cyan-700 dark:text-cyan-300 text-xs">Transform & Motion</span>
                        </div>
                        <span className="px-1.5 py-0.5 rounded text-[9px] bg-cyan-950 border border-cyan-500/40 text-cyan-700 dark:text-cyan-300 font-mono">
                          P3.4 Motion
                        </span>
                      </div>

                      {/* Section 1: Spatial Transform Keyframing */}
                      {selectedClip.clip_type === 'video' && (
                        <div className="space-y-2 bg-canvas-subtle p-2.5 rounded border border-border">
                          <div className="flex items-center justify-between">
                            <span className="text-[11px] font-medium text-text-secondary">Spatial Keyframes</span>
                            <button
                              onClick={handleAddKeyframe}
                              className="px-2 py-0.5 rounded bg-indigo-500/20 hover:bg-indigo-500/30 text-indigo-700 dark:text-indigo-200 border border-indigo-500/40 text-[10px] font-medium flex items-center space-x-1 transition"
                              data-testid="add-keyframe-btn"
                            >
                              <span>◆</span>
                              <span>+ Keyframe</span>
                            </button>
                          </div>

                          {/* Keyframe selector pills if any keyframes exist */}
                          {selectedClip.motion_props?.keyframes && selectedClip.motion_props.keyframes.length > 0 ? (
                            <div className="flex flex-wrap gap-1.5 pt-1">
                              {selectedClip.motion_props.keyframes.map((kf) => {
                                const isSel = currentKeyframe?.id === kf.id;
                                return (
                                  <button
                                    key={kf.id}
                                    onClick={() => {
                                      setSelectedKeyframeId(kf.id);
                                      setPlayheadTime(selectedClip.timeline_start + kf.time_offset);
                                    }}
                                    className={`px-2 py-0.5 rounded text-[10px] font-mono transition flex items-center space-x-1 border ${
                                      isSel
                                        ? 'bg-indigo-500 text-white font-bold border-white'
                                        : 'bg-surface-hover text-text-secondary border-border hover:border-border-focus'
                                    }`}
                                    data-testid="keyframe-pill"
                                  >
                                    <span>◆</span>
                                    <span>{kf.time_offset.toFixed(2)}s</span>
                                  </button>
                                );
                              })}
                            </div>
                          ) : (
                            <p className="text-[10px] text-text-muted italic">No keyframes on this clip. Click "+ Keyframe" to pin transform at playhead.</p>
                          )}

                          {/* Selected Keyframe Inspector */}
                          {currentKeyframe && (
                            <div className="pt-2 space-y-2 border-t border-border">
                              <div className="flex items-center justify-between text-[10px] text-text-secondary">
                                <span>Editing Keyframe at <strong className="text-white">{currentKeyframe.time_offset.toFixed(2)}s</strong></span>
                                <button
                                  onClick={() => handleDeleteKeyframe(currentKeyframe.id)}
                                  className="text-red-400 hover:text-red-700 dark:text-red-300 text-[10px] flex items-center space-x-1"
                                  data-testid="delete-keyframe-btn"
                                >
                                  <Trash2 className="h-3 w-3" />
                                  <span>Remove</span>
                                </button>
                              </div>

                              <div className="grid grid-cols-2 gap-2">
                                <div>
                                  <label className="text-text-secondary block mb-0.5 text-[10px]">Position X ({currentKeyframe.x}px)</label>
                                  <input
                                    type="range"
                                    min="-500"
                                    max="500"
                                    step="5"
                                    value={currentKeyframe.x}
                                    onChange={(e) => handleUpdateKeyframe(currentKeyframe.id, { x: parseFloat(e.target.value) || 0 })}
                                    className="w-full h-1 bg-border rounded-lg appearance-none cursor-pointer accent-indigo-500"
                                    data-testid="keyframe-pos-x"
                                  />
                                </div>
                                <div>
                                  <label className="text-text-secondary block mb-0.5 text-[10px]">Position Y ({currentKeyframe.y}px)</label>
                                  <input
                                    type="range"
                                    min="-500"
                                    max="500"
                                    step="5"
                                    value={currentKeyframe.y}
                                    onChange={(e) => handleUpdateKeyframe(currentKeyframe.id, { y: parseFloat(e.target.value) || 0 })}
                                    className="w-full h-1 bg-border rounded-lg appearance-none cursor-pointer accent-indigo-500"
                                    data-testid="keyframe-pos-y"
                                  />
                                </div>
                              </div>

                              <div className="grid grid-cols-2 gap-2">
                                <div>
                                  <label className="text-text-secondary block mb-0.5 text-[10px]">Scale ({Math.round(currentKeyframe.scale * 100)}%)</label>
                                  <input
                                    type="range"
                                    min="0.2"
                                    max="3.0"
                                    step="0.05"
                                    value={currentKeyframe.scale}
                                    onChange={(e) => handleUpdateKeyframe(currentKeyframe.id, { scale: parseFloat(e.target.value) || 1.0 })}
                                    className="w-full h-1 bg-border rounded-lg appearance-none cursor-pointer accent-indigo-500"
                                    data-testid="keyframe-scale"
                                  />
                                </div>
                                <div>
                                  <label className="text-text-secondary block mb-0.5 text-[10px]">Rotation ({currentKeyframe.rotation}°)</label>
                                  <input
                                    type="range"
                                    min="-180"
                                    max="180"
                                    step="5"
                                    value={currentKeyframe.rotation}
                                    onChange={(e) => handleUpdateKeyframe(currentKeyframe.id, { rotation: parseFloat(e.target.value) || 0 })}
                                    className="w-full h-1 bg-border rounded-lg appearance-none cursor-pointer accent-indigo-500"
                                    data-testid="keyframe-rotation"
                                  />
                                </div>
                              </div>

                              <div>
                                <label className="text-text-secondary block mb-0.5 text-[10px]">Transition Easing</label>
                                <select
                                  value={currentKeyframe.easing}
                                  onChange={(e) => handleUpdateKeyframe(currentKeyframe.id, { easing: e.target.value as KeyframeEasing })}
                                  className="w-full rounded bg-surface-hover border border-border px-2 py-1 text-xs text-text-primary"
                                  data-testid="keyframe-easing"
                                >
                                  <option value="linear">Linear</option>
                                  <option value="ease_in">Ease In (Accelerate)</option>
                                  <option value="ease_out">Ease Out (Decelerate)</option>
                                  <option value="ease_in_out">Ease In-Out (Smooth)</option>
                                </select>
                              </div>
                            </div>
                          )}
                        </div>
                      )}

                      {/* Section 2: Speed Ramping Engine */}
                      {selectedClip.clip_type === 'video' && (
                        <div className="space-y-2 bg-canvas-subtle p-2.5 rounded border border-border">
                          <div className="flex items-center justify-between">
                            <span className="text-[11px] font-medium text-text-secondary">Speed Ramping & Curve</span>
                            {selectedClip.motion_props?.speed_segments && selectedClip.motion_props.speed_segments.length > 0 ? (
                              <span className="text-[9px] px-1.5 py-0.2 rounded bg-cyan-500/20 text-cyan-700 dark:text-cyan-300 border border-cyan-500/40 font-mono">
                                {selectedClip.motion_props.speed_segments.length} segments
                              </span>
                            ) : (
                              <span className="text-[9px] text-text-muted font-mono">{selectedClip.speed}x constant</span>
                            )}
                          </div>

                          <div className="flex space-x-1.5">
                            <select
                              value={speedRampPreset}
                              onChange={(e) => setSpeedRampPreset(e.target.value)}
                              className="flex-1 rounded bg-surface-hover border border-border px-2 py-1 text-xs text-text-primary"
                              data-testid="speed-ramp-preset"
                            >
                              <option value="hero">Hero Ramp (1.0x → 0.5x Slow-Mo → 1.5x)</option>
                              <option value="bullet_time">Bullet Time (1.0x → 0.25x Matrix → 2.0x)</option>
                              <option value="slow_motion">Smooth Slow-Mo (0.5x constant)</option>
                              <option value="fast_forward">Fast Forward (2.0x constant)</option>
                            </select>
                            <button
                              onClick={() => handleApplySpeedCurve(speedRampPreset)}
                              className="px-2.5 py-1 rounded bg-cyan-600 hover:bg-cyan-500 text-white font-medium text-xs transition"
                              data-testid="apply-speed-curve-btn"
                            >
                              Apply
                            </button>
                            <button
                              onClick={handleClearSpeedCurve}
                              className="px-2 py-1 rounded bg-surface-hover hover:bg-surface-active text-text-secondary text-xs border border-border transition"
                              title="Reset to 1.0x constant speed"
                              data-testid="reset-speed-curve-btn"
                            >
                              Reset
                            </button>
                          </div>
                        </div>
                      )}

                      {/* Section 3: Motion Graphics & Lower Thirds Templates */}
                      <div className="space-y-2 bg-canvas-subtle p-2.5 rounded border border-border">
                        <div className="flex items-center justify-between">
                          <span className="text-[11px] font-medium text-text-secondary">Motion Graphics & Lower Thirds</span>
                          <span className="text-[9px] text-text-secondary font-mono">libass</span>
                        </div>

                        <div>
                          <label className="text-text-secondary block mb-0.5 text-[10px]">Template Preset</label>
                          <select
                            value={selectedMotionPresetId}
                            onChange={(e) => {
                              setSelectedMotionPresetId(e.target.value);
                              const p = motionPresets.find((mp) => mp.id === e.target.value);
                              if (p) {
                                try {
                                  const d = JSON.parse(p.template_data_json);
                                  if (d.title) setMotionTitle(d.title);
                                  if (d.subtitle) setMotionSubtitle(d.subtitle);
                                } catch {}
                              }
                            }}
                            className="w-full rounded bg-surface-hover border border-border px-2 py-1 text-xs text-text-primary"
                            data-testid="motion-preset-select"
                          >
                            {motionPresets.length > 0 ? (
                              motionPresets.map((p) => (
                                <option key={p.id} value={p.id}>
                                  {p.name} ({p.category})
                                </option>
                              ))
                            ) : (
                              <>
                                <option value="mg_preset_lower_third_minimal">Minimal Clean Lower Third</option>
                                <option value="mg_preset_lower_third_gradient">Cyber Neon Lower Third</option>
                                <option value="mg_preset_title_bold_center">Cinematic Bold Title</option>
                                <option value="mg_preset_banner_breaking">Highlight Ribbon Banner</option>
                              </>
                            )}
                          </select>
                        </div>

                        <div className="grid grid-cols-2 gap-2">
                          <div>
                            <label className="text-text-secondary block mb-0.5 text-[10px]">Title Text</label>
                            <input
                              type="text"
                              placeholder="Presenter Name / Title"
                              value={motionTitle}
                              onChange={(e) => setMotionTitle(e.target.value)}
                              className="w-full rounded bg-surface border border-border px-2 py-1 text-xs text-text-primary"
                              data-testid="motion-title-input"
                            />
                          </div>
                          <div>
                            <label className="text-text-secondary block mb-0.5 text-[10px]">Subtitle Text</label>
                            <input
                              type="text"
                              placeholder="Role / Location"
                              value={motionSubtitle}
                              onChange={(e) => setMotionSubtitle(e.target.value)}
                              className="w-full rounded bg-surface border border-border px-2 py-1 text-xs text-text-primary"
                              data-testid="motion-subtitle-input"
                            />
                          </div>
                        </div>

                        <button
                          onClick={() => handleApplyMotionPreset(selectedMotionPresetId)}
                          className="w-full py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 border border-indigo-500/40 shadow-[inset_0_1px_0_rgba(255,255,255,0.14)] text-white font-medium text-xs transition-colors flex items-center justify-center space-x-1"
                          data-testid="apply-motion-preset-btn"
                        >
                          <Sparkles className="h-3.5 w-3.5" />
                          <span>Apply Motion Graphics Overlay</span>
                        </button>
                      </div>
                    </div>
                  )}

                  {/* Subtitle & Caption Styler / Text Overlay Properties (P3.2) */}
                  {(selectedClip.clip_type === 'text' || selectedClip.clip_type === 'caption') && (
                    <div className="border-t border-border pt-3 space-y-3" data-testid="subtitle-styler-inspector">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center space-x-1.5">
                          <Captions className="h-4 w-4 text-indigo-400" />
                          <span className="font-semibold text-indigo-700 dark:text-indigo-300 text-xs">
                            {selectedClip.clip_type === 'caption' ? 'Subtitle & Caption Styler' : 'Text Overlay'}
                          </span>
                        </div>
                        {selectedClip.clip_type === 'caption' && (
                          <span className="px-1.5 py-0.5 rounded text-[9px] bg-indigo-500/15 border border-indigo-500/40 text-indigo-700 dark:text-indigo-300 font-mono">
                            P3.2 Karaoke
                          </span>
                        )}
                      </div>

                      {/* Style Preset Selector Pills */}
                      {captionPresets.length > 0 && (
                        <div>
                          <label className="text-text-secondary block mb-1 text-[10px] font-semibold">Style Presets</label>
                          <div className="grid grid-cols-2 gap-1.5">
                            {captionPresets.map((preset) => (
                              <button
                                key={preset.id}
                                onClick={() => {
                                  const updatedProps = {
                                    ...selectedClip.content_props,
                                    font_family: preset.font_family,
                                    font_size: preset.font_size,
                                    color: preset.color,
                                    highlight_color: preset.highlight_color,
                                    outline_color: preset.outline_color,
                                    outline_width: preset.outline_width,
                                    shadow_color: preset.shadow_color,
                                    shadow_depth: preset.shadow_depth,
                                    animation_preset: preset.animation_preset,
                                    margin_v: preset.margin_v,
                                  };
                                  updateTimelineClipProps(currentProject.id, timeline.id, selectedClip.id, {
                                    content_props: updatedProps,
                                  }).then((up) => {
                                    setTimeline((prev) =>
                                      prev
                                        ? {
                                            ...prev,
                                            tracks: prev.tracks.map((tr) => ({
                                              ...tr,
                                              clips: tr.clips.map((c) => (c.id === up.id ? up : c)),
                                            })),
                                          }
                                        : null
                                    );
                                  });
                                }}
                                className="px-2 py-1 rounded text-[10px] text-left border border-border bg-surface-hover hover:bg-surface-hover transition flex items-center justify-between"
                                title={`Apply ${preset.name} preset`}
                              >
                                <span className="text-text-primary truncate">{preset.name}</span>
                                <div className="flex space-x-1 shrink-0 ml-1">
                                  <span className="w-2 h-2 rounded-full border border-border" style={{ backgroundColor: preset.color }} />
                                  <span className="w-2 h-2 rounded-full border border-border" style={{ backgroundColor: preset.highlight_color }} />
                                </div>
                              </button>
                            ))}
                          </div>
                        </div>
                      )}

                      {/* Animation Preset Dropdown */}
                      <div>
                        <label className="text-text-secondary block mb-1 text-[10px]">Animation Effect</label>
                        <select
                          value={selectedClip.content_props.animation_preset || 'karaoke_highlight'}
                          onChange={(e) =>
                            updateTimelineClipProps(currentProject.id, timeline.id, selectedClip.id, {
                              content_props: { ...selectedClip.content_props, animation_preset: e.target.value as CaptionAnimationPreset },
                            }).then((up) => {
                              setTimeline((prev) =>
                                prev
                                  ? {
                                      ...prev,
                                      tracks: prev.tracks.map((tr) => ({
                                        ...tr,
                                        clips: tr.clips.map((c) => (c.id === up.id ? up : c)),
                                      })),
                                    }
                                  : null
                              );
                            })
                          }
                          className="w-full rounded bg-surface-hover border border-border px-2 py-1 text-text-primary text-xs"
                          data-testid="caption-animation-preset-select"
                        >
                          <option value="karaoke_highlight">Karaoke Highlight (Word by Word)</option>
                          <option value="smooth_color">Smooth Color Sweep</option>
                          <option value="bounce">Kinetic Word Bounce</option>
                          <option value="pop">Kinetic Word Pop</option>
                          <option value="none">Static (No Animation)</option>
                        </select>
                      </div>

                      {/* Color Palette (Base, Highlight, Outline) */}
                      <div className="grid grid-cols-3 gap-2">
                        <div>
                          <label className="text-text-secondary block mb-1 text-[10px]">Base Color</label>
                          <div className="flex items-center space-x-1">
                            <input
                              type="color"
                              value={selectedClip.content_props.color || '#FFFFFF'}
                              onChange={(e) =>
                                updateTimelineClipProps(currentProject.id, timeline.id, selectedClip.id, {
                                  content_props: { ...selectedClip.content_props, color: e.target.value },
                                }).then((up) => {
                                  setTimeline((prev) =>
                                    prev
                                      ? {
                                          ...prev,
                                          tracks: prev.tracks.map((tr) => ({
                                            ...tr,
                                            clips: tr.clips.map((c) => (c.id === up.id ? up : c)),
                                          })),
                                        }
                                      : null
                                  );
                                })
                              }
                              className="h-6 w-8 rounded border border-border bg-transparent cursor-pointer"
                              data-testid="caption-base-color-picker"
                            />
                            <span className="text-[10px] text-text-secondary font-mono truncate">{selectedClip.content_props.color || '#FFF'}</span>
                          </div>
                        </div>

                        <div>
                          <label className="text-text-secondary block mb-1 text-[10px]">Highlight</label>
                          <div className="flex items-center space-x-1">
                            <input
                              type="color"
                              value={selectedClip.content_props.highlight_color || '#FFD700'}
                              onChange={(e) =>
                                updateTimelineClipProps(currentProject.id, timeline.id, selectedClip.id, {
                                  content_props: { ...selectedClip.content_props, highlight_color: e.target.value },
                                }).then((up) => {
                                  setTimeline((prev) =>
                                    prev
                                      ? {
                                          ...prev,
                                          tracks: prev.tracks.map((tr) => ({
                                            ...tr,
                                            clips: tr.clips.map((c) => (c.id === up.id ? up : c)),
                                          })),
                                        }
                                      : null
                                  );
                                })
                              }
                              className="h-6 w-8 rounded border border-border bg-transparent cursor-pointer"
                              data-testid="caption-highlight-color-picker"
                            />
                            <span className="text-[10px] text-text-secondary font-mono truncate">{selectedClip.content_props.highlight_color || '#FFD700'}</span>
                          </div>
                        </div>

                        <div>
                          <label className="text-text-secondary block mb-1 text-[10px]">Outline</label>
                          <div className="flex items-center space-x-1">
                            <input
                              type="color"
                              value={selectedClip.content_props.outline_color || '#000000'}
                              onChange={(e) =>
                                updateTimelineClipProps(currentProject.id, timeline.id, selectedClip.id, {
                                  content_props: { ...selectedClip.content_props, outline_color: e.target.value },
                                }).then((up) => {
                                  setTimeline((prev) =>
                                    prev
                                      ? {
                                          ...prev,
                                          tracks: prev.tracks.map((tr) => ({
                                            ...tr,
                                            clips: tr.clips.map((c) => (c.id === up.id ? up : c)),
                                          })),
                                        }
                                      : null
                                  );
                                })
                              }
                              className="h-6 w-8 rounded border border-border bg-transparent cursor-pointer"
                              data-testid="caption-outline-color-picker"
                            />
                            <span className="text-[10px] text-text-secondary font-mono truncate">{selectedClip.content_props.outline_color || '#000'}</span>
                          </div>
                        </div>
                      </div>

                      {/* Font Size & Margin V */}
                      <div className="grid grid-cols-2 gap-2">
                        <div>
                          <label className="text-text-secondary block mb-1 text-[10px]">Font Size ({selectedClip.content_props.font_size || 48}pt)</label>
                          <input
                            type="range"
                            min="12"
                            max="72"
                            value={Math.max(12, Math.min(72, selectedClip.content_props.font_size || 48))}
                            onChange={(e) => {
                              const rawVal = parseInt(e.target.value, 10);
                              const clampedVal = Math.max(12, Math.min(72, isNaN(rawVal) ? 48 : rawVal));
                              updateTimelineClipProps(currentProject.id, timeline.id, selectedClip.id, {
                                content_props: { ...selectedClip.content_props, font_size: clampedVal },
                              }).then((up) => {
                                setTimeline((prev) =>
                                  prev
                                    ? {
                                        ...prev,
                                        tracks: prev.tracks.map((tr) => ({
                                          ...tr,
                                          clips: tr.clips.map((c) => (c.id === up.id ? up : c)),
                                        })),
                                      }
                                    : null
                                );
                              });
                            }}
                            className="w-full accent-indigo-500 h-1"
                          />
                        </div>

                        <div>
                          <label className="text-text-secondary block mb-1 text-[10px]">Outline ({selectedClip.content_props.outline_width ?? 2}px)</label>
                          <input
                            type="range"
                            min="0"
                            max="6"
                            step="0.5"
                            value={selectedClip.content_props.outline_width ?? 2}
                            onChange={(e) =>
                              updateTimelineClipProps(currentProject.id, timeline.id, selectedClip.id, {
                                content_props: { ...selectedClip.content_props, outline_width: parseFloat(e.target.value) },
                              }).then((up) => {
                                setTimeline((prev) =>
                                  prev
                                    ? {
                                        ...prev,
                                        tracks: prev.tracks.map((tr) => ({
                                          ...tr,
                                          clips: tr.clips.map((c) => (c.id === up.id ? up : c)),
                                        })),
                                      }
                                    : null
                                );
                              })
                            }
                            className="w-full accent-indigo-500 h-1"
                          />
                        </div>
                      </div>

                      {/* Text Content */}
                      <div>
                        <label className="text-text-secondary block mb-1 text-[10px]">Text Content</label>
                        <textarea
                          rows={2}
                          value={selectedClip.content_props.text}
                          onChange={(e) =>
                            updateTimelineClipProps(currentProject.id, timeline.id, selectedClip.id, {
                              content_props: { ...selectedClip.content_props, text: e.target.value },
                            }).then((up) => {
                              setTimeline((prev) =>
                                prev
                                  ? {
                                      ...prev,
                                      tracks: prev.tracks.map((tr) => ({
                                        ...tr,
                                        clips: tr.clips.map((c) => (c.id === up.id ? up : c)),
                                      })),
                                    }
                                  : null
                              );
                            })
                          }
                          className="w-full rounded bg-surface-hover border border-border px-2 py-1 text-text-primary text-xs"
                          data-testid="caption-text-content-input"
                        />
                      </div>

                      {/* Word Timing List */}
                      {selectedClip.content_props.words && selectedClip.content_props.words.length > 0 && (
                        <div className="bg-surface-hover p-2 rounded border border-border space-y-1.5">
                          <div className="flex items-center justify-between text-[10px]">
                            <span className="font-semibold text-text-secondary">Word Timings ({selectedClip.content_props.words.length} words)</span>
                            <span className="text-text-muted font-mono">Conditioned</span>
                          </div>
                          <div className="max-h-28 overflow-y-auto space-y-1 text-[10px] font-mono pr-1">
                            {selectedClip.content_props.words.map((w, idx) => (
                              <div key={idx} className="flex items-center justify-between bg-canvas-subtle px-1.5 py-0.5 rounded text-text-secondary">
                                <span className="font-sans font-medium text-indigo-700 dark:text-indigo-300">{w.word}</span>
                                <span className="text-text-muted tabular-nums">
                                  {w.start.toFixed(2)}s → {w.end.toFixed(2)}s ({((w.end - w.start) * 1000).toFixed(0)}ms)
                                </span>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      {/* Merge with Next Caption button */}
                      {selectedClip.clip_type === 'caption' && (
                        <button
                          onClick={() => handleMergeCaptions(selectedClip.id)}
                          className="w-full py-1.5 rounded-lg bg-indigo-500/15 hover:bg-indigo-500/25 border border-indigo-500/30 text-indigo-700 dark:text-indigo-200 text-xs flex items-center justify-center space-x-1 transition-colors"
                          data-testid="merge-caption-btn"
                        >
                          <Captions className="h-3 w-3 text-indigo-400" />
                          <span>Merge with Next Caption Clip</span>
                        </button>
                      )}
                    </div>
                  )}
                </>
              ) : (
                <div className="text-center py-12 text-text-muted">
                  Select a clip on the timeline to inspect and edit properties.
                </div>
              )}
            </div>
          )}

          {/* AI Editor Tab Content */}
          {activeTab === 'ai' && (
            <div className="flex flex-1 flex-col overflow-hidden relative">
              {/* AI Assistant Sub-Header with Version History Drawer Toggle */}
              <div className="flex items-center justify-between border-b border-border bg-surface px-3 py-1.5 text-xs shrink-0">
                <div className="flex items-center space-x-1.5 text-text-secondary">
                  <Sparkles className="h-3.5 w-3.5 text-indigo-400" />
                  <span className="font-medium text-[11px]">AI Assistant</span>
                </div>
                <button
                  onClick={() => setShowVersionDrawer(!showVersionDrawer)}
                  className={`flex items-center space-x-1 rounded px-2 py-0.5 text-[11px] font-medium transition ${
                    showVersionDrawer
                      ? 'bg-amber-500/20 text-amber-800 dark:text-amber-300 border border-amber-500/40'
                      : 'bg-surface-hover text-text-secondary hover:text-text-primary border border-border'
                  }`}
                  title="Toggle Plan Version History Drawer"
                >
                  <History className="h-3 w-3 text-amber-400" />
                  <span>Version History ({plans.length})</span>
                </button>
              </div>

              {/* Version History Drawer (ZEZ-080) */}
              {showVersionDrawer ? (
                <div className="flex-1 flex flex-col overflow-hidden bg-surface">
                  <div className="flex items-center justify-between border-b border-border px-3 py-2 bg-surface">
                    <div>
                      <div className="text-xs font-semibold text-text-primary flex items-center space-x-1.5">
                        <History className="h-3.5 w-3.5 text-amber-400" />
                        <span>Plan Version History</span>
                      </div>
                      <p className="text-[10px] text-text-secondary mt-0.5">
                        {plans.length} plan {plans.length === 1 ? 'version' : 'versions'} recorded
                      </p>
                    </div>
                    <button
                      onClick={() => setShowVersionDrawer(false)}
                      className="rounded p-1 text-text-secondary hover:text-text-primary hover:bg-surface-hover transition"
                      aria-label="Close Version History Drawer"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>

                  <div className="flex-1 overflow-y-auto p-3 space-y-3 text-xs">
                    {plans.length === 0 ? (
                      <div className="text-center py-12 text-text-muted text-xs">
                        <History className="mx-auto h-8 w-8 text-text-muted mb-2" />
                        <p>No edit plan versions yet.</p>
                        <p className="text-[10px] text-text-muted mt-1">
                          Ask AI to edit clips to generate versioned edit plans.
                        </p>
                      </div>
                    ) : (
                      plans.map((p) => {
                        const isRestoring = restoringPlanId === p.id;
                        const statusColors: Record<string, string> = {
                          executed: 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 border-emerald-500/35',
                          approved: 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300 border-emerald-500/35',
                          proposed: 'bg-amber-500/12 text-amber-800 dark:text-amber-300 border-amber-800/60',
                          rejected: 'bg-surface-hover text-text-secondary border-border',
                          failed: 'bg-rose-500/12 text-rose-700 dark:text-rose-300 border-rose-500/35',
                        };
                        const statusStyle = statusColors[p.status] || 'bg-surface-hover text-text-secondary border-border';

                        return (
                          <div
                            key={p.id}
                            className="rounded-lg border border-border bg-canvas p-3 space-y-2 hover:border-border transition"
                          >
                            <div className="flex items-center justify-between text-[10px]">
                              <span className="font-mono text-text-secondary">
                                Rev #{p.target_revision}
                              </span>
                              <div className="flex items-center space-x-2">
                                <span className="text-text-muted">
                                  {new Date(p.created_at).toLocaleTimeString([], {
                                    hour: '2-digit',
                                    minute: '2-digit',
                                    second: '2-digit',
                                  })}
                                </span>
                                <span
                                  className={`rounded px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider border ${statusStyle}`}
                                >
                                  {p.status}
                                </span>
                              </div>
                            </div>

                            <p className="text-xs text-text-primary font-medium leading-snug">
                              &ldquo;{p.user_instruction}&rdquo;
                            </p>

                            {p.explanation && (
                              <p className="text-[10px] text-text-secondary leading-normal">
                                {p.explanation}
                              </p>
                            )}

                            {/* Operations diff breakdown */}
                            <div className="space-y-1 pt-1">
                              <span className="text-[10px] font-semibold text-text-secondary uppercase tracking-wider block">
                                Operations ({p.operations.length})
                              </span>
                              {p.operations.map((op, idx) => (
                                <div
                                  key={idx}
                                  className="rounded bg-surface border border-border px-2 py-1 text-[10px] text-text-secondary flex items-start space-x-1.5"
                                >
                                  <span className="text-amber-400">•</span>
                                  <span className="break-words">{op.description}</span>
                                </div>
                              ))}
                            </div>

                            {/* 1-Click Restore to this Version */}
                            <button
                              onClick={() => handleRestorePlan(p.id)}
                              disabled={isRestoring}
                              className="w-full mt-2 flex items-center justify-center space-x-1.5 rounded bg-surface-hover hover:bg-surface-active border border-border hover:border-amber-500/50 py-1.5 text-[11px] font-medium text-text-primary hover:text-text-primary transition disabled:opacity-50"
                            >
                              <RotateCcw className={`h-3 w-3 text-amber-400 ${isRestoring ? 'animate-spin' : ''}`} />
                              <span>{isRestoring ? 'Restoring version...' : 'Restore to this version'}</span>
                            </button>
                          </div>
                        );
                      })
                    )}
                  </div>
                </div>
              ) : (
                <>
                  {/* Message Feed */}
                  <div className="flex-1 overflow-y-auto p-3 space-y-3 text-xs">
                    {aiConversation?.messages.map((m) => (
                      <div
                        key={m.id}
                        className={`rounded p-2.5 max-w-[90%] ${
                          m.role === 'user'
                            ? 'ml-auto bg-amber-600/30 text-amber-100 border border-amber-500/30'
                            : 'bg-canvas-subtle text-text-primary border border-border'
                        }`}
                      >
                        <div className="text-[10px] text-text-secondary mb-0.5 font-semibold">
                          {m.role === 'user' ? 'You' : 'ZezEdit AI'}
                        </div>
                        <div>{m.content}</div>

                        {/* Proposed Plan Box */}
                        {m.plan && m.plan.status === 'proposed' && (
                          <div className="mt-2.5 rounded bg-surface border border-amber-500/40 p-2.5 space-y-2">
                            <div className="flex items-center text-amber-400 font-semibold text-[11px]">
                              <Sparkles className="mr-1.5 h-3.5 w-3.5" />
                              Proposed Editing Plan
                            </div>
                            <p className="text-text-secondary text-[10px]">{m.plan.explanation}</p>

                            {/* Operations list */}
                            <div className="space-y-1.5">
                              {m.plan.operations.map((op, idx) => (
                                <div key={idx} className="rounded bg-canvas-subtle border border-border p-1.5 text-[10px] text-text-secondary space-y-1">
                                  <div className="flex items-center justify-between">
                                    <span className="font-mono text-[9px] font-semibold text-amber-400 bg-amber-500/12 border border-amber-800/60 px-1.5 py-0.5 rounded">
                                      {op.command_type}
                                    </span>
                                  </div>
                                  <p className="text-text-primary">• {op.description}</p>
                                </div>
                              ))}
                            </div>

                            {/* Warnings */}
                            {m.plan.warnings.length > 0 && (
                              <div className="flex items-start text-amber-400/90 text-[10px] bg-amber-500/10 border border-amber-500/30 rounded p-1.5">
                                <AlertTriangle className="mr-1.5 h-3.5 w-3.5 shrink-0 text-amber-400 mt-0.5" />
                                <span>{m.plan.warnings.join(' ')}</span>
                              </div>
                            )}

                            {/* Action buttons */}
                            <div className="flex space-x-2 pt-1">
                              <button
                                onClick={() => handleApprovePlan(m.plan!.id)}
                                className="flex-1 rounded bg-indigo-600 py-1.5 text-center font-semibold text-white hover:bg-indigo-500 transition"
                              >
                                Approve & Execute
                              </button>
                              <button
                                onClick={() => handleRejectPlan(m.plan!.id)}
                                className="rounded bg-surface-hover hover:bg-surface-active px-3 py-1.5 text-text-secondary hover:text-text-primary transition"
                              >
                                Reject
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    ))}

                    {aiLoading && (
                      <div className="flex items-center space-x-2 text-text-secondary text-xs py-2">
                        <Sparkles className="h-4 w-4 animate-spin text-indigo-400" />
                        <span>ZezEdit AI is analyzing sequence...</span>
                      </div>
                    )}
                  </div>

                  {/* Suggestions Chips */}
                  <div className="border-t border-border p-2 flex flex-wrap gap-1.5 bg-canvas-subtle">
                    <button
                      onClick={() => handleSendAIMessage('Assemble teaser from highlights')}
                      className="rounded-full bg-amber-500/10 hover:bg-amber-500/20 text-amber-800 dark:text-amber-300 border border-amber-500/30 px-2.5 py-0.5 text-[10px] transition"
                    >
                      ✨ Assemble teaser
                    </button>
                    <button
                      onClick={() => handleSendAIMessage('Remove silences and tighten dialogue pacing')}
                      className="rounded-full bg-surface-hover hover:bg-surface-active px-2.5 py-0.5 text-[10px] text-text-secondary transition"
                    >
                      ⚡ Tighten pacing
                    </button>
                    <button
                      onClick={() => handleSendAIMessage('Split clip at playhead')}
                      className="rounded-full bg-surface-hover hover:bg-surface-active px-2.5 py-0.5 text-[10px] text-text-secondary transition"
                    >
                      ✂️ Split at playhead
                    </button>
                    <button
                      onClick={() => handleSendAIMessage('Add text overlay "Watch this!"')}
                      className="rounded-full bg-surface-hover hover:bg-surface-active px-2.5 py-0.5 text-[10px] text-text-secondary transition"
                    >
                      💬 Add text overlay
                    </button>
                    <button
                      onClick={() => handleSendAIMessage('Shorten this clip')}
                      className="rounded-full bg-surface-hover hover:bg-surface-active px-2.5 py-0.5 text-[10px] text-text-secondary transition"
                    >
                      Shorten clip
                    </button>
                  </div>

                  {/* Input Area */}
                  <div className="border-t border-border p-2 flex items-center space-x-2 bg-surface">
                    <input
                      type="text"
                      placeholder="Ask AI to trim, split, add text..."
                      value={aiInput}
                      onChange={(e) => setAiInput(e.target.value)}
                      onKeyDown={(e) => e.key === 'Enter' && handleSendAIMessage()}
                      className="flex-1 rounded bg-surface-hover border border-border px-2.5 py-1.5 text-xs text-text-primary placeholder:text-text-muted focus:outline-none focus:border-indigo-500"
                    />
                    <button
                      onClick={() => handleSendAIMessage()}
                      disabled={aiLoading || !aiInput.trim()}
                      className="rounded bg-indigo-600 p-1.5 text-white hover:bg-indigo-500 disabled:opacity-50"
                    >
                      <Send className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      </div>

      {/* 3. Bottom: Multi-Track Timeline Canvas */}
      <div className="h-72 flex flex-col bg-canvas border-t border-border select-none overflow-hidden">
        {/* Timeline Control Strip */}
        <div className="flex h-8 items-center justify-between border-b border-border bg-canvas-subtle px-4 text-xs text-text-secondary">
          <div className="flex items-center space-x-3">
            <span className="font-semibold text-text-secondary">Tracks ({timeline.tracks.length})</span>
            <button
              onClick={() => handleAddTrack('video')}
              className="hover:text-indigo-400 flex items-center space-x-1 transition-colors"
            >
              <Plus className="h-3 w-3" />
              <span>Video</span>
            </button>
            <button
              onClick={() => handleAddTrack('audio')}
              className="hover:text-indigo-400 flex items-center space-x-1 transition-colors"
            >
              <Plus className="h-3 w-3" />
              <span>Audio</span>
            </button>
            <button
              onClick={() => handleAddTrack('overlay')}
              className="hover:text-indigo-400 flex items-center space-x-1 transition-colors"
            >
              <Plus className="h-3 w-3" />
              <span>Overlay</span>
            </button>
          </div>

          <div className="flex items-center space-x-4">
            {/* Ripple Mode Toggle */}
            <button
              onClick={() => setRippleMode(!rippleMode)}
              className={`flex items-center space-x-1 rounded px-2 py-0.5 text-xs font-semibold border transition ${
                rippleMode
                  ? 'bg-indigo-500/20 border-indigo-500/50 text-indigo-700 dark:text-indigo-300'
                  : 'bg-surface-hover border-border text-text-secondary hover:text-text-primary'
              }`}
              title="Toggle Ripple Editing mode (shifts subsequent clips when editing/deleting)"
              data-testid="timeline-ripple-toggle"
            >
              <span>Ripple: {rippleMode ? 'ON' : 'OFF'}</span>
            </button>

            {/* Snapping */}
            <button
              onClick={() => setSnapping(!snapping)}
              className={`flex items-center space-x-1 transition-colors ${snapping ? 'text-indigo-400' : 'text-text-muted'}`}
            >
              <span>Snap</span>
            </button>

            {/* Zoom */}
            <div className="flex items-center space-x-1">
              <ZoomOut
                className="h-3.5 w-3.5 cursor-pointer hover:text-text-primary"
                onClick={() => setZoomLevel((z) => Math.max(20, z - 10))}
              />
              <input
                type="range"
                min="20"
                max="120"
                value={zoomLevel}
                onChange={(e) => setZoomLevel(parseInt(e.target.value))}
                className="w-16 accent-indigo-500"
              />
              <ZoomIn
                className="h-3.5 w-3.5 cursor-pointer hover:text-text-primary"
                onClick={() => setZoomLevel((z) => Math.min(120, z + 10))}
              />
            </div>
          </div>
        </div>

        {/* Tracks + Lanes Container */}
        <div className="flex flex-1 overflow-x-auto overflow-y-auto" ref={timelineContainerRef}>
          {/* Track Headers (Fixed left column) */}
          <div className="w-64 shrink-0 border-r border-border bg-surface z-20">
            {/* Ruler header spacer */}
            <div className="h-7 border-b border-border bg-canvas-subtle px-3 flex items-center justify-between text-[11px] font-medium text-text-muted">
              <span>Tracks</span>
              <span>Mix</span>
            </div>

            {/* Headers for each track */}
            {timeline.tracks.map((tr) => (
              <div
                key={tr.id}
                className="flex flex-col justify-center h-16 border-b border-border px-3 hover:bg-surface-hover/50 space-y-1.5 transition-colors"
              >
                {/* Row 1: Track title + Solo / Mute / Lock / Add / Delete */}
                <div className="flex items-center justify-between">
                  <div className="flex items-center space-x-1.5 truncate max-w-[120px]">
                    {tr.track_type === 'video' ? (
                      <Film className="h-3.5 w-3.5 text-blue-400 shrink-0" />
                    ) : tr.track_type === 'audio' ? (
                      <Volume2 className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
                    ) : tr.track_subtype === 'caption' || tr.name.toLowerCase().includes('caption') ? (
                      <Captions className="h-3.5 w-3.5 text-indigo-400 shrink-0" />
                    ) : (
                      <Type className="h-3.5 w-3.5 text-indigo-400 shrink-0" />
                    )}
                    <span className="text-xs font-semibold truncate text-text-primary">{tr.name}</span>
                    {(tr.track_subtype === 'caption' || tr.name.toLowerCase().includes('caption')) && (
                      <span className="text-[9px] px-1 py-0.2 rounded bg-indigo-500/15 border border-indigo-500/40 text-indigo-700 dark:text-indigo-300 font-mono" data-testid="caption-track-badge">
                        CC
                      </span>
                    )}
                  </div>

                  <div className="flex items-center space-x-1">
                    {/* Solo Button (S) */}
                    <button
                      onClick={() => handleToggleTrackSolo(tr)}
                      title="Solo Track (S) - isolations matrix"
                      className={`px-1.5 py-0.5 rounded text-[10px] font-bold uppercase transition ${
                        tr.is_solo ? 'bg-amber-500 text-black font-extrabold shadow' : 'bg-surface-hover text-text-secondary hover:text-text-primary'
                      }`}
                      data-testid="track-solo-btn"
                    >
                      S
                    </button>
                    {/* Mute Button (M) */}
                    <button
                      onClick={() => handleToggleTrackMute(tr)}
                      title="Mute Track (M)"
                      className={`px-1.5 py-0.5 rounded text-[10px] font-bold uppercase transition ${
                        tr.is_muted ? 'bg-red-500 text-white font-extrabold shadow' : 'bg-surface-hover text-text-secondary hover:text-text-primary'
                      }`}
                      data-testid="track-mute-btn"
                    >
                      M
                    </button>
                    <button
                      onClick={() => handleToggleTrackLock(tr)}
                      title={tr.is_locked ? 'Unlock Track' : 'Lock Track'}
                      className={`p-1 hover:text-text-primary ${tr.is_locked ? 'text-amber-400' : 'text-text-muted'}`}
                    >
                      {tr.is_locked ? <Lock className="h-3 w-3" /> : <Unlock className="h-3 w-3" />}
                    </button>
                    <button
                      onClick={() => handleToggleTrackVisibility(tr)}
                      title={tr.is_visible ? 'Hide Track' : 'Show Track'}
                      className={`p-1 hover:text-text-primary ${tr.is_visible ? 'text-text-secondary' : 'text-text-muted'}`}
                    >
                      {tr.is_visible ? <Eye className="h-3 w-3" /> : <EyeOff className="h-3 w-3" />}
                    </button>
                    <button
                      onClick={() => {
                        setTargetTrackForAdd(tr.id);
                        setShowMediaModal(true);
                      }}
                      title="Add Media to Track"
                      className="p-1 text-text-secondary hover:text-indigo-400"
                    >
                      <Plus className="h-3 w-3" />
                    </button>
                    <button
                      onClick={() => handleDeleteTrack(tr.id)}
                      title="Delete Track"
                      className="p-1 text-text-muted hover:text-red-400"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </div>
                </div>

                {/* Row 2: Gain Fader + Pan / Ducking + Pack */}
                <div className="flex items-center justify-between space-x-2 text-[10px]">
                  {/* Volume Slider */}
                  <div className="flex items-center space-x-1 min-w-0" title={`Track Volume: ${Math.round((tr.volume ?? 1.0) * 100)}%`}>
                    <span className="text-[9px] text-text-secondary font-mono">Vol</span>
                    <input
                      type="range"
                      min="0"
                      max="2"
                      step="0.05"
                      value={tr.volume ?? 1.0}
                      onChange={(e) => handleUpdateTrackVolume(tr, parseFloat(e.target.value))}
                      className="w-12 accent-indigo-500 h-1"
                      data-testid="track-volume-slider"
                    />
                  </div>

                  {/* Pan Slider */}
                  <div className="flex items-center space-x-1 min-w-0" title={`Pan: ${(tr.pan ?? 0) === 0 ? 'C' : (tr.pan ?? 0) < 0 ? `L${Math.round(Math.abs(tr.pan ?? 0) * 100)}` : `R${Math.round((tr.pan ?? 0) * 100)}`}`}>
                    <span className="text-[9px] text-text-secondary font-mono">Pan</span>
                    <input
                      type="range"
                      min="-1"
                      max="1"
                      step="0.1"
                      value={tr.pan ?? 0.0}
                      onChange={(e) => handleUpdateTrackPan(tr, parseFloat(e.target.value))}
                      className="w-10 accent-indigo-500 h-1"
                      data-testid="track-pan-slider"
                    />
                  </div>

                  {/* Ducking toggle on audio tracks */}
                  {tr.track_type === 'audio' && (
                    <button
                      onClick={() => handleToggleTrackDucking(tr)}
                      title={tr.ducking_enabled ? `Sidechain Ducking Active (against ${tr.ducking_source_track_id || 'Voice'})` : 'Enable Sidechain Ducking'}
                      className={`px-1.5 py-0.5 rounded text-[9px] font-mono border transition ${
                        tr.ducking_enabled ? 'bg-indigo-600 text-white border-indigo-400 font-bold' : 'bg-surface-hover text-text-secondary border-border hover:text-text-primary'
                      }`}
                      data-testid="track-ducking-toggle"
                    >
                      Duck
                    </button>
                  )}

                  {/* Close Gaps (Pack) button */}
                  <button
                    onClick={() => handleCloseGapsOnTrack(tr.id)}
                    title="Close empty gaps between clips on this track"
                    className="text-[9px] text-text-secondary hover:text-indigo-400 px-1 py-0.5 rounded bg-canvas-subtle hover:bg-surface-active border border-border"
                  >
                    Pack
                  </button>
                </div>
              </div>
            ))}
          </div>

          {/* Timeline Lanes & Canvas */}
          <div
            className="flex-1 relative bg-canvas overflow-x-visible cursor-pointer"
            style={{ width: `${totalRulerWidth}px` }}
            onClick={(e) => {
              const rect = e.currentTarget.getBoundingClientRect();
              const clickX = e.clientX - rect.left;
              const newTime = Math.max(0, clickX / zoomLevel);
              setPlayheadTime(newTime);
            }}
          >
            {/* Time Ruler */}
            <div className="h-7 border-b border-border bg-canvas-subtle flex relative">
              {Array.from({ length: Math.ceil(timelineDuration) + 1 }).map((_, sec) => (
                <div
                  key={sec}
                  className="absolute top-0 bottom-0 border-l border-border text-[10px] font-mono tabular-nums text-text-muted pl-1.5 pt-1"
                  style={{ left: `${sec * zoomLevel}px` }}
                >
                  {sec % 5 === 0 ? `${sec}s` : ''}
                </div>
              ))}
            </div>

            {/* Playhead Vertical Line */}
            <div
              className="absolute top-0 bottom-0 w-0.5 bg-indigo-500 z-30 pointer-events-none"
              style={{ left: `${playheadTime * zoomLevel}px` }}
            >
              <div className="w-2 h-2.5 bg-indigo-500 -ml-[3px] rounded-b-sm" />
            </div>

            {/* Track Lanes */}
            {timeline.tracks.map((tr) => (
              <div
                key={tr.id}
                className="h-16 border-b border-border relative flex items-center"
              >
                {/* Clips in this track */}
                {tr.clips.map((clip) => {
                  const left = clip.timeline_start * zoomLevel;
                  const width = Math.max(12, getClipDuration(clip) * zoomLevel);
                  const isSelected = clip.id === selectedClipId;
                  const hasLink = Boolean(clip.linked_clip_id);

                  let bgColor = 'bg-blue-500/15 border-blue-500/45 text-blue-950 dark:text-blue-100';
                  if (clip.clip_type === 'audio') {
                    bgColor = 'bg-emerald-500/15 border-emerald-500/45 text-emerald-950 dark:text-emerald-100';
                  } else if (clip.clip_type === 'text') {
                    bgColor = 'bg-amber-500/15 border-amber-500/45 text-amber-950 dark:text-amber-100';
                  } else if (clip.clip_type === 'caption') {
                    bgColor = 'bg-indigo-500/15 border-indigo-500/45 text-indigo-950 dark:text-indigo-100';
                  }

                  return (
                    <div
                      key={clip.id}
                      onClick={(e) => {
                        e.stopPropagation();
                        setSelectedClipId(clip.id);
                        setSelectedTrackId(tr.id);
                      }}
                      className={`absolute top-1.5 bottom-1.5 rounded-lg border px-2 flex items-center justify-between text-xs overflow-hidden select-none cursor-pointer transition-colors shadow-2xs ${bgColor} ${
                        isSelected ? 'ring-2 ring-indigo-500 ring-offset-1 ring-offset-[var(--color-canvas)]' : ''
                      }`}
                      style={{ left: `${left}px`, width: `${width}px` }}
                      data-testid={clip.clip_type === 'caption' ? "caption-clip-element" : "timeline-clip-element"}
                    >
                      {/* Waveform Canvas for audio and video clips */}
                      {(clip.clip_type === 'audio' || clip.clip_type === 'video') && clip.source_media_id && (
                        <AudioWaveformCanvas
                          mediaAssetId={clip.source_media_id}
                          projectId={currentProject?.id}
                          duration={getClipDuration(clip)}
                          sourceIn={clip.source_in}
                          sourceOut={clip.source_out}
                          width={width}
                          height={58}
                          volume={clip.volume}
                          color={clip.clip_type === 'audio' ? 'rgba(52, 211, 153, 0.45)' : 'rgba(96, 165, 250, 0.35)'}
                        />
                      )}

                      {/* Spatial Keyframe markers on clip lane (P3.4) */}
                      {clip.motion_props?.keyframes && clip.motion_props.keyframes.length > 0 && (
                        <div className="absolute inset-0 pointer-events-none z-15 overflow-hidden">
                          {clip.motion_props.keyframes.map((kf) => {
                            const clipDur = Math.max(0.01, getClipDuration(clip));
                            const kfPct = Math.min(100, Math.max(0, (kf.time_offset / clipDur) * 100));
                            return (
                              <span
                                key={kf.id}
                                style={{ left: `${kfPct}%` }}
                                className="absolute top-0.5 -translate-x-1/2 text-[9px] text-amber-800 dark:text-amber-300 font-bold"
                                title={`Keyframe at ${kf.time_offset.toFixed(2)}s`}
                                data-testid="keyframe-marker"
                              >
                                ◆
                              </span>
                            );
                          })}
                        </div>
                      )}

                      {/* Clip details */}
                      <div className="relative z-10 flex items-center justify-between w-full pointer-events-none">
                        <div className="flex items-center space-x-1 truncate">
                          {hasLink && (
                            <span
                              title={`Linked to ${clip.linked_clip_id}`}
                              className="text-amber-400 font-mono text-[10px]"
                              data-testid="linked-clip-indicator"
                            >
                              🔗
                            </span>
                          )}
                          {clip.clip_type === 'caption' && (
                            <span
                              className="text-[9px] px-1 py-0.2 rounded bg-indigo-500/20 border border-indigo-500/40 text-indigo-700 dark:text-indigo-200 font-mono shrink-0"
                              data-testid="caption-word-count-badge"
                            >
                              {clip.content_props?.words ? `${clip.content_props.words.length}w` : 'CC'}
                            </span>
                          )}
                          {clip.video_props && (clip.video_props.effects?.blur || clip.video_props.effects?.sharpen || clip.video_props.effects?.vignette || clip.video_props.effects?.is_grayscale || clip.video_props.color_grading?.brightness || clip.video_props.color_grading?.contrast || clip.video_props.color_grading?.temperature) ? (
                            <span
                              className="text-[9px] px-1 py-0.2 rounded bg-amber-500/20 border border-amber-500/40 text-amber-800 dark:text-amber-300 font-mono shrink-0"
                              title="Color grading / effects applied"
                              data-testid="clip-fx-badge"
                            >
                              FX
                            </span>
                          ) : null}
                          {clip.motion_props?.speed_segments && clip.motion_props.speed_segments.length > 0 ? (
                            <span
                              className="text-[9px] px-1 py-0.2 rounded bg-cyan-500/20 border border-cyan-500/40 text-cyan-700 dark:text-cyan-300 font-mono shrink-0"
                              title="Speed curve ramping applied"
                              data-testid="clip-speed-curve-badge"
                            >
                              ⚡{clip.motion_props.speed_segments.length}s
                            </span>
                          ) : null}
                          <span className="truncate font-medium text-[11px]">{clip.name}</span>
                        </div>
                        <span className="text-[9px] opacity-70 shrink-0 ml-1 font-mono">
                          {getClipDuration(clip).toFixed(1)}s
                        </span>
                      </div>
                    </div>
                  );
                })}

                {/* Transition indicators / Cut points on video track (P3.3) */}
                {tr.track_type === 'video' && (() => {
                  const sortedClips = [...tr.clips].sort((a, b) => a.timeline_start - b.timeline_start);
                  return sortedClips.map((clipA, idx) => {
                    if (idx >= sortedClips.length - 1) return null;
                    const clipB = sortedClips[idx + 1];
                    const gap = clipB.timeline_start - clipA.timeline_end;
                    if (Math.abs(gap) > 0.3) return null;

                    const cutX = clipA.timeline_end * zoomLevel;
                    const transition = (timeline.transitions || []).find(
                      (t) => t.from_clip_id === clipA.id && t.to_clip_id === clipB.id
                    );

                    return (
                      <div
                        key={`trans-${clipA.id}-${clipB.id}`}
                        style={{ left: `${cutX - 18}px` }}
                        className="absolute top-1/2 -translate-y-1/2 z-20 flex items-center justify-center pointer-events-auto"
                      >
                        {transition ? (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              handleOpenTransitionModal(clipA, clipB, transition);
                            }}
                            className="px-1.5 py-0.5 rounded-full bg-indigo-600 hover:bg-indigo-500 text-white font-mono text-[9px] font-bold shadow flex items-center space-x-1 border border-indigo-400 transition"
                            title={`Transition: ${transition.transition_type} (${(transition.duration_seconds || transition.duration || 1.0).toFixed(1)}s)`}
                            data-testid={`transition-badge-${transition.id}`}
                          >
                            <Zap className="h-2.5 w-2.5 fill-current" />
                            <span className="capitalize">{transition.transition_type}</span>
                          </button>
                        ) : (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              handleOpenTransitionModal(clipA, clipB);
                            }}
                            className="w-5 h-5 rounded-full bg-surface-hover hover:bg-indigo-500 border border-border hover:border-indigo-400 text-text-secondary hover:text-white flex items-center justify-center text-[10px] font-bold shadow transition"
                            title="Add Transition between clips"
                            data-testid={`add-transition-btn-${clipA.id}-${clipB.id}`}
                          >
                            +
                          </button>
                        )}
                      </div>
                    );
                  });
                })()}
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Media Picker Modal */}
      {showMediaModal && (
        <div className="fixed inset-0 bg-black/80 z-50 flex items-center justify-center p-4">
          <div className="bg-surface border border-border rounded-lg max-w-lg w-full p-4 space-y-4">
            <div className="flex justify-between items-center border-b border-border pb-2">
              <span className="font-semibold text-text-primary">Add Asset to Track</span>
              <button onClick={() => setShowMediaModal(false)} className="text-text-secondary hover:text-text-primary">✕</button>
            </div>
            <div className="max-h-64 overflow-y-auto space-y-2">
              {mediaAssets.map((m) => (
                <div
                  key={m.id}
                  onClick={() => handleInsertMediaClip(m)}
                  className="flex items-center justify-between p-2 rounded bg-surface-hover hover:bg-surface-active cursor-pointer text-xs"
                >
                  <div className="flex items-center space-x-2">
                    <FileVideo className="h-4 w-4 text-indigo-400" />
                    <span className="text-text-primary">{m.original_filename}</span>
                  </div>
                  <span className="text-text-secondary font-mono">{(Number(m.duration_seconds) || 0).toFixed(1)}s</span>
                </div>
              ))}
              {mediaAssets.length === 0 && (
                <p className="text-center text-xs text-text-muted py-4">No media assets in project.</p>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Highlights Candidate Picker Modal (P2.4) */}
      {showCandidatesModal && (
        <div className="fixed inset-0 bg-black/80 z-50 flex items-center justify-center p-4">
          <div className="bg-surface border border-border rounded-xl max-w-xl w-full p-5 space-y-4 shadow-2xl">
            <div className="flex justify-between items-center border-b border-border pb-3">
              <div className="flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-indigo-400" />
                <span className="font-semibold text-text-primary text-sm">Add Discovered Highlights to Timeline</span>
              </div>
              <button
                onClick={() => setShowCandidatesModal(false)}
                className="text-text-secondary hover:text-text-primary p-1 rounded"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="text-xs text-text-secondary">
              Select AI-discovered moments from this project to sequence directly on the primary video track.
            </div>

            {loadingCandidates ? (
              <div className="py-8 text-center text-xs text-text-secondary space-y-2">
                <Sparkles className="w-5 h-5 text-indigo-400 animate-spin mx-auto" />
                <p>Loading candidate highlights...</p>
              </div>
            ) : projectCandidates.length === 0 ? (
              <div className="py-8 text-center text-xs text-text-muted">
                No highlight candidates discovered for this project yet. Run analysis or short discovery first.
              </div>
            ) : (
              <div className="max-h-72 overflow-y-auto space-y-2 pr-1">
                {projectCandidates.map((cand) => {
                  const isChecked = selectedCandIds.has(cand.id);
                  const score = Math.round(cand.quality_score * 100);
                  const dur = Math.max(0, cand.end_time - cand.start_time);
                  return (
                    <div
                      key={cand.id}
                      className={`flex items-center justify-between p-3 rounded-lg border transition ${
                        isChecked
                          ? 'bg-indigo-500/10 border-indigo-500/40 text-text-primary'
                          : 'bg-surface-hover border-border text-text-primary hover:border-border'
                      }`}
                    >
                      <div className="flex items-center gap-3 min-w-0 flex-1">
                        <input
                          type="checkbox"
                          checked={isChecked}
                          onChange={(e) => {
                            setSelectedCandIds((prev) => {
                              const next = new Set(prev);
                              if (e.target.checked) next.add(cand.id);
                              else next.delete(cand.id);
                              return next;
                            });
                          }}
                          className="accent-indigo-500 rounded"
                        />
                        <div className="min-w-0">
                          <p className="font-medium text-xs truncate">
                            {cand.suggested_title || cand.title || 'Highlight Moment'}
                          </p>
                          <div className="flex items-center gap-2 text-[10px] text-text-secondary mt-0.5">
                            <span className="font-mono">{cand.start_time.toFixed(1)}s → {cand.end_time.toFixed(1)}s</span>
                            <span>•</span>
                            <span className="font-mono">{dur.toFixed(1)}s</span>
                            <span>•</span>
                            <span className="text-indigo-700 dark:text-indigo-300 font-semibold">{score}% score</span>
                          </div>
                        </div>
                      </div>
                      <button
                        onClick={() => handleAddCandidateClip(cand)}
                        className="px-2.5 py-1 text-xs rounded bg-surface-hover hover:bg-surface-active text-indigo-700 dark:text-indigo-300 font-medium ml-3 shrink-0 transition"
                      >
                        + Add Single
                      </button>
                    </div>
                  );
                })}
              </div>
            )}

            <div className="flex justify-between items-center pt-3 border-t border-border">
              <span className="text-xs text-text-secondary">
                {selectedCandIds.size} candidate(s) selected
              </span>
              <div className="flex gap-2">
                <button
                  onClick={() => setShowCandidatesModal(false)}
                  className="px-3 py-1.5 text-xs rounded bg-surface-hover text-text-secondary hover:bg-surface-active"
                >
                  Close
                </button>
                <button
                  onClick={handleAddBatchCandidates}
                  disabled={selectedCandIds.size === 0}
                  className="px-4 py-1.5 text-xs rounded bg-indigo-600 text-white font-semibold hover:bg-indigo-500 disabled:opacity-40 disabled:cursor-not-allowed transition"
                >
                  Add Selected Batch ({selectedCandIds.size})
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Sequence Validation Modal (P2.4) */}
      {showValidationModal && validationResult && (
        <div className="fixed inset-0 bg-black/80 z-50 flex items-center justify-center p-4">
          <div className="bg-surface border border-border rounded-xl max-w-2xl w-full p-5 space-y-4 shadow-2xl">
            <div className="flex justify-between items-center border-b border-border pb-3">
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-5 h-5 text-emerald-400" />
                <span className="font-semibold text-text-primary text-sm">Sequence Validation & Export Readiness</span>
              </div>
              <button
                onClick={() => setShowValidationModal(false)}
                className="text-text-secondary hover:text-text-primary p-1 rounded"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Status Banner */}
            <div
              className={`p-3 rounded-lg border flex items-center gap-3 ${
                validationResult.is_valid
                  ? 'bg-emerald-500/10 border-emerald-500/40 text-emerald-200'
                  : 'bg-red-500/10 border-red-500/40 text-red-200'
              }`}
            >
              {validationResult.is_valid ? (
                <CheckCircle2 className="w-5 h-5 text-emerald-400 shrink-0" />
              ) : (
                <AlertCircle className="w-5 h-5 text-red-400 shrink-0" />
              )}
              <div className="text-xs">
                <p className="font-semibold">
                  {validationResult.is_valid
                    ? 'Sequence is Valid & Authoritative for Export'
                    : 'Sequence Has Validation Errors'}
                </p>
                <p className="opacity-80 text-[11px] mt-0.5">
                  {validationResult.is_valid
                    ? `${validationResult.clip_count} clips sequenced • Total duration: ${validationResult.total_duration.toFixed(2)}s • Media files verified on disk.`
                    : 'Resolve issues below before rendering.'}
                </p>
              </div>
            </div>

            {/* Errors List */}
            {validationResult.errors.length > 0 && (
              <div className="bg-red-500/10 border border-red-500/30 rounded-lg p-3 space-y-1 text-xs">
                <span className="font-semibold text-red-400 block">Errors:</span>
                {validationResult.errors.map((err, idx) => (
                  <p key={idx} className="text-red-700 dark:text-red-300 font-mono text-[11px]">• {err}</p>
                ))}
              </div>
            )}

            {/* Warnings List */}
            {validationResult.warnings.length > 0 && (
              <div className="bg-amber-500/10 border border-amber-500/30 rounded-lg p-3 space-y-1 text-xs">
                <span className="font-semibold text-amber-400 block">Warnings:</span>
                {validationResult.warnings.map((warn, idx) => (
                  <p key={idx} className="text-amber-800 dark:text-amber-300 font-mono text-[11px]">• {warn}</p>
                ))}
              </div>
            )}

            {/* Clips Sequence Table */}
            <div className="space-y-1.5">
              <span className="text-xs font-semibold text-text-secondary block">Sequence Breakdown:</span>
              <div className="max-h-56 overflow-y-auto border border-border rounded-lg">
                <table className="w-full text-left text-[11px]">
                  <thead className="bg-canvas-subtle text-text-secondary font-mono">
                    <tr>
                      <th className="p-2">#</th>
                      <th className="p-2">Name</th>
                      <th className="p-2">Timeline Start → End</th>
                      <th className="p-2">Duration</th>
                      <th className="p-2">Source Bounds</th>
                      <th className="p-2">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border font-mono text-text-secondary">
                    {validationResult.clips.map((clip, idx) => (
                      <tr key={clip.clip_id} className="hover:bg-canvas-subtle">
                        <td className="p-2 text-text-muted">{idx + 1}</td>
                        <td className="p-2 font-sans font-medium text-text-primary truncate max-w-[140px]" title={clip.name}>
                          {clip.name}
                        </td>
                        <td className="p-2">{clip.timeline_start.toFixed(2)}s → {clip.timeline_end.toFixed(2)}s</td>
                        <td className="p-2 text-amber-400">{clip.duration.toFixed(2)}s</td>
                        <td className="p-2 text-text-secondary">{clip.source_in.toFixed(2)}s → {clip.source_out.toFixed(2)}s</td>
                        <td className="p-2">
                          {clip.is_valid ? (
                            <span className="text-emerald-400 font-sans text-[10px]">Valid</span>
                          ) : (
                            <span className="text-red-400 font-sans text-[10px]" title={clip.validation_error || 'Error'}>
                              Invalid
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-border">
              <button
                onClick={() => setShowValidationModal(false)}
                className="px-3 py-1.5 text-xs rounded bg-surface-hover text-text-secondary hover:bg-surface-active"
              >
                Close
              </button>
              {validationResult.is_valid && (
                <button
                  onClick={() => {
                    setShowValidationModal(false);
                    handleRenderTimeline();
                  }}
                  className="px-4 py-1.5 text-xs rounded-lg bg-indigo-600 text-white font-medium hover:bg-indigo-500 border border-indigo-500/40 shadow-[inset_0_1px_0_rgba(255,255,255,0.16)] transition-colors"
                >
                  Proceed to Render Sequence
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Auto Captions Modal (P3.2) */}
      {showCaptionsModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-4"
          data-testid="captions-generator-modal"
        >
          <div className="w-full max-w-md rounded-xl border border-border bg-surface p-5 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-border pb-3">
              <div className="flex items-center space-x-2">
                <div className="p-1.5 rounded-lg bg-indigo-500/15 border border-indigo-500/30 text-indigo-400">
                  <Captions className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="text-sm font-semibold text-text-primary">Generate Dynamic Karaoke Captions</h3>
                  <p className="text-[11px] text-text-secondary">Word-level conditioned subtitle clips with kinetic animations</p>
                </div>
              </div>
              <button
                onClick={() => setShowCaptionsModal(false)}
                className="text-text-secondary hover:text-text-primary text-xs"
              >
                ✕
              </button>
            </div>

            {/* Media Asset Selection */}
            {mediaAssets.length > 0 && (
              <div>
                <label className="text-text-secondary block mb-1 text-xs font-medium">Source Speech Media</label>
                <select
                  value={selectedMediaForCaptions}
                  onChange={(e) => setSelectedMediaForCaptions(e.target.value)}
                  className="w-full rounded bg-surface-hover border border-border px-2.5 py-1.5 text-text-primary text-xs"
                  data-testid="caption-source-media-select"
                >
                  <option value="">Auto-detect from Sequence Media</option>
                  {mediaAssets.map((asset) => (
                    <option key={asset.id} value={asset.id}>
                      {asset.original_filename || asset.id}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* Style Preset Selector */}
            <div>
              <label className="text-text-secondary block mb-1.5 text-xs font-medium">Style Preset</label>
              <div className="grid grid-cols-2 gap-2">
                {captionPresets.map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => setSelectedPresetId(preset.id)}
                    className={`p-2 rounded-lg border text-left transition-colors text-xs flex flex-col justify-between ${
                      selectedPresetId === preset.id
                        ? 'bg-indigo-500/15 border-indigo-500/60 text-indigo-700 dark:text-indigo-200'
                        : 'bg-canvas border-border text-text-secondary hover:text-text-primary hover:border-border-focus'
                    }`}
                    data-testid={`preset-choice-${preset.id}`}
                  >
                    <div className="flex items-center justify-between mb-1">
                      <span className="font-semibold text-[11px] text-text-primary">{preset.name}</span>
                      <div className="flex space-x-1">
                        <span className="w-2.5 h-2.5 rounded-full border border-border" style={{ backgroundColor: preset.color }} />
                        <span className="w-2.5 h-2.5 rounded-full border border-border" style={{ backgroundColor: preset.highlight_color }} />
                      </div>
                    </div>
                    <span className="text-[10px] opacity-75">{preset.animation_preset}</span>
                  </button>
                ))}
              </div>
            </div>

            {/* Words per Line */}
            <div>
              <div className="flex justify-between text-xs text-text-secondary mb-1">
                <span>Max Words per Caption Block</span>
                <span className="font-mono tabular-nums text-indigo-400">{captionMaxWords} words</span>
              </div>
              <input
                type="range"
                min="2"
                max="8"
                step="1"
                value={captionMaxWords}
                onChange={(e) => setCaptionMaxWords(parseInt(e.target.value))}
                className="w-full accent-indigo-500 h-1"
                data-testid="caption-max-words-slider"
              />
              <span className="text-[10px] text-text-muted mt-0.5 block">
                Short chunks (2–4 words) create high-engagement viral subtitle pacing.
              </span>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-border">
              <button
                type="button"
                onClick={() => setShowCaptionsModal(false)}
                className="px-3 py-1.5 text-xs rounded-lg bg-surface-hover border border-border text-text-secondary hover:text-text-primary transition-colors"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => handleGenerateCaptions(selectedPresetId, captionMaxWords, selectedMediaForCaptions)}
                disabled={isGeneratingCaptions}
                className="px-4 py-1.5 text-xs rounded-lg bg-indigo-600 text-white font-medium hover:bg-indigo-500 border border-indigo-500/40 shadow-[inset_0_1px_0_rgba(255,255,255,0.16)] flex items-center space-x-1.5 transition-colors disabled:opacity-50"
                data-testid="confirm-generate-captions-btn"
              >
                {isGeneratingCaptions ? (
                  <span>Generating Captions...</span>
                ) : (
                  <>
                    <Captions className="h-3.5 w-3.5" />
                    <span>Generate Captions</span>
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Transition Modal (P3.3) */}
      {showTransitionModal && activeTransitionPair && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-4"
          data-testid="transition-editor-modal"
        >
          <div className="w-full max-w-md rounded-xl border border-indigo-500/35 bg-surface p-5 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-border pb-3">
              <div className="flex items-center space-x-2">
                <div className="p-1.5 rounded-lg bg-indigo-500/20 text-indigo-700 dark:text-indigo-300">
                  <Zap className="h-5 w-5 fill-current" />
                </div>
                <div>
                  <h3 className="text-sm font-semibold text-text-primary">
                    {activeTransitionPair.existingTransition ? 'Edit Transition' : 'Add Cut Transition'}
                  </h3>
                  <p className="text-[11px] text-text-secondary">
                    Between <span className="text-amber-800 dark:text-amber-300 font-medium truncate max-w-[100px] inline-block align-bottom">{activeTransitionPair.fromClip.name}</span> and <span className="text-amber-800 dark:text-amber-300 font-medium truncate max-w-[100px] inline-block align-bottom">{activeTransitionPair.toClip.name}</span>
                  </p>
                </div>
              </div>
              <button
                onClick={() => setShowTransitionModal(false)}
                className="text-text-secondary hover:text-text-primary text-xs"
              >
                ✕
              </button>
            </div>

            {/* Transition Error Message */}
            {transitionError && (
              <div className="p-2 rounded bg-red-500/10 border border-red-500/40 text-red-700 dark:text-red-300 text-xs flex items-center space-x-1.5">
                <AlertCircle className="h-4 w-4 text-red-400 shrink-0" />
                <span>{transitionError}</span>
              </div>
            )}

            {/* Transition Type Selector */}
            <div>
              <label className="text-text-secondary block mb-1.5 text-xs font-medium">Transition Style</label>
              <div className="grid grid-cols-2 gap-1.5 max-h-48 overflow-y-auto pr-1">
                {(supportedTransitions.length > 0
                  ? supportedTransitions
                  : [
                      { id: 'dissolve', name: 'Cross Dissolve', description: 'Smooth alpha cross-dissolve' },
                      { id: 'fade', name: 'Fade', description: 'Direct opacity crossfade' },
                      { id: 'fadeblack', name: 'Fade to Black', description: 'Fade through solid black' },
                      { id: 'fadewhite', name: 'Fade to White', description: 'Fade through solid white' },
                      { id: 'wipeleft', name: 'Wipe Left', description: 'Linear wipe left' },
                      { id: 'wiperight', name: 'Wipe Right', description: 'Linear wipe right' },
                      { id: 'slideup', name: 'Slide Up', description: 'Push incoming clip upward' },
                      { id: 'slidedown', name: 'Slide Down', description: 'Push incoming clip downward' },
                      { id: 'circlecrop', name: 'Circle Crop', description: 'Iris circle expanding transition' },
                      { id: 'hblur', name: 'Horizontal Blur', description: 'Whip pan directional horizontal blur' },
                    ]
                ).map((t: any) => {
                  const tid = (t.type || t.id) as TransitionType;
                  return (
                    <button
                      key={tid}
                      type="button"
                      onClick={() => setTransitionType(tid)}
                      className={`p-2 rounded-lg border text-left transition text-xs flex items-center justify-between ${
                        transitionType === tid
                          ? 'bg-indigo-500/20 border-indigo-500 text-indigo-700 dark:text-indigo-200'
                          : 'bg-canvas-subtle border-border text-text-secondary hover:text-text-primary hover:border-border'
                      }`}
                      data-testid={`transition-choice-${tid}`}
                    >
                      <span className="font-semibold text-[11px] text-text-primary">{t.name}</span>
                      {transitionType === tid && <CheckCircle2 className="h-3.5 w-3.5 text-indigo-400 shrink-0" />}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Transition Duration */}
            <div>
              <div className="flex justify-between text-xs text-text-secondary mb-1">
                <span>Duration</span>
                <span className="font-mono text-indigo-700 dark:text-indigo-300">{transitionDuration.toFixed(2)}s</span>
              </div>
              <input
                type="range"
                min="0.1"
                max={Math.min(
                  5.0,
                  Math.max(0.5, getClipDuration(activeTransitionPair.fromClip), getClipDuration(activeTransitionPair.toClip))
                )}
                step="0.05"
                value={transitionDuration}
                onChange={(e) => setTransitionDuration(parseFloat(e.target.value))}
                className="w-full accent-indigo-500 h-1"
                data-testid="transition-duration-slider"
              />
            </div>

            {/* Alignment */}
            <div>
              <label className="text-text-secondary block mb-1 text-xs font-medium">Cut Alignment</label>
              <div className="grid grid-cols-3 gap-2">
                {[
                  { id: 'center', label: 'Center Cut' },
                  { id: 'start', label: 'Start at Cut' },
                  { id: 'end', label: 'End at Cut' },
                ].map((align) => (
                  <button
                    key={align.id}
                    type="button"
                    onClick={() => setTransitionAlignment(align.id as TransitionAlignment)}
                    className={`py-1.5 px-2 rounded border text-xs text-center transition ${
                      transitionAlignment === align.id
                        ? 'bg-indigo-500/20 border-indigo-500 text-indigo-700 dark:text-indigo-200 font-semibold'
                        : 'bg-surface-hover border-border text-text-secondary hover:text-text-primary'
                    }`}
                    data-testid={`transition-alignment-${align.id}`}
                  >
                    {align.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Modal Actions */}
            <div className="flex items-center justify-between pt-2 border-t border-border">
              <div>
                {activeTransitionPair.existingTransition && (
                  <button
                    type="button"
                    onClick={handleDeleteTransition}
                    disabled={savingTransition}
                    className="px-2.5 py-1.5 rounded bg-red-500/12 hover:bg-red-500/20 border border-red-500/35 text-red-700 dark:text-red-300 text-xs flex items-center space-x-1 transition disabled:opacity-50"
                    data-testid="delete-transition-btn"
                  >
                    <Trash2 className="h-3 w-3" />
                    <span>Delete</span>
                  </button>
                )}
              </div>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setShowTransitionModal(false)}
                  className="px-3 py-1.5 text-xs rounded bg-surface-hover text-text-secondary hover:bg-surface-active"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={handleSaveTransition}
                  disabled={savingTransition}
                  className="px-4 py-1.5 text-xs rounded-lg bg-indigo-600 text-white font-medium hover:bg-indigo-500 border border-indigo-500/40 shadow-[inset_0_1px_0_rgba(255,255,255,0.16)] flex items-center space-x-1.5 transition-colors disabled:opacity-50"
                  data-testid="save-transition-btn"
                >
                  {savingTransition ? (
                    <span>Saving...</span>
                  ) : (
                    <>
                      <Zap className="h-3.5 w-3.5 fill-current" />
                      <span>{activeTransitionPair.existingTransition ? 'Update Transition' : 'Apply Transition'}</span>
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
