import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { TimelineEditor } from '../features/timeline/TimelineEditor';
import * as apiClient from '../services/apiClient';
import { ProjectItem } from '../types/projects';
import { TimelineRecord, VideoEffectPreset, SupportedTransitionPreset } from '../types/timeline';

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
    updateTimelineClipProps: vi.fn(),
    trimTimelineClip: vi.fn(),
    fetchAudioWaveform: vi.fn(),
    fetchCaptionPresets: vi.fn(),
    fetchVideoEffectPresets: vi.fn(),
    fetchSupportedTransitions: vi.fn(),
    createTimelineTransition: vi.fn(),
    updateTimelineTransition: vi.fn(),
    deleteTimelineTransition: vi.fn(),
  };
});

const mockProject: ProjectItem = {
  id: 'proj_p3_3',
  name: 'P3.3 Transitions & Effects Project',
  description: 'Timeline effects and transitions testing',
  status: 'active',
  project_config: {},
  storage_subdir: 'proj_p3_3',
  last_opened_at: null,
  archived_at: null,
  created_at: '2026-11-22T00:00:00Z',
  updated_at: '2026-11-22T00:00:00Z',
};

const mockEffectPresets: VideoEffectPreset[] = [
  {
    id: 'cinematic_warm',
    name: 'Cinematic Warm',
    description: 'Warm golden tones with boosted contrast',
    color_grading: { brightness: 0.05, contrast: 1.15, saturation: 1.1, gamma: 1.05, temperature: 0.25, tint: 0.05 },
    effects: { blur: 0, sharpen: 1.0, vignette: 0.2, is_grayscale: false, preset_id: 'cinematic_warm' },
  },
  {
    id: 'noir_bw',
    name: 'Noir B&W',
    description: 'Dramatic high-contrast black and white',
    color_grading: { brightness: 0.0, contrast: 1.3, saturation: 0.0, gamma: 0.95, temperature: 0.0, tint: 0.0 },
    effects: { blur: 0, sharpen: 1.5, vignette: 0.35, is_grayscale: true, preset_id: 'noir_bw' },
  },
];

const mockSupportedTransitions: SupportedTransitionPreset[] = [
  { type: 'dissolve', name: 'Cross Dissolve', description: 'Smooth cross-dissolve', default_duration: 1.0 },
  { type: 'wipeleft', name: 'Wipe Left', description: 'Linear wipe left', default_duration: 1.0 },
  { type: 'fadeblack', name: 'Fade to Black', description: 'Fade through black', default_duration: 1.0 },
];

