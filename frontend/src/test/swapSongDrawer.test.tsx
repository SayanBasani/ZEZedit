import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SwapSongDrawer } from '../features/exports/SwapSongDrawer';
import * as apiClient from '../services/apiClient';

vi.mock('../services/apiClient', async () => {
  const actual = await vi.importActual<typeof import('../services/apiClient')>('../services/apiClient');
  return {
    ...actual,
    fetchSwapSongSuggestions: vi.fn(),
    swapExportSong: vi.fn(),
  };
});

describe('ZE-16.6 SwapSongDrawer', () => {
  const mockExport: any = {
    id: 'exp_1',
    project_id: 'proj_1',
    title: 'Boss Fight Short',
    output_filename: 'boss_fight.mp4',
    duration_seconds: 18,
    status: 'completed',
    audio_config: {
      music_mode: 'auto',
      music_title: 'Phonk One',
      has_base_no_music_stem: true,
    },
  };

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchSwapSongSuggestions).mockResolvedValue({
      export_id: 'exp_1',
      title: 'Boss Fight Short',
      duration_seconds: 18,
      style_id: 'aura_sigma_freeze',
      target_mood: 'action',
      has_base_no_music_stem: true,
      current_audio: {
        music_mode: 'auto',
        music_track_id: 'mus_1',
        music_title: 'Phonk One',
        has_base_no_music_stem: true,
      },
      suggestions: [
        {
          track_id: 'mus_1',
          title: 'Phonk One',
          match_score: 88,
          audio_profile: 'slowed_phonk',
          bpm: 112,
          bass_energy_ratio: 0.72,
          recommended_start_time: 2.0,
          recommended_end_time: 20.0,
          reason: 'Action match',
          matched_mood: 'action',
          hook_is_pinned: false,
        },
        {
          track_id: 'mus_2',
          title: 'Dark Aura Drop',
          match_score: 94,
          audio_profile: 'slowed_phonk',
          bpm: 118,
          bass_energy_ratio: 0.78,
          recommended_start_time: 6.5,
          recommended_end_time: 24.5,
          reason: 'Pinned hook climax',
          matched_mood: 'action',
          hook_id: 'hk_2',
          hook_label: 'Best Climax',
          hook_is_pinned: true,
          hook_prompt_note: 'For sword clash',
        },
      ],
      hooks_by_track: {
        mus_2: [
          {
            id: 'hk_2',
            music_track_id: 'mus_2',
            source: 'manual',
            label: 'Best Climax',
            start_time: 6.5,
            end_time: 12.5,
            duration: 6.0,
            mood_tag: 'action',
            prompt_note: 'For sword clash',
            is_pinned: true,
            created_at: '2026-12-26T00:00:00Z',
            updated_at: '2026-12-26T00:00:00Z',
          },
        ],
      },
    });
    vi.mocked(apiClient.swapExportSong).mockResolvedValue({
      export_id: 'exp_1',
      output_path: '/tmp/boss_fight.mp4',
      output_filename: 'boss_fight.mp4',
      file_size_bytes: 123456,
      duration_seconds: 18,
      elapsed_ms: 420,
      video_copied: true,
      validation_status: 'valid',
      audio_config: {
        music_mode: 'swapped',
        music_track_id: 'mus_2',
        music_title: 'Dark Aura Drop',
        has_base_no_music_stem: true,
      },
    });
  });

  it('ranks alternatives, defaults to non-current song with pinned hook, and applies instant swap', async () => {
    const onSwapped = vi.fn();
    render(
      <SwapSongDrawer
        isOpen={true}
        onClose={vi.fn()}
        exportItem={mockExport}
        projectId="proj_1"
        onSwapped={onSwapped}
      />
    );

    expect(await screen.findByText('Dark Aura Drop')).toBeInTheDocument();
    expect(screen.getByText(/Mood: action/i)).toBeInTheDocument();
    expect(screen.getByText(/Hook: Best Climax/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Apply Swap' }));

    await waitFor(() => {
      expect(apiClient.swapExportSong).toHaveBeenCalledWith(
        'proj_1',
        'exp_1',
        expect.objectContaining({
          music_track_id: 'mus_2',
          music_hook_id: 'hk_2',
          music_start_time: 6.5,
          remove_music: false,
        })
      );
      expect(onSwapped).toHaveBeenCalled();
    });
    expect(await screen.findByText(/Swapped song in 0\.42s/i)).toBeInTheDocument();
  });
});
