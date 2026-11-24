import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import * as apiClient from '../services/apiClient';
import { ExportItem } from '../types/exports';

const { mockHardwareAcceleration, mockUnifiedDiag } = vi.hoisted(() => {
  const hw = {
    gpu_detected: true,
    gpus: [
      {
        name: 'Intel(R) UHD Graphics',
        vendor: 'Intel',
        driver_version: '32.0.101.7088',
        pnp_device_id: 'PCI\\VEN_8086&DEV_46B3',
      },
    ],
    active_hardware_family: 'qsv',
    probes: [
      {
        encoder_name: 'h264_qsv',
        codec: 'h264',
        family: 'qsv',
        status: 'verified',
        probe_duration_seconds: 0.12,
      },
      {
        encoder_name: 'hevc_qsv',
        codec: 'hevc',
        family: 'qsv',
        status: 'verified',
        probe_duration_seconds: 0.15,
      },
      {
        encoder_name: 'h264_nvenc',
        codec: 'h264',
        family: 'nvenc',
        status: 'unsupported',
        diagnostic_reason: 'No NVIDIA GPU detected',
      },
      {
        encoder_name: 'h264_amf',
        codec: 'h264',
        family: 'amf',
        status: 'unsupported',
        diagnostic_reason: 'No AMD GPU detected',
      },
    ],
    last_probe_timestamp: '2026-11-22T12:00:00Z',
    telemetry_summary: {
      total_renders: 6,
      avg_speedup_ratio: 1.56,
    },
  };

  const diag = {
    overall_status: 'healthy',
    timestamp: '2026-11-22T12:00:00Z',
    hardware: {
      cpu_model: '12th Gen Intel Core i3-1220P',
      cpu_logical_cores: 10,
      cpu_physical_cores: 10,
      cpu_usage_pct: 15.2,
      ram_total_bytes: 16 * 1024 * 1024 * 1024,
      ram_available_bytes: 10 * 1024 * 1024 * 1024,
      ram_used_pct: 37.5,
      os_platform: 'Windows',
      os_version: '10.0.26100',
      python_version: '3.14.6',
      app_version: '2.0.0-alpha.1',
    },
    tooling: {
      ffmpeg_available: true,
      ffmpeg_path: 'C:\\ffmpeg\\bin\\ffmpeg.exe',
      ffmpeg_version: '6.1.1',
      ffmpeg_acceleration_flags: ['qsv'],
      ffprobe_available: true,
      ffprobe_path: 'C:\\ffmpeg\\bin\\ffprobe.exe',
      ffprobe_version: '6.1.1',
    },
    storage_directories: [],
    total_managed_storage_bytes: 1024 * 1024 * 500,
    free_disk_space_bytes: 1024 * 1024 * 1024 * 100,
    database: {
      connected: true,
      path: 'D:\\ZezEdit\\storage\\db\\zezedit.db',
      journal_mode: 'wal',
      integrity_check: 'ok',
      foreign_key_check: 'ok',
      foreign_keys_enabled: true,
      db_size_bytes: 1024 * 512,
      wal_size_bytes: 0,
      tables: {},
      issues: [],
    },
    job_queue: {
      total_jobs: 0,
      active_jobs: 0,
      queued_jobs: 0,
      failed_jobs: 0,
      model_pull_jobs: 0,
    },
    hardware_acceleration: hw,
  };

  return { mockHardwareAcceleration: hw, mockUnifiedDiag: diag };
});

