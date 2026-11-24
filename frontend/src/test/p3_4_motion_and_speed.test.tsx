import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { TimelineEditor } from '../features/timeline/TimelineEditor';
import * as apiClient from '../services/apiClient';
import { ProjectItem } from '../types/projects';
import {
  TimelineRecord,
  MotionGraphicsPreset,
} from '../types/timeline';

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
    addTimelineKeyframe: vi.fn(),
    updateTimelineKeyframe: vi.fn(),
    deleteTimelineKeyframe: vi.fn(),
    setTimelineSpeedCurve: vi.fn(),
    clearTimelineSpeedCurve: vi.fn(),
    applyTimelineMotionPreset: vi.fn(),
    fetchMotionGraphicsPresets: vi.fn(),
  };
});

const mockProject: ProjectItem = {
  id: 'proj_p3_4',
  name: 'P3.4 Motion & Speed Ramping Project',
  description: 'Timeline motion graphics & transform testing',
  status: 'active',
  project_config: {},
  storage_subdir: 'proj_p3_4',
  last_opened_at: null,
  archived_at: null,
  created_at: '2026-11-22T00:00:00Z',
  updated_at: '2026-11-22T00:00:00Z',
};

const mockMotionPresets: MotionGraphicsPreset[] = [
  {
    id: 'mg_preset_lower_third_minimal',
    name: 'Minimal Clean Lower Third',
    category: 'lower_third',
    description: 'Clean modern lower third with accent bar and slide animation',
    template_data_json: JSON.stringify({
      title: 'Dr. Jane Doe',
      subtitle: 'Principal AI Researcher',
      primary_color: '#FFFFFF',
      accent_color: '#3B82F6',
      bg_color: '#111827',
      animation: 'slide',
    }),
  },
  {
    id: 'mg_preset_lower_third_gradient',
    name: 'Cyber Neon Lower Third',
    category: 'lower_third',
    description: 'Cyberpunk inspired lower third with cyan & magenta glow',
    template_data_json: JSON.stringify({
      title: 'CYBER SPECIALIST',
      subtitle: 'Tokyo Node 04',
      primary_color: '#00F0FF',
      accent_color: '#FF003C',
      bg_color: '#050510',
      animation: 'fade',
    }),
  },
];

const mockTimelineWithMotion: TimelineRecord = {
  id: 'tl_p3_4_test',
  project_id: 'proj_p3_4',
  name: 'Motion Test Sequence',
  fps: 30,
  duration: 10.0,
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
      timeline_id: 'tl_p3_4_test',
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
          timeline_id: 'tl_p3_4_test',
          track_id: 'tr_video_1',
          source_media_id: 'media_sample_1',
          clip_type: 'video',
          name: 'Hero Action Shot',
          timeline_start: 0.0,
          timeline_end: 6.0,
          source_in: 0.0,
          source_out: 6.0,
          speed: 1.0,
          volume: 1.0,
          opacity: 1.0,
          transform_props: { x: 0, y: 0, scale: 1, rotation: 0 },
          content_props: { text: '', font_family: 'Inter', font_size: 16, color: '#ffffff', alignment: 'center' },
          audio_props: { fade_in: 0, fade_out: 0, is_muted: false },
          motion_props: {
            keyframes: [
              { id: 'kf_1', time_offset: 0.0, x: 0, y: 0, scale: 1.0, rotation: 0, easing: 'linear' },
              { id: 'kf_2', time_offset: 3.0, x: 50, y: -20, scale: 1.25, rotation: 5, easing: 'ease_in_out' },
            ],
            speed_segments: [
              { source_start: 0.0, source_end: 2.0, speed: 1.0, interpolation: 'constant' },
              { source_start: 2.0, source_end: 4.0, speed: 0.5, interpolation: 'smooth' },
              { source_start: 4.0, source_end: 6.0, speed: 1.5, interpolation: 'smooth' },
            ],
          },
          created_at: '2026-11-22T00:00:00Z',
          updated_at: '2026-11-22T00:00:00Z',
        },
      ],
    },
    {
      id: 'tr_overlay_1',
      timeline_id: 'tl_p3_4_test',
      name: 'OV1 - Lower Thirds',
      track_type: 'overlay',
      track_subtype: 'overlay' as any,
      track_order: 1,
      height: 48,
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
          id: 'clip_ov_1',
          timeline_id: 'tl_p3_4_test',
          track_id: 'tr_overlay_1',
          source_media_id: null,
          clip_type: 'overlay',
          name: 'Cyber Lower Third',
          timeline_start: 0.0,
          timeline_end: 4.0,
          source_in: 0.0,
          source_out: 4.0,
          speed: 1.0,
          volume: 1.0,
          opacity: 1.0,
          transform_props: { x: 0, y: 0, scale: 1, rotation: 0 },
          content_props: { text: 'CYBER SPECIALIST', font_family: 'Inter', font_size: 16, color: '#00F0FF', alignment: 'center' },
          motion_props: {
            motion_graphics_preset_id: 'mg_preset_lower_third_gradient',
            title_text: 'CYBER SPECIALIST',
            subtitle_text: 'Tokyo Node 04',
            primary_color: '#00F0FF',
            accent_color: '#FF003C',
            bg_color: '#050510',
          },
          created_at: '2026-11-22T00:00:00Z',
          updated_at: '2026-11-22T00:00:00Z',
        },
      ],
    },
  ],
};

