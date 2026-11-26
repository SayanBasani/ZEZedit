import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { SocialMetadataAssistant } from '../features/social/SocialMetadataAssistant';
import * as apiClient from '../services/apiClient';
import { SocialMetadataDraftResponse } from '../types/social';

vi.mock('../services/apiClient', async () => {
  const actual = await vi.importActual<typeof import('../services/apiClient')>('../services/apiClient');
  return {
    ...actual,
    fetchSocialMetadataDrafts: vi.fn(),
    generateSocialMetadata: vi.fn(),
    updateSocialMetadataDraft: vi.fn(),
    selectSocialMetadataVariant: vi.fn(),
    regenerateSocialMetadata: vi.fn(),
    restoreSocialMetadataRecommended: vi.fn(),
  };
});

const ytDraft: SocialMetadataDraftResponse = {
  id: 'smd_1',
  project_id: 'proj_1',
  export_id: 'exp_1',
  platform: 'youtube',
  recommended: {
    title: 'Coffee Bloom Tip',
    description: 'Always bloom your grounds for 30 seconds.',
    hashtags: ['#Coffee', '#Shorts'],
    pinned_comment_suggestion: 'How do you brew?',
  },
  alternatives: [
    {
      variant_id: 'alt_1',
      style_label: 'Engaging & Conversational',
      metadata: {
        title: 'Do You Bloom Your Coffee?',
        description: 'Quick 30s tip.',
        hashtags: ['#Coffee'],
      },
    },
  ],
  current: {
    title: 'Coffee Bloom Tip',
    description: 'Always bloom your grounds for 30 seconds.',
    hashtags: ['#Coffee', '#Shorts'],
    pinned_comment_suggestion: 'How do you brew?',
  },
  active_variant_id: 'recommended',
  is_user_edited: false,
  provider_name: 'deterministic',
  model_name: 'zezedit-grounded-v1',
  generation_mode: 'deterministic_fallback',
  evidence: {
    export_id: 'exp_1',
    project_id: 'proj_1',
    media_asset_id: 'med_1',
    clip_start_time: 10,
    clip_end_time: 25,
    duration_seconds: 15,
    aspect_ratio: '9:16',
    export_title: 'Coffee Bloom Tip',
    transcript_segments: [{ start_time: 12, end_time: 18, text: 'Bloom for 30 seconds.' }],
    scene_descriptions: [],
    detected_entities: [],
    missing_evidence: ['No cached scene/visual descriptions found within the clip time range'],
  },
  validation: {
    status: 'warning',
    is_valid: true,
    character_counts: { title: 16, description: 42 },
    character_limits: { title_max: 100, description_max: 5000 },
    warnings: [],
    errors: [],
    risk_issues: [
      {
        code: 'LIMITED_CLIP_EVIDENCE',
        severity: 'warning',
        message: 'Metadata was generated with limited clip evidence.',
        suggestion: 'Review before publishing.',
        is_uncertain_risk: true,
      },
    ],
    disclaimer: 'Risk review is informational only and does not constitute legal advice.',
  },
  created_at: '2026-11-25T00:00:00Z',
  updated_at: '2026-11-25T00:00:00Z',
};

describe('Stage 4: SocialMetadataAssistant', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchSocialMetadataDrafts).mockResolvedValue([]);
    vi.mocked(apiClient.generateSocialMetadata).mockResolvedValue([ytDraft]);
    vi.mocked(apiClient.updateSocialMetadataDraft).mockResolvedValue({
      ...ytDraft,
      is_user_edited: true,
      current: { ...ytDraft.current, title: 'Edited Title' },
    });
  });

  it('generates metadata, displays character counters & risk review, and saves edits', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_1"
        exportId="exp_1"
        selectedPlatforms={['youtube', 'instagram']}
      />
    );

    const genBtn = screen.getByRole('button', { name: /Generate AI Metadata/i });
    await waitFor(() => expect(genBtn).not.toBeDisabled());
    fireEvent.click(genBtn);

    await waitFor(() => {
      expect(screen.getByDisplayValue('Coffee Bloom Tip')).toBeInTheDocument();
    });

    expect(screen.getByText('16 / 100')).toBeInTheDocument();
    expect(screen.getByText(/Metadata was generated with limited clip evidence/i)).toBeInTheDocument();

    const titleInput = screen.getByDisplayValue('Coffee Bloom Tip');
    fireEvent.change(titleInput, { target: { value: 'Edited Title' } });
    fireEvent.click(screen.getByRole('button', { name: /Save youtube Draft/i }));

    await waitFor(() => {
      expect(apiClient.updateSocialMetadataDraft).toHaveBeenCalledWith('exp_1', 'youtube', {
        project_id: 'proj_1',
        metadata: expect.objectContaining({ title: 'Edited Title' }),
      });
    });
  });
});
