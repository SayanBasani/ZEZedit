import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { PublishingDashboard } from '../features/social/PublishingDashboard';
import * as apiClient from '../services/apiClient';
import { PublishJobResponse, PublishRequestResponse } from '../types/social';

vi.mock('../services/apiClient', async () => {
  const actual = await vi.importActual<typeof import('../services/apiClient')>('../services/apiClient');
  return {
    ...actual,
    fetchPublishRequestStatus: vi.fn(),
    reconcilePublishJob: vi.fn(),
    retryPublishJob: vi.fn(),
    cancelPublishJob: vi.fn(),
    syncPublishJob: vi.fn(),
    syncPublishRequest: vi.fn(),
  };
});

const baseJob: PublishJobResponse = {
  id: 'job_test_1',
  request_id: 'req_test_1',
  account_id: 'acc_yt_1',
  account_name: 'Sayan Basani',
  user_label: 'Sayan Basani (Personal)',
  platform: 'youtube',
  project_id: 'prj_test',
  export_id: 'exp_test',
  privacy_status: 'private',
  status: 'processing',
  current_stage: 'processing',
  upload_bytes_sent: 1024,
  upload_total_bytes: 1024,
  upload_progress_pct: 100,
  remote_session_id: 'sess_123',
  remote_media_id: 'M0-0syybMXw',
  remote_publication_id: 'M0-0syybMXw',
  published_url: 'https://www.youtube.com/watch?v=M0-0syybMXw',
  retry_count: 0,
  metadata_snapshot: {},
  review_snapshot: {},
  can_retry: false,
  can_cancel: false,
  can_reconcile: false,
  manual_fallback_recommended: false,
  remote_processing_status: 'processing',
  remote_publication_status: 'not_published',
  visibility_status: 'private',
  last_synced_at: '2026-11-26T14:30:00Z',
  sync_error: null,
  created_at: '2026-11-26T14:00:00Z',
  updated_at: '2026-11-26T14:30:00Z',
};

const baseRequest: PublishRequestResponse = {
  id: 'req_test_1',
  project_id: 'prj_test',
  export_id: 'exp_test',
  idempotency_key: 'idem_key_12345',
  selected_account_ids: ['acc_yt_1'],
  overall_status: 'processing',
  confirmed_by_user: true,
  confirmed_at: '2026-11-26T14:00:00Z',
  created_at: '2026-11-26T14:00:00Z',
  updated_at: '2026-11-26T14:30:00Z',
  jobs: [baseJob],
};

