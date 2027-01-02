import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  Bookmark,
  BookOpen,
  Check,
  ChevronDown,
  ChevronUp,
  Eye,
  Flame,
  Heart,
  Info,
  Layers,
  Loader2,
  Maximize2,
  MessageSquare,
  Mic,
  Music,
  Scissors,
  Search,
  Sliders,
  Smartphone,
  Smile,
  Sparkles,
  Film,
  Square,
  Star,
  User,
  Volume2,
  Wand2,
  X,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { Tooltip } from '../../components/ui/Tooltip';
import {
  LayoutMiniDiagram,
  StylePreviewThumb,
} from '../../components/creative/StylePreviewThumb';
import {
  CATEGORY_DOT_COLORS,
  CATEGORY_TABS,
  CHARACTER_THEMES,
  EMOTIONAL_THEMES,
  HIGHLIGHT_CATEGORIES,
  MOOD_PRESETS,
  STORY_THEMES,
  STYLE_CREATOR_GUIDE,
  StyleFilterId,
  formatPresenterOptionLabel,
  matchesStyleFilterAndQuery,
} from '../../constants/creativeStyles';
import {
  analyzeReferenceVoice,
  cloneReferenceStyle,
  createCreativePreset,
  createPresenterProfile,
  deletePresenterProfile,
  fetchCreativePresets,
  fetchCreativeStyles,
  fetchMusicHooks,
  fetchOfflineVoiceModelsStatus,
  fetchPresenterPresets,
  fetchPresenterProfiles,
  fetchProjectMedia,
  fetchProjectMusicTracks,
  fetchStyleStickers,
  getMediaEntityTimeline,
  getPresenterReferenceImageUrl,
  matchMusicForStyle,
  matchTargetFaceInMedia,
  previewCustomPrompt,
  previewTtsVoice,
  uploadPresenterReferenceImage,
  uploadStyleSticker,
} from '../../services/apiClient';
import { MediaAssetItem } from '../../types/projects';
import {
  CreativePresetRecord,
  EntityTimelineItem,
  MusicHookRecord,
  MusicTrackRecord,
  ParsedPromptPlan,
  PresenterPreset,
  PresenterProfileRecord,
  ReferenceStyleCloneResult,
  ReferenceVoiceAnalysisResult,
  StickerAssetRecord,
  StyleMusicMatchItem,
  StyleSpec,
} from '../../types/creativeStudio';
import { humanizeToken } from '../../utils/formatters';
import { AVATAR_3D_MODULE_ENABLED, Avatar3DMood, Avatar3DPickerCard } from '../avatar3d';

export type GenerateModalMode = 'discovery' | 'creative_style' | 'custom_prompt' | 'preset';

export interface GenerateShortsModalConfig {
  generationMode?: GenerateModalMode;
  targetClipCount: number | null; // null = AI recommended
  creativeDirection: string;
  aspectRatio: string;
  durationPreference: string;
  minDurationSec?: number;
  maxDurationSec?: number;
  noveltyMode: string;
  trackingMode: string;
  editMode?: 'single' | 'montage' | 'auto';
  artisticStyle?: string;
  storyMode?: 'auto' | 'chronological' | 'storyline' | 'thematic' | 'teaser_hook';
  // Unified Creative Studio fields
  primaryStyleId?: string;
  modifierIds?: string[];
  subtitlesEnabled?: boolean;
  theme?: string;
  highlightCategory?: string;
  moodPreset?: string;
  layoutMode?: string;
  cutDensity?: 'low' | 'medium' | 'high';
  targetDurationSec?: number;
  musicMode?: 'none' | 'auto' | 'specific';
  musicTrackId?: string;
  musicHookId?: string;
  musicStartTime?: number;
  musicEndTime?: number;
  hookText?: string;
  stickerId?: string;
  stickerPosition?: string;
  scriptText?: string;
  deliveryStyle?: string;
  voiceLanguage?: 'hi' | 'en';
  ttsProviderId?: string;
  ttsVoiceId?: string;
  avatarEnabled?: boolean;
  presenterId?: string;
  presenterProfileId?: string;
  voiceProfileId?: string;
  presenterLayout?: string;
  avatarMode?: '2d' | '3d';
  avatar3dPresetId?: string;
  avatar3dSilentObserver?: boolean;
  promptText?: string;
  presetId?: string;
  presetName?: string;
  autoRender?: boolean;
  outputCount?: number;
  extraMediaAssetIds?: string[];
  characterKeys?: string[];
  focusPersonCrop?: boolean;
}

export interface GenerateShortModalProps {
  isOpen: boolean;
  onClose: () => void;
  onGenerate: (config: GenerateShortsModalConfig) => Promise<void>;
  isGenerating: boolean;
  generationStage: string | null;
  isGenerateMore?: boolean;
  projectId?: string;
  assetId?: string;
  isVideoAnalyzed?: boolean;
  initialMode?: GenerateModalMode;
}

const CREATIVE_DIRECTIONS = [
  {
    id: 'best_overall',
    label: 'Best Overall',
    desc: 'Balanced hook, dialogue & visual energy',
    icon: Sparkles,
  },
  {
    id: 'action',
    label: 'Action & Fight Montage',
    desc: 'Fighting skills, rapid motion & combat cuts',
    icon: Flame,
  },
  {
    id: 'attitude_edit',
    label: 'Attitude & Presence',
    desc: 'Confident stare, swag & sharp dominant beats',
    icon: Sparkles,
  },
  {
    id: 'dialogue',
    label: 'Dialogue & Conversational',
    desc: 'Speech turns, reactions & arguments',
    icon: MessageSquare,
  },
  {
    id: 'emotional',
    label: 'Emotional / Sad Story',
    desc: 'Sentiment, sadness beats & facial reactions',
    icon: Heart,
  },
  {
    id: 'educational',
    label: 'Educational & Explainer',
    desc: 'Structured points & clear insights',
    icon: BookOpen,
  },
  {
    id: 'dramatic',
    label: 'Dramatic Suspense',
    desc: 'Rising tension, cliffhangers & beats',
    icon: Eye,
  },
  {
    id: 'humor',
    label: 'Humor & Entertainment',
    desc: 'Punchlines & comedic timing',
    icon: Smile,
  },
];

const ARTISTIC_STYLES = [
  { id: 'natural', label: 'Natural Clean', sub: 'True-to-source look & balanced cuts' },
  { id: 'action_fight', label: 'Action / Fight Punch', sub: 'Crisp high-contrast + snappy cuts' },
  { id: 'attitude_sigma', label: 'Attitude / Moody', sub: 'Dark sharp contrast + bold presence' },
  { id: 'emotional_sad', label: 'Emotional / Sad', sub: 'Muted somber tone + gentle fades' },
  { id: 'cinematic_teal', label: 'Cinematic Film', sub: 'Warm highlights & cool shadows' },
  { id: 'viral_punch', label: 'Vibrant Reels Pop', sub: 'High-retention vivid color pop' },
];

const ASPECT_RATIOS = [
  { id: '9:16', label: '9:16 Vertical', sub: 'Shorts, Reels, TikTok', icon: Smartphone },
  { id: '1:1', label: '1:1 Square', sub: 'Feed posts & grid', icon: Square },
  { id: '16:9', label: '16:9 Landscape', sub: 'Desktop & YouTube', icon: Maximize2 },
];

const DURATION_PREFERENCES = [
  { id: 'ai_best_duration', label: 'AI Best (15s–90s)', desc: 'Natural story & action pacing' },
  { id: 'flexible_90s', label: 'Flexible (Up to 90s)', desc: 'Full 1m 30s chapter / fight arc' },
  { id: '15s', label: '15 Seconds', desc: 'Punchy hook & climax' },
  { id: '30s', label: '30 Seconds', desc: 'Standard short length' },
  { id: '60s', label: '60 Seconds', desc: 'Extended story context' },
  { id: 'custom', label: 'Custom Range', desc: 'User-specified min/max' },
];

const MODE_TABS: Array<{ id: GenerateModalMode; label: string; sub: string; icon: React.FC<{ className?: string }> }> = [
  { id: 'creative_style', label: '33 Creative Styles', sub: 'Music, FX & avatar', icon: Wand2 },
  { id: 'discovery', label: 'Discovery Batch', sub: '5–6+ ranked clips', icon: Scissors },
  { id: 'custom_prompt', label: 'Custom Prompt', sub: 'Describe any edit', icon: Sparkles },
  { id: 'preset', label: 'Saved Presets', sub: 'Reuse recipes', icon: Bookmark },
];

