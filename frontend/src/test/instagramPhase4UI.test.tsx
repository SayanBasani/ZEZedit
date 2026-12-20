import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { PublishingDashboard } from '../features/social/PublishingDashboard';
import { PublishRequestResponse } from '../types/social';

describe('Phase 4: Instagram Reels & 3-Platform Independence UI', () => {
  it('renders independent YouTube published, Facebook failed, and Instagram outcome_unknown/reconcilable states', () => {
    const req: PublishRequestResponse = {
      id: 'spreq_p4_1',
      project_id: 'default',
      export_id: 'exp_p4',
      idempotency_key: 'idem_p4_1',
      selected_account_ids: ['soc_yt', 'soc_fb', 'soc_ig'],
      overall_status: 'requires_user_action',
      confirmed_by_user: true,
      confirmed_at: '2026-12-03T11:00:00Z',
      created_at: '2026-12-03T11:00:00Z',
      updated_at: '2026-12-03T11:00:10Z',
      jobs: [
        {
          id: 'spjob_yt_p4',
          request_id: 'spreq_p4_1',
          account_id: 'soc_yt',
          account_name: 'Sayan Basani',
          platform: 'youtube',
          project_id: 'default',
          export_id: 'exp_p4',
          privacy_status: 'private',
          status: 'published',
          current_stage: 'published',
          upload_bytes_sent: 4096,
          upload_total_bytes: 4096,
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
          published_url: 'https://www.youtube.com/watch?v=yt_p4',
          created_at: '2026-12-03T11:00:00Z',
          updated_at: '2026-12-03T11:00:10Z',
        },
        {
          id: 'spjob_fb_p4',
          request_id: 'spreq_p4_1',
          account_id: 'soc_fb',
          account_name: 'ZEZ Studio Page',
          platform: 'facebook',
          project_id: 'default',
          export_id: 'exp_p4',
          privacy_status: 'public',
          status: 'failed',
          current_stage: 'failed',
          upload_bytes_sent: 0,
          upload_total_bytes: 4096,
          upload_progress_pct: 0,
          retry_count: 1,
          metadata_snapshot: {},
          review_snapshot: {},
          can_retry: true,
          can_cancel: false,
          can_reconcile: false,
          manual_fallback_recommended: false,
          error_category: 'platform_unavailable',
          error_code: 'FACEBOOK_SERVER_ERROR',
          error_message: 'Facebook API is temporarily unavailable (HTTP 503).',
          remote_processing_status: 'not_submitted',
          remote_publication_status: 'not_published',
          visibility_status: 'unknown',
          requires_reconciliation: false,
          created_at: '2026-12-03T11:00:00Z',
          updated_at: '2026-12-03T11:00:10Z',
        },
        {
          id: 'spjob_ig_p4',
          request_id: 'spreq_p4_1',
          account_id: 'soc_ig',
          account_name: '@zez_studio',
          platform: 'instagram',
          project_id: 'default',
          export_id: 'exp_p4',
          privacy_status: 'public',
          status: 'outcome_unknown',
          current_stage: 'publishing',
          upload_bytes_sent: 4096,
          upload_total_bytes: 4096,
          upload_progress_pct: 100,
          retry_count: 0,
          metadata_snapshot: {},
          review_snapshot: {},
          can_retry: false,
          can_cancel: false,
          can_reconcile: true,
          manual_fallback_recommended: true,
          error_category: 'outcome_unknown',
          error_code: 'IG_PUBLISH_TIMEOUT',
          error_message: 'Instagram media_publish timed out; publication may have completed remotely.',
          remote_processing_status: 'processed',
          remote_publication_status: 'not_published',
          visibility_status: 'unknown',
          requires_reconciliation: true,
          created_at: '2026-12-03T11:00:00Z',
          updated_at: '2026-12-03T11:00:10Z',
        },
      ],
    };

    render(<PublishingDashboard request={req} onRequestUpdated={vi.fn()} />);

    expect(screen.getAllByText('requires_user_action').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Sayan Basani')).toBeInTheDocument();
    expect(screen.getByText('ZEZ Studio Page')).toBeInTheDocument();
    expect(screen.getByText('@zez_studio')).toBeInTheDocument();
    expect(screen.getByText(/Instagram media_publish timed out/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Reconcile Remote Status/i })).toBeInTheDocument();
  });
});