vi.mock('../services/apiClient', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/apiClient')>();
  return {
    ...actual,
    fetchAppSettings: vi.fn().mockResolvedValue({
      proxy_resolution: '480p',
      memory_limits_mb: 8192,
      cpu_processing_limits: { max_threads: 4, max_concurrent_jobs: 1 },
      default_export_preferences: {
        resolution: '1080x1920',
        codec: 'libx264',
        acceleration_mode: 'cpu',
      },
    }),
    updateAppSettings: vi.fn().mockResolvedValue({}),
    fetchUnifiedDiagnostics: vi.fn().mockResolvedValue(mockUnifiedDiag),
    fetchHardwareAccelerationDiagnostics: vi.fn().mockResolvedValue(mockHardwareAcceleration),
    probeHardwareAcceleration: vi.fn().mockResolvedValue(mockHardwareAcceleration),
    fetchHealth: vi.fn().mockResolvedValue(null),
    fetchStorageBreakdown: vi.fn().mockResolvedValue(null),
    fetchBackups: vi.fn().mockResolvedValue([]),
    fetchRecoveryStatus: vi.fn().mockResolvedValue(null),
    fetchDbIntegrity: vi.fn().mockResolvedValue(null),
    fetchStorageQuotas: vi.fn().mockResolvedValue(null),
    fetchCleanupHistory: vi.fn().mockResolvedValue([]),
    fetchExportTopology: vi.fn().mockResolvedValue(null),
    getExportDownloadUrl: vi.fn().mockReturnValue('/api/v1/projects/p1/exports/exp1/download'),
    getExportVideoUrl: vi.fn().mockReturnValue('/api/v1/projects/p1/exports/exp1/video'),
  };
});

import { SettingsManager } from '../features/settings/SettingsManager';
import { ExportInspectionDrawer } from '../features/exports/ExportInspectionDrawer';