const mockTimelineWithAdjacentClips: TimelineRecord = {
  id: 'tl_p3_3_test',
  project_id: 'proj_p3_3',
  name: 'Main Sequence',
  fps: 30,
  duration: 8.0,
  canvas_width: 1920,
  canvas_height: 1080,
  time_base: '1/30',
  revision: 1,
  is_active: true,
  created_at: '2026-11-22T00:00:00Z',
  updated_at: '2026-11-22T00:00:00Z',
  tracks: [
    {
      id: 'tr_video_1',
      timeline_id: 'tl_p3_3_test',
      name: 'V1 - Main Video',
      track_type: 'video',
      track_subtype: 'main_video' as any,
      track_order: 0,
      height: 72,
      is_muted: false,
      is_locked: false,
      is_visible: true,
      volume: 1.0,
      pan: 0.0,
      ducking_enabled: false,
      ducking_source_track_id: null,
      ducking_target_db: -12.0,
      created_at: '2026-11-22T00:00:00Z',
      updated_at: '2026-11-22T00:00:00Z',
      clips: [
        {
          id: 'clip_vid_1',
          timeline_id: 'tl_p3_3_test',
          track_id: 'tr_video_1',
          source_media_id: 'media_sample_1',
          clip_type: 'video',
          name: 'Scene 1 Opening',
          timeline_start: 0.0,
          timeline_end: 4.0,
          source_in: 0.0,
          source_out: 4.0,
          speed: 1.0,
          volume: 1.0,
          opacity: 1.0,
          transform_props: { x: 0, y: 0, scale: 1, rotation: 0 },
          content_props: { text: '', font_family: 'Inter', font_size: 16, color: '#ffffff', alignment: 'center' },
          audio_props: { fade_in: 0, fade_out: 0, is_muted: false },
          created_at: '2026-11-22T00:00:00Z',
          updated_at: '2026-11-22T00:00:00Z',
          video_props: {
            color_grading: { brightness: 0, contrast: 0, saturation: 0, gamma: 1.0, temperature: 0, tint: 0 },
            effects: { blur: 0, sharpen: 0, vignette: 0, is_grayscale: false, preset_id: 'default' },
            fade_in: 0.0,
            fade_out: 0.0,
          },
        },
        {
          id: 'clip_vid_2',
          timeline_id: 'tl_p3_3_test',
          track_id: 'tr_video_1',
          source_media_id: 'media_sample_2',
          clip_type: 'video',
          name: 'Scene 2 Action',
          timeline_start: 4.0,
          timeline_end: 8.0,
          source_in: 0.0,
          source_out: 4.0,
          speed: 1.0,
          volume: 1.0,
          opacity: 1.0,
          transform_props: { x: 0, y: 0, scale: 1, rotation: 0 },
          content_props: { text: '', font_family: 'Inter', font_size: 16, color: '#ffffff', alignment: 'center' },
          audio_props: { fade_in: 0, fade_out: 0, is_muted: false },
          created_at: '2026-11-22T00:00:00Z',
          updated_at: '2026-11-22T00:00:00Z',
          video_props: {
            color_grading: { brightness: 0, contrast: 0, saturation: 0, gamma: 1.0, temperature: 0, tint: 0 },
            effects: { blur: 0, sharpen: 0, vignette: 0, is_grayscale: false, preset_id: 'default' },
            fade_in: 0.0,
            fade_out: 0.0,
          },
        },
      ],
    },
  ],
  transitions: [
    {
      id: 'trans_existing_1',
      timeline_id: 'tl_p3_3_test',
      track_id: 'tr_video_1',
      from_clip_id: 'clip_vid_1',
      to_clip_id: 'clip_vid_2',
      transition_type: 'dissolve',
      duration_seconds: 1.0,
      duration: 1.0,
      alignment: 'center',
      created_at: '2026-11-22T00:00:00Z',
      updated_at: '2026-11-22T00:00:00Z',
    },
  ],
};

