import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PublishingDashboard } from '../features/social/PublishingDashboard';
import { PublicationDetailModal } from '../features/social/PublicationDetailModal';
import * as apiClient from '../services/apiClient';
import {
  PublishJobResponse,
  PublishingHistoryItemResponse,
  PublishingHistoryListResponse,
  PublishingJobDetailResponse,
} from '../types/social';

vi.mock('../services/apiClient', async () => {
  const actual = await vi.importActual<typeof import('../services/apiClient')>('../services/apiClient');
  return {
    ...actual,
    fetchPublishingHistory: vi.fn(),
    fetchPublishingJobDetail: vi.fn(),
    checkJobRetryEligibility: vi.fn(),
    syncPublishJob: vi.fn(),
    retryPublishJob: vi.fn(),
    reconcilePublishJob: vi.fn(),
    cancelPublishJob: vi.fn(),
    fetchPublishRequestStatus: vi.fn(),
    syncPublishRequest: vi.fn(),
  };
});

const mockHistoryItem1: PublishingHistoryItemResponse = {
  id: 'job_yt_1',
  request_id: 'req_1',
  export_id: 'exp_1',
  project_id: 'prj_1',
  export_title: 'Sunset Highlights Short',
  export_filename: 'sunset_short.mp4',
  export_duration_seconds: 15.5,
  export_file_size_bytes: 5242880,
  export_created_at: '2026-11-26T12:00:00Z',
  platform: 'youtube',
  account_id: 'acc_yt_1',
  account_name: 'Sunset Vlogs Channel',
  user_label: 'Main YT',
  privacy_status: 'public',
  status: 'published',
  current_stage: 'published',
  upload_bytes_sent: 5242880,
  upload_total_bytes: 5242880,
  upload_progress_pct: 100.0,
  remote_session_id: 'sess_1',
  remote_media_id: 'yt_media_1',
  remote_publication_id: 'yt_pub_1',
  published_url: 'https://youtube.com/shorts/yt_pub_1',
  remote_processing_status: 'processed',
  remote_publication_status: 'published',
  visibility_status: 'public',
  last_synced_at: '2026-11-26T12:05:00Z',
  sync_error: null,
  retry_count: 0,
  retry_strategy: null,
  can_retry: false,
  can_reconcile: false,
  can_cancel: false,
  error_category: null,
  error_code: null,
  error_message: null,
  is_intentional_reupload: false,
  published_at: '2026-11-26T12:02:00Z',
  created_at: '2026-11-26T12:00:00Z',
  updated_at: '2026-11-26T12:05:00Z',
  completed_at: '2026-11-26T12:02:00Z',
};

const mockHistoryItem2: PublishingHistoryItemResponse = {
  id: 'job_ig_failed_1',
  request_id: 'req_2',
  export_id: 'exp_2',
  project_id: 'prj_1',
  export_title: 'Cooking Recipe Reel',
  export_filename: 'recipe.mp4',
  export_duration_seconds: 25.0,
  export_file_size_bytes: 8388608,
  export_created_at: '2026-11-26T13:00:00Z',
  platform: 'instagram',
  account_id: 'acc_ig_1',
  account_name: 'Chef Specials',
  user_label: 'Cooking IG',
  privacy_status: 'public',
  status: 'failed',
  current_stage: 'failed',
  upload_bytes_sent: 4194304,
  upload_total_bytes: 8388608,
  upload_progress_pct: 50.0,
  remote_session_id: null,
  remote_media_id: null,
  remote_publication_id: null,
  published_url: null,
  remote_processing_status: 'processing_failed',
  remote_publication_status: 'rejected',
  visibility_status: 'unknown',
  last_synced_at: null,
  sync_error: null,
  retry_count: 1,
  retry_strategy: 'safe_automatic_retry',
  can_retry: true,
  can_reconcile: false,
  can_cancel: false,
  error_category: 'processing_failed',
  error_code: 'TRANSCODE_ERROR',
  error_message: 'Video codec profile is not supported by Instagram Reels.',
  is_intentional_reupload: true,
  published_at: null,
  created_at: '2026-11-26T13:00:00Z',
  updated_at: '2026-11-26T13:02:00Z',
  completed_at: '2026-11-26T13:02:00Z',
};

const mockJob1: PublishJobResponse = {
  ...mockHistoryItem1,
  request_id: 'req_1',
  account_id: 'acc_yt_1',
  metadata_snapshot: {},
  review_snapshot: {},
  manual_fallback_recommended: false,
  status: 'published',
};

const mockJob2: PublishJobResponse = {
  ...mockHistoryItem2,
  request_id: 'req_2',
  account_id: 'acc_ig_1',
  metadata_snapshot: {},
  review_snapshot: {},
  manual_fallback_recommended: false,
  status: 'failed',
};

