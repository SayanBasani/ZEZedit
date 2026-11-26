import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SocialPublishModal } from '../features/social/SocialPublishModal';
import * as apiClient from '../services/apiClient';
import { PublishRequestResponse } from '../types/social';

vi.mock('../services/apiClient', async () => {
  const actual = await vi.importActual<typeof import('../services/apiClient')>('../services/apiClient');
  return {
    ...actual,
    fetchSocialPlatforms: vi.fn(),
    fetchManualFallbackData: vi.fn(),
    fetchDestinationSession: vi.fn(),
    validateDestinationSelection: vi.fn(),
    fetchSocialMetadataDrafts: vi.fn(),
    fetchSocialReviewContract: vi.fn(),
    listExportPublishRequests: vi.fn(),
    submitMultiPublishRequest: vi.fn(),
    fetchPublishRequestStatus: vi.fn(),
    retryPublishJob: vi.fn(),
    reconcilePublishJob: vi.fn(),
    cancelPublishJob: vi.fn(),
    confirmManualSocialUpload: vi.fn(),
  };
});

const mockVideo = {
  id: 'exp_s6_1',
  project_id: 'proj_1',
  title: 'Pour-Over Coffee Short',
  export_preset: 'shorts_9_16',
  target_aspect_ratio: '9:16',
  target_width: 1080,
  target_height: 1920,
  video_codec: 'libx264',
  audio_codec: 'aac',
  pixel_fmt: 'yuv420p',
  fps: 30,
  crf: 23,
  audio_bitrate: '128k',
  output_path: 'exports/coffee.mp4',
  output_filename: 'coffee.mp4',
  file_size_bytes: 5 * 1024 * 1024,
  duration_seconds: 15,
  status: 'completed',
  validation_status: 'valid',
  created_at: '2026-11-25T00:00:00Z',
} as any;

const mockAccounts = [
  {
    id: 'acc_yt_1',
    platform: 'youtube',
    account_name: 'Zez Coffee Channel',
    user_label: 'Main YT',
    connection_status: 'connected',
    eligible_for_publishing: true,
    eligibility_status: 'eligible',
    requires_reconnection: false,
    is_expired: false,
    created_at: '2026-11-25T00:00:00Z',
    updated_at: '2026-11-25T00:00:00Z',
  },
  {
    id: 'acc_fb_1',
    platform: 'facebook',
    account_name: 'Zez Coffee Page',
    user_label: 'Main FB',
    connection_status: 'connected',
    eligible_for_publishing: true,
    eligibility_status: 'eligible',
    requires_reconnection: false,
    is_expired: false,
    created_at: '2026-11-25T00:00:00Z',
    updated_at: '2026-11-25T00:00:00Z',
  },
];

