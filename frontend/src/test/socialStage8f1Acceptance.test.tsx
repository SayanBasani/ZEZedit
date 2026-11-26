import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SocialPublishModal } from '../features/social/SocialPublishModal';
import * as apiClient from '../services/apiClient';
import { SocialMetadataDraftResponse } from '../types/social';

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
    selectSocialMetadataVariant: vi.fn(),
    generateSocialMetadata: vi.fn(),
    regenerateSocialMetadata: vi.fn(),
    restoreSocialMetadataRecommended: vi.fn(),
    checkPublishDuplicates: vi.fn().mockResolvedValue({
      has_duplicates: false,
      export_id: 'exp_8f1_video',
      matches: [],
      exact_matches: [],
      similar_matches: [],
    }),
  };
});

const mockVideo = {
  id: 'exp_8f1_video',
  project_id: 'proj_8f1',
  title: 'Pour-Over Coffee Masterclass',
  export_preset: 'shorts_9_16',
  target_aspect_ratio: '9:16',
  target_width: 1080,
  target_height: 1920,
  output_path: 'exports/coffee_8f1.mp4',
  output_filename: 'coffee_8f1.mp4',
  file_size_bytes: 8 * 1024 * 1024,
  duration_seconds: 22.0,
  status: 'completed',
  validation_status: 'valid',
  created_at: '2026-11-26T00:00:00Z',
} as any;

const mockPlatforms = [
  {
    platform: 'youtube',
    name: 'YouTube Shorts',
    description: 'Official YouTube Shorts upload via Data API v3.',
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
      requirements: ['Title <= 100 chars', 'Tags budget <= 500 chars'],
    },
  },
  {
    platform: 'instagram',
    name: 'Instagram Reels',
    description: 'Instagram Graph API video container.',
    icon: 'instagram',
    supported: true,
    direct_api_supported: true,
    manual_fallback_supported: true,
    manual_upload_url: 'https://instagram.com',
    is_connected: false,
    specs: {
      max_duration_seconds: 90,
      aspect_ratios: ['9:16'],
      max_file_size_mb: 100,
      recommended_codecs: 'H.264/AAC',
      rate_limits: '25 posts/day',
      requirements: ['Caption <= 2200 chars'],
    },
  },
];

const mockAccounts = [
  {
    id: 'acc_yt_sayan',
    platform: 'youtube',
    account_name: 'Sayan Basani',
    user_label: 'Sayan YouTube',
    connection_status: 'connected',
    eligible_for_publishing: true,
    eligibility_status: 'eligible',
    requires_reconnection: false,
    is_expired: false,
    created_at: '2026-11-26T00:00:00Z',
    updated_at: '2026-11-26T00:00:00Z',
    metadata: {},
  },
];

const mockInitialDraft: SocialMetadataDraftResponse = {
  id: 'smd_yt_8f1',
  project_id: 'proj_8f1',
  export_id: 'exp_8f1_video',
  platform: 'youtube',
  recommended: {
    title: 'Initial AI Generated Title',
    description: 'Initial AI description with coffee advice.\n\n#Shorts',
    hashtags: ['#Shorts'],
    tags: ['initial-tag-1', 'initial-tag-2'],
    pinned_comment_suggestion: 'Initial pinned comment suggestion?',
  },
  alternatives: [
    {
      variant_id: 'alt_1',
      style_label: 'Engaging & Conversational',
      metadata: {
        title: 'Engaging Coffee Angle',
        description: 'Engaging description\n\n#Shorts',
        hashtags: ['#Shorts'],
        tags: ['engaging-tag'],
        pinned_comment_suggestion: 'Engaging question?',
      },
    },
    {
      variant_id: 'alt_2',
      style_label: 'Curiosity-Driven / Factual',
      metadata: {
        title: 'Curiosity Coffee Angle',
        description: 'Curiosity description\n\n#Shorts',
        hashtags: ['#Shorts'],
        tags: ['curiosity-tag'],
        pinned_comment_suggestion: 'Curious question?',
      },
    },
    {
      variant_id: 'alt_3',
      style_label: 'Direct & Keyword-First',
      metadata: {
        title: 'Direct Keyword Coffee Angle',
        description: 'Direct description\n\n#Shorts',
        hashtags: ['#Shorts'],
        tags: ['direct-tag'],
        pinned_comment_suggestion: 'Direct action?',
      },
    },
  ],
  current: {
    title: 'Initial AI Generated Title',
    description: 'Initial AI description with coffee advice.\n\n#Shorts',
    hashtags: ['#Shorts'],
    tags: ['initial-tag-1', 'initial-tag-2'],
    pinned_comment_suggestion: 'Initial pinned comment suggestion?',
  },
  active_variant_id: 'recommended',
  is_user_edited: false,
  provider_name: 'deterministic',
  generation_mode: 'deterministic_fallback',
  evidence: {
    export_id: 'exp_8f1_video',
    project_id: 'proj_8f1',
    media_asset_id: 'med_8f1',
    clip_start_time: 0,
    clip_end_time: 22.0,
    duration_seconds: 22.0,
    aspect_ratio: '9:16',
    export_title: 'Pour-Over Coffee Masterclass',
    transcript_segments: [{ start_time: 1, end_time: 15, text: 'Pour water slowly in circles.' }],
    scene_descriptions: [{ timestamp: 3.0, category: 'action', description: 'Pouring water from kettle' }],
    detected_entities: ['Gooseneck Kettle'],
    missing_evidence: [],
  },
  validation: {
    status: 'passed',
    is_valid: true,
    character_counts: { title: 26, description: 52, tags_total_chars: 26 },
    character_limits: { title_max: 100, description_max: 5000, tags_budget_max: 500 },
    warnings: [],
    errors: [],
    risk_issues: [],
    disclaimer: 'Informational only',
  },
  created_at: '2026-11-26T00:00:00Z',
  updated_at: '2026-11-26T00:00:00Z',
};