const mockHistoryResponse: PublishingHistoryListResponse = {
  items: [mockHistoryItem1, mockHistoryItem2],
  total_count: 2,
  limit: 10,
  offset: 0,
};

const mockDetailResponse: PublishingJobDetailResponse = {
  job: mockHistoryItem1,
  export: {
    id: 'exp_1',
    title: 'Sunset Highlights Short',
    output_filename: 'sunset_short.mp4',
    duration_seconds: 15.5,
    file_size_bytes: 5242880,
    sha256: 'abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890',
  },
  account: {
    id: 'acc_yt_1',
    platform: 'youtube',
    account_name: 'Sunset Vlogs Channel',
    user_label: 'Main YT',
    account_id: 'UC123456789',
    is_active: true,
  },
  request: {
    id: 'req_1',
    overall_status: 'published',
    allow_reupload: false,
  },
  previous_attempts: [
    {
      ...mockHistoryItem2,
      id: 'job_yt_prev_attempt',
      platform: 'youtube',
      status: 'failed',
    },
  ],
  retry_eligibility: {
    job_id: 'job_yt_1',
    eligible: false,
    status: 'published',
    reason: 'Video has already been published successfully. Duplicate uploads are prohibited.',
    recommended_action: 'View your published video online.',
  },
  audit_lifecycle: [
    {
      stage: 'created',
      status: 'queued',
      timestamp: '2026-11-26T12:00:00Z',
      message: 'Publication request submitted for Youtube destination.',
    },
    {
      stage: 'validation',
      status: 'completed',
      timestamp: '2026-11-26T12:00:05Z',
      message: 'Export video file, metadata integrity, and account credentials passed pre-flight validation.',
    },
    {
      stage: 'upload',
      status: 'completed',
      timestamp: '2026-11-26T12:01:00Z',
      message: 'Direct resumable upload transferred 5,242,880 of 5,242,880 bytes (100.0%).',
    },
    {
      stage: 'processing',
      status: 'processed',
      timestamp: '2026-11-26T12:01:30Z',
      message: 'Platform accepted upload with remote media ID: yt_media_1. Remote status: processed.',
    },
    {
      stage: 'sync',
      status: 'published',
      timestamp: '2026-11-26T12:05:00Z',
      message: 'Synchronized with Youtube: published (visibility: public).',
    },
    {
      stage: 'completion',
      status: 'published',
      timestamp: '2026-11-26T12:02:00Z',
      message: 'Process finished in state: published. Published link: https://youtube.com/shorts/yt_pub_1',
    },
  ],
};

