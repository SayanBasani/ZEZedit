import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SocialPublishModal } from '../features/social/SocialPublishModal';
import { SocialMetadataAssistant } from '../features/social/SocialMetadataAssistant';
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
      export_id: 'exp_8f_1',
      matches: [],
      exact_matches: [],
      similar_matches: [],
    }),
  };
});

const mockVideo = {
  id: 'exp_8f_1',
  project_id: 'proj_8f',
  title: 'Pour-Over Coffee Masterclass',
  export_preset: 'shorts_9_16',
  target_aspect_ratio: '9:16',
  target_width: 1080,
  target_height: 1920,
  output_path: 'exports/coffee_8f.mp4',
  output_filename: 'coffee_8f.mp4',
  file_size_bytes: 6 * 1024 * 1024,
  duration_seconds: 18.5,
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

const mockYtDraft: SocialMetadataDraftResponse = {
  id: 'smd_yt_1',
  project_id: 'proj_8f',
  export_id: 'exp_8f_1',
  platform: 'youtube',
  recommended: {
    title: 'Pour-Over Coffee Bloom Secret',
    description: 'Master the 30-second bloom for cleaner acidity and extraction.\n\n#Shorts #Coffee',
    hashtags: ['#Shorts', '#Coffee'],
    tags: ['pour-over', 'v60 brewing', 'coffee bloom'],
    pinned_comment_suggestion: 'What is your go-to water temperature for light roasts?',
  },
  alternatives: [
    {
      variant_id: 'alt_1',
      style_label: 'Engaging & Conversational',
      metadata: {
        title: 'Do You Bloom Your Coffee? Here Is Why',
        description: 'Why the coffee bloom changes your cup completely.\n\n#Shorts',
        hashtags: ['#Shorts'],
        tags: ['coffee bloom', 'barista tips'],
        pinned_comment_suggestion: 'Share your favorite pour-over dripper below!',
      },
    },
    {
      variant_id: 'alt_2',
      style_label: 'Curiosity-Driven / Factual',
      metadata: {
        title: 'Inside the 30-Second Coffee Bloom',
        description: 'Key science behind releasing trapped CO2.\n\n#Shorts',
        hashtags: ['#Shorts'],
        tags: ['coffee science', 'brewing'],
        pinned_comment_suggestion: 'Did you notice the degassing bubbles at 12s?',
      },
    },
    {
      variant_id: 'alt_3',
      style_label: 'Direct & Keyword-First',
      metadata: {
        title: 'Coffee Brewing: Pour-Over Bloom Guide',
        description: 'Step by step pour-over blooming.\n\n#Shorts',
        hashtags: ['#Shorts'],
        tags: ['coffee guide', 'v60'],
        pinned_comment_suggestion: 'Bookmark this guide for your next morning brew.',
      },
    },
  ],
  current: {
    title: 'Pour-Over Coffee Bloom Secret',
    description: 'Master the 30-second bloom for cleaner acidity and extraction.\n\n#Shorts #Coffee',
    hashtags: ['#Shorts', '#Coffee'],
    tags: ['pour-over', 'v60 brewing', 'coffee bloom'],
    pinned_comment_suggestion: 'What is your go-to water temperature for light roasts?',
  },
  active_variant_id: 'recommended',
  is_user_edited: false,
  provider_name: 'deterministic',
  generation_mode: 'deterministic_fallback',
  evidence: {
    export_id: 'exp_8f_1',
    project_id: 'proj_8f',
    media_asset_id: 'med_8f',
    clip_start_time: 0,
    clip_end_time: 18.5,
    duration_seconds: 18.5,
    aspect_ratio: '9:16',
    export_title: 'Pour-Over Coffee Masterclass',
    transcript_segments: [{ start_time: 0, end_time: 18, text: 'Pour water and watch the bloom.' }],
    scene_descriptions: [{ timestamp: 2.0, category: 'action', description: 'Water poured over coffee bed' }],
    detected_entities: ['Coffee Dripper', 'Kettle'],
    missing_evidence: [],
  },
  validation: {
    status: 'passed',
    is_valid: true,
    character_counts: { title: 30, description: 75, tags_total_chars: 36 },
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
  export_id: 'exp_8f_1',
  overall_status: 'passed',
  any_stale: false,
  any_blocked: false,
  any_needs_review: false,
  platforms: [
    {
      platform: 'youtube',
      review_exists: true,
      status: 'passed',
      reviewed_metadata_hash: 'hash_1',
      current_metadata_hash: 'hash_1',
      reviewed_evidence_hash: 'ev_1',
      current_evidence_hash: 'ev_1',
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

describe('Stage 8F: Professional Social Publishing UI & AI Metadata Integration', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchSocialPlatforms).mockResolvedValue(mockPlatforms as any);
    vi.mocked(apiClient.fetchManualFallbackData).mockResolvedValue({
      platform: 'youtube',
      title: 'Pour-Over Coffee Bloom Secret',
      caption: 'Master the 30-second bloom.\n\n#Shorts',
      hashtags_text: '#Shorts #Coffee',
      official_studio_url: 'https://studio.youtube.com',
      upload_guidance: ['Upload MP4', 'Paste title', 'Add tags'],
    } as any);
    vi.mocked(apiClient.fetchSocialMetadataDrafts).mockResolvedValue([mockYtDraft]);
    vi.mocked(apiClient.fetchSocialReviewContract).mockResolvedValue(mockReviewContract);
    vi.mocked(apiClient.listExportPublishRequests).mockResolvedValue([]);
    vi.mocked(apiClient.fetchDestinationSession).mockResolvedValue({
      accounts: mockAccounts,
      selected_account_ids: ['acc_yt_sayan'],
      can_proceed: true,
      destination_count: 1,
      available_platforms: ['youtube'],
      summary_text: '1 account selected',
      blocking_reasons: [],
    } as any);
    vi.mocked(apiClient.validateDestinationSelection).mockResolvedValue({
      is_valid: true,
      selected_count: 1,
      accounts: mockAccounts,
      errors: [],
      warnings: [],
    } as any);
    vi.mocked(apiClient.updateSocialMetadataDraft).mockResolvedValue({
      ...mockYtDraft,
      is_user_edited: true,
    });
  });

  afterEach(() => {
    cleanup();
  });

  it('renders all 4 sequential sections in order', async () => {
    render(
      <SocialPublishModal
        isOpen={true}
        onClose={vi.fn()}
        projectId="proj_8f"
        video={mockVideo}
      />
    );

    // Section 1
    expect(screen.getByText('Select Publishing Destinations')).toBeInTheDocument();

    // Section 2
    expect(screen.getByText(/AI Content Assistant — Generate your publishing details/i)).toBeInTheDocument();

    // Section 3
    expect(screen.getByText('Actual Publishing Metadata')).toBeInTheDocument();

    // Section 4
    expect(screen.getByText(/Final Publishing Confirmation/i)).toBeInTheDocument();
  });

  it('synchronizes AI-generated draft directly into the authoritative publishing form', async () => {
    render(
      <SocialPublishModal
        isOpen={true}
        onClose={vi.fn()}
        projectId="proj_8f"
        video={mockVideo}
      />
    );

    // Wait for draft to load and auto-populate Section 3
    await waitFor(() => {
      const titleInput = screen.getByPlaceholderText(/Enter punchy Shorts title.../i) as HTMLInputElement;
      expect(titleInput.value).toBe('Pour-Over Coffee Bloom Secret');
    });

    // Check tags chips populated in Section 3
    expect(screen.getAllByText('pour-over').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('v60 brewing').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('coffee bloom').length).toBeGreaterThanOrEqual(1);

    // Check Pinned Comment is populated
    const pinnedCommentInput = screen.getByPlaceholderText(/Suggest a conversation-starter comment to pin.../i) as HTMLTextAreaElement;
    expect(pinnedCommentInput.value).toContain('What is your go-to water temperature');
  });

  it('displays 3 distinct title angles and allows selecting and applying an alternative angle', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_8f"
        exportId="exp_8f_1"
        selectedPlatforms={['youtube']}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Alternative Title Angles \(Hooks\)/i)).toBeInTheDocument();
    });

    // Verify all 3 title hook angle badges exist
    expect(screen.getAllByText('Engaging & Conversational').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Curiosity-Driven / Factual').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Direct & Keyword-First').length).toBeGreaterThanOrEqual(1);

    // Verify the title texts
    expect(screen.getByText(/"Do You Bloom Your Coffee\? Here Is Why"/i)).toBeInTheDocument();
    expect(screen.getByText(/"Inside the 30-Second Coffee Bloom"/i)).toBeInTheDocument();
    expect(screen.getByText(/"Coffee Brewing: Pour-Over Bloom Guide"/i)).toBeInTheDocument();
  });

  it('enforces YouTube tags 500-character budget and quotes YouTube Help', async () => {
    render(
      <SocialPublishModal
        isOpen={true}
        onClose={vi.fn()}
        projectId="proj_8f"
        video={mockVideo}
      />
    );

    await waitFor(() => {
      expect(screen.getAllByText(/500 chars budget/i).length).toBeGreaterThanOrEqual(1);
    });

    // Verify YouTube Help article quote
    expect(
      screen.getAllByText(/Tags can be useful if the content of your video is commonly misspelled/i).length
    ).toBeGreaterThanOrEqual(1);

    // Add a new tag in Section 3
    const tagInput = screen.getByPlaceholderText(/Add YouTube tag keyword and press Enter.../i);
    fireEvent.change(tagInput, { target: { value: 'specialty coffee' } });
    const addTagBtns = screen.getAllByRole('button', { name: /Add Tag/i });
    fireEvent.click(addTagBtns[addTagBtns.length - 1]);

    expect(screen.getAllByText('specialty coffee').length).toBeGreaterThanOrEqual(1);

    // Remove a tag chip
    const removeButtons = screen.getAllByRole('button', { name: '×' });
    fireEvent.click(removeButtons[removeButtons.length - 1]);
  });

  it('validates YouTube title length and flags invalid < and > angle brackets', async () => {
    render(
      <SocialPublishModal
        isOpen={true}
        onClose={vi.fn()}
        projectId="proj_8f"
        video={mockVideo}
      />
    );

    await waitFor(() => {
      const titleInput = screen.getByPlaceholderText(/Enter punchy Shorts title.../i);
      expect(titleInput).toBeInTheDocument();
    });

    const titleInput = screen.getByPlaceholderText(/Enter punchy Shorts title.../i);

    // Type invalid angle brackets < and >
    fireEvent.change(titleInput, { target: { value: 'Best <Coffee> Brewing Tips' } });

    // Warning message appears
    expect(
      screen.getByText(/YouTube titles cannot contain '<' or '>' characters/i)
    ).toBeInTheDocument();
  });

  it('displays explanatory callout that YouTube video upload API does not auto-pin comments', async () => {
    render(
      <SocialPublishModal
        isOpen={true}
        onClose={vi.fn()}
        projectId="proj_8f"
        video={mockVideo}
      />
    );

    await waitFor(() => {
      expect(
        screen.getByText(/YouTube's official video upload API does not automatically pin comments/i)
      ).toBeInTheDocument();
    });
  });

  it('clicking Apply to Publishing Form explicitly populates Section 3 from the assistant', async () => {
    const handleApply = vi.fn();
    render(
      <SocialMetadataAssistant
        projectId="proj_8f"
        exportId="exp_8f_1"
        selectedPlatforms={['youtube']}
        onApplyToPublishingForm={handleApply}
      />
    );

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Apply to Publishing Form/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Apply to Publishing Form/i }));

    expect(handleApply).toHaveBeenCalledWith(
      expect.objectContaining({
        title: 'Pour-Over Coffee Bloom Secret',
      }),
      'youtube'
    );
  });
});
