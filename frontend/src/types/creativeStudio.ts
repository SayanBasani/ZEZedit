import { TimelineRecord } from './timeline';

export type StyleCategory =
  | 'narrative'
  | 'highlight'
  | 'action'
  | 'visual'
  | 'music'
  | 'character'
  | 'dialogue'
  | 'voice_ai'
  | 'content'
  | 'custom';

export interface StyleColorDefaults {
  brightness: number;
  contrast: number;
  saturation: number;
  gamma: number;
  temperature: number;
  tint: number;
  blur: number;
  sharpen: number;
  vignette: number;
  is_grayscale: boolean;
}

export interface StyleDefaults {
  creative_direction: string;
  artistic_preset_id: string;
  edit_mode: string;
  story_mode: string;
  pacing: string;
  mood: string;
  energy: string;
  min_duration_sec: number;
  max_duration_sec: number;
  beat_max_sec: number;
  transition_type: string;
  transition_duration_sec: number;
  audio_mode: string;
  preserve_original_audio: boolean;
  music_ducking_enabled: boolean;
  music_ducking_db: number;
  audio_fade_sec: number;
  subtitles_enabled: boolean;
  text_mode: string;
  layout_template?: string | null;
  cut_density?: string | null;
  recommended_aspect?: string | null;
  vfx_profile?: Record<string, any>;
  color: StyleColorDefaults;
}

export interface StyleSpec {
  id: string;
  number: number;
  name: string;
  category: StyleCategory;
  description: string;
  can_be_primary: boolean;
  can_be_modifier: boolean;
  requires_music: boolean;
  requires_tts: boolean;
  requires_avatar: boolean;
  required_capabilities: string[];
  optional_capabilities: string[];
  required_analysis: string[];
  compatible_modifiers: string[];
  incompatible_styles: string[];
  implementation_phase: string;
  defaults: StyleDefaults;
  user_options: string[];
}

export interface ResolvedStyleConfig {
  primary_style_id: string;
  primary_style_name: string;
  modifier_ids: string[];
  creative_direction: string;
  artistic_preset_id: string;
  edit_mode: string;
  story_mode: string;
  pacing: string;
  mood: string;
  energy: string;
  min_duration_sec: number;
  max_duration_sec: number;
  beat_max_sec: number;
  transition_type: string;
  transition_duration_sec: number;
  audio_mode: string;
  preserve_original_audio: boolean;
  music_ducking_enabled: boolean;
  music_ducking_db: number;
  audio_fade_sec: number;
  subtitles_enabled: boolean;
  text_mode: string;
  layout_template?: string | null;
  cut_density?: string | null;
  recommended_aspect?: string | null;
  vfx_profile?: Record<string, any>;
  requires_music: boolean;
  requires_tts: boolean;
  requires_avatar: boolean;
  required_capabilities: string[];
  required_analysis: string[];
  color: StyleColorDefaults;
  warnings: string[];
}

export interface EditingPlanSegment {
  source_media_id: string;
  source_in: number;
  source_out: number;
  label: string;
  speed: number;
  speed_segments: Array<{ start_offset: number; end_offset: number; speed: number }>;
  track_slot: string;
  timeline_start_override?: number | null;
  layout_box?: string | null;
  transition_in?: string | null;
  transition_duration_sec: number;
  effects_override?: Record<string, any> | null;
  color_override?: Record<string, any> | null;
  metadata: Record<string, any>;
}

