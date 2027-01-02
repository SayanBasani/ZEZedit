import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DependencyToolsManager } from '../features/setup/DependencyToolsManager';
import * as apiClient from '../services/apiClient';
import * as feedbackDialog from '../components/system/FeedbackDialog';

const mockTools: apiClient.ManagedToolItem[] = [
  {
    id: 'pkg:fastapi',
    name: 'fastapi',
    category: 'python_package',
    description: 'Core REST API framework.',
    installed: true,
    status: 'protected',
    version: '0.115.0',
    path: 'D:\\ZezEdit\\backend\\.venv',
    size_bytes: 2048000,
    required: true,
    protected_from_delete: true,
    allowed_actions: ['upgrade', 'reinstall'],
  },
  {
    id: 'cli:demucs',
    name: 'demucs CLI',
    category: 'external_cli',
    description: 'Optional stem separator.',
    installed: false,
    status: 'optional_missing',
    version: null,
    path: null,
    size_bytes: 0,
    required: false,
    protected_from_delete: false,
    allowed_actions: ['install'],
  },
  {
    id: 'model:kokoro-v1.0',
    name: 'kokoro-v1.0',
    category: 'model_weight',
    description: 'Offline Kokoro-82M weights.',
    installed: true,
    status: 'installed',
    version: '1.0',
    path: 'D:\\ZezEdit\\storage\\models\\tts\\kokoro',
    size_bytes: 337000000,
    required: false,
    protected_from_delete: false,
    allowed_actions: ['reinstall', 'delete'],
  },
];

describe('DependencyToolsManager (ZE-29.2)', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(apiClient, 'fetchManagedTools').mockResolvedValue(mockTools);
    vi.spyOn(feedbackDialog, 'confirmDialog').mockResolvedValue(true);
    vi.spyOn(feedbackDialog, 'notifyToast').mockImplementation(() => {});
  });

  it('lists tools, filters by category/search, triggers install job with live progress and logs drawer', async () => {
    vi.spyOn(apiClient, 'triggerManagedToolAction').mockResolvedValue({
      job_id: 'tool_job_1',
      tool_id: 'cli:demucs',
      action: 'install',
      status: 'running',
      progress_pct: 45,
      stage_label: 'Running install: demucs CLI',
      downloaded_mb: 12.5,
      total_mb: 30.0,
      speed_mbps: 2.5,
      eta_seconds: 7.0,
      logs: ['Collecting demucs', 'Downloading demucs-4.0.1.tar.gz (30.0 MB)'],
    });

    render(<DependencyToolsManager />);

    await waitFor(() => {
      expect(screen.getByTestId('tool-row-pkg:fastapi')).toBeTruthy();
      expect(screen.getByTestId('tool-row-cli:demucs')).toBeTruthy();
      expect(screen.getByTestId('tool-row-model:kokoro-v1.0')).toBeTruthy();
    });

    // Category filter: External CLIs
    fireEvent.click(screen.getByRole('button', { name: 'External CLIs' }));
    expect(screen.queryByTestId('tool-row-pkg:fastapi')).toBeNull();
    expect(screen.getByTestId('tool-row-cli:demucs')).toBeTruthy();

    // Trigger Install on demucs CLI
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));

    await waitFor(() => {
      const card = screen.getByTestId('tool-job-progress-card');
      expect(card.textContent).toContain('45%');
      expect(card.textContent).toContain('12.5 / 30.0 MB');
      expect(card.textContent).toContain('2.50 MB/s');
      expect(card.textContent).toContain('ETA 7s');
    });

    // Expand logs drawer
    fireEvent.click(screen.getByTestId('tool-job-logs-toggle'));
    const drawer = screen.getByTestId('tool-job-logs-drawer');
    expect(drawer.textContent).toContain('Downloading demucs-4.0.1.tar.gz');
  });
});
