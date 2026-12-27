export type CaptionMode = 'none' | 'standard' | 'word_highlight' | 'phrase' | 'sentence';

export interface CaptionConfigItem {
  mode: CaptionMode;
  font_family: string;
  font_size: number;
  bold: boolean;
  text_color: string;
  highlight_color: string;
  outline_color: string;
  outline_width: number;
  shadow_depth: number;
  alignment: number;
  margin_v: number;
  max_words_per_line: number;
  max_lines: number;
  burn_in: boolean;
}

export interface AudioConfigItem {
  volume?: number;
  fade_in_seconds?: number;
  fade_out_seconds?: number;
  normalize_loudness?: boolean;
  sample_rate?: number;
  channels?: number;
  // ZE-16.5 / ZE-16.6 music & swap metadata
  music_mode?: 'none' | 'auto' | 'specific' | 'swapped' | 'custom_timeline' | string;
  music_track_id?: string | null;
  music_media_id?: string | null;
  music_title?: string | null;
  music_start_time?: number | null;
  music_end_time?: number | null;
  music_volume?: number;
  base_audio_volume?: number;
  music_hook_id?: string | null;
  music_hook_source?: string | null;
  music_mood?: string | null;
  music_match_reason?: string | null;
  ducking_enabled?: boolean;
  has_base_no_music_stem?: boolean;
  base_no_music_stem_path?: string | null;
  swap_count?: number;
  last_swapped_at?: string | null;
}

export interface SwapSongRequest {
  music_track_id?: string | null;
  remove_music?: boolean;
  music_hook_id?: string | null;
  music_start_time?: number | null;
  music_end_time?: number | null;
  music_volume?: number;
  base_audio_volume?: number;
  fade_in_sec?: number;
  fade_out_sec?: number;
  ducking_enabled?: boolean;
}

export interface SwapSongSuggestionsResponse {
  export_id: string;
  title: string;
  duration_seconds: number;
  style_id: string;
  target_mood: string;
  has_base_no_music_stem: boolean;
  current_audio: AudioConfigItem;
  suggestions: import('./creativeStudio').StyleMusicMatchItem[];
  hooks_by_track: Record<string, import('./creativeStudio').MusicHookRecord[]>;
}

export interface SwapSongResult {
  export_id: string;
  output_path: string;
  output_filename: string;
  file_size_bytes: number;
  duration_seconds: number;
  elapsed_ms: number;
  video_copied: boolean;
  audio_config: AudioConfigItem;
  validation_status: string;
}

export interface ExportPresetItem {
  preset_id: string;
  name: string;
  description: string;
  target_aspect_ratio: string;
  target_width: number;
  target_height: number;
  video_codec: string;
  audio_codec: string;
  pixel_fmt: string;
  fps: number;
  crf: number;
  video_bitrate?: string | null;
  audio_bitrate: string;
}

export interface RenderExportPayload {
  candidate_id: string;
  preset_id?: string;
  reframing_plan_id?: string;
  framing_revision_id?: string;
  title?: string;
  caption_config?: CaptionConfigItem;
  audio_config?: AudioConfigItem;
  crf?: number;
  is_preview?: boolean;
  acceleration_mode?: string;
}

export interface ValidationDetailsItem {
  is_valid: boolean;
  duration: number;
  width: number;
  height: number;
  video_codec: string;
  audio_codec?: string | null;
  pixel_fmt: string;
  file_size_bytes: number;
  playable: boolean;
  even_dimensions?: boolean;
  aspect_ratio_accuracy?: boolean;
  full_decode_success?: boolean;
  stream_topology?: StreamTopology;
  fallback?: { occurred: boolean; reason?: string | null } | null;
  errors: string[];
}

export interface StreamTopology {
  video_stream_present: boolean;
  audio_stream_present: boolean;
  video_codec: string;
  audio_codec?: string | null;
  width: number;
  height: number;
  fps: number;
  pixel_fmt?: string;
  duration_seconds: number;
  file_size_bytes: number;
  bitrate_kbps?: number | null;
  audio_sample_rate?: number | null;
  audio_channels?: number | null;
  audio_channel_layout?: string | null;
}

