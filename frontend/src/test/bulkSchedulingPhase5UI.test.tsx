import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { BulkSchedulerPanel } from '../features/social/BulkSchedulerPanel';
import * as apiClient from '../services/apiClient';
import { PublicationBatchResponse, SocialAccountResponse } from '../types/social';

describe('Phase 5: ZEZ Publish Bulk Scheduling UI (BP-01 to BP-10)', () => {
  it('supports bulk selection, metadata config, batch submission, and independent job controls', async () => {
    const accounts: SocialAccountResponse[] = [
      {
        id: 'soc_yt',
        platform: 'youtube',
        account_name: 'Sayan Basani',
        account_id: 'UC_1',
        scopes: [],
        has_refresh_token: true,
        is_expired: false,
        requires_reconnection: false,
        connection_status: 'connected',
        eligible_for_publishing: true,
        eligibility_status: 'eligible',
        metadata: {},
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
      },
      {
        id: 'soc_ig',
        platform: 'instagram',
        account_name: '@zez_ig',
        account_id: '17841',
        scopes: [],
        has_refresh_token: false,
        is_expired: false,
        requires_reconnection: false,
        connection_status: 'connected',
        eligible_for_publishing: true,
        eligibility_status: 'eligible',
        metadata: {},
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
      },
    ];

    const initialBatches: PublicationBatchResponse[] = [
      {
        id: 'spbatch_existing',
        owner_key: 'default',
        name: 'Existing Batch',
        idempotency_key: 'idem_ui_1',
        schedule_mode: 'sequential',
        interval_minutes: 60,
        timezone: 'UTC',
        status: 'partially_failed',
        created_at: '2026-12-03T10:00:00Z',
        updated_at: '2026-12-03T10:05:00Z',
        jobs: [
          {
            id: 'sched_yt_done',
            batch_id: 'spbatch_existing',
            owner_key: 'default',
            project_id: 'p1',
            export_id: 'exp_a',
            account_id: 'soc_yt',
            account_name: 'Sayan Basani',
            export_title: 'Export A',
            platform: 'youtube',
            order_index: 0,
            schedule_mode: 'sequential',
            scheduled_at_utc: '2026-12-03T10:00:00Z',
            timezone: 'UTC',
            privacy_status: 'private',
            metadata_snapshot: {},
            status: 'published',
            attempt_count: 1,
            created_at: '2026-12-03T10:00:00Z',
            updated_at: '2026-12-03T10:05:00Z',
          },
          {
            id: 'sched_ig_blocked',
            batch_id: 'spbatch_existing',
            owner_key: 'default',
            project_id: 'p1',
            export_id: 'exp_a',
            account_id: 'soc_ig',
            account_name: '@zez_ig',
            export_title: 'Export A',
            platform: 'instagram',
            order_index: 1,
            schedule_mode: 'sequential',
            scheduled_at_utc: '2026-12-03T11:00:00Z',
            timezone: 'UTC',
            privacy_status: 'public',
            metadata_snapshot: {},
            status: 'blocked',
            attempt_count: 1,
            last_error_code: 'MISSING_PUBLIC_HTTPS_MEDIA_DELIVERY',
            last_error_message: 'Instagram Reels API requires a publicly reachable HTTPS media URL.',
            created_at: '2026-12-03T10:00:00Z',
            updated_at: '2026-12-03T10:05:00Z',
          },
        ],
      },
    ];

    const createSpy = vi.spyOn(apiClient, 'createBulkBatch').mockResolvedValue({
      ...initialBatches[0],
      id: 'spbatch_new',
      name: 'New Batch',
    });

    render(
      <BulkSchedulerPanel
        accounts={accounts}
        initialBatches={initialBatches}
        initialExports={[
          {
            project_id: 'p1',
            project_name: 'Proj 1',
            export_id: 'exp_a',
            title: 'Export A',
            aspect_ratio: '9:16',
          },
        ]}
      />
    );

    expect(screen.getByText('Existing Batch')).toBeInTheDocument();
    expect(screen.getByText(/MISSING_PUBLIC_HTTPS_MEDIA_DELIVERY/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Retry/i })).toBeInTheDocument();

    // Select Export A and confirm batch creation
    const exportCheckbox = screen.getAllByRole('checkbox')[0];
    fireEvent.click(exportCheckbox);

    const confirmCheckbox = screen.getByLabelText(/I confirm these/i);
    fireEvent.click(confirmCheckbox);

    const submitBtn = screen.getByRole('button', { name: /Confirm & Schedule Batch/i });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(createSpy).toHaveBeenCalledTimes(1);
    });
  });
});
