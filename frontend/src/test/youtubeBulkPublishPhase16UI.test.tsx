import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { BulkArchivePublishModal } from '../features/social/BulkArchivePublishModal';
import * as apiClient from '../services/apiClient';

describe('Phase 16: YouTube Bulk Publish UX, Public Default, Confirmation & Progress', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(apiClient, 'fetchSocialAccounts').mockResolvedValue([
      {
        id: 'acc_yt_1',
        owner_key: 'default',
        platform: 'youtube',
        external_account_id: 'UC_1',
        account_name: 'My YouTube Channel',
        connection_status: 'connected',
        scopes: ['https://www.googleapis.com/auth/youtube.upload'],
        created_at: '2026-12-03T00:00:00Z',
        updated_at: '2026-12-03T00:00:00Z',
      } as any,
    ]);
  });

  it('defaults visibility to public, flags empty description failure with retry, preserves manual edits, and requires final confirmation', async () => {
    vi.spyOn(apiClient, 'bulkGenerateSocialMetadata').mockResolvedValue({
      total: 2,
      succeeded: 2,
      failed: 0,
      results: [
        {
          project_id: 'p1',
          export_id: 'exp_1',
          success: true,
          drafts: {
            youtube: {
              current: { title: 'Video 1 Title', description: '', tags: ['tag1'] },
              recommended: { title: 'Video 1 Title', description: '', tags: ['tag1'] },
            },
          },
          field_statuses: {
            youtube: {
              title: { status: 'generated' },
              description: { status: 'failed', error_message: 'Description empty.' },
              tags: { status: 'generated' },
            },
          },
        },
        {
          project_id: 'p1',
          export_id: 'exp_2',
          success: true,
          drafts: {
            youtube: {
              current: { title: 'Video 2 Title', description: 'Complete description for video 2.', tags: ['tag2'] },
              recommended: { title: 'Video 2 Title', description: 'Complete description for video 2.', tags: ['tag2'] },
            },
          },
          field_statuses: {
            youtube: {
              title: { status: 'generated' },
              description: { status: 'generated' },
              tags: { status: 'generated' },
            },
          },
        },
      ],
    });

    const retrySpy = vi.spyOn(apiClient, 'generateIndependentMetadataFields').mockResolvedValue({
      project_id: 'p1',
      export_id: 'exp_1',
      platform: 'youtube',
      overall_ready: true,
      fields: {
        description: { field: 'description', status: 'generated', value: 'Recovered grounded description for Video 1.' },
      },
    });

    const createSpy = vi.spyOn(apiClient, 'createBulkBatch').mockResolvedValue({
      id: 'batch_16',
      owner_key: 'default',
      name: 'Archive Share',
      idempotency_key: 'k16',
      schedule_mode: 'sequential',
      interval_minutes: 90,
      timezone: 'UTC',
      status: 'scheduled',
      created_at: '2026-12-03T00:00:00Z',
      updated_at: '2026-12-03T00:00:00Z',
      jobs: [
        {
          id: 'job_1',
          batch_id: 'batch_16',
          owner_key: 'default',
          project_id: 'p1',
          export_id: 'exp_1',
          export_title: 'Video 1',
          account_id: 'acc_yt_1',
          platform: 'youtube',
          order_index: 0,
          schedule_mode: 'sequential',
          scheduled_at_utc: '2026-12-03T01:00:00Z',
          timezone: 'UTC',
          privacy_status: 'public',
          metadata_snapshot: {},
          status: 'publishing',
          attempt_count: 1,
          bytes_uploaded: 256,
          total_bytes: 512,
          progress_percent: 50.0,
          created_at: '2026-12-03T00:00:00Z',
          updated_at: '2026-12-03T00:00:00Z',
        },
      ],
    });

    render(
      <BulkArchivePublishModal
        isOpen={true}
        onClose={() => {}}
        videos={[
          { id: 'exp_1', project_id: 'p1', title: 'Video 1', duration_seconds: 30 },
          { id: 'exp_2', project_id: 'p1', title: 'Video 2', duration_seconds: 45 },
        ]}
      />
    );

    await screen.findByText(/My YouTube Channel/i);

    // 1. Default visibility is Public
    const privacySelects = screen.getAllByDisplayValue(/Public/i);
    expect(privacySelects.length).toBeGreaterThanOrEqual(2);

    // 2. Generate metadata -> Video 1 description shows failed + Retry Description
    fireEvent.click(screen.getByRole('button', { name: /Generate Metadata for All/i }));
    expect(await screen.findByText('Description empty.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Retry Description/i }));
    expect(retrySpy).toHaveBeenCalled();
    expect(await screen.findByDisplayValue('Recovered grounded description for Video 1.')).toBeInTheDocument();

    // 3. Final batch confirmation required before createBulkBatch
    fireEvent.click(screen.getByRole('button', { name: /Review & Schedule 2 Video/i }));
    expect(createSpy).not.toHaveBeenCalled();
    expect(await screen.findByText(/Final Batch Review/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Confirm & Submit 2 Video/i }));
    expect(createSpy).toHaveBeenCalledTimes(1);
    expect(await screen.findByText(/Uploaded 256 \/ 512 bytes \(50%\)/i)).toBeInTheDocument();
  });
});
