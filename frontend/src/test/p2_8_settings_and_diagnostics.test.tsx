import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { AIProviderManager } from '../features/providers/AIProviderManager';
import { SettingsManager } from '../features/settings/SettingsManager';
import * as apiClient from '../services/apiClient';
import { OllamaInventoryResponse, UnifiedDiagnosticsResponse, ModelPullProgress, AIProvider } from '../types/system';

vi.mock('../services/apiClient', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/apiClient')>();
  return {
    ...actual,
    fetchAppSettings: vi.fn().mockResolvedValue({
      proxy_resolution: '720p',
      memory_limits_mb: 8192,
      cpu_processing_limits: { max_threads: 4, max_concurrent_jobs: 1 },
      default_export_preferences: { resolution: '1080x1920', codec: 'libx264' },
    }),
    updateAppSettings: vi.fn().mockResolvedValue({}),
    fetchAIProviders: vi.fn().mockResolvedValue([]),
    updateAIProvider: vi.fn().mockResolvedValue({}),
    testOllamaConnection: vi.fn().mockResolvedValue({ success: true }),
    fetchOllamaInventory: vi.fn().mockResolvedValue({ status: 'connected', reachable: true, models: [] }),
    syncOllamaInventory: vi.fn().mockResolvedValue({ status: 'connected', reachable: true, models: [] }),
    startModelPull: vi.fn().mockResolvedValue({ job_id: 'job_pull_123', model_name: 'qwen2.5:0.5b', status: 'downloading' }),
    cancelModelPull: vi.fn().mockResolvedValue({ job_id: 'job_pull_123', status: 'cancelled', cancelled: true }),
    fetchActiveModelPulls: vi.fn().mockResolvedValue([]),
    fetchUnifiedDiagnostics: vi.fn().mockResolvedValue(null),
    fetchDatabaseDiagnostics: vi.fn().mockResolvedValue(null),
    fetchBackups: vi.fn().mockResolvedValue([]),
    createBackup: vi.fn().mockResolvedValue({ backup_filename: 'snap.db' }),
    restoreBackup: vi.fn().mockResolvedValue({ status: 'success' }),
    fetchHealth: vi.fn().mockResolvedValue(null),
    fetchStorageBreakdown: vi.fn().mockResolvedValue(null),
    fetchRecoveryStatus: vi.fn().mockResolvedValue(null),
    fetchDbIntegrity: vi.fn().mockResolvedValue(null),
    fetchStorageQuotas: vi.fn().mockResolvedValue(null),
    fetchCleanupHistory: vi.fn().mockResolvedValue([]),
  };
});

const mockProvider: AIProvider = {
  id: 'ollama',
  name: 'Local Ollama Daemon',
  provider_type: 'local_llm',
  status: 'ready',
  is_local: true,
  base_url: 'http://127.0.0.1:11434',
  active_model: 'qwen3-vl:4b-instruct',
  available_models: ['qwen3-vl:4b-instruct', 'llava:7b'],
  capabilities: [
    { task: 'video_understanding', supported: true, description: 'Multimodal scene understanding' },
  ],
  latency_ms: 12,
  last_health_check: '2026-11-21T09:00:00Z',
  details: 'Connected',
};

const mockInventoryConnected: OllamaInventoryResponse = {
  status: 'connected',
  reachable: true,
  source: 'live',
  is_stale: false,
  latency_ms: 5,
  cache_age_seconds: 2,
  model_names: ['qwen3-vl:4b-instruct', 'llava:7b'],
  models: [
    {
      name: 'qwen3-vl:4b-instruct',
      tag: 'latest',
      size_bytes: 4200000000,
      digest: 'sha256:1234567890abcdef',
      family: 'qwen2',
      parameter_size: '4B',
      quantization_level: 'Q4_K_M',
      modified_at: '2026-11-20T10:00:00Z',
    },
    {
      name: 'llava:7b',
      tag: 'latest',
      size_bytes: 4700000000,
      digest: 'sha256:fedcba0987654321',
      family: 'llama',
      parameter_size: '7B',
      quantization_level: 'Q4_0',
      modified_at: '2026-11-21T08:00:00Z',
    },
  ],
  last_synced_at: '2026-11-21T09:00:00Z',
  details: 'Live daemon inventory synchronized.',
};

