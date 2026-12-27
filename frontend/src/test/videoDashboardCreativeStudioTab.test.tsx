import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { VideoEditDashboard } from '../features/videos/VideoEditDashboard';
import * as apiClient from '../services/apiClient';
import { MediaAssetItem } from '../types/projects';

vi.mock('../services/apiClient');

const mockAssetA: MediaAssetItem = {
  id: 'med_a',
  project_id: 'proj_1',
  original_filename: 'hero_cut.mp4',
  storage_path: 'media/hero_cut.mp4',
  is_external: false,
  media_type: 'video',
  file_size_bytes: 25000000,
  duration_seconds: 90,
  width: 1920,
  height: 1080,
  fps: 30,
  video_codec: 'h264',
  audio_codec: 'aac',
  mime_type: 'video/mp4',
  availability_status: 'present',
  proxy_reference_path: null,
  thumbnail_reference_path: null,
  proxy_status: 'ready',
  metadata_status: 'ready',
  created_at: '2026-12-26T00:00:00Z',
  updated_at: '2026-12-26T00:00:00Z',
  metadata: { title: 'Hero Cut' },
};

const baseStyle = {
  primary_style_id: 'multi_clip_storytelling',
  primary_style_name: 'Multi-Clip Storytelling',
  modifier_ids: [],
  creative_direction: 'best_overall',
  artistic_preset_id: 'natural',
  edit_mode: 'montage',
  story_mode: 'chronological',
  pacing: 'narrative',
  mood: 'neutral',
  energy: 'medium',
  min_duration_sec: 15,
  max_duration_sec: 90,
  beat_max_sec: 10,
  transition_type: 'dissolve',
  transition_duration_sec: 0.25,
  audio_mode: 'original',
  preserve_original_audio: true,
  music_ducking_enabled: true,
  music_ducking_db: -12,
  audio_fade_sec: 0.15,
  subtitles_enabled: false,
  text_mode: 'none',
  requires_music: false,
  requires_tts: false,
  requires_avatar: false,
  required_capabilities: [],
  required_analysis: [],
  color: {
    brightness: 0,
    contrast: 1,
    saturation: 1,
    gamma: 1,
    temperature: 0,
    tint: 0,
    blur: 0,
    sharpen: 0,
    vignette: 0,
    is_grayscale: false,
  },
  warnings: [],
};

const planForA = {
  id: 'cep_a',
  project_id: 'proj_1',
  media_asset_id: 'med_a',
  timeline_id: 'tl_a',
  title: 'Hero Sequence A',
  style: baseStyle,
  segments: [
    {
      source_media_id: 'med_a',
      source_in: 0,
      source_out: 4,
      label: 'Hero Beat One',
      speed: 1,
      speed_segments: [],
      track_slot: 'main',
      transition_in: null,
      transition_duration_sec: 0,
      metadata: {},
    },
  ],
  text_overlays: [],
  sfx_events: [],
  voiceover_clips: [],
  music_volume: 0.45,
  canvas_width: 720,
  canvas_height: 1280,
  fps: 30,
  total_duration_seconds: 4,
  status: 'compiled',
  created_at: '2026-12-26T00:00:00Z',
  updated_at: '2026-12-26T00:00:00Z',
};

const planForOtherVideo = {
  ...planForA,
  id: 'cep_b',
  media_asset_id: 'med_other',
  timeline_id: 'tl_b',
  title: 'Other Video Plan',
  segments: [
    {
      ...planForA.segments[0],
      source_media_id: 'med_other',
      label: 'Unrelated Beat',
    },
  ],
};

