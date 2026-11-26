import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { DestinationSelector } from '../features/social/DestinationSelector';
import * as apiClient from '../services/apiClient';
import { DestinationSessionResponse } from '../types/social';

vi.mock('../services/apiClient', async () => {
  const actual = await vi.importActual<typeof import('../services/apiClient')>('../services/apiClient');
  return {
    ...actual,
    fetchDestinationSession: vi.fn(),
    updateDestinationPreferences: vi.fn(),
  };
});

const mockSession: DestinationSessionResponse = {
  preference_mode: 'all_eligible_connected_accounts',
  eligible_count: 3,
  ineligible_count: 1,
  default_selected_account_ids: ['acc_yt_1', 'acc_yt_2', 'acc_fb_1'],
  notices: [],
  accounts: [
    {
      id: 'acc_yt_1',
      platform: 'youtube',
      account_name: 'Channel A',
      user_label: 'Channel A',
      account_id: 'UC_A',
      has_refresh_token: true,
      is_expired: false,
      connection_status: 'connected',
      eligible_for_publishing: true,
      eligibility_status: 'eligible',
      metadata: {},
      created_at: '2026-11-25T00:00:00Z',
      updated_at: '2026-11-25T00:00:00Z',
    },
    {
      id: 'acc_yt_2',
      platform: 'youtube',
      account_name: 'Channel B',
      user_label: 'Channel B',
      account_id: 'UC_B',
      has_refresh_token: true,
      is_expired: false,
      connection_status: 'connected',
      eligible_for_publishing: true,
      eligibility_status: 'eligible',
      metadata: {},
      created_at: '2026-11-25T00:00:00Z',
      updated_at: '2026-11-25T00:00:00Z',
    },
    {
      id: 'acc_ig_bad',
      platform: 'instagram',
      account_name: 'Personal IG',
      user_label: 'Personal IG',
      account_id: 'IG_P',
      has_refresh_token: false,
      is_expired: false,
      connection_status: 'connected',
      eligible_for_publishing: false,
      eligibility_status: 'unsupported_account_type',
      eligibility_reason: 'Personal Instagram accounts cannot use the Content Publishing API.',
      metadata: {},
      created_at: '2026-11-25T00:00:00Z',
      updated_at: '2026-11-25T00:00:00Z',
    },
    {
      id: 'acc_fb_1',
      platform: 'facebook',
      account_name: 'Page A',
      user_label: 'Page A',
      account_id: 'FB_A',
      has_refresh_token: false,
      is_expired: false,
      connection_status: 'connected',
      eligible_for_publishing: true,
      eligibility_status: 'eligible',
      metadata: {},
      created_at: '2026-11-25T00:00:00Z',
      updated_at: '2026-11-25T00:00:00Z',
    },
  ],
};

describe('Stage 3: DestinationSelector', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchDestinationSession).mockResolvedValue(mockSession);
    vi.mocked(apiClient.updateDestinationPreferences).mockResolvedValue({
      preference_mode: 'remember_last_selected',
      last_selected_account_ids: ['acc_yt_1'],
    });
  });

  it('selects all eligible connected accounts by default and excludes ineligible ones', async () => {
    const onSelectionChange = vi.fn();
    render(<DestinationSelector onSelectionChange={onSelectionChange} />);

    await waitFor(() => {
      expect(screen.getByText('Channel A')).toBeInTheDocument();
    });

    expect(screen.getByText(/Personal Instagram accounts cannot use/i)).toBeInTheDocument();
    expect(
      screen.getByText(
        (_, node) =>
          node?.tagName === 'DIV' &&
          (node.className || '').includes('font-mono') &&
          /3\s*selected destinations/i.test(node.textContent || '')
      )
    ).toBeInTheDocument();

    await waitFor(() => {
      const lastCall = onSelectionChange.mock.calls[onSelectionChange.mock.calls.length - 1];
      expect(lastCall[0]).toEqual(['acc_yt_1', 'acc_yt_2', 'acc_fb_1']);
    });
  });

  it('supports deselecting individual accounts, Deselect All, and Select All', async () => {
    const onSelectionChange = vi.fn();
    render(<DestinationSelector onSelectionChange={onSelectionChange} />);

    await waitFor(() => {
      expect(screen.getByText('Channel B')).toBeInTheDocument();
    });

    // Uncheck Channel B
    fireEvent.click(screen.getByText('Channel B'));
    await waitFor(() => {
      const lastCall = onSelectionChange.mock.calls[onSelectionChange.mock.calls.length - 1];
      expect(lastCall[0]).toEqual(['acc_yt_1', 'acc_fb_1']);
    });

    // Deselect All
    fireEvent.click(screen.getByRole('button', { name: 'Deselect All' }));
    await waitFor(() => {
      const lastCall = onSelectionChange.mock.calls[onSelectionChange.mock.calls.length - 1];
      expect(lastCall[0]).toEqual([]);
    });

    // Select All
    fireEvent.click(screen.getByRole('button', { name: 'Select All' }));
    await waitFor(() => {
      const lastCall = onSelectionChange.mock.calls[onSelectionChange.mock.calls.length - 1];
      expect(lastCall[0]).toEqual(['acc_yt_1', 'acc_yt_2', 'acc_fb_1']);
    });
  });
});
