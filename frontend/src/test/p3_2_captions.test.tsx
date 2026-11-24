import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { TimelineEditor } from '../features/timeline/TimelineEditor';
import * as apiClient from '../services/apiClient';
import { ProjectItem } from '../types/projects';
import { CaptionPreset } from '../types/timeline';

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
    fetchCaptionPresets: vi.fn(),
    generateTimelineCaptions: vi.fn(),
    mergeTimelineCaptions: vi.fn(),
    getExportCaptionSidecarUrl: vi.fn(),
  };
});

const mockProject: ProjectItem = {
  id: 'proj_p3_2',
  name: 'P3.2 Captions Project',
  description: 'Timeline animated karaoke captions test',
  status: 'active',
  project_config: {},
  storage_subdir: 'proj_p3_2',
  last_opened_at: null,
  archived_at: null,
  created_at: '2026-11-21T00:00:00Z',
  updated_at: '2026-11-21T00:00:00Z',
};

const mockPresets: CaptionPreset[] = [
  {
    id: 'preset_tiktok_gold',
    name: 'TikTok Gold',
    font_family: 'Arial Black',
    font_size: 28,
    font_weight: 'bold',
    color: '#FFFFFF',
    highlight_color: '#FFD700',
    outline_color: '#000000',
    outline_width: 2.5,
    shadow_color: 'rgba(0,0,0,0.8)',
    shadow_depth: 2,
    alignment: 'center',
    margin_v: 60,
    animation_preset: 'karaoke_highlight',
    is_system_preset: true,
  },
  {
    id: 'preset_bouncy_pop',
    name: 'Bouncy Pop',
    font_family: 'Impact',
    font_size: 32,
    font_weight: 'bold',
    color: '#F8FAFC',
    highlight_color: '#F59E0B',
    outline_color: '#18181B',
    outline_width: 3.0,
    shadow_color: 'rgba(0,0,0,0.9)',
    shadow_depth: 2,
    alignment: 'center',
    margin_v: 65,
    animation_preset: 'bounce',
    is_system_preset: true,
  },
];

const mockTimelineWithCaptions: any = {
  id: 'tl_p3_2',
  project_id: 'proj_p3_2',
  name: 'Karaoke Captions Timeline',
  duration: 30.0,
  fps: 30,
  canvas_width: 1080,
  canvas_height: 1920,
  aspect_ratio: '9:16',
  tracks: [
    {
      id: 'track_vid_1',
      timeline_id: 'tl_p3_2',
      name: 'Main Video',
      track_type: 'video',
      track_subtype: 'main_video',
      track_index: 0,
      is_muted: false,
      is_solo: false,
      is_locked: false,
      is_visible: true,
      volume: 1.0,
      pan: 0.0,
      clips: [
        {
          id: 'clip_vid_1',
          track_id: 'track_vid_1',
          name: 'Scene 1',
          clip_type: 'video',
          source_media_id: 'med_123',
          source_in: 0.0,
          source_out: 10.0,
          timeline_start: 0.0,
          timeline_end: 10.0,
          volume: 1.0,
          speed: 1.0,
          pan: 0.0,
          ducking_target: false,
          ducking_level: 0.3,
          is_muted: false,
          linked_clip_id: null,
          content_props: { text: '' },
          transform_props: { x: 0, y: 0, scale: 1, rotation: 0 },
        },
      ],
    },
    {
      id: 'track_cap_1',
      timeline_id: 'tl_p3_2',
      name: 'Dynamic Captions',
      track_type: 'overlay',
      track_subtype: 'caption',
      track_index: 1,
      is_muted: false,
      is_solo: false,
      is_locked: false,
      is_visible: true,
      volume: 1.0,
      pan: 0.0,
      clips: [
        {
          id: 'clip_cap_1',
          track_id: 'track_cap_1',
          name: 'Captions 0.0s - 3.2s',
          clip_type: 'caption',
          source_media_id: null,
          source_in: 0.0,
          source_out: 3.2,
          timeline_start: 0.0,
          timeline_end: 3.2,
          volume: 1.0,
          speed: 1.0,
          pan: 0.0,
          ducking_target: false,
          ducking_level: 0.3,
          is_muted: false,
          linked_clip_id: null,
          content_props: {
            text: 'Welcome to this vision quest',
            font_family: 'Arial Black',
            font_size: 28,
            color: '#FFFFFF',
            highlight_color: '#FFD700',
            outline_color: '#000000',
            outline_width: 2.5,
            animation_preset: 'karaoke_highlight',
            margin_v: 60,
            words: [
              { word: 'Welcome', start: 0.0, end: 0.8 },
              { word: 'to', start: 0.8, end: 1.2 },
              { word: 'this', start: 1.2, end: 1.8 },
              { word: 'vision', start: 1.8, end: 2.5 },
              { word: 'quest', start: 2.5, end: 3.2 },
            ],
          },
          transform_props: { x: 0, y: 0, scale: 1, rotation: 0 },
        },
      ],
    },
  ],
};

