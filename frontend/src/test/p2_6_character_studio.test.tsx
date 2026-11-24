import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { CharacterStudio } from '../features/characters/CharacterStudio';
import * as apiClient from '../services/apiClient';
import {
  CharacterCandidate,
  CharacterProfile,
} from '../types/character';
import { MediaAssetItem } from '../types/projects';

// Mock apiClient functions
vi.mock('../services/apiClient', async () => {
  const actual = await vi.importActual<typeof apiClient>('../services/apiClient');
  return {
    ...actual,
    getCharacterCandidates: vi.fn(),
    getCharacterLibrary: vi.fn(),
    runCharacterExtraction: vi.fn(),
    renameCharacterCandidate: vi.fn(),
    confirmCharacterCandidate: vi.fn(),
    mergeCharacterCandidates: vi.fn(),
    splitCharacterCandidate: vi.fn(),
    detachCharacterObservation: vi.fn(),
    rejectCharacterCandidate: vi.fn(),
    exportCharacterJson: vi.fn(),
    getMediaCharacterCandidates: vi.fn(),
    getMediaCharacterLibrary: vi.fn(),
    runMediaCharacterExtraction: vi.fn(),
    renameMediaCharacterCandidate: vi.fn(),
    confirmMediaCharacterCandidate: vi.fn(),
    mergeMediaCharacterCandidates: vi.fn(),
    splitMediaCharacterCandidate: vi.fn(),
    rejectMediaCharacterCandidate: vi.fn(),
    exportMediaCharacterJson: vi.fn(),
  };
});