describe('Social Status Synchronization UI Suite (Stage 8 Part C Phase 1)', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('1. Renders 4D status matrix badges for a job', () => {
    render(
      <PublishingDashboard
        request={baseRequest}
        onRequestUpdated={vi.fn()}
        onOpenManualFallback={vi.fn()}
      />
    );

    expect(screen.getByText('Upload Job')).toBeDefined();
    expect(screen.getByText('Remote Processing')).toBeDefined();
    expect(screen.getByText('Remote Publication')).toBeDefined();
    expect(screen.getByText('Visibility')).toBeDefined();
  });

  it('2. Displays formatted "Last verified with YouTube" timestamp', () => {
    render(
      <PublishingDashboard
        request={baseRequest}
        onRequestUpdated={vi.fn()}
        onOpenManualFallback={vi.fn()}
      />
    );

    const el = screen.getByTestId('last-synced-at');
    expect(el.textContent).toContain('Last verified with YouTube:');
  });

  it('3. Displays sync note / error when sync_error is present', () => {
    const errorJob = { ...baseJob, sync_error: 'Rate limit exceeded on Google API' };
    const req = { ...baseRequest, jobs: [errorJob] };

    render(
      <PublishingDashboard
        request={req}
        onRequestUpdated={vi.fn()}
        onOpenManualFallback={vi.fn()}
      />
    );

    expect(screen.getByText(/Sync note: Rate limit exceeded on Google API/)).toBeDefined();
  });

  it('4. Calls syncPublishJob when clicking per-job "Sync" button', async () => {
    vi.mocked(apiClient.syncPublishJob).mockResolvedValue({
      job: { ...baseJob, remote_publication_status: 'published' },
      synced: true,
      message: 'Synced successfully with YouTube.',
    });
    vi.mocked(apiClient.fetchPublishRequestStatus).mockResolvedValue(baseRequest);

    render(
      <PublishingDashboard
        request={baseRequest}
        onRequestUpdated={vi.fn()}
        onOpenManualFallback={vi.fn()}
      />
    );

    const syncBtn = screen.getByRole('button', { name: /Sync$/i });
    fireEvent.click(syncBtn);

    await waitFor(() => {
      expect(apiClient.syncPublishJob).toHaveBeenCalledWith('job_test_1');
    });
  });

  it('5. Calls syncPublishRequest when clicking header "Sync Remote Platforms" button', async () => {
    vi.mocked(apiClient.syncPublishRequest).mockResolvedValue({
      request: { ...baseRequest, overall_status: 'published' },
      synced_count: 1,
      failed_count: 0,
      message: 'Synced 1 destinations.',
    });

    const onUpdate = vi.fn();
    render(
      <PublishingDashboard
        request={baseRequest}
        onRequestUpdated={onUpdate}
        onOpenManualFallback={vi.fn()}
      />
    );

    const syncAllBtn = screen.getByRole('button', { name: /Sync Remote Platforms/i });
    fireEvent.click(syncAllBtn);

    await waitFor(() => {
      expect(apiClient.syncPublishRequest).toHaveBeenCalledWith('req_test_1');
      expect(onUpdate).toHaveBeenCalled();
    });
  });

  it('6. Disables sync buttons while syncing is active', async () => {
    vi.mocked(apiClient.syncPublishJob).mockReturnValue(new Promise(() => {})); // Never resolves

    render(
      <PublishingDashboard
        request={baseRequest}
        onRequestUpdated={vi.fn()}
        onOpenManualFallback={vi.fn()}
      />
    );

    const syncBtn = screen.getByRole('button', { name: /Sync$/i });
    fireEvent.click(syncBtn);

    await waitFor(() => {
      expect(syncBtn).toHaveProperty('disabled', true);
    });
  });

  it('7. Shows success banner on successful sync response', async () => {
    vi.mocked(apiClient.syncPublishJob).mockResolvedValue({
      job: baseJob,
      synced: true,
      message: 'Platform state refreshed successfully.',
    });
    vi.mocked(apiClient.fetchPublishRequestStatus).mockResolvedValue(baseRequest);

    render(
      <PublishingDashboard
        request={baseRequest}
        onRequestUpdated={vi.fn()}
        onOpenManualFallback={vi.fn()}
      />
    );

    const syncBtn = screen.getByRole('button', { name: /Sync$/i });
    fireEvent.click(syncBtn);

    await waitFor(() => {
      expect(screen.getByText('Platform state refreshed successfully.')).toBeDefined();
    });
  });

  it('8. Shows error banner on failed sync response', async () => {
    vi.mocked(apiClient.syncPublishJob).mockRejectedValue(new Error('Network disconnected'));

    render(
      <PublishingDashboard
        request={baseRequest}
        onRequestUpdated={vi.fn()}
        onOpenManualFallback={vi.fn()}
      />
    );

    const syncBtn = screen.getByRole('button', { name: /Sync$/i });
    fireEvent.click(syncBtn);

    await waitFor(() => {
      expect(screen.getByText('Network disconnected')).toBeDefined();
    });
  });

  it('9. Renders proper badge labels for processing state', () => {
    const job = { ...baseJob, remote_processing_status: 'processed' as const };
    const req = { ...baseRequest, jobs: [job] };

    render(
      <PublishingDashboard
        request={req}
        onRequestUpdated={vi.fn()}
        onOpenManualFallback={vi.fn()}
      />
    );

    expect(screen.getByText('processed')).toBeDefined();
  });

  it('10. Renders proper visibility badges (private, public, unlisted)', () => {
    const job = { ...baseJob, visibility_status: 'unlisted' as const };
    const req = { ...baseRequest, jobs: [job] };

    render(
      <PublishingDashboard
        request={req}
        onRequestUpdated={vi.fn()}
        onOpenManualFallback={vi.fn()}
      />
    );

    expect(screen.getByText('unlisted')).toBeDefined();
  });

  it('11. Renders published link and icon when remote publication is published', () => {
    const pubJob = {
      ...baseJob,
      status: 'published' as const,
      remote_publication_status: 'published' as const,
      published_url: 'https://www.youtube.com/watch?v=M0-0syybMXw',
    };
    const req = { ...baseRequest, overall_status: 'published' as const, jobs: [pubJob] };

    render(
      <PublishingDashboard
        request={req}
        onRequestUpdated={vi.fn()}
        onOpenManualFallback={vi.fn()}
      />
    );

    expect(screen.getByText('Published successfully')).toBeDefined();
    const link = screen.getByRole('link', { name: /Open Published Post/i });
    expect(link.getAttribute('href')).toBe('https://www.youtube.com/watch?v=M0-0syybMXw');
  });
});
