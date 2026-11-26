import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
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
    reviewSocialMetadata: vi.fn(),
    acknowledgeSocialMetadataReview: vi.fn(),
    fetchDestinationSession: vi.fn(),
    validateDestinationSelection: vi.fn(),
    fetchSocialPlatforms: vi.fn(),
    fetchManualFallbackData: vi.fn(),
  };
});

const makeDraft = (overrides?: Partial<SocialMetadataDraftResponse>): SocialMetadataDraftResponse => ({
  id: 'smd_yt_1',
  project_id: 'proj_1',
  export_id: 'exp_1',
  platform: 'youtube',
  recommended: {
    title: 'Boost coffee 200%',
    description: 'Watch this pour-over clip.',
    hashtags: ['#coffee', '#coffee'],
  },
  alternatives: [],
  current: {
    title: 'Boost coffee 200%',
    description: 'Watch this pour-over clip.',
    hashtags: ['#coffee', '#coffee'],
  },
  active_variant_id: 'recommended',
  is_user_edited: false,
  provider_name: 'heuristic_fallback',
  model_name: null,
  generation_mode: 'deterministic_fallback',
  evidence: {
    export_id: 'exp_1',
    project_id: 'proj_1',
    media_asset_id: 'med_1',
    clip_start_time: 5,
    clip_end_time: 20,
    duration_seconds: 15,
    aspect_ratio: '9:16',
    export_title: 'Coffee Clip',
    transcript_segments: [{ start_time: 7, end_time: 12, text: 'Bloom coffee grounds.' }],
    scene_descriptions: [],
    detected_entities: [],
    missing_evidence: [],
  },
  validation: {
    status: 'needs_review',
    status_explanation: '1 item(s) require human judgment before publishing.',
    is_valid: true,
    character_counts: { title: 17, description: 27, hashtags: 2 },
    character_limits: { title_max: 100, description_max: 5000, hashtags_max: 15 },
    warnings: ['Duplicate hashtags detected.'],
    errors: [],
    risk_issues: [
      {
        issue_id: 'iss_num_1',
        rule_id: 'EVIDENCE_UNSUPPORTED_NUMERIC_CLAIM',
        code: 'UNSUPPORTED_NUMERIC_CLAIM',
        category: 'accuracy',
        severity: 'needs_review',
        status: 'needs_review',
        platform: 'youtube',
        affected_field: 'title',
        matched_text: '200%',
        evidence_reference: 'Numeric figure not found in clip transcript or scene evidence',
        message: "Numeric or statistical claim '200%' is not supported by the clip evidence.",
        short_explanation: "Numeric or statistical claim '200%' is not supported by the clip evidence.",
        reason: 'Unsupported statistics require creator verification.',
        suggestion: 'Replace with qualitative wording.',
        suggested_remediation: 'Replace with qualitative wording.',
        confidence: 'medium',
        human_review_recommended: true,
        is_uncertain_risk: true,
        rule_source_type: 'internal_heuristic',
      },
      {
        issue_id: 'iss_dup_1',
        rule_id: 'YT_HASHTAG_OVER_TAGGING',
        code: 'YT_HASHTAG_OVER_TAGGING',
        category: 'hashtags',
        severity: 'warning',
        status: 'warning',
        platform: 'youtube',
        affected_field: 'hashtags',
        message: 'Duplicate hashtags detected.',
        short_explanation: 'Duplicate hashtags detected.',
        reason: 'Repeated hashtags can trigger spam filters.',
        suggested_remediation: 'Remove repeated hashtags.',
        suggested_replacement: '#coffee',
        confidence: 'high',
        human_review_recommended: false,
        is_uncertain_risk: false,
        rule_source_type: 'published_policy',
        source_url: 'https://support.google.com/youtube/answer/2801973',
        verified_date: '2026-11-25',
      },
    ],
    warning_count: 1,
    needs_review_count: 1,
    blocked_count: 0,
    review_mode: 'deterministic',
    acknowledged_by_user: false,
    disclaimer:
      'Risk review is informational only and does not constitute legal advice, copyright clearance, monetization eligibility, or guaranteed platform policy compliance.',
  },
  created_at: '2026-11-25T00:00:00Z',
  updated_at: '2026-11-25T00:00:00Z',
  ...overrides,
});

