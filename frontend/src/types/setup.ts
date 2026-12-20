export interface PythonInterpreterInfo {
  path: string;
  version: string;
  source: string;
  is_active_backend: boolean;
  compatible_with_core: boolean;
  compatible_with_ai_envs: boolean;
}

export interface GpuCapabilitySummary {
  detected_gpus: Array<Record<string, string>>;
  intel_qsv_available: boolean;
  nvidia_gpu_detected: boolean;
  nvidia_driver_available: boolean;
  nvidia_driver_version: string | null;
  cuda_runtime_available: boolean;
  cuda_version: string | null;
  pytorch_cuda_installed: boolean;
  vram_total_mb: number | null;
  heavy_local_diffusion_compatible: boolean;
  compatibility_note: string;
}

export interface DependencyCheckItem {
  name: string;
  required_version: string;
  installed_version: string | null;
  status: 'ok' | 'missing' | 'mismatch' | 'optional_missing' | 'unverified';
  required: boolean;
  profile: string;
  target_environment: string;
  supported_python: string;
  license: string;
  source: string;
  requires_model_download: boolean;
  gpu_acceleration_supported: boolean;
  verification_method: string;
  repair_hint: string | null;
}

export interface ManagedEnvironmentStatus {
  name: string;
  path: string;
  exists: boolean;
  python_version: string | null;
  expected_python_spec: string;
  python_compatible: boolean | null;
  installed_packages_count: number;
  health_status: 'healthy' | 'not_installed' | 'incompatible' | 'degraded';
  repair_available: boolean;
  notes: string | null;
}

export interface SetupProfileSummary {
  id: string;
  name: string;
  description: string;
  required: boolean;
  target_environment: string;
  requires_model_download: boolean;
  gpu_acceleration_supported: boolean;
  hardware_notes: string;
  dependencies: DependencyCheckItem[];
}

export interface SetupDiagnosticsResponse {
  generated_at: string;
  project_root: string;
  os_edition: string;
  os_version: string;
  architecture: string;
  cpu_model: string;
  logical_processors: number;
  ram_total_bytes: number;
  ram_available_bytes: number;
  disk_total_bytes: number;
  disk_free_bytes: number;
  python_interpreters: PythonInterpreterInfo[];
  node_version: string | null;
  npm_version: string | null;
  ffmpeg_version: string | null;
  ffprobe_version: string | null;
  git_version: string | null;
  gpu_capabilities: GpuCapabilitySummary;
  database_integrity_ok: boolean;
  env_file_present: boolean;
  model_weights_auto_download: boolean;
  remote_gpu_requires_explicit_consent: boolean;
  recent_setup_logs: string[];
  safety_notices: string[];
}

export interface FFmpegFilterCheck {
  name: string;
  listed: boolean;
  verified: boolean;
  error?: string | null;
}

export interface FFmpegCapabilitySummary {
  ffmpeg_available: boolean;
  ffprobe_available: boolean;
  ffmpeg_version?: string | null;
  ffprobe_version?: string | null;
  verified_encoders: string[];
  active_encoder_family: string;
  filters: Record<string, FFmpegFilterCheck>;
}

export interface InferenceProviderCheck {
  provider_id: string;
  installed: boolean;
  verified: boolean;
  version?: string | null;
  backend_detail: string;
  error?: string | null;
}

export interface OllamaStatusSummary {
  executable_found: boolean;
  executable_path?: string | null;
  service_reachable: boolean;
  base_url: string;
  installed_models: string[];
  auto_pull_models: boolean;
  status_note: string;
}

export interface AdaptiveResourceLimits {
  profile: 'lite' | 'balanced' | 'performance' | 'custom';
  auto_selected: boolean;
  max_concurrent_jobs: number;
  max_resolution_height: number;
  prefer_hardware_encoder: boolean;
  allow_gpu_inference: boolean;
  min_free_ram_gb: number;
  rationale: string;
}

export interface HardwareCapabilitiesResponse {
  generated_at: string;
  os_name: string;
  os_version: string;
  architecture: string;
  cpu_model: string;
  logical_cores: number;
  ram_total_gb: number;
  ram_available_gb: number;
  disk_free_gb: number;
  model_cache_bytes: number;
  python_version: string;
  python_executable: string;
  node_version?: string | null;
  npm_version?: string | null;
  detected_gpus: Array<Record<string, string>>;
  nvidia_gpu_detected: boolean;
  cuda_verified: boolean;
  gpu_vram_gb?: number | null;
  ffmpeg: FFmpegCapabilitySummary;
  inference_providers: InferenceProviderCheck[];
  ollama: OllamaStatusSummary;
  recommended_profile: 'lite' | 'balanced' | 'performance' | 'custom';
  active_limits: AdaptiveResourceLimits;
}