describe('CharacterStudio Component (Milestone P2.6 / Module H)', () => {
  const mockMediaAssets: MediaAssetItem[] = [
    {
      id: 'med_test_1',
      project_id: 'p_test',
      original_filename: 'interview_clip.mp4',
      storage_path: '/storage/interview_clip.mp4',
      is_external: false,
      media_type: 'video',
      file_size_bytes: 5242880,
      mime_type: 'video/mp4',
      duration_seconds: 60.0,
      width: 1920,
      height: 1080,
      fps: 30,
      video_codec: 'h264',
      audio_codec: 'aac',
      availability_status: 'present',
      proxy_reference_path: null,
      thumbnail_reference_path: null,
      proxy_status: 'none',
      metadata_status: 'ready',
      metadata: {},
      created_at: '2026-11-21T00:00:00Z',
      updated_at: '2026-11-21T00:00:00Z',
    },
  ];

  const mockCandidates: CharacterCandidate[] = [
    {
      id: 'cand_1',
      job_id: 'job_1',
      project_id: 'p_test',
      label: 'Candidate #1',
      review_status: 'provisional',
      confirmed_character_id: null,
      observation_count: 2,
      sampled_screen_time_seconds: 2.0,
      estimated_screen_time_seconds: 3.5,
      representative_thumbnail_path: '/storage/characters/p_test/thumbs/obs_1.jpg',
      detection_methodology: 'opencv_haar_spatial_temporal',
      clustering_confidence: 0.85,
      prominence_pct: 33.3,
      notes: 'Provisional group',
      created_at: '2026-11-21T00:00:00Z',
      updated_at: '2026-11-21T00:00:00Z',
      observations: [
        {
          id: 'obs_1',
          candidate_id: 'cand_1',
          job_id: 'job_1',
          project_id: 'p_test',
          media_asset_id: 'med_test_1',
          timestamp: 1.0,
          frame_path: '/storage/f1.jpg',
          thumbnail_path: '/storage/t1.jpg',
          bounding_box: { x: 100, y: 50, width: 80, height: 90 },
          detection_type: 'face',
          confidence: 0.88,
          detection_method: 'opencv_haar',
          unverified_dialogue: '[Tentative Dialogue 1.0s-2.0s]: "Hello and welcome" (Tentative attribution based on timestamp overlap; Unverified speaker identity)',
          is_detached: false,
          created_at: '2026-11-21T00:00:00Z',
        },
        {
          id: 'obs_2',
          candidate_id: 'cand_1',
          job_id: 'job_1',
          project_id: 'p_test',
          media_asset_id: 'med_test_1',
          timestamp: 2.0,
          frame_path: '/storage/f2.jpg',
          thumbnail_path: '/storage/t2.jpg',
          bounding_box: { x: 110, y: 55, width: 85, height: 95 },
          detection_type: 'face',
          confidence: 0.82,
          detection_method: 'opencv_haar',
          unverified_dialogue: null,
          is_detached: false,
          created_at: '2026-11-21T00:00:00Z',
        },
      ],
    },
    {
      id: 'cand_2',
      job_id: 'job_1',
      project_id: 'p_test',
      label: 'Candidate #2',
      review_status: 'provisional',
      confirmed_character_id: null,
      observation_count: 1,
      sampled_screen_time_seconds: 1.0,
      estimated_screen_time_seconds: 1.0,
      representative_thumbnail_path: '/storage/characters/p_test/thumbs/obs_3.jpg',
      detection_methodology: 'opencv_haar_spatial_temporal',
      clustering_confidence: 0.75,
      prominence_pct: 16.7,
      notes: 'Second provisional candidate',
      created_at: '2026-11-21T00:00:00Z',
      updated_at: '2026-11-21T00:00:00Z',
      observations: [
        {
          id: 'obs_3',
          candidate_id: 'cand_2',
          job_id: 'job_1',
          project_id: 'p_test',
          media_asset_id: 'med_test_1',
          timestamp: 3.0,
          frame_path: '/storage/f3.jpg',
          thumbnail_path: '/storage/t3.jpg',
          bounding_box: { x: 300, y: 80, width: 90, height: 100 },
          detection_type: 'face',
          confidence: 0.75,
          detection_method: 'opencv_haar',
          unverified_dialogue: null,
          is_detached: false,
          created_at: '2026-11-21T00:00:00Z',
        },
      ],
    },
  ];

  const mockLibrary: CharacterProfile[] = [
    {
      id: 'char_prof_1',
      project_id: 'p_test',
      name: 'Host Alice',
      avatar_path: '/storage/characters/p_test/thumbs/obs_1.jpg',
      biography: 'Host of the program',
      appearance_tags: ['host', 'dark jacket'],
      total_appearances: 3,
      total_screen_time_seconds: 12.5,
      metadata_json: {},
      created_at: '2026-11-21T00:00:00Z',
      updated_at: '2026-11-21T00:00:00Z',
    },
  ];

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.getCharacterCandidates).mockResolvedValue(mockCandidates);
    vi.mocked(apiClient.getCharacterLibrary).mockResolvedValue(mockLibrary);
    vi.mocked(apiClient.getMediaCharacterCandidates).mockResolvedValue(mockCandidates);
    vi.mocked(apiClient.getMediaCharacterLibrary).mockResolvedValue(mockLibrary);
  });

  it('renders studio header, honesty disclaimer banner, and candidate cards with prominence', async () => {
    render(<CharacterStudio projectId="p_test" mediaAssets={mockMediaAssets} />);

    await waitFor(() => {
      expect(screen.getByText(/Character Extraction Studio/i)).toBeInTheDocument();
      expect(screen.getByText(/Transparency Notice/i)).toBeInTheDocument();
      expect(screen.getByText(/provisional visual candidate groupings/i)).toBeInTheDocument();
      expect(screen.getAllByText('Candidate #1').length).toBeGreaterThan(0);
      expect(screen.getByText(/33%|33.3%/i)).toBeInTheDocument();
    });
  });

  it('renders tentative dialogue cues with explicit attribution notice', async () => {
    render(<CharacterStudio projectId="p_test" mediaAssets={mockMediaAssets} />);

    await waitFor(() => {
      expect(screen.getByText(/Hello and welcome/i)).toBeInTheDocument();
      expect(screen.getByText(/Tentative attribution/i)).toBeInTheDocument();
    });
  });

  it('allows renaming candidate label inline', async () => {
    vi.mocked(apiClient.renameCharacterCandidate).mockResolvedValue({
      ...mockCandidates[0],
      label: 'Main Host',
    });

    render(<CharacterStudio projectId="p_test" mediaAssets={mockMediaAssets} />);

    await waitFor(() => {
      expect(screen.getAllByText('Candidate #1').length).toBeGreaterThan(0);
    });

    const renameBtn = screen.getByTitle('Rename candidate');
    fireEvent.click(renameBtn);

    const input = screen.getByPlaceholderText(/Enter character name/i);
    fireEvent.change(input, { target: { value: 'Main Host' } });

    const saveBtn = screen.getByText('Save');
    fireEvent.click(saveBtn);

    await waitFor(() => {
      expect(apiClient.renameCharacterCandidate).toHaveBeenCalledWith('p_test', 'cand_1', 'Main Host');
    });
  });

  it('supports merging candidates via merge modal', async () => {
    vi.mocked(apiClient.mergeCharacterCandidates).mockResolvedValue({
      ...mockCandidates[0],
      label: 'Combined Host',
      observation_count: 3,
    });

    render(<CharacterStudio projectId="p_test" mediaAssets={mockMediaAssets} />);

    await waitFor(() => {
      expect(screen.getAllByText('Candidate #1').length).toBeGreaterThan(0);
    });

    const mergeBtn = screen.getByText(/Merge With/i);
    fireEvent.click(mergeBtn);

    expect(screen.getByText(/Merge Candidate Group/i)).toBeInTheDocument();
    const confirmMergeBtn = screen.getByText(/Confirm Merge/i);
    fireEvent.click(confirmMergeBtn);

    await waitFor(() => {
      expect(apiClient.mergeCharacterCandidates).toHaveBeenCalled();
    });
  });

  it('supports splitting observations into a new candidate', async () => {
    vi.mocked(apiClient.splitCharacterCandidate).mockResolvedValue([
      { ...mockCandidates[0], observation_count: 1 },
      { ...mockCandidates[1], label: 'Candidate #1 (Split)' },
    ]);

    render(<CharacterStudio projectId="p_test" mediaAssets={mockMediaAssets} />);

    await waitFor(() => {
      expect(screen.getAllByText('Candidate #1').length).toBeGreaterThan(0);
    });

    const splitBtn = screen.getByText('Split');
    fireEvent.click(splitBtn);

    expect(screen.getByText(/Split Candidate Group/i)).toBeInTheDocument();
    const modal = screen.getByText(/Split Candidate Group/i).closest('div.fixed')!;
    const modalCheckboxes = modal.querySelectorAll('input[type="checkbox"]');
    expect(modalCheckboxes.length).toBeGreaterThan(0);
    fireEvent.click(modalCheckboxes[0]);

    const confirmSplitBtn = screen.getByText(/Confirm Split/i);
    expect(confirmSplitBtn).not.toBeDisabled();
    fireEvent.click(confirmSplitBtn);

    await waitFor(() => {
      expect(apiClient.splitCharacterCandidate).toHaveBeenCalled();
    });
  });

  it('confirms candidate into persistent Character Library and exports JSON', async () => {
    vi.mocked(apiClient.confirmCharacterCandidate).mockResolvedValue(mockLibrary[0]);
    vi.mocked(apiClient.exportCharacterJson).mockResolvedValue({
      export_version: '2.0.0',
      exported_at: '2026-11-21T02:00:00Z',
      profile: mockLibrary[0],
      associated_candidates: [],
      screen_time_summary: {
        total_appearances: 3,
        total_screen_time_seconds: 12.5,
        candidate_clusters_count: 1,
      },
      disclaimer: 'ZezEdit 2.0 Character Studio metadata.',
    });

    render(<CharacterStudio projectId="p_test" mediaAssets={mockMediaAssets} />);

    await waitFor(() => {
      expect(screen.getAllByText('Candidate #1').length).toBeGreaterThan(0);
    });

    const confirmBtn = screen.getByText(/Confirm to Library/i);
    fireEvent.click(confirmBtn);

    expect(screen.getByText(/Confirm to Character Library/i)).toBeInTheDocument();
    const submitBtn = screen.getByText('Confirm Character');
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(apiClient.confirmCharacterCandidate).toHaveBeenCalled();
    });

    // Switch to Character Library tab
    const libTabBtn = screen.getByText(/Character Library \(1\)/i);
    fireEvent.click(libTabBtn);

    await waitFor(() => {
      expect(screen.getByText('Host Alice')).toBeInTheDocument();
    });

    // Click Export JSON
    const exportBtn = screen.getByText(/Export JSON/i);
    fireEvent.click(exportBtn);

    await waitFor(() => {
      expect(apiClient.exportCharacterJson).toHaveBeenCalled();
      expect(screen.getByText(/Character Export JSON \(Host Alice\)/i)).toBeInTheDocument();
    });
  });

  it('operates seamlessly with mediaAssetId prop for video edit dashboard integration', async () => {
    render(<CharacterStudio mediaAssetId="med_test_1" mediaAssets={mockMediaAssets} />);

    await waitFor(() => {
      expect(apiClient.getMediaCharacterCandidates).toHaveBeenCalledWith('med_test_1');
      expect(screen.getAllByText('Candidate #1').length).toBeGreaterThan(0);
    });
  });
});