describe('P3.3 Transitions, Video Effects & Color Grading', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchTimeline).mockResolvedValue(mockTimelineWithAdjacentClips);
    vi.mocked(apiClient.fetchTimelineHistory).mockResolvedValue({ can_undo: true, can_redo: false } as any);
    vi.mocked(apiClient.fetchAIConversation).mockResolvedValue({ id: 'conv_1', messages: [], status: 'idle' } as any);
    vi.mocked(apiClient.fetchAIPlans).mockResolvedValue([]);
    vi.mocked(apiClient.fetchProjectMedia).mockResolvedValue({ items: [], total: 0 } as any);
    vi.mocked(apiClient.fetchAudioWaveform).mockResolvedValue({ peaks: [] } as any);
    vi.mocked(apiClient.fetchCaptionPresets).mockResolvedValue([]);
    vi.mocked(apiClient.fetchVideoEffectPresets).mockResolvedValue(mockEffectPresets);
    vi.mocked(apiClient.fetchSupportedTransitions).mockResolvedValue(mockSupportedTransitions);
  });

  it('renders transition badge between adjacent video clips and opens transition modal', async () => {
    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByTestId('transition-badge-trans_existing_1')).toBeInTheDocument();
    });

    const badge = screen.getByTestId('transition-badge-trans_existing_1');
    expect(badge).toHaveTextContent(/dissolve/i);

    // Click transition badge -> opens modal in edit mode
    fireEvent.click(badge);

    expect(screen.getByTestId('transition-editor-modal')).toBeInTheDocument();
    expect(screen.getByText('Edit Transition')).toBeInTheDocument();
    expect(screen.getByTestId('delete-transition-btn')).toBeInTheDocument();
    expect(screen.getByTestId('save-transition-btn')).toBeInTheDocument();
  });

  it('allows editing and updating transition properties', async () => {
    vi.mocked(apiClient.updateTimelineTransition).mockResolvedValue({
      id: 'trans_existing_1',
      timeline_id: 'tl_p3_3_test',
      track_id: 'tr_video_1',
      from_clip_id: 'clip_vid_1',
      to_clip_id: 'clip_vid_2',
      transition_type: 'wipeleft',
      duration_seconds: 1.5,
      duration: 1.5,
      alignment: 'start',
      created_at: '2026-11-22T00:00:00Z',
      updated_at: '2026-11-22T00:00:00Z',
    });

    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByTestId('transition-badge-trans_existing_1')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId('transition-badge-trans_existing_1'));

    // Change transition type to wipeleft
    const wipeLeftBtn = screen.getByTestId('transition-choice-wipeleft');
    fireEvent.click(wipeLeftBtn);

    // Save transition
    const saveBtn = screen.getByTestId('save-transition-btn');
    fireEvent.click(saveBtn);

    await waitFor(() => {
      expect(apiClient.updateTimelineTransition).toHaveBeenCalledWith(
        'proj_p3_3',
        'tl_p3_3_test',
        'trans_existing_1',
        expect.objectContaining({
          transition_type: 'wipeleft',
        })
      );
    });
  });

  it('renders video effects and color grading inspector when video clip is selected', async () => {
    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByText('Scene 1 Opening')).toBeInTheDocument();
    });

    // Select the video clip
    fireEvent.click(screen.getByText('Scene 1 Opening'));

    // Verify effects & color grading drawer is rendered
    await waitFor(() => {
      expect(screen.getByTestId('video-effects-inspector')).toBeInTheDocument();
    });

    expect(screen.getByText('Visual Effects & Color Grading')).toBeInTheDocument();
    expect(screen.getByTestId('slider-brightness')).toBeInTheDocument();
    expect(screen.getByTestId('slider-contrast')).toBeInTheDocument();
    expect(screen.getByTestId('slider-saturation')).toBeInTheDocument();
    expect(screen.getByTestId('slider-gamma')).toBeInTheDocument();
    expect(screen.getByTestId('slider-temperature')).toBeInTheDocument();
    expect(screen.getByTestId('slider-tint')).toBeInTheDocument();
    expect(screen.getByTestId('toggle-grayscale')).toBeInTheDocument();
    expect(screen.getByTestId('slider-blur')).toBeInTheDocument();
    expect(screen.getByTestId('slider-sharpen')).toBeInTheDocument();
    expect(screen.getByTestId('slider-vignette')).toBeInTheDocument();
    expect(screen.getByTestId('input-video-fade-in')).toBeInTheDocument();
    expect(screen.getByTestId('input-video-fade-out')).toBeInTheDocument();
    expect(screen.getByTestId('btn-reset-video-effects')).toBeInTheDocument();
  });

  it('applies effect presets and calls updateTimelineClipProps', async () => {
    vi.mocked(apiClient.updateTimelineClipProps).mockResolvedValue({
      ...mockTimelineWithAdjacentClips.tracks[0].clips[0],
      video_props: {
        color_grading: mockEffectPresets[0].color_grading,
        effects: mockEffectPresets[0].effects,
        fade_in: 0,
        fade_out: 0,
      },
    });

    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByText('Scene 1 Opening')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText('Scene 1 Opening'));

    await waitFor(() => {
      expect(screen.getByTestId('preset-pill-cinematic_warm')).toBeInTheDocument();
    });

    // Click Cinematic Warm preset pill
    fireEvent.click(screen.getByTestId('preset-pill-cinematic_warm'));

    await waitFor(() => {
      expect(apiClient.updateTimelineClipProps).toHaveBeenCalledWith(
        'proj_p3_3',
        'tl_p3_3_test',
        'clip_vid_1',
        expect.objectContaining({
          video_props: expect.objectContaining({
            color_grading: expect.objectContaining({
              brightness: 0.05,
              contrast: 1.15,
            }),
          }),
        })
      );
    });
  });
});
