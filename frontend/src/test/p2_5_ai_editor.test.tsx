import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { TimelineEditor } from '../features/timeline/TimelineEditor';
import * as apiClient from '../services/apiClient';
import { AIConversation, AIEditingPlan, TimelineRecord } from '../types/timeline';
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
    sendAIMessage: vi.fn(),
    approveAIPlan: vi.fn(),
    rejectAIPlan: vi.fn(),
    restoreAIPlan: vi.fn(),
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
  id: 'proj_p2_5',
  name: 'P2.5 AI Video Editor Project',
  description: 'AI editor conversation test',
  status: 'active',
  project_config: {},
  storage_subdir: 'proj_p2_5',
  last_opened_at: null,
  archived_at: null,
  created_at: '2026-11-20T00:00:00Z',
  updated_at: '2026-11-20T00:00:00Z',
};

const mockProposedPlan: AIEditingPlan = {
  id: 'plan_p2_5_01',
  conversation_id: 'conv_p2_5',
  project_id: 'proj_p2_5',
  timeline_id: 'tl_p2_5',
  target_revision: 1,
  user_instruction: 'Assemble teaser from highlights',
  explanation: 'Assembled a dynamic 15.0s teaser sequence with 2 highlight candidates and title overlay.',
  operations: [
    {
      command_type: 'InsertClip',
      description: "Insert highlight #1 'Breakthrough Moment' (8.0s) at 0.00s",
      parameters: { track_id: 'tr_video_1', duration: 8.0, timeline_start: 0.0 },
    },
    {
      command_type: 'AddTextOverlay',
      description: 'Add teaser title overlay at 0.00s',
      parameters: { text: 'Top Highlights Teaser', timeline_start: 0.0, duration: 3.5 },
    },
  ],
  warnings: ['Appends multiple sequenced highlight clips to the primary video track.'],
  status: 'proposed',
  created_at: '2026-11-20T12:00:00Z',
  executed_at: null,
};

const mockAIConversation: AIConversation = {
  id: 'conv_p2_5',
  project_id: 'proj_p2_5',
  timeline_id: 'tl_p2_5',
  title: 'AI Video Editor',
  created_at: '2026-11-20T12:00:00Z',
  updated_at: '2026-11-20T12:00:00Z',
  messages: [
    {
      id: 'msg_1',
      conversation_id: 'conv_p2_5',
      role: 'user',
      content: 'Assemble teaser from highlights',
      context_snapshot: {},
      plan: null,
      created_at: '2026-11-20T12:00:01Z',
    },
    {
      id: 'msg_2',
      conversation_id: 'conv_p2_5',
      role: 'assistant',
      content: 'I have generated an edit plan for your review:',
      context_snapshot: {},
      plan: mockProposedPlan,
      created_at: '2026-11-20T12:00:02Z',
    },
  ],
};

const mockTimeline: TimelineRecord = {
  id: 'tl_p2_5',
  project_id: 'proj_p2_5',
  name: 'Main Sequence',
  duration: 10.0,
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
      timeline_id: 'tl_p2_5',
      name: 'V1 - Main Video',
      track_type: 'video',
      track_subtype: 'main_video',
      track_order: 1,
      is_locked: false,
      is_muted: false,
      is_visible: true,
      height: 64,
      created_at: '2026-11-20T00:00:00Z',
      updated_at: '2026-11-20T00:00:00Z',
      clips: [],
    },
  ],
};