export interface CreativeEditingPlan {
  id: string;
  project_id: string;
  media_asset_id: string;
  analysis_run_id?: string | null;
  candidate_id?: string | null;
  timeline_id?: string | null;
  title: string;
  style: ResolvedStyleConfig;
  segments: EditingPlanSegment[];
  text_overlays: Array<Record<string, any>>;
  sticker_overlays?: Array<Record<string, any>>;
  sfx_events: Array<Record<string, any>>;
  voiceover_clips: Array<Record<string, any>>;
  music_media_id?: string | null;
  music_track_id?: string | null;
  music_mode?: 'none' | 'auto' | 'specific' | string;
  music_hook_id?: string | null;
  music_hook_source?: string | null;
  music_mood?: string | null;
  music_match_reason?: string | null;
  music_start_time?: number | null;
  music_end_time?: number | null;
  music_volume: number;
  canvas_width: number;
  canvas_height: number;
  fps: number;
  total_duration_seconds: number;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface StickerAssetRecord {
  id: string;
  media_asset_id: string;
  label: string;
  category: 'builtin' | 'custom';
  width: number;
  height: number;
  preview_url: string;
}

export interface StyleMusicMatchItem {
  track_id: string;
  title: string;
  artist?: string | null;
  match_score: number;
  audio_profile: string;
  bpm: number;
  bass_energy_ratio: number;
  recommended_start_time: number;
  recommended_end_time: number;
  reason: string;
  matched_mood?: string | null;
  mood_score?: number;
  hook_id?: string | null;
  hook_source?: string | null;
  hook_label?: string | null;
  hook_is_pinned?: boolean;
  hook_prompt_note?: string | null;
}

export interface ReferenceStyleTelemetry {
  duration_seconds: number;
  width: number;
  height: number;
  fps: number;
  aspect_ratio: string;
  has_audio: boolean;
  cut_count: number;
  cuts_per_min: number;
  median_shot_sec: number;
  sub_1s_pct: number;
  flash_per_min: number;
  bw_pct: number;
  avg_saturation: number;
  avg_brightness: number;
  has_bw_freeze_ending: boolean;
  is_blur_stacked: boolean;
  bpm: number;
  bass_energy_ratio: number;
  zcr: number;
  silence_ratio: number;
  rms_db: number;
  audio_profile: string;
  cut_on_beat_pct: number;
  cut_timestamps: number[];
}

export interface ReferenceStyleCloneResult {
  suggested_name: string;
  recommended_style_id: string;
  recommended_style_name: string;
  recommended_modifier_ids: string[];
  recommended_config: Record<string, any>;
  telemetry: ReferenceStyleTelemetry;
  summary_notes: string[];
  saved_preset?: CreativePresetRecord | null;
}

export interface ParsedPromptPlan {
  raw_prompt: string;
  resolved_delegate_style_id: string;
  inferred_modifiers: string[];
  matched_emotions: string[];
  matched_actions: string[];
  matched_genres: string[];
  matched_character?: string | null;
  theme?: string | null;
  highlight_category?: string | null;
  mood_preset?: string | null;
  preferred_transition?: string | null;
  cut_density: string;
  target_duration_sec: number;
  subtitles_enabled: boolean;
  preserve_original_audio?: boolean | null;
  hook_text?: string | null;
  layout_mode: string;
  resolved_config?: ResolvedStyleConfig | null;
  explanation: string;
}

export interface CreativeGenerateRequest {
  project_id: string;
  media_asset_ids: string[];
  primary_style_id: string;
  modifier_ids?: string[];
  overrides?: Record<string, any>;
  theme?: string;
  highlight_category?: string;
  character_key?: string;
  character_keys?: string[];
  focus_person_crop?: boolean;
  opponent_character_key?: string;
  mood_preset?: string;
  layout_mode?: string;
  hook_text?: string;
  closing_text?: string;
  sticker_id?: string;
  sticker_position?: string;
  sticker_start_sec?: number;
  sticker_duration_sec?: number;
  slow_mo_intensity?: number;
  speed_up_intensity?: number;
  transition_intensity?: number;
  preferred_transition?: string;
  sfx_intensity?: number;
  spoiler_guard?: boolean;
  topic_filter?: string;
  trim_silence?: boolean;
  script_text?: string;
  topic?: string;
  delivery_style?: string;
  language?: string;
  voice_provider_id?: string;
  voice_id?: string;
  voice_profile_id?: string;
  speaking_rate?: number;
  source_audio_volume?: number;
  avatar_enabled?: boolean;
  presenter_id?: string;
  presenter_profile_id?: string;
  presenter_layout?: string;
  avatar_mode?: '2d' | '3d';
  avatar_3d_preset_id?: string;
  avatar_3d_silent_observer?: boolean;
  presenter_mood?: string;
  music_mode?: 'none' | 'auto' | 'specific';
  music_track_id?: string;
  music_hook_id?: string;
  music_start_time?: number;
  music_end_time?: number;
  music_volume?: number;
  exclude_music_track_ids?: string[];
  beat_sensitivity?: number;
  cut_density?: 'low' | 'medium' | 'high';
  prompt_text?: string;
  target_duration_sec?: number;
  title?: string;
  canvas_width?: number;
  canvas_height?: number;
  fps?: number;
  compile_timeline?: boolean;
  save_to_db?: boolean;
  avoid_prior_segments?: boolean;
  exclude_windows?: Array<{ source_media_id: string; source_in: number; source_out: number }>;
  exclude_combos?: Array<Array<{ source_media_id: string; source_in: number; source_out: number }>>;
  batch_index?: number;
  diversity_max_jaccard?: number;
  diversity_min_clip_diff?: number;
}

export interface CreativeGenerateResponse {
  plan: CreativeEditingPlan;
  timeline?: TimelineRecord | null;
  music_analysis?: MusicTrackAnalysis | null;
  matched_music?: StyleMusicMatchItem | null;
  music_mode_used?: 'none' | 'auto' | 'specific' | string;
  selected_character?: string | null;
  generated_script?: string | null;
  voiceover_asset_id?: string | null;
  presenter_asset_id?: string | null;
  parsed_prompt?: ParsedPromptPlan | null;
  diversity_info?: {
    max_jaccard_overlap: number;
    min_clip_diff: number;
    passed_gate: boolean;
    prior_combos_checked: number;
    strategy: string;
    pool_size: number;
  } | null;
  warnings: string[];
}

export interface CreativeBatchRequest {
  request: CreativeGenerateRequest;
  output_count: number;
  auto_render?: boolean;
  render_preset_id?: string;
  target_aspect_ratio?: string;
}

export interface CreativeBatchItemStatus {
  index: number;
  status: 'completed' | 'failed' | string;
  plan_id?: string | null;
  timeline_id?: string | null;
  render_job_id?: string | null;
  title?: string | null;
  music_track_id?: string | null;
  diversity_info?: Record<string, any> | null;
  error?: string | null;
}

export interface TargetFaceMatchCandidate {
  character_key: string;
  display_name: string;
  appearance_count: number;
  similarity: number;
}

export interface TargetFaceMatchResponse {
  face_detected: boolean;
  detector_kind: string | null;
  matched_character_key: string | null;
  matched_display_name: string | null;
  similarity: number;
  candidates: TargetFaceMatchCandidate[];
  message?: string;
}

export interface CreativeBatchStatusResponse {
  batch_job_id: string;
  project_id?: string | null;
  status: 'queued' | 'running' | 'completed' | 'partial_failed' | 'failed' | string;
  progress_pct: number;
  current_stage: string;
  output_count: number;
  completed_count: number;
  queued_render_count: number;
  failed_count: number;
  items: CreativeBatchItemStatus[];
  error_message?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface CreativePresetRecord {
  id: string;
  project_id?: string | null;
  name: string;
  description: string;
  primary_style_id: string;
  modifier_ids: string[];
  prompt_text?: string | null;
  config: Record<string, any>;
  is_favorite: boolean;
  use_count: number;
  created_at: string;
  updated_at: string;
}

export interface CreatePresetRequest {
  project_id?: string | null;
  name: string;
  description?: string;
  primary_style_id?: string;
  modifier_ids?: string[];
  prompt_text?: string;
  config?: Record<string, any>;
  is_favorite?: boolean;
}

export interface ApplyPresetRequest {
  project_id: string;
  media_asset_ids: string[];
  music_mode?: 'none' | 'auto' | 'specific';
  music_track_id?: string;
  music_hook_id?: string;
  exclude_music_track_ids?: string[];
  target_duration_sec?: number;
  prompt_text_override?: string;
  overrides?: Record<string, any>;
  title?: string;
  canvas_width?: number;
  canvas_height?: number;
  fps?: number;
  compile_timeline?: boolean;
  save_to_db?: boolean;
}

export const MUSIC_MOOD_TAGS = [
  'action',
  'sad',
  'romantic',
  'suspense',
  'dramatic',
  'comedy',
  'nostalgic',
  'ambient',
] as const;

export type MusicMoodTag = (typeof MUSIC_MOOD_TAGS)[number];

export interface MusicTrackRecord {
  id: string;
  project_id: string;
  media_asset_id: string;
  title: string;
  artist?: string | null;
  source_type: string;
  source_url?: string | null;
  attribution_text?: string | null;
  rights_note: string;
  duration_seconds: number;
  sample_rate?: number | null;
  channels?: number | null;
  codec?: string | null;
  is_global?: boolean;
  description?: string | null;
  tags?: string[];
  mood_tags?: string[];
  genre_hint?: string | null;
  user_notes?: string | null;
  created_at: string;
  updated_at?: string | null;
}

export interface MusicTrackDeleteResult {
  deleted: boolean;
  track_id: string;
  media_asset_id: string;
  file_deleted: boolean;
  reason?: string | null;
}

export interface AudioTextureProfile {
  profile_id: string;
  bass_energy_ratio: number;
  zcr: number;
  silence_ratio: number;
  rms_db: number;
  spectral_centroid_hz?: number;
  spectral_flatness?: number;
  dynamic_range?: number;
  recommended_cut_density: string;
  recommended_styles: string[];
}

export interface DetectedHookWindow {
  label: string;
  start_time: number;
  end_time: number;
  duration: number;
  quality_score: number;
  avg_energy: number;
  dip_ratio: number;
  bar_count: number;
  mood_tag: string;
  has_drop: boolean;
  reason: string;
}

export interface MusicHookRecord {
  id: string;
  music_track_id: string;
  source: 'manual' | 'ai';
  label: string;
  start_time: number;
  end_time: number;
  duration: number;
  mood_tag?: string | null;
  energy_score?: number | null;
  prompt_note?: string | null;
  is_pinned: boolean;
  created_at: string;
  updated_at: string;
}

export interface MusicSection {
  label: string;
  start_time: number;
  end_time: number;
  duration?: number;
  avg_energy?: number;
  energy?: number;
}

export interface MusicRecommendation {
  mood_target?: string;
  profile?: string;
  start_time: number;
  end_time: number;
  score?: number;
  avg_energy?: number;
  reason?: string;
}

export interface MusicTrackAnalysis {
  id?: string;
  music_track_id: string;
  media_asset_id?: string;
  duration_seconds: number;
  bpm: number;
  beats: Array<number | { time: number; strength: number }>;
  downbeats: number[];
  drops: Array<{ timestamp?: number; time?: number; strength?: number; intensity?: number }>;
  energy_curve?: number[];
  sections: MusicSection[];
  recommendations: Record<string, MusicRecommendation>;
  audio_profile?: AudioTextureProfile | null;
  mood_scores?: Record<string, number>;
  hooks?: DetectedHookWindow[];
  is_cached?: boolean;
}

export interface MomentIndexEntry {
  id: string;
  media_asset_id: string;
  analysis_run_id: string;
  scene_index: number;
  start_time: number;
  end_time: number;
  duration: number;
  motion_score: number;
  camera_shot: string;
  character_count: number;
  interaction_mode: string;
  character_ids: string[];
  emotions: Record<string, number>;
  actions: Record<string, number>;
  genres: Record<string, number>;
  summary_text: string;
  relevance_score: number;
}

export interface EntityTimelineItem {
  id: string;
  character_key: string;
  display_name: string;
  appearance_count: number;
  dominant_speaker?: string | null;
  first_seen_time: number;
  last_seen_time: number;
  excluded: boolean;
}

export interface TtsProviderInfo {
  provider_id: string;
  name: string;
  availability_status: string;
  offline_ready: boolean;
  requires_install: boolean;
  notes?: string;
}

export interface TtsVoiceCatalogItem {
  voice_id: string;
  display_name: string;
  language: string;
  gender: 'male' | 'female' | 'neutral' | string;
  provider_id: string;
}

export interface OfflineVoiceModelsStatus {
  kokoro: {
    provider_id: string;
    display_name: string;
    license: string;
    requires_network: boolean;
    package_installed: boolean;
    weights_ready: boolean;
    ready: boolean;
    size_bytes: number;
    estimated_download_mb: number;
    weights_dir: string;
    manifest?: Record<string, any> | null;
    voice_count: number;
    voices: TtsVoiceCatalogItem[];
  };
  edge_tts?: {
    provider_id: string;
    display_name: string;
    license?: string;
    requires_network: boolean;
    ready: boolean;
    voice_count: number;
    voices: TtsVoiceCatalogItem[];
  };
  windows_sapi: {
    provider_id: string;
    display_name: string;
    ready: boolean;
    quality_tier: string;
    requires_network: boolean;
  };
  whisper: {
    provider_id: string;
    display_name: string;
    ready: boolean;
    requires_network: boolean;
  };
  ollama: {
    provider_id: string;
    display_name: string;
    base_url: string;
    online: boolean;
    models: string[];
  };
}

export interface KokoroVerifyResult {
  ok: boolean;
  ready: boolean;
  total_bytes: number;
  weights_dir: string;
  files: Record<string, { present: boolean; size_ok?: boolean; sha256_ok?: boolean; size_bytes?: number }>;
}

export interface PresenterPreset {
  presenter_id: string;
  name: string;
  role: string;
  gender?: string;
  default_kokoro_voice?: string | null;
  shirt_color_hex?: string;
  bg_color_hex?: string;
}

export interface AvatarProviderCapability {
  provider_id: string;
  display_name: string;
  description: string;
  preserves_real_face: boolean;
  requires_gpu: boolean;
  requires_network: boolean;
  min_vram_gb: number;
  availability_status: string;
  availability_reason: string;
}

export interface PresenterProfileRecord {
  id: string;
  project_id?: string | null;
  name: string;
  source_type: 'synthetic_2d' | 'reference_photo' | 'prompt_generated' | string;
  provider_id: string;
  preset_id?: string | null;
  identity_prompt?: string | null;
  has_reference_image: boolean;
  reference_image_url?: string | null;
  reference_image_sha256?: string | null;
  expression_pack: Record<string, string>;
  default_layout: string;
  linked_voice_profile_id?: string | null;
  consent_confirmed: boolean;
  consent_timestamp?: string | null;
  is_locked: boolean;
  created_at: string;
  updated_at: string;
}

export interface PresenterProfileUploadResponse {
  profile: PresenterProfileRecord;
  validation: {
    width: number;
    height: number;
    sha256: string;
    face_count: number;
    primary_face_box?: { x: number; y: number; w: number; h: number } | null;
    warnings: string[];
  };
}

export interface ReferenceVoiceAnalysisResult {
  voice_profile_id?: string | null;
  media_asset_id?: string | null;
  duration_seconds: number;
  sample_rate: number;
  mean_rms_db: number;
  peak_db: number;
  dynamic_range_db: number;
  estimated_pitch_hz?: number | null;
  pitch_band: 'low' | 'medium' | 'high' | 'unknown';
  estimated_pace_tier: 'slow' | 'moderate' | 'fast';
  onset_rate_per_sec: number;
  recommended_delivery_style: string;
  recommended_speaking_rate: number;
  recommended_gender_hint: 'male' | 'female' | 'neutral';
  reference_sha256: string;
  warnings: string[];
}

export interface AutoMatchVoiceResponse {
  provider_id: string;
  voice_id: string;
  delivery_style: string;
  speaking_rate: number;
  match_reason: string;
  used_reference_voice: boolean;
  acoustic_profile?: ReferenceVoiceAnalysisResult | null;
}
