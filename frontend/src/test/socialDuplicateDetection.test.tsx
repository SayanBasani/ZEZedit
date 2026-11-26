import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SocialPublishModal } from '../features/social/SocialPublishModal';
import * as apiClient from '../services/apiClient';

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
    publishVideoToSocial: vi.fn(),
    updateSocialMetadataDraft: vi.fn(),
    checkPublishDuplicates: vi.fn(),
  };
});

const mockVideo = {
  id: 'exp_test_dup',
  project_id: 'proj_dup',
  title: 'Awesome Coffee Short',
  export_preset: 'shorts_9_16',
  target_aspect_ratio: '9:16',
  target_width: 1080,
  target_height: 1920,
  output_path: 'exports/coffee.mp4',
  output_filename: 'coffee.mp4',
  file_size_bytes: 5 * 1024 * 1024,
  duration_seconds: 15.0,
  status: 'completed',
  validation_status: 'valid',
  created_at: '2026-11-26T00:00:00Z',
} as any;

const mockPlatforms = [
  {
    platform: 'youtube',
    name: 'YouTube Shorts',
    description: 'YouTube upload.',
    icon: 'youtube',
    supported: true,
    direct_api_supported: true,
    manual_fallback_supported: true,
    manual_upload_url: 'https://studio.youtube.com',
    is_connected: true,
    connected_account_name: 'Sayan Basani',
    connected_account_id: 'UCFKQqySE0G7TNu8n63ZlaDA',
    specs: {
      max_duration_seconds: 60,
      aspect_ratios: ['9:16'],
      max_file_size_mb: 256,
      recommended_codecs: 'H.264/AAC',
      rate_limits: '100 uploads/day',
      requirements: ['Title <= 100 chars'],
    },
  },
];