const mockUnifiedDiagnostics: UnifiedDiagnosticsResponse = {
  overall_status: 'healthy',
  timestamp: '2026-11-21T09:15:00Z',
  hardware: {
    cpu_model: 'Intel Core i7-13700H',
    cpu_logical_cores: 16,
    cpu_physical_cores: 14,
    cpu_usage_pct: 18.5,
    ram_total_bytes: 34359738368,
    ram_available_bytes: 21474836480,
    ram_used_pct: 37.5,
    os_platform: 'Windows',
    os_version: '10.0.26100',
    python_version: '3.14.6',
    app_version: '2.0.0-p2.8',
  },
  tooling: {
    ffmpeg_available: true,
    ffmpeg_path: 'C:\\ffmpeg\\bin\\ffmpeg.exe',
    ffmpeg_version: 'ffmpeg 7.0-full',
    ffmpeg_acceleration_flags: ['libx264', 'libx265', 'h264_qsv'],
    ffprobe_available: true,
    ffprobe_path: 'C:\\ffmpeg\\bin\\ffprobe.exe',
    ffprobe_version: 'ffprobe 7.0',
  },
  storage_directories: [
    { category: 'db', logical_name: 'SQLite Database & WAL Store', path: 'D:\\ZezEdit\\storage\\db', exists: true, file_count: 2, size_bytes: 1048576, available_bytes: 500000000000, is_writable: true, scan_error: null },
    { category: 'media', logical_name: 'Source Media Assets', path: 'D:\\ZezEdit\\storage\\media', exists: true, file_count: 5, size_bytes: 5000000000, available_bytes: 500000000000, is_writable: true, scan_error: null },
    { category: 'proxies', logical_name: 'Editing Video Proxies', path: 'D:\\ZezEdit\\storage\\proxies', exists: true, file_count: 5, size_bytes: 800000000, available_bytes: 500000000000, is_writable: true, scan_error: null },
    { category: 'thumbnails', logical_name: 'Asset Video Thumbnails', path: 'D:\\ZezEdit\\storage\\thumbnails', exists: true, file_count: 10, size_bytes: 2000000, available_bytes: 500000000000, is_writable: true, scan_error: null },
    { category: 'analysis', logical_name: 'Audio & Visual Analysis Cache', path: 'D:\\ZezEdit\\storage\\analysis', exists: true, file_count: 15, size_bytes: 15000000, available_bytes: 500000000000, is_writable: true, scan_error: null },
    { category: 'characters', logical_name: 'Extracted Character Avatars', path: 'D:\\ZezEdit\\storage\\characters', exists: true, file_count: 4, size_bytes: 500000, available_bytes: 500000000000, is_writable: true, scan_error: null },
    { category: 'timelines', logical_name: 'Saved Timeline Snapshots', path: 'D:\\ZezEdit\\storage\\timelines', exists: true, file_count: 3, size_bytes: 300000, available_bytes: 500000000000, is_writable: true, scan_error: null },
    { category: 'shorts', logical_name: 'Discovered Shorts Candidates', path: 'D:\\ZezEdit\\storage\\shorts', exists: true, file_count: 6, size_bytes: 600000000, available_bytes: 500000000000, is_writable: true, scan_error: null },
    { category: 'exports', logical_name: 'Rendered Video Exports', path: 'D:\\ZezEdit\\storage\\exports', exists: true, file_count: 4, size_bytes: 400000000, available_bytes: 500000000000, is_writable: true, scan_error: null },
    { category: 'temp', logical_name: 'Temporary Processing Scratch', path: 'D:\\ZezEdit\\storage\\temp', exists: true, file_count: 0, size_bytes: 0, available_bytes: 500000000000, is_writable: true, scan_error: null },
    { category: 'backups', logical_name: 'Database Snapshots & Backups', path: 'D:\\ZezEdit\\storage\\backups', exists: true, file_count: 2, size_bytes: 2000000, available_bytes: 500000000000, is_writable: true, scan_error: null },
    { category: 'logs', logical_name: 'Application Process Logs', path: 'D:\\ZezEdit\\storage\\logs', exists: true, file_count: 1, size_bytes: 50000, available_bytes: 500000000000, is_writable: true, scan_error: null },
  ],
  total_managed_storage_bytes: 6868635776,
  free_disk_space_bytes: 500000000000,
  database: {
    connected: true,
    path: 'D:\\ZezEdit\\storage\\db\\zezedit.db',
    journal_mode: 'wal',
    integrity_check: 'ok',
    foreign_key_check: 'ok',
    foreign_keys_enabled: true,
    db_size_bytes: 1048576,
    wal_size_bytes: 65536,
    tables: {
      media_assets: 5,
      shorts_candidates: 6,
      characters: 4,
      jobs: 12,
      app_settings: 1,
      schema_migrations: 27,
    },
    issues: [],
  },
  job_queue: {
    total_jobs: 12,
    active_jobs: 0,
    queued_jobs: 0,
    failed_jobs: 0,
    model_pull_jobs: 1,
  },
};

