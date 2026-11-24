import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { TimelineEditor } from '../features/timeline/TimelineEditor';
import * as apiClient from '../services/apiClient';
import { ProjectItem } from '../types/projects';

vi.mock('../services/apiClient', async () => {
  const actual = await vi.importActual<typeof apiClient>('../services/apiClient');
  return {
    ...actual,
    fetchTimeline: vi.fn(),
    fetchTimelineHistory: vi.fn(),
    fetchAIConversation: vi.fn(),
    fetchAIPlans: vi.fn(),
    fetchProjectMedia: vi.fn(),
    undoTimeline: vi.fn(),
    redoTimeline: vi.fn(),
    splitTimelineClip: vi.fn(),
    deleteTimelineClip: vi.fn(),
    duplicateTimelineClip: vi.fn(),
    updateTimelineClipProps: vi.fn(),
    trimTimelineClip: vi.fn(),
    addCandidateToTimeline: vi.fn(),
    addCandidatesBatchToTimeline: vi.fn(),
    reorderTimelineClips: vi.fn(),
    validateTimelineSequence: vi.fn(),
    fetchProjectHighlights: vi.fn(),
    fetchMediaHighlights: vi.fn(),
    renderTimeline: vi.fn(),
    updateTimelineTrack: vi.fn(),
    linkTimelineClips: vi.fn(),
    unlinkTimelineClip: vi.fn(),
    rippleDeleteTimelineClip: vi.fn(),
    fetchAudioWaveform: vi.fn(),
  };
});

const mockProject: ProjectItem = {
  id: 'proj_p3_1',
  name: 'P3.1 Audio Mixing Project',
  description: 'Timeline audio mixing & ripple test',
  status: 'active',
  project_config: {},
  storage_subdir: 'proj_p3_1',
  last_opened_at: null,
  archived_at: null,
  created_at: '2026-11-21T00:00:00Z',
  updated_at: '2026-11-21T00:00:00Z',
};

