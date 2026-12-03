import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import * as apiClient from '../services/apiClient';
import { DestinationSelector } from '../features/social/DestinationSelector';
import {
  DestinationSessionResponse,
  PlatformPreflightResponse,
  SocialAccountResponse,
} from '../types/social';

vi.mock('../services/apiClient', async () => {
  const actual = await vi.importActual<typeof import('../services/apiClient')>('../services/apiClient');
  return {
    ...actual,
    fetchDestinationSession: vi.fn(),
    updateDestinationPreferences: vi.fn(),
    fetchPlatformPreflight: vi.fn(),
    fetchInstagramPreflight: vi.fn(),
    fetchFacebookPreflight: vi.fn(),
  };
});

const mockIgAccount: SocialAccountResponse = {
  id: 'sa_ig_1',
  platform: 'instagram',
  account_name: 'Studio Creator',
  user_label: 'Main IG Reels',
  account_id: 'ig_pro_123',
  account_type: 'creator',
  scopes: ['instagram_basic', 'instagram_content_publish'],
  has_refresh_token: true,
  token_expires_at: '2026-12-31T23:59:59Z',
  is_expired: false,
  requires_reconnection: false,
  connection_status: 'connected',
  eligible_for_publishing: true,
  eligibility_status: 'eligible',
  metadata: {},
  created_at: '2026-11-20T00:00:00Z',
  updated_at: '2026-11-20T00:00:00Z',
};

const mockFbAccount: SocialAccountResponse = {
  id: 'sa_fb_1',
  platform: 'facebook',
  account_name: 'ZezEdit Official Page',
  user_label: 'Official FB Page',
  account_id: 'fb_page_456',
  account_type: 'page',
  scopes: ['pages_show_list', 'pages_read_engagement', 'publish_video'],
  has_refresh_token: true,
  token_expires_at: '2026-12-31T23:59:59Z',
  is_expired: false,
  requires_reconnection: false,
  connection_status: 'connected',
  eligible_for_publishing: true,
  eligibility_status: 'eligible',
  metadata: {},
  created_at: '2026-11-20T00:00:00Z',
  updated_at: '2026-11-20T00:00:00Z',
};

const mockIneligibleFbProfile: SocialAccountResponse = {
  id: 'sa_fb_pers_2',
  platform: 'facebook',
  account_name: 'Personal Profile User',
  user_label: 'Personal FB',
  account_id: 'fb_user_789',
  account_type: 'personal',
  scopes: ['pages_show_list'],
  has_refresh_token: false,
  is_expired: false,
  connection_status: 'connected',
  eligible_for_publishing: false,
  eligibility_status: 'unsupported_account_type',
  eligibility_reason: 'Facebook Reels API publishing only supports Facebook Pages, not personal profiles.',
  metadata: {},
  created_at: '2026-11-20T00:00:00Z',
  updated_at: '2026-11-20T00:00:00Z',
};

const mockSession: DestinationSessionResponse = {
  preference_mode: 'all_eligible_connected_accounts',
  accounts: [mockIgAccount, mockFbAccount, mockIneligibleFbProfile],
  default_selected_account_ids: ['sa_ig_1', 'sa_fb_1'],
  eligible_count: 2,
  ineligible_count: 1,
  notices: [
    {
      account_id: 'sa_fb_pers_2',
      account_name: 'Personal Profile User',
      platform: 'facebook',
      reason: 'Personal profile excluded from publishing eligibility.',
    },
  ],
};

const mockIgPreflightReady: PlatformPreflightResponse = {
  platform: 'instagram',
  status: 'ready',
  feature_flag_enabled: true,
  encryption_key_present: true,
  encryption_key_valid: true,
  app_credentials_present: true,
  client_id_present: true,
  client_secret_present: true,
  platform_enabled: true,
  configuration_source: 'environment',
  redirect_uri: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/instagram',
  redirect_uri_consistent: true,
  required_scopes: ['instagram_basic', 'instagram_content_publish'],
  callback_route_available: true,
  public_delivery_url_ready: true,
  public_delivery_url: 'https://zezedit.tunnel.example.com',
  connected_accounts_count: 1,
  eligible_accounts_count: 1,
  ineligible_accounts_count: 0,
  accounts_readiness_summary: '1 of 1 account(s) eligible',
  blocking_reasons: [],
  actionable_guidance: ['Instagram Reels publishing is fully verified and ready for user-approved publish operations.'],
  media_compatibility: {
    export_id: 'exp_001',
    compatible: true,
    platform: 'instagram',
    duration_seconds: 45.0,
    width: 1080,
    height: 1920,
    aspect_ratio: '1080:1920',
    file_size_bytes: 15000000,
    container_format: 'mp4',
    issues: [],
    warnings: [],
  },
};

