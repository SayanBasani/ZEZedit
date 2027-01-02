import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { ShortVideoGeneratorLibrary } from '../features/videos/ShortVideoGeneratorLibrary';
import { VideoEditDashboard } from '../features/videos/VideoEditDashboard';
import * as apiClient from '../services/apiClient';
import { MediaAssetItem } from '../types/projects';

const mockVideoAsset: MediaAssetItem = {
  id: 'med_test_123',
  project_id: 'default',
  original_filename: 'Action_Movie_Scene.mp4',
  storage_path: 'D:/ZezEdit/storage/media/Action_Movie_Scene.mp4',
  is_external: false,
  media_type: 'video',
  file_size_bytes: 104857600,
  mime_type: 'video/mp4',
  duration_seconds: 180.5,
  width: 1920,
  height: 1080,
  fps: 30,
  video_codec: 'h264',
  audio_codec: 'aac',
  availability_status: 'present',
  proxy_reference_path: null,
  thumbnail_reference_path: null,
  proxy_status: 'ready',
  metadata_status: 'complete',
  metadata: { title: 'Action Movie Scene' },
  created_at: new Date().toISOString(),
  updated_at: new Date().toISOString(),
};

describe('Product Restructure — Video-Centric Workflows', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(apiClient, 'fetchAllMedia').mockResolvedValue({
      items: [mockVideoAsset],
      total: 1,
    });
    vi.spyOn(apiClient, 'fetchMediaAsset').mockResolvedValue(mockVideoAsset);
    vi.spyOn(apiClient, 'fetchJobs').mockResolvedValue({ items: [], total: 0 } as any);
    vi.spyOn(apiClient, 'fetchAnalysisRuns').mockResolvedValue([]);
    vi.spyOn(apiClient, 'fetchMediaHighlights').mockResolvedValue([]);
    vi.spyOn(apiClient, 'fetchCandidateGenerationRuns').mockResolvedValue([]);
    vi.spyOn(apiClient, 'fetchCandidateNoveltyHistory').mockResolvedValue({ novelty_records: [], total_indexed: 0 } as any);
  });

  it('renders ShortVideoGeneratorLibrary with direct upload area and video card', async () => {
    const handleOpen = vi.fn();
    render(<ShortVideoGeneratorLibrary onOpenDashboard={handleOpen} />);

    expect(screen.getByText('Short Video Generator')).toBeDefined();
    expect(screen.getByText(/Central video library/i)).toBeDefined();

    await waitFor(() => {
      expect(screen.getByText('Action Movie Scene')).toBeDefined();
    });

    const openBtn = screen.getByRole('button', { name: /Open Video Dashboard/i });
    expect(openBtn).toBeDefined();
    fireEvent.click(openBtn);
    expect(handleOpen).toHaveBeenCalledWith(mockVideoAsset);
  });

  it('supports single video upload and navigates to VideoEditDashboard', async () => {
    const handleOpen = vi.fn();
    const uploadedAsset: MediaAssetItem = {
      ...mockVideoAsset,
      id: 'med_uploaded_999',
      original_filename: 'uploaded_solo.mp4',
    };
    vi.spyOn(apiClient, 'uploadMediaFile').mockResolvedValue(uploadedAsset);

    const { container } = render(<ShortVideoGeneratorLibrary onOpenDashboard={handleOpen} />);
    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    expect(fileInput).toBeDefined();

    const file = new File(['fake video data'], 'uploaded_solo.mp4', { type: 'video/mp4' });
    fireEvent.change(fileInput, { target: { files: [file] } });

    await waitFor(() => {
      expect(apiClient.uploadMediaFile).toHaveBeenCalledWith('all', file, false, true, expect.anything());
      expect(handleOpen).toHaveBeenCalledWith(uploadedAsset);
    });
  });

  it('supports multiple video batch upload and refreshes library', async () => {
    const handleOpen = vi.fn();
    const batchResponse = {
      total: 2,
      succeeded: 2,
      failed: 0,
      items: [
        { filename: 'clip1.mp4', success: true, media_id: 'm1', asset: mockVideoAsset },
        { filename: 'clip2.mp4', success: true, media_id: 'm2', asset: mockVideoAsset },
      ],
    };
    vi.spyOn(apiClient, 'uploadMediaBatch').mockResolvedValue(batchResponse as any);

    const { container } = render(<ShortVideoGeneratorLibrary onOpenDashboard={handleOpen} />);
    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    expect(fileInput).toBeDefined();

    const file1 = new File(['fake-1'], 'clip1.mp4', { type: 'video/mp4' });
    const file2 = new File(['fake-2'], 'clip2.mp4', { type: 'video/mp4' });
    fireEvent.change(fileInput, { target: { files: [file1, file2] } });

    await waitFor(() => {
      expect(apiClient.uploadMediaBatch).toHaveBeenCalledWith('all', [file1, file2], false, true, expect.anything());
    });
  });

  it('renders VideoEditDashboard with 8 horizontal tabs and technical specs', async () => {
    const handleBack = vi.fn();
    render(
      <VideoEditDashboard
        assetId={mockVideoAsset.id}
        projectId="default"
        onBack={handleBack}
      />
    );

    // Header title
    await waitFor(() => {
      expect(screen.getByText('Action Movie Scene')).toBeDefined();
    });

    // Verify unified 7-tab horizontal nav (ZE-20.1 grouped 4 inspection tabs under Video Analysis Details)
    expect(screen.getByRole('button', { name: 'Home' })).toBeDefined();
    expect(screen.queryByRole('button', { name: /Generated Shorts/i })).toBeNull();
    expect(screen.getByRole('button', { name: /Generated Videos/i })).toBeDefined();
    expect(screen.getByRole('button', { name: /Generated Scripts/i })).toBeDefined();
    expect(screen.queryByRole('button', { name: 'Analyzed Frames' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Voice & Transcript Analysis' })).toBeNull();
    expect(screen.queryByRole('button', { name: /Scene Analysis/i })).toBeNull();
    const detailsTab = screen.getByRole('button', { name: 'Video Analysis Details' });
    expect(detailsTab).toBeDefined();

    // Clicking Video Analysis Details reveals the 4 grouped inspection sub-buttons
    fireEvent.click(detailsTab);
    expect(screen.getByTestId('analysis-details-subnav')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Analyzed Frames' })).toBeDefined();
    expect(screen.getByRole('button', { name: 'Voice & Transcript Analysis' })).toBeDefined();
    expect(screen.getByRole('button', { name: /Scene Analysis/i })).toBeDefined();
    fireEvent.click(screen.getByRole('button', { name: 'Home' }));

    // In Home tab: technical specs table
    expect(screen.getByText('Technical Video Specifications')).toBeDefined();
    expect(screen.getByText('1920 x 1080')).toBeDefined();

    // Unified Generate Video / Short modal opens on CTA click
    const genBtns = screen.getAllByRole('button', { name: /Generate Video \/ Short/i });
    expect(genBtns.length).toBeGreaterThanOrEqual(1);
    fireEvent.click(genBtns[0]);

    // 25 Creative Styles is now first & selected by default; switch to Discovery Batch
    expect(await screen.findByTestId('modal-mode-creative_style')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('modal-mode-discovery'));

    expect(screen.getByText('Creative Direction')).toBeDefined();
    expect(screen.getByRole('button', { name: 'Generate 3 Shorts' })).toBeDefined();
  });
});