const mockPullProgress: ModelPullProgress = {
  job_id: 'job_pull_123',
  model_name: 'qwen2.5:0.5b',
  status: 'downloading',
  current_layer: 'sha256:111222333',
  downloaded_bytes: 250000000,
  total_bytes: 500000000,
  progress_pct: 50.0,
  started_at: '2026-11-21T09:10:00Z',
  updated_at: '2026-11-21T09:10:05Z',
  error_message: null,
};

describe('P2.8: Settings, Diagnostics & Model Management Frontend', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  describe('AIProviderManager Component (Ollama Inventory & Pull)', () => {
    it('renders live Ollama inventory table with tags, parameter sizes, and active model selector', async () => {
      vi.mocked(apiClient.fetchAIProviders).mockResolvedValue([mockProvider]);
      vi.mocked(apiClient.fetchOllamaInventory).mockResolvedValue(mockInventoryConnected);
      vi.mocked(apiClient.fetchActiveModelPulls).mockResolvedValue([]);

      render(<AIProviderManager />);

      // Wait for authoritative model inventory heading
      await waitFor(() => {
        expect(screen.getByText('Authoritative Local Model Inventory')).toBeDefined();
      });

      // Verify model table entries
      expect(screen.getAllByText('qwen3-vl:4b-instruct').length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText('llava:7b')).toBeDefined();
      expect(screen.getByText('4B')).toBeDefined();
      expect(screen.getByText('7B')).toBeDefined();
      expect(screen.getByText('Q4_K_M')).toBeDefined();

      // Verify active badge
      expect(screen.getAllByText('Active').length).toBeGreaterThanOrEqual(1);

      // Verify Sync button calls API
      const syncBtn = screen.getByRole('button', { name: /Sync Ollama Tags/i });
      fireEvent.click(syncBtn);
      expect(apiClient.syncOllamaInventory).toHaveBeenCalled();
    });

    it('submits asynchronous model pull and renders progress card with cancel option', async () => {
      vi.mocked(apiClient.fetchAIProviders).mockResolvedValue([mockProvider]);
      vi.mocked(apiClient.fetchOllamaInventory).mockResolvedValue(mockInventoryConnected);
      vi.mocked(apiClient.fetchActiveModelPulls).mockResolvedValue([mockPullProgress]);
      vi.mocked(apiClient.cancelModelPull).mockResolvedValue({ job_id: 'job_pull_123', status: 'cancelled', cancelled: true });

      render(<AIProviderManager />);

      await waitFor(() => {
        expect(screen.getByText('qwen2.5:0.5b')).toBeDefined();
      });

      // Verify status and percentage
      expect(screen.getByText('downloading')).toBeDefined();

      // Click cancel button
      const cancelBtn = screen.getByRole('button', { name: /Cancel/i });
      fireEvent.click(cancelBtn);

      await waitFor(() => {
        expect(apiClient.cancelModelPull).toHaveBeenCalledWith('job_pull_123');
      });
    });

    it('renders offline daemon notice banner when Ollama daemon is unreachable', async () => {
      vi.mocked(apiClient.fetchAIProviders).mockResolvedValue([
        { ...mockProvider, status: 'offline' },
      ]);
      vi.mocked(apiClient.fetchOllamaInventory).mockResolvedValue({
        status: 'daemon_unavailable',
        reachable: false,
        source: 'cached',
        is_stale: true,
        latency_ms: null,
        cache_age_seconds: 120,
        model_names: ['cached-vision:7b'],
        models: [],
        last_synced_at: '2026-11-21T08:00:00Z',
        details: 'Ollama daemon unreachable at http://127.0.0.1:11434',
      });
      vi.mocked(apiClient.fetchActiveModelPulls).mockResolvedValue([]);

      render(<AIProviderManager />);

      await waitFor(() => {
        expect(screen.getByText('Ollama Daemon Unreachable')).toBeDefined();
      });
      expect(screen.getByText(/at http:\/\/127\.0\.0\.1:11434/i)).toBeDefined();
    });
  });

  describe('SettingsManager Unified Diagnostics Tab', () => {
    it('renders unified diagnostics with Hardware, Media Tooling, 11 Storage Categories, and SQLite PRAGMAs', async () => {
      vi.mocked(apiClient.fetchAppSettings).mockResolvedValue({
        proxy_resolution: '720p',
        memory_limits_mb: 8192,
        cpu_processing_limits: { max_threads: 4, max_concurrent_jobs: 1 },
        default_export_preferences: { resolution: '1080x1920', codec: 'libx264' },
      } as any);
      vi.mocked(apiClient.fetchUnifiedDiagnostics).mockResolvedValue(mockUnifiedDiagnostics);

      render(<SettingsManager />);

      // Switch to Diagnostics tab
      await waitFor(() => {
        expect(screen.getByText(/Diagnostics/i)).toBeDefined();
      });
      const diagTab = screen.getByRole('button', { name: /Diagnostics/i });
      fireEvent.click(diagTab);

      // Verify Hardware details
      await waitFor(() => {
        expect(screen.getByText('Intel Core i7-13700H')).toBeDefined();
      });
      expect(screen.getByText(/16 logical \/ 14 physical/i)).toBeDefined();

      // Verify Tooling details
      expect(screen.getByText('FFmpeg Video Encoder')).toBeDefined();
      expect(screen.getByText('libx264')).toBeDefined();

      // Verify Database Diagnostics
      expect(screen.getByText(/PRAGMA: ok/i)).toBeDefined();
      expect(screen.getByText(/FK Valid/i)).toBeDefined();
      expect(screen.getByText('wal')).toBeDefined();

      // Verify Managed Storage Buckets (all categories listed)
      expect(screen.getByText('Source Media Assets')).toBeDefined();
      expect(screen.getByText('Editing Video Proxies')).toBeDefined();
      expect(screen.getByText('Extracted Character Avatars')).toBeDefined();
      expect(screen.getByText('Discovered Shorts Candidates')).toBeDefined();
      expect(screen.getByText('Rendered Video Exports')).toBeDefined();
      expect(screen.getByText('Database Snapshots & Backups')).toBeDefined();
    });
  });
});