export interface MultiTargetExportPayload {
  candidate_id?: string;
  timeline_id?: string;
  target_aspect_ratios: string[];
  title?: string;
  caption_config?: CaptionConfigItem;
  audio_config?: AudioConfigItem;
  crf?: number;
  is_preview?: boolean;
  acceleration_mode?: string;
}

export interface ExportBatchItem {
  export_id: string;
  target_aspect_ratio: string;
  preset_id: string;
  status: 'queued' | 'rendering' | 'completed' | 'failed' | 'cancelled';
  progress_pct: number;
  output_filename: string;
  file_size_bytes: number;
  validation_status: string;
  error_message?: string | null;
}

export interface ExportBatchRecord {
  id: string;
  project_id: string;
  timeline_id?: string | null;
  candidate_id?: string | null;
  source_revision?: number | null;
  title: string;
  requested_targets: string[];
  total_targets: number;
  completed_targets: number;
  failed_targets: number;
  status: 'queued' | 'rendering' | 'completed' | 'failed' | 'partial' | 'cancelled';
  progress_pct: number;
  error_message?: string | null;
  created_at: string;
  updated_at: string;
  completed_at?: string | null;
  items: ExportBatchItem[];
}

export interface ExportItem {
  id: string;
  project_id: string;
  candidate_id?: string | null;
  timeline_id?: string | null;
  batch_id?: string | null;
  media_asset_id: string;
  reframing_plan_id?: string | null;
  framing_revision_id?: string | null;
  render_job_id?: string | null;
  title: string;
  export_preset: string;
  target_aspect_ratio: string;
  target_width: number;
  target_height: number;
  video_codec: string;
  audio_codec: string;
  pixel_fmt: string;
  fps: number;
  crf: number;
  video_bitrate?: string | null;
  audio_bitrate: string;
  caption_config: CaptionConfigItem;
  audio_config: AudioConfigItem;
  output_path?: string | null;
  output_filename: string;
  file_size_bytes: number;
  duration_seconds: number;
  status: 'queued' | 'rendering' | 'completed' | 'failed' | 'cancelled';
  validation_status: 'unvalidated' | 'valid' | 'invalid';
  validation_details: ValidationDetailsItem;
  stream_topology?: StreamTopology | null;
  encoder_requested?: string | null;
  encoder_used?: string | null;
  encode_fps?: number | null;
  acceleration_mode?: string | null;
  error_message?: string | null;
  created_at: string;
  completed_at?: string | null;
}

export interface BulkDeleteExportsResponse {
  deleted_export_ids: string[];
  failed_export_ids: string[];
  skipped_active_export_ids: string[];
  failures: Array<{
    export_id: string;
    error_code?: string;
    message: string;
  }>;
  files_removed_count: number;
  total_deleted: number;
  total_skipped: number;
}

export interface ExportDeletionPreviewResponse {
  selected_exports: Array<{
    id: string;
    project_id: string;
    title: string;
    status: string;
    output_path?: string | null;
    output_filename: string;
    file_size_bytes: number;
    duration_seconds: number;
  }>;
  total_selected: number;
  eligible_count: number;
  active_skipped: Array<{
    id: string;
    title: string;
    reason: string;
  }>;
  published_count: number;
  published_notes: string[];
  total_bytes_to_reclaim: number;
  can_safely_delete: boolean;
  warnings: string[];
}

export interface BulkExportDownloadInfoResponse {
  total_requested: number;
  ready_count: number;
  unavailable_count: number;
  ready_items: Array<{
    id: string;
    title: string;
    filename: string;
    size_bytes: number;
  }>;
  unavailable_items: Array<{
    id: string;
    title: string;
    reason: string;
  }>;
  total_bytes: number;
  can_download: boolean;
  warnings: string[];
}