describe('P3.2: Dynamic Karaoke & Animated Captions / Subtitle Styler', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchTimeline).mockResolvedValue(mockTimelineWithCaptions);
    vi.mocked(apiClient.fetchTimelineHistory).mockResolvedValue({
      can_undo: false,
      can_redo: false,
      history_length: 0,
      current_index: -1,
      stack: [],
    } as any);
    vi.mocked(apiClient.fetchAIConversation).mockResolvedValue({
      conversation_id: 'conv_1',
      messages: [],
      pending_plan: null,
    } as any);
    vi.mocked(apiClient.fetchAIPlans).mockResolvedValue([] as any);
    vi.mocked(apiClient.fetchProjectMedia).mockResolvedValue({
      items: [
        {
          id: 'med_123',
          project_id: 'proj_p3_2',
          original_filename: 'Visionquest.mkv',
          storage_path: 'media/Visionquest.mkv',
          is_external: false,
          media_type: 'video',
          file_size_bytes: 1000000,
          mime_type: 'video/x-matroska',
          duration_seconds: 120.0,
          width: 1920,
        } as any,
      ],
      total: 1,
    });
    vi.mocked(apiClient.fetchCaptionPresets).mockResolvedValue(mockPresets);
    vi.mocked(apiClient.fetchAudioWaveform).mockResolvedValue({
      media_asset_id: 'med_123',
      sample_rate: 100,
      peaks: [0.1, 0.5, 0.8, 0.4],
      duration_seconds: 10.0,
    } as any);
    vi.mocked(apiClient.getExportCaptionSidecarUrl).mockImplementation(
      (projId, tlId, format) => `/api/v1/projects/${projId}/timeline/${tlId}/captions/export?format=${format}`
    );
  });

  it('renders Auto Captions button and sidecar export pills in the toolbar', async () => {
    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByTestId('timeline-generate-captions-btn')).toBeInTheDocument();
      expect(screen.getByTestId('export-sidecar-srt-btn')).toBeInTheDocument();
      expect(screen.getByTestId('export-sidecar-vtt-btn')).toBeInTheDocument();
    });
  });

  it('renders caption track header with CC badge and violet caption clip with word badge', async () => {
    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByTestId('caption-track-badge')).toBeInTheDocument();
      expect(screen.getByTestId('caption-clip-element')).toBeInTheDocument();
      expect(screen.getByTestId('caption-word-count-badge')).toHaveTextContent('5w');
    });
  });

  it('opens Auto Captions modal and allows triggering caption generation', async () => {
    vi.mocked(apiClient.generateTimelineCaptions).mockResolvedValue({
      track: mockTimelineWithCaptions.tracks[1],
      clips_count: 5,
      clips: mockTimelineWithCaptions.tracks[1].clips,
    });

    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByTestId('timeline-generate-captions-btn')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId('timeline-generate-captions-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('captions-generator-modal')).toBeInTheDocument();
      expect(screen.getByTestId('caption-source-media-select')).toBeInTheDocument();
      expect(screen.getByTestId('preset-choice-preset_tiktok_gold')).toBeInTheDocument();
      expect(screen.getByTestId('preset-choice-preset_bouncy_pop')).toBeInTheDocument();
      expect(screen.getByTestId('caption-max-words-slider')).toBeInTheDocument();
    });

    // Select preset and click generate
    fireEvent.click(screen.getByTestId('preset-choice-preset_bouncy_pop'));
    fireEvent.click(screen.getByTestId('confirm-generate-captions-btn'));

    await waitFor(() => {
      expect(apiClient.generateTimelineCaptions).toHaveBeenCalledWith(
        'proj_p3_2',
        'tl_p3_2',
        expect.objectContaining({
          preset_id: 'preset_bouncy_pop',
          max_words_per_line: 4,
        })
      );
    });
  });

  it('opens Subtitle & Caption Styler Inspector when caption clip is selected', async () => {
    vi.mocked(apiClient.updateTimelineClipProps).mockResolvedValue({
      ...mockTimelineWithCaptions.tracks[1].clips[0],
      content_props: {
        ...mockTimelineWithCaptions.tracks[1].clips[0].content_props,
        animation_preset: 'bounce',
      },
    });

    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByTestId('caption-clip-element')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId('caption-clip-element'));

    await waitFor(() => {
      expect(screen.getByTestId('subtitle-styler-inspector')).toBeInTheDocument();
      expect(screen.getByTestId('caption-animation-preset-select')).toBeInTheDocument();
      expect(screen.getByTestId('caption-base-color-picker')).toBeInTheDocument();
      expect(screen.getByTestId('caption-highlight-color-picker')).toBeInTheDocument();
      expect(screen.getByTestId('caption-outline-color-picker')).toBeInTheDocument();
      expect(screen.getByTestId('caption-text-content-input')).toBeInTheDocument();
      expect(screen.getByTestId('merge-caption-btn')).toBeInTheDocument();
    });

    // Verify word timing list is rendered within Inspector
    const inspector = screen.getByTestId('subtitle-styler-inspector');
    expect(within(inspector).getByText('Welcome')).toBeInTheDocument();
    expect(within(inspector).getByText('quest')).toBeInTheDocument();
  });

  it('allows merging caption clips via mergeTimelineCaptions', async () => {
    vi.mocked(apiClient.mergeTimelineCaptions).mockResolvedValue({
      ...mockTimelineWithCaptions.tracks[1].clips[0],
      name: 'Merged Caption',
      timeline_end: 6.4,
    });

    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByTestId('caption-clip-element')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId('caption-clip-element'));

    await waitFor(() => {
      expect(screen.getByTestId('merge-caption-btn')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId('merge-caption-btn'));

    await waitFor(() => {
      expect(apiClient.mergeTimelineCaptions).toHaveBeenCalledWith(
        'proj_p3_2',
        'tl_p3_2',
        ['clip_cap_1']
      );
    });
  });

  it('renders canvas overlay with karaoke word spans and active word highlighting', async () => {
    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByTestId('canvas-caption-overlay')).toBeInTheDocument();
    });

    const wordSpans = screen.getAllByTestId('karaoke-word-span');
    expect(wordSpans.length).toBe(5);
    // At playhead 0.0s, the first word "Welcome" is active (start 0.0, end 0.8)
    expect(wordSpans[0]).toHaveAttribute('data-active', 'true');
    expect(wordSpans[0]).toHaveTextContent('Welcome');
  });

  it('triggers sidecar export url download when .SRT or .VTT button is clicked', async () => {
    const openSpy = vi.spyOn(window, 'open').mockImplementation(() => null);

    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByTestId('export-sidecar-srt-btn')).toBeInTheDocument();
      expect(screen.getByTestId('export-sidecar-vtt-btn')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId('export-sidecar-srt-btn'));
    expect(apiClient.getExportCaptionSidecarUrl).toHaveBeenCalledWith('proj_p3_2', 'tl_p3_2', 'srt');
    expect(openSpy).toHaveBeenCalledWith(
      '/api/v1/projects/proj_p3_2/timeline/tl_p3_2/captions/export?format=srt',
      '_blank'
    );

    fireEvent.click(screen.getByTestId('export-sidecar-vtt-btn'));
    expect(apiClient.getExportCaptionSidecarUrl).toHaveBeenCalledWith('proj_p3_2', 'tl_p3_2', 'vtt');
    expect(openSpy).toHaveBeenCalledWith(
      '/api/v1/projects/proj_p3_2/timeline/tl_p3_2/captions/export?format=vtt',
      '_blank'
    );

    openSpy.mockRestore();
  });
});
