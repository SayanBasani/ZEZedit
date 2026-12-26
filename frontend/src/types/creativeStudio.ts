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
  sfx_events: Array<Record<string, any>>;
  voiceover_clips: Array<Record<string, any>>;
  music_media_id?: string | null;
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
  opponent_character_key?: string;
  mood_preset?: string;
  layout_mode?: string;
  hook_text?: string;
  closing_text?: string;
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
  voice_provider_id?: string;
  voice_id?: string;
  voice_profile_id?: string;
  speaking_rate?: number;
  presenter_id?: string;
  presenter_profile_id?: string;
  presenter_layout?: string;
  presenter_mood?: string;
  music_track_id?: string;
  music_start_time?: number;
  music_end_time?: number;
  music_volume?: number;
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
}

export interface CreativeGenerateResponse {
  plan: CreativeEditingPlan;
  timeline?: TimelineRecord | null;
  music_analysis?: MusicTrackAnalysis | null;
  selected_character?: string | null;
  generated_script?: string | null;
  voiceover_asset_id?: string | null;
  presenter_asset_id?: string | null;
  parsed_prompt?: ParsedPromptPlan | null;
  warnings: string[];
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
  music_track_id?: string;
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

export interface MusicTrackRecord {
  id: string;
  project_id: string;
  media_asset_id: string;
  title: string;
  artist?: string | null;
  source_type: string;
  rights_note: string;
  duration_seconds: number;
  created_at: string;
}

export interface MusicSection {
  label: string;
  start_time: number;
  end_time: number;
  energy: number;
}

export interface MusicRecommendation {
  mood_target: string;
  start_time: number;
  end_time: number;
  score: number;
}

export interface MusicTrackAnalysis {
  music_track_id: string;
  duration_seconds: number;
  bpm: number;
  beats: Array<{ time: number; strength: number }>;
  downbeats: number[];
  drops: Array<{ time: number; intensity: number }>;
  sections: MusicSection[];
  recommendations: Record<string, MusicRecommendation>;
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

export interface PresenterPreset {
  presenter_id: string;
  name: string;
  role: string;
  shirt_color_hex: string;
  bg_color_hex: string;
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
