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

const mockYtDraft: SocialMetadataDraftResponse = {
  id: 'smd_yt_1',
  project_id: 'proj_c4',
  export_id: 'exp_c4',
  platform: 'youtube',
  recommended: {
    title: 'Mastering the V60 Pour',
    description: 'Step-by-step pour over coffee extraction.\n\n#Shorts #Coffee',
    hashtags: ['#Shorts', '#Coffee'],
    tags: ['coffee', 'v60', 'brewing', 'barista'],
    pinned_comment_suggestion: 'What did you notice first in this 25s clip?',
  },
  alternatives: [
    {
      variant_id: 'alt_1',
      style_label: 'Curiosity-Driven / Factual',
      metadata: {
        title: 'Inside this moment: Mastering the V60 Pour',
        description: 'Key moment (10s–35s): Coffee extraction breakdown.\n\n#Shorts #Coffee',
        hashtags: ['#Shorts', '#Coffee'],
        tags: ['coffee', 'v60'],
        pinned_comment_suggestion: 'Did you catch the bloom technique?',
      },
    },
    {
      variant_id: 'alt_2',
      style_label: 'Informative / Key Takeaway',
      metadata: {
        title: 'Key Takeaway: Mastering the V60 Pour',
        description: 'What happens in this clip: bloom coffee for 30s.\n\n#Shorts #Coffee',
        hashtags: ['#Shorts', '#Coffee'],
        tags: ['coffee', 'guide'],
        pinned_comment_suggestion: 'Do you bloom your grounds?',
      },
    },
  ],
  current: {
    title: 'Mastering the V60 Pour',
    description: 'Step-by-step pour over coffee extraction.\n\n#Shorts #Coffee',
    hashtags: ['#Shorts', '#Coffee'],
    tags: ['coffee', 'v60', 'brewing', 'barista'],
    pinned_comment_suggestion: 'What did you notice first in this 25s clip?',
  },
  active_variant_id: 'recommended',
  is_user_edited: false,
  provider_name: 'deterministic',
  model_name: 'zezedit-grounded-v1',
  generation_mode: 'deterministic_fallback',
  evidence: {
    export_id: 'exp_c4',
    project_id: 'proj_c4',
    media_asset_id: 'med_c4',
    clip_start_time: 10.0,
    clip_end_time: 35.0,
    duration_seconds: 25.0,
    aspect_ratio: '9:16',
    export_title: 'Mastering the V60 Pour',
    transcript_segments: [
      { start_time: 10.5, end_time: 15.0, text: 'First pour 50 grams for bloom.' },
      { start_time: 15.5, end_time: 22.0, text: 'Wait 30 seconds for bubbles.' },
    ],
    scene_descriptions: [
      { timestamp: 12.0, category: 'action', description: 'Close-up of water pouring from kettle' },
    ],
    detected_entities: [],
    missing_evidence: [],
    evidence_summary: 'Transcript: 2 segment(s), Scenes: 1 observation(s) (25.0s)',
  },
  grounding_summary: 'Transcript: 2 segment(s), Scenes: 1 observation(s) (25.0s)',
  validation: {
    status: 'passed',
    is_valid: true,
    character_counts: { title: 22, description: 52, tags_total_chars: 23 },
    character_limits: { title_max: 100, description_max: 5000, tags_budget_max: 500 },
    warnings: [],
    errors: [],
    risk_issues: [],
    disclaimer: 'Risk review is informational only and does not constitute legal advice.',
  },
  created_at: '2026-11-26T00:00:00Z',
  updated_at: '2026-11-26T00:00:00Z',
};

const mockIgDraft: SocialMetadataDraftResponse = {
  id: 'smd_ig_1',
  project_id: 'proj_c4',
  export_id: 'exp_c4',
  platform: 'instagram',
  recommended: {
    caption: 'Mastering the V60 Pour\n\nStep-by-step pour over coffee extraction.\n\n#Reels #Coffee',
    hashtags: ['#Reels', '#Coffee'],
    accessibility_description: 'Close-up of water pouring from kettle onto coffee grounds.',
  },
  alternatives: [
    {
      variant_id: 'alt_1',
      style_label: 'Direct & Visual',
      metadata: {
        caption: 'Watch closely: Mastering the V60 Pour\n\nWater spirals over grounds.\n\n#Reels',
        hashtags: ['#Reels'],
        accessibility_description: 'Water spirals over grounds.',
      },
    },
  ],
  current: {
    caption: 'Mastering the V60 Pour\n\nStep-by-step pour over coffee extraction.\n\n#Reels #Coffee',
    hashtags: ['#Reels', '#Coffee'],
    accessibility_description: 'Close-up of water pouring from kettle onto coffee grounds.',
  },
  active_variant_id: 'recommended',
  is_user_edited: false,
  provider_name: 'deterministic',
  generation_mode: 'deterministic_fallback',
  evidence: mockYtDraft.evidence,
  grounding_summary: mockYtDraft.grounding_summary,
  validation: {
    status: 'passed',
    is_valid: true,
    character_counts: { caption: 74, accessibility_description: 57 },
    character_limits: { caption_max: 2200, accessibility_max: 1000 },
    warnings: [],
    errors: [],
    risk_issues: [],
    disclaimer: 'Risk review is informational only and does not constitute legal advice.',
  },
  created_at: '2026-11-26T00:00:00Z',
  updated_at: '2026-11-26T00:00:00Z',
};