const mockReviewContract = {
  export_id: 'exp_8f1_video',
  overall_status: 'passed',
  any_stale: false,
  any_blocked: false,
  any_needs_review: false,
  platforms: [
    {
      platform: 'youtube',
      review_exists: true,
      status: 'passed',
      reviewed_metadata_hash: 'hash_8f1',
      current_metadata_hash: 'hash_8f1',
      reviewed_evidence_hash: 'ev_8f1',
      current_evidence_hash: 'ev_8f1',
      is_stale: false,
      unresolved_warnings_count: 0,
      needs_review_count: 0,
      has_blocking_issues: false,
      user_acknowledged: false,
      acknowledgement_valid: false,
      blocking_reasons: [],
      disclaimer: 'Informational only',
    },
  ],
} as any;

describe('Stage 8F.1: Publishing Metadata End-to-End Acceptance Audit', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchSocialPlatforms).mockResolvedValue(mockPlatforms as any);
    vi.mocked(apiClient.fetchManualFallbackData).mockResolvedValue({
      platform: 'youtube',
      title: 'Initial AI Generated Title',
      caption: 'Initial AI description with coffee advice.\n\n#Shorts',
      hashtags_text: '#Shorts',
      official_studio_url: 'https://studio.youtube.com',
      upload_guidance: ['Upload MP4', 'Paste title', 'Add tags'],
    } as any);
    vi.mocked(apiClient.fetchSocialMetadataDrafts).mockResolvedValue([mockInitialDraft]);
    vi.mocked(apiClient.fetchSocialReviewContract).mockResolvedValue(mockReviewContract);
    vi.mocked(apiClient.listExportPublishRequests).mockResolvedValue([]);
    vi.mocked(apiClient.fetchDestinationSession).mockResolvedValue({
      accounts: mockAccounts,
      default_selected_account_ids: ['acc_yt_sayan'],
      can_proceed: true,
      eligible_count: 1,
      ineligible_count: 0,
      notices: [],
    } as any);
    vi.mocked(apiClient.validateDestinationSelection).mockResolvedValue({
      is_valid: true,
      selected_count: 1,
      accounts: mockAccounts,
      errors: [],
      warnings: [],
    } as any);
    vi.mocked(apiClient.updateSocialMetadataDraft).mockResolvedValue({
      ...mockInitialDraft,
      is_user_edited: true,
    });
    vi.mocked(apiClient.submitMultiPublishRequest).mockResolvedValue({
      id: 'spreq_8f1_audited',
      project_id: 'proj_8f1',
      export_id: 'exp_8f1_video',
      idempotency_key: 'idem_8f1',
      selected_account_ids: ['acc_yt_sayan'],
      overall_status: 'queued',
      confirmed_by_user: true,
      confirmed_at: '2026-11-26T00:00:00Z',
      created_at: '2026-11-26T00:00:00Z',
      updated_at: '2026-11-26T00:00:00Z',
      jobs: [
        {
          id: 'spjob_8f1_1',
          request_id: 'spreq_8f1_audited',
          account_id: 'acc_yt_sayan',
          platform: 'youtube',
          project_id: 'proj_8f1',
          export_id: 'exp_8f1_video',
          privacy_status: 'private',
          status: 'queued',
          current_stage: 'queued',
          retry_count: 0,
          created_at: '2026-11-26T00:00:00Z',
          updated_at: '2026-11-26T00:00:00Z',
        },
      ],
    } as any);
  });

  afterEach(() => {
    cleanup();
  });

  it('verifies that final edited title and description in Section 3 are authoritative and saved to SQLite before publishing', async () => {
    render(
      <SocialPublishModal
        isOpen={true}
        onClose={vi.fn()}
        projectId="proj_8f1"
        video={mockVideo}
      />
    );

    // Wait for auto-population from draft
    await waitFor(() => {
      const titleInput = screen.getByPlaceholderText(/Enter punchy Shorts title.../i) as HTMLInputElement;
      expect(titleInput.value).toBe('Initial AI Generated Title');
    });

    // 1. Edit Section 3 Title and Description
    const titleInput = screen.getByPlaceholderText(/Enter punchy Shorts title.../i) as HTMLInputElement;
    fireEvent.change(titleInput, { target: { value: 'Audited Final Title: Hand Pour Precision' } });

    const descInput = screen.getByPlaceholderText(/Write detailed description with context.../i) as HTMLTextAreaElement;
    fireEvent.change(descInput, { target: { value: 'Audited Final Description: Clean bloom step.\n\n#Shorts #Coffee' } });

    // 2. Select Private privacy status
    const privateRadio = screen.getByRole('radio', { name: /private/i });
    fireEvent.click(privateRadio);

    // 3. Confirm publishing
    fireEvent.click(
      screen.getByText(/I confirm sending this video and platform metadata/i)
    );

    const publishBtn = screen.getByRole('button', { name: /Confirm & Publish to 1 Selected Account/i });
    fireEvent.click(publishBtn);

    // 4. Verify that updateSocialMetadataDraft was invoked with the exact edited metadata
    await waitFor(() => {
      expect(apiClient.updateSocialMetadataDraft).toHaveBeenCalledWith(
        'exp_8f1_video',
        'youtube',
        expect.objectContaining({
          project_id: 'proj_8f1',
          metadata: expect.objectContaining({
            title: 'Audited Final Title: Hand Pour Precision',
            description: 'Audited Final Description: Clean bloom step.\n\n#Shorts #Coffee',
          }),
        })
      );
    });

    // 5. Verify that submitMultiPublishRequest was called with private privacy setting
    expect(apiClient.submitMultiPublishRequest).toHaveBeenCalledWith(
      expect.objectContaining({
        project_id: 'proj_8f1',
        export_id: 'exp_8f1_video',
        selected_account_ids: ['acc_yt_sayan'],
        confirmed_by_user: true,
        privacy_settings: expect.objectContaining({
          acc_yt_sayan: 'private',
        }),
      })
    );
  });

  it('displays unsaved changes indicator when editing Section 3 and clears it after clicking Save Draft', async () => {
    render(
      <SocialPublishModal
        isOpen={true}
        onClose={vi.fn()}
        projectId="proj_8f1"
        video={mockVideo}
      />
    );

    await waitFor(() => {
      const titleInput = screen.getByPlaceholderText(/Enter punchy Shorts title.../i);
      expect(titleInput).toBeInTheDocument();
    });

    const titleInput = screen.getByPlaceholderText(/Enter punchy Shorts title.../i);
    fireEvent.change(titleInput, { target: { value: 'Modified Title Without Save' } });

    // Unsaved changes badge visible
    expect(screen.getByText('Unsaved Edits')).toBeInTheDocument();

    // Click Save Draft button
    const saveDraftBtns = screen.getAllByRole('button', { name: /Save youtube Draft/i });
    fireEvent.click(saveDraftBtns[saveDraftBtns.length - 1]);

    await waitFor(() => {
      expect(apiClient.updateSocialMetadataDraft).toHaveBeenCalledWith(
        'exp_8f1_video',
        'youtube',
        expect.objectContaining({
          metadata: expect.objectContaining({
            title: 'Modified Title Without Save',
          }),
        })
      );
      // Unsaved edits badge clears
      expect(screen.queryByText('Unsaved Edits')).not.toBeInTheDocument();
    });
  });

  it('verifies platform isolation: switching to Instagram presents only supported fields', async () => {
    render(
      <SocialPublishModal
        isOpen={true}
        onClose={vi.fn()}
        projectId="proj_8f1"
        video={mockVideo}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('Instagram Reels')).toBeInTheDocument();
    });

    // Click Instagram tab in Section 3
    const igTabBtn = screen.getByRole('button', { name: /Instagram Reels/i });
    fireEvent.click(igTabBtn);

    // Instagram form fields are present: Caption and Accessibility Description
    expect(screen.getByPlaceholderText(/Write engaging caption for Reels.../i)).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/Visual description for screen readers.../i)).toBeInTheDocument();

    // YouTube-only fields (Tags budget gauge, YouTube tag input, YouTube title input) are NOT shown on Instagram tab
    expect(screen.queryByPlaceholderText(/Enter punchy Shorts title.../i)).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText(/Add YouTube tag keyword and press Enter.../i)).not.toBeInTheDocument();
    expect(screen.queryByText(/500 chars budget/i)).not.toBeInTheDocument();
  });
});