export const GenerateShortModal: React.FC<GenerateShortModalProps> = ({
  isOpen,
  onClose,
  onGenerate,
  isGenerating,
  generationStage,
  isGenerateMore = false,
  projectId,
  assetId,
  isVideoAnalyzed = true,
  initialMode = 'creative_style',
}) => {
  const [modalMode, setModalMode] = useState<GenerateModalMode>(initialMode);

  // Sync mode whenever modal opens with an explicit initialMode
  useEffect(() => {
    if (isOpen) {
      setModalMode(isGenerateMore ? 'discovery' : initialMode);
      setInlineError(null);
      setInlineNotice(null);
    }
  }, [isOpen, initialMode, isGenerateMore]);

  // Discovery Batch State
  const [quantityMode, setQuantityMode] = useState<'preset' | 'ai' | 'custom'>('preset');
  const [selectedPresetCount, setSelectedPresetCount] = useState<number>(3);
  const [customCount, setCustomCount] = useState<number>(5);
  const [creativeDirection, setCreativeDirection] = useState('best_overall');
  const [artisticStyle, setArtisticStyle] = useState('natural');
  const [editMode, setEditMode] = useState<'single' | 'montage'>('montage');
  const [aspectRatio, setAspectRatio] = useState('9:16');
  const [durationPref, setDurationPref] = useState('flexible_90s');
  const [minDurationSec, setMinDurationSec] = useState<number>(15);
  const [maxDurationSec, setMaxDurationSec] = useState<number>(90);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [noveltyMode, setNoveltyMode] = useState('strict');
  const [trackingMode, setTrackingMode] = useState('saliency');
  const [storyMode, setStoryMode] = useState<'auto' | 'chronological' | 'storyline' | 'thematic' | 'teaser_hook'>('auto');

  // Creative Studio State (Lazy-loaded when user opens Creative modes)
  const [catalogLoading, setCatalogLoading] = useState(false);
  const catalogLoadedForProjectRef = useRef<string | null | undefined>(undefined);
  const catalogInFlightRef = useRef(false);
  const mountedRef = useRef(true);
  const [stylesCatalog, setStylesCatalog] = useState<StyleSpec[]>([]);
  const [presets, setPresets] = useState<CreativePresetRecord[]>([]);
  const [musicTracks, setMusicTracks] = useState<MusicTrackRecord[]>([]);
  const [presenterPresets, setPresenterPresets] = useState<PresenterPreset[]>([]);
  const [kokoroReady, setKokoroReady] = useState<boolean | null>(null);
  const [kokoroVoices, setKokoroVoices] = useState<
    Array<{ voice_id: string; display_name: string; language: string; gender: string; provider_id?: string }>
  >([]);
  const [edgeReady, setEdgeReady] = useState<boolean>(false);
  const [edgeVoices, setEdgeVoices] = useState<
    Array<{ voice_id: string; display_name: string; language: string; gender: string; provider_id?: string }>
  >([]);
  const [selectedTtsVoiceId, setSelectedTtsVoiceId] = useState<string>('');
  const [voiceLanguage, setVoiceLanguage] = useState<'hi' | 'en' | 'all'>('hi');
  const [presenterProfiles, setPresenterProfiles] = useState<PresenterProfileRecord[]>([]);
  const [selectedPresenterProfileId, setSelectedPresenterProfileId] = useState<string>('');
  const [selectedVoiceProfileId, setSelectedVoiceProfileId] = useState<string>('');
  const [photoConsent, setPhotoConsent] = useState<boolean>(false);
  const [photoBusy, setPhotoBusy] = useState<boolean>(false);
  const [confirmDeleteProfileId, setConfirmDeleteProfileId] = useState<string | null>(null);
  const [deletingProfile, setDeletingProfile] = useState<boolean>(false);
  const [voiceConsent, setVoiceConsent] = useState<boolean>(false);
  const [voiceAuthNote, setVoiceAuthNote] = useState<string>('');
  const [voiceBusy, setVoiceBusy] = useState<boolean>(false);
  const [voiceAnalysis, setVoiceAnalysis] = useState<ReferenceVoiceAnalysisResult | null>(null);
  const photoInputRef = useRef<HTMLInputElement | null>(null);
  const voiceInputRef = useRef<HTMLInputElement | null>(null);

  const [categoryFilter, setCategoryFilter] = useState<StyleFilterId>('all');
  const [styleSearch, setStyleSearch] = useState<string>('');
  const [infoStyleId, setInfoStyleId] = useState<string | null>(null);
  const [selectedStyleId, setSelectedStyleId] = useState<string>('multi_clip_storytelling');
  const [selectedModifiers, setSelectedModifiers] = useState<string[]>([]);
  const [subtitlesEnabled, setSubtitlesEnabled] = useState<boolean>(false);
  const [targetDurationSec, setTargetDurationSec] = useState<number>(30);
  const [theme, setTheme] = useState<string>('');
  const [highlightCategory, setHighlightCategory] = useState<string>('best_overall');
  const [moodPreset, setMoodPreset] = useState<string>('dark_cinematic');
  const [layoutMode, setLayoutMode] = useState<string>('split_vertical');
  const [cutDensity, setCutDensity] = useState<'low' | 'medium' | 'high'>('medium');
  const [musicMode, setMusicMode] = useState<'none' | 'auto' | 'specific'>('none');
  const [selectedMusicId, setSelectedMusicId] = useState<string>('');
  const [trackHooks, setTrackHooks] = useState<MusicHookRecord[]>([]);
  const [selectedHookId, setSelectedHookId] = useState<string>('');
  const [matchedMusicWindow, setMatchedMusicWindow] = useState<{ start: number; end: number; reason: string; score: number } | null>(null);
  const [matchingMusic, setMatchingMusic] = useState<boolean>(false);
  const [hookText, setHookText] = useState<string>('');
  const [stickers, setStickers] = useState<StickerAssetRecord[]>([]);
  const [selectedStickerId, setSelectedStickerId] = useState<string>('');
  const [stickerPosition, setStickerPosition] = useState<string>('top_right');
  const [stickerUploading, setStickerUploading] = useState<boolean>(false);
  const stickerInputRef = useRef<HTMLInputElement | null>(null);
  const [scriptText, setScriptText] = useState<string>('');
  const [deliveryStyle, setDeliveryStyle] = useState<string>('storytelling');
  const [avatarEnabled, setAvatarEnabled] = useState<boolean>(true);
  const [presenterId, setPresenterId] = useState<string>('alex_studio');
  const [presenterLayout, setPresenterLayout] = useState<string>('pip_br');
  const [use3dPreview, setUse3dPreview] = useState<boolean>(false);
  const [avatar3dPresetId, setAvatar3dPresetId] = useState<string>('neo_3d');
  const [avatar3dMood, setAvatar3dMood] = useState<Avatar3DMood>('neutral');
  const [avatar3dSilent, setAvatar3dSilent] = useState<boolean>(false);
  const [voicePreviewBusy, setVoicePreviewBusy] = useState<boolean>(false);
  const [voicePreviewUrl, setVoicePreviewUrl] = useState<string | null>(null);
  const [voicePreviewError, setVoicePreviewError] = useState<string | null>(null);
  const voicePreviewAudioRef = useRef<HTMLAudioElement | null>(null);
  const [showStudioExtras, setShowStudioExtras] = useState<boolean>(false);
  const [autoRender, setAutoRender] = useState<boolean>(true);
  const [styleOutputCount, setStyleOutputCount] = useState<number>(1);
  const [projectVideos, setProjectVideos] = useState<MediaAssetItem[]>([]);
  const [extraAssetIds, setExtraAssetIds] = useState<string[]>([]);
  const [showMultiVideoPicker, setShowMultiVideoPicker] = useState<boolean>(false);
  const [videoEntities, setVideoEntities] = useState<EntityTimelineItem[]>([]);
  const [lockedCharacterKeys, setLockedCharacterKeys] = useState<string[]>([]);
  const [focusPersonCrop, setFocusPersonCrop] = useState<boolean>(true);
  const [faceMatchBusy, setFaceMatchBusy] = useState<boolean>(false);
  const [faceMatchNotice, setFaceMatchNotice] = useState<string | null>(null);
  const targetFaceInputRef = useRef<HTMLInputElement | null>(null);

  // Prompt & Save Preset State
  const [promptText, setPromptText] = useState<string>('');
  const [promptPreview, setPromptPreview] = useState<ParsedPromptPlan | null>(null);
  const [promptBusy, setPromptBusy] = useState<boolean>(false);
  const [showSavePreset, setShowSavePreset] = useState<boolean>(false);
  const [presetSaveName, setPresetSaveName] = useState<string>('');
  const [savingPreset, setSavingPreset] = useState<boolean>(false);
  const [inlineError, setInlineError] = useState<string | null>(null);
  const [inlineNotice, setInlineNotice] = useState<string | null>(null);
  const [cloneBusy, setCloneBusy] = useState<boolean>(false);
  const [cloneResult, setCloneResult] = useState<ReferenceStyleCloneResult | null>(null);
  const [cloneName, setCloneName] = useState<string>('');

  useEffect(() => {
    return () => {
      if (voicePreviewUrl) URL.revokeObjectURL(voicePreviewUrl);
    };
  }, [voicePreviewUrl]);

  const availableKokoroVoices = useMemo(() => {
    if (kokoroVoices.length > 0) return kokoroVoices;
    return [
      { voice_id: 'hf_alpha', display_name: 'Alpha (Hindi Female Host)', language: 'hi-IN', gender: 'female' },
      { voice_id: 'hf_beta', display_name: 'Beta (Hindi Female Narrator)', language: 'hi-IN', gender: 'female' },
      { voice_id: 'hm_omega', display_name: 'Omega (Hindi Male Host)', language: 'hi-IN', gender: 'male' },
      { voice_id: 'hm_psi', display_name: 'Psi (Hindi Male Narrator)', language: 'hi-IN', gender: 'male' },
      { voice_id: 'af_heart', display_name: 'Heart (Expressive Female Host)', language: 'en-US', gender: 'female' },
      { voice_id: 'af_nova', display_name: 'Nova (Modern Female Host)', language: 'en-US', gender: 'female' },
      { voice_id: 'af_bella', display_name: 'Bella (Warm Female Storyteller)', language: 'en-US', gender: 'female' },
      { voice_id: 'af_nicole', display_name: 'Nicole (Calm Female Narrator)', language: 'en-US', gender: 'female' },
      { voice_id: 'af_sky', display_name: 'Sky (Bright Female Creator)', language: 'en-US', gender: 'female' },
      { voice_id: 'bf_emma', display_name: 'Emma (British Female Host)', language: 'en-GB', gender: 'female' },
      { voice_id: 'bf_isabella', display_name: 'Isabella (British Female Narrator)', language: 'en-GB', gender: 'female' },
      { voice_id: 'am_michael', display_name: 'Michael (Warm Male Narrator)', language: 'en-US', gender: 'male' },
      { voice_id: 'am_adam', display_name: 'Adam (Deep Male Host)', language: 'en-US', gender: 'male' },
      { voice_id: 'am_eric', display_name: 'Eric (Crisp Male Commentator)', language: 'en-US', gender: 'male' },
      { voice_id: 'am_fenrir', display_name: 'Fenrir (Bold Dramatic Male)', language: 'en-US', gender: 'male' },
      { voice_id: 'bm_george', display_name: 'George (British Male Storyteller)', language: 'en-GB', gender: 'male' },
      { voice_id: 'bm_lewis', display_name: 'Lewis (British Male Explainer)', language: 'en-GB', gender: 'male' },
    ];
  }, [kokoroVoices]);
  const hindiFemaleKokoroVoices = useMemo(
    () => availableKokoroVoices.filter((v) => v.language.toLowerCase().startsWith('hi') && v.gender === 'female'),
    [availableKokoroVoices]
  );
  const hindiMaleKokoroVoices = useMemo(
    () => availableKokoroVoices.filter((v) => v.language.toLowerCase().startsWith('hi') && v.gender === 'male'),
    [availableKokoroVoices]
  );
  const femaleKokoroVoices = useMemo(
    () => availableKokoroVoices.filter((v) => !v.language.toLowerCase().startsWith('hi') && v.gender === 'female'),
    [availableKokoroVoices]
  );
  const maleKokoroVoices = useMemo(
    () => availableKokoroVoices.filter((v) => !v.language.toLowerCase().startsWith('hi') && v.gender === 'male'),
    [availableKokoroVoices]
  );

  const availableEdgeVoices = useMemo(() => {
    if (edgeVoices.length > 0) return edgeVoices;
    return [
      { voice_id: 'hi-IN-SwaraNeural', display_name: 'Swara (Hindi Female · Warm & Clear)', language: 'hi-IN', gender: 'female', provider_id: 'edge_tts' },
      { voice_id: 'hi-IN-MadhurNeural', display_name: 'Madhur (Hindi Male · Confident & Natural)', language: 'hi-IN', gender: 'male', provider_id: 'edge_tts' },
      { voice_id: 'en-US-AvaMultilingualNeural', display_name: 'Ava Multilingual (Female · Expressive Hindi/EN)', language: 'hi-IN', gender: 'female', provider_id: 'edge_tts' },
      { voice_id: 'en-US-EmmaMultilingualNeural', display_name: 'Emma Multilingual (Female · Bright Hindi/EN)', language: 'hi-IN', gender: 'female', provider_id: 'edge_tts' },
      { voice_id: 'en-US-AndrewMultilingualNeural', display_name: 'Andrew Multilingual (Male · Natural Hindi/EN)', language: 'hi-IN', gender: 'male', provider_id: 'edge_tts' },
      { voice_id: 'en-US-BrianMultilingualNeural', display_name: 'Brian Multilingual (Male · Smooth Hindi/EN)', language: 'hi-IN', gender: 'male', provider_id: 'edge_tts' },
      { voice_id: 'en-AU-WilliamMultilingualNeural', display_name: 'William Multilingual (Male · Crisp Hindi/EN)', language: 'hi-IN', gender: 'male', provider_id: 'edge_tts' },
      { voice_id: 'en-IN-NeerjaExpressiveNeural', display_name: 'Neerja Expressive (Female · Indian EN)', language: 'en-IN', gender: 'female', provider_id: 'edge_tts' },
      { voice_id: 'en-IN-NeerjaNeural', display_name: 'Neerja (Female · Indian EN)', language: 'en-IN', gender: 'female', provider_id: 'edge_tts' },
      { voice_id: 'en-IN-PrabhatNeural', display_name: 'Prabhat (Male · Indian EN)', language: 'en-IN', gender: 'male', provider_id: 'edge_tts' },
    ];
  }, [edgeVoices]);
  const edgeHindiFemale = useMemo(
    () => availableEdgeVoices.filter((v) => v.language === 'hi-IN' && v.gender === 'female'),
    [availableEdgeVoices]
  );
  const edgeHindiMale = useMemo(
    () => availableEdgeVoices.filter((v) => v.language === 'hi-IN' && v.gender === 'male'),
    [availableEdgeVoices]
  );
  const edgeIndianEnglish = useMemo(
    () => availableEdgeVoices.filter((v) => v.language === 'en-IN'),
    [availableEdgeVoices]
  );
  const edgeMultilingual = useMemo(
    () => availableEdgeVoices.filter((v) => v.voice_id.includes('MultilingualNeural')),
    [availableEdgeVoices]
  );
  const isEdgeVoiceId = (vid: string) => availableEdgeVoices.some((v) => v.voice_id === vid);

  const handlePreviewVoice = async () => {
    const selectedPreset = presenterPresets.find((ap) => ap.presenter_id === presenterId);
    const presenterGender =
      selectedPreset?.gender || (presenterId === 'alex_studio' ? 'male' : 'female');
    const defaultEnVoiceMap: Record<string, string> = {
      alex_studio: 'am_michael',
      maya_creator: 'af_heart',
      nova_cyber: 'af_nova',
    };
    const defaultVoiceId =
      voiceLanguage === 'hi'
        ? edgeReady
          ? presenterGender === 'male'
            ? 'hi-IN-MadhurNeural'
            : 'hi-IN-SwaraNeural'
          : presenterGender === 'male'
          ? 'hm_omega'
          : 'hf_alpha'
        : (selectedPreset as { default_kokoro_voice?: string } | undefined)?.default_kokoro_voice ||
          defaultEnVoiceMap[presenterId] ||
          'am_michael';
    const voiceId = selectedTtsVoiceId || defaultVoiceId;
    const useEdge = edgeReady && isEdgeVoiceId(voiceId);
    const isHindiVoice =
      voiceId.startsWith('hi-IN-') ||
      voiceId.startsWith('hf_') ||
      voiceId.startsWith('hm_') ||
      voiceLanguage === 'hi';
    const sampleText =
      scriptText.trim().slice(0, 160) ||
      (isHindiVoice
        ? 'नमस्ते दोस्तों! आज हम इस वीडियो के सबसे बेहतरीन पल देखने वाले हैं।'
        : 'Watch closely. This voice adjusts pacing and energy naturally for your short video.');

    setVoicePreviewBusy(true);
    setVoicePreviewError(null);
    try {
      const url = await previewTtsVoice({
        text: sampleText,
        provider_id: useEdge ? 'edge_tts' : kokoroReady ? 'kokoro_onnx' : undefined,
        voice_id: voiceId,
        delivery_style: deliveryStyle,
      });
      if (voicePreviewUrl) URL.revokeObjectURL(voicePreviewUrl);
      setVoicePreviewUrl(url);
      window.setTimeout(() => {
        voicePreviewAudioRef.current?.play()?.catch(() => {});
      }, 60);
    } catch (err: any) {
      setVoicePreviewError(err?.message || 'Voice preview failed.');
    } finally {
      setVoicePreviewBusy(false);
    }
  };
  const [cloneFile, setCloneFile] = useState<File | null>(null);
  const cloneInputRef = useRef<HTMLInputElement | null>(null);
  const presetInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // Lazy load Creative Studio metadata only when switching out of Discovery Batch.
  // Use refs so switching between creative tabs never cancels an in-flight load,
  // and update catalogLoading in the same handler to avoid cleanup skipping finally().
  const shouldLoadCatalog = isOpen && modalMode !== 'discovery';
  const normalizedProjectKey = projectId ?? null;
  useEffect(() => {
    if (!shouldLoadCatalog) return;
    if (catalogInFlightRef.current) return;
    if (catalogLoadedForProjectRef.current === normalizedProjectKey) return;

    catalogInFlightRef.current = true;
    setCatalogLoading(true);
    Promise.all([
      Promise.resolve(fetchCreativeStyles()).catch(() => []),
      Promise.resolve(fetchCreativePresets(projectId)).catch(() => []),
      projectId ? Promise.resolve(fetchProjectMusicTracks(projectId, true)).catch(() => []) : Promise.resolve([]),
      Promise.resolve(fetchPresenterPresets()).catch(() => []),
      Promise.resolve(fetchOfflineVoiceModelsStatus()).catch(() => null),
      Promise.resolve(fetchPresenterProfiles(projectId)).catch(() => []),
      Promise.resolve(fetchStyleStickers(projectId)).catch(() => []),
      projectId ? Promise.resolve(fetchProjectMedia(projectId)).catch(() => ({ items: [] })) : Promise.resolve({ items: [] }),
      assetId ? Promise.resolve(getMediaEntityTimeline(assetId)).catch(() => []) : Promise.resolve([]),
    ])
      .then(([styles, presetList, tracks, presenters, ttsModels, savedProfiles, stickerList, mediaRes, entitiesList]) => {
        catalogInFlightRef.current = false;
        if (!mountedRef.current) return;
        setStylesCatalog(Array.isArray(styles) ? styles : []);
        setPresets(Array.isArray(presetList) ? presetList : []);
        setMusicTracks(Array.isArray(tracks) ? tracks : []);
        setPresenterPresets(Array.isArray(presenters) ? presenters : []);
        setKokoroReady(ttsModels && ttsModels.kokoro ? Boolean(ttsModels.kokoro.ready) : null);
        setKokoroVoices(
          ttsModels && ttsModels.kokoro && Array.isArray(ttsModels.kokoro.voices)
            ? ttsModels.kokoro.voices
            : []
        );
        setEdgeReady(Boolean(ttsModels && ttsModels.edge_tts && ttsModels.edge_tts.ready));
        setEdgeVoices(
          ttsModels && ttsModels.edge_tts && Array.isArray(ttsModels.edge_tts.voices)
            ? ttsModels.edge_tts.voices
            : []
        );
        setPresenterProfiles(Array.isArray(savedProfiles) ? savedProfiles : []);
        setStickers(Array.isArray(stickerList) ? stickerList : []);
        const rawItems = Array.isArray((mediaRes as any)?.items)
          ? ((mediaRes as any).items as MediaAssetItem[])
          : Array.isArray(mediaRes)
          ? (mediaRes as unknown as MediaAssetItem[])
          : [];
        setProjectVideos(
          rawItems.filter((m) => m && m.media_type === 'video' && m.id !== assetId)
        );
        setVideoEntities(
          Array.isArray(entitiesList) ? entitiesList.filter((ent) => ent && !ent.excluded) : []
        );
        catalogLoadedForProjectRef.current = normalizedProjectKey;
        setCatalogLoading(false);
      })
      .catch(() => {
        catalogInFlightRef.current = false;
        if (mountedRef.current) setCatalogLoading(false);
      });
  }, [shouldLoadCatalog, normalizedProjectKey, projectId]);

  useEffect(() => {
    if (!isOpen || musicMode !== 'specific' || !selectedMusicId) {
      setTrackHooks([]);
      setSelectedHookId('');
      return;
    }
    let active = true;
    Promise.resolve(fetchMusicHooks(selectedMusicId))
      .then((list) => {
        if (!active || !mountedRef.current) return;
        setTrackHooks(Array.isArray(list) ? list : []);
      })
      .catch(() => {
        if (active && mountedRef.current) setTrackHooks([]);
      });
    return () => {
      active = false;
    };
  }, [isOpen, musicMode, selectedMusicId]);

  const currentStyleSpec = useMemo(
    () => stylesCatalog.find((s) => s.id === selectedStyleId) || null,
    [stylesCatalog, selectedStyleId]
  );

  const modifierSpecs = useMemo(() => {
    if (!currentStyleSpec) return [];
    const compat = new Set(currentStyleSpec.compatible_modifiers || []);
    return stylesCatalog.filter((s) => s.can_be_modifier && compat.has(s.id));
  }, [stylesCatalog, currentStyleSpec]);

  const filteredStyles = useMemo(() => {
    return stylesCatalog.filter((s) => matchesStyleFilterAndQuery(s, categoryFilter, styleSearch));
  }, [stylesCatalog, categoryFilter, styleSearch]);

  const inspectedStyle = useMemo(
    () => (infoStyleId ? stylesCatalog.find((s) => s.id === infoStyleId) || null : null),
    [infoStyleId, stylesCatalog]
  );

  if (!isOpen) return null;

  const getEffectiveClipCount = (): number | null => {
    if (quantityMode === 'ai') return null;
    if (quantityMode === 'custom') return Math.max(1, Math.min(20, customCount));
    return selectedPresetCount;
  };

  const effectiveCount = getEffectiveClipCount();

  const handleToggleModifier = (modId: string) => {
    setSelectedModifiers((prev) =>
      prev.includes(modId) ? prev.filter((id) => id !== modId) : [...prev, modId]
    );
  };

  const handleInterpretPrompt = async () => {
    if (!promptText.trim()) {
      setInlineError('Describe the Short you want before interpreting.');
      return;
    }
    setPromptBusy(true);
    setInlineError(null);
    try {
      const parsed = await previewCustomPrompt({
        prompt_text: promptText.trim(),
        project_id: projectId,
        media_asset_ids: assetId ? [assetId] : [],
        has_music: musicMode === 'auto' || Boolean(selectedMusicId && musicMode === 'specific'),
        target_duration_sec: targetDurationSec,
      });
      setPromptPreview(parsed);
      setSubtitlesEnabled(parsed.subtitles_enabled);
      setInlineNotice(`Interpreted as ${humanizeToken(parsed.resolved_delegate_style_id)}.`);
    } catch (err: any) {
      setInlineError(err?.message || 'Prompt interpretation failed.');
    } finally {
      setPromptBusy(false);
    }
  };

  const openSavePreset = () => {
    setShowSavePreset(true);
    setInlineError(null);
    setTimeout(() => presetInputRef.current?.focus?.(), 25);
  };

  const handleSavePreset = async () => {
    if (!presetSaveName.trim()) {
      setInlineError('Enter a name for the preset.');
      return;
    }
    const effectiveStyleId = modalMode === 'custom_prompt' ? 'custom_prompt_edit' : selectedStyleId;
    if (effectiveStyleId === 'custom_prompt_edit' && !promptText.trim()) {
      setInlineError('Enter prompt text before saving a prompt preset.');
      return;
    }
    setSavingPreset(true);
    setInlineError(null);
    try {
      const created = await createCreativePreset({
        project_id: projectId || null,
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
      setShowSavePreset(false);
      setInlineNotice(`Saved preset '${created.name}'.`);
    } catch (err: any) {
      setInlineError(err?.message || 'Failed to save preset.');
    } finally {
      setSavingPreset(false);
    }
  };

  const handleApplyPreset = (preset: CreativePresetRecord) => {
    if (isGenerating) return;
    onClose();
    void onGenerate({
      generationMode: 'preset',
      presetId: preset.id,
      presetName: preset.name,
      targetClipCount: 1,
      creativeDirection,
      aspectRatio,
      durationPreference: durationPref,
      noveltyMode,
      trackingMode,
      targetDurationSec,
      musicMode,
      musicTrackId: musicMode === 'specific' ? selectedMusicId || undefined : undefined,
      musicHookId: musicMode === 'specific' ? selectedHookId || undefined : undefined,
      subtitlesEnabled,
      autoRender,
      outputCount: styleOutputCount,
      extraMediaAssetIds: extraAssetIds,
    });
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isGenerating) return;
    setInlineError(null);

    if (modalMode === 'custom_prompt' && !promptText.trim()) {
      setInlineError('Describe the Short you want to create before generating.');
      return;
    }
    if (modalMode === 'preset') {
      setInlineError('Choose a saved preset below to apply and generate.');
      return;
    }
    if (modalMode !== 'discovery' && musicMode === 'specific' && !selectedMusicId) {
      setInlineError('Select a specific music track or switch to Auto-Attach / No Song.');
      return;
    }

    const cfg: GenerateShortsModalConfig = {
      generationMode: modalMode,
      targetClipCount: effectiveCount,
      creativeDirection,
      aspectRatio,
      durationPreference: durationPref,
      minDurationSec: durationPref === 'custom' ? minDurationSec : undefined,
      maxDurationSec: durationPref === 'custom' ? maxDurationSec : undefined,
      noveltyMode,
      trackingMode,
      editMode,
      artisticStyle,
      storyMode,
      primaryStyleId: modalMode === 'custom_prompt' ? 'custom_prompt_edit' : selectedStyleId,
      modifierIds: selectedModifiers,
      subtitlesEnabled,
      theme: theme || undefined,
      highlightCategory: highlightCategory || undefined,
      moodPreset: moodPreset || undefined,
      layoutMode,
      cutDensity,
      targetDurationSec,
      musicMode,
      musicTrackId: musicMode === 'specific' ? selectedMusicId || undefined : undefined,
      musicHookId: musicMode === 'specific' ? selectedHookId || undefined : undefined,
      musicStartTime: musicMode === 'specific' ? matchedMusicWindow?.start : undefined,
      musicEndTime: musicMode === 'specific' ? matchedMusicWindow?.end : undefined,
      hookText: hookText.trim() || undefined,
      stickerId: selectedStickerId || undefined,
      stickerPosition: selectedStickerId ? stickerPosition : undefined,
      scriptText: scriptText.trim() || undefined,
      deliveryStyle,
      ...(() => {
        const needsVoice = Boolean(currentStyleSpec?.requires_tts || currentStyleSpec?.requires_avatar);
        const presenterGender =
          presenterPresets.find((ap) => ap.presenter_id === presenterId)?.gender ||
          (presenterId === 'alex_studio' ? 'male' : 'female');
        const resolvedVoice =
          selectedTtsVoiceId ||
          (needsVoice && voiceLanguage === 'hi'
            ? edgeReady
              ? presenterGender === 'male'
                ? 'hi-IN-MadhurNeural'
                : 'hi-IN-SwaraNeural'
              : presenterGender === 'male'
              ? 'hm_omega'
              : 'hf_alpha'
            : undefined);
        const resolvedProvider = resolvedVoice
          ? isEdgeVoiceId(resolvedVoice)
            ? 'edge_tts'
            : 'kokoro_onnx'
          : undefined;
        const inferredLang: 'hi' | 'en' =
          voiceLanguage === 'hi'
            ? 'hi'
            : voiceLanguage === 'en'
            ? 'en'
            : resolvedVoice && /^(hi-|hf_|hm_)/i.test(resolvedVoice)
            ? 'hi'
            : 'en';
        return {
          ttsProviderId: resolvedProvider,
          ttsVoiceId: resolvedVoice,
          voiceLanguage: inferredLang,
        };
      })(),
      avatarEnabled: currentStyleSpec?.requires_avatar ? avatarEnabled : undefined,
      presenterId,
      presenterProfileId: selectedPresenterProfileId || undefined,
      voiceProfileId: selectedVoiceProfileId || undefined,
      presenterLayout,
      avatarMode: use3dPreview ? '3d' : '2d',
      avatar3dPresetId: use3dPreview ? avatar3dPresetId : undefined,
      avatar3dSilentObserver: use3dPreview ? avatar3dSilent : undefined,
      promptText: modalMode === 'custom_prompt' ? promptText.trim() : undefined,
      autoRender,
      outputCount: modalMode === 'creative_style' || modalMode === 'custom_prompt' ? styleOutputCount : undefined,
      extraMediaAssetIds: extraAssetIds.length > 0 ? extraAssetIds : undefined,
      characterKeys: lockedCharacterKeys.length > 0 ? lockedCharacterKeys : undefined,
      focusPersonCrop,
    };

    onClose();
    void onGenerate(cfg);
  };

  const isWideMode = modalMode !== 'discovery';

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-xs">
      <div
        className={`w-full ${
          isWideMode ? 'max-w-4xl' : 'max-w-2xl'
        } bg-surface border border-border rounded-2xl shadow-2xl overflow-hidden flex flex-col max-h-[90vh] transition-[max-width] duration-150`}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Modal Header */}
        <div className="px-6 py-4 border-b border-border bg-canvas/80 shrink-0 space-y-3">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <div className="w-9 h-9 rounded-xl bg-indigo-500/15 border border-indigo-500/35 flex items-center justify-center text-indigo-300 shrink-0">
                {modalMode === 'discovery' ? (
                  <Scissors className="w-4 h-4" />
                ) : (
                  <Wand2 className="w-4 h-4" />
                )}
              </div>
              <div>
                <h2 className="text-sm font-semibold text-text-primary">
                  {isGenerateMore ? 'Generate More Unique Shorts' : 'Generate Short Videos'}
                </h2>
                <p className="text-[11px] text-text-secondary mt-0.5">
                  Run batch AI discovery or craft a styled sequence using 33 styles, custom prompts, music sync &amp; avatars.
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close generate modal"
              className="p-1.5 rounded-lg text-text-muted hover:text-text-primary hover:bg-surface-hover transition-colors"
              title="Close"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          {/* Unified Mode Switcher */}
          {!isGenerateMore && (
            <div
              className="grid grid-cols-2 sm:grid-cols-4 gap-1.5 bg-canvas-subtle p-1 rounded-xl border border-border"
              data-testid="generate-modal-mode-switcher"
            >
              {MODE_TABS.map((tab) => {
                const IconComp = tab.icon;
                const active = modalMode === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => {
                      setModalMode(tab.id);
                      setInlineError(null);
                      setInlineNotice(null);
                    }}
                    data-testid={`modal-mode-${tab.id}`}
                    className={`px-3 py-2 rounded-lg text-left transition-colors flex items-center gap-2 ${
                      active
                        ? 'bg-indigo-600 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.16)]'
                        : 'text-text-secondary hover:text-text-primary hover:bg-surface-hover'
                    }`}
                  >
                    <IconComp className={`w-3.5 h-3.5 shrink-0 ${active ? 'text-white' : 'text-text-muted'}`} />
                    <div className="min-w-0">
                      <div className="text-xs font-medium leading-tight truncate">{tab.label}</div>
                      <div className={`text-[10px] leading-tight truncate ${active ? 'text-indigo-100/85' : 'text-text-muted'}`}>
                        {tab.sub}
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          )}

          {/* Auto-Analysis Readiness Notice */}
          {!isVideoAnalyzed && (
            <div className="px-3 py-2 rounded-lg bg-amber-500/10 border border-amber-500/30 text-[11px] text-amber-200 flex items-center gap-2">
              <Sparkles className="w-3.5 h-3.5 text-amber-400 shrink-0" />
              <span>
                This video hasn&apos;t been analyzed yet — ZezEdit will automatically run Whisper &amp; Scene AI analysis first before generating.
              </span>
            </div>
          )}
        </div>

        {/* Modal Body */}
        <form onSubmit={handleSubmit} className="flex-1 overflow-y-auto p-6 space-y-5">
          {inlineError && (
            <div className="p-2.5 rounded-lg bg-red-500/10 border border-red-500/30 text-xs text-red-300 flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 text-red-400" />
              <span>{inlineError}</span>
            </div>
          )}
          {inlineNotice && (
            <div className="p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-300 flex items-center gap-2">
              <Check className="w-4 h-4 shrink-0 text-emerald-400" />
              <span>{inlineNotice}</span>
            </div>
          )}

          {/* ==================== MODE 1: DISCOVERY BATCH ==================== */}
          {modalMode === 'discovery' && (
            <>
              <div className="space-y-2.5">
                <label className="text-xs font-semibold text-text-primary flex items-center justify-between">
                  <span>Shorts to Generate</span>
                  <span className="text-[11px] font-normal text-text-muted">
                    {quantityMode === 'ai'
                      ? 'AI Recommended Count'
                      : `${effectiveCount} Short${effectiveCount === 1 ? '' : 's'} Selected`}
                  </span>
                </label>
                <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
                  {[1, 3, 5].map((cnt) => (
                    <button
                      type="button"
                      key={cnt}
                      onClick={() => {
                        setQuantityMode('preset');
                        setSelectedPresetCount(cnt);
                      }}
                      className={`h-10 rounded-lg text-xs font-medium border transition-colors flex items-center justify-center gap-1.5 ${
                        quantityMode === 'preset' && selectedPresetCount === cnt
                          ? 'bg-indigo-500/15 border-indigo-500/50 text-indigo-300'
                          : 'bg-canvas border-border text-text-secondary hover:text-text-primary hover:bg-surface-hover'
                      }`}
                    >
                      {quantityMode === 'preset' && selectedPresetCount === cnt && (
                        <Check className="w-3.5 h-3.5 text-indigo-400" />
                      )}
                      <span>{cnt} Short{cnt > 1 ? 's' : ''}</span>
                    </button>
                  ))}

                  <button
                    type="button"
                    onClick={() => setQuantityMode('ai')}
                    className={`h-10 rounded-lg text-xs font-medium border transition-colors flex items-center justify-center gap-1.5 ${
                      quantityMode === 'ai'
                        ? 'bg-indigo-500/15 border-indigo-500/50 text-indigo-300'
                        : 'bg-canvas border-border text-text-secondary hover:text-text-primary hover:bg-surface-hover'
                    }`}
                  >
                    {quantityMode === 'ai' && <Check className="w-3.5 h-3.5 text-indigo-400" />}
                    <Sparkles className="w-3.5 h-3.5 text-amber-400" />
                    <span>AI Auto</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setQuantityMode('custom')}
                    className={`h-10 rounded-lg text-xs font-medium border transition-colors flex items-center justify-center gap-1.5 ${
                      quantityMode === 'custom'
                        ? 'bg-indigo-500/15 border-indigo-500/50 text-indigo-300'
                        : 'bg-canvas border-border text-text-secondary hover:text-text-primary hover:bg-surface-hover'
                    }`}
                  >
                    {quantityMode === 'custom' && <Check className="w-3.5 h-3.5 text-indigo-400" />}
                    <Sliders className="w-3.5 h-3.5 text-text-muted" />
                    <span>Custom</span>
                  </button>
                </div>

                {quantityMode === 'custom' && (
                  <div className="flex items-center gap-3 p-3 rounded-lg bg-canvas border border-border mt-2">
                    <span className="text-xs text-text-secondary">Custom Clip Quantity:</span>
                    <input
                      type="number"
                      min={1}
                      max={20}
                      value={customCount}
                      onChange={(e) => setCustomCount(parseInt(e.target.value) || 1)}
                      className="w-20 px-2.5 py-1 text-xs rounded-md bg-surface border border-border text-text-primary font-mono tabular-nums"
                    />
                    <span className="text-[11px] text-text-muted">(1 to 20 clips)</span>
                  </div>
                )}
              </div>

              <div className="space-y-2">
                <label className="text-xs font-semibold text-text-primary flex items-center justify-between">
                  <span>Editing Structure</span>
                  <span className="text-[11px] font-normal text-text-muted">
                    {editMode === 'montage' ? 'Gap Removal + Multi-Cut Arc' : 'Single Contiguous Window'}
                  </span>
                </label>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setEditMode('montage')}
                    className={`p-3 rounded-xl border text-left transition-colors ${
                      editMode === 'montage'
                        ? 'bg-indigo-500/15 border-indigo-500/50 text-text-primary'
                        : 'bg-canvas border-border text-text-secondary hover:bg-surface-hover'
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold text-text-primary">Master Edit Montage</span>
                      {editMode === 'montage' && <Check className="w-3.5 h-3.5 text-indigo-400" />}
                    </div>
                    <p className="text-[11px] text-text-muted mt-0.5">
                      Chronological chapter compression &amp; full fight bursts (removes dead gaps).
                    </p>
                  </button>
                  <button
                    type="button"
                    onClick={() => setEditMode('single')}
                    className={`p-3 rounded-xl border text-left transition-colors ${
                      editMode === 'single'
                        ? 'bg-indigo-500/15 border-indigo-500/50 text-text-primary'
                        : 'bg-canvas border-border text-text-secondary hover:bg-surface-hover'
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold text-text-primary">Standard Single Cut (Legacy)</span>
                      {editMode === 'single' && <Check className="w-3.5 h-3.5 text-indigo-400" />}
                    </div>
                    <p className="text-[11px] text-text-muted mt-0.5">
                      Classic continuous cutter extracting one uninterrupted window per Short.
                    </p>
                  </button>
                </div>
              </div>

              <div className="space-y-2.5">
                <label className="text-xs font-semibold text-text-primary flex items-center justify-between">
                  <span>Creative Direction</span>
                  <span className="text-[11px] font-normal text-text-muted">8 Styles Supported</span>
                </label>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  {CREATIVE_DIRECTIONS.map((dir) => {
                    const IconComp = dir.icon;
                    const isSelected = creativeDirection === dir.id;
                    return (
                      <button
                        type="button"
                        key={dir.id}
                        onClick={() => {
                          setCreativeDirection(dir.id);
                          const autoStyle: Record<string, string> = {
                            action: 'action_fight',
                            attitude_edit: 'attitude_sigma',
                            emotional: 'emotional_sad',
                            dramatic: 'cinematic_teal',
                            best_overall: 'natural',
                          };
                          if (autoStyle[dir.id]) setArtisticStyle(autoStyle[dir.id]);
                        }}
                        className={`p-3 rounded-xl border text-left transition-colors flex items-start gap-3 ${
                          isSelected
                            ? 'bg-indigo-500/15 border-indigo-500/50 text-text-primary'
                            : 'bg-canvas border-border text-text-secondary hover:bg-surface-hover hover:text-text-primary'
                        }`}
                      >
                        <div
                          className={`p-2 rounded-lg shrink-0 ${
                            isSelected ? 'bg-indigo-500/20 text-indigo-300' : 'bg-surface border border-border text-text-muted'
                          }`}
                        >
                          <IconComp className="w-4 h-4" />
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center justify-between">
                            <span className="text-xs font-medium text-text-primary">{dir.label}</span>
                            {isSelected && <Check className="w-3.5 h-3.5 text-indigo-400" />}
                          </div>
                          <p className="text-[11px] text-text-muted truncate mt-0.5">{dir.desc}</p>
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="space-y-2.5">
                <label className="text-xs font-semibold text-text-primary flex items-center justify-between">
                  <span>Artistic Visual Look &amp; Pacing</span>
                  <span className="text-[11px] font-normal text-text-muted">Color, Contrast &amp; Cut Rhythm</span>
                </label>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                  {ARTISTIC_STYLES.map((st) => {
                    const isSelected = artisticStyle === st.id;
                    return (
                      <button
                        type="button"
                        key={st.id}
                        onClick={() => setArtisticStyle(st.id)}
                        className={`p-2.5 rounded-lg border text-left transition-colors ${
                          isSelected
                            ? 'bg-indigo-500/15 border-indigo-500/50 text-text-primary'
                            : 'bg-canvas border-border text-text-secondary hover:bg-surface-hover'
                        }`}
                      >
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-medium text-text-primary">{st.label}</span>
                          {isSelected && <Check className="w-3 h-3 text-indigo-400" />}
                        </div>
                        <p className="text-[10px] text-text-muted mt-0.5 line-clamp-1">{st.sub}</p>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="space-y-2.5">
                <label className="text-xs font-semibold text-text-primary">Target Aspect Ratio</label>
                <div className="grid grid-cols-3 gap-2.5">
                  {ASPECT_RATIOS.map((ar) => {
                    const IconComp = ar.icon;
                    const isSelected = aspectRatio === ar.id;
                    return (
                      <button
                        type="button"
                        key={ar.id}
                        onClick={() => setAspectRatio(ar.id)}
                        className={`p-3 rounded-xl border text-center transition-colors flex flex-col items-center gap-1.5 ${
                          isSelected
                            ? 'bg-indigo-500/15 border-indigo-500/50 text-text-primary'
                            : 'bg-canvas border-border text-text-secondary hover:bg-surface-hover hover:text-text-primary'
                        }`}
                      >
                        <IconComp className={`w-5 h-5 ${isSelected ? 'text-indigo-400' : 'text-text-muted'}`} />
                        <span className="text-xs font-medium text-text-primary">{ar.label}</span>
                        <span className="text-[10px] text-text-muted">{ar.sub}</span>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="space-y-2.5">
                <label className="text-xs font-semibold text-text-primary">Duration Preference</label>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                  {DURATION_PREFERENCES.map((dp) => {
                    const isSelected = durationPref === dp.id;
                    return (
                      <button
                        type="button"
                        key={dp.id}
                        onClick={() => setDurationPref(dp.id)}
                        className={`p-2.5 rounded-lg border text-left transition-colors ${
                          isSelected
                            ? 'bg-indigo-500/15 border-indigo-500/50 text-text-primary'
                            : 'bg-canvas border-border text-text-secondary hover:bg-surface-hover hover:text-text-primary'
                        }`}
                      >
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-medium text-text-primary">{dp.label}</span>
                          {isSelected && <Check className="w-3 h-3 text-indigo-400" />}
                        </div>
                        <p className="text-[10px] text-text-muted mt-0.5">{dp.desc}</p>
                      </button>
                    );
                  })}
                </div>

                {durationPref === 'custom' && (
                  <div className="grid grid-cols-2 gap-3 p-3 rounded-lg bg-canvas border border-border mt-2">
                    <div>
                      <span className="text-[11px] text-text-muted block mb-1">Min Duration (seconds)</span>
                      <input
                        type="number"
                        min={5}
                        max={120}
                        value={minDurationSec}
                        onChange={(e) => setMinDurationSec(parseFloat(e.target.value) || 10)}
                        className="w-full px-2.5 py-1 text-xs rounded-md bg-surface border border-border text-text-primary font-mono"
                      />
                    </div>
                    <div>
                      <span className="text-[11px] text-text-muted block mb-1">Max Duration (seconds)</span>
                      <input
                        type="number"
                        min={10}
                        max={180}
                        value={maxDurationSec}
                        onChange={(e) => setMaxDurationSec(parseFloat(e.target.value) || 60)}
                        className="w-full px-2.5 py-1 text-xs rounded-md bg-surface border border-border text-text-primary font-mono"
                      />
                    </div>
                  </div>
                )}
              </div>

              <div className="border border-border rounded-xl overflow-hidden bg-canvas">
                <button
                  type="button"
                  onClick={() => setShowAdvanced(!showAdvanced)}
                  className="w-full px-4 py-3 flex items-center justify-between text-xs font-medium text-text-secondary hover:text-text-primary transition-colors"
                >
                  <div className="flex items-center gap-2">
                    <Sliders className="w-3.5 h-3.5 text-text-muted" />
                    <span>Advanced Subject Tracking &amp; Novelty Settings</span>
                  </div>
                  {showAdvanced ? (
                    <ChevronUp className="w-4 h-4 text-text-muted" />
                  ) : (
                    <ChevronDown className="w-4 h-4 text-text-muted" />
                  )}
                </button>

                {showAdvanced && (
                  <div className="p-4 pt-3 border-t border-border space-y-4 bg-surface text-xs">
                    <div>
                      <label className="text-[11px] font-semibold text-text-primary block mb-1.5">
                        Non-Repeating Novelty Policy
                      </label>
                      <div className="grid grid-cols-3 gap-2">
                        {[
                          { id: 'strict', label: 'Strict', sub: 'Zero overlap' },
                          { id: 'balanced', label: 'Balanced', sub: '<25% overlap' },
                          { id: 'relaxed', label: 'Relaxed', sub: 'Highest score' },
                        ].map((mode) => (
                          <button
                            type="button"
                            key={mode.id}
                            onClick={() => setNoveltyMode(mode.id)}
                            className={`p-2 rounded-lg border text-left transition-colors ${
                              noveltyMode === mode.id
                                ? 'bg-indigo-500/15 border-indigo-500/50 text-text-primary'
                                : 'bg-canvas border-border text-text-secondary hover:bg-surface-hover'
                            }`}
                          >
                            <span className="font-medium text-text-primary block">{mode.label}</span>
                            <span className="text-[10px] text-text-muted">{mode.sub}</span>
                          </button>
                        ))}
                      </div>
                    </div>

                    {editMode === 'montage' && (
                      <div>
                        <label className="text-[11px] font-semibold text-text-primary block mb-1.5">
                          Story &amp; Montage Sequencing
                        </label>
                        <div className="grid grid-cols-2 gap-2">
                          {[
                            { id: 'auto', label: 'Chronological Chapter', desc: 'Forward-flowing local story (default)' },
                            { id: 'storyline', label: 'Dialogue Storyline', desc: 'Character & dialogue continuity' },
                            { id: 'thematic', label: 'Cross-Episode Theme', desc: 'Connects matching moments across episode' },
                            { id: 'teaser_hook', label: 'Teaser Hook First', desc: 'Places climax hook at 0s before buildup' },
                          ].map((sm) => (
                            <button
                              type="button"
                              key={sm.id}
                              onClick={() => setStoryMode(sm.id as any)}
                              className={`p-2 rounded-lg border text-left transition-colors ${
                                storyMode === sm.id
                                  ? 'bg-indigo-500/15 border-indigo-500/50 text-text-primary'
                                  : 'bg-canvas border-border text-text-secondary hover:bg-surface-hover'
                              }`}
                            >
                              <span className="font-medium text-text-primary block">{sm.label}</span>
                              <span className="text-[10px] text-text-muted">{sm.desc}</span>
                            </button>
                          ))}
                        </div>
                      </div>
                    )}

                    <div>
                      <label className="text-[11px] font-semibold text-text-primary block mb-1.5">
                        Subject Tracking Mode
                      </label>
                      <div className="grid grid-cols-2 gap-2">
                        {[
                          { id: 'saliency', label: 'Intelligent Saliency', desc: 'Visual attention weights' },
                          { id: 'center', label: 'Fixed Center Crop', desc: 'Standard geometric crop' },
                          { id: 'multi_subject', label: 'Multi-Subject Union', desc: 'Keep all subjects in frame' },
                          { id: 'speaker', label: 'Speaker Focused (Experimental)', desc: 'Speech-presence heuristic fallback' },
                        ].map((trk) => (
                          <button
                            type="button"
                            key={trk.id}
                            onClick={() => setTrackingMode(trk.id)}
                            className={`p-2 rounded-lg border text-left transition-colors ${
                              trackingMode === trk.id
                                ? 'bg-indigo-500/15 border-indigo-500/50 text-text-primary'
                                : 'bg-canvas border-border text-text-secondary hover:bg-surface-hover'
                            }`}
                          >
                            <span className="font-medium text-text-primary block">{trk.label}</span>
                            <span className="text-[10px] text-text-muted">{trk.desc}</span>
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </>
          )}

          {/* ==================== MODE 2: 33 CREATIVE STYLES ==================== */}
          {modalMode === 'creative_style' && (
            <div className="space-y-4">
              {catalogLoading ? (
                <div className="py-10 flex items-center justify-center gap-2 text-xs text-text-secondary">
                  <Loader2 className="w-4 h-4 animate-spin text-indigo-400" />
                  <span>Loading 33 creative styles...</span>
                </div>
              ) : (
                <>
                  {/* Search Styles & Keywords */}
                  <div className="relative">
                    <Search className="w-3.5 h-3.5 text-text-muted absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                    <input
                      type="text"
                      value={styleSearch}
                      onChange={(e) => setStyleSearch(e.target.value)}
                      placeholder="Search styles or keywords: montage, phonk, AMV, velocity, fight, sad, love, avatar..."
                      className="w-full h-9 pl-9 pr-8 rounded-lg bg-canvas border border-border text-xs text-text-primary placeholder:text-text-muted focus:outline-none focus:border-indigo-500"
                      data-testid="modal-style-search"
                    />
                    {styleSearch && (
                      <button
                        type="button"
                        onClick={() => setStyleSearch('')}
                        aria-label="Clear style search"
                        className="absolute right-2.5 top-1/2 -translate-y-1/2 text-text-muted hover:text-text-primary"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 border-b border-border pb-3">
                    {CATEGORY_TABS.map((cat) => (
                      <button
                        key={cat.id}
                        type="button"
                        onClick={() => setCategoryFilter(cat.id)}
                        className={`h-7 px-2.5 rounded-lg text-xs border transition-colors ${
                          categoryFilter === cat.id
                            ? 'bg-indigo-500/15 border-indigo-500/50 text-indigo-200 font-medium'
                            : 'bg-canvas border-border text-text-secondary hover:text-text-primary'
                        }`}
                      >
                        {cat.label}
                      </button>
                    ))}
                  </div>

                  {filteredStyles.length === 0 ? (
                    <div className="py-6 text-center text-xs text-text-muted bg-canvas rounded-xl border border-border space-y-2">
                      <p>No styles matched "{styleSearch}".</p>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() => {
                          setPromptText(styleSearch.trim());
                          setModalMode('custom_prompt');
                        }}
                      >
                        Use as Custom Prompt
                      </Button>
                    </div>
                  ) : (
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5 max-h-72 overflow-y-auto pr-1 pt-1">
                      {filteredStyles.map((spec, idx) => {
                        const active = spec.id === selectedStyleId;
                        const info = STYLE_CREATOR_GUIDE[spec.id];
                        return (
                          <div
                            key={spec.id}
                            className={`relative p-2 rounded-xl border text-left transition-colors ${
                              active
                                ? 'bg-indigo-500/15 border-indigo-500/70 ring-1 ring-indigo-500/25'
                                : 'bg-canvas border-border hover:bg-surface-hover hover:border-border-focus/60'
                            }`}
                          >
                            <Tooltip
                              content={info?.shortTag ? `${info.shortTag} — ${spec.description}` : spec.description}
                              side={idx < 3 ? 'bottom' : 'top'}
                              className="w-full"
                            >
                              <button
                                type="button"
                                onClick={() => {
                                  setSelectedStyleId(spec.id);
                                  setSelectedModifiers([]);
                                }}
                                className="w-full text-left space-y-1.5"
                              >
                                <StylePreviewThumb style={spec} active={active} />
                                <div className="flex items-center justify-between gap-2 px-0.5 pr-6">
                                  <span className="flex items-center gap-1.5 text-xs font-semibold text-text-primary truncate">
                                    <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${CATEGORY_DOT_COLORS[spec.category] || 'bg-indigo-400'}`} />
                                    <span className="truncate">{spec.name}</span>
                                  </span>
                                </div>
                              </button>
                            </Tooltip>
                            <Tooltip content={`Details & prompt guide for ${spec.name}`} side="left">
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setInfoStyleId((prev) => (prev === spec.id ? null : spec.id));
                                }}
                                aria-label={`Details for ${spec.name}`}
                                data-testid={`style-info-btn-${spec.id}`}
                                className={`absolute bottom-2 right-2 p-1 rounded-md border transition-colors ${
                                  infoStyleId === spec.id
                                    ? 'bg-indigo-500/25 border-indigo-400/60 text-indigo-700 dark:text-indigo-200'
                                    : 'bg-surface border-border text-text-muted hover:text-text-primary hover:border-indigo-500/50'
                                }`}
                              >
                                <Info className="w-3 h-3" />
                              </button>
                            </Tooltip>
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {inspectedStyle && (() => {
                    const info = STYLE_CREATOR_GUIDE[inspectedStyle.id];
                    return (
                      <div
                        className="p-3.5 rounded-xl bg-canvas border border-indigo-500/40 space-y-2 text-xs"
                        data-testid="style-info-drawer"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="space-y-0.5">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-semibold text-text-primary">
                                #{inspectedStyle.number} {inspectedStyle.name}
                              </span>
                              <Badge variant="info">{info?.editType || 'Multi-clip edit'}</Badge>
                              {inspectedStyle.requires_music && <Badge variant="default">Uses Music</Badge>}
                              {inspectedStyle.requires_tts && <Badge variant="default">AI Voiceover</Badge>}
                              {inspectedStyle.requires_avatar && <Badge variant="default">Corner Avatar</Badge>}
                            </div>
                            <p className="text-[11px] text-text-secondary">{inspectedStyle.description}</p>
                          </div>
                          <button
                            type="button"
                            onClick={() => setInfoStyleId(null)}
                            aria-label="Close style details"
                            className="p-1 rounded text-text-muted hover:text-text-primary"
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </div>

                        {info && (
                          <>
                            <p className="text-[11px] text-text-secondary">
                              <span className="font-medium text-text-primary">Best for:</span> {info.bestFor}
                            </p>
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="text-[11px] text-text-muted">Prompt keywords:</span>
                              {info.keywords.map((kw) => (
                                <button
                                  key={kw}
                                  type="button"
                                  onClick={() => setStyleSearch(kw)}
                                  className="px-2 py-0.5 rounded-md bg-surface border border-border text-[10px] font-mono text-indigo-300 hover:border-indigo-400"
                                >
                                  {kw}
                                </button>
                              ))}
                            </div>
                            <div className="flex flex-wrap items-center justify-between gap-2 pt-1.5 border-t border-border">
                              <span className="text-[11px] text-text-muted truncate flex-1">
                                Sample: <span className="text-text-secondary">"{info.samplePrompt}"</span>
                              </span>
                              <Button
                                type="button"
                                size="sm"
                                variant="secondary"
                                onClick={() => {
                                  setPromptText(info.samplePrompt);
                                  setModalMode('custom_prompt');
                                  setInfoStyleId(null);
                                }}
                              >
                                Try Sample Prompt
                              </Button>
                            </div>
                          </>
                        )}
                      </div>
                    );
                  })()}

                  {modifierSpecs.length > 0 && (
                    <div className="space-y-1.5 pt-2 border-t border-border">
                      <span className="text-xs font-medium text-text-secondary flex items-center gap-1.5">
                        <Layers className="w-3.5 h-3.5 text-indigo-400" />
                        Compatible stackable modifiers
                      </span>
                      <div className="flex flex-wrap gap-1.5">
                        {modifierSpecs.map((m) => {
                          const on = selectedModifiers.includes(m.id);
                          return (
                            <button
                              key={m.id}
                              type="button"
                              onClick={() => handleToggleModifier(m.id)}
                              className={`h-7 px-2.5 rounded-lg border text-xs transition-colors ${
                                on
                                  ? 'bg-indigo-500/20 border-indigo-500/50 text-indigo-200'
                                  : 'bg-canvas border-border text-text-secondary hover:text-text-primary'
                              }`}
                            >
                              + {m.name}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {/* Conditional Auto-Show Card: #14 AI Avatar Presenter / Face Commentary */}
                  {currentStyleSpec?.requires_avatar && (
                    <div
                      className="p-4 rounded-xl bg-canvas border border-indigo-500/45 space-y-3 text-xs"
                      data-testid="conditional-avatar-card"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2.5">
                        <div className="flex items-center gap-2">
                          <div className="w-7 h-7 rounded-lg bg-indigo-500/15 border border-indigo-500/35 flex items-center justify-center text-indigo-300 shrink-0">
                            <User className="w-3.5 h-3.5" />
                          </div>
                          <div>
                            <h4 className="font-semibold text-text-primary">
                              Avatar Presenter &amp; Face Commentary Setup
                            </h4>
                            <p className="text-[11px] text-text-secondary">
                              {avatarEnabled
                                ? 'Locked corner/split presenter identity & balanced B-roll audio.'
                                : 'Avatar face is OFF — full-frame B-roll + grounded voiceover & original audio.'}
                            </p>
                          </div>
                        </div>
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            data-testid="toggle-avatar-enabled"
                            aria-pressed={avatarEnabled}
                            onClick={() => setAvatarEnabled((prev) => !prev)}
                            className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors cursor-pointer ${
                              avatarEnabled
                                ? 'bg-indigo-500/20 border-indigo-400/60 text-indigo-200 hover:bg-indigo-500/30'
                                : 'bg-surface border-border text-text-secondary hover:text-text-primary'
                            }`}
                          >
                            {avatarEnabled ? 'AI Avatar: ON' : 'AI Avatar: OFF (Voice Only)'}
                          </button>
                          <Badge variant={avatarEnabled ? 'info' : 'default'}>
                            {avatarEnabled ? 'Identity Locked' : 'Full-Frame B-Roll'}
                          </Badge>
                        </div>
                      </div>

                      {!avatarEnabled && (
                        <div
                          className="px-3 py-2 rounded-lg bg-surface border border-border text-[11px] text-text-secondary"
                          data-testid="avatar-disabled-notice"
                        >
                          Presenter overlay is disabled. Your video will keep clean full-frame B-roll, expressive AI voiceover, balanced original video audio, and any selected music.
                        </div>
                      )}

                      {avatarEnabled && (
                        <>
                          {/* Presenter Source Tiers (Live CPU Photo Rig, Modular 3D & Locked Profile Selector) */}
                          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                        <div className="p-2.5 rounded-lg bg-indigo-500/15 border border-indigo-500/50 space-y-0.5">
                          <div className="flex items-center justify-between gap-1">
                            <span className="font-medium text-text-primary">Built-in 2D Host</span>
                            <span className="text-[10px] font-mono text-emerald-300">Ready</span>
                          </div>
                          <p className="text-[10px] text-text-secondary">Local CPU lip-sync (Alex / Maya / Nova)</p>
                        </div>
                        <div className="p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/35 space-y-0.5">
                          <div className="flex items-center justify-between gap-1">
                            <span className="font-medium text-text-primary">My Face Photo</span>
                            <span className="text-[10px] font-mono text-emerald-300">CPU Ready</span>
                          </div>
                          <p className="text-[10px] text-text-secondary">Exact SHA-256 locked photo rig</p>
                        </div>
                        {AVATAR_3D_MODULE_ENABLED ? (
                          <button
                            type="button"
                            onClick={() => setUse3dPreview((v) => !v)}
                            className={`text-left p-2.5 rounded-lg border space-y-0.5 transition-colors ${
                              use3dPreview
                                ? 'bg-indigo-500/20 border-indigo-400'
                                : 'bg-surface border-border hover:border-indigo-500/40'
                            }`}
                          >
                            <div className="flex items-center justify-between gap-1">
                              <span className="font-medium text-text-primary">3D Avatar (Modular)</span>
                              <span className="text-[10px] font-mono text-indigo-300">
                                {use3dPreview ? 'Open' : 'Plug-in'}
                              </span>
                            </div>
                            <p className="text-[10px] text-text-secondary">Three.js preview, gestures &amp; reactions</p>
                          </button>
                        ) : (
                          <div
                            className="p-2.5 rounded-lg bg-surface border border-border opacity-75 space-y-0.5"
                            title="Requires NVIDIA GPU (>=8 GB VRAM) or BYO Cloud API"
                          >
                            <div className="flex items-center justify-between gap-1">
                              <span className="font-medium text-text-secondary">AI Motion / Clone</span>
                              <span className="text-[10px] font-mono text-text-muted">GPU / API</span>
                            </div>
                            <p className="text-[10px] text-text-muted">Optional slot — off by default</p>
                          </div>
                        )}
                      </div>

                      {AVATAR_3D_MODULE_ENABLED && use3dPreview && (
                        <Avatar3DPickerCard
                          selectedPresetId={avatar3dPresetId}
                          onSelectPreset={setAvatar3dPresetId}
                          mood={avatar3dMood}
                          onChangeMood={setAvatar3dMood}
                          silentObserver={avatar3dSilent}
                          onToggleSilentObserver={setAvatar3dSilent}
                        />
                      )}

                      {/* Locked Custom Presenter Profile Picker + Upload Exact Photo */}
                      <div className="p-2.5 rounded-lg bg-surface border border-border space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <label className="flex items-center gap-2 text-[11px] text-text-secondary cursor-pointer">
                            <input
                              type="checkbox"
                              checked={photoConsent}
                              onChange={(e) => setPhotoConsent(e.target.checked)}
                              className="accent-indigo-500"
                            />
                            <span>I confirm permission to use this face photo</span>
                          </label>
                          <input
                            ref={photoInputRef}
                            type="file"
                            accept=".png,.jpg,.jpeg,.webp"
                            className="hidden"
                            onChange={async (e) => {
                              const file = e.target.files?.[0];
                              e.target.value = '';
                              if (!file) return;
                              if (!photoConsent) {
                                setInlineError('Confirm photo permission before uploading a face photo.');
                                return;
                              }
                              setPhotoBusy(true);
                              setInlineError(null);
                              try {
                                const created = await createPresenterProfile({
                                  project_id: projectId || null,
                                  name: file.name.replace(/\.[^.]+$/, '') || 'Custom Presenter',
                                  source_type: 'reference_photo',
                                  provider_id: 'cpu_photo_rig',
                                  default_layout: presenterLayout,
                                  linked_voice_profile_id: selectedVoiceProfileId || null,
                                  consent_confirmed: true,
                                });
                                const uploaded = await uploadPresenterReferenceImage(created.id, file, true);
                                setPresenterProfiles((prev) => [uploaded.profile, ...prev]);
                                setSelectedPresenterProfileId(uploaded.profile.id);
                                setInlineNotice(
                                  `Locked exact face photo '${uploaded.profile.name}' (SHA-256 ${uploaded.profile.reference_image_sha256?.slice(0, 8)}).`
                                );
                              } catch (err: any) {
                                setInlineError(err?.message || 'Face photo upload failed.');
                              } finally {
                                setPhotoBusy(false);
                              }
                            }}
                          />
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            disabled={photoBusy}
                            onClick={() => photoInputRef.current?.click()}
                          >
                            {photoBusy ? 'Locking photo...' : 'Upload Face Photo'}
                          </Button>
                        </div>

                        {presenterProfiles.length > 0 && (() => {
                          const activeProfile = presenterProfiles.find((p) => p.id === selectedPresenterProfileId) || null;
                          return (
                            <div className="space-y-2">
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="text-text-secondary">Locked presenter profile</span>
                                <span
                                  data-testid="presenter-active-mode-pill"
                                  className={`px-2 py-0.5 rounded-full border text-[10px] font-medium ${
                                    activeProfile
                                      ? 'bg-indigo-500/15 border-indigo-500/40 text-indigo-200'
                                      : 'bg-emerald-500/15 border-emerald-500/40 text-emerald-200'
                                  }`}
                                >
                                  {activeProfile ? `Using Custom Photo: ${activeProfile.name}` : 'Using Built-in 2D Host'}
                                </span>
                              </div>
                              <select
                                value={selectedPresenterProfileId}
                                onChange={(e) => {
                                  setSelectedPresenterProfileId(e.target.value);
                                  setConfirmDeleteProfileId(null);
                                }}
                                className="w-full h-8 rounded-lg bg-canvas border border-border px-2.5 text-xs text-text-primary"
                                data-testid="conditional-profile-select"
                              >
                                <option value="">Use Built-in 2D Host below</option>
                                {presenterProfiles.map((pr) => (
                                  <option key={pr.id} value={pr.id}>
                                    {pr.name} ({pr.provider_id === 'cpu_photo_rig' ? 'Exact Photo' : '2D Host'})
                                  </option>
                                ))}
                              </select>

                              {activeProfile && (
                                <div className="p-2 rounded-lg bg-canvas border border-border flex flex-wrap items-center justify-between gap-2.5">
                                  <div className="flex items-center gap-2.5 min-w-0">
                                    {activeProfile.reference_image_url || activeProfile.reference_image_sha256 ? (
                                      <img
                                        src={getPresenterReferenceImageUrl(activeProfile.id)}
                                        alt={`Uploaded presenter ${activeProfile.name}`}
                                        data-testid="presenter-photo-preview"
                                        className="w-11 h-11 rounded-lg object-cover border border-border shrink-0 bg-surface"
                                      />
                                    ) : (
                                      <div className="w-11 h-11 rounded-lg border border-border bg-surface flex items-center justify-center text-[10px] text-text-muted shrink-0">
                                        2D
                                      </div>
                                    )}
                                    <div className="min-w-0">
                                      <p className="text-[11px] font-medium text-text-primary truncate">
                                        {activeProfile.name}
                                      </p>
                                      <p className="text-[10px] font-mono text-text-muted truncate">
                                        {activeProfile.reference_image_sha256
                                          ? `SHA-256 ${activeProfile.reference_image_sha256.slice(0, 8)}`
                                          : activeProfile.provider_id}
                                      </p>
                                    </div>
                                  </div>
                                  <div className="flex items-center gap-1.5">
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setSelectedPresenterProfileId('');
                                        setConfirmDeleteProfileId(null);
                                      }}
                                      className="h-7 px-2 rounded-md border border-border bg-surface text-[10px] text-text-secondary hover:text-text-primary"
                                    >
                                      Use Built-in Host
                                    </button>
                                    {confirmDeleteProfileId === activeProfile.id ? (
                                      <>
                                        <button
                                          type="button"
                                          disabled={deletingProfile}
                                          onClick={async () => {
                                            setDeletingProfile(true);
                                            setInlineError(null);
                                            try {
                                              await deletePresenterProfile(activeProfile.id);
                                              setPresenterProfiles((prev) =>
                                                prev.filter((p) => p.id !== activeProfile.id)
                                              );
                                              setSelectedPresenterProfileId('');
                                              setConfirmDeleteProfileId(null);
                                              setInlineNotice(
                                                `Deleted custom presenter '${activeProfile.name}'. Switched back to Built-in 2D Host.`
                                              );
                                            } catch (err: any) {
                                              setInlineError(err?.message || 'Could not delete presenter profile.');
                                            } finally {
                                              setDeletingProfile(false);
                                            }
                                          }}
                                          className="h-7 px-2 rounded-md bg-red-600 hover:bg-red-500 text-white text-[10px] font-medium"
                                        >
                                          {deletingProfile ? 'Deleting...' : 'Confirm Delete'}
                                        </button>
                                        <button
                                          type="button"
                                          onClick={() => setConfirmDeleteProfileId(null)}
                                          className="h-7 px-2 rounded-md border border-border bg-surface text-[10px] text-text-secondary"
                                        >
                                          Cancel
                                        </button>
                                      </>
                                    ) : (
                                      <button
                                        type="button"
                                        onClick={() => setConfirmDeleteProfileId(activeProfile.id)}
                                        className="h-7 px-2 rounded-md border border-red-500/40 bg-red-500/10 hover:bg-red-500/20 text-red-300 text-[10px] font-medium"
                                      >
                                        Delete Photo
                                      </button>
                                    )}
                                  </div>
                                </div>
                              )}
                            </div>
                          );
                        })()}
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                        <label className="space-y-1">
                          <span className="text-text-secondary flex items-center justify-between gap-1">
                            <span>Presenter host</span>
                            {kokoroReady !== null && (
                              <span
                                data-testid="voice-engine-status-pill"
                                className={`px-1.5 py-0.5 rounded text-[9px] font-medium border ${
                                  kokoroReady
                                    ? 'bg-emerald-500/15 border-emerald-500/35 text-emerald-300'
                                    : 'bg-amber-500/15 border-amber-500/35 text-amber-300'
                                }`}
                              >
                                {kokoroReady ? 'Kokoro Neural' : 'SAPI Fallback'}
                              </span>
                            )}
                          </span>
                          <select
                            value={presenterId}
                            onChange={(e) => setPresenterId(e.target.value)}
                            className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-xs text-text-primary"
                            data-testid="conditional-presenter-select"
                          >
                            {presenterPresets.length > 0 ? (
                              presenterPresets.map((ap) => (
                                <option key={ap.presenter_id} value={ap.presenter_id}>
                                  {formatPresenterOptionLabel(ap, kokoroReady)}
                                </option>
                              ))
                            ) : (
                              <>
                                <option value="alex_studio">
                                  {formatPresenterOptionLabel(
                                    { presenter_id: 'alex_studio', name: 'Alex', role: 'Studio Host', gender: 'male' },
                                    kokoroReady
                                  )}
                                </option>
                                <option value="maya_creator">
                                  {formatPresenterOptionLabel(
                                    { presenter_id: 'maya_creator', name: 'Maya', role: 'Tech & Explainer', gender: 'female' },
                                    kokoroReady
                                  )}
                                </option>
                                <option value="nova_cyber">
                                  {formatPresenterOptionLabel(
                                    { presenter_id: 'nova_cyber', name: 'Nova', role: 'Synthetic Stylized', gender: 'female' },
                                    kokoroReady
                                  )}
                                </option>
                              </>
                            )}
                          </select>
                        </label>
                        <div className="space-y-1">
                          <span className="text-text-secondary block">Corner / frame layout</span>
                          <div className="flex flex-wrap items-center gap-1 mb-1">
                            {[
                              { id: 'pip_br', label: 'Bottom-right corner PiP' },
                              { id: 'pip_bl', label: 'Bottom-left corner PiP' },
                              { id: 'pip_tr', label: 'Top-right corner PiP' },
                              { id: 'pip_tl', label: 'Top-left corner PiP' },
                              { id: 'split_50_50', label: '50/50 vertical split' },
                              { id: 'side_by_side', label: 'Side by side' },
                              { id: 'fullscreen', label: 'Fullscreen presenter' },
                            ].map((opt) => (
                              <Tooltip key={opt.id} content={opt.label} side="top">
                                <button
                                  type="button"
                                  onClick={() => setPresenterLayout(opt.id)}
                                  aria-label={opt.label}
                                  className={`p-1 rounded-md border transition-colors ${
                                    presenterLayout === opt.id
                                      ? 'bg-indigo-500/15 border-indigo-500/60 text-indigo-700 dark:text-indigo-300'
                                      : 'bg-surface border-border text-text-muted hover:text-text-primary'
                                  }`}
                                >
                                  <LayoutMiniDiagram layout={opt.id} />
                                </button>
                              </Tooltip>
                            ))}
                          </div>
                          <select
                            value={presenterLayout}
                            onChange={(e) => setPresenterLayout(e.target.value)}
                            className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-xs text-text-primary"
                            data-testid="conditional-layout-select"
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
                        </div>
                        <label className="space-y-1">
                          <span className="text-text-secondary block">Voice delivery</span>
                          <select
                            value={deliveryStyle}
                            onChange={(e) => setDeliveryStyle(e.target.value)}
                            className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-xs text-text-primary"
                          >
                            <option value="storytelling">Storytelling</option>
                            <option value="dramatic">Dramatic</option>
                            <option value="conversational">Conversational</option>
                            <option value="explanatory">Explanatory</option>
                            <option value="hype">Energetic</option>
                          </select>
                        </label>
                      </div>
                        </>
                      )}

                      {!avatarEnabled && (
                        <label className="space-y-1 block max-w-[220px]">
                          <span className="text-text-secondary block">Voice delivery</span>
                          <select
                            value={deliveryStyle}
                            onChange={(e) => setDeliveryStyle(e.target.value)}
                            className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-xs text-text-primary"
                          >
                            <option value="storytelling">Storytelling</option>
                            <option value="dramatic">Dramatic</option>
                            <option value="conversational">Conversational</option>
                            <option value="explanatory">Explanatory</option>
                            <option value="hype">Energetic</option>
                          </select>
                        </label>
                      )}

                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                        <label className="space-y-1">
                          <span className="text-text-secondary block">Language</span>
                          <select
                            value={voiceLanguage}
                            onChange={(e) => {
                              const nextLang = e.target.value as 'hi' | 'en' | 'all';
                              setVoiceLanguage(nextLang);
                              setSelectedTtsVoiceId('');
                            }}
                            data-testid="modal-voice-language-select"
                            className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-xs text-text-primary"
                          >
                            <option value="hi">Hindi (Default · {edgeReady ? '7 HD + 4 Offline' : '4 Offline'})</option>
                            <option value="en">English ({edgeReady ? '8 HD + 13 Offline' : '13 Offline'})</option>
                            <option value="all">All Languages ({edgeReady ? '10 HD + 17 Offline' : '17 Offline'})</option>
                          </select>
                        </label>

                        <label className="space-y-1 sm:col-span-2">
                          <span className="text-text-secondary flex items-center justify-between gap-2">
                            <span>Neural voice</span>
                            <span className="text-[10px] font-mono text-text-muted">
                              {edgeReady ? 'Edge HD + Kokoro Fallback' : 'Kokoro Offline'}
                            </span>
                          </span>
                          <select
                            value={selectedTtsVoiceId}
                            onChange={(e) => setSelectedTtsVoiceId(e.target.value)}
                            data-testid="modal-voice-select"
                            className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-xs text-text-primary"
                          >
                            <option value="">
                              {voiceLanguage === 'hi'
                                ? edgeReady
                                  ? 'Auto-match HD Hindi voice (Swara / Madhur)'
                                  : 'Auto-match Hindi voice (default)'
                                : 'Auto-match presenter host'}
                            </option>
                            {edgeReady && (voiceLanguage === 'hi' || voiceLanguage === 'all') && (
                              <>
                                <optgroup label={`Hindi & Hinglish HD — Female (${edgeHindiFemale.length})`}>
                                  {edgeHindiFemale.map((v) => (
                                    <option key={v.voice_id} value={v.voice_id}>
                                      {v.display_name}
                                    </option>
                                  ))}
                                </optgroup>
                                <optgroup label={`Hindi & Hinglish HD — Male (${edgeHindiMale.length})`}>
                                  {edgeHindiMale.map((v) => (
                                    <option key={v.voice_id} value={v.voice_id}>
                                      {v.display_name}
                                    </option>
                                  ))}
                                </optgroup>
                              </>
                            )}
                            {edgeReady && (voiceLanguage === 'en' || voiceLanguage === 'all') && (
                              <>
                                <optgroup label={`Indian English HD (${edgeIndianEnglish.length})`}>
                                  {edgeIndianEnglish.map((v) => (
                                    <option key={v.voice_id} value={v.voice_id}>
                                      {v.display_name}
                                    </option>
                                  ))}
                                </optgroup>
                                {voiceLanguage === 'en' && (
                                  <optgroup label={`Multilingual HD — Hindi & EN (${edgeMultilingual.length})`}>
                                    {edgeMultilingual.map((v) => (
                                      <option key={v.voice_id} value={v.voice_id}>
                                        {v.display_name}
                                      </option>
                                    ))}
                                  </optgroup>
                                )}
                              </>
                            )}
                            {(voiceLanguage === 'hi' || voiceLanguage === 'all') && hindiFemaleKokoroVoices.length > 0 && (
                              <optgroup label={`Hindi Offline Fallback — Female (${hindiFemaleKokoroVoices.length})`}>
                                {hindiFemaleKokoroVoices.map((v) => (
                                  <option key={v.voice_id} value={v.voice_id}>
                                    {v.display_name} — Offline
                                  </option>
                                ))}
                              </optgroup>
                            )}
                            {(voiceLanguage === 'hi' || voiceLanguage === 'all') && hindiMaleKokoroVoices.length > 0 && (
                              <optgroup label={`Hindi Offline Fallback — Male (${hindiMaleKokoroVoices.length})`}>
                                {hindiMaleKokoroVoices.map((v) => (
                                  <option key={v.voice_id} value={v.voice_id}>
                                    {v.display_name} — Offline
                                  </option>
                                ))}
                              </optgroup>
                            )}
                            {(voiceLanguage === 'en' || voiceLanguage === 'all') && (
                              <optgroup label={`English Offline — Female (${femaleKokoroVoices.length})`}>
                                {femaleKokoroVoices.map((v) => (
                                  <option key={v.voice_id} value={v.voice_id}>
                                    {v.display_name} — {v.language}
                                  </option>
                                ))}
                              </optgroup>
                            )}
                            {(voiceLanguage === 'en' || voiceLanguage === 'all') && (
                              <optgroup label={`English Offline — Male (${maleKokoroVoices.length})`}>
                                {maleKokoroVoices.map((v) => (
                                  <option key={v.voice_id} value={v.voice_id}>
                                    {v.display_name} — {v.language}
                                  </option>
                                ))}
                              </optgroup>
                            )}
                          </select>
                        </label>
                      </div>

                      <label className="space-y-1 block">
                        <span className="text-text-secondary block">Commentary script</span>
                        <textarea
                          rows={2}
                          value={scriptText}
                          onChange={(e) => setScriptText(e.target.value)}
                          placeholder="Leave blank to auto-generate commentary script from analyzed scenes..."
                          className="w-full rounded-lg bg-surface border border-border p-2 text-xs text-text-primary resize-none"
                        />
                      </label>

                      <div className="flex flex-wrap items-center gap-2 pt-0.5">
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          disabled={voicePreviewBusy}
                          isLoading={voicePreviewBusy}
                          onClick={() => void handlePreviewVoice()}
                          data-testid="modal-preview-voice-btn"
                          leftIcon={<Volume2 className="w-3.5 h-3.5" />}
                        >
                          {voicePreviewBusy ? 'Generating preview...' : 'Preview Voice'}
                        </Button>
                        {voicePreviewUrl && (
                          <audio
                            ref={voicePreviewAudioRef}
                            src={voicePreviewUrl}
                            controls
                            className="h-8 flex-1 min-w-[200px]"
                            data-testid="modal-voice-preview-audio"
                          />
                        )}
                      </div>
                      {voicePreviewError && (
                        <p className="text-[11px] text-red-700 dark:text-red-300">{voicePreviewError}</p>
                      )}
                    </div>
                  )}

                  {/* Conditional Auto-Show Card: #13 AI Voice Commentary */}
                  {currentStyleSpec?.requires_tts && !currentStyleSpec?.requires_avatar && (
                    <div
                      className="p-4 rounded-xl bg-canvas border border-sky-500/40 space-y-3 text-xs"
                      data-testid="conditional-voice-card"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2.5">
                        <div className="flex items-center gap-2">
                          <div className="w-7 h-7 rounded-lg bg-sky-500/15 border border-sky-500/35 flex items-center justify-center text-sky-300 shrink-0">
                            <Mic className="w-3.5 h-3.5" />
                          </div>
                          <div>
                            <h4 className="font-semibold text-text-primary">
                              AI Voice &amp; Script Commentary Setup
                            </h4>
                            <p className="text-[11px] text-text-secondary">
                              Local offline narration with automatic music ducking (shown only for voice styles).
                            </p>
                          </div>
                        </div>
                        <span className="text-[10px] font-mono text-emerald-300 px-2 py-0.5 rounded bg-surface border border-emerald-500/30">
                          Acoustic Auto-Match Ready
                        </span>
                      </div>

                      {/* Optional Reference Voice Upload & Acoustic Auto-Match */}
                      <div className="p-2.5 rounded-lg bg-surface border border-border space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <label className="flex items-center gap-2 text-[11px] text-text-secondary cursor-pointer">
                            <input
                              type="checkbox"
                              checked={voiceConsent}
                              onChange={(e) => setVoiceConsent(e.target.checked)}
                              className="accent-sky-500"
                            />
                            <span>Authorized reference voice clip (5–30s)</span>
                          </label>
                          <input
                            ref={voiceInputRef}
                            type="file"
                            accept=".wav,.mp3,.m4a,.flac,.ogg,.aac"
                            className="hidden"
                            onChange={async (e) => {
                              const file = e.target.files?.[0];
                              e.target.value = '';
                              if (!file || !projectId) return;
                              if (!voiceConsent) {
                                setInlineError('Confirm voice authorization before uploading a reference voice.');
                                return;
                              }
                              setVoiceBusy(true);
                              setInlineError(null);
                              try {
                                const res = await analyzeReferenceVoice({
                                  projectId,
                                  file,
                                  saveProfile: true,
                                  name: file.name.replace(/\.[^.]+$/, '') || 'Reference Voice',
                                  ownerAuthorized: true,
                                  authorizationNote: voiceAuthNote.trim() || 'Confirmed in ZEZEdit modal',
                                });
                                setVoiceAnalysis(res);
                                if (res.voice_profile_id) setSelectedVoiceProfileId(res.voice_profile_id);
                                setDeliveryStyle(res.recommended_delivery_style);
                                setInlineNotice(
                                  `Matched voice tone: ${res.pitch_band} pitch (${res.estimated_pitch_hz ?? 'n/a'} Hz), ${res.estimated_pace_tier} pace.`
                                );
                              } catch (err: any) {
                                setInlineError(err?.message || 'Reference voice analysis failed.');
                              } finally {
                                setVoiceBusy(false);
                              }
                            }}
                          />
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            disabled={voiceBusy || !projectId}
                            onClick={() => voiceInputRef.current?.click()}
                          >
                            {voiceBusy ? 'Analyzing...' : 'Upload Ref Voice'}
                          </Button>
                        </div>
                        {voiceConsent && (
                          <input
                            type="text"
                            value={voiceAuthNote}
                            onChange={(e) => setVoiceAuthNote(e.target.value)}
                            placeholder="Authorization note (e.g., My own voice sample)"
                            className="w-full h-7 rounded bg-canvas border border-border px-2 text-[11px] text-text-primary"
                          />
                        )}
                        {voiceAnalysis && (
                          <p className="text-[11px] font-mono text-sky-300">
                            Pitch: {voiceAnalysis.estimated_pitch_hz ?? '—'} Hz ({voiceAnalysis.pitch_band}) · Pace: {voiceAnalysis.estimated_pace_tier} · Rate: {voiceAnalysis.recommended_speaking_rate}x
                          </p>
                        )}
                      </div>

                      <label className="space-y-1 block">
                        <span className="text-text-secondary block">Narration script</span>
                        <textarea
                          rows={2}
                          value={scriptText}
                          onChange={(e) => setScriptText(e.target.value)}
                          placeholder="Leave blank to auto-generate script from analyzed scenes..."
                          className="w-full rounded-lg bg-surface border border-border p-2 text-xs text-text-primary resize-none"
                        />
                      </label>

                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                        <label className="space-y-1">
                          <span className="text-text-secondary block">Language</span>
                          <select
                            value={voiceLanguage}
                            onChange={(e) => {
                              const nextLang = e.target.value as 'hi' | 'en' | 'all';
                              setVoiceLanguage(nextLang);
                              setSelectedTtsVoiceId('');
                            }}
                            data-testid="modal-voice-language-select"
                            className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-xs text-text-primary"
                          >
                            <option value="hi">Hindi (Default · {edgeReady ? '7 HD + 4 Offline' : '4 Offline'})</option>
                            <option value="en">English ({edgeReady ? '8 HD + 13 Offline' : '13 Offline'})</option>
                            <option value="all">All Languages ({edgeReady ? '10 HD + 17 Offline' : '17 Offline'})</option>
                          </select>
                        </label>

                        <label className="space-y-1">
                          <span className="text-text-secondary block">
                            Neural voice
                          </span>
                          <select
                            value={selectedTtsVoiceId}
                            onChange={(e) => setSelectedTtsVoiceId(e.target.value)}
                            data-testid="modal-voice-select"
                            className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-xs text-text-primary"
                          >
                            <option value="">
                              {voiceLanguage === 'hi'
                                ? edgeReady
                                  ? 'Auto-match HD Hindi'
                                  : 'Auto-match Hindi (default)'
                                : 'Auto-match default'}
                            </option>
                            {edgeReady && (voiceLanguage === 'hi' || voiceLanguage === 'all') && (
                              <>
                                <optgroup label={`Hindi & Hinglish HD — Female (${edgeHindiFemale.length})`}>
                                  {edgeHindiFemale.map((v) => (
                                    <option key={v.voice_id} value={v.voice_id}>
                                      {v.display_name}
                                    </option>
                                  ))}
                                </optgroup>
                                <optgroup label={`Hindi & Hinglish HD — Male (${edgeHindiMale.length})`}>
                                  {edgeHindiMale.map((v) => (
                                    <option key={v.voice_id} value={v.voice_id}>
                                      {v.display_name}
                                    </option>
                                  ))}
                                </optgroup>
                              </>
                            )}
                            {edgeReady && (voiceLanguage === 'en' || voiceLanguage === 'all') && (
                              <>
                                <optgroup label={`Indian English HD (${edgeIndianEnglish.length})`}>
                                  {edgeIndianEnglish.map((v) => (
                                    <option key={v.voice_id} value={v.voice_id}>
                                      {v.display_name}
                                    </option>
                                  ))}
                                </optgroup>
                                {voiceLanguage === 'en' && (
                                  <optgroup label={`Multilingual HD — Hindi & EN (${edgeMultilingual.length})`}>
                                    {edgeMultilingual.map((v) => (
                                      <option key={v.voice_id} value={v.voice_id}>
                                        {v.display_name}
                                      </option>
                                    ))}
                                  </optgroup>
                                )}
                              </>
                            )}
                            {(voiceLanguage === 'hi' || voiceLanguage === 'all') && hindiFemaleKokoroVoices.length > 0 && (
                              <optgroup label={`Hindi Offline Fallback — Female (${hindiFemaleKokoroVoices.length})`}>
                                {hindiFemaleKokoroVoices.map((v) => (
                                  <option key={v.voice_id} value={v.voice_id}>
                                    {v.display_name} — Offline
                                  </option>
                                ))}
                              </optgroup>
                            )}
                            {(voiceLanguage === 'hi' || voiceLanguage === 'all') && hindiMaleKokoroVoices.length > 0 && (
                              <optgroup label={`Hindi Offline Fallback — Male (${hindiMaleKokoroVoices.length})`}>
                                {hindiMaleKokoroVoices.map((v) => (
                                  <option key={v.voice_id} value={v.voice_id}>
                                    {v.display_name} — Offline
                                  </option>
                                ))}
                              </optgroup>
                            )}
                            {(voiceLanguage === 'en' || voiceLanguage === 'all') && (
                              <optgroup label={`English Offline — Female (${femaleKokoroVoices.length})`}>
                                {femaleKokoroVoices.map((v) => (
                                  <option key={v.voice_id} value={v.voice_id}>
                                    {v.display_name} — {v.language}
                                  </option>
                                ))}
                              </optgroup>
                            )}
                            {(voiceLanguage === 'en' || voiceLanguage === 'all') && (
                              <optgroup label={`English Offline — Male (${maleKokoroVoices.length})`}>
                                {maleKokoroVoices.map((v) => (
                                  <option key={v.voice_id} value={v.voice_id}>
                                    {v.display_name} — {v.language}
                                  </option>
                                ))}
                              </optgroup>
                            )}
                          </select>
                        </label>

                        <label className="space-y-1">
                          <span className="text-text-secondary block">Voice delivery</span>
                          <select
                            value={deliveryStyle}
                            onChange={(e) => setDeliveryStyle(e.target.value)}
                            className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-xs text-text-primary"
                          >
                            <option value="storytelling">Storytelling</option>
                            <option value="dramatic">Dramatic</option>
                            <option value="conversational">Conversational</option>
                            <option value="explanatory">Explanatory</option>
                            <option value="hype">Energetic</option>
                          </select>
                        </label>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          className="h-8"
                          disabled={voicePreviewBusy}
                          isLoading={voicePreviewBusy}
                          onClick={() => void handlePreviewVoice()}
                          data-testid="modal-preview-voice-btn"
                          leftIcon={<Volume2 className="w-3.5 h-3.5" />}
                        >
                          {voicePreviewBusy ? 'Generating...' : 'Preview Voice'}
                        </Button>
                      </div>
                      {voicePreviewUrl && (
                        <audio
                          ref={voicePreviewAudioRef}
                          src={voicePreviewUrl}
                          controls
                          className="w-full h-8"
                          data-testid="modal-voice-preview-audio"
                        />
                      )}
                      {voicePreviewError && (
                        <p className="text-[11px] text-red-700 dark:text-red-300">{voicePreviewError}</p>
                      )}
                    </div>
                  )}

                  {/* Contextual Style Controls */}
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs pt-2 border-t border-border">
                    {(selectedStyleId === 'multi_clip_storytelling' ||
                      selectedStyleId === 'character_edit' ||
                      selectedStyleId === 'emotional_montage') && (
                      <label className="space-y-1">
                        <span className="text-text-secondary block">Theme</span>
                        <select
                          value={theme}
                          onChange={(e) => setTheme(e.target.value)}
                          className="w-full h-8 rounded-lg bg-canvas border border-border px-2.5 text-xs text-text-primary"
                        >
                          <option value="">Auto</option>
                          {(selectedStyleId === 'multi_clip_storytelling'
                            ? STORY_THEMES
                            : selectedStyleId === 'character_edit'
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

                    {selectedStyleId === 'moment_highlight' && (
                      <label className="space-y-1">
                        <span className="text-text-secondary block">Highlight category</span>
                        <select
                          value={highlightCategory}
                          onChange={(e) => setHighlightCategory(e.target.value)}
                          className="w-full h-8 rounded-lg bg-canvas border border-border px-2.5 text-xs text-text-primary"
                        >
                          {HIGHLIGHT_CATEGORIES.map((c) => (
                            <option key={c} value={c}>
                              {humanizeToken(c)}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}

                    {(selectedStyleId === 'cinematic_mood' ||
                      selectedStyleId === 'travel_aesthetic' ||
                      selectedModifiers.includes('cinematic_mood')) && (
                      <label className="space-y-1">
                        <span className="text-text-secondary block">Mood color grade</span>
                        <select
                          value={moodPreset}
                          onChange={(e) => setMoodPreset(e.target.value)}
                          className="w-full h-8 rounded-lg bg-canvas border border-border px-2.5 text-xs text-text-primary"
                        >
                          {MOOD_PRESETS.map((mp) => (
                            <option key={mp} value={mp}>
                              {humanizeToken(mp)}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}

                    {selectedStyleId === 'parallel_comparison' && (
                      <label className="space-y-1">
                        <span className="text-text-secondary block">Split layout</span>
                        <select
                          value={layoutMode}
                          onChange={(e) => setLayoutMode(e.target.value)}
                          className="w-full h-8 rounded-lg bg-canvas border border-border px-2.5 text-xs text-text-primary"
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
                        className="w-full h-8 rounded-lg bg-canvas border border-border px-2.5 text-xs text-text-primary"
                      >
                        <option value="low">Slow / breathing</option>
                        <option value="medium">Balanced</option>
                        <option value="high">Fast cuts</option>
                      </select>
                    </label>
                  </div>

                  {/* ZE-26.4: Target-Person / Character Lock + Reference Face Match (works across all styles) */}
                  <div className="pt-2 border-t border-border space-y-2 text-xs" data-testid="target-person-lock-section">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-text-secondary font-medium">
                        Target Person Lock <span className="text-text-muted font-normal">(optional focus + smart crop)</span>
                      </span>
                      <div className="flex items-center gap-2">
                        {lockedCharacterKeys.length > 0 && (
                          <button
                            type="button"
                            onClick={() => setLockedCharacterKeys([])}
                            className="text-[11px] text-text-muted hover:text-text-primary underline"
                          >
                            Clear ({lockedCharacterKeys.length})
                          </button>
                        )}
                        {assetId && (
                          <>
                            <input
                              ref={targetFaceInputRef}
                              type="file"
                              accept="image/*"
                              className="hidden"
                              onChange={async (ev) => {
                                const file = ev.target.files?.[0];
                                ev.target.value = '';
                                if (!file || !assetId) return;
                                setFaceMatchBusy(true);
                                setFaceMatchNotice(null);
                                try {
                                  const matchRes = await matchTargetFaceInMedia(assetId, file);
                                  if (matchRes.matched_character_key) {
                                    setLockedCharacterKeys((prev) =>
                                      prev.includes(matchRes.matched_character_key!)
                                        ? prev
                                        : [...prev, matchRes.matched_character_key!]
                                    );
                                    setFaceMatchNotice(
                                      `Matched ${matchRes.matched_display_name || matchRes.matched_character_key} (${Math.round(matchRes.similarity * 100)}%)`
                                    );
                                  } else {
                                    setFaceMatchNotice(
                                      matchRes.message ||
                                        (matchRes.face_detected
                                          ? 'Face detected, but no high-confidence match in video entities yet.'
                                          : 'No clear face found in photo.')
                                    );
                                  }
                                } catch (err: any) {
                                  setFaceMatchNotice(err?.message || 'Face match failed.');
                                } finally {
                                  setFaceMatchBusy(false);
                                }
                              }}
                            />
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              isLoading={faceMatchBusy}
                              onClick={() => targetFaceInputRef.current?.click()}
                              data-testid="modal-find-by-photo-btn"
                            >
                              Find by Face Photo
                            </Button>
                          </>
                        )}
                      </div>
                    </div>

                    {videoEntities.length > 0 ? (
                      <div className="flex flex-wrap items-center gap-1.5">
                        {videoEntities.slice(0, 12).map((ent) => {
                          const active = lockedCharacterKeys.includes(ent.character_key);
                          return (
                            <button
                              type="button"
                              key={ent.character_key}
                              data-testid={`target-person-chip-${ent.character_key}`}
                              onClick={() =>
                                setLockedCharacterKeys((prev) =>
                                  prev.includes(ent.character_key)
                                    ? prev.filter((k) => k !== ent.character_key)
                                    : [...prev, ent.character_key]
                                )
                              }
                              className={`px-2.5 py-1 rounded-full text-[11px] border transition-colors ${
                                active
                                  ? 'bg-indigo-500/20 border-indigo-500 text-indigo-200 font-medium'
                                  : 'bg-canvas border-border text-text-secondary hover:text-text-primary'
                              }`}
                            >
                              {ent.display_name || ent.character_key} ({ent.appearance_count})
                            </button>
                          );
                        })}
                      </div>
                    ) : (
                      <p className="text-[11px] text-text-muted">
                        Run video analysis or confirm people in Character Studio to lock specific characters here.
                      </p>
                    )}

                    {lockedCharacterKeys.length > 0 && (
                      <label className="inline-flex items-center gap-2 text-[11px] text-text-secondary cursor-pointer">
                        <input
                          type="checkbox"
                          checked={focusPersonCrop}
                          onChange={(e) => setFocusPersonCrop(e.target.checked)}
                          className="rounded border-border text-indigo-500"
                        />
                        <span>Smart-crop vertical/square frame onto locked person</span>
                      </label>
                    )}
                    {faceMatchNotice && (
                      <p className="text-[11px] text-indigo-300">{faceMatchNotice}</p>
                    )}
                  </div>
                </>
              )}
            </div>
          )}

          {/* ==================== MODE 3: CUSTOM PROMPT ==================== */}
          {modalMode === 'custom_prompt' && (
            <div className="space-y-4">
              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-text-primary">Describe Your Short Video</label>
                <textarea
                  rows={4}
                  value={promptText}
                  onChange={(e) => setPromptText(e.target.value)}
                  placeholder="Example: 25s dramatic action montage with fast beat cuts, dark cinematic grade, and no subtitles"
                  className="w-full rounded-xl bg-canvas border border-border p-3 text-xs text-text-primary placeholder:text-text-muted focus:border-indigo-500 resize-none"
                  data-testid="modal-prompt-textarea"
                />
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  onClick={handleInterpretPrompt}
                  isLoading={promptBusy}
                  leftIcon={<Sliders className="w-3.5 h-3.5 text-indigo-400" />}
                >
                  Interpret Prompt
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={openSavePreset}
                  leftIcon={<Bookmark className="w-3.5 h-3.5" />}
                >
                  Save as Preset
                </Button>
              </div>
              {promptPreview && (
                <div className="p-3 rounded-xl bg-canvas border border-border text-xs space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-text-muted">Routed style:</span>
                    <span className="font-mono text-indigo-300 font-medium">
                      {humanizeToken(promptPreview.resolved_delegate_style_id)}
                    </span>
                    {promptPreview.mood_preset && (
                      <Badge variant="default">{humanizeToken(promptPreview.mood_preset)}</Badge>
                    )}
                    <Badge variant={promptPreview.subtitles_enabled ? 'info' : 'default'}>
                      {promptPreview.subtitles_enabled ? 'Captions ON' : 'Captions OFF'}
                    </Badge>
                    <span className="font-mono tabular-nums text-text-muted">
                      {promptPreview.target_duration_sec}s
                    </span>
                  </div>
                  <p className="text-[11px] text-text-secondary">{promptPreview.explanation}</p>
                </div>
              )}
            </div>
          )}

          {/* ==================== MODE 4: SAVED PRESETS ==================== */}
          {modalMode === 'preset' && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <p className="text-xs text-text-secondary">
                  Apply a saved recipe or custom prompt directly to this video.
                </p>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={openSavePreset}
                  leftIcon={<Bookmark className="w-3.5 h-3.5" />}
                >
                  Save Current
                </Button>
              </div>
              {catalogLoading ? (
                <div className="py-8 flex items-center justify-center gap-2 text-xs text-text-secondary">
                  <Loader2 className="w-4 h-4 animate-spin text-indigo-400" />
                  <span>Loading presets...</span>
                </div>
              ) : presets.length === 0 ? (
                <p className="text-xs text-text-muted py-6 text-center bg-canvas rounded-xl border border-border">
                  No saved presets yet. Pick a style or write a Custom Prompt and click Save as Preset.
                </p>
              ) : (
                <div className="space-y-2 max-h-64 overflow-y-auto pr-1">
                  {presets.map((p) => (
                    <div
                      key={p.id}
                      className="p-3 rounded-xl bg-canvas border border-border flex items-center justify-between gap-3 hover:border-indigo-500/40 transition-colors"
                    >
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <div className="flex items-center gap-2">
                          <Star className={`w-3.5 h-3.5 shrink-0 ${p.is_favorite ? 'fill-amber-400 text-amber-400' : 'text-text-muted'}`} />
                          <span className="text-xs font-semibold text-text-primary truncate">{p.name}</span>
                          <span className="text-[11px] font-mono text-text-muted shrink-0">
                            {humanizeToken(p.primary_style_id)} · {p.use_count} {p.use_count === 1 ? 'use' : 'uses'}
                          </span>
                        </div>
                        {p.prompt_text && (
                          <p className="text-[11px] text-text-secondary truncate">{p.prompt_text}</p>
                        )}
                      </div>
                      <Button
                        type="button"
                        size="sm"
                        variant="primary"
                        onClick={() => handleApplyPreset(p)}
                        leftIcon={<Wand2 className="w-3.5 h-3.5" />}
                      >
                        Apply &amp; Generate
                      </Button>
                    </div>
                  ))}
                </div>
              )}

              {/* ZE-15.6: Reference Style Cloner (drop local Short -> extract recipe & save preset) */}
              <div className="p-3.5 rounded-xl bg-canvas border border-indigo-500/25 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="text-xs font-semibold text-text-primary flex items-center gap-1.5">
                      <Sparkles className="w-3.5 h-3.5 text-indigo-400" />
                      Clone Style from Reference Video
                    </p>
                    <p className="text-[11px] text-text-secondary">
                      Analyze any local Short (.mp4/.mkv/.webm) to extract cut rhythm, BPM, flashes &amp; framing as a reusable preset.
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      isLoading={cloneBusy}
                      onClick={() => cloneInputRef.current?.click()}
                    >
                      {cloneFile ? 'Change Video' : 'Upload Reference'}
                    </Button>
                    <input
                      ref={cloneInputRef}
                      type="file"
                      accept="video/mp4,video/webm,video/quicktime,.mp4,.mkv,.mov,.webm"
                      className="hidden"
                      onChange={async (e) => {
                        const file = e.target.files?.[0];
                        e.target.value = '';
                        if (!file) return;
                        setCloneFile(file);
                        setCloneBusy(true);
                        setInlineError(null);
                        try {
                          const res = await cloneReferenceStyle(file, {
                            projectId,
                            savePreset: false,
                          });
                          if (!mountedRef.current) return;
                          setCloneResult(res);
                          setCloneName(res.suggested_name);
                        } catch {
                          if (mountedRef.current) {
                            setInlineError('Could not analyze reference video. Ensure it is a valid MP4/MKV/WebM clip.');
                          }
                        } finally {
                          if (mountedRef.current) setCloneBusy(false);
                        }
                      }}
                    />
                  </div>
                </div>

                {cloneResult && (
                  <div className="p-3 rounded-lg bg-surface border border-border space-y-2 text-[11px]">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge variant="info">{cloneResult.recommended_style_name}</Badge>
                      <span className="font-mono text-text-secondary">
                        {cloneResult.telemetry.aspect_ratio} · {cloneResult.telemetry.median_shot_sec.toFixed(2)}s med ·{' '}
                        {cloneResult.telemetry.cuts_per_min.toFixed(0)} cuts/m · {cloneResult.telemetry.flash_per_min.toFixed(0)} flash/m
                      </span>
                      {cloneResult.telemetry.has_audio && (
                        <span className="font-mono text-emerald-300">
                          {cloneResult.telemetry.bpm.toFixed(0)} BPM ({cloneResult.telemetry.cut_on_beat_pct.toFixed(0)}% beat-sync)
                        </span>
                      )}
                      {cloneResult.telemetry.has_bw_freeze_ending && (
                        <Badge variant="default">B&amp;W Freeze Outro</Badge>
                      )}
                      {cloneResult.telemetry.is_blur_stacked && (
                        <Badge variant="default">Blur Stack</Badge>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <input
                        value={cloneName}
                        onChange={(e) => setCloneName(e.target.value)}
                        placeholder="Preset name"
                        className="flex-1 min-w-[160px] h-7 rounded-md bg-canvas border border-border px-2 text-xs text-text-primary"
                      />
                      <Button
                        type="button"
                        size="sm"
                        variant="primary"
                        isLoading={cloneBusy}
                        onClick={async () => {
                          if (!cloneFile) return;
                          setCloneBusy(true);
                          setInlineError(null);
                          try {
                            const savedRes = await cloneReferenceStyle(cloneFile, {
                              projectId,
                              presetName: cloneName.trim() || cloneResult.suggested_name,
                              savePreset: true,
                            });
                            if (!mountedRef.current) return;
                            if (savedRes.saved_preset) {
                              setPresets((prev) => [savedRes.saved_preset!, ...prev]);
                              setInlineNotice(`Saved cloned preset "${savedRes.saved_preset.name}".`);
                            }
                            setCloneResult(null);
                            setCloneFile(null);
                          } catch {
                            if (mountedRef.current) setInlineError('Could not save cloned preset.');
                          } finally {
                            if (mountedRef.current) setCloneBusy(false);
                          }
                        }}
                      >
                        Save Cloned Preset
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Shared Controls for Creative Modes (Styles / Prompt / Presets) */}
          {modalMode !== 'discovery' && (
            <div className="space-y-3 pt-3 border-t border-border">
              {showSavePreset && (
                <div className="flex flex-wrap items-center gap-2 p-2.5 rounded-xl bg-canvas border border-indigo-500/35">
                  <input
                    ref={presetInputRef}
                    value={presetSaveName}
                    onChange={(e) => setPresetSaveName(e.target.value)}
                    placeholder="Preset name (e.g., High-Energy Anime Edit)"
                    className="flex-1 min-w-[180px] h-8 rounded-lg bg-surface border border-border px-2.5 text-xs text-text-primary"
                  />
                  <Button
                    type="button"
                    size="sm"
                    variant="primary"
                    onClick={handleSavePreset}
                    isLoading={savingPreset}
                  >
                    Save
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => setShowSavePreset(false)}
                  >
                    Cancel
                  </Button>
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-3 text-xs">
                <div className="flex items-center gap-1.5">
                  {(['9:16', '1:1', '16:9'] as const).map((ar) => (
                    <button
                      key={ar}
                      type="button"
                      onClick={() => setAspectRatio(ar)}
                      className={`h-7 px-2.5 rounded-lg border font-mono text-[11px] transition-colors ${
                        aspectRatio === ar
                          ? 'bg-indigo-500/15 border-indigo-500/50 text-indigo-200'
                          : 'bg-canvas border-border text-text-muted hover:text-text-primary'
                      }`}
                    >
                      {ar}
                    </button>
                  ))}
                </div>

                <div className="flex items-center gap-2">
                  <span className="text-text-secondary">Target</span>
                  <input
                    type="range"
                    min={5}
                    max={Math.max(300, targetDurationSec)}
                    step={5}
                    value={Math.max(5, targetDurationSec)}
                    onChange={(e) => setTargetDurationSec(Number(e.target.value))}
                    className="w-24 accent-indigo-500"
                    aria-label="Target video duration slider"
                  />
                  <input
                    type="number"
                    min={1}
                    step={1}
                    value={targetDurationSec}
                    onChange={(e) => {
                      const val = Number(e.target.value);
                      if (Number.isFinite(val) && val >= 1) setTargetDurationSec(Math.round(val));
                    }}
                    className="w-16 h-7 rounded-lg bg-canvas border border-border px-1.5 font-mono tabular-nums text-[11px] text-text-primary text-center"
                    aria-label="Target video duration seconds"
                    title="Enter any duration in seconds (no upper limit)"
                  />
                  <span className="text-text-muted text-[11px]">s (no cap)</span>
                </div>

                <button
                  type="button"
                  onClick={() => setSubtitlesEnabled((v) => !v)}
                  className={`h-7 px-2.5 rounded-lg border transition-colors ${
                    subtitlesEnabled
                      ? 'bg-indigo-500/20 border-indigo-500/50 text-indigo-200'
                      : 'bg-canvas border-border text-text-secondary hover:text-text-primary'
                  }`}
                >
                  Subtitles: {subtitlesEnabled ? 'ON' : 'OFF (default)'}
                </button>

                <button
                  type="button"
                  onClick={() => setAutoRender((v) => !v)}
                  className={`h-7 px-2.5 rounded-lg border transition-colors ${
                    autoRender
                      ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300'
                      : 'bg-canvas border-border text-text-secondary hover:text-text-primary'
                  }`}
                >
                  {autoRender ? 'Auto-Render MP4: ON' : 'Compile Timeline Only'}
                </button>

                {(modalMode === 'creative_style' || modalMode === 'custom_prompt') && (
                  <div className="flex flex-wrap items-center gap-1 ml-auto" data-testid="style-output-count-picker">
                    <span className="text-[11px] text-text-muted mr-1">Videos:</span>
                    {[1, 2, 3, 5, 10].map((n) => (
                      <button
                        key={n}
                        type="button"
                        onClick={() => setStyleOutputCount(n)}
                        className={`h-7 min-w-[28px] px-2 rounded-lg border text-[11px] font-mono transition-colors ${
                          styleOutputCount === n
                            ? 'bg-indigo-500/20 border-indigo-500/50 text-indigo-200 font-semibold'
                            : 'bg-canvas border-border text-text-secondary hover:text-text-primary'
                        }`}
                      >
                        {n}
                      </button>
                    ))}
                    <input
                      type="number"
                      min={1}
                      max={100}
                      value={styleOutputCount}
                      aria-label="Custom video count (1 to 100)"
                      data-testid="style-output-count-input"
                      onChange={(e) => {
                        const raw = parseInt(e.target.value, 10);
                        if (Number.isNaN(raw)) {
                          setStyleOutputCount(1);
                          return;
                        }
                        setStyleOutputCount(Math.max(1, Math.min(100, raw)));
                      }}
                      className="h-7 w-14 rounded-lg bg-canvas border border-border px-2 text-[11px] font-mono text-text-primary text-center focus:outline-none focus:border-indigo-400"
                      title="Custom batch count (1–100) with Jaccard diversity gate (≤60% overlap)"
                    />
                    {styleOutputCount > 1 && (
                      <span
                        className="text-[10px] text-emerald-300/90 ml-1"
                        data-testid="diversity-gate-badge"
                        title="Blocks exact repeats and lazy 1-clip swaps (Jaccard overlap ≤ 0.60, ≥ 2 clip differences)"
                      >
                        ≤60% overlap
                      </span>
                    )}
                  </div>
                )}
              </div>

              {/* ZE-16.5: Clean 3-Mode Generation Music Selector */}
              <div
                className="p-3 rounded-xl bg-canvas border border-border space-y-2.5 text-xs"
                data-testid="music-mode-selector"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 font-medium text-text-primary">
                    <Music className="w-3.5 h-3.5 text-emerald-400" />
                    Music Mode
                  </span>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {([
                      { id: 'none', label: 'No Song' },
                      { id: 'auto', label: 'Auto-Attach Best Song' },
                      { id: 'specific', label: 'Specific Track' },
                    ] as const).map((opt) => {
                      const active = musicMode === opt.id;
                      return (
                        <button
                          key={opt.id}
                          type="button"
                          data-testid={`music-mode-${opt.id}`}
                          onClick={() => {
                            setMusicMode(opt.id);
                            setInlineError(null);
                            if (opt.id !== 'specific') {
                              setMatchedMusicWindow(null);
                            }
                          }}
                          className={`h-7 px-2.5 rounded-lg border text-[11px] font-medium transition-colors ${
                            active
                              ? 'bg-emerald-500/15 border-emerald-500/50 text-emerald-200'
                              : 'bg-surface border-border text-text-secondary hover:text-text-primary'
                          }`}
                        >
                          {opt.label}
                        </button>
                      );
                    })}
                  </div>
                </div>

                {musicMode === 'none' && (
                  <p className="text-[11px] text-text-muted">
                    Original audio, SFX &amp; voiceover only. You can still add or swap a song later in Generated Videos.
                  </p>
                )}

                {musicMode === 'auto' && (
                  <p className="text-[11px] text-emerald-300/90">
                    {musicTracks.length > 0
                      ? `Matches each generated video's mood, style & pinned hooks independently across ${musicTracks.length} library track${musicTracks.length === 1 ? '' : 's'}.`
                      : 'No music tracks in your library yet — add songs in Music Library or this will render with original audio.'}
                  </p>
                )}

                {musicMode === 'specific' && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-1">
                    <div className="space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[11px] text-text-secondary">Choose track</span>
                        {projectId && musicTracks.length > 0 && (
                          <button
                            type="button"
                            disabled={matchingMusic}
                            onClick={async () => {
                              if (!projectId) return;
                              setMatchingMusic(true);
                              setInlineError(null);
                              try {
                                const matches: StyleMusicMatchItem[] = await matchMusicForStyle(
                                  projectId,
                                  modalMode === 'custom_prompt' ? 'custom_prompt_edit' : selectedStyleId,
                                  targetDurationSec,
                                  {
                                    contextText: [theme, promptText, hookText].filter(Boolean).join(' '),
                                    includeGlobal: true,
                                  }
                                );
                                if (matches.length > 0) {
                                  const top = matches[0];
                                  setSelectedMusicId(top.track_id);
                                  setSelectedHookId(top.hook_id || '');
                                  setMatchedMusicWindow({
                                    start: top.recommended_start_time,
                                    end: top.recommended_end_time,
                                    reason: top.reason,
                                    score: top.match_score,
                                  });
                                } else {
                                  setInlineNotice('No analyzed music tracks found yet.');
                                }
                              } catch {
                                setInlineError('Could not match music tracks right now.');
                              } finally {
                                if (mountedRef.current) setMatchingMusic(false);
                              }
                            }}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-500/15 border border-emerald-500/35 text-[10px] font-medium text-emerald-300 hover:bg-emerald-500/25 transition-colors disabled:opacity-50"
                          >
                            {matchingMusic ? <Loader2 className="w-3 h-3 animate-spin" /> : <Sparkles className="w-3 h-3" />}
                            Recommend Best
                          </button>
                        )}
                      </div>
                      <select
                        value={selectedMusicId}
                        data-testid="music-specific-track-select"
                        onChange={(e) => {
                          setSelectedMusicId(e.target.value);
                          setSelectedHookId('');
                          setMatchedMusicWindow(null);
                        }}
                        className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-xs text-text-primary"
                      >
                        <option value="">Select a song from library...</option>
                        {musicTracks.map((tr) => (
                          <option key={tr.id} value={tr.id}>
                            {tr.title}
                            {tr.mood_tags && tr.mood_tags.length > 0 ? ` (${tr.mood_tags[0]})` : ''}
                          </option>
                        ))}
                      </select>
                    </div>

                    <label className="space-y-1 block">
                      <span className="text-[11px] text-text-secondary block">Hook window</span>
                      <select
                        value={selectedHookId}
                        disabled={!selectedMusicId}
                        onChange={(e) => {
                          setSelectedHookId(e.target.value);
                          setMatchedMusicWindow(null);
                        }}
                        className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-xs text-text-primary disabled:opacity-50"
                      >
                        <option value="">Auto (pinned/best quality hook)</option>
                        {trackHooks.map((hk) => (
                          <option key={hk.id} value={hk.id}>
                            {hk.is_pinned ? '★ ' : ''}{hk.label} ({hk.start_time.toFixed(1)}s–{hk.end_time.toFixed(1)}s)
                          </option>
                        ))}
                      </select>
                    </label>
                    {matchedMusicWindow && (
                      <p className="text-[10px] text-emerald-300 font-mono sm:col-span-2">
                        {matchedMusicWindow.score}% match · {matchedMusicWindow.reason}
                      </p>
                    )}
                  </div>
                )}
              </div>

              {/* Optional Multi-Video Source Picker (ZE-14.6: combine clips from multiple project videos) */}
              {projectVideos.length > 0 && (
                <div className="border border-border rounded-xl overflow-hidden bg-canvas">
                  <button
                    type="button"
                    onClick={() => setShowMultiVideoPicker((v) => !v)}
                    className="w-full px-3.5 py-2.5 flex items-center justify-between text-xs text-text-secondary hover:text-text-primary transition-colors"
                  >
                    <span className="flex items-center gap-2">
                      <Film className="w-3.5 h-3.5 text-indigo-400" />
                      <span>
                        Combine Extra Source Videos
                        {extraAssetIds.length > 0 ? ` (${extraAssetIds.length} added)` : ''}
                      </span>
                    </span>
                    {showMultiVideoPicker ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
                  </button>
                  {showMultiVideoPicker && (
                    <div className="p-3 border-t border-border bg-surface space-y-2 max-h-40 overflow-y-auto">
                      <p className="text-[11px] text-text-muted">
                        Select additional videos from this project to mix into one combined sequence.
                      </p>
                      {projectVideos.map((vid) => {
                        const checked = extraAssetIds.includes(vid.id);
                        return (
                          <label
                            key={vid.id}
                            className={`flex items-center gap-2.5 px-2.5 py-1.5 rounded-lg border text-xs cursor-pointer transition-colors ${
                              checked
                                ? 'bg-indigo-500/15 border-indigo-500/40 text-indigo-200'
                                : 'bg-canvas border-border text-text-secondary hover:text-text-primary'
                            }`}
                          >
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() =>
                                setExtraAssetIds((prev) =>
                                  prev.includes(vid.id)
                                    ? prev.filter((id) => id !== vid.id)
                                    : [...prev, vid.id]
                                )
                              }
                              className="rounded border-border text-indigo-500"
                            />
                            <span className="truncate flex-1">
                              {(vid.metadata?.title as string) || vid.original_filename}
                            </span>
                            {vid.duration_seconds ? (
                              <span className="text-[10px] font-mono text-text-muted shrink-0">
                                {Math.round(vid.duration_seconds)}s
                              </span>
                            ) : null}
                          </label>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}

              {/* Optional Collapsible Background Music (for non-voice/avatar styles) */}
              {modalMode !== 'preset' &&
                !(
                  modalMode === 'creative_style' &&
                  (currentStyleSpec?.requires_avatar || currentStyleSpec?.requires_tts)
                ) && (
                <div className="border border-border rounded-xl overflow-hidden bg-canvas">
                  <button
                    type="button"
                    onClick={() => setShowStudioExtras((v) => !v)}
                    className="w-full px-3.5 py-2.5 flex items-center justify-between text-xs text-text-secondary hover:text-text-primary transition-colors"
                  >
                    <span className="flex items-center gap-2">
                      <Music className="w-3.5 h-3.5 text-emerald-400" />
                      <span>Optional Hook Banner &amp; Sticker Badge{modalMode === 'custom_prompt' ? ' / Narration' : ''}</span>
                    </span>
                    {showStudioExtras ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
                  </button>
                  {showStudioExtras && (
                    <div className="p-3.5 border-t border-border bg-surface space-y-3 text-xs">
                      <div className="grid grid-cols-1 gap-3">
                        <label className="space-y-1 block">
                          <span className="text-text-secondary block">Optional hook banner (subtitles stay OFF)</span>
                          <input
                            type="text"
                            value={hookText}
                            onChange={(e) => setHookText(e.target.value)}
                            maxLength={48}
                            placeholder='e.g. "WAIT FOR IT...", "A VS B"'
                            className="w-full h-8 rounded-lg bg-canvas border border-border px-2.5 text-xs text-text-primary placeholder:text-text-muted"
                          />
                        </label>
                      </div>

                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-text-secondary">Optional sticker / icon badge (PNG overlay)</span>
                          <div className="flex items-center gap-2">
                            {selectedStickerId && (
                              <select
                                value={stickerPosition}
                                onChange={(e) => setStickerPosition(e.target.value)}
                                aria-label="Sticker position"
                                className="h-6 rounded bg-canvas border border-border px-1.5 text-[10px] text-text-primary"
                              >
                                <option value="top_right">Top Right</option>
                                <option value="top_left">Top Left</option>
                                <option value="bottom_right">Bottom Right</option>
                                <option value="bottom_left">Bottom Left</option>
                                <option value="center_bottom">Lower Center</option>
                                <option value="center">Center</option>
                              </select>
                            )}
                            {projectId && (
                              <>
                                <button
                                  type="button"
                                  disabled={stickerUploading}
                                  onClick={() => stickerInputRef.current?.click()}
                                  className="px-2 py-0.5 rounded bg-canvas border border-border text-[10px] text-text-secondary hover:text-text-primary hover:border-indigo-500/40"
                                >
                                  {stickerUploading ? 'Uploading...' : '+ Upload PNG'}
                                </button>
                                <input
                                  ref={stickerInputRef}
                                  type="file"
                                  accept="image/png,image/webp,image/jpeg"
                                  className="hidden"
                                  onChange={async (e) => {
                                    const file = e.target.files?.[0];
                                    e.target.value = '';
                                    if (!file || !projectId) return;
                                    setStickerUploading(true);
                                    try {
                                      const created = await uploadStyleSticker(projectId, file);
                                      setStickers((prev) => [...prev, created]);
                                      setSelectedStickerId(created.id);
                                    } catch {
                                      setInlineError('Could not upload sticker image.');
                                    } finally {
                                      if (mountedRef.current) setStickerUploading(false);
                                    }
                                  }}
                                />
                              </>
                            )}
                          </div>
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          <button
                            type="button"
                            onClick={() => setSelectedStickerId('')}
                            className={`px-2 py-1 rounded-md border text-[10px] font-medium transition-colors ${
                              !selectedStickerId
                                ? 'bg-indigo-500/20 border-indigo-400 text-indigo-200'
                                : 'bg-canvas border-border text-text-muted hover:text-text-primary'
                            }`}
                          >
                            None
                          </button>
                          {stickers.map((st) => (
                            <button
                              key={st.id}
                              type="button"
                              onClick={() => setSelectedStickerId(st.id)}
                              className={`inline-flex items-center gap-1.5 px-2 py-1 rounded-md border text-[10px] font-medium transition-colors ${
                                selectedStickerId === st.id
                                  ? 'bg-indigo-500/20 border-indigo-400 text-indigo-200'
                                  : 'bg-canvas border-border text-text-secondary hover:text-text-primary'
                              }`}
                            >
                              <img src={st.preview_url} alt={st.label} className="w-4 h-4 object-contain" />
                              <span>{st.label}</span>
                            </button>
                          ))}
                        </div>
                      </div>

                      {modalMode === 'custom_prompt' && (
                        <>
                          <label className="space-y-1 block">
                            <span className="text-text-secondary block">Optional narration script</span>
                            <textarea
                              rows={2}
                              value={scriptText}
                              onChange={(e) => setScriptText(e.target.value)}
                              placeholder="Leave blank to auto-generate script from analyzed scenes..."
                              className="w-full rounded-lg bg-canvas border border-border p-2 text-xs text-text-primary resize-none"
                            />
                          </label>
                          <label className="space-y-1 block max-w-xs">
                            <span className="text-text-secondary block">Delivery</span>
                            <select
                              value={deliveryStyle}
                              onChange={(e) => setDeliveryStyle(e.target.value)}
                              className="w-full h-8 rounded-lg bg-canvas border border-border px-2 text-xs text-text-primary"
                            >
                              <option value="storytelling">Storytelling</option>
                              <option value="dramatic">Dramatic</option>
                              <option value="conversational">Conversational</option>
                              <option value="explanatory">Explanatory</option>
                              <option value="hype">Energetic</option>
                            </select>
                          </label>
                        </>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </form>

        {/* Modal Footer */}
        <div className="px-6 py-4 border-t border-border bg-canvas/80 flex items-center justify-between gap-3 shrink-0">
          <div className="text-xs text-text-muted">
            {isGenerating ? (
              <span className="flex items-center gap-2 text-indigo-400">
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                <span>{generationStage || 'Working...'}</span>
              </span>
            ) : modalMode === 'discovery' ? (
              <span>Ready to discover short clips</span>
            ) : modalMode === 'preset' ? (
              <span>Pick a saved preset above</span>
            ) : (
              <span>
                {autoRender ? 'Will compile & auto-render MP4 to Generated Videos' : 'Will compile editable sequence onto Timeline'}
              </span>
            )}
          </div>
          <div className="flex items-center gap-2">
            {modalMode === 'creative_style' && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={openSavePreset}
                leftIcon={<Bookmark className="w-3.5 h-3.5" />}
              >
                Save Recipe
              </Button>
            )}
            <Button type="button" variant="outline" size="sm" onClick={onClose}>
              Cancel
            </Button>
            {modalMode !== 'preset' && (
              <Button
                type="button"
                variant="primary"
                size="sm"
                onClick={handleSubmit}
                disabled={isGenerating}
                className="px-4"
                leftIcon={
                  isGenerating ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : modalMode === 'discovery' ? (
                    <Scissors className="w-3.5 h-3.5" />
                  ) : (
                    <Wand2 className="w-3.5 h-3.5" />
                  )
                }
              >
                {isGenerating
                  ? 'Generating...'
                  : modalMode === 'discovery'
                  ? `Generate ${effectiveCount ? `${effectiveCount} ` : ''}Short${effectiveCount === 1 ? '' : 's'}`
                  : modalMode === 'custom_prompt'
                  ? 'Generate from Prompt'
                  : 'Generate Styled Short'}
              </Button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