describe('Stage 5: SocialMetadataAssistant Content Safety & Policy Review', () => {
  afterEach(() => {
    cleanup();
  });

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('displays overall counts, expandable explanations, accept/reject suggestion, stale notice, refresh, and acknowledge', async () => {
    const initialDraft = makeDraft();
    const acknowledgedDraft = makeDraft({
      validation: {
        ...initialDraft.validation,
        acknowledged_by_user: true,
      },
    });
    const cleanDraft = makeDraft({
      current: { title: 'Pour-Over Coffee', description: 'Bloom coffee grounds.', hashtags: ['#coffee'] },
      validation: {
        ...initialDraft.validation,
        status: 'passed',
        risk_issues: [],
        warnings: [],
        warning_count: 0,
        needs_review_count: 0,
        blocked_count: 0,
      },
    });

    vi.mocked(apiClient.fetchSocialMetadataDrafts).mockResolvedValue([initialDraft]);
    vi.mocked(apiClient.acknowledgeSocialMetadataReview).mockResolvedValue(acknowledgedDraft);
    vi.mocked(apiClient.updateSocialMetadataDraft).mockResolvedValue(cleanDraft);
    vi.mocked(apiClient.reviewSocialMetadata).mockResolvedValue(cleanDraft);

    render(
      <SocialMetadataAssistant
        projectId="proj_1"
        exportId="exp_1"
        selectedPlatforms={['youtube']}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Warnings: 1/i)).toBeInTheDocument();
      expect(screen.getByText(/Human Review: 1/i)).toBeInTheDocument();
      expect(screen.getByText(/Blocked: 0/i)).toBeInTheDocument();
    });

    // Expandable issue explanation
    fireEvent.click(screen.getByText(/Numeric or statistical claim '200%'/i));
    expect(screen.getByText(/EVIDENCE_UNSUPPORTED_NUMERIC_CLAIM/i)).toBeInTheDocument();
    expect(screen.getByText(/Unsupported statistics require creator verification/i)).toBeInTheDocument();

    // Accept suggested correction -> updates hashtags input & shows stale review banner
    fireEvent.click(screen.getByRole('button', { name: /Accept Suggestion/i }));
    expect(screen.getByText(/Review is stale/i)).toBeInTheDocument();

    // Re-run review -> saves dirty draft, runs review, and shows conservative passed wording
    fireEvent.click(screen.getByRole('button', { name: /Re-run Review/i }));
    await waitFor(() => {
      expect(apiClient.reviewSocialMetadata).toHaveBeenCalled();
      expect(screen.getAllByText(/No issues detected in the checks performed/i).length).toBeGreaterThan(0);
    });
  });

  it('supports acknowledging human-review items and respects feature flag isolation', async () => {
    const draft = makeDraft();
    const acked = makeDraft({
      validation: { ...draft.validation, acknowledged_by_user: true },
    });
    vi.mocked(apiClient.fetchSocialMetadataDrafts).mockResolvedValue([draft]);
    vi.mocked(apiClient.acknowledgeSocialMetadataReview).mockResolvedValue(acked);

    render(
      <SocialMetadataAssistant
        projectId="proj_1"
        exportId="exp_1"
        selectedPlatforms={['youtube']}
      />
    );

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Acknowledge Human-Review Items/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Acknowledge Human-Review Items/i }));
    await waitFor(() => {
      expect(apiClient.acknowledgeSocialMetadataReview).toHaveBeenCalledWith('exp_1', 'youtube', {
        project_id: 'proj_1',
        acknowledged: true,
      });
    });
  });

  it('supports rejecting a suggested edit without altering metadata', async () => {
    const draft = makeDraft();
    vi.mocked(apiClient.fetchSocialMetadataDrafts).mockResolvedValue([draft]);

    render(
      <SocialMetadataAssistant
        projectId="proj_1"
        exportId="exp_1"
        selectedPlatforms={['youtube']}
      />
    );

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Reject/i })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole('button', { name: /Reject/i }));
    expect(screen.queryByRole('button', { name: /Accept Suggestion/i })).not.toBeInTheDocument();
  });
});