const mockTimelineWithTracks: any = {
  id: 'tl_p3_1',
  project_id: 'proj_p3_1',
  name: 'Multi-Track Audio Timeline',
  duration: 40.0,
  fps: 30,
  canvas_width: 1080,
  canvas_height: 1920,
  aspect_ratio: '9:16',
  tracks: [
    {
      id: 'tr_video_1',
      timeline_id: 'tl_p3_1',
      name: 'V1 Main Video',
      track_type: 'video',
      track_subtype: 'main_video',
      track_order: 0,
      is_visible: true,
      is_muted: false,
      is_locked: false,
      is_solo: false,
      volume: 1.0,
      pan: 0.0,
      ducking_enabled: false,
      height: 64,
      created_at: '2026-11-21T00:00:00Z',
      updated_at: '2026-11-21T00:00:00Z',
      clips: [
        {
          id: 'clip_v1',
          timeline_id: 'tl_p3_1',
          track_id: 'tr_video_1',
          source_media_id: 'med_video_1',
          candidate_id: null,
          clip_type: 'video',
          name: 'Hero Shot',
          timeline_start: 0.0,
          timeline_end: 15.0,
          source_in: 0.0,
          source_out: 15.0,
          speed: 1.0,
          volume: 1.0,
          opacity: 1.0,
          transform_props: null,
          content_props: null,
          audio_props: { fade_in: 1.0, fade_out: 1.5, pan: 0.0, is_muted: false },
          linked_clip_id: 'clip_a1',
          created_at: '2026-11-21T00:00:00Z',
          updated_at: '2026-11-21T00:00:00Z',
        },
      ],
    },
    {
      id: 'tr_audio_1',
      timeline_id: 'tl_p3_1',
      name: 'A1 Dialogue',
      track_type: 'audio',
      track_subtype: 'source_audio',
      track_order: 1,
      is_visible: true,
      is_muted: false,
      is_locked: false,
      is_solo: false,
      volume: 1.2,
      pan: -0.1,
      ducking_enabled: false,
      height: 64,
      created_at: '2026-11-21T00:00:00Z',
      updated_at: '2026-11-21T00:00:00Z',
      clips: [
        {
          id: 'clip_a1',
          timeline_id: 'tl_p3_1',
          track_id: 'tr_audio_1',
          source_media_id: 'med_audio_1',
          candidate_id: null,
          clip_type: 'audio',
          name: 'Hero Voice',
          timeline_start: 0.0,
          timeline_end: 15.0,
          source_in: 0.0,
          source_out: 15.0,
          speed: 1.0,
          volume: 1.0,
          opacity: 1.0,
          transform_props: null,
          content_props: null,
          audio_props: { fade_in: 0.5, fade_out: 0.5, pan: 0.0, is_muted: false },
          linked_clip_id: 'clip_v1',
          created_at: '2026-11-21T00:00:00Z',
          updated_at: '2026-11-21T00:00:00Z',
        },
      ],
    },
    {
      id: 'tr_audio_2',
      timeline_id: 'tl_p3_1',
      name: 'A2 Music',
      track_type: 'audio',
      track_subtype: 'source_audio',
      track_order: 2,
      is_visible: true,
      is_muted: false,
      is_locked: false,
      is_solo: false,
      volume: 0.6,
      pan: 0.2,
      ducking_enabled: true,
      ducking_source_track_id: 'tr_audio_1',
      ducking_target_db: -18.0,
      height: 64,
      created_at: '2026-11-21T00:00:00Z',
      updated_at: '2026-11-21T00:00:00Z',
      clips: [
        {
          id: 'clip_a2',
          timeline_id: 'tl_p3_1',
          track_id: 'tr_audio_2',
          source_media_id: 'med_music_1',
          candidate_id: null,
          clip_type: 'audio',
          name: 'Upbeat Background Track',
          timeline_start: 0.0,
          timeline_end: 30.0,
          source_in: 0.0,
          source_out: 30.0,
          speed: 1.0,
          volume: 0.8,
          opacity: 1.0,
          transform_props: null,
          content_props: null,
          audio_props: null,
          linked_clip_id: null,
          created_at: '2026-11-21T00:00:00Z',
          updated_at: '2026-11-21T00:00:00Z',
        },
      ],
    },
  ],
  created_at: '2026-11-21T00:00:00Z',
  updated_at: '2026-11-21T00:00:00Z',
};

