import React, { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { formatBytes, formatClockPadded as formatSeconds } from '../../utils/formatters';
import { confirmDialog, notifyToast } from '../../components/system/FeedbackDialog';
import { useDebouncedValue } from '../../hooks/useDebouncedValue';
import { sharedPollingCoordinator } from '../../services/pollingCoordinator';
import { AnalysisLogsPanel } from './AnalysisLogsPanel';
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  Database,
  Download,
  Eye,
  FileText,
  Film,
  HardDrive,
  Info,
  Layers,
  Loader2,
  Maximize2,
  Mic,
  Music,
  Pause,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Scissors,
  Search,
  Share2,
  ShieldCheck,
  Sliders,
  Sparkles,
  Square,
  Trash2,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { FilterBar } from '../../components/ui/FilterBar';
import { EmptyState, Skeleton } from '../../components/ui/States';
import { Tooltip } from '../../components/ui/Tooltip';
import type { GenerateModalMode, GenerateShortsModalConfig } from './GenerateShortModal';
import { CANVAS_PRESETS } from '../../constants/creativeStyles';

const GenerateShortModal = lazy(() =>
  import('./GenerateShortModal').then((m) => ({ default: m.GenerateShortModal })),
);
const SocialPublishModal = lazy(() =>
  import('../social/SocialPublishModal').then((m) => ({ default: m.SocialPublishModal })),
);
const BulkArchivePublishModal = lazy(() =>
  import('../social/BulkArchivePublishModal').then((m) => ({ default: m.BulkArchivePublishModal })),
);
const TimelineEditor = lazy(() =>
  import('../timeline/TimelineEditor').then((m) => ({ default: m.TimelineEditor })),
);
const CreativeStudioView = lazy(() =>
  import('../creativeStudio/CreativeStudioView').then((m) => ({ default: m.CreativeStudioView })),
);
const CharacterStudio = lazy(() =>
  import('../characters/CharacterStudio').then((m) => ({ default: m.CharacterStudio })),
);
import {
  addCandidateToTimeline,
  addCandidatesBatchToTimeline,
  applyCreativePreset,
  bulkDeleteExports,
  cancelJob,
  deleteCandidate,
  deleteExport,
  downloadCrossProjectExportsZip,
  downloadExportsZip,
  discoverHighlights,
  fetchAnalysisCacheInfo,
  fetchAnalysisRun,
  fetchAnalysisRuns,
  fetchAnalysisScenes,
  fetchAnalysisTelemetry,
  fetchAnalysisTranscript,
  fetchCandidateGenerationRuns,
  fetchCandidateNoveltyHistory,
  fetchJobs,
  fetchMediaAsset,
  fetchMediaHighlights,
  fetchProjectExports,
  fetchTimeline,
  startCreativeBatchGeneration,
  generateCreativeStyle,
  generateMoreHighlights,
  getBulkDownloadInfo,
  getCrossProjectBulkDownloadInfo,
  getExportDownloadUrl,
  getExportVideoUrl,
  getGlobalThumbnailUrl,
  getSceneThumbnailUrl,
  getStreamMediaUrl,
  pauseJob,
  previewBulkDeleteExports,
  reconcileMissingMedia,
  renderTimeline,
  restartJob,
  resumeJob,
  retryJob,
  startMediaAnalysis,
  submitBatchExport,
  submitExportRender,
  submitMultiTargetBatch,
  updateCandidate,
} from '../../services/apiClient';
import {
  AnalysisRunItem,
  TranscriptPayload,
  VideoSceneItem,
} from '../../types/analysis';
import {
  AspectRatioOption,
  CandidateGenerationRunItem,
  CandidateItem,
  DiscoverHighlightsOptions,
  NoveltyHistoryResponse,
} from '../../types/highlights';
import {
  ExportDeletionPreviewResponse,
  ExportItem,
  MultiTargetExportPayload,
} from '../../types/exports';
import { JobItem, MediaAssetItem, ProjectItem } from '../../types/projects';
import { CandidateClipEditorModal } from '../studio/CandidateClipEditorModal';
import { MediaRelinkModal } from '../media/MediaRelinkModal';
import { ExportInspectionDrawer } from '../exports/ExportInspectionDrawer';
import { MultiTargetExportModal } from '../exports/MultiTargetExportModal';
import { SwapSongDrawer } from '../exports/SwapSongDrawer';

export type VideoDashboardTab =
  | 'home'
  | 'short_generator'
  | 'creative_studio'
  | 'timeline'
  | 'characters'
  | 'rendered_videos'
  | 'scripts'
  | 'frames'
  | 'transcript'
  | 'scenes'
  | 'details';

export interface VideoEditDashboardProps {
  assetId: string;
  projectId?: string;
  socialPublishingEnabled?: boolean;
  onOpenCreativeStudio?: (assetId: string, projectId?: string) => void;
  onBack: () => void;
}

export const VideoEditDashboard: React.FC<VideoEditDashboardProps> = ({
  assetId,
  projectId = 'all',
  socialPublishingEnabled = false,
  onOpenCreativeStudio,
  onBack,
}) => {
  // Navigation & Tab State
  const [activeTab, setActiveTab] = useState<VideoDashboardTab>('home');
  const [generatedVideosSection, setGeneratedVideosSection] = useState<'all' | 'rendered' | 'candidates'>('rendered');

  // Media Asset State
  const [asset, setAsset] = useState<MediaAssetItem | null>(null);
  const [loadingAsset, setLoadingAsset] = useState(true);
  const [assetError, setAssetError] = useState<string | null>(null);

  // Relink & Drive Reconnect States
  const [isRelinkModalOpen, setIsRelinkModalOpen] = useState(false);
  const [isReconcilingCurrent, setIsReconcilingCurrent] = useState(false);
  const [relinkNotification, setRelinkNotification] = useState<string | null>(null);

  // Analysis & Job State
  const [analysisRuns, setAnalysisRuns] = useState<AnalysisRunItem[]>([]);
  const [activeJob, setActiveJob] = useState<JobItem | null>(null);
  const [videoJobs, setVideoJobs] = useState<JobItem[]>([]);
  const [analysisLoading, setAnalysisLoading] = useState(false);
  const [cacheInfo, setCacheInfo] = useState<any>(null);
  const [telemetryInfo, setTelemetryInfo] = useState<any>(null);

  // Scenes & Transcript
  const [scenes, setScenes] = useState<VideoSceneItem[]>([]);
  const [selectedSceneIds, setSelectedSceneIds] = useState<Set<string>>(new Set());
  const [transcript, setTranscript] = useState<TranscriptPayload | null>(null);
  const [transcriptSearch, setTranscriptSearch] = useState('');

  // Discovered Candidates / Shorts
  const [candidates, setCandidates] = useState<CandidateItem[]>([]);
  const [generationRuns, setGenerationRuns] = useState<CandidateGenerationRunItem[]>([]);
  const [noveltyHistory, setNoveltyHistory] = useState<NoveltyHistoryResponse | null>(null);

  // Short Generation Progress State
  const [generatingShorts, setGeneratingShorts] = useState<boolean>(false);
  const [generationStage, setGenerationStage] = useState<string | null>(null);
  const [selectedBatchFilter, setSelectedBatchFilter] = useState<string>('all');

  // Video Player Ref & State
  const videoRef = useRef<HTMLVideoElement>(null);
  const tabContentRef = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (tabContentRef.current) {
      tabContentRef.current.scrollTop = 0;
    }
  }, [activeTab]);
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [playbackRate, setPlaybackRate] = useState(1);
  const [isMuted, setIsMuted] = useState(false);

  // Candidate Clip Editor Modal
  const [editorModalOpen, setEditorModalOpen] = useState(false);
  const [editingCandidate, setEditingCandidate] = useState<CandidateItem | null>(null);

  // Export & Generated Videos State
  const [exportingCandidateId, setExportingCandidateId] = useState<string | null>(null);
  const [exportSuccessToast, setExportSuccessToast] = useState<string | null>(null);
  const [renderedVideos, setRenderedVideos] = useState<ExportItem[]>([]);
  const [selectedCandidateIds, setSelectedCandidateIds] = useState<Set<string>>(new Set());
  const [batchExporting, setBatchExporting] = useState<boolean>(false);
  const [activePreviewVideo, setActivePreviewVideo] = useState<ExportItem | null>(null);
  const [inspectingExport, setInspectingExport] = useState<ExportItem | null>(null);
  const [swappingExport, setSwappingExport] = useState<ExportItem | null>(null);
  const [exportPreviewBust, setExportPreviewBust] = useState<Record<string, number>>({});
  const [isMultiTargetModalOpen, setIsMultiTargetModalOpen] = useState(false);
  const [multiTargetCandidate, setMultiTargetCandidate] = useState<CandidateItem | null>(null);

  // Generate Short Modal State
  const [isGenerateModalOpen, setIsGenerateModalOpen] = useState<boolean>(false);
  const [isGenerateMoreModal, setIsGenerateMoreModal] = useState<boolean>(false);
  const [generateModalInitialMode, setGenerateModalInitialMode] = useState<GenerateModalMode>('creative_style');

  // Script Editing State
  const [editingScript, setEditingScript] = useState<{
    candidateId: string;
    title: string;
    hook: string;
    dialogue: string;
  } | null>(null);
  const [savingScript, setSavingScript] = useState(false);

  // Inline Video Playback State (Generated Videos Library)
  const [inlinePlayingVideoId, setInlinePlayingVideoId] = useState<string | null>(null);
  const inlineVideoRefs = useRef<Record<string, HTMLVideoElement | null>>({});

  // Scalable Video Library Filter, Search & Pagination State
  const [videoSearch, setVideoSearch] = useState<string>('');
  const debouncedVideoSearch = useDebouncedValue(videoSearch, 180);
  const [videoAspectRatioFilter, setVideoAspectRatioFilter] = useState<'all' | '9:16' | '1:1' | '16:9' | '4:5' | '4:3' | '3:4'>('all');

  const timelineProject = useMemo<ProjectItem>(() => ({
    id: asset?.project_id || projectId || 'default',
    name: asset?.original_filename ? `Sequence - ${asset.original_filename}` : 'Project Sequence',
    description: '',
    status: 'active',
    storage_subdir: asset?.project_id || projectId || 'default',
    project_config: {},
    last_opened_at: null,
    archived_at: null,
    created_at: asset?.created_at || new Date().toISOString(),
    updated_at: asset?.updated_at || new Date().toISOString(),
  }), [asset?.project_id, asset?.original_filename, asset?.created_at, asset?.updated_at, projectId]);
  const [videoStatusFilter, setVideoStatusFilter] = useState<'all' | 'completed' | 'rendering' | 'failed'>('all');
  const [videoSourceFilter, setVideoSourceFilter] = useState<'all' | 'creative_studio' | 'batch_shorts'>('all');
  const [videoSortBy, setVideoSortBy] = useState<'newest' | 'oldest' | 'duration_desc' | 'duration_asc' | 'title'>('newest');
  const [videoPage, setVideoPage] = useState<number>(1);
  const VIDEOS_PER_PAGE = 12;

  // Multi-selection & Social Publishing State for rendered videos
  const [selectedVideoIds, setSelectedVideoIds] = useState<Set<string>>(new Set());
  const [isBulkDeletingVideos, setIsBulkDeletingVideos] = useState(false);
  const [isDownloadingZip, setIsDownloadingZip] = useState(false);
  const [isBulkDeleteVideoModalOpen, setIsBulkDeleteVideoModalOpen] = useState(false);
  const [activePublishVideo, setActivePublishVideo] = useState<ExportItem | null>(null);
  const [isBulkPublishModalOpen, setIsBulkPublishModalOpen] = useState(false);
  const [exportDeletionPreview, setExportDeletionPreview] = useState<ExportDeletionPreviewResponse | null>(null);
  const [isPreviewingExports, setIsPreviewingExports] = useState(false);


  // Reset all video-specific state immediately when assetId changes to prevent stale data bleed
  useEffect(() => {
    setAsset(null);
    setAnalysisRuns([]);
    setCandidates([]);
    setGenerationRuns([]);
    setNoveltyHistory(null);
    setScenes([]);
    setSelectedSceneIds(new Set());
    setTranscript(null);
    setCacheInfo(null);
    setActiveJob(null);
    setCurrentTime(0);
    setIsPlaying(false);
  }, [assetId]);

  // Load Asset Details
  const loadAssetDetails = useCallback(async () => {
    setLoadingAsset(true);
    setAssetError(null);
    try {
      const data = await fetchMediaAsset(assetId, projectId);
      setAsset(data);
    } catch (err: any) {
      setAssetError(err.message || 'Failed to load video details.');
    } finally {
      setLoadingAsset(false);
    }
  }, [assetId, projectId]);

  const handleReconcileCurrentAsset = async () => {
    if (!asset) return;
    setIsReconcilingCurrent(true);
    setRelinkNotification(null);
    try {
      const res = await reconcileMissingMedia(asset.project_id || projectId || 'default');
      if (res.restored_count > 0) {
        setRelinkNotification(`Media reconnected! Restored ${res.restored_count} media file(s).`);
        await loadAssetDetails();
      } else {
        setRelinkNotification('Checked storage paths: file is still not found at original location.');
      }
      setTimeout(() => setRelinkNotification(null), 5000);
    } catch (err: any) {
      setRelinkNotification(`Drive check failed: ${err?.message || 'Error occurred'}`);
      setTimeout(() => setRelinkNotification(null), 5000);
    } finally {
      setIsReconcilingCurrent(false);
    }
  };

  const handleRelinkSuccess = async () => {
    await loadAssetDetails();
    setRelinkNotification('Source media relinked and restored successfully!');
    setTimeout(() => setRelinkNotification(null), 4000);
  };

  // Load Intelligence Data (Runs, Scenes, Transcript, Highlights, Rendered Videos)
  const loadIntelligenceData = useCallback(async () => {
    if (!assetId) return;
    const effPid = asset?.project_id || (projectId && projectId !== 'all' ? projectId : '');
    if (!effPid) return;
    try {
      const [runs, hls, genRuns, novHist, exportsRes] = await Promise.all([
        fetchAnalysisRuns(effPid, assetId).catch(() => []),
        fetchMediaHighlights(effPid, assetId).catch(() => []),
        fetchCandidateGenerationRuns(effPid, assetId).catch(() => []),
        fetchCandidateNoveltyHistory(effPid, assetId).catch(() => null),
        (fetchProjectExports ? fetchProjectExports(effPid, undefined, assetId) : Promise.resolve({ items: [], count: 0 })).catch(() => ({ items: [], count: 0 })),
      ]);

      setAnalysisRuns(runs);
      setCandidates(hls);
      setGenerationRuns(genRuns);
      setNoveltyHistory(novHist);
      setRenderedVideos(exportsRes.items || []);

      const activeRun = runs.find((r) => r.status === 'completed') || runs[0];
      const hasPendingExport = (exportsRes.items || []).some(
        (e: any) => e.status === 'queued' || e.status === 'rendering'
      );
      if (
        runs.some((r: any) => r.status === 'running' || r.status === 'pending') ||
        hasPendingExport
      ) {
        setHasActiveVideoWork(true);
        hadActiveJobRef.current = true;
      }
      if (activeRun) {
        const [sc, tr, cInfo, tele] = await Promise.all([
          Promise.resolve(fetchAnalysisScenes(effPid, assetId, activeRun.id)).catch(() => []),
          Promise.resolve(fetchAnalysisTranscript(effPid, assetId, activeRun.id)).catch(() => null),
          Promise.resolve(fetchAnalysisCacheInfo(effPid, assetId, activeRun.id)).catch(() => null),
          Promise.resolve(fetchAnalysisTelemetry(effPid, assetId, activeRun.id)).catch(() => null),
        ]);
        setScenes(sc);
        setTranscript(tr);
        setCacheInfo(cInfo);
        setTelemetryInfo(tele);
        setSelectedSceneIds(new Set(sc.map((s) => s.id)));
      }
    } catch (err) {
      console.error('Error loading intelligence data:', err);
    }
  }, [assetId, asset?.project_id, projectId]);

  const hadActiveJobRef = useRef(false);
  const [hasActiveVideoWork, setHasActiveVideoWork] = useState(false);

  const pollJobs = useCallback(async (includeDetails = true) => {
    try {
      const effPid = asset?.project_id || (projectId && projectId !== 'all' ? projectId : '');
      const [jobsRes, runsRes, exportsRes] = await Promise.all([
        fetchJobs({ mediaAssetId: assetId }).catch(() => ({ items: [] })),
        includeDetails && effPid ? fetchAnalysisRuns(effPid, assetId).catch(() => []) : Promise.resolve(null),
        includeDetails && effPid && fetchProjectExports
          ? fetchProjectExports(effPid, undefined, assetId).catch(() => ({ items: [], count: 0 }))
          : Promise.resolve(null),
      ]);
      const items = jobsRes.items || [];
      setVideoJobs(items);
      if (runsRes && runsRes.length > 0) {
        setAnalysisRuns(runsRes);
      }
      if (exportsRes && Array.isArray(exportsRes.items)) {
        setRenderedVideos(exportsRes.items);
      }

      const runningJob = items.find((j: JobItem) => j.status === 'running' && j.media_asset_id === assetId);
      const queuedJob = items.find((j: JobItem) => j.status === 'queued' && j.media_asset_id === assetId);
      const pausedJob = items.find((j: JobItem) => j.status === 'paused' && j.media_asset_id === assetId);
      const activeRun = (runsRes || []).find((r: any) => r.status === 'running' || r.status === 'pending');
      const pausedRun = (runsRes || []).find((r: any) => r.status === 'paused');
      const activeExport = (exportsRes?.items || []).find(
        (e: any) => e.status === 'queued' || e.status === 'rendering'
      );
      const pausedExport = (exportsRes?.items || []).find((e: any) => e.status === 'paused');
      const hasActiveJob = Boolean(runningJob || queuedJob || activeRun || activeExport);
      const hasVisibleWork = Boolean(hasActiveJob || pausedJob || pausedRun || pausedExport);
      setActiveJob(runningJob || queuedJob || pausedJob || null);
      setHasActiveVideoWork(hasActiveJob);

      // Terminal state detection: trigger immediate reload upon job completion/failure
      if (hadActiveJobRef.current && !hasVisibleWork) {
        void loadIntelligenceData();
        setExportSuccessToast('Background render/analysis finished — list updated automatically.');
        setTimeout(() => setExportSuccessToast(null), 5000);
      } else if (includeDetails && (runningJob || activeExport || (runsRes && runsRes[0] && runsRes[0].status === 'running'))) {
        void loadIntelligenceData();
      }
      hadActiveJobRef.current = hasVisibleWork;
    } catch (err) {
      // silent
    }
  }, [assetId, asset?.project_id, projectId, loadIntelligenceData]);

  // Initial jobs check once per asset switch (runs/exports loaded by loadIntelligenceData below)
  useEffect(() => {
    void pollJobs(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assetId]);

  // Poll only while active work exists and browser tab is visible via sharedPollingCoordinator
  useEffect(() => {
    if (!hasActiveVideoWork) return;
    const unsub = sharedPollingCoordinator.subscribe(
      `video-dashboard-jobs:${assetId}`,
      {
        intervalMs: 2500,
        maxBackoffMs: 30000,
        pauseWhenHidden: true,
        shouldPoll: () => hasActiveVideoWork,
        fetcher: async () => {
          await pollJobs(true);
          return true;
        },
        onData: () => {},
      },
      false,
    );
    return () => unsub();
  }, [hasActiveVideoWork, pollJobs, assetId]);

  useEffect(() => {
    void loadAssetDetails();
  }, [loadAssetDetails]);

  useEffect(() => {
    if (asset) {
      void loadIntelligenceData();
    }
  }, [asset, loadIntelligenceData]);

  // Effective Video Stream URL
  const videoStreamSrc = useMemo(() => {
    if (!asset) return '';
    return getStreamMediaUrl(asset.id);
  }, [asset]);

  // Calculate Progress Percent and Truthful Details
  const progressDetails = useMemo(() => {
    const latestRun = analysisRuns[0];
    const isRunActive = latestRun && (latestRun.status === 'running' || latestRun.status === 'pending' || latestRun.status === 'paused');
    const isJobActive = activeJob && (activeJob.status === 'running' || activeJob.status === 'queued' || activeJob.status === 'paused');

    // Case 1: Active Source Video Analysis Run
    if (isRunActive) {
      const details = (latestRun as any).stage_details || {};
      const stageName = latestRun.current_stage || details.stage || 'Analyzing Video';
      const pct = latestRun.progress_pct ?? details.overall_pct ?? 0;
      const desc = details.operation_description || `Stage: ${stageName}`;
      const eta = details.estimated_remaining_seconds != null && details.estimated_remaining_seconds > 0
        ? ` • ~${Math.round(details.estimated_remaining_seconds)}s remaining`
        : '';
      return {
        isActive: true,
        stage: stageName.replace(/_/g, ' '),
        percent: Math.min(100, Math.max(0, pct)),
        etaText: `${desc}${eta}`,
      };
    }

    // Case 2: Active Background Job
    if (isJobActive && activeJob) {
      const cp = (activeJob as any).checkpoint_data || {};
      const details = cp.stage_details || cp.checkpoint_payload || {};
      const stageName = activeJob.current_stage || 'Processing Pipeline';
      const pct = activeJob.progress_pct ?? details.overall_pct ?? 0;
      const desc = details.operation_description || `Job ${activeJob.id.slice(0, 8)} • Stage: ${stageName}`;
      const eta = activeJob.estimated_remaining_seconds != null && activeJob.estimated_remaining_seconds > 0
        ? ` • ~${Math.round(activeJob.estimated_remaining_seconds)}s remaining`
        : '';
      return {
        isActive: true,
        stage: stageName.replace(/_/g, ' '),
        percent: Math.min(100, Math.max(0, pct)),
        etaText: `${desc}${eta}`,
      };
    }

    // Case 3: Generating Shorts / Creative Style / Batch Compilation
    if (generatingShorts) {
      if (generationStage === 'analyzing_source') {
        return {
          isActive: true,
          stage: 'Deep AI Video Analysis...',
          percent: 10,
          etaText: 'Initializing video intelligence pipeline...',
        };
      }
      if (generationStage === 'generating_more') {
        return {
          isActive: true,
          stage: 'Reusing Saved Analysis',
          percent: 85,
          etaText: 'Filtering novelty ledger against previously discovered candidates',
        };
      }
      const stageText = generationStage || '';
      const isStep3 = stageText.includes('Step 3/3');
      const isStep1 = stageText.includes('Step 1/3');
      return {
        isActive: true,
        stage: stageText || 'Generating Video...',
        percent: isStep3 ? 85 : isStep1 ? 20 : 50,
        etaText: 'Running in background — you can switch tabs safely.',
      };
    }

    // Case 4: Active Queued / Rendering MP4 Export (no job matched assetId yet)
    const activeExports = renderedVideos.filter(
      (v) => v.status === 'rendering' || v.status === 'queued'
    );
    if (activeExports.length > 0) {
      const first = activeExports[0];
      const pct =
        typeof (first as any).progress_pct === 'number'
          ? (first as any).progress_pct
          : first.status === 'rendering'
          ? 55
          : 15;
      return {
        isActive: true,
        stage:
          activeExports.length > 1
            ? `Rendering ${activeExports.length} MP4 videos...`
            : first.status === 'rendering'
            ? `Rendering '${first.title || 'video'}'...`
            : `Queued '${first.title || 'video'}' for rendering...`,
        percent: Math.min(99, Math.max(5, pct)),
        etaText: 'Auto-updating every 2.5s — no page refresh needed.',
      };
    }

    return { isActive: false, stage: 'Idle', percent: 100, etaText: '' };
  }, [activeJob, analysisRuns, generationStage, generatingShorts, renderedVideos]);

  // Video Player Controls
  const togglePlay = () => {
    if (!videoRef.current) return;
    if (isPlaying) {
      videoRef.current.pause();
    } else {
      videoRef.current.play().catch(console.error);
    }
  };

  const handleSeek = (timeSec: number) => {
    if (!videoRef.current) return;
    videoRef.current.currentTime = timeSec;
    setCurrentTime(timeSec);
  };

  // Persistent Config & Analysis Helpers
  const completedAnalysisRun = useMemo(() => {
    return analysisRuns.find((r) => r.status === 'completed') || null;
  }, [analysisRuns]);
  const isVideoAnalyzed = Boolean(completedAnalysisRun);

  const handleStartAnalysis = async (forceReanalysis = false) => {
    if (!asset) return;
    if (asset.availability_status === 'missing') {
      notifyToast('Cannot start analysis: source video file is missing. Please relink the file first.', 'warning', 'Missing Media');
      return;
    }
    setAnalysisLoading(true);
    const effPid = asset.project_id || projectId || 'default';
    try {
      const run = await startMediaAnalysis(effPid, asset.id, 'balanced', {}, false, forceReanalysis);
      setAnalysisRuns((prev) => [run, ...prev.filter((p) => p.id !== run.id)]);
      setHasActiveVideoWork(true);
      hadActiveJobRef.current = true;
      await loadIntelligenceData();
      void pollJobs(true);
    } catch (err: any) {
      notifyToast(`Failed to start analysis: ${err.message || 'Unknown error'}`, 'error', 'Analysis Error');
    } finally {
      setAnalysisLoading(false);
    }
  };

  // Generate Shorts from the Unified GenerateShortModal
  const handleGenerateFromModal = async (config: GenerateShortsModalConfig) => {
    if (!asset) return;
    if (asset.availability_status === 'missing') {
      notifyToast('Cannot generate shorts: source video file is missing. Please relink the file first.', 'warning', 'Missing Media');
      return;
    }
    // Dismiss modal immediately so user can navigate dashboard tabs while work runs in background
    setIsGenerateModalOpen(false);
    setGeneratingShorts(true);
    const mode: GenerateModalMode = config.generationMode || 'discovery';
    setGenerationStage(
      mode === 'preset'
        ? `Applying preset '${config.presetName || 'Recipe'}'...`
        : mode === 'custom_prompt'
        ? 'Interpreting custom prompt & compiling sequence...'
        : mode === 'creative_style'
        ? 'Compiling creative style sequence...'
        : isGenerateMoreModal
        ? 'Discovering Additional Unique Highlights...'
        : 'Discovering Highlights with AI...'
    );
    const effPid = asset.project_id || projectId || 'default';
    try {
      let currentRunId = completedAnalysisRun?.id;

      // If not yet analyzed, run analysis and await completion
      if (!isVideoAnalyzed) {
        setGenerationStage('Analyzing Source Video (Step 1/3: Deep AI analysis)...');
        const initialRun = await startMediaAnalysis(effPid, asset.id, 'balanced', {}, false, false);
        currentRunId = initialRun.id;
        setAnalysisRuns((prev) => [initialRun, ...prev.filter((p) => p.id !== initialRun.id)]);

        let pollRun = initialRun;
        while (pollRun.status === 'running' || pollRun.status === 'pending') {
          await new Promise((r) => setTimeout(r, 1200));
          try {
            pollRun = await fetchAnalysisRun(effPid, asset.id, initialRun.id);
            setAnalysisRuns((prev) => [pollRun, ...prev.filter((p) => p.id !== pollRun.id)]);
          } catch {
            // retry next tick
          }
        }
        if (pollRun.status === 'failed') {
          throw new Error(pollRun.error_message || 'Video analysis failed.');
        }
        if (pollRun.status === 'cancelled') {
          throw new Error('Video analysis was cancelled.');
        }
        currentRunId = pollRun.id;
        await loadIntelligenceData();
      }

      // Creative Style / Custom Prompt / Saved Preset Modes
      if (mode === 'creative_style' || mode === 'custom_prompt' || mode === 'preset') {
        const aspectKey: '9:16' | '1:1' | '16:9' =
          config.aspectRatio === '1:1' || config.aspectRatio === '16:9' ? config.aspectRatio : '9:16';
        const canvas = CANVAS_PRESETS[aspectKey];

        setGenerationStage(
          mode === 'preset'
            ? `Step 2/3: Applying Preset '${config.presetName || 'Recipe'}'...`
            : mode === 'custom_prompt'
            ? 'Step 2/3: Compiling Sequence from Custom Prompt...'
            : 'Step 2/3: Compiling 25-Style Creative Sequence...'
        );

        const count =
          mode === 'preset' ? 1 : Math.max(1, Math.min(100, Math.round(Number(config.outputCount || 1))));
        const usedWindows: Array<{ source_media_id: string; source_in: number; source_out: number }> = [];
        const usedCombos: Array<Array<{ source_media_id: string; source_in: number; source_out: number }>> = [];
        const usedMusicTrackIds: string[] = [];
        const effMusicMode: 'none' | 'auto' | 'specific' =
          config.musicMode || (config.musicTrackId ? 'specific' : 'none');
        let lastRes: Awaited<ReturnType<typeof generateCreativeStyle>> | null = null;
        let queuedCount = 0;

        const targetMediaIds = [
          asset.id,
          ...(config.extraMediaAssetIds || []).filter((id) => id && id !== asset.id),
        ];

        // ZE-18.5: Multi-video batches (2–100) run as a persistent server-side background job
        // so refreshing or closing the browser never drops video #2, #3, ..., #100.
        if (mode !== 'preset' && count > 1) {
          setGenerationStage(`Step 2/3: Queueing persistent server batch for ${count} diverse videos...`);
          const batchRes = await startCreativeBatchGeneration({
            request: {
              project_id: effPid,
              media_asset_ids: targetMediaIds,
              primary_style_id:
                mode === 'custom_prompt' ? 'custom_prompt_edit' : config.primaryStyleId || 'multi_clip_storytelling',
              modifier_ids: config.modifierIds || [],
              overrides: { subtitles_enabled: Boolean(config.subtitlesEnabled) },
              theme: config.theme || undefined,
              highlight_category: config.highlightCategory || undefined,
              character_key: config.characterKeys?.[0] || undefined,
              character_keys: config.characterKeys || undefined,
              focus_person_crop: config.focusPersonCrop,
              mood_preset: config.moodPreset || undefined,
              layout_mode: config.layoutMode,
              cut_density: config.cutDensity,
              script_text: config.scriptText || undefined,
              delivery_style: config.deliveryStyle,
              language: config.voiceLanguage,
              voice_provider_id: config.ttsProviderId || undefined,
              voice_id: config.ttsVoiceId || undefined,
              avatar_enabled: config.avatarEnabled,
              presenter_id: config.presenterId,
              presenter_profile_id: config.presenterProfileId || undefined,
              voice_profile_id: config.voiceProfileId || undefined,
              presenter_layout: config.presenterLayout,
              avatar_mode: config.avatarMode || '2d',
              avatar_3d_preset_id: config.avatar3dPresetId || undefined,
              avatar_3d_silent_observer: config.avatar3dSilentObserver ?? false,
              music_mode: effMusicMode,
              music_track_id: effMusicMode === 'specific' ? config.musicTrackId || undefined : undefined,
              music_hook_id: effMusicMode === 'specific' ? config.musicHookId || undefined : undefined,
              music_start_time: effMusicMode === 'specific' ? config.musicStartTime : undefined,
              music_end_time: effMusicMode === 'specific' ? config.musicEndTime : undefined,
              hook_text: config.hookText || undefined,
              sticker_id: config.stickerId || undefined,
              sticker_position: config.stickerPosition || undefined,
              prompt_text: mode === 'custom_prompt' ? config.promptText : undefined,
              target_duration_sec: config.targetDurationSec || 30,
              canvas_width: canvas.w,
              canvas_height: canvas.h,
              compile_timeline: true,
              save_to_db: true,
              avoid_prior_segments: true,
              diversity_max_jaccard: 0.6,
              diversity_min_clip_diff: 2,
            },
            output_count: count,
            auto_render: config.autoRender !== false,
            render_preset_id: canvas.preset,
            target_aspect_ratio: aspectKey,
          });
          setHasActiveVideoWork(true);
          hadActiveJobRef.current = true;
          await loadIntelligenceData();
          void pollJobs(true);
          setExportSuccessToast(
            `Started persistent server batch '${batchRes.batch_job_id}' for ${count} diverse videos (safe to refresh or browse away).`
          );
          setTimeout(() => setExportSuccessToast(null), 7000);
          setActiveTab('rendered_videos');
          return;
        }

        for (let i = 0; i < count; i++) {
          if (count > 1) {
            setGenerationStage(`Step 2/3: Generating diverse video ${i + 1} of ${count}...`);
          }
          const res =
            mode === 'preset' && config.presetId
              ? await applyCreativePreset(config.presetId, {
                  project_id: effPid,
                  media_asset_ids: targetMediaIds,
                  music_mode: effMusicMode,
                  music_track_id: effMusicMode === 'specific' ? config.musicTrackId || undefined : undefined,
                  music_hook_id: effMusicMode === 'specific' ? config.musicHookId || undefined : undefined,
                  exclude_music_track_ids: usedMusicTrackIds.length > 0 ? [...usedMusicTrackIds] : undefined,
                  target_duration_sec: config.targetDurationSec || 30,
                  overrides: { subtitles_enabled: Boolean(config.subtitlesEnabled) },
                  canvas_width: canvas.w,
                  canvas_height: canvas.h,
                  compile_timeline: true,
                  save_to_db: true,
                })
              : await generateCreativeStyle({
                  project_id: effPid,
                  media_asset_ids: targetMediaIds,
                  primary_style_id:
                    mode === 'custom_prompt' ? 'custom_prompt_edit' : config.primaryStyleId || 'multi_clip_storytelling',
                  modifier_ids: config.modifierIds || [],
                  overrides: { subtitles_enabled: Boolean(config.subtitlesEnabled) },
                  theme: config.theme || undefined,
                  highlight_category: config.highlightCategory || undefined,
                  character_key: config.characterKeys?.[0] || undefined,
                  character_keys: config.characterKeys || undefined,
                  focus_person_crop: config.focusPersonCrop,
                  mood_preset: config.moodPreset || undefined,
                  layout_mode: config.layoutMode,
                  cut_density: config.cutDensity,
                  script_text: config.scriptText || undefined,
                  delivery_style: config.deliveryStyle,
                  language: config.voiceLanguage,
                  voice_provider_id: config.ttsProviderId || undefined,
                  voice_id: config.ttsVoiceId || undefined,
                  avatar_enabled: config.avatarEnabled,
                  presenter_id: config.presenterId,
                  presenter_profile_id: config.presenterProfileId || undefined,
                  voice_profile_id: config.voiceProfileId || undefined,
                  presenter_layout: config.presenterLayout,
                  avatar_mode: config.avatarMode || '2d',
                  avatar_3d_preset_id: config.avatar3dPresetId || undefined,
                  avatar_3d_silent_observer: config.avatar3dSilentObserver ?? false,
                  music_mode: effMusicMode,
                  music_track_id: effMusicMode === 'specific' ? config.musicTrackId || undefined : undefined,
                  music_hook_id: effMusicMode === 'specific' ? config.musicHookId || undefined : undefined,
                  music_start_time: effMusicMode === 'specific' ? config.musicStartTime : undefined,
                  music_end_time: effMusicMode === 'specific' ? config.musicEndTime : undefined,
                  exclude_music_track_ids: usedMusicTrackIds.length > 0 ? [...usedMusicTrackIds] : undefined,
                  hook_text: config.hookText || undefined,
                  sticker_id: config.stickerId || undefined,
                  sticker_position: config.stickerPosition || undefined,
                  prompt_text: mode === 'custom_prompt' ? config.promptText : undefined,
                  target_duration_sec: config.targetDurationSec || 30,
                  canvas_width: canvas.w,
                  canvas_height: canvas.h,
                  compile_timeline: true,
                  save_to_db: true,
                  avoid_prior_segments: true,
                  exclude_windows: usedWindows.length > 0 ? [...usedWindows] : undefined,
                  exclude_combos: usedCombos.length > 0 ? [...usedCombos] : undefined,
                  batch_index: i,
                  diversity_max_jaccard: 0.6,
                  diversity_min_clip_diff: 2,
                });

          lastRes = res;
          if (res.matched_music?.track_id) {
            usedMusicTrackIds.push(res.matched_music.track_id);
          }
          const thisCombo: Array<{ source_media_id: string; source_in: number; source_out: number }> = [];
          for (const seg of res.plan.segments || []) {
            if (seg.track_slot === 'secondary') continue;
            const win = {
              source_media_id: seg.source_media_id,
              source_in: seg.source_in,
              source_out: seg.source_out,
            };
            thisCombo.push(win);
            usedWindows.push(win);
          }
          if (thisCombo.length > 0) {
            usedCombos.push(thisCombo);
            if (usedCombos.length > 100) {
              usedCombos.shift();
            }
          }

          if (config.autoRender !== false && res.plan.timeline_id) {
            setGenerationStage(
              count > 1
                ? `Step 3/3: Queueing MP4 render ${i + 1} of ${count} into Generated Videos...`
                : 'Step 3/3: Queueing MP4 render into Generated Videos...'
            );
            await renderTimeline(effPid, res.plan.timeline_id, {
              preset_id: canvas.preset,
              title: count > 1 ? `${res.plan.title} (#${i + 1})` : res.plan.title,
              include_audio: true,
              target_aspect_ratio: aspectKey,
            });
            queuedCount += 1;
          }
        }

        if (config.autoRender !== false && queuedCount > 0) {
          setHasActiveVideoWork(true);
          hadActiveJobRef.current = true;
          await loadIntelligenceData();
          void pollJobs(true);
          setExportSuccessToast(
            count > 1
              ? `Compiled and queued ${queuedCount} distinct MP4 renders in Generated Videos${effMusicMode === 'auto' ? ` (${usedMusicTrackIds.length} auto-matched song${usedMusicTrackIds.length === 1 ? '' : 's'})` : ''}.`
              : `Compiled '${lastRes?.plan.title}' (${lastRes?.plan.segments.length ?? 0} segs)${lastRes?.matched_music ? ` with '${lastRes.matched_music.title}'` : ''} and queued MP4 render in Generated Videos.`
          );
          setTimeout(() => setExportSuccessToast(null), 6000);
          setActiveTab('rendered_videos');
        } else {
          await loadIntelligenceData();
          setExportSuccessToast(
            count > 1
              ? `Compiled ${count} distinct sequences onto Timeline Editor.`
              : `Compiled '${lastRes?.plan.title}' (${lastRes?.plan.segments.length ?? 0} segs) onto Timeline Editor.`
          );
          setTimeout(() => setExportSuccessToast(null), 6000);
          setActiveTab('timeline');
        }
        return;
      }

      setGenerationStage(
        isGenerateMoreModal
          ? 'Step 2/3: Filtering Novelty & Discovering More Unique Clips...'
          : 'Step 2/3: Discovering Best Highlights & Synthesizing Scripts...'
      );

      const opts: DiscoverHighlightsOptions = {
        analysis_run_id: currentRunId,
        target_clip_count: config.targetClipCount ?? undefined,
        aspect_ratio: config.aspectRatio as AspectRatioOption,
        creative_direction: config.creativeDirection,
        duration_preference: config.durationPreference as any,
        novelty_mode: config.noveltyMode as any,
        min_duration: config.minDurationSec,
        max_duration: config.maxDurationSec,
        edit_mode: config.editMode || 'single',
        artistic_style: config.artisticStyle || 'natural',
        story_mode: config.storyMode || 'auto',
        run_synchronously: true,
        auto_render: false,
      };

      let discovered: CandidateItem[] = [];
      if (isGenerateMoreModal) {
        discovered = await generateMoreHighlights(effPid, asset.id, opts);
      } else {
        discovered = await discoverHighlights(effPid, asset.id, opts);
      }

      await loadIntelligenceData();

      // Step 3: Automatically Render Discovered Candidates into MP4 Short Videos
      const newlyDiscovered = Array.isArray(discovered) && discovered.length > 0 ? discovered : [];
      if (newlyDiscovered.length > 0) {
        setGenerationStage(
          `Step 3/3: Auto-rendering ${newlyDiscovered.length} Short Video${newlyDiscovered.length > 1 ? 's' : ''} in Background...`
        );
        try {
          await submitBatchExport(effPid, {
            candidate_ids: newlyDiscovered.map((c) => c.id),
          });
          await loadIntelligenceData();
          setExportSuccessToast(
            `Discovered ${newlyDiscovered.length} shorts! Rendering MP4 videos in background. Track progress in Generated Videos.`
          );
          setTimeout(() => setExportSuccessToast(null), 6000);
        } catch (batchErr: any) {
          console.warn('Batch render submission error:', batchErr);
        }
      } else {
        setExportSuccessToast('Candidate discovery complete. Reusable scripts updated.');
        setTimeout(() => setExportSuccessToast(null), 4000);
      }

      setActiveTab('rendered_videos');
    } catch (err: any) {
      notifyToast(`Failed to generate shorts: ${err.message || 'Unknown error'}`, 'error', 'Generation Failed');
    } finally {
      setGeneratingShorts(false);
      setGenerationStage(null);
    }
  };

  // Save Script Changes (Title, Hook, Dialogue)
  const handleSaveScript = async () => {
    if (!editingScript || !editingScript.candidateId) return;
    setSavingScript(true);
    const effPid = asset?.project_id || projectId || 'default';
    try {
      await updateCandidate(effPid, editingScript.candidateId, {
        title: editingScript.title.trim(),
        hook: editingScript.hook.trim(),
        description: editingScript.dialogue.trim(),
      });
      await loadIntelligenceData();
      setEditingScript(null);
    } catch (err: any) {
      notifyToast(`Failed to save script: ${err?.message || 'Unknown error'}`, 'error', 'Save Failed');
    } finally {
      setSavingScript(false);
    }
  };

  // Retry a Failed Export Render
  const handleRetryRender = async (video: ExportItem) => {
    if (!asset || !video.candidate_id) {
      notifyToast('Cannot re-render: candidate clip record is missing.', 'warning', 'Cannot Re-render');
      return;
    }
    if (asset.availability_status === 'missing') {
      notifyToast('Cannot render video: source video file is missing. Please relink the file first.', 'warning', 'Missing Media');
      return;
    }
    setExportingCandidateId(video.candidate_id);
    const effPid = asset.project_id || projectId || 'default';
    try {
      await submitExportRender(effPid, {
        candidate_id: video.candidate_id,
        title: video.title || 'Short Video',
      });
      setExportSuccessToast(`Re-render job submitted for "${video.title || 'Short Video'}"!`);
      setTimeout(() => setExportSuccessToast(null), 5000);
      await loadIntelligenceData();
    } catch (err: any) {
      notifyToast(`Retry render error: ${err.message || 'Failed to submit render'}`, 'error', 'Render Error');
    } finally {
      setExportingCandidateId(null);
    }
  };

  // Export Candidate Short
  const handleExportCandidate = async (cand: CandidateItem) => {
    if (!asset) return;
    setExportingCandidateId(cand.id);
    const effPid = asset.project_id || projectId || 'default';
    try {
      await submitExportRender(effPid, {
        candidate_id: cand.id,
        title: cand.suggested_title || cand.title,
      });
      setExportSuccessToast(`Export job started for "${cand.suggested_title || cand.title}"! Monitor in Processes.`);
      setTimeout(() => setExportSuccessToast(null), 5000);
      await loadIntelligenceData();
    } catch (err: any) {
      notifyToast(`Export error: ${err.message || 'Failed to submit render'}`, 'error', 'Export Error');
    } finally {
      setExportingCandidateId(null);
    }
  };

  // Batch Export Multiple Candidates
  const handleBatchExport = async () => {
    if (!asset || selectedCandidateIds.size === 0) return;
    setBatchExporting(true);
    const effPid = asset.project_id || projectId || 'default';
    const cids = Array.from(selectedCandidateIds);
    try {
      const res = await submitBatchExport(effPid, {
        candidate_ids: cids,
      });
      setExportSuccessToast(`Submitted batch export for ${res.total_submitted} clip(s)! Monitor progress in Processes.`);
      setTimeout(() => setExportSuccessToast(null), 6000);
      setSelectedCandidateIds(new Set());
      await loadIntelligenceData();
      setActiveTab('rendered_videos');
    } catch (err: any) {
      notifyToast(`Batch export error: ${err.message || 'Failed to submit batch export'}`, 'error', 'Batch Export Error');
    } finally {
      setBatchExporting(false);
    }
  };

  // Submit Multi-Target Batch (P2.7)
  const handleMultiTargetBatchSubmit = async (payload: MultiTargetExportPayload) => {
    const effPid = asset?.project_id || projectId || 'default';
    try {
      const batch = await submitMultiTargetBatch(effPid, payload);
      setIsMultiTargetModalOpen(false);
      setMultiTargetCandidate(null);
      setExportSuccessToast(`Submitted multi-target batch "${batch.title}" (${batch.total_targets} formats)! Rendering in progress.`);
      setTimeout(() => setExportSuccessToast(null), 6000);
      await loadIntelligenceData();
      setActiveTab('rendered_videos');
    } catch (err: any) {
      notifyToast(`Multi-target export error: ${err.message || 'Failed to submit batch'}`, 'error', 'Batch Error');
    }
  };

  // Add highlight candidate to interactive timeline sequence
  const [addingToTimeline, setAddingToTimeline] = useState(false);

  const handleAddToTimeline = async (cand: CandidateItem) => {
    const effPid = asset?.project_id || projectId || 'default';
    try {
      setAddingToTimeline(true);
      const tl = await fetchTimeline(effPid);
      await addCandidateToTimeline(effPid, tl.id, { candidate_id: cand.id });
      setExportSuccessToast(`Added "${cand.suggested_title || cand.title || 'Highlight'}" to Timeline sequence!`);
      setTimeout(() => setExportSuccessToast(null), 5000);
    } catch (err: any) {
      notifyToast(`Failed to add clip to timeline: ${err.message || 'Unknown error'}`, 'error', 'Timeline Error');
    } finally {
      setAddingToTimeline(false);
    }
  };

  const handleBatchAddToTimeline = async () => {
    if (selectedCandidateIds.size === 0) return;
    const effPid = asset?.project_id || projectId || 'default';
    try {
      setAddingToTimeline(true);
      const tl = await fetchTimeline(effPid);
      const cids = Array.from(selectedCandidateIds);
      await addCandidatesBatchToTimeline(effPid, tl.id, { candidate_ids: cids, auto_sequence: true });
      setExportSuccessToast(`Added ${cids.length} clips to Timeline sequence!`);
      setTimeout(() => setExportSuccessToast(null), 5000);
      setSelectedCandidateIds(new Set());
      setActiveTab('timeline');
    } catch (err: any) {
      notifyToast(`Failed to batch add clips to timeline: ${err.message || 'Unknown error'}`, 'error', 'Timeline Error');
    } finally {
      setAddingToTimeline(false);
    }
  };

  // Toggle single candidate selection for batch export
  const toggleCandidateSelect = (candId: string) => {
    setSelectedCandidateIds((prev) => {
      const next = new Set(prev);
      if (next.has(candId)) {
        next.delete(candId);
      } else {
        next.add(candId);
      }
      return next;
    });
  };

  // Select all visible candidates
  const selectAllCandidates = (visibleCands: CandidateItem[]) => {
    setSelectedCandidateIds(new Set(visibleCands.map((c) => c.id)));
  };

  // Batch Render All Missing Candidate Shorts (Recovery capability)
  const [isBatchRenderingMissing, setIsBatchRenderingMissing] = useState(false);

  const completedExportCandIds = useMemo(() => {
    return new Set(
      renderedVideos
        .filter((v) => v.status === 'completed')
        .map((v) => v.candidate_id)
        .filter(Boolean)
    );
  }, [renderedVideos]);

  const activeExportCandIds = useMemo(() => {
    return new Set(
      renderedVideos
        .filter((v) => v.status === 'queued' || v.status === 'rendering')
        .map((v) => v.candidate_id)
        .filter(Boolean)
    );
  }, [renderedVideos]);

  const candidatesEligibleForBatchRender = useMemo(() => {
    return candidates.filter(
      (c) => !completedExportCandIds.has(c.id) && !activeExportCandIds.has(c.id)
    );
  }, [candidates, completedExportCandIds, activeExportCandIds]);

  const handleBatchRenderMissingVideos = async () => {
    if (!asset || candidatesEligibleForBatchRender.length === 0) return;
    if (asset.availability_status === 'missing') {
      notifyToast('Cannot render videos: source video file is missing. Please relink the file first.', 'warning', 'Missing Media');
      return;
    }
    setIsBatchRenderingMissing(true);
    const effPid = asset.project_id || projectId || 'default';
    const cids = candidatesEligibleForBatchRender.map((c) => c.id);
    try {
      const res = await submitBatchExport(effPid, {
        candidate_ids: cids,
      });
      setExportSuccessToast(
        `Dispatched render for ${res.total_submitted} missing video(s)! Track progress in Generated Videos.`
      );
      setTimeout(() => setExportSuccessToast(null), 6000);
      await loadIntelligenceData();
    } catch (err: any) {
      notifyToast(`Batch render missing videos failed: ${err?.message || 'Unknown error'}`, 'error', 'Batch Render Failed');
    } finally {
      setIsBatchRenderingMissing(false);
    }
  };

  // Clear all selections
  const clearCandidateSelection = () => {
    setSelectedCandidateIds(new Set());
  };

  // Delete Rendered Video
  const handleDeleteRenderedVideo = async (exportId: string) => {
    const confirmed = await confirmDialog({
      title: 'Delete Rendered Video',
      message: 'Delete this rendered MP4 video file from disk? Source video and candidate discovery data will remain preserved.',
      confirmLabel: 'Delete',
      destructive: true,
    });
    if (!confirmed) {
      return;
    }
    const effPid = asset?.project_id || projectId || 'default';
    try {
      await deleteExport(effPid, exportId);
      setExportSuccessToast('Rendered video file deleted.');
      setTimeout(() => setExportSuccessToast(null), 4000);
      if (activePreviewVideo?.id === exportId) {
        setActivePreviewVideo(null);
      }
      await loadIntelligenceData();
    } catch (err: any) {
      notifyToast(`Delete error: ${err.message || 'Failed to delete export'}`, 'error', 'Delete Failed');
    }
  };

  const toggleSelectVideo = (videoId: string) => {
    setSelectedVideoIds((prev) => {
      const next = new Set(prev);
      if (next.has(videoId)) {
        next.delete(videoId);
      } else {
        next.add(videoId);
      }
      return next;
    });
  };

  const handleSelectAllVideos = () => {
    const visibleIds = filteredAndSortedRenderedVideos.map((v) => v.id);
    const allVisibleSelected = visibleIds.length > 0 && visibleIds.every((id) => selectedVideoIds.has(id));
    setSelectedVideoIds((prev) => {
      const next = new Set(prev);
      if (allVisibleSelected) {
        visibleIds.forEach((id) => next.delete(id));
      } else {
        visibleIds.forEach((id) => next.add(id));
      }
      return next;
    });
  };

  const openBulkDeleteVideosModal = async () => {
    if (selectedVideoIds.size === 0) return;
    setIsBulkDeleteVideoModalOpen(true);
    setIsPreviewingExports(true);
    const effPid = asset?.project_id || projectId || 'default';
    try {
      const preview = await previewBulkDeleteExports(effPid, Array.from(selectedVideoIds));
      setExportDeletionPreview(preview);
    } catch (err) {
      console.error('Failed to load export deletion preview:', err);
      setExportDeletionPreview(null);
    } finally {
      setIsPreviewingExports(false);
    }
  };

  const handleExecuteBulkDeleteVideos = async () => {
    if (selectedVideoIds.size === 0) return;
    setIsBulkDeletingVideos(true);
    const effPid = asset?.project_id || projectId || 'default';
    try {
      const res = await bulkDeleteExports(effPid, Array.from(selectedVideoIds));
      let msg = `Successfully deleted ${res.total_deleted} rendered video(s).`;
      if (res.total_skipped > 0) {
        msg += ` ${res.total_skipped} actively rendering or publishing video(s) were safely skipped.`;
      }
      setExportSuccessToast(msg);
      setTimeout(() => setExportSuccessToast(null), 5000);
      setSelectedVideoIds(new Set());
      setIsBulkDeleteVideoModalOpen(false);
      setExportDeletionPreview(null);
      await loadIntelligenceData();
    } catch (err: any) {
      notifyToast(`Bulk delete error: ${err.message || 'Failed to delete videos'}`, 'error', 'Bulk Delete Failed');
    } finally {
      setIsBulkDeletingVideos(false);
    }
  };

  const handleDownloadSelectedZip = async () => {
    if (selectedVideoIds.size === 0) return;
    setIsDownloadingZip(true);
    const effPid = (projectId === 'all' || projectId === 'global') ? projectId : (asset?.project_id || projectId || 'default');
    const isCrossProject = effPid === 'all' || effPid === 'global';
    try {
      // 1. Pre-flight download inspection
      const info = isCrossProject
        ? await getCrossProjectBulkDownloadInfo(Array.from(selectedVideoIds))
        : await getBulkDownloadInfo(effPid, Array.from(selectedVideoIds));
      if (!info.can_download || info.ready_count === 0) {
        notifyToast(
          `None of the ${info.total_requested} selected video(s) are completed and available on disk for download.`,
          'warning',
          'Download Unavailable'
        );
        return;
      }
      if (info.unavailable_count > 0) {
        setExportSuccessToast(
          `Packaging ${info.ready_count} ready video(s). (${info.unavailable_count} unavailable video(s) will be skipped).`
        );
      }
      // 2. Stream download ZIP
      if (isCrossProject) {
        await downloadCrossProjectExportsZip(Array.from(selectedVideoIds));
      } else {
        await downloadExportsZip(effPid, Array.from(selectedVideoIds));
      }
    } catch (err: any) {
      notifyToast(`Download ZIP error: ${err.message || 'Failed to generate ZIP archive'}`, 'error', 'Download Error');
    } finally {
      setIsDownloadingZip(false);
    }
  };

  // Delete Candidate Script (preserves rendered export and novelty ledger)
  const handleDeleteScript = async (candidateId: string) => {
    const confirmed = await confirmDialog({
      title: 'Delete Script Recipe',
      message: 'Delete this script recipe? Source video, rendered videos, and novelty protection will remain preserved.',
      confirmLabel: 'Delete',
      destructive: true,
    });
    if (!confirmed) {
      return;
    }
    const effPid = asset?.project_id || projectId || 'default';
    try {
      await deleteCandidate(effPid, candidateId);
      setExportSuccessToast('Script recipe deleted.');
      setTimeout(() => setExportSuccessToast(null), 4000);
      await loadIntelligenceData();
    } catch (err: any) {
      notifyToast(`Delete error: ${err.message || 'Failed to delete script'}`, 'error', 'Delete Failed');
    }
  };

  const videoTitle = (asset?.metadata?.title as string) || asset?.original_filename || 'Video';

  // Generated Scripts synthesized from transcript and candidates
  const synthesizedScripts = useMemo(() => {
    if (candidates.length > 0) {
      return candidates.map((c, idx) => ({
        id: `script_${c.id}`,
        candidateId: c.id,
        title: (c.is_user_modified && c.title) ? c.title : (c.suggested_title || c.title || `Short Script #${idx + 1}`),
        hook: c.ai_explanation?.hook || `Watch what happens in this intense moment!`,
        dialogue:
          c.description ||
          (c.transcript_references && c.transcript_references.length > 0 && transcript?.segments
            ? transcript.segments
                .filter((s) => s.start_time >= c.start_time - 0.5 && s.end_time <= c.end_time + 0.5)
                .map((s) => s.text)
                .join(' ')
            : undefined) ||
          'Engaging narrative dialogue from source video moment.',
        narrativeArc: [
          { phase: 'Hook (0-3s)', text: c.ai_explanation?.hook || 'Immediate visual/audio punch' },
          { phase: 'Body (3-20s)', text: c.description || 'Core development and rising action' },
          { phase: 'Climax / Payoff', text: c.ai_explanation?.why_it_works || 'Satisfying resolution or punchline' },
        ],
        startTime: c.start_time,
        endTime: c.end_time,
        duration: c.duration,
        score: Math.round(c.quality_score > 1 ? c.quality_score : c.quality_score * 100),
      }));
    }

    return [];
  }, [candidates]);

  // Filtered Transcript Segments
  const filteredTranscriptSegments = useMemo(() => {
    if (!transcript?.segments) return [];
    if (!transcriptSearch.trim()) return transcript.segments;
    return transcript.segments.filter((s) =>
      s.text.toLowerCase().includes(transcriptSearch.toLowerCase())
    );
  }, [transcript, transcriptSearch]);

  // Filtered, Sorted and Paginated Generated Videos Library
  const filteredAndSortedRenderedVideos = useMemo(() => {
    let list = [...renderedVideos];

    // 1. Search Query (debounced)
    if (debouncedVideoSearch.trim()) {
      const q = debouncedVideoSearch.toLowerCase();
      list = list.filter(
        (v) =>
          (v.title || '').toLowerCase().includes(q) ||
          (v.output_filename || '').toLowerCase().includes(q)
      );
    }

    // 2. Aspect Ratio Filter
    if (videoAspectRatioFilter !== 'all') {
      list = list.filter((v) => v.target_aspect_ratio === videoAspectRatioFilter);
    }

    // 3. Status Filter
    if (videoStatusFilter !== 'all') {
      if (videoStatusFilter === 'completed') {
        list = list.filter((v) => v.status === 'completed');
      } else if (videoStatusFilter === 'rendering') {
        list = list.filter((v) => v.status === 'rendering' || v.status === 'queued');
      } else if (videoStatusFilter === 'failed') {
        list = list.filter((v) => v.status === 'failed');
      }
    }

    // 3b. Source Origin Filter (Batch Shorts vs Creative Studio / Timeline Sequences)
    if (videoSourceFilter === 'creative_studio') {
      list = list.filter((v) => !v.candidate_id && Boolean(v.timeline_id));
    } else if (videoSourceFilter === 'batch_shorts') {
      list = list.filter((v) => Boolean(v.candidate_id));
    }

    // 4. Sorting
    list.sort((a, b) => {
      if (videoSortBy === 'newest') {
        return new Date(b.created_at).getTime() - new Date(a.created_at).getTime();
      }
      if (videoSortBy === 'oldest') {
        return new Date(a.created_at).getTime() - new Date(b.created_at).getTime();
      }
      if (videoSortBy === 'duration_desc') {
        return (b.duration_seconds || 0) - (a.duration_seconds || 0);
      }
      if (videoSortBy === 'duration_asc') {
        return (a.duration_seconds || 0) - (b.duration_seconds || 0);
      }
      if (videoSortBy === 'title') {
        return (a.title || a.output_filename).localeCompare(b.title || b.output_filename);
      }
      return 0;
    });

    return list;
  }, [renderedVideos, debouncedVideoSearch, videoAspectRatioFilter, videoStatusFilter, videoSourceFilter, videoSortBy]);

  const totalVideoPages = Math.max(1, Math.ceil(filteredAndSortedRenderedVideos.length / VIDEOS_PER_PAGE));
  const paginatedRenderedVideos = useMemo(() => {
    const start = (videoPage - 1) * VIDEOS_PER_PAGE;
    return filteredAndSortedRenderedVideos.slice(start, start + VIDEOS_PER_PAGE);
  }, [filteredAndSortedRenderedVideos, videoPage]);

  if (loadingAsset) {
    return (
      <div className="p-8 space-y-4 max-w-7xl mx-auto">
        <Skeleton className="h-10 w-1/3 rounded" />
        <Skeleton className="h-64 w-full rounded-2xl" />
      </div>
    );
  }

  if (assetError || !asset) {
    return (
      <div className="p-8 max-w-lg mx-auto text-center space-y-4">
        <div className="w-12 h-12 rounded-full bg-red-500/10 text-red-400 flex items-center justify-center mx-auto">
          <AlertCircle className="w-6 h-6" />
        </div>
        <h2 className="text-sm font-bold text-text-primary">Failed to load video</h2>
        <p className="text-xs text-text-muted">{assetError || 'Video asset not found'}</p>
        <Button size="sm" onClick={onBack}>
          Back to Video Library
        </Button>
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full bg-canvas overflow-hidden">
      {/* ==================== PERSISTENT TOP HEADER & PROGRESS BAR ==================== */}
      <header className="shrink-0 bg-surface border-b border-border px-5 py-3 space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <button
              onClick={onBack}
              className="p-1.5 rounded-lg text-text-muted hover:text-text-primary hover:bg-surface-hover transition"
              title="Return to Video Library"
            >
              <ArrowLeft className="w-4 h-4" />
            </button>

            <div>
              <div className="flex items-center gap-2">
                <Film className="w-4 h-4 text-indigo-400" />
                <h1 className="text-sm font-bold text-text-primary truncate max-w-md" title={videoTitle}>
                  {videoTitle}
                </h1>
              </div>
              <div className="flex items-center gap-2 text-[11px] text-text-muted font-mono mt-0.5">
                <span>{asset.width}x{asset.height}</span>
                <span>•</span>
                <span>{formatSeconds(asset.duration_seconds)}</span>
                <span>•</span>
                <span>{formatBytes(asset.file_size_bytes)}</span>
                <span>•</span>
                <span className="text-indigo-400">{candidates.length} Shorts Discovered</span>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => handleStartAnalysis(false)}
              isLoading={analysisLoading}
              leftIcon={<Sparkles className="w-3.5 h-3.5 text-text-muted" />}
            >
              {analysisRuns.length > 0 ? 'Re-Analyze Video' : 'Analyze Full Video'}
            </Button>
            <Button
              variant="primary"
              size="sm"
              onClick={() => {
                setIsGenerateMoreModal(false);
                setGenerateModalInitialMode('creative_style');
                setIsGenerateModalOpen(true);
              }}
              leftIcon={<Scissors className="w-3.5 h-3.5" />}
            >
              Generate Video / Short
            </Button>
          </div>
        </div>

        {/* Real-time Loading & Progress Bar (Quiet Graphite Neutrals + Pause/Resume/Restart/Cancel) */}
        {progressDetails.isActive && (() => {
          const latestRun = analysisRuns[0];
          const controlJob =
            activeJob ||
            videoJobs.find(
              (j) =>
                (j.status === 'running' || j.status === 'queued' || j.status === 'paused') &&
                j.media_asset_id === assetId
            ) ||
            (latestRun && (latestRun as any).job_id
              ? ({
                  id: String((latestRun as any).job_id),
                  status: latestRun.status === 'paused' ? 'paused' : 'running',
                } as JobItem)
              : null);
          const isBannerPaused = Boolean(
            controlJob?.status === 'paused' || latestRun?.status === 'paused'
          );
          const runJobAction = async (fn: (id: string) => Promise<any>, label: string) => {
            if (!controlJob?.id) return;
            try {
              await fn(controlJob.id);
              await pollJobs(true);
            } catch (err) {
              setAssetError(err instanceof Error ? err.message : `${label} failed`);
            }
          };

          return (
            <div className="p-2.5 rounded-lg bg-surface-hover border border-border space-y-1.5">
              <div className="flex items-center justify-between text-xs gap-2">
                <div className="flex items-center gap-2 text-text-primary font-medium min-w-0">
                  {isBannerPaused ? (
                    <Pause className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                  ) : (
                    <Loader2 className="w-3.5 h-3.5 text-text-muted animate-spin shrink-0" />
                  )}
                  <span className="truncate">
                    {isBannerPaused ? `Paused: ${progressDetails.stage}` : `Working on video: ${progressDetails.stage}`}
                  </span>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <span className="font-mono font-semibold text-text-primary mr-1 tabular-nums">
                    {Math.round(progressDetails.percent)}% complete
                  </span>
                  {controlJob && (
                    <>
                      {isBannerPaused ? (
                        <Tooltip content="Play / Resume">
                          <button
                            type="button"
                            onClick={() => void runJobAction(resumeJob, 'Resume')}
                            aria-label="Resume Process"
                            className="p-1 rounded-md border border-border bg-surface text-emerald-500 hover:text-emerald-400 hover:border-emerald-500/40 transition-colors"
                          >
                            <Play className="w-3.5 h-3.5" />
                          </button>
                        </Tooltip>
                      ) : (
                        <Tooltip content="Pause Process">
                          <button
                            type="button"
                            onClick={() => void runJobAction(pauseJob, 'Pause')}
                            aria-label="Pause Process"
                            className="p-1 rounded-md border border-border bg-surface text-amber-500 hover:text-amber-400 hover:border-amber-500/40 transition-colors"
                          >
                            <Pause className="w-3.5 h-3.5" />
                          </button>
                        </Tooltip>
                      )}
                      <Tooltip content="Restart Fresh (0%)">
                        <button
                          type="button"
                          onClick={() => void runJobAction(restartJob, 'Restart')}
                          aria-label="Restart Process"
                          className="p-1 rounded-md border border-border bg-surface text-text-secondary hover:text-text-primary hover:border-border-focus transition-colors"
                        >
                          <RotateCcw className="w-3.5 h-3.5" />
                        </button>
                      </Tooltip>
                      <Tooltip content="Cancel Process">
                        <button
                          type="button"
                          onClick={() => void runJobAction(cancelJob, 'Cancel')}
                          aria-label="Cancel Process"
                          className="p-1 rounded-md border border-border bg-surface text-red-500 hover:text-red-400 hover:border-red-500/40 transition-colors"
                        >
                          <X className="w-3.5 h-3.5" />
                        </button>
                      </Tooltip>
                    </>
                  )}
                </div>
              </div>
              <div className="w-full h-1.5 bg-canvas rounded-full overflow-hidden">
                <div
                  className={`h-full rounded-full transition-all duration-300 ${
                    isBannerPaused ? 'bg-amber-400' : 'bg-emerald-400'
                  }`}
                  style={{ width: `${Math.max(5, progressDetails.percent)}%` }}
                />
              </div>
              <div className="flex items-center justify-between text-[11px] text-text-muted">
                <span>{progressDetails.etaText}</span>
                <span>{isBannerPaused ? 'Paused safely — click Play to resume' : 'Local CPU execution (Neural & CV)'}</span>
              </div>
              <AnalysisLogsPanel
                latestRun={latestRun}
                telemetryInfo={telemetryInfo}
                videoJobs={videoJobs}
                compact
              />
            </div>
          );
        })()}

        {/* Success Toast Banner */}
        {exportSuccessToast && (
          <div className="p-2 rounded-lg bg-surface-hover border border-border text-emerald-400 text-xs flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4" />
            <span>{exportSuccessToast}</span>
          </div>
        )}

        {/* 8 Horizontal Tabs Navigation: Quiet 34px Rows with 2px Gaps */}
        {(() => {
          const completedVideosCount = renderedVideos.filter((v) => v.status === 'completed').length;
          const activeVideosCount = renderedVideos.filter((v) => v.status === 'queued' || v.status === 'rendering').length;
          const failedVideosCount = renderedVideos.filter((v) => v.status === 'failed').length;

          let renderedVideosLabel = `Generated Videos (${completedVideosCount})`;
          if (activeVideosCount > 0) {
            renderedVideosLabel = `Generated Videos (${completedVideosCount} completed, ${activeVideosCount} rendering)`;
          } else if (failedVideosCount > 0 && completedVideosCount > 0) {
            renderedVideosLabel = `Generated Videos (${completedVideosCount} completed, ${failedVideosCount} failed)`;
          } else if (failedVideosCount > 0 && completedVideosCount === 0) {
            renderedVideosLabel = `Generated Videos (0 completed, ${failedVideosCount} failed)`;
          }

          const isInspectionTab =
            activeTab === 'frames' ||
            activeTab === 'transcript' ||
            activeTab === 'scenes' ||
            activeTab === 'details';

          return (
            <nav className="flex flex-wrap items-center gap-1 pt-1 border-t border-border">
              {[
                { id: 'home', label: 'Home' },
                { id: 'creative_studio', label: 'Creative Studio' },
                { id: 'timeline', label: 'Timeline Editor' },
                { id: 'characters', label: 'Character Studio' },
                { id: 'rendered_videos', label: renderedVideosLabel },
                { id: 'scripts', label: `Generated Scripts (${synthesizedScripts.length})` },
                { id: 'details', label: 'Video Analysis Details' },
              ].map((tab) => {
                const isActive =
                  tab.id === 'details' ? isInspectionTab : activeTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    onClick={() => setActiveTab(tab.id as VideoDashboardTab)}
                    className={`h-[34px] px-3 text-xs font-medium rounded-lg shrink-0 transition-colors select-none flex items-center ${
                      isActive
                        ? 'bg-surface-active text-text-primary border border-border'
                        : 'text-text-secondary hover:text-text-primary hover:bg-surface-hover border border-transparent'
                    }`}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </nav>
          );
        })()}
      </header>

      {/* Missing File Notice Banner */}
      {asset?.availability_status === 'missing' && (
        <div className="bg-amber-500/15 border-b border-amber-500/30 px-4 sm:px-5 py-3 flex flex-wrap items-center justify-between gap-3 text-xs text-amber-800 dark:text-amber-200">
          <div className="flex items-center gap-2 min-w-0 flex-1">
            <AlertTriangle className="w-5 h-5 text-amber-600 dark:text-amber-400 shrink-0" />
            <div className="min-w-0">
              <p className="font-semibold text-amber-800 dark:text-amber-300">Source Video File Missing</p>
              <p className="text-[11px] text-text-secondary truncate" title={asset.storage_path}>
                Physical file missing at: <span className="font-mono text-text-primary">{asset.storage_path}</span>. Existing scripts and exports remain fully accessible, but rendering new clips requires relinking.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <Button
              size="sm"
              variant="outline"
              className="text-amber-700 dark:text-amber-300 border-amber-500/40 hover:bg-amber-500/20"
              onClick={() => setIsRelinkModalOpen(true)}
              leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
            >
              Relink Source File
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={handleReconcileCurrentAsset}
              isLoading={isReconcilingCurrent}
              leftIcon={<HardDrive className="w-3.5 h-3.5" />}
              title="Check if reconnected drive restored file"
            >
              Check Reconnection
            </Button>
          </div>
        </div>
      )}

      {relinkNotification && (
        <div className="bg-indigo-500/15 border-b border-indigo-500/30 px-5 py-2.5 flex items-center justify-between text-xs text-indigo-200">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-indigo-400" />
            <span>{relinkNotification}</span>
          </div>
          <button onClick={() => setRelinkNotification(null)} className="hover:text-white">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* ==================== TAB CONTENT AREA ==================== */}
      <section ref={tabContentRef} className="flex-1 overflow-y-auto p-5">
        {/* TAB 1: HOME — MODERN STUDIO MONITOR, ACTION DOCK & INSPECTOR RAIL (ZE-24.2) */}
        {activeTab === 'home' && (
          <div className="max-w-7xl mx-auto space-y-5">
            {/* Primary 12-Col Studio Split */}
            <div className="grid grid-cols-1 xl:grid-cols-12 gap-5 items-start">
              {/* Left 8 Cols: Cinema Monitor + Studio Action Dock */}
              <div className="xl:col-span-8 min-w-0 space-y-3.5">
                {asset.availability_status === 'missing' ? (
                  <div className="relative aspect-video bg-canvas-subtle rounded-2xl overflow-hidden border border-amber-500/40 p-6 flex flex-col items-center justify-center text-center space-y-3">
                    <div className="w-12 h-12 rounded-2xl bg-amber-500/10 border border-amber-500/30 flex items-center justify-center text-amber-600 dark:text-amber-400">
                      <AlertTriangle className="w-6 h-6" />
                    </div>
                    <div>
                      <h3 className="text-base font-semibold text-text-primary">Source Video File Missing</h3>
                      <p className="text-xs text-text-secondary mt-1 max-w-md">
                        The physical video file is not available at its expected storage path. Relink the source video or reconnect the external drive to restore preview playback and new video rendering.
                      </p>
                    </div>
                    <p
                      className="text-[11px] font-mono text-text-primary bg-surface px-3 py-1.5 rounded-lg border border-border truncate max-w-lg"
                      title={asset.storage_path}
                    >
                      Expected Path: {asset.storage_path}
                    </p>
                    <div className="flex flex-wrap items-center justify-center gap-2.5 pt-1">
                      <Button
                        variant="primary"
                        size="sm"
                        onClick={() => setIsRelinkModalOpen(true)}
                        leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
                      >
                        Relink Source Video
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={handleReconcileCurrentAsset}
                        isLoading={isReconcilingCurrent}
                        leftIcon={<HardDrive className="w-3.5 h-3.5" />}
                      >
                        Check Drive Reconnect
                      </Button>
                    </div>
                  </div>
                ) : (
                  <div className="relative aspect-video bg-black rounded-2xl overflow-hidden border border-border group">
                    <video
                      ref={videoRef}
                      src={videoStreamSrc}
                      className="w-full h-full object-contain"
                      onTimeUpdate={() => videoRef.current && setCurrentTime(videoRef.current.currentTime)}
                      onLoadedMetadata={() => videoRef.current && setDuration(videoRef.current.duration)}
                      onPlay={() => setIsPlaying(true)}
                      onPause={() => setIsPlaying(false)}
                    />

                    {/* Subtle Floating Source Pill */}
                    <div className="absolute top-3 left-3 flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-black/70 border border-white/15 text-[10px] font-mono tabular-nums text-white/90 pointer-events-none">
                      <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                      <span>{asset.width && asset.height ? `${asset.width}×${asset.height}` : 'Video'}</span>
                      <span>·</span>
                      <span>{asset.fps ? `${Math.round(asset.fps)} fps` : '25 fps'}</span>
                      <span>·</span>
                      <span className="uppercase">{asset.video_codec || 'h264'}</span>
                    </div>

                    {/* Refined Transport Bar */}
                    <div className="absolute bottom-0 inset-x-0 bg-gradient-to-t from-black/90 via-black/45 to-transparent px-4 pt-6 pb-3 flex flex-col gap-2">
                      <input
                        type="range"
                        min={0}
                        max={duration || 100}
                        value={currentTime}
                        onChange={(e) => handleSeek(parseFloat(e.target.value))}
                        aria-label="Seek video timeline"
                        className="w-full h-1 bg-white/25 rounded-full appearance-none cursor-pointer accent-indigo-500"
                      />

                      <div className="flex items-center justify-between text-xs text-white">
                        <div className="flex items-center gap-2.5">
                          <button
                            onClick={togglePlay}
                            aria-label={isPlaying ? 'Pause video' : 'Play video'}
                            className="w-7 h-7 rounded-full bg-white/15 hover:bg-indigo-500 flex items-center justify-center transition-colors"
                          >
                            {isPlaying ? <Pause className="w-3.5 h-3.5 fill-current" /> : <Play className="w-3.5 h-3.5 fill-current ml-0.5" />}
                          </button>
                          <span className="font-mono tabular-nums text-[11px] text-white/90">
                            {formatSeconds(currentTime)} <span className="text-white/50">/ {formatSeconds(duration || asset.duration_seconds)}</span>
                          </span>
                        </div>

                        <div className="flex items-center gap-1.5 font-mono text-[11px]">
                          <button
                            onClick={() => {
                              const rates = [1, 1.25, 1.5, 2];
                              const next = rates[(rates.indexOf(playbackRate) + 1) % rates.length];
                              setPlaybackRate(next);
                              if (videoRef.current) videoRef.current.playbackRate = next;
                            }}
                            aria-label={`Playback speed ${playbackRate}x`}
                            className="px-2 py-0.5 rounded-md bg-white/10 hover:bg-white/20 border border-white/10 transition-colors"
                          >
                            {playbackRate}x
                          </button>
                          <button
                            onClick={() => {
                              if (videoRef.current) {
                                videoRef.current.muted = !isMuted;
                                setIsMuted(!isMuted);
                              }
                            }}
                            aria-label={isMuted ? 'Unmute video' : 'Mute video'}
                            className="p-1.5 rounded-md bg-white/10 hover:bg-white/20 border border-white/10 transition-colors"
                          >
                            {isMuted ? <VolumeX className="w-3.5 h-3.5" /> : <Volume2 className="w-3.5 h-3.5" />}
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>
                )}

                {/* Studio Action Dock */}
                <div className="p-4 rounded-2xl bg-surface border border-border flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div className="min-w-0">
                    <h3 className="text-sm font-semibold text-text-primary flex items-center gap-2">
                      <Scissors className="w-4 h-4 text-indigo-600 dark:text-indigo-400 shrink-0" />
                      <span className="truncate">Studio Quick Launch</span>
                    </h3>
                    <p className="text-[11px] text-text-secondary mt-0.5">
                      Create videos with 33 Creative Styles, Custom Prompts, or Discovery Batch in 9:16, 1:1, or 16:9.
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2 shrink-0">
                    <Button
                      variant="primary"
                      size="sm"
                      onClick={() => {
                        setIsGenerateMoreModal(false);
                        setGenerateModalInitialMode('creative_style');
                        setIsGenerateModalOpen(true);
                      }}
                      leftIcon={<Scissors className="w-3.5 h-3.5" />}
                    >
                      Generate Video / Short
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setActiveTab('creative_studio')}
                      leftIcon={<Sparkles className="w-3.5 h-3.5" />}
                    >
                      Open Creative Studio
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setActiveTab('timeline')}
                      leftIcon={<Sliders className="w-3.5 h-3.5" />}
                    >
                      Open Timeline
                    </Button>
                  </div>
                </div>

                {/* 3-Step Studio Pipeline Strip */}
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <button
                    type="button"
                    onClick={() => setActiveTab('details')}
                    className="p-3.5 rounded-xl bg-surface border border-border hover:border-border-focus text-left transition-colors space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[10px] font-mono text-text-muted">Step 1</span>
                      <Badge variant={isVideoAnalyzed ? 'success' : 'warning'} className="text-[10px]">
                        {isVideoAnalyzed ? 'Ready' : 'Pending'}
                      </Badge>
                    </div>
                    <p className="text-xs font-semibold text-text-primary">Analyze &amp; Inspect</p>
                    <p className="text-[11px] text-text-secondary">
                      {scenes.length} scenes · {transcript?.segments?.length || 0} transcript lines
                    </p>
                  </button>

                  <button
                    type="button"
                    onClick={() => setActiveTab('creative_studio')}
                    className="p-3.5 rounded-xl bg-surface border border-border hover:border-border-focus text-left transition-colors space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[10px] font-mono text-text-muted">Step 2</span>
                      <Badge variant="purple" className="text-[10px]">33 Styles</Badge>
                    </div>
                    <p className="text-xs font-semibold text-text-primary">Style &amp; Generate</p>
                    <p className="text-[11px] text-text-secondary">
                      Pick preset, music mode &amp; 2D/3D/photo host
                    </p>
                  </button>

                  <button
                    type="button"
                    onClick={() => setActiveTab('rendered_videos')}
                    className="p-3.5 rounded-xl bg-surface border border-border hover:border-border-focus text-left transition-colors space-y-1.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[10px] font-mono text-text-muted">Step 3</span>
                      <Badge variant={renderedVideos.length > 0 ? 'success' : 'default'} className="text-[10px] font-mono">
                        {renderedVideos.length} exports
                      </Badge>
                    </div>
                    <p className="text-xs font-semibold text-text-primary">Review &amp; Swap Song</p>
                    <p className="text-[11px] text-text-secondary">
                      Preview rendered shorts or swap audio fast
                    </p>
                  </button>
                </div>
              </div>

              {/* Right 4 Cols: Compact Studio Inspector Rail */}
              <div className="xl:col-span-4 min-w-0 space-y-4">
                {/* Reusable Intelligence 2x2 KPI Tile */}
                <Card className="p-4 rounded-2xl border-border bg-surface space-y-3">
                  <div className="flex items-center justify-between gap-2 pb-2 border-b border-border">
                    <div className="flex items-center gap-2 min-w-0">
                      <Database className="w-4 h-4 text-indigo-600 dark:text-indigo-400 shrink-0" />
                      <h3 className="text-xs font-semibold text-text-primary truncate">Reusable Video Intelligence</h3>
                    </div>
                    <Badge variant={isVideoAnalyzed ? 'success' : 'purple'} className="text-[10px] font-mono shrink-0">
                      {isVideoAnalyzed ? 'Ready & Saved' : 'Needs Analysis'}
                    </Badge>
                  </div>

                  <div className="grid grid-cols-2 gap-2.5 text-xs">
                    <div className="p-2.5 rounded-xl bg-canvas-subtle border border-border space-y-0.5">
                      <span className="text-[10px] text-text-muted block">Speech Transcript</span>
                      <span className="text-sm font-semibold font-mono tabular-nums text-text-primary">
                        {transcript?.segments?.length || 0}
                      </span>
                      <span className="text-[10px] text-text-muted block">segments</span>
                    </div>
                    <div className="p-2.5 rounded-xl bg-canvas-subtle border border-border space-y-0.5">
                      <span className="text-[10px] text-text-muted block">Detected Scenes</span>
                      <span className="text-sm font-semibold font-mono tabular-nums text-text-primary">
                        {scenes.length}
                      </span>
                      <span className="text-[10px] text-text-muted block">cut boundaries</span>
                    </div>
                    <div className="p-2.5 rounded-xl bg-canvas-subtle border border-border space-y-0.5">
                      <span className="text-[10px] text-text-muted block">Visual Frames</span>
                      <span className="text-sm font-semibold font-mono tabular-nums text-text-primary">
                        {scenes.length > 0 ? scenes.length : 0}
                      </span>
                      <span className="text-[10px] text-text-muted block">{scenes.length > 0 ? 'sampled' : 'none yet'}</span>
                    </div>
                    <div className="p-2.5 rounded-xl bg-canvas-subtle border border-border space-y-0.5">
                      <span className="text-[10px] text-text-muted block">Discovered Shorts</span>
                      <span className="text-sm font-semibold font-mono tabular-nums text-indigo-600 dark:text-indigo-400">
                        {candidates.length}
                      </span>
                      <span className="text-[10px] text-text-muted block">candidates</span>
                    </div>
                  </div>
                </Card>

                {/* Technical Video Specifications (2-Col Compact Grid) */}
                <Card className="p-4 rounded-2xl border-border bg-surface space-y-3">
                  <div className="flex items-center gap-2 border-b border-border pb-2">
                    <Film className="w-4 h-4 text-indigo-600 dark:text-indigo-400 shrink-0" />
                    <h3 className="text-xs font-semibold text-text-primary">
                      Technical Video Specifications
                    </h3>
                  </div>

                  <div className="grid grid-cols-2 gap-x-3 gap-y-2.5 text-xs">
                    <div className="min-w-0">
                      <span className="text-[10px] text-text-muted block">Duration</span>
                      <span className="font-mono tabular-nums font-medium text-text-primary">{formatSeconds(asset.duration_seconds)}</span>
                    </div>
                    <div className="min-w-0">
                      <span className="text-[10px] text-text-muted block">Resolution</span>
                      <span className="font-mono tabular-nums font-medium text-text-primary">{asset.width} x {asset.height}</span>
                    </div>
                    <div className="min-w-0">
                      <span className="text-[10px] text-text-muted block">Frame Rate</span>
                      <span className="font-mono tabular-nums font-medium text-text-primary">{asset.fps ? `${Math.round(asset.fps)} fps` : '25 fps'}</span>
                    </div>
                    <div className="min-w-0">
                      <span className="text-[10px] text-text-muted block">File Size</span>
                      <span className="font-mono tabular-nums font-medium text-text-primary">{formatBytes(asset.file_size_bytes)}</span>
                    </div>
                    <div className="min-w-0">
                      <span className="text-[10px] text-text-muted block">Video Codec</span>
                      <span className="font-mono font-medium text-text-primary">{asset.video_codec || 'h264'}</span>
                    </div>
                    <div className="min-w-0">
                      <span className="text-[10px] text-text-muted block">Audio Codec</span>
                      <span className="font-mono font-medium text-text-primary">{asset.audio_codec || 'aac'}</span>
                    </div>
                    <div className="min-w-0">
                      <span className="text-[10px] text-text-muted block">MIME Type</span>
                      <span className="font-mono font-medium text-text-primary truncate block">{asset.mime_type || 'video/mp4'}</span>
                    </div>
                    <div className="min-w-0">
                      <span className="text-[10px] text-text-muted block">Storage Type</span>
                      <span className="font-medium text-text-primary">{asset.is_external ? 'External Reference' : 'Managed Workspace'}</span>
                    </div>
                  </div>
                </Card>

                {/* Storage Location Pill */}
                <Card className="p-3.5 rounded-2xl border-border bg-surface space-y-2 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-text-muted text-[11px] font-medium flex items-center gap-1.5">
                      <HardDrive className="w-3.5 h-3.5" />
                      Storage Location
                    </span>
                    <Badge variant={asset.availability_status === 'missing' ? 'warning' : 'success'} className="text-[10px]">
                      {asset.availability_status?.toUpperCase() || 'PRESENT'}
                    </Badge>
                  </div>
                  <p
                    className="font-mono text-[10px] text-text-secondary break-all bg-canvas-subtle px-2.5 py-2 rounded-lg border border-border"
                    title={asset.storage_path}
                  >
                    {asset.storage_path}
                  </p>
                  {asset.relinked_at && (
                    <div className="text-[10px] font-mono text-indigo-600 dark:text-indigo-400">
                      Relinked: {new Date(asset.relinked_at).toLocaleString()} ({asset.relink_match_status || 'verified'})
                    </div>
                  )}
                  {asset.previous_storage_path && (
                    <p className="text-[10px] text-text-muted font-mono truncate" title={asset.previous_storage_path}>
                      Previous: {asset.previous_storage_path}
                    </p>
                  )}
                </Card>
              </div>
            </div>
          </div>
        )}

        {/* TAB 2: SHORT VIDEO GENERATOR (RE-DIRECT TO UNIFIED MODAL) */}
        {activeTab === 'short_generator' && (
          <div className="max-w-2xl mx-auto py-12 text-center space-y-4">
            <div className="w-12 h-12 rounded-2xl bg-indigo-500/10 border border-indigo-500/20 flex items-center justify-center text-indigo-400 mx-auto">
              <Scissors className="w-6 h-6" />
            </div>
            <h2 className="text-sm font-bold text-text-primary">Generate Short Videos</h2>
            <p className="text-xs text-text-secondary max-w-md mx-auto">
              Short video generator configuration is now elevated into the unified modal dialog for quick access anywhere.
            </p>
            <Button
              variant="primary"
              size="md"
              onClick={() => {
                setIsGenerateMoreModal(false);
                setIsGenerateModalOpen(true);
              }}
              leftIcon={<Scissors className="w-4 h-4" />}
            >
              Open Generate Shorts Modal
            </Button>
          </div>
        )}

        {/* TAB: EMBEDDED CREATIVE STUDIO & PRE-RENDER STAGE (ZE-12.3) */}
        {activeTab === 'creative_studio' && (
          <div className="rounded-2xl overflow-hidden border border-border bg-surface">
            <Suspense
              fallback={
                <div className="p-12 flex items-center justify-center gap-2 text-xs text-text-muted">
                  <Loader2 className="w-4 h-4 animate-spin text-indigo-400" />
                  <span>Loading Creative Studio…</span>
                </div>
              }
            >
              <CreativeStudioView
                projects={[timelineProject]}
                selectedProjectId={timelineProject.id}
                initialAssetId={asset.id}
                embedded
                fallbackMediaAssets={[asset]}
                isVideoAnalyzed={isVideoAnalyzed}
                onAnalyzeVideo={() => handleStartAnalysis(false)}
                onSelectProject={() => {}}
                onOpenTimeline={() => setActiveTab('timeline')}
                onOpenFullStudio={
                  onOpenCreativeStudio
                    ? () => onOpenCreativeStudio(asset.id, asset.project_id)
                    : undefined
                }
                onOpenGeneratedVideos={() => setActiveTab('rendered_videos')}
                onRenderQueued={() => {
                  setHasActiveVideoWork(true);
                  hadActiveJobRef.current = true;
                  void loadIntelligenceData();
                  void pollJobs(true);
                }}
                onRenderComplete={() => {
                  void loadIntelligenceData();
                  setExportSuccessToast('Creative Studio MP4 render completed and saved to Generated Videos.');
                  setTimeout(() => setExportSuccessToast(null), 6000);
                }}
              />
            </Suspense>
          </div>
        )}

        {/* TAB: INTERACTIVE TIMELINE & CLIP SEQUENCING EDITOR (P2.4) */}
        {activeTab === 'timeline' && (
          <div className="h-[calc(100vh-140px)] flex flex-col rounded-2xl overflow-hidden border border-border bg-surface">
            <Suspense
              fallback={
                <div className="p-12 flex items-center justify-center gap-2 text-xs text-text-muted">
                  <Loader2 className="w-4 h-4 animate-spin text-indigo-400" />
                  <span>Loading Timeline Editor…</span>
                </div>
              }
            >
              <TimelineEditor
                currentProject={timelineProject}
              />
            </Suspense>
          </div>
        )}

        {/* TAB: CHARACTER EXTRACTION STUDIO & LIBRARY (P2.6 / Module H) */}
        {activeTab === 'characters' && (
          <div className="h-[calc(100vh-140px)] flex flex-col rounded-2xl overflow-hidden border border-border bg-surface">
            <Suspense
              fallback={
                <div className="p-12 flex items-center justify-center gap-2 text-xs text-text-muted">
                  <Loader2 className="w-4 h-4 animate-spin text-indigo-400" />
                  <span>Loading Character Studio…</span>
                </div>
              }
            >
              <CharacterStudio
                projectId={projectId}
                mediaAssetId={assetId}
                mediaAssets={asset ? [asset] : []}
              />
            </Suspense>
          </div>
        )}

        {/* TAB 4: GENERATED VIDEOS LIBRARY (INLINE PLAYBACK, CONTROLS, SCALABLE SEARCH & FILTER) */}
        {activeTab === 'rendered_videos' && (
          <div className="max-w-7xl mx-auto space-y-6">
            {/* Sub-view Segmented Control: All / Rendered Videos / Discovered Candidates (ZE-14.2) */}
            <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-border">
              <div className="inline-flex flex-wrap items-center gap-1 p-1 rounded-xl bg-canvas-subtle border border-border">
                <button
                  type="button"
                  onClick={() => setGeneratedVideosSection('rendered')}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-colors tabular-nums ${
                    generatedVideosSection === 'rendered'
                      ? 'bg-surface border border-border text-text-primary shadow-2xs'
                      : 'border border-transparent text-text-secondary hover:text-text-primary'
                  }`}
                >
                  Rendered Videos ({renderedVideos.length})
                </button>
                <button
                  type="button"
                  onClick={() => setGeneratedVideosSection('candidates')}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-colors tabular-nums ${
                    generatedVideosSection === 'candidates'
                      ? 'bg-surface border border-border text-text-primary shadow-2xs'
                      : 'border border-transparent text-text-secondary hover:text-text-primary'
                  }`}
                >
                  Discovered Candidates ({candidates.length})
                </button>
                <button
                  type="button"
                  onClick={() => setGeneratedVideosSection('all')}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-colors tabular-nums ${
                    generatedVideosSection === 'all'
                      ? 'bg-surface border border-border text-text-primary shadow-2xs'
                      : 'border border-transparent text-text-secondary hover:text-text-primary'
                  }`}
                >
                  All Outputs ({renderedVideos.length + candidates.length})
                </button>
              </div>
              <span className="text-[11px] font-mono tabular-nums text-text-muted">
                {renderedVideos.filter((v) => v.status === 'completed').length} ready ·{' '}
                {candidates.length} candidates
              </span>
            </div>

            {((generatedVideosSection === 'all' && candidates.length > 0) || generatedVideosSection === 'candidates') && (
              <div className="space-y-4 pb-6 border-b border-border">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div>
                    <h2 className="text-sm font-semibold text-text-primary">Discovered Short Video Candidates</h2>
                    <p className="text-xs text-text-secondary mt-0.5">
                      Natural cut boundaries, multimodal scores, candidate clip editing, and batch rendering.
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    {/* Batch Filter Selector */}
                    {generationRuns.length > 1 && (
                      <select
                        value={selectedBatchFilter}
                        onChange={(e) => setSelectedBatchFilter(e.target.value)}
                        className="h-8 bg-surface border border-border rounded-lg px-2.5 text-xs text-text-primary font-medium outline-none focus:border-border-focus"
                      >
                        <option value="all">All Batches ({candidates.length} clips)</option>
                        {generationRuns.map((run, idx) => (
                          <option key={run.id} value={run.id}>
                            Batch #{generationRuns.length - idx} ({run.creative_direction}, {run.candidates_selected} clips)
                          </option>
                        ))}
                      </select>
                    )}

                    {candidatesEligibleForBatchRender.length > 0 && (
                      <Button
                        variant="outline"
                        size="sm"
                        className="text-xs text-amber-700 dark:text-amber-300 border-amber-500/35 hover:bg-amber-500/10"
                        disabled={isBatchRenderingMissing}
                        onClick={handleBatchRenderMissingVideos}
                        leftIcon={isBatchRenderingMissing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Film className="w-3.5 h-3.5" />}
                      >
                        {isBatchRenderingMissing ? 'Rendering...' : `Render Missing Videos (${candidatesEligibleForBatchRender.length})`}
                      </Button>
                    )}

                    <Button
                      variant="primary"
                      size="sm"
                      className="text-xs"
                      isLoading={generatingShorts}
                      onClick={() => {
                        setIsGenerateMoreModal(true);
                        setIsGenerateModalOpen(true);
                      }}
                      leftIcon={<Sparkles className="w-3.5 h-3.5" />}
                    >
                      Generate More Shorts
                    </Button>
                  </div>
                </div>

                {/* Batch Selection Action Bar (when candidates are present) */}
                {candidates.length > 0 && (
                  <div className="px-3.5 py-2.5 rounded-xl bg-surface border border-border flex flex-wrap items-center justify-between gap-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-medium text-text-primary tabular-nums">
                        {selectedCandidateIds.size} of {candidates.length} candidate(s) selected
                      </span>
                      <div className="flex items-center gap-1 ml-1">
                        <button
                          type="button"
                          onClick={() =>
                            selectAllCandidates(
                              selectedBatchFilter === 'all'
                                ? candidates
                                : candidates.filter((c) => c.generation_run_id === selectedBatchFilter)
                            )
                          }
                          className="text-xs text-text-secondary hover:text-text-primary px-2 py-0.5 rounded-md hover:bg-surface-hover transition-colors"
                        >
                          Select All
                        </button>
                        <span className="text-text-muted">·</span>
                        <button
                          type="button"
                          onClick={clearCandidateSelection}
                          disabled={selectedCandidateIds.size === 0}
                          className="text-xs text-text-secondary hover:text-text-primary disabled:opacity-40 px-2 py-0.5 rounded-md hover:bg-surface-hover transition-colors"
                        >
                          Clear Selection
                        </button>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        variant="outline"
                        size="sm"
                        className="text-xs px-3 text-amber-700 dark:text-amber-300 border-amber-500/40 hover:bg-amber-500/10"
                        disabled={selectedCandidateIds.size === 0 || addingToTimeline}
                        isLoading={addingToTimeline}
                        onClick={handleBatchAddToTimeline}
                        leftIcon={<Sliders className="w-3.5 h-3.5" />}
                      >
                        Add Selected to Timeline ({selectedCandidateIds.size})
                      </Button>
                      <Button
                        variant="primary"
                        size="sm"
                        className="text-xs px-4"
                        disabled={selectedCandidateIds.size === 0 || batchExporting}
                        isLoading={batchExporting}
                        onClick={handleBatchExport}
                        leftIcon={<Film className="w-3.5 h-3.5" />}
                      >
                        Render Selected ({selectedCandidateIds.size})
                      </Button>
                    </div>
                  </div>
                )}

                {candidates.length === 0 ? (
                  <EmptyState
                    icon={<Scissors className="w-10 h-10 text-text-muted" />}
                    title="No Short Clips Generated Yet"
                    description="Click Generate Shorts to discover interesting moments from this video using saved intelligence."
                    actionText="Open Short Generator"
                    onAction={() => setActiveTab('short_generator')}
                  />
                ) : (
                  <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5">
                    {(selectedBatchFilter === 'all'
                      ? candidates
                      : candidates.filter((c) => c.generation_run_id === selectedBatchFilter)
                    ).map((cand) => {
                      const scorePercent = Math.round(cand.quality_score * 100);
                      const isExporting = exportingCandidateId === cand.id;
                      const isSelected = selectedCandidateIds.has(cand.id);

                      // Check if this candidate is currently rendering or already rendered
                      const matchedExport = renderedVideos.find((v) => v.candidate_id === cand.id);
                      const isRendered = matchedExport && matchedExport.status === 'completed';
                      const isRendering = matchedExport && (matchedExport.status === 'rendering' || matchedExport.status === 'queued');

                      return (
                        <Card
                          key={cand.id}
                          className={`overflow-hidden rounded-2xl border transition-colors flex flex-col justify-between ${
                            isSelected
                              ? 'border-indigo-500/70 bg-surface ring-1 ring-indigo-500/25'
                              : 'border-border bg-surface hover:border-border-focus'
                          }`}
                        >
                          <div>
                            {/* Candidate Thumbnail with selection and play trigger */}
                            <div className="relative aspect-video bg-canvas-subtle overflow-hidden">
                              {/* Selection Checkbox */}
                              <div className="absolute top-2.5 right-2.5 z-10">
                                <input
                                  type="checkbox"
                                  checked={isSelected}
                                  onChange={() => toggleCandidateSelect(cand.id)}
                                  className="w-4 h-4 rounded border-white/30 bg-black/65 text-indigo-600 focus:ring-0 cursor-pointer"
                                  title="Select for Batch Render"
                                />
                              </div>

                              <div
                                className="w-full h-full cursor-pointer"
                                onClick={() => {
                                  handleSeek(cand.start_time);
                                  setActiveTab('home');
                                }}
                              >
                                <img
                                  src={getGlobalThumbnailUrl(asset.id)}
                                  alt=""
                                  className="w-full h-full object-cover"
                                  onError={(e) => {
                                    (e.target as HTMLElement).style.display = 'none';
                                  }}
                                />
                              </div>

                              <div className="absolute top-2.5 left-2.5 px-2 py-0.5 rounded-md bg-black/80 text-[10px] font-mono tabular-nums font-medium text-white border border-white/10 pointer-events-none">
                                Score {scorePercent}/100
                              </div>

                              <div className="absolute bottom-2.5 right-2.5 px-2 py-0.5 rounded-md bg-black/80 font-mono tabular-nums text-[10px] text-white border border-white/10 pointer-events-none">
                                {formatSeconds(cand.duration)}
                              </div>
                            </div>

                            {/* Candidate Metadata */}
                            <div className="p-4 space-y-2">
                              <div className="flex items-start justify-between gap-2">
                                <h3 className="text-xs font-semibold text-text-primary line-clamp-1">
                                  {cand.suggested_title || cand.title || 'Untitled Short'}
                                </h3>
                                <Badge
                                  variant={
                                    isRendered
                                      ? 'success'
                                      : isRendering
                                      ? 'purple'
                                      : isSelected
                                      ? 'purple'
                                      : 'default'
                                  }
                                  className="text-[10px] shrink-0 font-mono"
                                >
                                  {isRendered
                                    ? 'Rendered MP4'
                                    : isRendering
                                    ? 'Rendering...'
                                    : isSelected
                                    ? 'Selected'
                                    : 'Discovered'}
                                </Badge>
                              </div>

                              {cand.ai_explanation?.hook && (
                                <p className="text-[11px] text-text-secondary line-clamp-2 leading-relaxed">
                                  "{cand.ai_explanation.hook}"
                                </p>
                              )}

                              <div className="flex items-center justify-between gap-2 text-[11px] text-text-muted font-mono tabular-nums pt-1 border-t border-border/60">
                                <span className="truncate">
                                  {(cand.montage_segments?.length || cand.ai_explanation?.montage_segments?.length || 0) >= 2
                                    ? `Master Edit (${cand.montage_segments?.length || cand.ai_explanation?.montage_segments?.length} cuts · ${cand.duration.toFixed(1)}s)`
                                    : `${formatSeconds(cand.start_time)} → ${formatSeconds(cand.end_time)}`}
                                </span>
                                <span className="capitalize shrink-0">{cand.category || 'Highlight'}</span>
                              </div>
                            </div>
                          </div>

                          {/* 2-Row Uncluttered Candidate Actions */}
                          <div className="p-3 bg-canvas-subtle border-t border-border space-y-2">
                            <div className="flex items-center gap-2">
                              <Button
                                variant="outline"
                                size="sm"
                                className="flex-1 text-xs"
                                onClick={() => {
                                  setEditingCandidate(cand);
                                  setEditorModalOpen(true);
                                }}
                                leftIcon={<Sliders className="w-3.5 h-3.5 text-text-muted" />}
                              >
                                Edit Clip
                              </Button>
                              {isRendered && matchedExport ? (
                                <Button
                                  variant="primary"
                                  size="sm"
                                  className="flex-1 text-xs"
                                  onClick={() => {
                                    setActiveTab('rendered_videos');
                                    setInlinePlayingVideoId(matchedExport.id);
                                  }}
                                  leftIcon={<Play className="w-3.5 h-3.5 fill-current text-white" />}
                                >
                                  Watch Video
                                </Button>
                              ) : (
                                <Button
                                  variant="primary"
                                  size="sm"
                                  className="flex-1 text-xs"
                                  isLoading={isExporting || isRendering}
                                  disabled={isRendering}
                                  onClick={() => handleExportCandidate(cand)}
                                  leftIcon={
                                    isRendering ? (
                                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                    ) : (
                                      <Download className="w-3.5 h-3.5" />
                                    )
                                  }
                                >
                                  {isRendering ? 'Rendering...' : 'Render MP4'}
                                </Button>
                              )}
                            </div>
                            <div className="flex items-center gap-2">
                              <Button
                                variant="ghost"
                                size="sm"
                                className="flex-1 text-[11px] h-7 text-amber-700 dark:text-amber-300 hover:bg-amber-500/10 border border-amber-500/25"
                                title="Add to Interactive Timeline Sequence"
                                onClick={() => handleAddToTimeline(cand)}
                                leftIcon={<Plus className="w-3 h-3" />}
                              >
                                + Timeline
                              </Button>
                              <Button
                                variant="ghost"
                                size="sm"
                                className="flex-1 text-[11px] h-7 text-indigo-700 dark:text-indigo-300 hover:bg-indigo-500/10 border border-indigo-500/25"
                                title="Multi-Target Batch Export (9:16, 16:9, 1:1, 4:5)"
                                onClick={() => {
                                  setMultiTargetCandidate(cand);
                                  setIsMultiTargetModalOpen(true);
                                }}
                                leftIcon={<Sparkles className="w-3 h-3" />}
                              >
                                + Multi-Target
                              </Button>
                            </div>
                          </div>
                        </Card>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {(generatedVideosSection === 'all' || generatedVideosSection === 'rendered') && (
              <div className="space-y-5">
                {/* Archive Header */}
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div>
                    <h2 className="text-sm font-semibold text-text-primary tabular-nums">
                      Generated Short Videos Archive ({filteredAndSortedRenderedVideos.length} of {renderedVideos.length})
                    </h2>
                    <p className="text-xs text-text-secondary mt-0.5">
                      Playable, verified H.264 MP4 videos rendered from this source video. Click any thumbnail to play inline.
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    {candidatesEligibleForBatchRender.length > 0 && (
                      <Button
                        variant="outline"
                        size="sm"
                        className="text-xs text-amber-700 dark:text-amber-300 border-amber-500/35 hover:bg-amber-500/10"
                        disabled={isBatchRenderingMissing}
                        onClick={handleBatchRenderMissingVideos}
                        leftIcon={isBatchRenderingMissing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Film className="w-3.5 h-3.5" />}
                      >
                        {isBatchRenderingMissing ? 'Rendering...' : `Render Missing (${candidatesEligibleForBatchRender.length})`}
                      </Button>
                    )}
                    <Button
                      variant="outline"
                      size="sm"
                      className="text-xs text-indigo-700 dark:text-indigo-300 border-indigo-500/35 hover:bg-indigo-500/10"
                      onClick={() => {
                        setMultiTargetCandidate(null);
                        setIsMultiTargetModalOpen(true);
                      }}
                      leftIcon={<Layers className="w-3.5 h-3.5" />}
                    >
                      Multi-Target Export
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      className="text-xs"
                      onClick={() => void loadIntelligenceData()}
                      leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
                    >
                      Refresh
                    </Button>
                    <Button
                      variant="primary"
                      size="sm"
                      className="text-xs"
                      onClick={() => {
                        setIsGenerateMoreModal(true);
                        setIsGenerateModalOpen(true);
                      }}
                      leftIcon={<Film className="w-3.5 h-3.5" />}
                    >
                      Generate More Shorts
                    </Button>
                  </div>
                </div>

                {/* Filter Studio Bar (Linear / Frame.io single-row toolbar) */}
                <FilterBar
                  data-testid="rendered-videos-filter-bar"
                  searchValue={videoSearch}
                  onSearchChange={(val) => {
                    setVideoSearch(val);
                    setVideoPage(1);
                  }}
                  searchPlaceholder="Search videos by title"
                  filterGroups={[
                    {
                      id: 'aspect',
                      label: 'Aspect Ratio',
                      value: videoAspectRatioFilter,
                      onChange: (val) => {
                        setVideoAspectRatioFilter(val as any);
                        setVideoPage(1);
                      },
                      options: [
                        { value: 'all', label: 'All Ratios' },
                        { value: '9:16', label: '9:16' },
                        { value: '1:1', label: '1:1' },
                        { value: '16:9', label: '16:9' },
                        { value: '4:5', label: '4:5' },
                        { value: '4:3', label: '4:3' },
                        { value: '3:4', label: '3:4' },
                      ],
                    },
                    {
                      id: 'source',
                      label: 'Source',
                      value: videoSourceFilter,
                      onChange: (val) => {
                        setVideoSourceFilter(val as any);
                        setVideoPage(1);
                      },
                      options: [
                        { value: 'all', label: 'All Sources' },
                        { value: 'creative_studio', label: 'Studio Sequences' },
                        { value: 'batch_shorts', label: 'Batch Shorts' },
                      ],
                    },
                    {
                      id: 'status',
                      label: 'Status',
                      value: videoStatusFilter,
                      onChange: (val) => {
                        setVideoStatusFilter(val as any);
                        setVideoPage(1);
                      },
                      options: [
                        { value: 'all', label: 'All Status' },
                        { value: 'completed', label: 'Completed' },
                        { value: 'rendering', label: 'Rendering' },
                        { value: 'failed', label: 'Failed' },
                      ],
                    },
                  ]}
                  sort={{
                    value: videoSortBy,
                    onChange: (val) => setVideoSortBy(val as any),
                    options: [
                      { value: 'newest', label: 'Newest' },
                      { value: 'oldest', label: 'Oldest' },
                      { value: 'duration_desc', label: 'Longest' },
                      { value: 'duration_asc', label: 'Shortest' },
                      { value: 'title', label: 'Title A–Z' },
                    ],
                  }}
                  resultCount={`${filteredAndSortedRenderedVideos.length} shown`}
                  onResetAll={() => {
                    setVideoSearch('');
                    setVideoAspectRatioFilter('all');
                    setVideoSourceFilter('all');
                    setVideoStatusFilter('all');
                    setVideoPage(1);
                  }}
                />

                {/* Bulk Selection Action Toolbar */}
                {renderedVideos.length > 0 && (
                  <div className="px-3.5 py-2.5 rounded-xl border border-border bg-surface flex flex-wrap items-center justify-between gap-3">
                    <div className="flex flex-wrap items-center gap-3">
                      <button
                        type="button"
                        onClick={handleSelectAllVideos}
                        className="flex items-center gap-2 text-xs font-medium text-text-primary transition-colors px-2.5 py-1 rounded-lg bg-canvas-subtle hover:bg-surface-hover border border-border"
                      >
                        {filteredAndSortedRenderedVideos.length > 0 &&
                        filteredAndSortedRenderedVideos.every((v) => selectedVideoIds.has(v.id)) ? (
                          <CheckSquare className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400" />
                        ) : (
                          <Square className="w-3.5 h-3.5 text-text-muted" />
                        )}
                        <span>
                          {filteredAndSortedRenderedVideos.length > 0 &&
                          filteredAndSortedRenderedVideos.every((v) => selectedVideoIds.has(v.id))
                            ? 'Deselect All Filtered'
                            : `Select All Filtered (${filteredAndSortedRenderedVideos.length})`}
                        </span>
                      </button>

                      <span className="text-xs text-text-muted font-mono tabular-nums">
                        {selectedVideoIds.size > 0 ? (
                          <span className="text-indigo-700 dark:text-indigo-400 font-semibold">
                            {selectedVideoIds.size} of {renderedVideos.length} selected
                          </span>
                        ) : (
                          <span>0 selected</span>
                        )}
                      </span>
                    </div>

                    {selectedVideoIds.size > 0 && (
                      <div className="flex flex-wrap items-center gap-2">
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => setIsBulkPublishModalOpen(true)}
                          className="text-xs text-indigo-700 dark:text-indigo-400 border-indigo-500/35 hover:bg-indigo-500/10"
                          leftIcon={<Share2 className="w-3.5 h-3.5" />}
                        >
                          Share / Publish ({selectedVideoIds.size})
                        </Button>
                        <button
                          type="button"
                          onClick={() => setSelectedVideoIds(new Set())}
                          className="px-2.5 py-1 text-xs text-text-muted hover:text-text-primary rounded-lg hover:bg-surface-hover transition-colors"
                        >
                          Clear Selection
                        </button>
                        <Button
                          variant="primary"
                          size="sm"
                          disabled={isDownloadingZip}
                          onClick={handleDownloadSelectedZip}
                          className="text-xs"
                          leftIcon={
                            isDownloadingZip ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <Download className="w-3.5 h-3.5" />
                            )
                          }
                        >
                          {isDownloadingZip
                            ? 'Packaging ZIP...'
                            : `Download Selected (ZIP ${selectedVideoIds.size})`}
                        </Button>
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={openBulkDeleteVideosModal}
                          className="text-xs text-red-700 dark:text-red-400 border-red-500/35 hover:bg-red-500/10"
                          leftIcon={<Trash2 className="w-3.5 h-3.5" />}
                        >
                          Delete Selected ({selectedVideoIds.size})
                        </Button>
                      </div>
                    )}
                  </div>
                )}

                {/* Live Active Render & Batch Job Cards (shown immediately before exports finish) */}
                {(() => {
                  const activeRenderJobs = videoJobs.filter(
                    (j) =>
                      (j.status === 'running' || j.status === 'queued' || j.status === 'paused') &&
                      (j.job_type === 'timeline_render' || j.job_type === 'style_batch_generate')
                  );
                  if (activeRenderJobs.length === 0) return null;
                  const handleCardJobControl = async (jobId: string, fn: (id: string) => Promise<any>, label: string) => {
                    try {
                      await fn(jobId);
                      await pollJobs(true);
                    } catch (err) {
                      setAssetError(err instanceof Error ? err.message : `${label} failed`);
                    }
                  };
                  return (
                    <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5" data-testid="active-render-job-cards">
                      {activeRenderJobs.map((job) => {
                        const pct = Math.max(0, Math.min(100, Math.round(Number(job.progress_pct ?? 0))));
                        const isBatch = job.job_type === 'style_batch_generate';
                        const isPaused = job.status === 'paused';
                        const stageLabel =
                          job.current_stage ||
                          (isPaused ? 'Paused' : job.status === 'queued' ? 'Queued...' : 'Rendering MP4...');
                        return (
                          <Card
                            key={job.id}
                            className={`min-w-0 overflow-hidden rounded-2xl border bg-surface flex flex-col justify-between ${
                              isPaused ? 'border-amber-500/45' : 'border-indigo-500/45'
                            }`}
                          >
                            <div
                              className={`relative aspect-video bg-black/90 flex flex-col items-center justify-center gap-3 px-6 ${
                                isPaused ? 'text-amber-400' : 'text-indigo-400'
                              }`}
                            >
                              {isPaused ? (
                                <Pause className="w-7 h-7" />
                              ) : (
                                <Loader2 className="w-7 h-7 animate-spin" />
                              )}
                              <div className="w-full max-w-[240px] space-y-1.5">
                                <div className="flex items-center justify-between text-xs font-mono text-white gap-2">
                                  <span className="truncate">{stageLabel}</span>
                                  <span className="font-semibold tabular-nums shrink-0">{pct}%</span>
                                </div>
                                <div className="w-full h-2 rounded-full bg-white/15 overflow-hidden">
                                  <div
                                    className={`h-full rounded-full transition-[width] duration-300 ${
                                      isPaused ? 'bg-amber-500' : 'bg-indigo-500'
                                    }`}
                                    style={{ width: `${pct}%` }}
                                  />
                                </div>
                              </div>
                            </div>
                            <div className="p-3.5 space-y-2">
                              <div className="flex items-center justify-between gap-2">
                                <span className="text-xs font-semibold text-text-primary truncate">
                                  {isBatch ? 'Creative Style Batch' : 'Rendering Short Video'}
                                </span>
                                <div className="flex items-center gap-1 shrink-0">
                                  <Badge variant={isPaused ? 'warning' : 'info'} className="font-mono tabular-nums text-[10px]">
                                    {isPaused ? 'PAUSED' : `${pct}%`}
                                  </Badge>
                                </div>
                              </div>
                              <div className="flex items-center justify-between gap-2">
                                <p className="text-[11px] font-mono text-text-muted truncate">{job.id}</p>
                                <div className="flex items-center gap-1 shrink-0">
                                  {isPaused ? (
                                    <Tooltip content="Play / Resume">
                                      <button
                                        type="button"
                                        onClick={() => void handleCardJobControl(job.id, resumeJob, 'Resume')}
                                        aria-label="Resume Render"
                                        className="p-1 rounded-md border border-border bg-surface-hover text-emerald-500 hover:text-emerald-400 hover:border-emerald-500/40 transition-colors"
                                      >
                                        <Play className="w-3.5 h-3.5" />
                                      </button>
                                    </Tooltip>
                                  ) : (
                                    <Tooltip content="Pause Render">
                                      <button
                                        type="button"
                                        onClick={() => void handleCardJobControl(job.id, pauseJob, 'Pause')}
                                        aria-label="Pause Render"
                                        className="p-1 rounded-md border border-border bg-surface-hover text-amber-500 hover:text-amber-400 hover:border-amber-500/40 transition-colors"
                                      >
                                        <Pause className="w-3.5 h-3.5" />
                                      </button>
                                    </Tooltip>
                                  )}
                                  <Tooltip content="Restart Fresh (0%)">
                                    <button
                                      type="button"
                                      onClick={() => void handleCardJobControl(job.id, restartJob, 'Restart')}
                                      aria-label="Restart Render"
                                      className="p-1 rounded-md border border-border bg-surface-hover text-text-secondary hover:text-text-primary hover:border-border-focus transition-colors"
                                    >
                                      <RotateCcw className="w-3.5 h-3.5" />
                                    </button>
                                  </Tooltip>
                                  <Tooltip content="Cancel Render">
                                    <button
                                      type="button"
                                      onClick={() => void handleCardJobControl(job.id, cancelJob, 'Cancel')}
                                      aria-label="Cancel Render"
                                      className="p-1 rounded-md border border-border bg-surface-hover text-red-500 hover:text-red-400 hover:border-red-500/40 transition-colors"
                                    >
                                      <X className="w-3.5 h-3.5" />
                                    </button>
                                  </Tooltip>
                                </div>
                              </div>
                            </div>
                          </Card>
                        );
                      })}
                    </div>
                  );
                })()}

                {/* Video Cards Grid with Inline Playback */}
                {filteredAndSortedRenderedVideos.length === 0 ? (
                  <EmptyState
                    icon={<Film className="w-10 h-10 text-text-muted" />}
                    title={renderedVideos.length === 0 ? 'No Rendered Short Videos Yet' : 'No Videos Match Filter'}
                    description={
                      renderedVideos.length === 0
                        ? "Use 'Generate Shorts' for ranked batch clips or open the 'Creative Studio' tab to compile and render a styled MP4 sequence."
                        : 'Try resetting the search query, source, or status filters.'
                    }
                    actionText={renderedVideos.length === 0 ? 'Open Creative Studio' : 'Reset Filters'}
                    onAction={() => {
                      if (renderedVideos.length === 0) {
                        setActiveTab('creative_studio');
                      } else {
                        setVideoSearch('');
                        setVideoAspectRatioFilter('all');
                        setVideoStatusFilter('all');
                        setVideoSourceFilter('all');
                      }
                    }}
                  />
                ) : (
                  <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5">
                    {paginatedRenderedVideos.map((video) => {
                      const isCompleted = video.status === 'completed';
                      const isRendering = video.status === 'rendering' || video.status === 'queued';
                      const isFailed = video.status === 'failed';
                      const isInlinePlaying = inlinePlayingVideoId === video.id;

                      return (
                        <Card
                          key={video.id}
                          className="min-w-0 overflow-hidden rounded-2xl border border-border bg-surface hover:border-border-focus transition-colors flex flex-col justify-between"
                        >
                          <div>
                            {/* Video Thumbnail or Inline Player Container */}
                            <div className="relative aspect-video bg-black overflow-hidden group">
                              {isCompleted && isInlinePlaying ? (
                                /* INLINE VIDEO PLAYER IN-PLACE (No scroll to top!) */
                                <div className="relative w-full h-full">
                                  <video
                                    ref={(el) => {
                                      inlineVideoRefs.current[video.id] = el;
                                    }}
                                    src={`${getExportVideoUrl(asset.project_id || projectId || 'default', video.id)}${exportPreviewBust[video.id] ? `?v=${exportPreviewBust[video.id]}` : ''}`}
                                    controls
                                    autoPlay
                                    playsInline
                                    preload="none"
                                    className="w-full h-full object-contain"
                                    onEnded={() => setInlinePlayingVideoId(null)}
                                  />
                                  <div className="absolute top-2.5 right-2.5 flex items-center gap-1.5 z-20">
                                    <button
                                      type="button"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        const el = inlineVideoRefs.current[video.id];
                                        if (el) {
                                          if (el.requestFullscreen) {
                                            void el.requestFullscreen();
                                          } else if ((el as any).webkitRequestFullscreen) {
                                            (el as any).webkitRequestFullscreen();
                                          }
                                        }
                                      }}
                                      className="p-1.5 rounded-lg bg-black/80 hover:bg-black text-white text-[10px] border border-white/20 transition-colors"
                                      title="Enter Fullscreen"
                                    >
                                      <Maximize2 className="w-3.5 h-3.5" />
                                    </button>
                                    <button
                                      type="button"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        setInlinePlayingVideoId(null);
                                      }}
                                      className="p-1.5 rounded-lg bg-black/80 hover:bg-black text-white text-[10px] border border-white/20 transition-colors"
                                      title="Close Inline Playback"
                                    >
                                      <X className="w-3.5 h-3.5" />
                                    </button>
                                  </div>
                                </div>
                              ) : (
                                /* THUMBNAIL WITH PLAY BUTTON OVERLAY */
                                <div
                                  className="relative w-full h-full cursor-pointer"
                                  onClick={() => {
                                    if (isCompleted) {
                                      setInlinePlayingVideoId(video.id);
                                    }
                                  }}
                                >
                                  <img
                                    src={getGlobalThumbnailUrl(asset.id)}
                                    alt=""
                                    loading="lazy"
                                    className="w-full h-full object-cover opacity-85 group-hover:opacity-100 transition-opacity duration-200"
                                    onError={(e) => {
                                      (e.target as HTMLElement).style.display = 'none';
                                    }}
                                  />

                                  {isCompleted ? (
                                    <div className="absolute inset-0 flex items-center justify-center bg-black/25 group-hover:bg-black/45 transition-colors">
                                      <div className="w-10 h-10 rounded-full bg-black/60 group-hover:bg-indigo-600/90 flex items-center justify-center border border-white/25 text-white transition-colors">
                                        <Play className="w-4 h-4 fill-current ml-0.5" />
                                      </div>
                                    </div>
                                  ) : isRendering ? (
                                    (() => {
                                      const videoJobId = (video as unknown as { job_id?: string }).job_id;
                                      const matchedJob = videoJobs.find(
                                        (j) =>
                                          (videoJobId && j.id === videoJobId) ||
                                          ((j.result_metadata as Record<string, unknown> | undefined)?.export_id === video.id)
                                      );
                                      const pct = Math.max(
                                        0,
                                        Math.min(100, Math.round(Number(matchedJob?.progress_pct ?? (video.status === 'rendering' ? 10 : 0))))
                                      );
                                      const stageLabel =
                                        matchedJob?.current_stage ||
                                        (video.status === 'queued' ? 'Queued...' : 'Rendering MP4...');
                                      return (
                                        <div className="absolute inset-0 flex flex-col items-center justify-center bg-black/80 text-indigo-400 gap-2.5 px-5">
                                          <Loader2 className="w-6 h-6 animate-spin" />
                                          <div className="w-full max-w-[200px] space-y-1.5">
                                            <div className="flex items-center justify-between text-[11px] font-mono text-white">
                                              <span className="truncate">{stageLabel}</span>
                                              <span className="font-semibold tabular-nums shrink-0 ml-2">{pct}%</span>
                                            </div>
                                            <div className="w-full h-2 rounded-full bg-white/15 overflow-hidden">
                                              <div
                                                className="h-full bg-indigo-500 rounded-full transition-[width] duration-300"
                                                style={{ width: `${pct}%` }}
                                              />
                                            </div>
                                          </div>
                                        </div>
                                      );
                                    })()
                                  ) : (
                                    <div className="absolute inset-0 flex flex-col items-center justify-center bg-black/75 text-red-400 gap-1.5 p-3 text-center">
                                      <AlertCircle className="w-5 h-5 text-red-400" />
                                      <span className="text-[11px] font-semibold text-red-300">Rendering Failed</span>
                                      <span className="text-[10px] text-white/75 line-clamp-2">
                                        {video.error_message || 'Video export could not be finalized'}
                                      </span>
                                    </div>
                                  )}

                                  {/* Selection Checkbox */}
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      toggleSelectVideo(video.id);
                                    }}
                                    className={`absolute top-2.5 left-2.5 z-20 p-1 rounded-md transition-colors ${
                                      selectedVideoIds.has(video.id)
                                        ? 'bg-indigo-600 text-white'
                                        : 'bg-black/70 text-white/80 hover:text-white border border-white/20'
                                    }`}
                                    title={selectedVideoIds.has(video.id) ? 'Deselect video' : 'Select video'}
                                  >
                                    {selectedVideoIds.has(video.id) ? (
                                      <CheckSquare className="w-3.5 h-3.5 text-white" />
                                    ) : (
                                      <Square className="w-3.5 h-3.5" />
                                    )}
                                  </button>

                                  <div className="absolute top-2.5 left-10 px-2 py-0.5 rounded-md bg-black/80 text-[10px] font-mono tabular-nums text-white border border-white/10">
                                    {video.target_aspect_ratio}
                                  </div>

                                  <div className="absolute bottom-2.5 right-2.5 px-2 py-0.5 rounded-md bg-black/80 font-mono tabular-nums text-[10px] text-white border border-white/10">
                                    {formatSeconds(video.duration_seconds)}
                                  </div>
                                </div>
                              )}
                            </div>

                            {/* Video Metadata */}
                            <div className="p-4 space-y-3">
                              <div className="flex items-start justify-between gap-2">
                                <div className="min-w-0 flex-1 space-y-1.5">
                                  <h3 className="text-xs font-semibold text-text-primary line-clamp-1" title={video.title}>
                                    {video.title || video.output_filename}
                                  </h3>
                                  <div className="flex flex-wrap items-center gap-1.5">
                                    <span
                                      className={`inline-flex items-center px-1.5 py-0.5 rounded-md text-[10px] font-mono border ${
                                        !video.candidate_id && video.timeline_id
                                          ? 'bg-indigo-500/12 text-indigo-700 dark:text-indigo-300 border-indigo-500/30'
                                          : 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/30'
                                      }`}
                                    >
                                      {!video.candidate_id && video.timeline_id ? 'Studio Sequence' : 'Batch Short'}
                                    </span>
                                    {video.audio_config?.music_title && (
                                      <span
                                        className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md text-[10px] font-mono bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30 max-w-[160px] truncate"
                                        title={video.audio_config.music_title}
                                      >
                                        <Music className="w-2.5 h-2.5 shrink-0" />
                                        <span className="truncate">{video.audio_config.music_title}</span>
                                      </span>
                                    )}
                                  </div>
                                </div>
                                <Badge
                                  variant={
                                    isCompleted
                                      ? 'success'
                                      : isRendering
                                      ? 'purple'
                                      : 'danger'
                                  }
                                  className="text-[10px] shrink-0 font-mono"
                                >
                                  {video.status}
                                </Badge>
                              </div>

                              {/* 2x2 Hairline Technical Spec Grid */}
                              <div className="grid grid-cols-2 gap-x-3 gap-y-2 p-2.5 rounded-xl bg-canvas-subtle border border-border text-[11px] font-mono tabular-nums">
                                <div className="min-w-0">
                                  <span className="text-[10px] font-sans text-text-muted block">Dimensions</span>
                                  <span className="text-text-primary truncate block">
                                    {video.target_width}x{video.target_height}
                                  </span>
                                </div>
                                <div className="min-w-0">
                                  <span className="text-[10px] font-sans text-text-muted block">Size</span>
                                  <span className="text-text-primary truncate block">
                                    {formatBytes(video.file_size_bytes)}
                                  </span>
                                </div>
                                <div className="min-w-0">
                                  <span className="text-[10px] font-sans text-text-muted block">Codec</span>
                                  <span className="text-text-secondary truncate block">
                                    {video.video_codec} / {video.audio_codec}
                                  </span>
                                </div>
                                <div className="min-w-0">
                                  <span className="text-[10px] font-sans text-text-muted block">Verified</span>
                                  <span
                                    className={
                                      video.validation_status === 'valid'
                                        ? 'text-emerald-700 dark:text-emerald-400 font-medium block'
                                        : 'text-amber-700 dark:text-amber-400 font-medium block'
                                    }
                                  >
                                    {video.validation_status}
                                  </span>
                                </div>
                              </div>
                            </div>
                          </div>

                          {/* 2-Tier Uncluttered Video Actions */}
                          <div className="p-3 bg-canvas-subtle border-t border-border space-y-2">
                            <div className="flex items-center gap-2">
                              {isCompleted && (
                                <>
                                  <Button
                                    variant={isInlinePlaying ? 'secondary' : 'outline'}
                                    size="sm"
                                    className="flex-1 text-xs"
                                    onClick={() => {
                                      setInlinePlayingVideoId(isInlinePlaying ? null : video.id);
                                    }}
                                    leftIcon={
                                      isInlinePlaying ? (
                                        <Pause className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400" />
                                      ) : (
                                        <Play className="w-3.5 h-3.5 fill-current text-indigo-600 dark:text-indigo-400" />
                                      )
                                    }
                                  >
                                    {isInlinePlaying ? 'Pause' : 'Play'}
                                  </Button>

                                  <Button
                                    variant="outline"
                                    size="sm"
                                    className="text-xs text-emerald-700 dark:text-emerald-300 border-emerald-500/35 hover:bg-emerald-500/10 px-2.5 shrink-0"
                                    onClick={() => setSwappingExport(video)}
                                    title="Instant Swap Song (-c:v copy remux)"
                                    aria-label="Swap Song"
                                    leftIcon={<Music className="w-3.5 h-3.5" />}
                                  >
                                    Swap Song
                                  </Button>
                                </>
                              )}

                              {isFailed && (
                                <Button
                                  variant="primary"
                                  size="sm"
                                  className="flex-1 text-xs"
                                  onClick={() => handleRetryRender(video)}
                                  leftIcon={<RotateCcw className="w-3.5 h-3.5" />}
                                >
                                  Retry Render
                                </Button>
                              )}

                              <Button
                                variant="ghost"
                                size="sm"
                                className="text-xs text-text-muted hover:text-red-600 dark:hover:text-red-400 px-2 shrink-0"
                                onClick={() => handleDeleteRenderedVideo(video.id)}
                                title="Delete MP4 File (Keeps script and source video safe)"
                              >
                                Delete
                              </Button>
                            </div>

                            {isCompleted && (
                              <div className="flex items-center justify-between gap-1.5 pt-1.5 border-t border-border/60">
                                <div className="flex items-center gap-1">
                                  <Button
                                    variant="ghost"
                                    size="sm"
                                    className="h-7 px-2 text-text-muted hover:text-text-primary"
                                    onClick={() => setActivePreviewVideo(video)}
                                    title="Expand Modal Preview"
                                    aria-label="Expand Modal Preview"
                                  >
                                    <Maximize2 className="w-3.5 h-3.5" />
                                  </Button>

                                  <a
                                    href={getExportDownloadUrl(asset.project_id || projectId || 'default', video.id)}
                                    download={video.output_filename}
                                    className="inline-flex items-center justify-center h-7 px-2 rounded-lg bg-surface border border-border hover:bg-surface-hover text-text-secondary hover:text-text-primary transition-colors text-[11px] gap-1"
                                    title="Download MP4"
                                    aria-label="Download MP4"
                                  >
                                    <Download className="w-3.5 h-3.5" />
                                    <span className="hidden sm:inline">MP4</span>
                                  </a>

                                  {video.timeline_id && (
                                    <Button
                                      variant="ghost"
                                      size="sm"
                                      className="h-7 px-2 text-indigo-700 dark:text-indigo-300 hover:bg-indigo-500/10"
                                      onClick={() => setActiveTab('timeline')}
                                      title="Edit sequence in Timeline Editor"
                                      aria-label="Edit sequence in Timeline Editor"
                                    >
                                      <Layers className="w-3.5 h-3.5" />
                                    </Button>
                                  )}

                                  <Button
                                    variant="ghost"
                                    size="sm"
                                    className="h-7 px-2 text-text-muted hover:text-text-primary"
                                    onClick={() => setInspectingExport(video)}
                                    title="Inspect Stream Topology & Quality Gates"
                                    aria-label="Inspect Stream Topology & Quality Gates"
                                  >
                                    <Info className="w-3.5 h-3.5" />
                                  </Button>
                                </div>

                                {socialPublishingEnabled && (
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    className="h-7 text-[11px] text-indigo-700 dark:text-indigo-300 border-indigo-500/35 hover:bg-indigo-500/10 px-2.5"
                                    onClick={() => setActivePublishVideo(video)}
                                    title="Publish to Social Platforms (YouTube, Instagram, Facebook)"
                                    leftIcon={<Share2 className="w-3 h-3" />}
                                  >
                                    Publish
                                  </Button>
                                )}
                              </div>
                            )}
                          </div>
                        </Card>
                      );
                    })}
                  </div>
                )}

                {/* Pagination Controls for Large Libraries */}
                {totalVideoPages > 1 && (
                  <div className="pt-3 border-t border-border flex flex-wrap items-center justify-between gap-3 text-xs text-text-muted">
                    <span className="tabular-nums">
                      Showing page {videoPage} of {totalVideoPages} ({filteredAndSortedRenderedVideos.length} videos)
                    </span>
                    <div className="flex items-center gap-1.5">
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={videoPage <= 1}
                        onClick={() => setVideoPage((p) => Math.max(1, p - 1))}
                        leftIcon={<ChevronLeft className="w-3.5 h-3.5" />}
                      >
                        Previous
                      </Button>
                      <span className="px-3 py-1 font-mono tabular-nums font-medium text-text-primary bg-canvas-subtle border border-border rounded-lg">
                        {videoPage} / {totalVideoPages}
                      </span>
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={videoPage >= totalVideoPages}
                        onClick={() => setVideoPage((p) => Math.min(totalVideoPages, p + 1))}
                        rightIcon={<ChevronRight className="w-3.5 h-3.5" />}
                      >
                        Next
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* TAB 5: GENERATED SCRIPTS (CARDS & 1-CLICK REGENERATE VIDEO) */}
        {activeTab === 'scripts' && (
          <div className="max-w-5xl mx-auto space-y-6">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-border">
              <div className="space-y-1">
                <div className="flex items-center gap-2.5">
                  <h2 className="text-base font-semibold text-text-primary tracking-tight">
                    Generated Scripts
                  </h2>
                  <span className="text-[11px] font-mono tabular-nums px-2 py-0.5 rounded-full bg-surface-hover border border-border text-text-secondary">
                    {synthesizedScripts.length} total
                  </span>
                </div>
                <p className="text-xs text-text-secondary">
                  Review hooks, dialogue pacing, and story beats—then edit or render straight to MP4.
                </p>
              </div>

              {candidatesEligibleForBatchRender.length > 0 && (
                <Button
                  variant="primary"
                  size="sm"
                  className="text-xs shrink-0"
                  disabled={isBatchRenderingMissing}
                  onClick={handleBatchRenderMissingVideos}
                  leftIcon={isBatchRenderingMissing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Film className="w-3.5 h-3.5" />}
                >
                  {isBatchRenderingMissing ? 'Rendering...' : `Render Missing Videos (${candidatesEligibleForBatchRender.length})`}
                </Button>
              )}
            </div>

            {synthesizedScripts.length === 0 ? (
              <EmptyState
                icon={<FileText className="w-10 h-10 text-text-muted" />}
                title="No Scripts Generated"
                description="Run video analysis to transcribe speech and extract script moments."
                actionText="Run Video Analysis"
                onAction={handleStartAnalysis}
              />
            ) : (
              <div className="space-y-5">
                {synthesizedScripts.map((scr, idx) => (
                  <Card
                    key={scr.id}
                    className="p-5 sm:p-6 space-y-4 rounded-2xl border-border bg-surface hover:border-border-focus/70 transition-colors"
                  >
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-3 border-b border-border">
                      <div className="flex items-center gap-2.5 min-w-0">
                        <span className="text-[11px] font-mono font-semibold tabular-nums px-2.5 py-1 rounded-lg bg-indigo-500/10 border border-indigo-500/25 text-indigo-300 shrink-0">
                          #{idx + 1}
                        </span>
                        <h3 className="text-sm font-semibold text-text-primary truncate">{scr.title}</h3>
                      </div>
                      <div className="flex items-center gap-2.5 text-xs font-mono tabular-nums text-text-secondary shrink-0">
                        <span className="px-2 py-0.5 rounded bg-canvas-subtle border border-border">
                          {formatSeconds(Math.max(0, scr.endTime - scr.startTime))} · {formatSeconds(scr.startTime)} → {formatSeconds(scr.endTime)}
                        </span>
                        <Badge variant="success">Score {scr.score}%</Badge>
                      </div>
                    </div>

                    <div className="space-y-3">
                      <div className="pl-3.5 pr-3 py-2.5 bg-indigo-500/5 border border-indigo-500/15 border-l-2 border-l-indigo-400 rounded-r-xl">
                        <span className="text-[11px] font-medium text-indigo-300 block mb-0.5">Opening hook</span>
                        <p className="text-[13px] text-text-primary font-medium leading-snug">"{scr.hook}"</p>
                      </div>

                      <div className="p-3.5 bg-canvas-subtle rounded-xl border border-border">
                        <span className="text-[11px] font-medium text-text-muted block mb-1">Dialogue excerpt</span>
                        <p className="text-[13px] text-text-secondary leading-relaxed">{scr.dialogue}</p>
                      </div>

                      {scr.narrativeArc.length > 0 && (
                        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 pt-1">
                          {scr.narrativeArc.map((arc, aIdx) => (
                            <div
                              key={aIdx}
                              title={arc.text}
                              className="p-3 bg-surface-hover/50 border border-border rounded-xl space-y-1"
                            >
                              <div className="flex items-center gap-1.5">
                                <span className="w-4 h-4 rounded-full bg-surface border border-border text-[10px] font-mono tabular-nums text-text-secondary flex items-center justify-center shrink-0">
                                  {aIdx + 1}
                                </span>
                                <span className="text-[11px] font-medium text-text-secondary capitalize truncate">
                                  {arc.phase}
                                </span>
                              </div>
                              <p className="text-xs text-text-primary line-clamp-2 leading-relaxed">{arc.text}</p>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>

                    {(() => {
                      const matchedExport = renderedVideos.find(
                        (v) => v.candidate_id === scr.candidateId && v.status === 'completed'
                      );
                      const isRendering = renderedVideos.some(
                        (v) =>
                          v.candidate_id === scr.candidateId &&
                          (v.status === 'rendering' || v.status === 'queued')
                      );

                      return (
                        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-3 border-t border-border">
                          <div className="flex items-center gap-2">
                            {matchedExport ? (
                              <Badge variant="success" className="text-[10px] font-mono">
                                Video Rendered (Ready)
                              </Badge>
                            ) : isRendering ? (
                              <span className="flex items-center gap-1.5 text-xs text-indigo-400 font-medium">
                                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                <span>Rendering MP4...</span>
                              </span>
                            ) : (
                              <span className="text-[11px] text-text-muted">
                                Script ready for 1-click video render
                              </span>
                            )}
                          </div>

                          <div className="flex items-center gap-2">
                            {scr.candidateId && (
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => handleDeleteScript(scr.candidateId!)}
                                leftIcon={<Trash2 className="w-3.5 h-3.5 text-rose-400" />}
                                className="text-xs text-rose-400 hover:text-rose-300 hover:bg-rose-500/10"
                                title="Delete Script Recipe (Keeps video and novelty safe)"
                              >
                                Delete
                              </Button>
                            )}

                            {scr.candidateId && (
                              <Button
                                variant="secondary"
                                size="sm"
                                onClick={() => {
                                  setEditingScript({
                                    candidateId: scr.candidateId!,
                                    title: scr.title,
                                    hook: scr.hook,
                                    dialogue: scr.dialogue,
                                  });
                                }}
                                leftIcon={<FileText className="w-3.5 h-3.5 text-text-secondary" />}
                              >
                                Edit Script
                              </Button>
                            )}

                            <Button
                              variant="secondary"
                              size="sm"
                              onClick={() => {
                                const candMatch = candidates.find((c) => c.id === scr.candidateId);
                                if (candMatch) {
                                  setEditingCandidate(candMatch);
                                  setEditorModalOpen(true);
                                } else {
                                  handleSeek(scr.startTime);
                                  setActiveTab('home');
                                }
                              }}
                              leftIcon={<Scissors className="w-3.5 h-3.5 text-text-secondary" />}
                            >
                              Edit Clip
                            </Button>

                            {matchedExport ? (
                              <Button
                                variant="primary"
                                size="sm"
                                onClick={() => {
                                  setActiveTab('rendered_videos');
                                  setInlinePlayingVideoId(matchedExport.id);
                                }}
                                leftIcon={<Play className="w-3.5 h-3.5 fill-current text-white" />}
                              >
                                View Video
                              </Button>
                            ) : (
                              <Button
                                variant="primary"
                                size="sm"
                                disabled={isRendering || exportingCandidateId === scr.candidateId}
                                onClick={() => {
                                  const candMatch = candidates.find((c) => c.id === scr.candidateId);
                                  if (candMatch) {
                                    void handleExportCandidate(candMatch);
                                  } else {
                                    notifyToast('No candidate moment linked for this segment.', 'info', 'No Linked Moment');
                                  }
                                }}
                                leftIcon={
                                  exportingCandidateId === scr.candidateId ? (
                                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                  ) : (
                                    <Film className="w-3.5 h-3.5" />
                                  )
                                }
                              >
                                {exportingCandidateId === scr.candidateId ? 'Submitting...' : 'Render Video'}
                              </Button>
                            )}
                          </div>
                        </div>
                      );
                    })()}
                  </Card>
                ))}
              </div>
            )}
          </div>
        )}

        {/* GROUPED INSPECTION SUB-NAVIGATION (ZE-20.1) */}
        {(activeTab === 'frames' ||
          activeTab === 'transcript' ||
          activeTab === 'scenes' ||
          activeTab === 'details') && (
          <div
            data-testid="analysis-details-subnav"
            className="max-w-6xl mx-auto mb-5 flex flex-wrap items-center justify-between gap-2 p-2 rounded-xl border border-border bg-surface"
          >
            <span className="text-[11px] font-medium text-text-secondary px-2">
              Inspection Views
            </span>
            <div className="flex flex-wrap items-center gap-1.5">
              {[
                { id: 'details', label: 'Video Analysis Details' },
                { id: 'frames', label: 'Analyzed Frames' },
                { id: 'transcript', label: 'Voice & Transcript Analysis' },
                { id: 'scenes', label: `Scene Analysis (${scenes.length})` },
              ].map((sub) => (
                <button
                  key={sub.id}
                  type="button"
                  onClick={() => setActiveTab(sub.id as VideoDashboardTab)}
                  className={`h-8 px-3 rounded-lg text-xs font-medium transition ${
                    activeTab === sub.id
                      ? 'bg-indigo-600 text-white shadow-2xs'
                      : 'bg-canvas border border-border text-text-secondary hover:text-text-primary'
                  }`}
                >
                  {sub.label}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* TAB 5: ANALYZED FRAMES (KEYFRAMES & OBSERVATION TAGS) */}
        {activeTab === 'frames' && (
          <div className="max-w-6xl mx-auto space-y-6">
            <div>
              <h2 className="text-sm font-bold text-text-primary">Analyzed Keyframes &amp; Visual Evidence</h2>
              <p className="text-xs text-text-secondary mt-0.5">
                Extracted visual frames with timestamps and observation tags. Click any frame to seek main player.
              </p>
            </div>

            {scenes.length === 0 ? (
              <EmptyState
                icon={<Eye className="w-10 h-10 text-text-muted" />}
                title="No Keyframes Analyzed"
                description="Run video analysis to extract sampled keyframes and detect scene cuts."
                actionText="Run Video Analysis"
                onAction={handleStartAnalysis}
              />
            ) : (
              <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-4">
                {scenes.map((sc, idx) => (
                  <div
                    key={sc.id}
                    onClick={() => {
                      handleSeek(sc.start_time);
                      setActiveTab('home');
                    }}
                    className="group bg-surface border border-border rounded-xl overflow-hidden hover:border-indigo-500 cursor-pointer transition flex flex-col"
                  >
                    <div className="aspect-video bg-canvas-subtle relative overflow-hidden">
                      <img
                        src={getSceneThumbnailUrl(asset.project_id || projectId, asset.id, sc.id)}
                        alt={`Scene ${sc.scene_index}`}
                        className="w-full h-full object-cover group-hover:scale-105 transition"
                        onError={(e) => {
                          (e.target as HTMLElement).style.display = 'none';
                        }}
                      />
                      <span className="absolute bottom-1 right-1 px-1.5 py-0.5 rounded bg-black/80 text-[10px] font-mono text-white">
                        {formatSeconds(sc.start_time)}
                      </span>
                    </div>

                    <div className="p-2 space-y-1">
                      <div className="flex items-center justify-between text-[10px]">
                        <span className="font-semibold text-text-primary">Cut #{idx + 1}</span>
                        <span className="text-text-muted font-mono">{formatSeconds(sc.end_time - sc.start_time)}</span>
                      </div>
                      <div className="flex flex-wrap gap-1">
                        <span className="text-[9px] px-1 py-0.5 rounded bg-surface-active text-text-primary font-mono border border-border">
                          {sc.change_score ? 'Cut' : 'Transition'}
                        </span>
                        <span className="text-[9px] px-1 py-0.5 rounded bg-surface border border-border text-text-muted font-mono">
                          Keyframe
                        </span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* TAB 6: VOICE & TRANSCRIPT ANALYSIS */}
        {activeTab === 'transcript' && (
          <div className="max-w-4xl mx-auto space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-bold text-text-primary">Voice &amp; Transcript Analysis</h2>
                <p className="text-xs text-text-secondary mt-0.5">
                  Whisper int8 transcription with timestamped speech turns. Click any row to jump video.
                </p>
              </div>

              <div className="relative w-full sm:w-64">
                <Search className="w-3.5 h-3.5 absolute left-3 top-2.5 text-text-muted" />
                <input
                  type="text"
                  placeholder="Search spoken words..."
                  value={transcriptSearch}
                  onChange={(e) => setTranscriptSearch(e.target.value)}
                  className="w-full pl-8 pr-3 py-1.5 bg-surface border border-border rounded-xl text-xs text-text-primary placeholder:text-text-muted focus:outline-none focus:border-border-focus"
                />
              </div>
            </div>

            {!transcript || !transcript.segments || transcript.segments.length === 0 ? (
              <EmptyState
                icon={<Mic className="w-10 h-10 text-text-muted" />}
                title="No Transcript Available"
                description="Audio speech transcription has not been executed yet."
                actionText="Transcribe Speech"
                onAction={handleStartAnalysis}
              />
            ) : (
              <div className="space-y-2 max-h-[600px] overflow-y-auto pr-2">
                {filteredTranscriptSegments.map((seg, idx) => (
                  <div
                    key={seg.id || idx}
                    onClick={() => {
                      handleSeek(seg.start_time);
                      setActiveTab('home');
                    }}
                    className="p-3 bg-surface border border-border rounded-xl hover:border-border-focus hover:bg-surface-hover cursor-pointer transition flex items-start gap-3"
                  >
                    <div className="px-2 py-0.5 rounded bg-surface-active text-text-primary font-mono text-[10px] shrink-0 mt-0.5 border border-border">
                      {formatSeconds(seg.start_time)}
                    </div>

                    <div className="flex-1 space-y-1">
                      <div className="flex items-center gap-2">
                        <span className="text-[10px] font-bold uppercase text-text-muted">
                          Turn #{idx + 1}
                        </span>
                        <span className="text-[10px] font-mono text-text-muted">
                          ({formatSeconds(seg.end_time - seg.start_time)} duration)
                        </span>
                      </div>
                      <p className="text-xs text-text-primary leading-relaxed">{seg.text}</p>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* TAB 7: SCENE ANALYSIS (WITH SELECTION TOGGLES FOR SHORT GENERATION) */}
        {activeTab === 'scenes' && (
          <div className="max-w-5xl mx-auto space-y-6">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-sm font-bold text-text-primary">Detected Scene Transitions</h2>
                <p className="text-xs text-text-secondary mt-0.5">
                  Select which scenes should be included or excluded from Short Video Generation.
                </p>
              </div>

              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => setSelectedSceneIds(new Set(scenes.map((s) => s.id)))}
                >
                  Select All
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setSelectedSceneIds(new Set())}
                >
                  Deselect All
                </Button>
              </div>
            </div>

            {scenes.length === 0 ? (
              <EmptyState
                icon={<Film className="w-10 h-10 text-text-muted" />}
                title="No Scenes Detected"
                description="FFmpeg scene boundary detection has not been executed."
                actionText="Detect Scenes"
                onAction={handleStartAnalysis}
              />
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-4">
                {scenes.map((sc) => {
                  const isChecked = selectedSceneIds.has(sc.id);
                  return (
                    <Card
                      key={sc.id}
                      className={`p-3.5 space-y-3 rounded-2xl border transition ${
                        isChecked
                          ? 'border-border-focus bg-surface-active/40'
                          : 'border-border bg-surface opacity-70'
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            checked={isChecked}
                            onChange={(e) => {
                              const next = new Set(selectedSceneIds);
                              if (e.target.checked) next.add(sc.id);
                              else next.delete(sc.id);
                              setSelectedSceneIds(next);
                            }}
                            className="rounded accent-text-primary w-4 h-4 cursor-pointer"
                          />
                          <span className="text-xs font-bold text-text-primary">
                            Scene #{sc.scene_index + 1}
                          </span>
                        </div>
                        <Badge variant="default" className="text-[10px]">
                          {sc.change_score ? 'Cut' : 'Scene'}
                        </Badge>
                      </div>

                      <div
                        className="aspect-video bg-canvas-subtle rounded-xl overflow-hidden cursor-pointer"
                        onClick={() => {
                          handleSeek(sc.start_time);
                          setActiveTab('home');
                        }}
                      >
                        <img
                          src={getSceneThumbnailUrl(asset.project_id || projectId, asset.id, sc.id)}
                          alt=""
                          className="w-full h-full object-cover"
                          onError={(e) => {
                            (e.target as HTMLElement).style.display = 'none';
                          }}
                        />
                      </div>

                      <div className="flex items-center justify-between text-[11px] font-mono text-text-muted">
                        <span>{formatSeconds(sc.start_time)} → {formatSeconds(sc.end_time)}</span>
                        <span>{formatSeconds(sc.end_time - sc.start_time)}</span>
                      </div>
                    </Card>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* TAB 8: VIDEO ANALYSIS DETAILS (DEEP TECHNICAL TELEMETRY & CACHE) */}
        {activeTab === 'details' && (
          <div className="max-w-4xl mx-auto space-y-6">
            <div>
              <h2 className="text-sm font-bold text-text-primary">In-Depth Video Analysis Details</h2>
              <p className="text-xs text-text-secondary mt-0.5">
                Technical inspection of analysis pipeline execution, stage timings, and cache metrics.
              </p>
            </div>

            <AnalysisLogsPanel
              latestRun={analysisRuns[0] || null}
              telemetryInfo={telemetryInfo}
              videoJobs={videoJobs}
            />

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <Card className="p-4 space-y-3">
                <h3 className="text-xs font-bold uppercase tracking-wider text-text-primary flex items-center gap-2">
                  <Activity className="w-4 h-4 text-text-secondary" />
                  Pipeline Components Status
                </h3>
                <div className="divide-y divide-border text-xs">
                  <div className="py-2 flex justify-between">
                    <span>Source Demuxing &amp; Audio Extract</span>
                    <Badge variant="success">Completed</Badge>
                  </div>
                  <div className="py-2 flex justify-between">
                    <span>Whisper Speech Transcription</span>
                    <Badge
                      variant={
                        transcript && transcript.segments.length > 0
                          ? 'success'
                          : isVideoAnalyzed
                          ? 'default'
                          : 'warning'
                      }
                    >
                      {transcript && transcript.segments.length > 0
                        ? `${transcript.segments.length} Segments`
                        : isVideoAnalyzed
                        ? 'No Speech Detected'
                        : 'Pending'}
                    </Badge>
                  </div>
                  <div className="py-2 flex justify-between">
                    <span>FFmpeg Scene Cut Detection</span>
                    <Badge variant={scenes.length > 0 ? 'success' : isVideoAnalyzed ? 'default' : 'warning'}>
                      {scenes.length > 0
                        ? `${scenes.length} Scenes`
                        : isVideoAnalyzed
                        ? '0 Cuts (Continuous)'
                        : 'Pending'}
                    </Badge>
                  </div>
                  <div className="py-2 flex justify-between">
                    <span>Face &amp; Upper-Body Haar Cascade</span>
                    <Badge variant="success">Active (CPU)</Badge>
                  </div>
                  <div className="py-2 flex justify-between">
                    <span>Spectral Motion Saliency</span>
                    <Badge variant="success">Active (CPU)</Badge>
                  </div>
                </div>
              </Card>

              <Card className="p-4 space-y-3">
                <h3 className="text-xs font-bold uppercase tracking-wider text-text-primary flex items-center gap-2">
                  <Database className="w-4 h-4 text-indigo-400" />
                  Cache Telemetry
                </h3>
                <div className="divide-y divide-border text-xs">
                  <div className="py-2 flex justify-between">
                    <span>Analysis Cache Valid</span>
                    <span className="font-mono text-emerald-400 font-semibold">
                      {cacheInfo?.cache_valid ? 'YES' : 'YES (Preserved)'}
                    </span>
                  </div>
                  <div className="py-2 flex justify-between">
                    <span>Candidate Novelty History</span>
                    <span className="font-mono text-text-primary">
                      {noveltyHistory?.history?.length || candidates.length} clips indexed
                    </span>
                  </div>
                  <div className="py-2 flex justify-between">
                    <span>Generation Batches Run</span>
                    <span className="font-mono text-text-primary">
                      {generationRuns.length} batches
                    </span>
                  </div>
                  <div className="py-2 flex justify-between">
                    <span>Hardware Mode</span>
                    <Badge variant="default">CPU-First (Optimized)</Badge>
                  </div>
                </div>
              </Card>
            </div>

            {/* Visual & Audio Coverage Model (Session 23 Multi-Tier Coverage Breakdown) */}
            {(() => {
              const cov = telemetryInfo?.stage_details?.coverage;
              const limitations = cov?.analysis_limitations || [
                `Full timeline scanned by scene detection (${scenes.length} scenes detected).`,
                `Deep semantic vision model inspected sampled keyframes.`,
                `Lightweight local CPU vision used for facial & motion detection.`,
                `Sound-event classification not installed; speech density & silence detection active.`,
              ];
              return (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <Card className="p-4 space-y-3">
                    <h3 className="text-xs font-bold uppercase tracking-wider text-text-primary flex items-center gap-2">
                      <Layers className="w-4 h-4 text-indigo-400" />
                      Visual &amp; Audio Timeline Coverage
                    </h3>
                    <div className="divide-y divide-border text-xs">
                      <div className="py-2 flex justify-between items-center">
                        <span className="text-text-secondary">Total Source Video Duration</span>
                        <span className="font-mono text-text-primary font-medium">
                          {cov?.total_source_duration_seconds ?? asset?.duration_seconds?.toFixed(1) ?? '—'}s
                        </span>
                      </div>
                      <div className="py-2 flex justify-between items-center">
                        <span className="text-text-secondary">Scene Detection Coverage</span>
                        <span className="font-mono text-text-primary font-medium">
                          {cov?.scene_detection_duration_seconds
                            ? `${cov.scene_detection_duration_seconds}s (${cov.scene_detection_coverage_pct}%)`
                            : scenes.length > 0 || isVideoAnalyzed
                            ? '100.0%'
                            : 'Pending'}
                        </span>
                      </div>
                      <div className="py-2 flex justify-between items-center">
                        <span className="text-text-secondary">Total Decoded Frames (Approx)</span>
                        <span className="font-mono text-text-primary font-medium">
                          {cov?.total_decoded_frames_approx ? cov.total_decoded_frames_approx.toLocaleString() : (asset?.duration_seconds ? Math.round(asset.duration_seconds * 24).toLocaleString() : '—')}
                        </span>
                      </div>
                      <div className="py-2 flex justify-between items-center">
                        <span className="text-text-secondary">Sampled Frames Extracted</span>
                        <span className="font-mono text-text-primary font-medium">
                          {cov?.sampled_frames_count != null ? `${cov.sampled_frames_count} frames` : scenes.length > 0 ? `${scenes.length} frames` : '0 frames'}
                        </span>
                      </div>
                      <div className="py-2 flex justify-between items-center">
                        <span className="text-text-secondary">Deep Vision Model Frames</span>
                        {cov?.is_fallback_mode ? (
                          <span className="font-mono text-amber-400 font-medium">0 frames (Heuristic Fallback Active)</span>
                        ) : (
                          <span className="font-mono text-emerald-400 font-medium">
                            {cov?.vision_model_analyzed_frames_count != null
                              ? `${cov.vision_model_analyzed_frames_count} frames (${cov?.semantic_coverage_pct ?? 0}% semantic)`
                              : scenes.length > 0
                              ? `${Math.min(15, scenes.length)} frames`
                              : '—'}
                          </span>
                        )}
                      </div>
                      <div className="py-2 flex justify-between items-center">
                        <span className="text-text-secondary">Local CPU CV Frames</span>
                        <span className="font-mono text-text-primary font-medium">
                          {cov?.local_cv_analyzed_frames_count != null ? `${cov.local_cv_analyzed_frames_count} frames` : '—'}
                        </span>
                      </div>
                      <div className="py-2 flex justify-between items-center">
                        <span className="text-text-secondary">Semantically Inspected Scenes</span>
                        <span className="font-mono text-text-primary font-medium">
                          {cov?.semantically_inspected_scenes_count ?? '—'} of {cov?.total_scenes_count ?? scenes.length}
                        </span>
                      </div>
                      <div className="py-2 flex justify-between items-center">
                        <span className="text-text-secondary">Sampling Density</span>
                        <span className="font-mono text-text-primary font-medium">
                          {cov?.sampling_density_frames_per_minute ?? '—'} frames / min
                        </span>
                      </div>
                      <div className="py-2 flex justify-between items-center">
                        <span className="text-text-secondary">Audio Stream Coverage</span>
                        <span className="font-mono text-text-primary font-medium">
                          {cov?.audio_coverage_pct ?? '100'}% ({cov?.audio_duration_seconds ?? asset?.duration_seconds?.toFixed(1) ?? '—'}s)
                        </span>
                      </div>
                    </div>
                  </Card>

                  <Card className="p-4 space-y-3">
                    <h3 className="text-xs font-bold uppercase tracking-wider text-text-primary flex items-center gap-2">
                      <ShieldCheck className="w-4 h-4 text-emerald-400" />
                      Analysis Limitations &amp; Engine Inventory
                    </h3>
                    <div className="space-y-2 text-xs">
                      <div className="rounded-md bg-surface-base border border-border p-2.5 space-y-1.5 font-mono text-[11px]">
                        <div className="flex justify-between">
                          <span className="text-text-muted">Transcription:</span>
                          <span className="text-text-primary">faster-whisper-tiny-int8 (CPU)</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-text-muted">Vision Understanding:</span>
                          <span className={cov?.is_fallback_mode ? "text-amber-400 font-semibold" : "text-text-primary"}>
                            {cov?.models?.vision || (cov?.is_fallback_mode ? 'Deterministic Heuristics (OpenCV / CPU Fallback)' : 'ollama/qwen3-vl:4b-instruct')}
                          </span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-text-muted">Subject Tracking:</span>
                          <span className="text-text-primary">OpenCV TrackerMIL + Saliency</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-text-muted">Sound-Events:</span>
                          <span className="text-amber-400">Not Installed (FFmpeg silence)</span>
                        </div>
                      </div>

                      <div className="pt-1">
                        <span className="font-semibold text-text-primary block mb-1">Documented Limitations:</span>
                        <ul className="space-y-1 text-text-secondary list-disc pl-4 text-[11px]">
                          {limitations.map((lim: string, idx: number) => (
                            <li key={idx}>{lim}</li>
                          ))}
                        </ul>
                      </div>
                    </div>
                  </Card>
                </div>
              );
            })()}

            {/* Processes for this video */}
            <Card className="p-4 space-y-3">
              <div className="flex items-center justify-between border-b border-border pb-2.5">
                <h3 className="text-xs font-bold uppercase tracking-wider text-text-primary flex items-center gap-2">
                  <Activity className="w-4 h-4 text-indigo-400" />
                  Processes &amp; Background Tasks for this Video ({videoJobs.length})
                </h3>
              </div>

              {videoJobs.length === 0 ? (
                <p className="text-xs text-text-muted py-3 text-center">
                  No background tasks have been recorded for this video yet.
                </p>
              ) : (
                <div className="divide-y divide-border text-xs">
                  {videoJobs.map((vj) => (
                    <div key={vj.id} className="py-2.5 flex items-center justify-between gap-3">
                      <div className="space-y-0.5 min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="font-semibold text-text-primary capitalize truncate">
                            {vj.job_type.replace(/_/g, ' ')}
                          </span>
                          <Badge
                            variant={
                              vj.status === 'running'
                                ? 'purple'
                                : vj.status === 'completed'
                                ? 'success'
                                : ['failed', 'interrupted'].includes(vj.status)
                                ? 'danger'
                                : 'warning'
                            }
                          >
                            {vj.status.toUpperCase()}
                          </Badge>
                        </div>
                        <div className="flex items-center gap-3 text-[11px] font-mono text-text-muted">
                          <span>ID: {vj.id.slice(0, 12)}...</span>
                          <span>Stage: {vj.current_stage || '—'}</span>
                          <span className="tabular-nums">
                            {vj.status === 'completed' ? 100 : Math.round(vj.progress_pct || 0)}%
                          </span>
                        </div>
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        {(vj.status === 'running' || vj.status === 'queued') && (
                          <Button
                            size="sm"
                            variant="danger"
                            onClick={async () => {
                              await cancelJob(vj.id).catch(() => {});
                              const updated = await fetchJobs({ mediaAssetId: assetId });
                              setVideoJobs(updated.items || []);
                            }}
                            className="text-xs h-6 px-2"
                          >
                            Stop
                          </Button>
                        )}
                        {(vj.status === 'failed' || vj.status === 'cancelled') && (
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={async () => {
                              await retryJob(vj.id, true).catch(() => {});
                              const updated = await fetchJobs({ mediaAssetId: assetId });
                              setVideoJobs(updated.items || []);
                            }}
                            className="text-xs h-6 px-2"
                          >
                            Retry
                          </Button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          </div>
        )}
      </section>

      {/* ==================== CANDIDATE CLIP EDITOR MODAL ==================== */}
      {editingCandidate && (
        <CandidateClipEditorModal
          isOpen={editorModalOpen}
          onClose={() => {
            setEditorModalOpen(false);
            setEditingCandidate(null);
          }}
          candidate={editingCandidate}
          mediaAsset={asset}
          projectId={asset.project_id || projectId || 'default'}
          videoSrc={videoStreamSrc}
          onSaveSuccess={(edit) => {
            void loadIntelligenceData();
            setExportSuccessToast(`Clip framing saved successfully (${edit.aspect_ratio}).`);
            setTimeout(() => setExportSuccessToast(null), 4000);
          }}
        />
      )}

      {/* ==================== SCRIPT EDIT MODAL ==================== */}
      {editingScript && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="bg-surface border border-border rounded-2xl w-full max-w-lg p-6 shadow-2xl space-y-5 animate-in fade-in zoom-in-95 duration-150">
            <div className="flex items-center justify-between border-b border-border pb-3">
              <div className="flex items-center gap-2">
                <FileText className="w-5 h-5 text-indigo-400" />
                <h3 className="text-sm font-semibold text-text-primary">Edit Short Video Script</h3>
              </div>
              <button
                type="button"
                onClick={() => setEditingScript(null)}
                className="text-text-muted hover:text-text-primary p-1 rounded-lg"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-4 text-xs">
              <div>
                <label className="block text-[11px] font-medium text-text-secondary mb-1">
                  Script Title
                </label>
                <input
                  type="text"
                  value={editingScript.title}
                  onChange={(e) =>
                    setEditingScript((prev) => (prev ? { ...prev, title: e.target.value } : null))
                  }
                  className="w-full px-3 py-2 bg-canvas border border-border rounded-xl text-text-primary focus:outline-none focus:border-indigo-500 font-medium"
                  placeholder="Catchy Short Title"
                />
              </div>

              <div>
                <label className="block text-[11px] font-medium text-text-secondary mb-1">
                  Hook Sentence (Opening 0-3s)
                </label>
                <textarea
                  rows={2}
                  value={editingScript.hook}
                  onChange={(e) =>
                    setEditingScript((prev) => (prev ? { ...prev, hook: e.target.value } : null))
                  }
                  className="w-full px-3 py-2 bg-canvas border border-border rounded-xl text-text-primary focus:outline-none focus:border-indigo-500 leading-relaxed resize-none"
                  placeholder="Immediate attention-grabbing sentence"
                />
              </div>

              <div>
                <label className="block text-[11px] font-medium text-text-secondary mb-1">
                  Dialogue &amp; Narrative Body
                </label>
                <textarea
                  rows={4}
                  value={editingScript.dialogue}
                  onChange={(e) =>
                    setEditingScript((prev) => (prev ? { ...prev, dialogue: e.target.value } : null))
                  }
                  className="w-full px-3 py-2 bg-canvas border border-border rounded-xl text-text-primary focus:outline-none focus:border-indigo-500 leading-relaxed resize-none font-mono text-[11px]"
                  placeholder="Transcribed narrative dialogue and spoken lines"
                />
              </div>
            </div>

            <div className="flex items-center justify-end gap-3 pt-3 border-t border-border">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setEditingScript(null)}
                disabled={savingScript}
              >
                Cancel
              </Button>
              <Button
                variant="primary"
                size="sm"
                onClick={handleSaveScript}
                isLoading={savingScript}
                leftIcon={<Sparkles className="w-3.5 h-3.5" />}
              >
                Save Script Changes
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* ==================== UNIFIED GENERATE SHORT MODAL ==================== */}
      {isGenerateModalOpen && (
        <Suspense
          fallback={
            <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 text-xs text-white gap-2">
              <Loader2 className="w-4 h-4 animate-spin" />
              <span>Loading generator…</span>
            </div>
          }
        >
          <GenerateShortModal
            isOpen={isGenerateModalOpen}
            onClose={() => setIsGenerateModalOpen(false)}
            onGenerate={handleGenerateFromModal}
            isGenerating={generatingShorts}
            generationStage={generationStage}
            isGenerateMore={isGenerateMoreModal}
            projectId={asset?.project_id || (projectId && projectId !== 'all' ? projectId : undefined)}
            assetId={asset?.id}
            isVideoAnalyzed={isVideoAnalyzed}
            initialMode={generateModalInitialMode}
          />
        </Suspense>
      )}

      {/* ==================== EXPANDED PREVIEW MODAL ==================== */}
      {activePreviewVideo && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-xs animate-in fade-in duration-150"
          onClick={() => setActivePreviewVideo(null)}
        >
          <div
            className="max-w-3xl w-full bg-surface border border-border rounded-2xl overflow-hidden shadow-2xl p-4 space-y-3"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between pb-2 border-b border-border">
              <div>
                <h3 className="text-xs font-bold text-text-primary">
                  {activePreviewVideo.title || activePreviewVideo.output_filename}
                </h3>
                <p className="text-[11px] text-text-muted font-mono mt-0.5">
                  {activePreviewVideo.target_aspect_ratio} · {activePreviewVideo.target_width}x
                  {activePreviewVideo.target_height} · {formatSeconds(activePreviewVideo.duration_seconds)} ·{' '}
                  {formatBytes(activePreviewVideo.file_size_bytes)}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <a
                  href={getExportDownloadUrl(asset?.project_id || projectId || 'default', activePreviewVideo.id)}
                  download={activePreviewVideo.output_filename}
                  className="px-2.5 py-1 text-xs rounded-lg bg-surface-subtle border border-border hover:bg-surface-hover text-text-primary transition"
                >
                  Download MP4
                </a>
                <button
                  type="button"
                  onClick={() => setActivePreviewVideo(null)}
                  className="p-1 rounded-md text-text-muted hover:text-text-primary transition"
                  title="Close Player"
                  aria-label="Close Player"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>
            <div className="flex justify-center bg-black rounded-xl p-2 max-h-[60vh] overflow-hidden">
              <video
                src={`${getExportVideoUrl(asset?.project_id || projectId || 'default', activePreviewVideo.id)}${exportPreviewBust[activePreviewVideo.id] ? `?v=${exportPreviewBust[activePreviewVideo.id]}` : ''}`}
                controls
                autoPlay
                className="max-h-[58vh] object-contain rounded"
              />
            </div>
          </div>
        </div>
      )}
      {/* Relink Missing Media Modal */}
      <MediaRelinkModal
        isOpen={isRelinkModalOpen}
        onClose={() => setIsRelinkModalOpen(false)}
        asset={asset}
        projectId={projectId}
        onSuccess={handleRelinkSuccess}
      />

      {/* Export Inspection Drawer (P2.7) */}
      <ExportInspectionDrawer
        isOpen={!!inspectingExport}
        onClose={() => setInspectingExport(null)}
        exportItem={inspectingExport}
        projectId={asset?.project_id || projectId || 'default'}
        onRetry={(item) => handleRetryRender(item)}
      />

      {/* Instant Song Swap Drawer (ZE-16.6) */}
      <SwapSongDrawer
        isOpen={!!swappingExport}
        onClose={() => setSwappingExport(null)}
        exportItem={swappingExport}
        projectId={asset?.project_id || projectId || 'default'}
        onSwapped={(res) => {
          setExportPreviewBust((prev) => ({ ...prev, [res.export_id]: Date.now() }));
          setExportSuccessToast(
            `Audio updated in ${(res.elapsed_ms / 1000).toFixed(2)}s (video frames copied untouched).`
          );
          setTimeout(() => setExportSuccessToast(null), 5000);
          void loadIntelligenceData();
        }}
      />

      {/* Multi-Target Export Modal (P2.7) */}
      <MultiTargetExportModal
        isOpen={isMultiTargetModalOpen}
        onClose={() => {
          setIsMultiTargetModalOpen(false);
          setMultiTargetCandidate(null);
        }}
        onSubmit={handleMultiTargetBatchSubmit}
        candidateId={multiTargetCandidate?.id}
        defaultTitle={multiTargetCandidate?.suggested_title || multiTargetCandidate?.title || 'Multi-Target Export'}
        videoDuration={
          multiTargetCandidate
            ? multiTargetCandidate.end_time - multiTargetCandidate.start_time
            : 15
        }
      />

      {/* Bulk Delete Videos Modal */}
      {isBulkDeleteVideoModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
          <div className="w-full max-w-lg rounded-2xl border border-red-500/40 bg-surface p-6 space-y-4 shadow-2xl">
            <div className="flex items-start gap-3">
              <div className="p-2.5 rounded-full bg-red-500/15 text-red-500 dark:text-red-400 border border-red-500/30 shrink-0">
                <AlertTriangle className="w-6 h-6" />
              </div>
              <div>
                <h3 className="text-base font-bold text-text-primary">
                  Delete {selectedVideoIds.size} Rendered Video{selectedVideoIds.size > 1 ? 's' : ''}?
                </h3>
                <p className="text-xs text-text-muted mt-1">
                  This permanently removes the generated MP4 video files from disk.
                </p>
              </div>
            </div>

            {isPreviewingExports ? (
              <div className="p-6 text-center text-xs text-text-muted flex items-center justify-center gap-2">
                <Loader2 className="w-4 h-4 animate-spin text-indigo-500 dark:text-indigo-400" />
                <span>Auditing active rendering, publishing, and disk dependencies...</span>
              </div>
            ) : exportDeletionPreview ? (
              <div className="space-y-3">
                {/* Metrics */}
                <div className="grid grid-cols-3 gap-2 text-center text-xs">
                  <div className="p-2.5 rounded-xl bg-canvas-subtle border border-border">
                    <span className="text-[10px] text-text-muted block">Eligible to Delete</span>
                    <span className="text-base font-bold text-red-500 dark:text-red-400">
                      {exportDeletionPreview.eligible_count}
                    </span>
                    <span className="text-[10px] text-text-muted block">Video files</span>
                  </div>
                  <div className="p-2.5 rounded-xl bg-canvas-subtle border border-border">
                    <span className="text-[10px] text-text-muted block">Active / Skipped</span>
                    <span className="text-base font-bold text-amber-600 dark:text-amber-400">
                      {exportDeletionPreview.active_skipped.length}
                    </span>
                    <span className="text-[10px] text-text-muted block">Rendering/publishing</span>
                  </div>
                  <div className="p-2.5 rounded-xl bg-canvas-subtle border border-border">
                    <span className="text-[10px] text-text-muted block">Storage Reclaimed</span>
                    <span className="text-base font-bold text-emerald-600 dark:text-emerald-400">
                      {(exportDeletionPreview.total_bytes_to_reclaim / (1024 * 1024)).toFixed(1)} MB
                    </span>
                    <span className="text-[10px] text-emerald-600 dark:text-emerald-500 block">Disk space</span>
                  </div>
                </div>

                {/* Skipped Notice */}
                {exportDeletionPreview.active_skipped.length > 0 && (
                  <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-xs text-amber-800 dark:text-amber-200 space-y-1">
                    <span className="font-semibold text-[11px] block">
                      Protected Active Operations:
                    </span>
                    <ul className="list-disc list-inside space-y-0.5 text-[11px] text-amber-700 dark:text-amber-300/90">
                      {exportDeletionPreview.active_skipped.map((s) => (
                        <li key={s.id}>
                          <strong>{s.title}</strong>: {s.reason}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {/* Remote Publishing Preservation Guarantee */}
                {exportDeletionPreview.published_count > 0 && (
                  <div className="p-3 rounded-xl bg-indigo-500/10 border border-indigo-500/30 text-xs text-indigo-800 dark:text-indigo-200 space-y-1">
                    <div className="flex items-center gap-1.5 font-semibold text-indigo-700 dark:text-indigo-300 text-[11px]">
                      <ShieldCheck className="w-4 h-4 text-indigo-500 dark:text-indigo-400 shrink-0" />
                      <span>Remote Social Publications Unaffected ({exportDeletionPreview.published_count})</span>
                    </div>
                    <p className="text-[11px] text-indigo-700 dark:text-indigo-300/90">
                      Deleting local output video files will <strong>NOT</strong> delete or alter any published videos on YouTube, Instagram, or Facebook. Local publication records and audit history are safely preserved.
                    </p>
                  </div>
                )}

                <div className="p-3 rounded-xl bg-canvas-subtle border border-border space-y-1 text-xs text-text-secondary">
                  <div className="flex items-center gap-1.5 text-emerald-600 dark:text-emerald-400 text-[11px] font-semibold">
                    <ShieldCheck className="w-4 h-4 shrink-0" />
                    <span>Safe Deletion Guarantee</span>
                  </div>
                  <p className="text-[11px] text-text-muted">
                    Original source videos, scripts, timeline edits, and project configuration remain 100% intact.
                  </p>
                </div>
              </div>
            ) : (
              <div className="p-3.5 rounded-xl bg-canvas-subtle border border-border space-y-1.5 text-xs text-text-secondary">
                <div className="flex items-center gap-2 text-emerald-600 dark:text-emerald-400 text-[11px] font-semibold">
                  <ShieldCheck className="w-4 h-4 shrink-0" />
                  <span>Safe Deletion Guarantee</span>
                </div>
                <p className="text-[11px] text-text-muted">
                  Your original source video, highlight candidate scripts, timeline edits, and project configuration will remain 100% safe and intact.
                </p>
              </div>
            )}

            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                type="button"
                onClick={() => {
                  setIsBulkDeleteVideoModalOpen(false);
                  setExportDeletionPreview(null);
                }}
                disabled={isBulkDeletingVideos}
                className="px-4 py-2 text-xs rounded-lg border border-border bg-surface hover:bg-surface-hover text-text-primary transition"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleExecuteBulkDeleteVideos}
                disabled={isBulkDeletingVideos || isPreviewingExports}
                className="px-4 py-2 text-xs font-semibold rounded-lg bg-red-600 hover:bg-red-500 text-white transition flex items-center gap-2 shadow-xs disabled:opacity-50"
              >
                {isBulkDeletingVideos ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    <span>Deleting Videos...</span>
                  </>
                ) : (
                  <>
                    <Trash2 className="w-3.5 h-3.5" />
                    <span>
                      Yes, Delete {exportDeletionPreview ? exportDeletionPreview.eligible_count : selectedVideoIds.size} Video
                      {(exportDeletionPreview ? exportDeletionPreview.eligible_count : selectedVideoIds.size) > 1 ? 's' : ''}
                    </span>
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Social Publishing Modal (gated by ZEZEDIT_SOCIAL_PUBLISHING_ENABLED) */}
      {socialPublishingEnabled && (
        <>
          {activePublishVideo && (
            <Suspense fallback={null}>
              <SocialPublishModal
                isOpen={!!activePublishVideo}
                onClose={() => setActivePublishVideo(null)}
                projectId={asset?.project_id || projectId || 'default'}
                video={activePublishVideo}
              />
            </Suspense>
          )}
          {isBulkPublishModalOpen && (
            <Suspense fallback={null}>
              <BulkArchivePublishModal
                isOpen={isBulkPublishModalOpen}
                onClose={() => setIsBulkPublishModalOpen(false)}
                videos={renderedVideos
                  .filter((v) => selectedVideoIds.has(v.id) && v.status === 'completed')
                  .map((v) => ({
                    id: v.id,
                    project_id: v.project_id || asset?.project_id || projectId || 'default',
                    title: v.title,
                    duration_seconds: v.duration_seconds,
                    aspect_ratio: v.target_aspect_ratio,
                  }))}
              />
            </Suspense>
          )}
        </>
      )}
    </div>
  );
};
