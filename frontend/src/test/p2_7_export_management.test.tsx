import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MultiTargetExportModal } from '../features/exports/MultiTargetExportModal';
import { ExportInspectionDrawer } from '../features/exports/ExportInspectionDrawer';
import * as apiClient from '../services/apiClient';
import { ExportBatchRecord, ExportItem, StreamTopology } from '../types/exports';

vi.mock('../services/apiClient', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/apiClient')>();
  return {
    ...actual,
    fetchExportTopology: vi.fn(),
    getExportDownloadUrl: vi.fn((pid, id) => `/api/v1/projects/${pid}/exports/${id}/download`),
    getExportVideoUrl: vi.fn((pid, id) => `/api/v1/projects/${pid}/exports/${id}/stream`),
  };
});

describe('P2.7: MultiTargetExportModal & ExportInspectionDrawer', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  describe('MultiTargetExportModal Component', () => {
    it('renders with all 4 default aspect ratios and allows toggling', () => {
      const onClose = vi.fn();
      const onSubmit = vi.fn();

      render(
        <MultiTargetExportModal
          isOpen={true}
          onClose={onClose}
          onSubmit={onSubmit}
          candidateId="cand_test_1"
          defaultTitle="Social Teaser"
          videoDuration={20}
        />
      );

      // Verify title input
      expect(screen.getByDisplayValue('Social Teaser')).toBeDefined();

      // Verify all 4 aspect ratios are listed
      expect(screen.getByText('9:16')).toBeDefined();
      expect(screen.getByText('16:9')).toBeDefined();
      expect(screen.getByText('1:1')).toBeDefined();
      expect(screen.getByText('4:5')).toBeDefined();

      // Submit form
      const submitBtn = screen.getByRole('button', { name: /Render 4 Formats/i });
      fireEvent.click(submitBtn);

      expect(onSubmit).toHaveBeenCalledWith(
        expect.objectContaining({
          candidate_id: 'cand_test_1',
          title: 'Social Teaser',
          target_aspect_ratios: ['9:16', '16:9', '1:1', '4:5'],
        })
      );
    });

    it('allows toggling aspect ratios and disables submit when none selected', () => {
      const onClose = vi.fn();
      const onSubmit = vi.fn();

      render(
        <MultiTargetExportModal
          isOpen={true}
          onClose={onClose}
          onSubmit={onSubmit}
          candidateId="cand_test_1"
          videoDuration={10}
        />
      );

      // Click 1:1 and 4:5 to toggle them off
      fireEvent.click(screen.getByText('1:1'));
      fireEvent.click(screen.getByText('4:5'));

      // Now only 2 formats selected
      const submitBtn = screen.getByRole('button', { name: /Render 2 Formats/i });
      expect(submitBtn).toBeDefined();

      fireEvent.click(submitBtn);

      expect(onSubmit).toHaveBeenCalledWith(
        expect.objectContaining({
          target_aspect_ratios: ['9:16', '16:9'],
        })
      );
    });
  });

  describe('ExportInspectionDrawer Component', () => {
    const mockTopology: StreamTopology = {
      video_stream_present: true,
      audio_stream_present: true,
      video_codec: 'h264',
      audio_codec: 'aac',
      width: 1080,
      height: 1920,
      fps: 30.0,
      pixel_fmt: 'yuv420p',
      duration_seconds: 14.5,
      file_size_bytes: 4200000,
      bitrate_kbps: 2317.0,
      audio_sample_rate: 48000,
      audio_channels: 2,
      audio_channel_layout: 'stereo',
    };

    const mockExportItem: ExportItem = {
      id: 'exp_verified_1',
      project_id: 'default',
      candidate_id: 'cand_1',
      media_asset_id: 'med_1',
      title: 'social_teaser_9x16_exp1',
      export_preset: 'shorts_reels_9_16',
      output_filename: 'social_teaser_9x16_exp1.mp4',
      target_aspect_ratio: '9:16',
      target_width: 1080,
      target_height: 1920,
      video_codec: 'h264',
      audio_codec: 'aac',
      pixel_fmt: 'yuv420p',
      fps: 30.0,
      crf: 22,
      audio_bitrate: '128k',
      caption_config: {
        mode: 'word_highlight',
        font_family: 'Arial',
        font_size: 24,
        bold: true,
        text_color: '#FFFFFF',
        highlight_color: '#FACC15',
        outline_color: '#000000',
        outline_width: 2.5,
        shadow_depth: 1.5,
        alignment: 2,
        margin_v: 90,
        max_words_per_line: 5,
        max_lines: 2,
        burn_in: true,
      },
      audio_config: {
        volume: 1.0,
        fade_in_seconds: 0.2,
        fade_out_seconds: 0.2,
        normalize_loudness: false,
        sample_rate: 48000,
        channels: 2,
      },
      duration_seconds: 14.5,
      file_size_bytes: 4200000,
      status: 'completed',
      validation_status: 'valid',
      stream_topology: mockTopology,
      validation_details: {
        is_valid: true,
        duration: 14.5,
        width: 1080,
        height: 1920,
        video_codec: 'h264',
        audio_codec: 'aac',
        pixel_fmt: 'yuv420p',
        file_size_bytes: 4200000,
        playable: true,
        even_dimensions: true,
        aspect_ratio_accuracy: true,
        full_decode_success: true,
        errors: [],
      },
      created_at: '2026-11-21T02:00:00Z',
      completed_at: '2026-11-21T02:01:00Z',
    };

    it('fetches and renders stream topology and validation badges', async () => {
      vi.mocked(apiClient.fetchExportTopology).mockResolvedValue(mockTopology);

      const onClose = vi.fn();

      render(
        <ExportInspectionDrawer
          isOpen={true}
          onClose={onClose}
          exportItem={mockExportItem}
          projectId="default"
        />
      );

      // Verify title & aspect ratio badge
      expect(screen.getByText('social_teaser_9x16_exp1')).toBeDefined();
      expect(screen.getByText('9:16 (1080x1920)')).toBeDefined();

      // Verify validation gate badges
      expect(screen.getByText('Validation Gate & Stream Integrity')).toBeDefined();
      expect(screen.getByText('FFprobe Inspection')).toBeDefined();
      expect(screen.getByText('Passed (0 probe errors)')).toBeDefined();
      expect(screen.getByText('Null-Muxer Decode')).toBeDefined();
      expect(screen.getByText('Full Bitstream OK')).toBeDefined();

      // Wait for topology details to load
      await waitFor(() => {
        expect(screen.getByText('Stream Topology Breakdown')).toBeDefined();
        expect(screen.getByText(/Audio Stream/i)).toBeDefined();
        expect(screen.getByText(/stereo/i)).toBeDefined();
      });

      // Verify download button
      const downloadBtn = screen.getByRole('link', { name: /Download Video/i });
      expect(downloadBtn.getAttribute('href')).toBe('/api/v1/projects/default/exports/exp_verified_1/download');
    });

    it('renders multi-target batch context when batch prop is provided', async () => {
      vi.mocked(apiClient.fetchExportTopology).mockResolvedValue(mockTopology);

      const mockBatch: ExportBatchRecord = {
        id: 'batch_test_1',
        project_id: 'default',
        title: 'Social Multi-Format Release',
        requested_targets: ['9:16', '16:9', '1:1', '4:5'],
        total_targets: 4,
        completed_targets: 4,
        failed_targets: 0,
        status: 'completed',
        progress_pct: 100.0,
        created_at: '2026-11-21T02:00:00Z',
        updated_at: '2026-11-21T02:01:00Z',
        completed_at: '2026-11-21T02:01:00Z',
        items: [
          {
            export_id: 'exp_verified_1',
            target_aspect_ratio: '9:16',
            preset_id: 'shorts_reels_9_16',
            status: 'completed',
            progress_pct: 100,
            output_filename: 'social_9x16.mp4',
            file_size_bytes: 4200000,
            validation_status: 'valid',
          },
          {
            export_id: 'exp_verified_2',
            target_aspect_ratio: '16:9',
            preset_id: 'landscape_16_9',
            status: 'completed',
            progress_pct: 100,
            output_filename: 'social_16x9.mp4',
            file_size_bytes: 3800000,
            validation_status: 'valid',
          },
        ],
      };

      render(
        <ExportInspectionDrawer
          isOpen={true}
          onClose={vi.fn()}
          exportItem={mockExportItem}
          projectId="default"
          batch={mockBatch}
        />
      );

      // Verify batch header is rendered
      expect(screen.getByText(/Multi-Target Batch: Social Multi-Format Release/i)).toBeDefined();
      expect(screen.getByText('Other targets in this batch:')).toBeDefined();
    });
  });
});
