import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SocialPublishModal } from '../features/social/SocialPublishModal';
import { PublishingDashboard } from '../features/social/PublishingDashboard';
import * as apiClient from '../services/apiClient';
import { ExportItem } from '../types/exports';
import { PublishRequestResponse } from '../types/social';

vi.mock('../services/apiClient');

const mockExport = {
  id: 'exp_yt02_1',
  project_id: 'proj_1',
  media_asset_id: 'med_1',
  title: 'Test YouTube Short',
  preset_name: 'shorts_reels_9_16',
  target_aspect_ratio: '9:16',
  status: 'completed',
  output_path: 'exports/test.mp4',
  duration_seconds: 30,
  file_size_bytes: 2048000,
  created_at: '2026-12-02T00:00:00Z',
  updated_at: '2026-12-02T00:00:00Z',
} as unknown as ExportItem;

describe('YT-02 YouTube Publishing UI Safety & Controls', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchSocialPlatforms).mockResolvedValue([
      { platform: 'youtube', display_name: 'YouTube', configured: true, supports_direct_publish: true },
    ] as any);
    vi.mocked(apiClient.fetchSocialAccounts).mockResolvedValue([
      {
        id: 'soc_yt_1',
        platform: 'youtube',
        account_name: 'My YouTube Channel',
        account_id: 'UC123',
        user_label: 'Main YT',
        status: 'connected',
      },
    ] as any);
    vi.mocked(apiClient.listExportPublishRequests).mockResolvedValue([]);
    vi.mocked(apiClient.checkPublishDuplicates).mockResolvedValue({
      export_id: 'exp_yt02_1',
      has_duplicates: false,
      matches: [],
    } as any);
    vi.mocked(apiClient.fetchSocialReviewContract).mockResolvedValue({
      export_id: 'exp_yt02_1',
      project_id: 'proj_1',
      platforms: [],
    } as any);
    vi.mocked(apiClient.fetchManualFallbackData).mockResolvedValue({
      export_id: 'exp_yt02_1',
      platform: 'youtube',
      title: 'Test YouTube Short',
      caption: 'Test',
      hashtags: ['#Shorts'],
      download_url: '/download',
      studio_url: 'https://studio.youtube.com',
      instructions: ['Upload manually'],
    } as any);
  });

  it('defaults YouTube privacy to private and renders UTF-8 byte counter, tag budget, category, language, and synthetic declaration', async () => {
    render(
      <SocialPublishModal
        isOpen={true}
        onClose={() => {}}
        projectId="proj_1"
        video={mockExport}
      />
    );

    await waitFor(() => {
      const privateRadio = screen.getByRole('radio', { name: /private/i }) as HTMLInputElement;
      expect(privateRadio.checked).toBe(true);
    });

    expect(screen.getByText(/UTF-8 bytes/i)).toBeTruthy();
    expect(screen.getByText(/500 chars \(.*remaining\)/i)).toBeTruthy();
    expect(screen.getByLabelText(/YouTube Category/i)).toBeTruthy();
    expect(screen.getByLabelText(/Video Language/i)).toBeTruthy();
    expect(screen.getByText(/Contains altered or synthetic content/i)).toBeTruthy();

    // Selecting unlisted survives metadata edits
    const unlistedRadio = screen.getByRole('radio', { name: /unlisted/i }) as HTMLInputElement;
    fireEvent.click(unlistedRadio);
    expect(unlistedRadio.checked).toBe(true);
    const titleInput = screen.getByPlaceholderText(/Enter punchy Shorts title/i) as HTMLInputElement;
    fireEvent.change(titleInput, { target: { value: 'Edited Title Here' } });
    expect((screen.getByRole('radio', { name: /unlisted/i }) as HTMLInputElement).checked).toBe(true);
  });

  it('displays privacy mismatch warning and reconnect guidance on PublishingDashboard', () => {
    const req: PublishRequestResponse = {
      id: 'spreq_1',
      project_id: 'proj_1',
      export_id: 'exp_yt02_1',
      idempotency_key: 'idem_12345678',
      selected_account_ids: ['soc_yt_1', 'soc_yt_2'],
      overall_status: 'requires_user_action',
      confirmed_by_user: true,
      confirmed_at: '2026-12-02T00:00:00Z',
      created_at: '2026-12-02T00:00:00Z',
      updated_at: '2026-12-02T00:00:00Z',
      jobs: [
        {
          id: 'job_mismatch',
          request_id: 'spreq_1',
          account_id: 'soc_yt_1',
          account_name: 'My YouTube Channel',
          platform: 'youtube',
          project_id: 'proj_1',
          export_id: 'exp_yt02_1',
          privacy_status: 'public',
          status: 'published',
          current_stage: 'published',
          visibility_status: 'private',
          remote_processing_status: 'processed',
          remote_publication_status: 'published',
          created_at: '2026-12-02T00:00:00Z',
          updated_at: '2026-12-02T00:00:00Z',
        },
        {
          id: 'job_reauth',
          request_id: 'spreq_1',
          account_id: 'soc_yt_2',
          account_name: 'Second Channel',
          platform: 'youtube',
          project_id: 'proj_1',
          export_id: 'exp_yt02_1',
          privacy_status: 'private',
          status: 'requires_user_action',
          current_stage: 'requires_user_action',
          error_code: 'OAUTH_REAUTH_REQUIRED',
          error_message: 'Please reconnect',
          visibility_status: 'unknown',
          remote_processing_status: 'not_submitted',
          remote_publication_status: 'not_published',
          created_at: '2026-12-02T00:00:00Z',
          updated_at: '2026-12-02T00:00:00Z',
        },
      ],
    } as unknown as PublishRequestResponse;

    render(<PublishingDashboard request={req} />);
    expect(screen.getByText(/Privacy mismatch detected/i)).toBeTruthy();
    expect(screen.getByText(/YouTube account reconnection required/i)).toBeTruthy();
  });
});