describe('P3.1: Timeline Multi-Track Audio Mixing, Ducking & Ripple Operations', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchTimeline).mockResolvedValue(mockTimelineWithTracks);
    vi.mocked(apiClient.fetchTimelineHistory).mockResolvedValue({ history: [], can_undo: false, can_redo: false } as any);
    vi.mocked(apiClient.fetchAIConversation).mockResolvedValue({ id: 'conv_1', messages: [] } as any);
    vi.mocked(apiClient.fetchAIPlans).mockResolvedValue([] as any);
    vi.mocked(apiClient.fetchProjectMedia).mockResolvedValue({ items: [], total: 0 } as any);
    vi.mocked(apiClient.fetchProjectHighlights).mockResolvedValue({ items: [], total: 0 } as any);
    vi.mocked(apiClient.fetchAudioWaveform).mockResolvedValue({
      media_asset_id: 'med_audio_1',
      source_signature: 'sig',
      channels: 1,
      sample_rate: 100,
      duration_seconds: 15.0,
      peak_count: 50,
      peaks: Array.from({ length: 50 }, () => 0.5),
      is_cached: true,
    });
  });

  it('renders track headers with volume fader, pan slider, solo, mute, and ducking buttons', async () => {
    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByText('V1 Main Video')).toBeInTheDocument();
      expect(screen.getByText('A1 Dialogue')).toBeInTheDocument();
      expect(screen.getByText('A2 Music')).toBeInTheDocument();
    });

    // Check Solo buttons
    const soloButtons = screen.getAllByTestId('track-solo-btn');
    expect(soloButtons.length).toBe(3);

    // Check Mute buttons
    const muteButtons = screen.getAllByTestId('track-mute-btn');
    expect(muteButtons.length).toBe(3);

    // Check Volume sliders
    const volumeSliders = screen.getAllByTestId('track-volume-slider');
    expect(volumeSliders.length).toBe(3);

    // Check Pan sliders
    const panSliders = screen.getAllByTestId('track-pan-slider');
    expect(panSliders.length).toBe(3);

    // Ducking toggle on audio tracks (A1 and A2)
    const duckingButtons = screen.getAllByTestId('track-ducking-toggle');
    expect(duckingButtons.length).toBe(2);
  });

  it('handles track solo and mute toggles via updateTimelineTrack', async () => {
    vi.mocked(apiClient.updateTimelineTrack).mockResolvedValue({
      ...mockTimelineWithTracks.tracks[1],
      is_solo: true,
    });

    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByText('A1 Dialogue')).toBeInTheDocument();
    });

    const soloButtons = screen.getAllByTestId('track-solo-btn');
    // Click solo on A1 Dialogue (index 1)
    fireEvent.click(soloButtons[1]);

    await waitFor(() => {
      expect(apiClient.updateTimelineTrack).toHaveBeenCalledWith(
        'proj_p3_1',
        'tl_p3_1',
        'tr_audio_1',
        { is_solo: true }
      );
    });
  });

  it('handles track volume and pan slider adjustments', async () => {
    vi.mocked(apiClient.updateTimelineTrack).mockResolvedValue({
      ...mockTimelineWithTracks.tracks[0],
      volume: 1.5,
    });

    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByText('V1 Main Video')).toBeInTheDocument();
    });

    const volumeSliders = screen.getAllByTestId('track-volume-slider');
    fireEvent.change(volumeSliders[0], { target: { value: '1.5' } });

    await waitFor(() => {
      expect(apiClient.updateTimelineTrack).toHaveBeenCalledWith(
        'proj_p3_1',
        'tl_p3_1',
        'tr_video_1',
        { volume: 1.5 }
      );
    });
  });

  it('renders audio waveform canvas on audio clips', async () => {
    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByText('Hero Voice')).toBeInTheDocument();
      expect(screen.getByText('Upbeat Background Track')).toBeInTheDocument();
    });

    await waitFor(() => {
      const waveformCanvases = screen.getAllByTestId('audio-waveform-canvas');
      expect(waveformCanvases.length).toBeGreaterThanOrEqual(1);
    });
  });

  it('displays linked clip badge on linked clips', async () => {
    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByText('Hero Shot')).toBeInTheDocument();
      expect(screen.getByText('Hero Voice')).toBeInTheDocument();
    });

    const linkedBadges = screen.getAllByTestId('linked-clip-indicator');
    expect(linkedBadges.length).toBe(2);
  });

  it('supports Ripple Edit mode toggle and ripple delete trigger', async () => {
    vi.mocked(apiClient.rippleDeleteTimelineClip).mockResolvedValue([]);

    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByText('Hero Shot')).toBeInTheDocument();
    });

    // Find ripple mode toggle
    const rippleToggle = screen.getByTestId('timeline-ripple-toggle');
    expect(rippleToggle).toBeInTheDocument();
    expect(rippleToggle).toHaveTextContent('OFF');

    fireEvent.click(rippleToggle);
    expect(rippleToggle).toHaveTextContent('ON');

    // Select a clip and click Ripple Del button
    const clipEl = screen.getByText('Hero Shot');
    fireEvent.click(clipEl);

    const rippleDelBtn = screen.getByTestId('timeline-ripple-delete');
    expect(rippleDelBtn).not.toBeDisabled();
    fireEvent.click(rippleDelBtn);

    await waitFor(() => {
      expect(apiClient.rippleDeleteTimelineClip).toHaveBeenCalledWith(
        'proj_p3_1',
        'tl_p3_1',
        { clip_id: 'clip_v1', shift_all_unlocked: true }
      );
    });
  });
});
