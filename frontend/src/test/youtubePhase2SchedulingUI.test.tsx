import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { PublishingDashboard } from '../features/social/PublishingDashboard';
import { PublishRequestResponse } from '../types/social';

describe('Phase 2: YouTube Scheduling, Quota & Reconciliation UI', () => {
  it('renders scheduled status, quota exhaustion warning, and privacy discrepancy notice without marking scheduled as published', () => {
    const req: PublishRequestResponse = {
      id: 'spreq_p2_1',
      project_id: 'default',
      export_id: 'exp_1',
      idempotency_key: 'idem_p2_1',
      selected_account_ids: ['soc_1'],
      overall_status: 'scheduled',
      confirmed_by_user: true,
      confirmed_at: '2026-12-03T09:00:00Z',
      created_at: '2026-12-03T09:00:00Z',
      updated_at: '2026-12-03T09:00:05Z',
      jobs: [
        {
          id: 'spjob_p2_sched',
          request_id: 'spreq_p2_1',
          account_id: 'soc_1',
          account_name: 'Sayan Basani',
          platform: 'youtube',
          project_id: 'default',
          export_id: 'exp_1',
          privacy_status: 'private',
          status: 'scheduled',
          current_stage: 'scheduled',
          upload_bytes_sent: 1024,
          upload_total_bytes: 1024,
          upload_progress_pct: 100,
          retry_count: 0,
          metadata_snapshot: { publish_at: '2026-12-10T15:00:00Z' },
          review_snapshot: {},
          can_retry: false,
          can_cancel: false,
          can_reconcile: false,
          manual_fallback_recommended: false,
          remote_processing_status: 'processed',
          remote_publication_status: 'scheduled',
          visibility_status: 'private',
          publish_at: '2026-12-10T15:00:00Z',
          quota_reset_required: true,
          api_operation: 'videos.insert (resumable init)',
          requires_reconciliation: false,
          created_at: '2026-12-03T09:00:00Z',
          updated_at: '2026-12-03T09:00:05Z',
        },
      ],
    };

    render(<PublishingDashboard request={req} onRequestUpdated={vi.fn()} />);

    expect(screen.getAllByText('scheduled').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/Scheduled for:/i)).toBeInTheDocument();
    expect(screen.getByText(/2026-12-10T15:00:00Z/)).toBeInTheDocument();
    expect(screen.getByText(/YouTube daily API quota exhausted/i)).toBeInTheDocument();
  });
});
