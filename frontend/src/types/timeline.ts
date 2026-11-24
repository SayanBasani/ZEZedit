export type TrackType = 'video' | 'audio' | 'overlay';

export type TrackSubtype =
  | 'main_video'
  | 'secondary_video'
  | 'b_roll'
  | 'source_audio'
  | 'bgm'
  | 'voiceover'
  | 'sfx'
  | 'text'
  | 'caption'
  | 'graphics';

export type ClipType = 'video' | 'audio' | 'text' | 'overlay' | 'caption';

export type CommandType =
  | 'InsertClip'
  | 'MoveClip'
  | 'TrimClip'
  | 'SplitClip'
  | 'DeleteClip'
  | 'DuplicateClip'
  | 'AddTrack'
  | 'RemoveTrack'
  | 'UpdateTrack'
  | 'UpdateClipProps'
  | 'UpdateAudioSettings'
  | 'AddTextOverlay'
  | 'LinkClips'
  | 'UnlinkClip'
  | 'RippleDeleteClip'
  | 'RippleTrimClip'
  | 'Batch';

export interface TransformProps {
  x: number;
  y: number;
  scale: number;
  rotation: number;
  crop_reference?: string | null;
}

export interface WordTiming {
  word: string;
  start: number;
  end: number;
  probability?: number;
  is_estimated?: boolean;
  conditioning_reason?: string | null;
}

export type CaptionAnimationPreset =
  | 'none'
  | 'karaoke_highlight'
  | 'smooth_color'
  | 'bounce'
  | 'pop';

export interface CaptionPreset {
  id: string;
  name: string;
  font_family: string;
  font_size: number;
  font_weight: string;
  color: string;
  highlight_color: string;
  outline_color: string;
  outline_width: number;
  shadow_color: string;
  shadow_depth: number;
  alignment: string;
  margin_v: number;
  animation_preset: CaptionAnimationPreset;
  is_system_preset: boolean;
}

export interface ContentProps {
  text: string;
  font_family: string;
  font_size: number;
  font_weight?: string;
  color: string;
  highlight_color?: string;
  outline_color?: string;
  outline_width?: number;
  shadow_color?: string;
  shadow_depth?: number;
  alignment: string;
  vertical_position?: string;
  margin_v?: number;
  background_color?: string | null;
  animation_preset?: CaptionAnimationPreset;
  speaker_label?: string | null;
  source_segment_id?: string | null;
  preset_id?: string | null;
  words?: WordTiming[];
}

export interface AudioProps {
  fade_in: number;
  fade_out: number;
  is_muted: boolean;
}

export type TransitionType =
  | 'fade'
  | 'dissolve'
  | 'wipeleft'
  | 'wiperight'
  | 'slideup'
  | 'slidedown'
  | 'circlecrop'
  | 'hblur'
  | 'fadeblack'
  | 'fadewhite';

export type TransitionAlignment = 'center' | 'start' | 'end';

export interface ColorGradingProps {
  brightness?: number;
  contrast?: number;
  saturation?: number;
  gamma?: number;
  temperature?: number;
  tint?: number;
}

export interface VideoEffectProps {
  blur?: number;
  sharpen?: number;
  vignette?: number;
  is_grayscale?: boolean;
  preset_id?: string | null;
}

export interface VideoProps {
  color_grading?: ColorGradingProps;
  effects?: VideoEffectProps;
  fade_in?: number;
  fade_out?: number;
}

export interface TimelineTransition {
  id: string;
  timeline_id: string;
  track_id: string;
  from_clip_id: string;
  to_clip_id: string;
  transition_type: TransitionType;
  duration_seconds: number;
  duration?: number;
  alignment: TransitionAlignment;
  created_at: string;
  updated_at: string;
}

export interface CreateTransitionRequest {
  track_id?: string;
  from_clip_id: string;
  to_clip_id: string;
  transition_type?: TransitionType;
  duration_seconds?: number;
  duration?: number;
  alignment?: TransitionAlignment;
}

export interface UpdateTransitionRequest {
  transition_type?: TransitionType;
  duration_seconds?: number;
  duration?: number;
  alignment?: TransitionAlignment;
}

export interface VideoEffectPreset {
  id: string;
  name: string;
  description: string;
  color_grading: ColorGradingProps;
  effects: VideoEffectProps;
}

