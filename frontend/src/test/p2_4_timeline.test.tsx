import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { TimelineEditor } from '../features/timeline/TimelineEditor';
import * as apiClient from '../services/apiClient';
import { TimelineRecord, TimelineValidationResult } from '../types/timeline';
import { ProjectItem } from '../types/projects';
import { CandidateItem } from '../types/highlights';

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
  };
});

const mockProject: ProjectItem = {
  id: 'proj_p2_4',
  name: 'P2.4 Test Project',
  description: 'Timeline clip sequencing test',
  status: 'active',
  project_config: {},
  storage_subdir: 'proj_p2_4',
  last_opened_at: null,
  archived_at: null,
  created_at: '2026-11-20T00:00:00Z',
  updated_at: '2026-11-20T00:00:00Z',
};

const mockCandidates = [
  {
    id: 'cand_1',
    project_id: 'proj_p2_4',
    media_asset_id: 'med_video_1',
    analysis_run_id: 'run_1',
    start_time: 5.0,
    end_time: 20.0,
    duration: 15.0,
    quality_score: 0.94,
    review_status: 'recommended',
    rank_position: 1,
    title: 'Opening Hook Moment',
    suggested_title: 'Opening Hook Moment',
    created_at: '2026-11-20T00:00:00Z',
    updated_at: '2026-11-20T00:00:00Z',
  },
  {
    id: 'cand_2',
    project_id: 'proj_p2_4',
    media_asset_id: 'med_video_1',
    analysis_run_id: 'run_1',
    start_time: 45.0,
    end_time: 65.0,
    duration: 20.0,
    quality_score: 0.88,
    review_status: 'recommended',
    rank_position: 2,
    title: 'Climax Discussion',
    suggested_title: 'Climax Discussion',
    created_at: '2026-11-20T00:00:00Z',
    updated_at: '2026-11-20T00:00:00Z',
  },
] as unknown as CandidateItem[];

const mockInitialTimeline: TimelineRecord = {
  id: 'tl_p2_4',
  project_id: 'proj_p2_4',
  name: 'Main Sequence',
  duration: 35.0,
  fps: 30,
  canvas_width: 1080,
  canvas_height: 1920,
  time_base: '1/30',
  revision: 1,
  is_active: true,
  created_at: '2026-11-20T00:00:00Z',
  updated_at: '2026-11-20T00:00:00Z',
  tracks: [
    {
      id: 'tr_video_1',
      timeline_id: 'tl_p2_4',
      name: 'V1 - Main Video',
      track_type: 'video',
      track_subtype: 'main_video',
      track_order: 0,
      is_visible: true,
      is_muted: false,
      is_locked: false,
      height: 64,
      created_at: '2026-11-20T00:00:00Z',
      updated_at: '2026-11-20T00:00:00Z',
      clips: [
        {
          id: 'clip_hook',
          timeline_id: 'tl_p2_4',
          track_id: 'tr_video_1',
          source_media_id: 'med_video_1',
          candidate_id: 'cand_1',
          clip_type: 'video',
          name: 'Opening Hook Moment',
          timeline_start: 0.0,
          timeline_end: 15.0,
          source_in: 5.0,
          source_out: 20.0,
          speed: 1.0,
          volume: 1.0,
          opacity: 1.0,
          transform_props: { x: 0, y: 0, scale: 1, rotation: 0 },
          content_props: { text: '', font_family: 'Arial', font_size: 48, color: '#FFFFFF', alignment: 'center' },
          audio_props: { fade_in: 0, fade_out: 0, is_muted: false },
          created_at: '2026-11-20T00:00:00Z',
          updated_at: '2026-11-20T00:00:00Z',
        },
        {
          id: 'clip_climax',
          timeline_id: 'tl_p2_4',
          track_id: 'tr_video_1',
          source_media_id: 'med_video_1',
          candidate_id: 'cand_2',
          clip_type: 'video',
          name: 'Climax Discussion',
          timeline_start: 15.0,
          timeline_end: 35.0,
          source_in: 45.0,
          source_out: 65.0,
          speed: 1.0,
          volume: 1.0,
          opacity: 1.0,
          transform_props: { x: 0, y: 0, scale: 1, rotation: 0 },
          content_props: { text: '', font_family: 'Arial', font_size: 48, color: '#FFFFFF', alignment: 'center' },
          audio_props: { fade_in: 0, fade_out: 0, is_muted: false },
          created_at: '2026-11-20T00:00:00Z',
          updated_at: '2026-11-20T00:00:00Z',
        },
      ],
    },
  ],
};