describe('P2.5: Conversational AI Video Editor & Script-to-Timeline Assembly (Module G)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchTimeline).mockResolvedValue(mockTimeline);
    vi.mocked(apiClient.fetchTimelineHistory).mockResolvedValue({
      timeline_id: 'tl_p2_5',
      current_revision: 1,
      can_undo: false,
      can_redo: false,
      history: [],
    });
    vi.mocked(apiClient.fetchProjectMedia).mockResolvedValue({ items: [], total: 0 });
    vi.mocked(apiClient.fetchAIConversation).mockResolvedValue(mockAIConversation);
    vi.mocked(apiClient.fetchAIPlans).mockResolvedValue([mockProposedPlan]);
  });

  it('renders the AI Assistant tab and displays proposed editing plan with operation badges and safety warnings', async () => {
    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /AI Editor/i })).toBeDefined();
    });

    // Switch to AI Editor tab
    const aiTabBtn = screen.getByRole('button', { name: /AI Editor/i });
    fireEvent.click(aiTabBtn);

    await waitFor(() => {
      expect(screen.getByText('Proposed Editing Plan')).toBeDefined();
      expect(
        screen.getByText(/Assembled a dynamic 15.0s teaser sequence with 2 highlight candidates/i)
      ).toBeDefined();
      expect(screen.getByText('InsertClip')).toBeDefined();
      expect(screen.getByText('AddTextOverlay')).toBeDefined();
      expect(
        screen.getByText(/Appends multiple sequenced highlight clips to the primary video track./i)
      ).toBeDefined();
      expect(screen.getByRole('button', { name: /Approve & Execute/i })).toBeDefined();
      expect(screen.getByRole('button', { name: /Reject/i })).toBeDefined();
    });
  });

  it('approves and executes proposed plan upon user confirmation', async () => {
    const updatedTimeline = {
      ...mockTimeline,
      duration: 25.0,
      revision: 2,
    };
    vi.mocked(apiClient.approveAIPlan).mockResolvedValue(updatedTimeline);

    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /AI Editor/i })).toBeDefined();
    });

    fireEvent.click(screen.getByRole('button', { name: /AI Editor/i }));

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Approve & Execute/i })).toBeDefined();
    });

    const approveBtn = screen.getByRole('button', { name: /Approve & Execute/i });
    fireEvent.click(approveBtn);

    await waitFor(() => {
      expect(apiClient.approveAIPlan).toHaveBeenCalledWith('proj_p2_5', 'tl_p2_5', 'plan_p2_5_01');
    });
  });

  it('rejects proposed plan when Reject button is clicked', async () => {
    vi.mocked(apiClient.rejectAIPlan).mockResolvedValue({
      ...mockProposedPlan,
      status: 'rejected',
    });

    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /AI Editor/i })).toBeDefined();
    });

    fireEvent.click(screen.getByRole('button', { name: /AI Editor/i }));

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Reject/i })).toBeDefined();
    });

    const rejectBtn = screen.getByRole('button', { name: /Reject/i });
    fireEvent.click(rejectBtn);

    await waitFor(() => {
      expect(apiClient.rejectAIPlan).toHaveBeenCalledWith('proj_p2_5', 'tl_p2_5', 'plan_p2_5_01');
    });
  });

  it('triggers quick prompt suggestions chips for 1-click teaser assembly and silence trimming', async () => {
    vi.mocked(apiClient.sendAIMessage).mockResolvedValue({
      id: 'msg_3',
      conversation_id: 'conv_p2_5',
      role: 'assistant',
      content: 'I created a plan to assemble a teaser:',
      context_snapshot: {},
      plan: null,
      created_at: '2026-11-20T12:05:00Z',
    });

    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /AI Editor/i })).toBeDefined();
    });

    fireEvent.click(screen.getByRole('button', { name: /AI Editor/i }));

    await waitFor(() => {
      expect(screen.getByText('✨ Assemble teaser')).toBeDefined();
      expect(screen.getByText('⚡ Tighten pacing')).toBeDefined();
    });

    fireEvent.click(screen.getByText('✨ Assemble teaser'));

    await waitFor(() => {
      expect(apiClient.sendAIMessage).toHaveBeenCalledWith(
        'proj_p2_5',
        'tl_p2_5',
        expect.objectContaining({
          message: 'Assemble teaser from highlights',
        })
      );
    });
  });

  it('opens Plan Version History Drawer and displays recorded revisions with restore buttons', async () => {
    const historicalPlans: AIEditingPlan[] = [
      mockProposedPlan,
      {
        ...mockProposedPlan,
        id: 'plan_p2_5_00',
        target_revision: 0,
        user_instruction: 'Initial highlight populate',
        explanation: 'Initial timeline setup from opening candidate.',
        status: 'executed',
        created_at: '2026-11-20T11:00:00Z',
        executed_at: '2026-11-20T11:00:05Z',
      },
    ];
    vi.mocked(apiClient.fetchAIPlans).mockResolvedValue(historicalPlans);
    vi.mocked(apiClient.restoreAIPlan).mockResolvedValue(mockTimeline);

    render(<TimelineEditor currentProject={mockProject} />);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /AI Editor/i })).toBeDefined();
    });

    fireEvent.click(screen.getByRole('button', { name: /AI Editor/i }));

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Version History/i })).toBeDefined();
    });

    fireEvent.click(screen.getByRole('button', { name: /Version History/i }));

    await waitFor(() => {
      expect(screen.getByText('Plan Version History')).toBeDefined();
      expect(screen.getByText('2 plan versions recorded')).toBeDefined();
      expect(screen.getByText('“Initial highlight populate”')).toBeDefined();
      expect(screen.getAllByText('Restore to this version').length).toBeGreaterThanOrEqual(1);
    });

    const restoreButtons = screen.getAllByText('Restore to this version');
    fireEvent.click(restoreButtons[0]);

    await waitFor(() => {
      expect(apiClient.restoreAIPlan).toHaveBeenCalledWith('proj_p2_5', 'tl_p2_5', 'plan_p2_5_01');
    });
  });
});