export type KeyframeEasing = 'linear' | 'ease_in' | 'ease_out' | 'ease_in_out';

export interface TransformKeyframe {
  id: string;
  time_offset: number;
  x: number;
  y: number;
  scale: number;
  rotation: number;
  opacity?: number;
  easing: KeyframeEasing;
}

export type SpeedInterpolation = 'constant' | 'linear' | 'smooth';

export interface SpeedSegment {
  id?: string;
  start_offset?: number;
  end_offset?: number;
  source_start?: number;
  source_end?: number;
  speed: number;
  interpolation?: SpeedInterpolation;
}

export interface MotionGraphicsPreset {
  id: string;
  name: string;
  category: 'lower_third' | 'title' | 'banner' | 'badge' | 'callout' | string;
  description?: string;
  template_data_json: string;
  animation_type?: 'slide' | 'fade' | 'pop' | 'wipe' | string;
  duration_seconds?: number;
  created_at?: string;
  updated_at?: string;
}

export interface MotionProps {
  keyframes?: TransformKeyframe[];
  speed_segments?: SpeedSegment[];
  motion_graphics_preset_id?: string | null;
  title_text?: string | null;
  subtitle_text?: string | null;
  primary_color?: string;
  accent_color?: string;
  bg_color?: string;
  bg_opacity?: number;
  animation_type?: string;
}

export interface CreateKeyframeRequest {
  time_offset: number;
  x?: number;
  y?: number;
  scale?: number;
  rotation?: number;
  opacity?: number;
  easing?: KeyframeEasing;
}

export interface UpdateKeyframeRequest {
  time_offset?: number;
  x?: number;
  y?: number;
  scale?: number;
  rotation?: number;
  opacity?: number;
  easing?: KeyframeEasing;
}

export interface SetSpeedCurveRequest {
  preset_name?: string;
  segments?: SpeedSegment[];
  sync_linked_audio?: boolean;
}

export interface ApplyMotionPresetRequest {
  preset_id: string;
  title_text?: string;
  subtitle_text?: string;
  primary_color?: string;
  accent_color?: string;
}

export interface SupportedTransitionPreset {
  id?: string;
  type: TransitionType;
  name: string;
  description: string;
  default_duration: number;
}

export interface TimelineClip {
  id: string;
  timeline_id: string;
  track_id: string;
  source_media_id?: string | null;
  candidate_id?: string | null;
  clip_type: ClipType;
  name: string;
  timeline_start: number;
  timeline_end: number;
  duration?: number;
  source_in: number;
  source_out: number;
  speed: number;
  volume: number;
  opacity: number;
  transform_props: TransformProps;
  content_props: ContentProps;
  audio_props?: AudioProps;
  video_props?: VideoProps;
  motion_props?: MotionProps;
  linked_clip_id?: string | null;
  audio_stream_index?: number;
  created_at: string;
  updated_at: string;
}

export interface TimelineTrack {
  id: string;
  timeline_id: string;
  name: string;
  track_type: TrackType;
  track_subtype: TrackSubtype;
  track_order: number;
  is_visible: boolean;
  is_muted: boolean;
  is_locked: boolean;
  is_solo?: boolean;
  volume?: number;
  pan?: number;
  ducking_enabled?: boolean;
  ducking_target_db?: number;
  ducking_source_track_id?: string | null;
  height: number;
  created_at: string;
  updated_at: string;
  clips: TimelineClip[];
}

export interface TimelineRecord {
  id: string;
  project_id: string;
  name: string;
  duration: number;
  fps: number;
  canvas_width: number;
  canvas_height: number;
  time_base: string;
  revision: number;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  tracks: TimelineTrack[];
  transitions?: TimelineTransition[];
}

export interface TimelineCommandRecord {
  id: string;
  timeline_id: string;
  command_type: string;
  payload: Record<string, any>;
  inverse_payload: Record<string, any>;
  revision_before: number;
  revision_after: number;
  description: string;
  executed_by: string;
  is_undone: boolean;
  created_at: string;
}

export interface TimelineHistoryResponse {
  timeline_id: string;
  current_revision: number;
  can_undo: boolean;
  can_redo: boolean;
  history: TimelineCommandRecord[];
}

export interface AIPlanOperation {
  command_type: CommandType;
  description: string;
  parameters: Record<string, any>;
}