describe('P4.1 Phase 3: Settings & Diagnostics Integration', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders Hardware Acceleration card with CPU as default and disables unsupported hardware', async () => {
    render(<SettingsManager />);

    // Switch to performance tab
    const perfTabBtn = await screen.findByRole('button', { name: /performance/i });
    fireEvent.click(perfTabBtn);

    // Verify card title is rendered
    expect(await screen.findByText(/Hardware Acceleration & Video Encoding/i)).toBeInTheDocument();

    // Verify CPU mode is default and checked
    const cpuRadio = screen.getByDisplayValue('cpu') as HTMLInputElement;
    expect(cpuRadio).toBeInTheDocument();
    expect(cpuRadio.checked).toBe(true);

    // Verify Auto mode is enabled
    const autoRadio = screen.getByDisplayValue('auto') as HTMLInputElement;
    expect(autoRadio).toBeInTheDocument();
    expect(autoRadio.disabled).toBe(false);

    // Verify QSV mode is enabled (since Intel QSV is verified in mock)
    const qsvRadio = screen.getByDisplayValue('qsv') as HTMLInputElement;
    expect(qsvRadio).toBeInTheDocument();
    expect(qsvRadio.disabled).toBe(false);

    // Verify NVENC & AMF modes are disabled and marked Unsupported Hardware
    const nvencRadio = screen.getByDisplayValue('nvenc') as HTMLInputElement;
    expect(nvencRadio).toBeInTheDocument();
    expect(nvencRadio.disabled).toBe(true);

    const amfRadio = screen.getByDisplayValue('amf') as HTMLInputElement;
    expect(amfRadio).toBeInTheDocument();
    expect(amfRadio.disabled).toBe(true);

    const unsupportedBadges = screen.getAllByText(/Unsupported Hardware/i);
    expect(unsupportedBadges.length).toBeGreaterThanOrEqual(2);
  });

  it('submits updated acceleration_mode to API without losing other preferences', async () => {
    render(<SettingsManager />);

    const perfTabBtn = await screen.findByRole('button', { name: /performance/i });
    fireEvent.click(perfTabBtn);

    // Select Auto mode
    const autoRadio = screen.getByDisplayValue('auto');
    fireEvent.click(autoRadio);

    // Submit form
    const saveBtn = screen.getByRole('button', { name: /save performance settings/i });
    fireEvent.click(saveBtn);

    await waitFor(() => {
      expect(apiClient.updateAppSettings).toHaveBeenCalledWith(
        expect.objectContaining({
          default_export_preferences: expect.objectContaining({
            acceleration_mode: 'auto',
            resolution: '1080x1920',
            codec: 'libx264',
          }),
        })
      );
    });
  });

  it('renders Hardware Acceleration Diagnostics card with GPU details and re-probe button', async () => {
    render(<SettingsManager />);

    // Switch to diagnostics tab
    const diagTabBtn = await screen.findByRole('button', { name: /diagnostics/i });
    fireEvent.click(diagTabBtn);

    // Verify GPU and probe card rendered
    expect(await screen.findByText(/Hardware Acceleration & GPU Encoders/i)).toBeInTheDocument();
    expect(screen.getByText('Intel(R) UHD Graphics')).toBeInTheDocument();
    expect(screen.getByText(/h264_qsv/i)).toBeInTheDocument();
    expect(screen.getByText(/hevc_qsv/i)).toBeInTheDocument();
    expect(screen.getByText(/h264_nvenc/i)).toBeInTheDocument();

    // Verify Re-Probe Encoders button calls probe API
    const probeBtn = screen.getByRole('button', { name: /re-probe encoders/i });
    fireEvent.click(probeBtn);

    await waitFor(() => {
      expect(apiClient.probeHardwareAcceleration).toHaveBeenCalled();
    });
  });

  it('renders ExportInspectionDrawer with Hardware ASIC badge and throughput telemetry', async () => {
    const mockExportItem: ExportItem = {
      id: 'exp_p4_1_qsv',
      project_id: 'proj_1',
      batch_id: null,
      output_filename: 'Visionquest_qsv.mp4',
      target_aspect_ratio: '9:16',
      target_width: 1080,
      target_height: 1920,
      fps: 30.0,
      duration_seconds: 5.0,
      file_size_bytes: 4500000,
      status: 'completed',
      validation_status: 'valid',
      validation_details: {
        is_valid: true,
        duration: 5.0,
        width: 1080,
        height: 1920,
        video_codec: 'h264',
        audio_codec: 'aac',
        pix_fmt: 'yuv420p',
        playable: true,
        errors: [],
      } as any,
      acceleration_mode: 'qsv',
      encoder_requested: 'h264_qsv',
      encoder_used: 'h264_qsv',
      encode_fps: 54.3,
      created_at: '2026-11-22T12:00:00Z',
      completed_at: '2026-11-22T12:00:05Z',
    } as unknown as ExportItem;

    render(
      <ExportInspectionDrawer
        isOpen={true}
        onClose={vi.fn()}
        exportItem={mockExportItem}
        projectId="proj_1"
      />
    );

    // Verify hardware ASIC badge and details
    expect(screen.getByText(/Hardware ASIC/i)).toBeInTheDocument();
    expect(screen.getByText('Intel Quick Sync (H.264)')).toBeInTheDocument();
    expect(screen.getByText('54.3 FPS')).toBeInTheDocument();
    expect(screen.getByText('Hybrid Hardware Encoding')).toBeInTheDocument();
  });

  it('renders ExportInspectionDrawer with CPU Fallback alert when fallback occurred', async () => {
    const mockExportFallback: ExportItem = {
      id: 'exp_p4_1_fallback',
      project_id: 'proj_1',
      batch_id: null,
      output_filename: 'Visionquest_fallback.mp4',
      target_aspect_ratio: '9:16',
      target_width: 1080,
      target_height: 1920,
      fps: 30.0,
      duration_seconds: 5.0,
      file_size_bytes: 4200000,
      status: 'completed',
      validation_status: 'valid',
      validation_details: {
        is_valid: true,
        duration: 5.0,
        width: 1080,
        height: 1920,
        video_codec: 'h264',
        audio_codec: 'aac',
        pix_fmt: 'yuv420p',
        playable: true,
        errors: [],
        fallback: {
          occurred: true,
          reason: 'QSV hardware context failed to initialize; safely fell back to CPU libx264',
        },
      } as any,
      acceleration_mode: 'qsv',
      encoder_requested: 'h264_qsv',
      encoder_used: 'libx264',
      encode_fps: 33.7,
      created_at: '2026-11-22T12:00:00Z',
      completed_at: '2026-11-22T12:00:05Z',
    } as unknown as ExportItem;

    render(
      <ExportInspectionDrawer
        isOpen={true}
        onClose={vi.fn()}
        exportItem={mockExportFallback}
        projectId="proj_1"
      />
    );

    // Verify CPU Fallback badge and alert reason
    expect(screen.getByText(/CPU Fallback/i)).toBeInTheDocument();
    expect(screen.getByText(/Hardware Fallback Triggered:/i)).toBeInTheDocument();
    expect(screen.getByText(/QSV hardware context failed to initialize/i)).toBeInTheDocument();
    expect(screen.getByText('CPU (libx264)')).toBeInTheDocument();
  });
});