describe('Stage 6: Multi-Destination Social Publishing & Dashboard', () => {
  afterEach(() => {
    cleanup();
  });

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchSocialPlatforms).mockResolvedValue([]);
    vi.mocked(apiClient.fetchManualFallbackData).mockResolvedValue({
      export_id: 'exp_s6_1',
      project_id: 'proj_1',
      platform: 'youtube',
      download_url: '/api/v1/projects/proj_1/exports/exp_s6_1/video',
      title: 'Pour-Over Coffee Short',
      caption: 'Coffee Short',
      hashtags: ['#coffee'],
      hashtags_text: '#coffee',
      manual_upload_url: 'https://studio.youtube.com/channel/upload',
      upload_guidance: ['Download and upload'],
    });
    vi.mocked(apiClient.fetchDestinationSession).mockResolvedValue({
      preference_mode: 'all_eligible_connected_accounts',
      accounts: mockAccounts as any,
      default_selected_account_ids: ['acc_yt_1', 'acc_fb_1'],
      eligible_count: 2,
      ineligible_count: 0,
      notices: [],
    });
    vi.mocked(apiClient.fetchSocialMetadataDrafts).mockResolvedValue([]);
    vi.mocked(apiClient.fetchSocialReviewContract).mockResolvedValue({
      export_id: 'exp_s6_1',
      project_id: 'proj_1',
      overall_status: 'needs_review',
      any_blocked: false,
      any_needs_review: true,
      any_stale: false,
      platforms: [],
      disclaimer: 'Informational only.',
    });
  });

  it('requires explicit confirmation, submits multi-destination request, handles partial success and single-job retry', async () => {
    vi.mocked(apiClient.listExportPublishRequests).mockResolvedValue([]);
    const partialRequest: PublishRequestResponse = {
      id: 'spreq_1',
      project_id: 'proj_1',
      export_id: 'exp_s6_1',
      idempotency_key: 'idem_12345678',
      selected_account_ids: ['acc_yt_1', 'acc_fb_1'],
      overall_status: 'requires_user_action',
      confirmed_by_user: true,
      confirmed_at: '2026-11-25T12:00:00Z',
      created_at: '2026-11-25T12:00:00Z',
      updated_at: '2026-11-25T12:00:00Z',
      jobs: [
        {
          id: 'spjob_yt',
          request_id: 'spreq_1',
          account_id: 'acc_yt_1',
          account_name: 'Zez Coffee Channel',
          user_label: 'Main YT',
          platform: 'youtube',
          project_id: 'proj_1',
          export_id: 'exp_s6_1',
          privacy_status: 'public',
          status: 'published',
          current_stage: 'published',
          upload_bytes_sent: 5242880,
          upload_total_bytes: 5242880,
          upload_progress_pct: 100,
          published_url: 'https://www.youtube.com/watch?v=yt_1',
          retry_count: 0,
          metadata_snapshot: {},
          review_snapshot: {},
          can_retry: false,
          can_cancel: false,
          can_reconcile: false,
          manual_fallback_recommended: false,
          created_at: '2026-11-25T12:00:00Z',
          updated_at: '2026-11-25T12:00:00Z',
        },
        {
          id: 'spjob_fb',
          request_id: 'spreq_1',
          account_id: 'acc_fb_1',
          account_name: 'Zez Coffee Page',
          user_label: 'Main FB',
          platform: 'facebook',
          project_id: 'proj_1',
          export_id: 'exp_s6_1',
          privacy_status: 'public',
          status: 'failed',
          current_stage: 'failed',
          upload_bytes_sent: 0,
          upload_total_bytes: 5242880,
          upload_progress_pct: 0,
          retry_count: 0,
          error_category: 'rate_limited',
          error_code: 'FACEBOOK_RATE_LIMITED',
          error_message: 'Facebook rate limit reached.',
          metadata_snapshot: {},
          review_snapshot: {},
          can_retry: true,
          can_cancel: false,
          can_reconcile: false,
          manual_fallback_recommended: true,
          created_at: '2026-11-25T12:00:00Z',
          updated_at: '2026-11-25T12:00:00Z',
        },
      ],
    };

    const recoveredRequest: PublishRequestResponse = {
      ...partialRequest,
      overall_status: 'published',
      jobs: [
        partialRequest.jobs[0],
        { ...partialRequest.jobs[1], status: 'published', current_stage: 'published', can_retry: false, published_url: 'https://www.facebook.com/reel/fb_1', error_message: null },
      ],
    };

    vi.mocked(apiClient.submitMultiPublishRequest).mockResolvedValue(partialRequest);
    vi.mocked(apiClient.retryPublishJob).mockResolvedValue(recoveredRequest.jobs[1]);
    vi.mocked(apiClient.fetchPublishRequestStatus).mockResolvedValue(recoveredRequest);

    render(
      <SocialPublishModal
        isOpen={true}
        onClose={() => {}}
        projectId="proj_1"
        video={mockVideo}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Final Publishing Confirmation \(2 destinations\)/i)).toBeInTheDocument();
      expect(screen.getByText(/I have reviewed the flagged human-review items/i)).toBeInTheDocument();
    });

    const submitBtn = screen.getByRole('button', { name: /Confirm & Publish to 2 Selected Accounts/i });
    expect(submitBtn).toBeDisabled();

    // Check explicit confirmation & acknowledgement
    fireEvent.click(screen.getByText(/I have reviewed the flagged human-review items/i));
    fireEvent.click(screen.getByText(/I confirm sending this video and platform metadata/i));
    expect(submitBtn).not.toBeDisabled();

    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(screen.getByText(/Multi-Destination Publishing Progress/i)).toBeInTheDocument();
      expect(screen.getByText(/Open Published Post/i)).toBeInTheDocument();
      expect(screen.getByText(/Facebook rate limit reached/i)).toBeInTheDocument();
    });

    // Retry only failed destination
    fireEvent.click(screen.getByRole('button', { name: /Retry Destination/i }));
    await waitFor(() => {
      expect(apiClient.retryPublishJob).toHaveBeenCalledWith('spjob_fb');
      expect(screen.getAllByText(/Open Published Post/i)).toHaveLength(2);
    });
  });

  it('recovers prior publishing request status after modal reopen / restart', async () => {
    const recovered: PublishRequestResponse = {
      id: 'spreq_prev',
      project_id: 'proj_1',
      export_id: 'exp_s6_1',
      idempotency_key: 'idem_prev',
      selected_account_ids: ['acc_yt_1'],
      overall_status: 'outcome_unknown',
      confirmed_by_user: true,
      confirmed_at: '2026-11-25T11:00:00Z',
      created_at: '2026-11-25T11:00:00Z',
      updated_at: '2026-11-25T11:00:00Z',
      jobs: [
        {
          id: 'spjob_prev',
          request_id: 'spreq_prev',
          account_id: 'acc_yt_1',
          account_name: 'Zez Coffee Channel',
          platform: 'youtube',
          project_id: 'proj_1',
          export_id: 'exp_s6_1',
          privacy_status: 'public',
          status: 'outcome_unknown',
          current_stage: 'reconciliation_required',
          upload_bytes_sent: 5242880,
          upload_total_bytes: 5242880,
          retry_count: 0,
          error_category: 'outcome_unknown',
          error_code: 'WORKER_RESTART_INTERRUPTED',
          error_message: 'Application restarted during upload/publishing.',
          metadata_snapshot: {},
          review_snapshot: {},
          can_retry: false,
          can_cancel: false,
          can_reconcile: true,
          manual_fallback_recommended: true,
          created_at: '2026-11-25T11:00:00Z',
          updated_at: '2026-11-25T11:00:00Z',
        },
      ],
    };

    vi.mocked(apiClient.listExportPublishRequests).mockResolvedValue([recovered]);

    render(
      <SocialPublishModal
        isOpen={true}
        onClose={() => {}}
        projectId="proj_1"
        video={mockVideo}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Request spreq_prev/i)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /Reconcile Remote Status/i })).toBeInTheDocument();
    });
  });
});