export interface AIEditingPlan {
  id: string;
  conversation_id: string;
  project_id: string;
  timeline_id: string;
  target_revision: number;
  user_instruction: string;
  explanation: string;
  operations: AIPlanOperation[];
  warnings: string[];
  status: 'proposed' | 'approved' | 'rejected' | 'executed' | 'failed';
  created_at: string;
  executed_at?: string | null;
}

export interface AIMessage {
  id: string;
  conversation_id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  context_snapshot: Record<string, any>;
  plan?: AIEditingPlan | null;
  created_at: string;
}

export interface AIConversation {
  id: string;
  project_id: string;
  timeline_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  messages: AIMessage[];
}

export interface CreateTimelineRequest {
  name: string;
  fps?: number;
  canvas_width?: number;
  canvas_height?: number;
  create_default_tracks?: boolean;
}

export interface InsertClipRequest {
  track_id: string;
  source_media_id?: string | null;
  clip_type?: ClipType;
  name: string;
  timeline_start: number;
  duration: number;
  source_in?: number;
  speed?: number;
  volume?: number;
}

export interface MoveClipRequest {
  clip_id: string;
  new_timeline_start: number;
  new_track_id?: string | null;
}

export interface TrimClipRequest {
  clip_id: string;
  new_timeline_start?: number | null;
  new_timeline_end?: number | null;
  new_source_in?: number | null;
  new_source_out?: number | null;
}

export interface SplitClipRequest {
  clip_id: string;
  split_time: number;
}

export interface UpdateClipPropsRequest {
  clip_id?: string;
  name?: string;
  speed?: number;
  volume?: number;
  opacity?: number;
  transform_props?: Partial<TransformProps>;
  content_props?: Partial<ContentProps>;
  audio_props?: Partial<AudioProps>;
  video_props?: Partial<VideoProps>;
}

export interface AddTextOverlayRequest {
  track_id?: string | null;
  text: string;
  timeline_start: number;
  duration?: number;
  font_size?: number;
  color?: string;
  alignment?: string;
  x?: number;
  y?: number;
}

export interface TimelineRenderRequest {
  preset_id?: string;
  title?: string;
  crf?: number;
  include_audio?: boolean;
  target_aspect_ratio?: string;
}

export interface AddCandidateClipRequest {
  candidate_id: string;
  track_id?: string | null;
  timeline_start?: number | null;
}

export interface AddCandidatesBatchRequest {
  candidate_ids: string[];
  track_id?: string | null;
  auto_sequence?: boolean;
}

export interface ReorderClipsRequest {
  track_id?: string | null;
  clip_ids?: string[];
  ordered_clip_ids?: string[];
  ripple?: boolean;
}

export interface TimelineClipSummary {
  clip_id: string;
  name: string;
  track_id: string;
  candidate_id?: string | null;
  source_media_id?: string | null;
  source_media_name?: string | null;
  timeline_start: number;
  timeline_end: number;
  duration: number;
  source_in: number;
  source_out: number;
  is_valid: boolean;
  validation_error?: string | null;
}

export interface TimelineValidationResult {
  timeline_id: string;
  is_valid: boolean;
  errors: string[];
  warnings: string[];
  clip_count: number;
  total_duration: number;
  clips: TimelineClipSummary[];
}

export interface LinkClipsRequest {
  clip_a_id: string;
  clip_b_id: string;
}

export interface UnlinkClipRequest {
  clip_id: string;
}

export interface RippleDeleteClipRequest {
  clip_id: string;
  shift_all_unlocked?: boolean;
}

export interface RippleTrimClipRequest {
  clip_id: string;
  new_timeline_start?: number | null;
  new_timeline_end?: number | null;
  new_source_in?: number | null;
  new_source_out?: number | null;
  shift_all_unlocked?: boolean;
}

export interface UpdateTrackRequest {
  name?: string;
  is_visible?: boolean;
  is_muted?: boolean;
  is_locked?: boolean;
  is_solo?: boolean;
  volume?: number;
  pan?: number;
  ducking_enabled?: boolean;
  ducking_target_db?: number;
  ducking_source_track_id?: string | null;
  height?: number;
}

export interface WaveformResponse {
  media_asset_id: string;
  source_signature: string;
  channels: number;
  sample_rate: number;
  duration_seconds: number;
  peak_count: number;
  peaks: number[];
  is_cached: boolean;
}