describe('P3.4 Speed Ramping, Transform Keyframing & Motion Graphics UI', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchTimeline).mockResolvedValue(mockTimelineWithMotion);
    vi.mocked(apiClient.fetchTimelineHistory).mockResolvedValue({ can_undo: true, can_redo: false } as any);
    vi.mocked(apiClient.fetchAIConversation).mockResolvedValue({ id: 'conv_1', messages: [], status: 'idle' } as any);
    vi.mocked(apiClient.fetchAIPlans).mockResolvedValue([]);
    vi.mocked(apiClient.fetchProjectMedia).mockResolvedValue({ items: [], total: 0 } as any);
    vi.mocked(apiClient.fetchAudioWaveform).mockResolvedValue({ peaks: [] } as any);
    vi.mocked(apiClient.fetchCaptionPresets).mockResolvedValue([]);
    vi.mocked(apiClient.fetchVideoEffectPresets).mockResolvedValue([]);
    vi.mocked(apiClient.fetchSupportedTransitions).mockResolvedValue([]);
    vi.mocked(apiClient.fetchMotionGraphicsPresets).mockResolvedValue(mockMotionPresets);
  });

  it('renders keyframe diamonds and speed curve badge on timeline clip lanes', async () => {
    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByText('Hero Action Shot')).toBeInTheDocument();
    });

    // Check keyframe diamond markers on the clip
    const markers = screen.getAllByTestId('keyframe-marker');
    expect(markers.length).toBe(2);

    // Check speed curve badge
    const speedBadge = screen.getByTestId('clip-speed-curve-badge');
    expect(speedBadge).toBeInTheDocument();
    expect(speedBadge).toHaveTextContent(/⚡3s/);

    // Check lower-third overlay on canvas preview
    const lowerThird = screen.getByTestId('canvas-lower-third-overlay');
    expect(lowerThird).toBeInTheDocument();
    expect(lowerThird).toHaveTextContent('CYBER SPECIALIST');
    expect(lowerThird).toHaveTextContent('Tokyo Node 04');
  });

  it('renders Transform & Motion drawer when video clip is selected', async () => {
    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByText('Hero Action Shot')).toBeInTheDocument();
    });

    // Click clip to inspect
    fireEvent.click(screen.getByText('Hero Action Shot'));

    await waitFor(() => {
      expect(screen.getByTestId('transform-motion-drawer')).toBeInTheDocument();
    });

    expect(screen.getByText('Transform & Motion')).toBeInTheDocument();
    expect(screen.getByText('Spatial Keyframes')).toBeInTheDocument();
    expect(screen.getByText('Speed Ramping & Curve')).toBeInTheDocument();
    expect(screen.getByText('Motion Graphics & Lower Thirds')).toBeInTheDocument();
    expect(screen.getByTestId('add-keyframe-btn')).toBeInTheDocument();
  });

  it('allows adding and editing transform keyframes with sliders and easing', async () => {
    const updatedClipWithNewKf = {
      ...mockTimelineWithMotion.tracks[0].clips[0],
      motion_props: {
        ...mockTimelineWithMotion.tracks[0].clips[0].motion_props,
        keyframes: [
          ...(mockTimelineWithMotion.tracks[0].clips[0].motion_props?.keyframes || []),
          { id: 'kf_3', time_offset: 1.5, x: 20, y: 10, scale: 1.1, rotation: 0, easing: 'linear' as const },
        ],
      },
    };

    vi.mocked(apiClient.addTimelineKeyframe).mockResolvedValue(updatedClipWithNewKf);
    vi.mocked(apiClient.updateTimelineKeyframe).mockResolvedValue(updatedClipWithNewKf);

    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByText('Hero Action Shot')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText('Hero Action Shot'));

    await waitFor(() => {
      expect(screen.getByTestId('add-keyframe-btn')).toBeInTheDocument();
    });

    // Add keyframe
    fireEvent.click(screen.getByTestId('add-keyframe-btn'));

    await waitFor(() => {
      expect(apiClient.addTimelineKeyframe).toHaveBeenCalled();
    });

    // Adjust X position slider
    const posX = screen.getByTestId('keyframe-pos-x');
    fireEvent.change(posX, { target: { value: '35' } });

    await waitFor(() => {
      expect(apiClient.updateTimelineKeyframe).toHaveBeenCalledWith(
        'proj_p3_4',
        'tl_p3_4_test',
        'clip_vid_1',
        expect.any(String),
        expect.objectContaining({ x: 35 })
      );
    });

    // Adjust scale slider
    const scaleSlider = screen.getByTestId('keyframe-scale');
    fireEvent.change(scaleSlider, { target: { value: '1.4' } });

    await waitFor(() => {
      expect(apiClient.updateTimelineKeyframe).toHaveBeenCalledWith(
        'proj_p3_4',
        'tl_p3_4_test',
        'clip_vid_1',
        expect.any(String),
        expect.objectContaining({ scale: 1.4 })
      );
    });

    // Change easing
    const easingSelect = screen.getByTestId('keyframe-easing');
    fireEvent.change(easingSelect, { target: { value: 'ease_in_out' } });

    await waitFor(() => {
      expect(apiClient.updateTimelineKeyframe).toHaveBeenCalledWith(
        'proj_p3_4',
        'tl_p3_4_test',
        'clip_vid_1',
        expect.any(String),
        expect.objectContaining({ easing: 'ease_in_out' })
      );
    });
  });

  it('allows applying speed curve preset and resetting speed curve', async () => {
    vi.mocked(apiClient.setTimelineSpeedCurve).mockResolvedValue({} as any);
    vi.mocked(apiClient.clearTimelineSpeedCurve).mockResolvedValue({} as any);

    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByText('Hero Action Shot')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText('Hero Action Shot'));

    await waitFor(() => {
      expect(screen.getByTestId('speed-ramp-preset')).toBeInTheDocument();
    });

    // Select Bullet Time and apply
    fireEvent.change(screen.getByTestId('speed-ramp-preset'), { target: { value: 'bullet_time' } });
    fireEvent.click(screen.getByTestId('apply-speed-curve-btn'));

    await waitFor(() => {
      expect(apiClient.setTimelineSpeedCurve).toHaveBeenCalledWith(
        'proj_p3_4',
        'tl_p3_4_test',
        'clip_vid_1',
        expect.objectContaining({ preset_name: 'bullet_time', sync_linked_audio: true })
      );
    });

    // Reset speed curve
    fireEvent.click(screen.getByTestId('reset-speed-curve-btn'));

    await waitFor(() => {
      expect(apiClient.clearTimelineSpeedCurve).toHaveBeenCalledWith(
        'proj_p3_4',
        'tl_p3_4_test',
        'clip_vid_1'
      );
    });
  });

  it('allows applying motion graphics lower-third template preset', async () => {
    vi.mocked(apiClient.applyTimelineMotionPreset).mockResolvedValue({
      ...mockTimelineWithMotion.tracks[0].clips[0],
      motion_props: {
        motion_graphics_preset_id: 'mg_preset_lower_third_minimal',
        title_text: 'Chief Architect',
        subtitle_text: 'Mission Control',
      },
    });

    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByText('Hero Action Shot')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText('Hero Action Shot'));

    await waitFor(() => {
      expect(screen.getByTestId('motion-preset-select')).toBeInTheDocument();
    });

    // Fill title and subtitle
    fireEvent.change(screen.getByTestId('motion-title-input'), { target: { value: 'Chief Architect' } });
    fireEvent.change(screen.getByTestId('motion-subtitle-input'), { target: { value: 'Mission Control' } });

    // Apply motion preset
    fireEvent.click(screen.getByTestId('apply-motion-preset-btn'));

    await waitFor(() => {
      expect(apiClient.applyTimelineMotionPreset).toHaveBeenCalledWith(
        'proj_p3_4',
        'tl_p3_4_test',
        'clip_vid_1',
        expect.objectContaining({
          preset_id: expect.any(String),
          title_text: 'Chief Architect',
          subtitle_text: 'Mission Control',
        })
      );
    });
  });
});