describe('Duplicate Video Upload Detection UI (Stage 8 Part B)', () => {
  const onClose = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    (apiClient.fetchSocialPlatforms as any).mockResolvedValue(mockPlatforms);
    (apiClient.fetchSocialMetadataDrafts as any).mockResolvedValue([]);
    (apiClient.fetchSocialReviewContract as any).mockResolvedValue({
      export_id: 'exp_test_dup',
      project_id: 'proj_dup',
      overall_status: 'passed',
      any_blocked: false,
      any_needs_review: false,
      any_stale: false,
      platforms: [],
    });
    (apiClient.listExportPublishRequests as any).mockResolvedValue([]);
  });

  afterEach(() => {
    cleanup();
  });

  it('does not display duplicate warning when no duplicates are detected', async () => {
    (apiClient.checkPublishDuplicates as any).mockResolvedValue({
      has_duplicates: false,
      export_id: 'exp_test_dup',
      file_sha256: 'abc123hash',
      matches: [],
      exact_matches: [],
      similar_matches: [],
    });

    render(
      <SocialPublishModal
        isOpen={true}
        onClose={onClose}
        projectId="proj_dup"
        video={mockVideo}
      />
    );

    await waitFor(() => {
      expect(apiClient.checkPublishDuplicates).toHaveBeenCalledWith('exp_test_dup', 'proj_dup');
    });

    expect(screen.queryByTestId('duplicate-upload-warning-card')).toBeNull();
    expect(screen.queryByTestId('duplicate-block-notice')).toBeNull();
  });

  it('renders duplicate warning card when an exact file duplicate is detected', async () => {
    (apiClient.checkPublishDuplicates as any).mockResolvedValue({
      has_duplicates: true,
      export_id: 'exp_test_dup',
      file_sha256: 'f0a40d2938958f9612aeffb3ac994f3c3f24384caaab15a588268c2539335480',
      matches: [
        {
          publication_id: 'pub_prev_01',
          export_id: 'exp_test_dup',
          platform: 'youtube',
          account_id: 'acc_yt_01',
          account_name: 'Sayan Basani',
          published_at: '2026-11-26T05:22:17Z',
          status: 'published',
          title: 'What was that',
          remote_id: 'M0-0syybMXw',
          post_url: 'https://youtube.com/shorts/M0-0syybMXw',
          match_type: 'exact_file_match',
          match_reason: 'Exact file match — identical video file was previously uploaded.',
        },
      ],
      exact_matches: [
        {
          publication_id: 'pub_prev_01',
          export_id: 'exp_test_dup',
          platform: 'youtube',
          account_id: 'acc_yt_01',
          account_name: 'Sayan Basani',
          published_at: '2026-11-26T05:22:17Z',
          status: 'published',
          title: 'What was that',
          remote_id: 'M0-0syybMXw',
          post_url: 'https://youtube.com/shorts/M0-0syybMXw',
          match_type: 'exact_file_match',
          match_reason: 'Exact file match — identical video file was previously uploaded.',
        },
      ],
      similar_matches: [],
    });

    render(
      <SocialPublishModal
        isOpen={true}
        onClose={onClose}
        projectId="proj_dup"
        video={mockVideo}
      />
    );

    await waitFor(() => {
      expect(screen.getByTestId('duplicate-upload-warning-card')).toBeDefined();
    });

    // Check header and badge
    expect(screen.getByText('Previous Upload Found')).toBeDefined();
    expect(screen.getByText('Exact File Match')).toBeDefined();

    // Check match details
    expect(screen.getByText('What was that')).toBeDefined();
    expect(screen.getByText(/Account: Sayan Basani/)).toBeDefined();
    expect(screen.getByText(/ID: M0-0syybMXw/)).toBeDefined();

    // View previous link
    const viewLink = screen.getByText('View Previous Upload').closest('a');
    expect(viewLink).toBeDefined();
    expect(viewLink?.getAttribute('href')).toBe('https://youtube.com/shorts/M0-0syybMXw');

    // Section 4 block notice should be visible until user approves re-upload
    expect(screen.getByTestId('duplicate-block-notice')).toBeDefined();
  });

  it('renders "Possible duplicate — video content appears similar." for Level 2 matches', async () => {
    (apiClient.checkPublishDuplicates as any).mockResolvedValue({
      has_duplicates: true,
      export_id: 'exp_test_dup',
      file_sha256: 'unique_hash_999',
      matches: [
        {
          publication_id: 'pub_sim_01',
          export_id: 'exp_other_cand',
          platform: 'youtube',
          account_id: 'acc_yt_01',
          account_name: 'Sayan Basani',
          published_at: '2026-11-26T05:22:17Z',
          status: 'published',
          title: 'Similar Coffee Short',
          remote_id: 'SIM-VIDEO-ID',
          post_url: 'https://youtube.com/shorts/SIM-VIDEO-ID',
          match_type: 'similar_content',
          match_reason: 'Possible duplicate — video content appears similar.',
        },
      ],
      exact_matches: [],
      similar_matches: [
        {
          publication_id: 'pub_sim_01',
          export_id: 'exp_other_cand',
          platform: 'youtube',
          account_id: 'acc_yt_01',
          account_name: 'Sayan Basani',
          published_at: '2026-11-26T05:22:17Z',
          status: 'published',
          title: 'Similar Coffee Short',
          remote_id: 'SIM-VIDEO-ID',
          post_url: 'https://youtube.com/shorts/SIM-VIDEO-ID',
          match_type: 'similar_content',
          match_reason: 'Possible duplicate — video content appears similar.',
        },
      ],
    });

    render(
      <SocialPublishModal
        isOpen={true}
        onClose={onClose}
        projectId="proj_dup"
        video={mockVideo}
      />
    );

    await waitFor(() => {
      expect(screen.getByTestId('duplicate-upload-warning-card')).toBeDefined();
    });

    expect(screen.getByText('Possible Previous Upload Found')).toBeDefined();
    expect(screen.getByText('Similar Content')).toBeDefined();
    expect(screen.getByText('(Possible duplicate — video content appears similar.)')).toBeDefined();
  });

  it('allows user to approve re-upload with "Continue Uploading Again" and cancel via "Cancel"', async () => {
    (apiClient.checkPublishDuplicates as any).mockResolvedValue({
      has_duplicates: true,
      export_id: 'exp_test_dup',
      file_sha256: 'f0a40d2938958f9612aeffb3ac994f3c3f24384caaab15a588268c2539335480',
      matches: [
        {
          publication_id: 'pub_prev_01',
          export_id: 'exp_test_dup',
          platform: 'youtube',
          account_id: 'acc_yt_01',
          account_name: 'Sayan Basani',
          published_at: '2026-11-26T05:22:17Z',
          status: 'published',
          title: 'What was that',
          remote_id: 'M0-0syybMXw',
          post_url: 'https://youtube.com/shorts/M0-0syybMXw',
          match_type: 'exact_file_match',
          match_reason: 'Exact file match — identical video file was previously uploaded.',
        },
      ],
      exact_matches: [
        {
          publication_id: 'pub_prev_01',
          export_id: 'exp_test_dup',
          platform: 'youtube',
          account_id: 'acc_yt_01',
          account_name: 'Sayan Basani',
          published_at: '2026-11-26T05:22:17Z',
          status: 'published',
          title: 'What was that',
          remote_id: 'M0-0syybMXw',
          post_url: 'https://youtube.com/shorts/M0-0syybMXw',
          match_type: 'exact_file_match',
          match_reason: 'Exact file match — identical video file was previously uploaded.',
        },
      ],
      similar_matches: [],
    });

    render(
      <SocialPublishModal
        isOpen={true}
        onClose={onClose}
        projectId="proj_dup"
        video={mockVideo}
      />
    );

    await waitFor(() => {
      expect(screen.getByTestId('duplicate-upload-warning-card')).toBeDefined();
    });

    // Test Cancel button inside warning card
    const cancelBtn = screen.getByRole('button', { name: 'Cancel' });
    fireEvent.click(cancelBtn);
    expect(onClose).toHaveBeenCalled();

    // Click "Continue Uploading Again"
    const uploadAgainBtn = screen.getByRole('button', { name: 'Continue Uploading Again' });
    fireEvent.click(uploadAgainBtn);

    // Re-upload should be approved and banner shown
    await waitFor(() => {
      expect(screen.getByText('Re-upload Approved')).toBeDefined();
    });

    // Section 4 block notice should be removed
    expect(screen.queryByTestId('duplicate-block-notice')).toBeNull();
  });
});