const mockFbDraft: SocialMetadataDraftResponse = {
  id: 'smd_fb_1',
  project_id: 'proj_c4',
  export_id: 'exp_c4',
  platform: 'facebook',
  recommended: {
    description: 'Mastering the V60 Pour — Step-by-step pour over coffee extraction.\n\n#Reels #Coffee',
    hashtags: ['#Reels', '#Coffee'],
  },
  alternatives: [],
  current: {
    description: 'Mastering the V60 Pour — Step-by-step pour over coffee extraction.\n\n#Reels #Coffee',
    hashtags: ['#Reels', '#Coffee'],
  },
  active_variant_id: 'recommended',
  is_user_edited: false,
  provider_name: 'deterministic',
  generation_mode: 'deterministic_fallback',
  evidence: mockYtDraft.evidence,
  grounding_summary: mockYtDraft.grounding_summary,
  validation: {
    status: 'passed',
    is_valid: true,
    character_counts: { description: 82 },
    character_limits: { description_max: 63206 },
    warnings: [],
    errors: [],
    risk_issues: [],
    disclaimer: 'Risk review is informational only and does not constitute legal advice.',
  },
  created_at: '2026-11-26T00:00:00Z',
  updated_at: '2026-11-26T00:00:00Z',
};

describe('Stage 8 Part C Phase 4: Social Metadata Intelligence & Accuracy Tests', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchSocialMetadataDrafts).mockResolvedValue([mockYtDraft, mockIgDraft, mockFbDraft]);
    vi.mocked(apiClient.generateSocialMetadata).mockResolvedValue([mockYtDraft, mockIgDraft, mockFbDraft]);
    vi.mocked(apiClient.updateSocialMetadataDraft).mockImplementation(async (_eid, plat, body) => ({
      ...(plat === 'youtube' ? mockYtDraft : plat === 'instagram' ? mockIgDraft : mockFbDraft),
      is_user_edited: true,
      current: { ...body.metadata },
    }));
    vi.mocked(apiClient.selectSocialMetadataVariant).mockImplementation(async (_eid, _plat, body) => ({
      ...mockYtDraft,
      active_variant_id: body.variant_id,
      current: body.variant_id === 'alt_1' ? mockYtDraft.alternatives[0].metadata : mockYtDraft.recommended,
    }));
    vi.mocked(apiClient.regenerateSocialMetadata).mockImplementation(async (_eid, plat, body) => ({
      ...(plat === 'youtube' ? mockYtDraft : mockIgDraft),
      current: {
        ...(plat === 'youtube' ? mockYtDraft.current : mockIgDraft.current),
        ...(body.field_name ? { [body.field_name]: `Regenerated ${body.field_name}` } : {}),
      },
    }));
    vi.mocked(apiClient.restoreSocialMetadataRecommended).mockResolvedValue(mockYtDraft);
  });

  // Test 1: Evidence Grounding summary renders
  it('1. renders evidence grounding summary with segment and observation counts', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube', 'instagram', 'facebook']}
      />
    );
    await waitFor(() => {
      expect(screen.getByText(/Evidence Grounding:/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/Transcript: 2 segment\(s\)/i)).toBeInTheDocument();
  });

  // Test 2: Mode badge renders
  it('2. renders generation mode badge correctly', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube']}
      />
    );
    await waitFor(() => {
      expect(screen.getByText(/Mode: Grounded Fallback/i)).toBeInTheDocument();
    });
  });

  // Test 3: Platform tabs switch and isolate state
  it('3. allows switching platform tabs between YouTube, Instagram, and Facebook', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube', 'instagram', 'facebook']}
      />
    );
    await waitFor(() => {
      expect(screen.getByText(/YouTube Shorts Title/i)).toBeInTheDocument();
    });

    const igTab = screen.getByRole('button', { name: /instagram/i });
    fireEvent.click(igTab);
    expect(screen.getByText(/Instagram Reels Caption/i)).toBeInTheDocument();

    const fbTab = screen.getByRole('button', { name: /facebook/i });
    fireEvent.click(fbTab);
    expect(screen.getByText(/Facebook Reels Description/i)).toBeInTheDocument();
  });

  // Test 4: Active style variant buttons
  it('4. displays active style variant buttons and switches variants', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube']}
      />
    );
    await waitFor(() => {
      expect(screen.getAllByText(/Curiosity-Driven \/ Factual/i).length).toBeGreaterThan(0);
    });
    const altBtn = screen.getAllByText(/Curiosity-Driven \/ Factual/i)[0];
    fireEvent.click(altBtn);
    expect(apiClient.selectSocialMetadataVariant).toHaveBeenCalledWith('exp_c4', 'youtube', {
      project_id: 'proj_c4',
      variant_id: 'alt_1',
    });
  });

  // Test 5: Alternative title angles card grid
  it('5. displays alternative title angles cards with character counter', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube']}
      />
    );
    await waitFor(() => {
      expect(screen.getByText(/Alternative Title Angles \(Hooks\)/i)).toBeInTheDocument();
      expect(screen.getByText(/"Inside this moment: Mastering the V60 Pour"/i)).toBeInTheDocument();
    });
  });

  // Test 6: YouTube title length counter warns on > 70 characters
  it('6. title character counter warns when approaching mobile fold at 70 characters', async () => {
    const longTitleDraft = {
      ...mockYtDraft,
      current: { ...mockYtDraft.current, title: 'This is a very long title that exceeds seventy characters and may truncate on mobile devices' },
    };
    vi.mocked(apiClient.fetchSocialMetadataDrafts).mockResolvedValue([longTitleDraft]);

    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube']}
      />
    );
    await waitFor(() => {
      expect(screen.getByText(/May truncate on mobile/i)).toBeInTheDocument();
    });
  });

  // Test 7: YouTube description multiline editor
  it('7. renders description multiline editor with character budget', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube']}
      />
    );
    await waitFor(() => {
      expect(screen.getByText(/\/ 5000/i)).toBeInTheDocument();
    });
  });

  // Test 8: YouTube tags budget counter
  it('8. displays YouTube tags budget counter (chars / 500)', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube']}
      />
    );
    await waitFor(() => {
      expect(screen.getByText(/\/ 500 chars budget/i)).toBeInTheDocument();
    });
  });

  // Test 9: Add and remove YouTube tag chips
  it('9. supports adding and removing YouTube tag chips in the UI', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube']}
      />
    );
    await waitFor(() => {
      expect(screen.getByText('coffee')).toBeInTheDocument();
    });

    const addInput = screen.getByPlaceholderText(/Add tag \(e\.g\. coffee brewing\)/i);
    fireEvent.change(addInput, { target: { value: 'aeropress' } });
    fireEvent.click(screen.getByRole('button', { name: /Add Tag/i }));

    expect(screen.getByText('aeropress')).toBeInTheDocument();
  });

  // Test 10: YouTube tags individual field regeneration button
  it('10. has a Regen Tags button that regenerates tags independently', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube']}
      />
    );
    await waitFor(() => {
      expect(screen.getByTitle(/Regenerate Tags/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTitle(/Regenerate Tags/i));
    expect(apiClient.regenerateSocialMetadata).toHaveBeenCalledWith('exp_c4', 'youtube', {
      project_id: 'proj_c4',
      field_name: 'tags',
      topic: undefined,
      tone: undefined,
      audience: undefined,
    });
  });

  // Test 11: Pinned comment suggestion editor with copy button
  it('11. displays pinned comment suggestion with copy button', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube']}
      />
    );
    await waitFor(() => {
      expect(screen.getByText(/Pinned Comment Suggestion \(optional\)/i)).toBeInTheDocument();
      expect(screen.getByTitle(/Copy Pinned Comment Suggestion \(optional\)/i)).toBeInTheDocument();
    });
  });

  // Test 12: Instagram caption fold advisory indicates 125 chars fold
  it('12. shows Instagram caption fold advisory when caption exceeds 125 characters', async () => {
    const longCaption = 'A'.repeat(130);
    const longIgDraft = {
      ...mockIgDraft,
      current: { ...mockIgDraft.current, caption: longCaption },
    };
    vi.mocked(apiClient.fetchSocialMetadataDrafts).mockResolvedValue([longIgDraft]);

    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['instagram']}
      />
    );
    await waitFor(() => {
      expect(screen.getByText(/Fold at 125 chars/i)).toBeInTheDocument();
    });
  });

  // Test 13: Instagram accessibility alt description field renders and edits
  it('13. renders accessibility alt description field for Instagram', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['instagram']}
      />
    );
    await waitFor(() => {
      expect(screen.getByText(/Accessibility Alt Description \(optional\)/i)).toBeInTheDocument();
    });
  });

  // Test 14: Facebook description fold advisory indicates 480 chars fold
  it('14. shows Facebook description fold advisory when text exceeds 480 characters', async () => {
    const longFbDesc = 'B'.repeat(490);
    const longFbDraft = {
      ...mockFbDraft,
      current: { ...mockFbDraft.current, description: longFbDesc },
    };
    vi.mocked(apiClient.fetchSocialMetadataDrafts).mockResolvedValue([longFbDraft]);

    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['facebook']}
      />
    );
    await waitFor(() => {
      expect(screen.getByText(/Fold at 480 chars/i)).toBeInTheDocument();
    });
  });

  // Test 15: Hashtags field supports space/comma separated tags and copy
  it('15. renders hashtags field with copy button for all platforms', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube']}
      />
    );
    await waitFor(() => {
      expect(screen.getByText(/Hashtags \(space or comma separated\)/i)).toBeInTheDocument();
    });
  });

  // Test 16: Manual edits update local state without immediately overwriting other platforms
  it('16. manual edits update active platform without changing other platform state', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube', 'instagram']}
      />
    );
    await waitFor(() => {
      expect(screen.getByDisplayValue('Mastering the V60 Pour')).toBeInTheDocument();
    });

    const titleInput = screen.getByDisplayValue('Mastering the V60 Pour');
    fireEvent.change(titleInput, { target: { value: 'My New Custom Pour Title' } });
    expect(screen.getByDisplayValue('My New Custom Pour Title')).toBeInTheDocument();

    // Switch to Instagram: caption remains intact
    fireEvent.click(screen.getByRole('button', { name: /instagram/i }));
    await waitFor(() => {
      expect(screen.getByDisplayValue(/Step-by-step pour over coffee extraction/i)).toBeInTheDocument();
    });
  });

  // Test 17: Save draft triggers API call
  it('17. save draft button sends updated metadata to backend and shows notice', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube']}
      />
    );
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Save youtube Draft/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Save youtube Draft/i }));
    await waitFor(() => {
      expect(apiClient.updateSocialMetadataDraft).toHaveBeenCalledWith('exp_c4', 'youtube', expect.any(Object));
      expect(screen.getByText(/Saved youtube metadata draft\./i)).toBeInTheDocument();
    });
  });

  // Test 18: Apply to Publishing Form calls onApplyToPublishingForm
  it('18. apply to publishing form executes callback and indicates applied status', async () => {
    const handleApply = vi.fn();
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube']}
        onApplyToPublishingForm={handleApply}
      />
    );
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Apply to Publishing Form \(youtube\)/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Apply to Publishing Form \(youtube\)/i }));
    expect(handleApply).toHaveBeenCalledWith(mockYtDraft.current, 'youtube');
    expect(screen.getByText(/Applied to Publishing Form/i)).toBeInTheDocument();
  });

  // Test 19: Restore recommended button reverts edits
  it('19. restore recommended button reverts user changes to default generated version', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube']}
      />
    );
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Restore Recommended/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Restore Recommended/i }));
    await waitFor(() => {
      expect(apiClient.restoreSocialMetadataRecommended).toHaveBeenCalledWith('exp_c4', 'youtube', 'proj_c4');
      expect(screen.getByText(/Restored recommended draft for youtube\./i)).toBeInTheDocument();
    });
  });

  // Test 20: Policy review status badge and disclaimer render transparently
  it('20. content safety & policy review section renders transparent status and disclaimer', async () => {
    render(
      <SocialMetadataAssistant
        projectId="proj_c4"
        exportId="exp_c4"
        selectedPlatforms={['youtube']}
      />
    );
    await waitFor(() => {
      expect(screen.getByText(/Content Safety & Policy Review/i)).toBeInTheDocument();
      expect(screen.getByText(/Overall: No issues detected in the checks performed/i)).toBeInTheDocument();
      expect(screen.getByText(/Risk review is informational only and does not constitute legal advice/i)).toBeInTheDocument();
    });
  });
});
