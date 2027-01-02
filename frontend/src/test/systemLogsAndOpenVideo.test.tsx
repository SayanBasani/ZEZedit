import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { WorkingQueueView } from '../features/queue/WorkingQueueView';
import { LogRetentionCard } from '../features/settings/LogRetentionCard';

vi.mock('../services/apiClient', () => ({
  fetchJobs: vi.fn().mockResolvedValue({
    items: [
      {
        id: 'job_render_1',
        project_id: 'p1',
        media_asset_id: 'vid_mashle_04',
        video_title: 'Mashle Ep 4',
        job_type: 'timeline_render',
        status: 'running',
        priority: 100,
        progress_pct: 48,
        current_stage: 'rendering_timeline',
        input_config: {},
        result_metadata: {},
        retry_count: 0,
        max_attempts: 3,
        created_at: '2026-12-29T04:00:00Z',
        updated_at: '2026-12-29T04:00:15Z',
      },
    ],
  }),
  fetchQueueStats: vi.fn().mockResolvedValue({
    total_jobs: 1,
    running: 1,
    paused: 0,
    queued: 0,
    completed: 0,
    failed: 0,
    cancelled: 0,
  }),
  fetchJobLogs: vi.fn().mockResolvedValue({ job_id: 'job_render_1', logs: [] }),
  fetchSystemLogs: vi.fn().mockResolvedValue({
    items: [
      {
        ts: '2026-12-29T04:00:10Z',
        level: 'WARNING',
        module: 'zezedit.anomaly',
        message: 'Fallback activated cleanly',
        job_id: 'job_render_1',
        stage: 'rendering_timeline',
        anomaly: 'fallback_activated',
      },
    ],
    total: 1,
    page: 1,
    page_size: 100,
    total_pages: 1,
    total_bytes: 2048,
    archive_count: 2,
    retention: { max_total_mb: 40, max_age_days: 14 },
  }),
  fetchLogStats: vi.fn().mockResolvedValue({
    log_dir: 'D:/ZezEdit/storage/logs',
    total_bytes: 4096,
    archive_count: 1,
    file_count: 3,
    files: [],
    retention: { max_total_mb: 40, max_age_days: 14 },
  }),
  updateLogRetention: vi.fn().mockResolvedValue({
    retention: { max_total_mb: 25, max_age_days: 30 },
    pruned_files: 1,
    reclaimed_bytes: 1024,
  }),
  clearSystemLogs: vi.fn().mockResolvedValue({ cleared_files: 2, reclaimed_bytes: 4096 }),
  downloadDiagnosticBundle: vi.fn().mockResolvedValue('zezedit-diagnostics.zip'),
  cancelJob: vi.fn(),
  deleteJob: vi.fn(),
  deleteJobHistory: vi.fn(),
  pauseJob: vi.fn(),
  restartJob: vi.fn(),
  resumeJob: vi.fn(),
  retryJob: vi.fn(),
}));

describe('ZE-29.8 Processes Log Viewer, Open Video & Log Retention', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('opens video directly from rendering row and opens searchable All System Logs viewer', async () => {
    const onOpenVideo = vi.fn();
    render(<WorkingQueueView onOpenVideo={onOpenVideo} />);

    // 1-Click Open Video works even while job status is 'running'
    const openBtn = await screen.findByRole('button', { name: 'Open Video' });
    fireEvent.click(openBtn);
    expect(onOpenVideo).toHaveBeenCalledWith('vid_mashle_04');

    // View All Logs button opens SystemLogsModal and displays anomaly badge
    fireEvent.click(screen.getByRole('button', { name: /View All Logs/i }));
    await waitFor(() => {
      expect(screen.getByRole('dialog', { name: /System Logs Viewer/i })).toBeInTheDocument();
      expect(screen.getByText('fallback_activated')).toBeInTheDocument();
      expect(screen.getByText('Fallback activated cleanly')).toBeInTheDocument();
    });
  });

  it('saves retention policy and triggers diagnostic bundle export in LogRetentionCard', async () => {
    const api = await import('../services/apiClient');
    render(<LogRetentionCard />);

    await waitFor(() => {
      expect(screen.getByText(/1 archive\(s\)/i)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText('Max Log Storage Cap'), { target: { value: '25' } });
    fireEvent.change(screen.getByLabelText('Auto-Prune Archive Age'), { target: { value: '30' } });
    fireEvent.click(screen.getByRole('button', { name: /Save Retention Policy/i }));

    await waitFor(() => {
      expect(api.updateLogRetention).toHaveBeenCalledWith({ max_total_mb: 25, max_age_days: 30 });
    });

    fireEvent.click(screen.getByRole('button', { name: /Export Diagnostic Bundle/i }));
    await waitFor(() => {
      expect(api.downloadDiagnosticBundle).toHaveBeenCalledTimes(1);
    });
  });
});
