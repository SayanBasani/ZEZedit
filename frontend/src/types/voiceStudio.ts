export type VoiceProviderAvailabilityStatus =
  | 'available_verified'
  | 'missing_dependencies'
  | 'missing_weights'
  | 'unsupported_hardware'
  | 'not_configured'
  | 'experimental';

export type VoiceProviderCapability =
  | 'separation'
  | 'diarization'
  | 'voice_conversion'
  | 'loudness_normalization';

export type VoiceJobStatus =
  | 'queued'
  | 'extracting'
  | 'analyzing'
  | 'separating'
  | 'converting'
  | 'mixing'
  | 'validating'
  | 'completed'
  | 'failed'
  | 'cancelled';

export interface VoiceProviderInfo {
  provider_id: string;
  model_id: string;
  display_name: string;
  capability: VoiceProviderCapability;
  description: string;
  license_name: string;
  required_env: string;
  required_python: string;
  min_vram_gb?: number | null;
  estimated_weights_gb?: number | null;
  expected_weight_files: string[];
  weights_installed: boolean;
  env_ready: boolean;
  hardware_compatible: boolean;
  availability_status: VoiceProviderAvailabilityStatus;
  availability_reason: string;
  experimental: boolean;
}

export interface VoiceProfileResponse {
  id: string;
  project_id: string;
  name: string;
  speaker_label: string;
  owner_authorized: boolean;
  authorization_note: string;
  reference_asset_id?: string | null;
  created_at: string;
}

export interface AudioInspectionResponse {
  source_asset_id: string;
  media_type: string;
  has_audio: boolean;
  audio_stream_count: number;
  codec?: string | null;
  sample_rate?: number | null;
  channels?: number | null;
  duration_seconds: number;
  silence_segments_count: number;
  max_volume_db?: number | null;
  mean_volume_db?: number | null;
  clipping_detected: boolean;
  low_volume_detected: boolean;
  warnings: string[];
}

export interface VoicePreflightRequest {
  project_id: string;
  source_asset_id: string;
  provider_id: string;
  mode: 'preview' | 'full' | 'extract_only';
  voice_profile_id?: string | null;
  selected_speaker_label: string;
  authorization_confirmed: boolean;
  authorization_statement: string;
  voice_gain: number;
  background_gain: number;
  target_lufs: number;
  preserve_background: boolean;
}

export interface VoicePreflightResponse {
  eligible: boolean;
  provider_status: VoiceProviderAvailabilityStatus;
  blocker_code?: string | null;
  blocker_message?: string | null;
  estimated_temp_disk_mb: number;
  free_disk_mb: number;
  audio_metadata: Record<string, any>;
  processing_plan: Record<string, any>;
}

export interface VoiceJobCreateRequest extends VoicePreflightRequest {
  idempotency_key?: string | null;
  remux_to_video: boolean;
}

export interface VoiceJobResponse {
  id: string;
  project_id: string;
  source_asset_id: string;
  output_asset_id?: string | null;
  output_export_id?: string | null;
  provider_id: string;
  model_id: string;
  model_version: string;
  mode: string;
  voice_profile_id?: string | null;
  selected_speaker_label: string;
  authorization_confirmed: boolean;
  authorization_statement: string;
  audio_metadata: Record<string, any>;
  processing_plan: Record<string, any>;
  mix_config: Record<string, any>;
  validation_report: Record<string, any>;
  status: VoiceJobStatus;
  progress_pct: number;
  current_stage: string;
  idempotency_key?: string | null;
  error_code?: string | null;
  error_message?: string | null;
  cancel_requested: boolean;
  created_at: string;
  started_at?: string | null;
  completed_at?: string | null;
  updated_at: string;
}
