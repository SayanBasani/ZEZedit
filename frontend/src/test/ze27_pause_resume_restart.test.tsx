import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';

import { ProcessesManagerView } from '../features/queue/WorkingQueueView';
import * as apiClient from '../services/apiClient';
import { JobItem } from '../types/projects';
import { QueueStats, JobLogs } from '../types/system';

describe('Phase 27: Pause, Play/Resume, Restart & Cancel UI Controls', () => {
  const mockJobs: JobItem[] = [
    {
      id: 'job_active_1',
      project_id: 'default',
      media_asset_id: 'asset_1',
      video_title: 'Fight_Scene.mkv',
      job_type: 'timeline_render',
      status: 'running',
      priority: 100,
      progress_pct: 42,
      current_stage: 'encoding_timeline',
      worker_id: 'local',
      worker_pid: 9999,
      input_config: {},
      result_metadata: null,
      error_message: null,
      retry_count: 0,
      max_attempts: 3,
      created_at: '2026-12-28T04:00:00Z',
      started_at: '2026-12-28T04:00:02Z',
      completed_at: null,
      cancellation_requested_at: null,
      cancelled_at: null,
      updated_at: '2026-12-28T04:01:00Z',
      elapsed_seconds: 58,
      estimated_remaining_seconds: 40,
    },
    {
      id: 'job_paused_2',
      project_id: 'default',
      media_asset_id: 'asset_1',
      video_title: 'Fight_Scene.mkv',
      job_type: 'media_analysis',
      status: 'paused',
      priority: 100,
      progress_pct: 55,
      current_stage: 'paused (transcribing_speech)',
      worker_id: 'local',
      worker_pid: 8888,
      input_config: {},
      result_metadata: null,
      error_message: null,
      retry_count: 0,
      max_attempts: 3,
      created_at: '2026-12-28T03:55:00Z',
      started_at: '2026-12-28T03:55:02Z',
      completed_at: null,
      cancellation_requested_at: null,
      cancelled_at: null,
      updated_at: '2026-12-28T03:56:00Z',
      elapsed_seconds: 60,
      estimated_remaining_seconds: 30,
    },
  ];

  const mockStats: QueueStats = {
    total_jobs: 2,
    queued: 0,
    running: 1,
    paused: 1,
    completed: 0,
    failed: 0,
    cancelled: 0,
    by_type: { timeline_render: 1, media_analysis: 1 },
    active_job_ids: ['job_active_1', 'job_paused_2'],
  };

  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(apiClient, 'fetchJobs').mockResolvedValue({ items: mockJobs, total: 2 });
    vi.spyOn(apiClient, 'fetchQueueStats').mockResolvedValue(mockStats);
    const mockLogs: JobLogs = {
      job_id: 'job_active_1',
      job_type: 'timeline_render',
      status: 'running',
      progress_percent: 42,
      current_stage: 'encoding_timeline',
      logs: [],
      error_message: null,
      created_at: '2026-12-28T04:00:00Z',
      started_at: '2026-12-28T04:00:02Z',
      completed_at: null,
    };
    vi.spyOn(apiClient, 'fetchJobLogs').mockResolvedValue(mockLogs);
    vi.spyOn(apiClient, 'pauseJob').mockResolvedValue({ ...mockJobs[0], status: 'paused' });
    vi.spyOn(apiClient, 'resumeJob').mockResolvedValue({ ...mockJobs[1], status: 'running' });
    vi.spyOn(apiClient, 'restartJob').mockResolvedValue({ ...mockJobs[0], id: 'job_restarted_3', status: 'queued', progress_pct: 0 });
    vi.spyOn(apiClient, 'cancelJob').mockResolvedValue({ ...mockJobs[0], status: 'cancelled' });
  });

  it('invokes pauseJob, resumeJob, restartJob and filters by Paused status', async () => {
    render(<ProcessesManagerView />);

    await waitFor(() => {
      expect(screen.getByText('job_active_1')).toBeInTheDocument();
      expect(screen.getByText('job_paused_2')).toBeInTheDocument();
    });

    const pauseBtn = screen.getByRole('button', { name: 'Pause Process' });
    fireEvent.click(pauseBtn);
    await waitFor(() => {
      expect(apiClient.pauseJob).toHaveBeenCalledWith('job_active_1');
    });

    const resumeBtn = screen.getByRole('button', { name: 'Resume Process' });
    fireEvent.click(resumeBtn);
    await waitFor(() => {
      expect(apiClient.resumeJob).toHaveBeenCalledWith('job_paused_2');
    });

    const restartBtns = screen.getAllByRole('button', { name: 'Restart Process' });
    fireEvent.click(restartBtns[0]);
    await waitFor(() => {
      expect(apiClient.restartJob).toHaveBeenCalledWith('job_active_1');
    });

    // Click Paused filter button to verify paused filtering
    const pausedFilterBtn = screen.getByRole('button', { name: 'paused' });
    fireEvent.click(pausedFilterBtn);
    await waitFor(() => {
      expect(screen.getByText('job_paused_2')).toBeInTheDocument();
      expect(screen.queryByText('job_active_1')).not.toBeInTheDocument();
    });
  });
});
