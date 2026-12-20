import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { BulkArchivePublishModal } from '../features/social/BulkArchivePublishModal';
import * as apiClient from '../services/apiClient';

describe('Phase 21: Bulk Progress, Asia/Kolkata Canonicalization & Manual Upload UI', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    window.sessionStorage.clear();
  });

  it('transitions BulkArchivePublishModal to dedicated progress screen for 3 videos and persists batch ID', async () => {
    vi.spyOn(apiClient, 'fetchSocialAccounts').mockResolvedValue([
      {
        id: 'acc_yt_1',
        platform: 'youtube',
        account_name: 'Demo YT',
        account_id: 'UC_DEMO',
        connection_status: 'connected',
      } as any,
    ]);
    const createBatchSpy = vi.spyOn(apiClient, 'createBulkBatch').mockResolvedValue({
      id: 'spbatch_p21_3',
      owner_key: 'default',
      name: 'Archive Share (3 videos)',
      idempotency_key: 'k1',
      schedule_mode: 'immediate',
      timezone: 'Asia/Kolkata',
      start_at_utc: '2026-12-04T00:00:00Z',
      status: 'publishing',
      created_at: '2026-12-04T00:00:00Z',
      updated_at: '2026-12-04T00:00:00Z',
      jobs: [
        { id: 'j1', export_id: 'e1', export_title: 'Clip 1', platform: 'youtube', status: 'published', remote_media_id: 'yt_1', total_bytes: 1000, bytes_uploaded: 1000, progress_percent: 100 },
        { id: 'j2', export_id: 'e2', export_title: 'Clip 2', platform: 'youtube', status: 'publishing', total_bytes: 1000, bytes_uploaded: 500, progress_percent: 50 },
        { id: 'j3', export_id: 'e3', export_title: 'Clip 3', platform: 'youtube', status: 'scheduled', total_bytes: 0, bytes_uploaded: 0, progress_percent: 0 },
      ],
    } as any);

    render(
      <BulkArchivePublishModal
        isOpen={true}
        onClose={() => {}}
        videos={[
          { id: 'e1', project_id: 'p1', title: 'Clip 1' },
          { id: 'e2', project_id: 'p1', title: 'Clip 2' },
          { id: 'e3', project_id: 'p1', title: 'Clip 3' },
        ]}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Demo YT/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Review & Schedule 3 Video/i }));
    fireEvent.click(screen.getByRole('button', { name: /Confirm & Submit 3 Video/i }));

    await waitFor(() => {
      expect(createBatchSpy).toHaveBeenCalledTimes(1);
    });
    expect(createBatchSpy.mock.calls[0][0].items).toHaveLength(3);

    // Dedicated progress screen replaces configuration form
    expect(screen.getByText(/Batch Progress \(spbatch_p21_3\)/i)).toBeInTheDocument();
    expect(screen.getByText('yt_1')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Start New Batch' })).toBeInTheDocument();
    expect(window.sessionStorage.getItem('zezedit_active_bulk_batch_id')).toBe('spbatch_p21_3');
  });
});
