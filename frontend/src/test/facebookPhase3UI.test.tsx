import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { PublishingDashboard } from '../features/social/PublishingDashboard';
import { PublishRequestResponse } from '../types/social';

describe('Phase 3: Facebook Page Publishing & Cross-Platform Independence UI', () => {
  it('renders independent YouTube published and Facebook failed/reconcilable statuses cleanly', () => {
    const req: PublishRequestResponse = {
      id: 'spreq_p3_1',
      project_id: 'default',
      export_id: 'exp_p3',
      idempotency_key: 'idem_p3_1',
      selected_account_ids: ['soc_yt', 'soc_fb'],
      overall_status: 'requires_user_action',
      confirmed_by_user: true,
      confirmed_at: '2026-12-03T10:00:00Z',
      created_at: '2026-12-03T10:00:00Z',
      updated_at: '2026-12-03T10:00:10Z',
      jobs: [
        {
          id: 'spjob_yt_ok',
          request_id: 'spreq_p3_1',
          account_id: 'soc_yt',
          account_name: 'Sayan Basani',
          platform: 'youtube',
          project_id: 'default',
          export_id: 'exp_p3',
          privacy_status: 'private',
          status: 'published',
          current_stage: 'published',
          upload_bytes_sent: 2048,
          upload_total_bytes: 2048,
          upload_progress_pct: 100,
          retry_count: 0,
          metadata_snapshot: {},
          review_snapshot: {},
          can_retry: false,
          can_cancel: false,
          can_reconcile: false,
          manual_fallback_recommended: false,
          remote_processing_status: 'processed',
          remote_publication_status: 'published',
          visibility_status: 'private',
          requires_reconciliation: false,
          published_url: 'https://www.youtube.com/watch?v=yt_ok_1',
          created_at: '2026-12-03T10:00:00Z',
          updated_at: '2026-12-03T10:00:10Z',
        },
        {
          id: 'spjob_fb_fail',
          request_id: 'spreq_p3_1',
          account_id: 'soc_fb',
          account_name: 'ZEZ Studio Page',
          platform: 'facebook',
          project_id: 'default',
          export_id: 'exp_p3',
          privacy_status: 'public',
          status: 'outcome_unknown',
          current_stage: 'publishing',
          upload_bytes_sent: 2048,
          upload_total_bytes: 2048,
          upload_progress_pct: 100,
          retry_count: 1,
          metadata_snapshot: {},
          review_snapshot: {},
          can_retry: false,
          can_cancel: false,
          can_reconcile: true,
          manual_fallback_recommended: true,
          error_category: 'outcome_unknown',
          error_code: 'FB_FINISH_TIMEOUT',
          error_message: 'Facebook Reels finish phase timed out; video may already be published.',
          remote_processing_status: 'processing',
          remote_publication_status: 'not_published',
          visibility_status: 'unknown',
          requires_reconciliation: true,
          created_at: '2026-12-03T10:00:00Z',
          updated_at: '2026-12-03T10:00:10Z',
        },
      ],
    };

    render(<PublishingDashboard request={req} onRequestUpdated={vi.fn()} />);

    expect(screen.getAllByText('requires_user_action').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Sayan Basani')).toBeInTheDocument();
    expect(screen.getByText('ZEZ Studio Page')).toBeInTheDocument();
    expect(screen.getByText(/Facebook Reels finish phase timed out/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Reconcile Remote Status/i })).toBeInTheDocument();
  });
});
