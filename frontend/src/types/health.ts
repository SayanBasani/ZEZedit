export interface DependencyCheck {
  available: boolean;
  path_or_url: string | null;
  version: string | null;
  details: string | null;
}

export interface DatabaseHealth {
  connected: boolean;
  path: string;
  journal_mode: string;
  integrity_valid?: boolean;
  current_migration: string | null;
  applied_migrations: string[];
}

export interface StorageHealth {
  root: string;
  writable: boolean;
  buckets_ready: boolean;
}

export interface OllamaHealth {
  reachable: boolean;
  base_url: string;
  installed_models: string[];
  details: string | null;
  connection_state?: 'connected' | 'daemon_unavailable' | 'model_unavailable' | 'request_failed' | 'heuristic_fallback';
  fallback_active?: boolean;
  fallback_reason?: string | null;
  actual_processing_path?: string | null;
}

export interface HealthResponse {
  status: 'ready' | 'ready_with_optional_unavailable' | 'starting' | 'failed' | 'degraded';
  app_name: string;
  app_version: string;
  environment: string;
  timestamp: string;
  database: DatabaseHealth;
  storage: StorageHealth;
  ffmpeg: DependencyCheck;
  ffprobe: DependencyCheck;
  ollama: OllamaHealth;
  dispatcher_initialized?: boolean;
  frontend_build_available?: boolean;
  whisper_available?: boolean;
  social_publishing_enabled?: boolean;
}

export interface SystemInfoResponse {
  app_version: string;
  os_platform: string;
  python_version: string;
  cpu_count: number;
  execution_mode: string;
  max_concurrent_jobs: number;
  ffmpeg_threads: number;
  storage_root: string;
}

export interface ApiErrorEnvelope {
  error: {
    code: string;
    message: string;
    details?: Record<string, unknown> | null;
    request_id?: string | null;
  };
}