describe('ZE-12.3 Embedded Creative Studio Tab in VideoEditDashboard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
    vi.mocked(apiClient.fetchMediaAsset).mockResolvedValue(mockAssetA);
    vi.mocked(apiClient.fetchAnalysisRuns).mockResolvedValue([]);
    vi.mocked(apiClient.fetchJobs).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(apiClient.fetchMediaHighlights).mockResolvedValue([]);
    vi.mocked(apiClient.fetchCandidateGenerationRuns).mockResolvedValue([]);
    vi.mocked(apiClient.fetchCandidateNoveltyHistory).mockResolvedValue(null as any);
    vi.mocked(apiClient.fetchAnalysisScenes).mockResolvedValue([]);
    vi.mocked(apiClient.fetchAnalysisTranscript).mockResolvedValue(null as any);
    vi.mocked(apiClient.fetchAnalysisCacheInfo).mockResolvedValue(null as any);
    vi.mocked(apiClient.fetchProjectExports).mockResolvedValue({ items: [], count: 0 } as any);
    vi.mocked(apiClient.fetchCreativeStyles).mockResolvedValue([]);
    vi.mocked(apiClient.fetchTtsProviders).mockResolvedValue([]);
    vi.mocked(apiClient.fetchPresenterPresets).mockResolvedValue([]);
    vi.mocked(apiClient.fetchProjectMedia).mockResolvedValue({ items: [mockAssetA], total: 1 });
    vi.mocked(apiClient.fetchProjectMusicTracks).mockResolvedValue([]);
    vi.mocked(apiClient.fetchCreativePresets).mockResolvedValue([]);
    vi.mocked(apiClient.listProjectCreativePlans).mockResolvedValue([planForA, planForOtherVideo] as any);
    vi.mocked(apiClient.getMediaEntityTimeline).mockResolvedValue([]);
    vi.mocked(apiClient.getGlobalThumbnailUrl).mockImplementation((id) => `/api/v1/media/${id}/thumbnail`);
    vi.mocked(apiClient.getStreamMediaUrl).mockImplementation((id) => `/api/v1/media/${id}/stream`);
  });

  it('embeds Creative Studio with scoped plans, Active badge, analysis banner, and Multi-Video handoff', async () => {
    const onOpenCreativeStudio = vi.fn();
    render(
      <VideoEditDashboard
        assetId="med_a"
        projectId="proj_1"
        onOpenCreativeStudio={onOpenCreativeStudio}
        onBack={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('Hero Cut')).toBeInTheDocument();
    });

    // Header no longer duplicates Multi-Video Studio; open embedded Creative Studio tab
    expect(screen.queryByRole('button', { name: 'Multi-Video Studio' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Creative Studio' }));

    // Embedded Creative Studio mounts without project dropdown and scopes plans strictly to med_a
    expect(await screen.findByTestId('creative-studio-view')).toBeInTheDocument();
    expect(screen.queryByTestId('studio-project-select')).not.toBeInTheDocument();
    expect(await screen.findByText('Hero Beat One')).toBeInTheDocument();
    expect(screen.queryByText('Unrelated Beat')).not.toBeInTheDocument();
    expect(screen.getByText('Active')).toBeInTheDocument();
    expect(screen.getByTestId('studio-subtitles-toggle')).toHaveTextContent('Subtitles: OFF (default)');
    expect(screen.getByText(/Analyze this video first/i)).toBeInTheDocument();

    // Persistence is scoped to projectId.assetId in embedded mode
    await waitFor(() => {
      expect(window.localStorage.getItem('zezedit.creativeStudio.lastPlan.proj_1.med_a')).toBeTruthy();
      expect(window.localStorage.getItem('zezedit.creativeStudio.lastPlan.proj_1')).toBeNull();
    });

    // Standalone Multi-Video Studio remains one click away
    const multiBtns = screen.getAllByRole('button', { name: 'Multi-Video Studio' });
    fireEvent.click(multiBtns[0]);
    expect(onOpenCreativeStudio).toHaveBeenCalledWith('med_a', 'proj_1');
  });

  it('unifies Creative Studio and Batch Short exports inside Generated Videos with source filter and Timeline handoff', async () => {
    vi.mocked(apiClient.fetchProjectExports).mockResolvedValue({
      items: [
        {
          id: 'exp_studio_1',
          project_id: 'proj_1',
          media_asset_id: 'med_a',
          candidate_id: null,
          timeline_id: 'tl_a',
          title: 'Anime Action Cut',
          output_filename: 'anime_action.mp4',
          status: 'completed',
          validation_status: 'valid',
          target_aspect_ratio: '9:16',
          target_width: 720,
          target_height: 1280,
          video_codec: 'h264',
          audio_codec: 'aac',
          file_size_bytes: 1024000,
          duration_seconds: 18,
          created_at: '2026-12-26T01:00:00Z',
        },
        {
          id: 'exp_batch_1',
          project_id: 'proj_1',
          media_asset_id: 'med_a',
          candidate_id: 'cand_1',
          timeline_id: null,
          title: 'Viral Hook #1',
          output_filename: 'viral_hook_1.mp4',
          status: 'completed',
          validation_status: 'valid',
          target_aspect_ratio: '9:16',
          target_width: 720,
          target_height: 1280,
          video_codec: 'h264',
          audio_codec: 'aac',
          file_size_bytes: 512000,
          duration_seconds: 15,
          created_at: '2026-12-26T00:30:00Z',
        },
      ],
      count: 2,
    } as any);

    render(<VideoEditDashboard assetId="med_a" projectId="proj_1" onBack={vi.fn()} />);

    fireEvent.click(await screen.findByRole('button', { name: /Generated Videos/i }));

    expect(await screen.findByText('Anime Action Cut')).toBeInTheDocument();
    expect(screen.getByText('Viral Hook #1')).toBeInTheDocument();
    expect(screen.getByText('Studio Sequence')).toBeInTheDocument();
    expect(screen.getByText('Batch Short')).toBeInTheDocument();

    // Open Linear-style Filters popover and filter to Studio Sequences only
    fireEvent.click(screen.getByRole('button', { name: /Toggle filters/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Studio Sequences' }));
    expect(screen.getByText('Anime Action Cut')).toBeInTheDocument();
    expect(screen.queryByText('Viral Hook #1')).not.toBeInTheDocument();

    // Filter to Batch Shorts only
    fireEvent.click(screen.getByRole('button', { name: 'Batch Shorts' }));
    expect(screen.queryByText('Anime Action Cut')).not.toBeInTheDocument();
    expect(screen.getByText('Viral Hook #1')).toBeInTheDocument();

    // Back to All Sources and verify Timeline handoff button exists on Studio export
    fireEvent.click(screen.getByRole('button', { name: 'All Sources' }));
    expect(screen.getByRole('button', { name: 'Edit sequence in Timeline Editor' })).toBeInTheDocument();
  });
});