describe('P2.4: Interactive Timeline & Clip Sequencing UI', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.HTMLMediaElement.prototype.play = vi.fn().mockResolvedValue(undefined);
    window.HTMLMediaElement.prototype.pause = vi.fn();
    vi.mocked(apiClient.fetchTimeline).mockResolvedValue(mockInitialTimeline);
    vi.mocked(apiClient.fetchTimelineHistory).mockResolvedValue({
      timeline_id: 'tl_p2_4',
      current_revision: 1,
      can_undo: true,
      can_redo: false,
      history: [],
    });
    vi.mocked(apiClient.fetchProjectMedia).mockResolvedValue({
      items: [
        {
          id: 'med_video_1',
          project_id: 'proj_p2_4',
          original_filename: 'camera_a.mp4',
          storage_path: 'camera_a.mp4',
          is_external: false,
          media_type: 'video',
          file_size_bytes: 1048576,
          duration_seconds: 120.0,
          availability_status: 'present',
          metadata_status: 'complete',
          created_at: '2026-11-20T00:00:00Z',
          updated_at: '2026-11-20T00:00:00Z',
        } as any,
      ],
      total: 1,
    } as any);
    vi.mocked(apiClient.fetchProjectHighlights).mockResolvedValue({
      project_id: 'proj_p2_4',
      total_candidates: 2,
      recommended_count: 2,
      needs_review_count: 0,
      approved_count: 0,
      rejected_count: 0,
      candidates: mockCandidates,
    });
  });

  it('renders timeline with clips, live video preview element, and transport controls', async () => {
    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getAllByText('Opening Hook Moment')[0]).toBeInTheDocument();
      expect(screen.getByText('Climax Discussion')).toBeInTheDocument();
    });

    // Check live video element is rendered with stream endpoint
    const video = screen.getByTestId('timeline-preview-video') as HTMLVideoElement;
    expect(video).toBeInTheDocument();
    expect(video.src).toContain('/api/v1/media/med_video_1/stream');

    // Check transport play toggle exists
    const playToggle = screen.getByTestId('timeline-play-toggle');
    expect(playToggle).toBeInTheDocument();
    fireEvent.click(playToggle);
  });

  it('opens highlight candidates picker and allows adding candidate to timeline', async () => {
    vi.mocked(apiClient.addCandidateToTimeline).mockResolvedValue({
      id: 'clip_new',
      timeline_id: 'tl_p2_4',
      track_id: 'tr_video_1',
      candidate_id: 'cand_1',
      clip_type: 'video',
      name: 'Opening Hook Moment',
      timeline_start: 35.0,
      timeline_end: 50.0,
      source_in: 5.0,
      source_out: 20.0,
      speed: 1.0,
      volume: 1.0,
      opacity: 1.0,
      transform_props: { x: 0, y: 0, scale: 1, rotation: 0 },
      content_props: { text: '', font_family: 'Arial', font_size: 48, color: '#FFFFFF', alignment: 'center' },
      audio_props: { fade_in: 0, fade_out: 0, is_muted: false },
      created_at: '2026-11-20T00:00:00Z',
      updated_at: '2026-11-20T00:00:00Z',
    });

    render(<TimelineEditor currentProject={mockProject} />);
    await waitFor(() => expect(screen.getAllByText('Opening Hook Moment')[0]).toBeInTheDocument());

    // Click "Add Highlights" button in toolbar
    const addHighlightsBtn = screen.getByRole('button', { name: /Add Highlights/i });
    fireEvent.click(addHighlightsBtn);

    // Modal opens showing candidates
    await waitFor(() => {
      expect(screen.getByText('Add Discovered Highlights to Timeline')).toBeInTheDocument();
      expect(screen.getByText('94% score')).toBeInTheDocument();
    });

    // Click "+ Add Single" on first candidate
    const addSingleButtons = screen.getAllByRole('button', { name: /\+ Add Single/i });
    fireEvent.click(addSingleButtons[0]);

    await waitFor(() => {
      expect(apiClient.addCandidateToTimeline).toHaveBeenCalledWith(
        'proj_p2_4',
        'tl_p2_4',
        { candidate_id: 'cand_1' }
      );
    });
  });

  it('supports reordering clips earlier or later with ripple recalculation', async () => {
    vi.mocked(apiClient.reorderTimelineClips).mockResolvedValue([
      {
        ...mockInitialTimeline.tracks[0].clips[1],
        timeline_start: 0.0,
        timeline_end: 20.0,
      },
      {
        ...mockInitialTimeline.tracks[0].clips[0],
        timeline_start: 20.0,
        timeline_end: 35.0,
      },
    ]);

    render(<TimelineEditor currentProject={mockProject} />);
    await waitFor(() => expect(screen.getByText('Climax Discussion')).toBeInTheDocument());

    // Click on the second clip to select it
    fireEvent.click(screen.getByText('Climax Discussion'));

    // Move Left button appears in inspector
    await waitFor(() => {
      expect(screen.getByText('Clip Sequencing')).toBeInTheDocument();
    });

    const moveLeftBtn = screen.getByRole('button', { name: /Move Left/i });
    fireEvent.click(moveLeftBtn);

    await waitFor(() => {
      expect(apiClient.reorderTimelineClips).toHaveBeenCalledWith(
        'proj_p2_4',
        'tl_p2_4',
        {
          track_id: 'tr_video_1',
          clip_ids: ['clip_climax', 'clip_hook'],
          ripple: true,
        }
      );
    });
  });

  it('runs sequence validation and displays validation modal with health feedback', async () => {
    const mockValResult: TimelineValidationResult = {
      timeline_id: 'tl_p2_4',
      is_valid: true,
      errors: [],
      warnings: [],
      clip_count: 2,
      total_duration: 35.0,
      clips: [
        {
          clip_id: 'clip_hook',
          name: 'Opening Hook Moment',
          track_id: 'tr_video_1',
          candidate_id: 'cand_1',
          timeline_start: 0.0,
          timeline_end: 15.0,
          duration: 15.0,
          source_in: 5.0,
          source_out: 20.0,
          is_valid: true,
        },
        {
          clip_id: 'clip_climax',
          name: 'Climax Discussion',
          track_id: 'tr_video_1',
          candidate_id: 'cand_2',
          timeline_start: 15.0,
          timeline_end: 35.0,
          duration: 20.0,
          source_in: 45.0,
          source_out: 65.0,
          is_valid: true,
        },
      ],
    };

    vi.mocked(apiClient.validateTimelineSequence).mockResolvedValue(mockValResult);

    render(<TimelineEditor currentProject={mockProject} />);
    await waitFor(() => expect(screen.getAllByText('Opening Hook Moment')[0]).toBeInTheDocument());

    const validateBtn = screen.getByRole('button', { name: /Validate Sequence/i });
    fireEvent.click(validateBtn);

    await waitFor(() => {
      expect(apiClient.validateTimelineSequence).toHaveBeenCalledWith('proj_p2_4', 'tl_p2_4');
      expect(screen.getByText('Sequence Validation & Export Readiness')).toBeInTheDocument();
      expect(screen.getByText('Sequence is Valid & Authoritative for Export')).toBeInTheDocument();
      expect(screen.getByText('Proceed to Render Sequence')).toBeInTheDocument();
    });
  });
});
