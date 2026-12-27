import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { SetupDiagnosticsView } from '../features/setup/SetupDiagnosticsView';
import * as apiClient from '../services/apiClient';

describe('Phase 15: Setup Diagnostics & Adaptive Resource Manager UI', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders verified FFmpeg filters, Ollama status, and allows switching resource profile', async () => {
    vi.spyOn(apiClient, 'fetchSetupDiagnostics').mockResolvedValue({
      generated_at: '2026-12-03T00:00:00Z',
      project_root: 'D:\\ZezEdit',
      os_edition: 'Windows 11',
      os_version: '10.0',
      architecture: 'AMD64',
      cpu_model: 'Intel Core i3-1220P',
      logical_processors: 12,
      ram_total_bytes: 20 * 1024 ** 3,
      ram_available_bytes: 10 * 1024 ** 3,
      disk_total_bytes: 200 * 1024 ** 3,
      disk_free_bytes: 100 * 1024 ** 3,
      python_interpreters: [],
      node_version: 'v24.18.1',
      npm_version: '12.2.0',
      ffmpeg_version: '9.1',
      ffprobe_version: '9.1',
      git_version: '2.55.0',
      gpu_capabilities: {
        detected_gpus: [{ name: 'Intel(R) UHD Graphics' }],
        intel_qsv_available: true,
        nvidia_gpu_detected: false,
        nvidia_driver_available: false,
        nvidia_driver_version: null,
        cuda_runtime_available: false,
        cuda_version: null,
        pytorch_cuda_installed: false,
        vram_total_mb: null,
        heavy_local_diffusion_compatible: false,
        compatibility_note: 'CPU + Intel QSV only.',
      },
      database_integrity_ok: true,
      env_file_present: true,
      model_weights_auto_download: false,
      remote_gpu_requires_explicit_consent: true,
      recent_setup_logs: [],
      safety_notices: [],
    });
    vi.spyOn(apiClient, 'fetchSetupDependencies').mockResolvedValue([]);
    vi.spyOn(apiClient, 'fetchManagedEnvironments').mockResolvedValue([]);
    vi.spyOn(apiClient, 'fetchSetupProfiles').mockResolvedValue([]);
    vi.spyOn(apiClient, 'fetchHardwareCapabilities').mockResolvedValue({
      generated_at: '2026-12-03T00:00:00Z',
      os_name: 'Windows',
      os_version: '10.0',
      architecture: 'AMD64',
      cpu_model: 'Intel Core i3-1220P',
      logical_cores: 12,
      ram_total_gb: 19.7,
      ram_available_gb: 10.2,
      disk_free_gb: 111.5,
      model_cache_bytes: 0,
      python_version: '3.14.6',
      python_executable: 'D:\\ZezEdit\\backend\\.venv\\Scripts\\python.exe',
      node_version: 'v24.18.1',
      npm_version: '12.2.0',
      detected_gpus: [{ name: 'Intel(R) UHD Graphics' }],
      nvidia_gpu_detected: false,
      cuda_verified: false,
      ffmpeg: {
        ffmpeg_available: true,
        ffprobe_available: true,
        verified_encoders: ['libx264', 'h264_qsv'],
        active_encoder_family: 'qsv',
        filters: {
          loudnorm: { name: 'loudnorm', listed: true, verified: true },
          rubberband: { name: 'rubberband', listed: true, verified: true },
          bass: { name: 'bass', listed: true, verified: true },
          treble: { name: 'treble', listed: true, verified: true },
        },
      },
      inference_providers: [
        {
          provider_id: 'opencv_cpu',
          installed: true,
          verified: true,
          version: '5.0.0',
          backend_detail: 'CPU OpenCV',
        },
      ],
      ollama: {
        executable_found: true,
        service_reachable: true,
        base_url: 'http://127.0.0.1:11434',
        installed_models: ['qwen3-vl:4b-instruct'],
        auto_pull_models: false,
        status_note: 'Ollama reachable with 1 local model(s); auto-download disabled.',
      },
      recommended_profile: 'balanced',
      active_limits: {
        profile: 'balanced',
        auto_selected: true,
        max_concurrent_jobs: 1,
        max_resolution_height: 1080,
        prefer_hardware_encoder: true,
        allow_gpu_inference: false,
        min_free_ram_gb: 3.0,
        rationale: 'Moderate resources with verified QSV encoding.',
      },
    });
    const updateSpy = vi.spyOn(apiClient, 'updateResourceProfile').mockResolvedValue({
      profile: 'lite',
      auto_selected: false,
      max_concurrent_jobs: 1,
      max_resolution_height: 720,
      prefer_hardware_encoder: true,
      allow_gpu_inference: false,
      min_free_ram_gb: 2.5,
      rationale: 'CPU-first conservative limits.',
    });

    render(<SetupDiagnosticsView />);
    expect(await screen.findByTestId('diagnostics-summary-cards')).toBeInTheDocument();
    expect(screen.getByText('Core Runtime')).toBeInTheDocument();
    expect(screen.getByText('AI & Voice Engines')).toBeInTheDocument();
    expect(screen.getByText('Storage & Database')).toBeInTheDocument();
    expect(screen.getByText(/Adaptive Resource Profile & Verified Capabilities/i)).toBeInTheDocument();
    expect(screen.getByText(/loudnorm: verified/i)).toBeInTheDocument();
    expect(screen.getByText(/rubberband: verified/i)).toBeInTheDocument();
    expect(screen.getByText('Ollama Reachable')).toBeInTheDocument();

    // Technical details are collapsed by default to keep Diagnostics calm and readable (ZE-20.3)
    expect(screen.queryByText('Dependency Health')).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId('toggle-diagnostics-technical'));
    expect(screen.getByText('Dependency Health')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Lite' }));
    expect(updateSpy).toHaveBeenCalledWith({ profile: 'lite' });
  });
});