describe('Publishing History & Publication Management (Stage 8 Part C Phase 2)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchPublishingHistory).mockResolvedValue(mockHistoryResponse);
    vi.mocked(apiClient.fetchPublishingJobDetail).mockResolvedValue(mockDetailResponse);
    vi.mocked(apiClient.syncPublishJob).mockResolvedValue({
      job: mockJob1,
      synced: true,
      message: 'Status verified with platform.',
    });
    vi.mocked(apiClient.retryPublishJob).mockResolvedValue(mockJob2);
  });

  afterEach(() => {
    cleanup();
  });

  it('1. renders publishing history header and initial controls', async () => {
    render(<PublishingDashboard />);
    expect(screen.getByText(/Publishing History & Publication Management/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(apiClient.fetchPublishingHistory).toHaveBeenCalledTimes(1);
    });
    expect(screen.getByPlaceholderText(/Search video title/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Toggle filters/i }));
    expect(screen.getByText('All Platforms')).toBeInTheDocument();
    expect(screen.getByText('All Statuses')).toBeInTheDocument();
  });

  it('2. displays unified publication items with platform, account, and date', async () => {
    render(<PublishingDashboard />);
    await waitFor(() => {
      expect(screen.getByText('Sunset Highlights Short')).toBeInTheDocument();
      expect(screen.getByText('Cooking Recipe Reel')).toBeInTheDocument();
    });
    expect(screen.getByText(/Main YT/i)).toBeInTheDocument();
    expect(screen.getByText(/Cooking IG/i)).toBeInTheDocument();
  });

  it('3. renders 4D status model matrix for each publication record', async () => {
    render(<PublishingDashboard />);
    await waitFor(() => {
      expect(screen.getAllByText('Upload Status:').length).toBe(2);
      expect(screen.getAllByText('Remote Processing:').length).toBe(2);
      expect(screen.getAllByText('Remote Publication:').length).toBe(2);
      expect(screen.getAllByText('Visibility:').length).toBe(2);
    });
  });

  it('4. displays intentional re-upload badge when is_intentional_reupload is true', async () => {
    render(<PublishingDashboard />);
    await waitFor(() => {
      expect(screen.getByText('Re-upload')).toBeInTheDocument();
    });
  });

  it('5. displays live platform link when published_url is present', async () => {
    render(<PublishingDashboard />);
    await waitFor(() => {
      const link = screen.getByRole('link', { name: /Open Live Post/i });
      expect(link).toHaveAttribute('href', 'https://youtube.com/shorts/yt_pub_1');
    });
  });

  it('6. displays human-readable error code and message for failed publications', async () => {
    render(<PublishingDashboard />);
    await waitFor(() => {
      expect(screen.getByText(/TRANSCODE_ERROR:/i)).toBeInTheDocument();
      expect(screen.getByText(/Video codec profile is not supported by Instagram Reels/i)).toBeInTheDocument();
    });
  });

  it('7. filters by platform when platform dropdown changes', async () => {
    render(<PublishingDashboard />);
    await waitFor(() => {
      expect(apiClient.fetchPublishingHistory).toHaveBeenCalledTimes(1);
    });

    fireEvent.click(screen.getByRole('button', { name: /Toggle filters/i }));
    fireEvent.click(screen.getByRole('button', { name: 'YouTube' }));

    await waitFor(() => {
      expect(apiClient.fetchPublishingHistory).toHaveBeenCalledWith(
        expect.objectContaining({ platform: 'youtube' })
      );
    });
  });

  it('8. filters by status when status dropdown changes', async () => {
    render(<PublishingDashboard />);
    await waitFor(() => {
      expect(apiClient.fetchPublishingHistory).toHaveBeenCalledTimes(1);
    });

    fireEvent.click(screen.getByRole('button', { name: /Toggle filters/i }));
    const select = screen.getByRole('combobox', { name: /Status/i });
    fireEvent.change(select, { target: { value: 'published' } });

    await waitFor(() => {
      expect(apiClient.fetchPublishingHistory).toHaveBeenCalledWith(
        expect.objectContaining({ status: 'published' })
      );
    });
  });

  it('9. debounces search query and updates results', async () => {
    render(<PublishingDashboard />);
    const searchInput = screen.getByPlaceholderText(/Search video title/i);
    fireEvent.change(searchInput, { target: { value: 'Sunset' } });

    await waitFor(
      () => {
        expect(apiClient.fetchPublishingHistory).toHaveBeenCalledWith(
          expect.objectContaining({ search: 'Sunset' })
        );
      },
      { timeout: 1500 }
    );
  });

  it('10. handles pagination controls', async () => {
    vi.mocked(apiClient.fetchPublishingHistory).mockResolvedValue({
      items: [mockHistoryItem1],
      total_count: 25,
      limit: 10,
      offset: 0,
    });

    render(<PublishingDashboard />);
    await waitFor(() => {
      expect(screen.getByText(/Showing 1–10 of 25 records/i)).toBeInTheDocument();
    });

    const nextBtn = screen.getByRole('button', { name: /Next/i });
    expect(nextBtn).toBeEnabled();
    fireEvent.click(nextBtn);

    await waitFor(() => {
      expect(apiClient.fetchPublishingHistory).toHaveBeenCalledWith(
        expect.objectContaining({ offset: 10 })
      );
    });
  });

  it('11. displays empty state when no publications match filters', async () => {
    vi.mocked(apiClient.fetchPublishingHistory).mockResolvedValue({
      items: [],
      total_count: 0,
      limit: 10,
      offset: 0,
    });

    render(<PublishingDashboard />);
    await waitFor(() => {
      expect(screen.getByText(/No Publication Records Found/i)).toBeInTheDocument();
    });
  });

  it('12. clicking inspect lifecycle opens PublicationDetailModal', async () => {
    render(<PublishingDashboard />);
    await waitFor(() => {
      expect(screen.getAllByRole('button', { name: /Inspect Lifecycle/i }).length).toBe(2);
    });

    fireEvent.click(screen.getAllByRole('button', { name: /Inspect Lifecycle/i })[0]);
    await waitFor(() => {
      expect(apiClient.fetchPublishingJobDetail).toHaveBeenCalledWith('job_yt_1');
      expect(screen.getByTestId('publication-detail-modal')).toBeInTheDocument();
    });
  });

  it('13. PublicationDetailModal renders 4D status breakdown', () => {
    render(
      <PublicationDetailModal
        isOpen={true}
        publicationId="job_yt_1"
        onClose={vi.fn()}
      />
    );

    return waitFor(() => {
      expect(screen.getByText('4-Dimensional Status Model')).toBeInTheDocument();
      expect(screen.getByText('1. Upload Job')).toBeInTheDocument();
      expect(screen.getByText('2. Processing')).toBeInTheDocument();
      expect(screen.getByText('3. Publication')).toBeInTheDocument();
      expect(screen.getByText('4. Visibility')).toBeInTheDocument();
    });
  });

  it('14. PublicationDetailModal renders export details (filename, duration, size)', async () => {
    render(
      <PublicationDetailModal
        isOpen={true}
        publicationId="job_yt_1"
        onClose={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Video Export Details/i)).toBeInTheDocument();
      expect(screen.getByText(/sunset_short.mp4/i)).toBeInTheDocument();
      expect(screen.getByText(/15.5s/i)).toBeInTheDocument();
      expect(screen.getByText(/5.00 MB/i)).toBeInTheDocument();
    });
  });

  it('15. PublicationDetailModal renders account details without leaking tokens', async () => {
    render(
      <PublicationDetailModal
        isOpen={true}
        publicationId="job_yt_1"
        onClose={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Destination Account/i)).toBeInTheDocument();
      expect(screen.getByText('Sunset Vlogs Channel')).toBeInTheDocument();
      expect(screen.getByText('Main YT')).toBeInTheDocument();
      expect(screen.queryByText(/token_/i)).not.toBeInTheDocument();
    });
  });

  it('16. PublicationDetailModal renders audit lifecycle checkpoint events', async () => {
    render(
      <PublicationDetailModal
        isOpen={true}
        publicationId="job_yt_1"
        onClose={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Audit Lifecycle Timeline \(6 checkpoints\)/i)).toBeInTheDocument();
      expect(screen.getByText(/Publication request submitted for Youtube destination/i)).toBeInTheDocument();
      expect(screen.getByText(/Direct resumable upload transferred/i)).toBeInTheDocument();
    });
  });

  it('17. PublicationDetailModal displays retry eligibility reason and recommended action', async () => {
    render(
      <PublicationDetailModal
        isOpen={true}
        publicationId="job_yt_1"
        onClose={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByTestId('retry-eligibility-card')).toBeInTheDocument();
      expect(screen.getByText(/Retry Eligibility: Not Eligible/i)).toBeInTheDocument();
      expect(screen.getByText(/Duplicate uploads are prohibited/i)).toBeInTheDocument();
    });
  });

  it('18. PublicationDetailModal displays retry button only when eligible', async () => {
    // When ineligible, Retry Publishing is not shown
    render(
      <PublicationDetailModal
        isOpen={true}
        publicationId="job_yt_1"
        onClose={vi.fn()}
      />
    );
    await waitFor(() => {
      expect(screen.queryByRole('button', { name: /Retry Publishing/i })).not.toBeInTheDocument();
    });

    cleanup();

    // When eligible, Retry Publishing is shown
    vi.mocked(apiClient.fetchPublishingJobDetail).mockResolvedValueOnce({
      ...mockDetailResponse,
      retry_eligibility: {
        job_id: 'job_ig_failed_1',
        eligible: true,
        status: 'failed',
        reason: 'Safe to retry.',
        recommended_action: 'Click Retry.',
      },
    });

    render(
      <PublicationDetailModal
        isOpen={true}
        publicationId="job_ig_failed_1"
        onClose={vi.fn()}
      />
    );
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Retry Publishing/i })).toBeInTheDocument();
    });
  });

  it('19. PublicationDetailModal renders previous attempts for the same video', async () => {
    render(
      <PublicationDetailModal
        isOpen={true}
        publicationId="job_yt_1"
        onClose={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Other Publication Attempts for this Video \(1\)/i)).toBeInTheDocument();
      expect(screen.getByText(/job_yt_prev_attempt/i)).toBeInTheDocument();
    });
  });

  it('20. clicking a previous attempt in modal switches to inspect that attempt', async () => {
    render(
      <PublicationDetailModal
        isOpen={true}
        publicationId="job_yt_1"
        onClose={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/job_yt_prev_attempt/i)).toBeInTheDocument();
    });

    const inspectBtn = screen.getByRole('button', { name: /Inspect/i });
    fireEvent.click(inspectBtn);

    await waitFor(() => {
      expect(apiClient.fetchPublishingJobDetail).toHaveBeenCalledWith('job_yt_prev_attempt');
    });
  });

  it('21. clicking sync button calls syncPublishJob API', async () => {
    render(<PublishingDashboard />);
    await waitFor(() => {
      expect(screen.getAllByRole('button', { name: /Sync/i }).length).toBe(2);
    });

    fireEvent.click(screen.getAllByRole('button', { name: /Sync/i })[0]);

    await waitFor(() => {
      expect(apiClient.syncPublishJob).toHaveBeenCalledWith('job_yt_1');
    });
  });

  it('22. clicking retry button calls retryPublishJob API for eligible job', async () => {
    render(<PublishingDashboard />);
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Retry/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Retry/i }));

    await waitFor(() => {
      expect(apiClient.retryPublishJob).toHaveBeenCalledWith('job_ig_failed_1');
    });
  });
});
