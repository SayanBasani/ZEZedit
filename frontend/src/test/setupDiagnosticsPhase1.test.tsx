import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { SetupDiagnosticsView } from '../features/setup/SetupDiagnosticsView';
import * as apiClient from '../services/apiClient';

describe('Phase 1: SetupDiagnosticsView', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders system overview, dependency health, profiles, environments, and safety notices', async () => {
    vi.spyOn(apiClient, 'fetchSetupDiagnostics').mockResolvedValue({
      generated_at: '2026-12-03T08:00:00Z',
      project_root: 'D:\\ZezEdit',
      os_edition: 'Windows',
      os_version: 'Windows-11-10.0.22631',
      architecture: 'AMD64',
      cpu_model: '12th Gen Intel Core i3-1220P',
      logical_processors: 12,
      ram_total_bytes: 20 * 1024 ** 3,
      ram_available_bytes: 8 * 1024 ** 3,
      disk_total_bytes: 500 * 1024 ** 3,
      disk_free_bytes: 120 * 1024 ** 3,
      python_interpreters: [
        {
          path: 'D:\\ZezEdit\\backend\\.venv\\Scripts\\python.exe',
          version: '3.14.6',
          source: 'backend/.venv',
          is_active_backend: true,
          compatible_with_core: true,
          compatible_with_ai_envs: false,
        },
      ],
      node_version: 'v24.18.1',
      npm_version: '12.2.0',
      ffmpeg_version: '9.1',
      ffprobe_version: '9.1',
      git_version: 'git version 2.47.0',
      gpu_capabilities: {
        detected_gpus: [{ name: 'Intel(R) UHD Graphics', vendor: 'Intel', driver_version: '31.0' }],
        intel_qsv_available: true,
        nvidia_gpu_detected: false,
        nvidia_driver_available: false,
        nvidia_driver_version: null,
        cuda_runtime_available: false,
        cuda_version: null,
        pytorch_cuda_installed: false,
        vram_total_mb: null,
        heavy_local_diffusion_compatible: false,
        compatibility_note: 'No NVIDIA CUDA GPU detected.',
      },
      database_integrity_ok: true,
      env_file_present: true,
      model_weights_auto_download: false,
      remote_gpu_requires_explicit_consent: true,
      recent_setup_logs: ['setup_20261203.log'],
      safety_notices: ['Optional AI model weights are never downloaded automatically.'],
    });

    vi.spyOn(apiClient, 'fetchSetupProfiles').mockResolvedValue([
      {
        id: 'Core',
        name: 'Core Application',
        description: 'FastAPI backend & React UI',
        required: true,
        target_environment: 'backend/.venv',
        requires_model_download: false,
        gpu_acceleration_supported: false,
        hardware_notes: 'Runs on CPU',
        dependencies: [],
      },
      {
        id: 'Stylizer',
        name: 'AI Video Stylization',
        description: 'Isolated V2V runtime',
        required: false,
        target_environment: 'envs/stylizer-wan',
        requires_model_download: true,
        gpu_acceleration_supported: true,
        hardware_notes: 'Requires NVIDIA GPU or Remote GPU',
        dependencies: [],
      },
    ]);

    vi.spyOn(apiClient, 'fetchSetupDependencies').mockResolvedValue([
      {
        name: 'fastapi',
        required_version: '>=0.115.0,<1.0.0',
        installed_version: '0.162.4',
        status: 'ok',
        required: true,
        profile: 'Core',
        target_environment: 'backend/.venv',
        supported_python: '>=3.11',
        license: 'MIT',
        source: 'backend/pyproject.toml',
        requires_model_download: false,
        gpu_acceleration_supported: false,
        verification_method: 'import fastapi',
        repair_hint: null,
      },
    ]);

    vi.spyOn(apiClient, 'fetchManagedEnvironments').mockResolvedValue([
      {
        name: 'stylizer-wan',
        path: 'D:\\ZezEdit\\envs\\stylizer-wan',
        exists: false,
        python_version: null,
        expected_python_spec: '>=3.10,<3.13',
        python_compatible: null,
        installed_packages_count: 0,
        health_status: 'not_installed',
        repair_available: true,
        notes: 'Optional isolated environment not provisioned.',
      },
    ]);

    render(<SetupDiagnosticsView />);

    await waitFor(() => {
      expect(screen.getByText(/ZEZ Setup & Runtime Diagnostics/i)).toBeInTheDocument();
      expect(screen.getByText(/Optional AI weights are never auto-downloaded/i)).toBeInTheDocument();
    });

    // Expand collapsed Technical Details (ZE-20.3)
    fireEvent.click(screen.getByTestId('toggle-diagnostics-technical'));
    expect(screen.getByText('fastapi')).toBeInTheDocument();
    expect(screen.getByText('stylizer-wan')).toBeInTheDocument();
    expect(screen.getByText('setup_20261203.log')).toBeInTheDocument();

    // Profile filter button works
    fireEvent.click(screen.getByRole('button', { name: 'Stylizer' }));
    expect(screen.queryByText('fastapi')).not.toBeInTheDocument();
  });
});
