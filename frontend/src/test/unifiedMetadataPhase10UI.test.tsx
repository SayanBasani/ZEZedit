import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { BulkArchivePublishModal } from '../features/social/BulkArchivePublishModal';
import { Button } from '../components/ui/Button';
import * as apiClient from '../services/apiClient';

describe('Phase 10 Unified Bulk Metadata & Upload Button Contrast UI', () => {
  it('renders primary Button with high-contrast indigo background instead of white', () => {
    render(<Button variant="primary">Upload New Video</Button>);
    const btn = screen.getByRole('button', { name: /Upload New Video/i });
    expect(btn.className).toContain('bg-indigo-600');
    expect(btn.className).not.toContain('bg-text-primary');
  });

  it('supports platform tabs, field locks, bulk generate partial results, quality check, and payload preview', async () => {
    vi.spyOn(apiClient, 'fetchSocialAccounts').mockResolvedValue([
      {
        id: 'acc_yt',
        platform: 'youtube',
        account_name: 'My YouTube',
        connection_status: 'connected',
        eligibility_status: 'eligible',
        warnings: [],
        created_at: '2026-12-03T10:00:00Z',
        updated_at: '2026-12-03T10:00:00Z',
      } as any,
    ]);
    vi.spyOn(apiClient, 'bulkGenerateSocialMetadata').mockResolvedValue({
      total: 2,
      succeeded: 1,
      failed: 1,
      results: [
        {
          project_id: 'proj_1',
          export_id: 'exp_1',
          success: true,
          drafts: {
            youtube: {
              current: {
                title: 'Generated YT Title 1',
                description: 'Generated YT Desc 1',
                tags: ['gta vi', 'gaming'],
                hashtags: ['#GtaVi'],
              },
            },
            facebook: { current: { description: 'FB Desc 1', hashtags: ['#GtaVi'] } },
            instagram: { current: { caption: 'IG Cap 1', hashtags: ['#GtaVi'] } },
          },
          quality: { youtube: { status: 'ready', issues: [] } },
        },
        {
          project_id: 'proj_1',
          export_id: 'exp_2',
          success: false,
          error_message: 'Missing export',
        },
      ],
    });
    vi.spyOn(apiClient, 'bulkValidateSocialMetadata').mockResolvedValue({
      overall_status: 'warning',
      results: [{ export_id: 'exp_1', platform: 'youtube', status: 'ready', issues: [] }],
    });

    render(
      <BulkArchivePublishModal
        isOpen={true}
        onClose={() => {}}
        videos={[
          { id: 'exp_1', project_id: 'proj_1', title: 'Short 1' },
          { id: 'exp_2', project_id: 'proj_1', title: 'Short 2' },
        ]}
      />
    );

    expect(await screen.findByText(/My YouTube/i)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /Generate Metadata for All/i }));
    expect(await screen.findByText(/1 succeeded, 1 failed/i)).toBeTruthy();
    expect(screen.getByDisplayValue('Generated YT Title 1')).toBeTruthy();

    // Switch to Instagram tab on first video
    const igTabs = screen.getAllByRole('button', { name: /^instagram$/i });
    fireEvent.click(igTabs[0]);
    expect(screen.getByDisplayValue('IG Cap 1')).toBeTruthy();

    // Check Quality & Preview Payloads
    fireEvent.click(screen.getByRole('button', { name: /Check Quality/i }));
    expect(await screen.findByText(/Quality: warning/i)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /Preview Payloads/i }));
    expect(screen.getByText(/"caption": "IG Cap 1"/i)).toBeTruthy();
  });
});