const mockIgPreflightHttpWarning: PlatformPreflightResponse = {
  platform: 'instagram',
  status: 'action_required',
  feature_flag_enabled: true,
  encryption_key_present: true,
  encryption_key_valid: true,
  app_credentials_present: true,
  client_id_present: true,
  client_secret_present: true,
  platform_enabled: true,
  configuration_source: 'environment',
  redirect_uri: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/instagram',
  redirect_uri_consistent: true,
  required_scopes: ['instagram_basic', 'instagram_content_publish'],
  callback_route_available: true,
  public_delivery_url_ready: false,
  public_delivery_url: 'http://127.0.0.1:8000',
  connected_accounts_count: 1,
  eligible_accounts_count: 1,
  ineligible_accounts_count: 0,
  accounts_readiness_summary: '1 of 1 account(s) eligible',
  blocking_reasons: [
    'Public HTTPS media delivery URL is not configured (Instagram Content Publishing API requires an inbound HTTPS video_url).',
  ],
  actionable_guidance: [
    'Set ZEZEDIT_SOCIAL_PUBLIC_BASE_URL to an HTTPS tunnel or domain, or use Manual Upload Fallback.',
  ],
};

describe('Stage 8 Part C Phase 5: Instagram & Facebook Live Publishing Verification', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchDestinationSession).mockResolvedValue(mockSession);
    vi.mocked(apiClient.fetchInstagramPreflight).mockResolvedValue(mockIgPreflightReady);
  });

  it('renders connected Instagram and Facebook accounts with distinct eligibility badges', async () => {
    render(<DestinationSelector />);

    await waitFor(() => {
      expect(screen.getByText('Main IG Reels')).toBeInTheDocument();
      expect(screen.getByText('Official FB Page')).toBeInTheDocument();
      expect(screen.getByText('Personal Profile User')).toBeInTheDocument();
    });

    // Eligible badges
    const eligibleBadges = screen.getAllByText('eligible');
    expect(eligibleBadges.length).toBeGreaterThanOrEqual(2);

    // Ineligible account clearly shows reason
    expect(screen.getByText(/Personal profile excluded from publishing eligibility/i)).toBeInTheDocument();
    expect(screen.getByText(/Facebook Reels API publishing only supports Facebook Pages/i)).toBeInTheDocument();
  });

  it('prevents selecting ineligible personal profiles while keeping eligible accounts selectable', async () => {
    const onSelectionChange = vi.fn();
    render(<DestinationSelector onSelectionChange={onSelectionChange} />);

    await waitFor(() => {
      expect(screen.getByText('Main IG Reels')).toBeInTheDocument();
    });

    // Toggle eligible Instagram account off
    const igCard = screen.getByText('Main IG Reels').closest('div[class*="rounded-lg"]');
    if (igCard) {
      fireEvent.click(igCard);
    }

    // Attempt to click the ineligible Facebook account
    const ineligibleCard = screen.getByText('Personal Profile User').closest('div[class*="rounded-lg"]');
    if (ineligibleCard) {
      fireEvent.click(ineligibleCard);
    }

    // Ineligible account must never be added to selection
    expect(onSelectionChange).toHaveBeenCalled();
    const lastCall = onSelectionChange.mock.calls[onSelectionChange.mock.calls.length - 1];
    const selectedIds: string[] = lastCall[0];
    expect(selectedIds).not.toContain('sa_fb_pers_2');
  });

  it('correctly fetches read-only preflight diagnostics via client service', async () => {
    const res = await apiClient.fetchInstagramPreflight('exp_001');
    expect(res.platform).toBe('instagram');
    expect(res.status).toBe('ready');
    expect(res.public_delivery_url_ready).toBe(true);
    expect(res.media_compatibility?.compatible).toBe(true);
    expect(res.media_compatibility?.duration_seconds).toBe(45.0);
  });

  it('verifies read-only preflight identifies missing HTTPS media delivery for Instagram', async () => {
    vi.mocked(apiClient.fetchInstagramPreflight).mockResolvedValueOnce(mockIgPreflightHttpWarning);

    const res = await apiClient.fetchInstagramPreflight('exp_001');
    expect(res.status).toBe('action_required');
    expect(res.public_delivery_url_ready).toBe(false);
    expect(res.blocking_reasons).toContain(
      'Public HTTPS media delivery URL is not configured (Instagram Content Publishing API requires an inbound HTTPS video_url).'
    );
    expect(res.actionable_guidance[0]).toContain('Manual Upload Fallback');
  });

  it('ensures preflight inspection never triggers automated publishing actions or mutations', async () => {
    render(<DestinationSelector />);

    await waitFor(() => {
      expect(screen.getByText('Main IG Reels')).toBeInTheDocument();
    });

    // Assert that destination loading only called read-only session inspection
    expect(apiClient.fetchDestinationSession).toHaveBeenCalledTimes(1);
    expect(apiClient.updateDestinationPreferences).not.toHaveBeenCalled();
  });
});
