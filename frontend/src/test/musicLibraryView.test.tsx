import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MusicLibraryView, parseTimestampInput } from '../features/music/MusicLibraryView';
import * as apiClient from '../services/apiClient';

vi.mock('../services/apiClient', async () => {
  const actual = await vi.importActual<typeof import('../services/apiClient')>('../services/apiClient');
  return {
    ...actual,
    fetchMusicLibrary: vi.fn(),
    fetchMusicAnalysis: vi.fn(),
    fetchMusicHooks: vi.fn(),
    createMusicHook: vi.fn(),
    deleteMusicTrack: vi.fn(),
  };
});

describe('ZE-16.4 MusicLibraryView & Interactive Hook Player', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchMusicLibrary).mockResolvedValue([
      {
        id: 'mus_1',
        project_id: 'proj_1',
        media_asset_id: 'med_a1',
        title: 'Midnight Phonk Drop',
        artist: 'DJ Test',
        source_type: 'upload',
        rights_note: 'Verify rights',
        duration_seconds: 24.0,
        is_global: true,
        mood_tags: ['action', 'dramatic'],
        genre_hint: 'phonk',
        tags: ['phonk', 'drop'],
        user_notes: 'Great for fight edits',
        created_at: '2026-12-26T00:00:00Z',
      },
    ]);
    vi.mocked(apiClient.fetchMusicAnalysis).mockResolvedValue({
      music_track_id: 'mus_1',
      duration_seconds: 24.0,
      bpm: 112,
      beats: [0.5, 1.0, 1.5],
      downbeats: [0.0, 2.0, 4.0],
      drops: [{ timestamp: 8.0, strength: 0.9 }],
      energy_curve: [0.7, 0.8, 0.2, 0.15, 0.85, 0.9],
      sections: [],
      recommendations: {},
      audio_profile: {
        profile_id: 'slowed_phonk',
        bass_energy_ratio: 0.72,
        zcr: 0.08,
        silence_ratio: 0.02,
        rms_db: -10.5,
        recommended_cut_density: 'micro',
        recommended_styles: ['aura_sigma_freeze'],
      },
      mood_scores: { action: 0.91, dramatic: 0.65, sad: 0.12 },
    });
    vi.mocked(apiClient.fetchMusicHooks).mockResolvedValue([
      {
        id: 'hk_1',
        music_track_id: 'mus_1',
        source: 'manual',
        label: 'Best Drop',
        start_time: 8.0,
        end_time: 16.0,
        duration: 8.0,
        mood_tag: 'action',
        prompt_note: 'Climax cut',
        is_pinned: true,
        created_at: '2026-12-26T00:00:00Z',
        updated_at: '2026-12-26T00:00:00Z',
      },
    ]);
    vi.mocked(apiClient.createMusicHook).mockResolvedValue({
      id: 'hk_2',
      music_track_id: 'mus_1',
      source: 'manual',
      label: 'Intro Hook',
      start_time: 0.0,
      end_time: 6.0,
      duration: 6.0,
      mood_tag: 'action',
      prompt_note: 'Opening teaser',
      is_pinned: true,
      created_at: '2026-12-26T00:00:00Z',
      updated_at: '2026-12-26T00:00:00Z',
    });
    vi.mocked(apiClient.deleteMusicTrack).mockResolvedValue({
      deleted: true,
      track_id: 'mus_1',
      media_asset_id: 'med_a1',
      file_deleted: true,
      reason: null,
    });
  });

  it('renders tracks, energy-bar scrubber, mood scores, and pins manual hook', async () => {
    render(
      <MusicLibraryView
        projects={[{ id: 'proj_1', name: 'Test Project' } as any]}
        selectedProjectId="proj_1"
      />
    );

    expect(await screen.findByRole('heading', { name: 'Midnight Phonk Drop' })).toBeInTheDocument();
    expect(await screen.findByTestId('energy-bar-scrubber')).toBeInTheDocument();
    expect((await screen.findAllByText('Best Drop')).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/112 BPM/)).toBeInTheDocument();

    // Add manual pinned hook
    fireEvent.change(screen.getByPlaceholderText(/Label \(e\.g\. Chorus Drop\)/i), {
      target: { value: 'Intro Hook' },
    });
    fireEvent.change(screen.getByPlaceholderText(/Prompt note \(e\.g\./i), {
      target: { value: 'Opening teaser' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Pin Hook' }));

    await waitFor(() => {
      expect(apiClient.createMusicHook).toHaveBeenCalledWith(
        'mus_1',
        expect.objectContaining({
          label: 'Intro Hook',
          prompt_note: 'Opening teaser',
          is_pinned: true,
        })
      );
    });

    // Safe delete confirmation
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Delete' }));
    await waitFor(() => {
      expect(apiClient.deleteMusicTrack).toHaveBeenCalledWith('mus_1', true);
    });
  });

  it('supports ±10s skip buttons, direct mm:ss/seconds jump, range scrubbing, and keyboard shortcuts (ZE-18.6)', async () => {
    // Unit-check timestamp parser
    expect(parseTimestampInput('45')).toBe(45);
    expect(parseTimestampInput('1:30')).toBe(90);
    expect(parseTimestampInput('0:12.5')).toBe(12.5);
    expect(parseTimestampInput('1:02:05')).toBe(3725);
    expect(parseTimestampInput('bad')).toBeNull();
    expect(parseTimestampInput('1:75')).toBeNull();

    // Stub HTMLMediaElement play/pause in jsdom
    const playSpy = vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
    const pauseSpy = vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});

    render(
      <MusicLibraryView
        projects={[{ id: 'proj_1', name: 'Test Project' } as any]}
        selectedProjectId="proj_1"
      />
    );

    expect(await screen.findByTestId('music-range-scrubber')).toBeInTheDocument();
    const audio = document.querySelector('audio') as HTMLAudioElement;
    expect(audio).toBeTruthy();

    // +10s button advances from 0s to 10s
    fireEvent.click(screen.getByRole('button', { name: 'Seek forward 10 seconds' }));
    expect(audio.currentTime).toBeCloseTo(10, 1);

    // +10s again advances to 20s
    fireEvent.click(screen.getByRole('button', { name: 'Seek forward 10 seconds' }));
    expect(audio.currentTime).toBeCloseTo(20, 1);

    // -10s steps back to 10s
    fireEvent.click(screen.getByRole('button', { name: 'Seek back 10 seconds' }));
    expect(audio.currentTime).toBeCloseTo(10, 1);

    // Direct jump using mm:ss (clamped to track duration 24s if higher, exact if inside)
    const jumpInput = screen.getByLabelText('Jump to timestamp');
    fireEvent.change(jumpInput, { target: { value: '0:18.5' } });
    fireEvent.click(screen.getByRole('button', { name: 'Jump' }));
    expect(audio.currentTime).toBeCloseTo(18.5, 1);

    // Range slider scrubbing updates currentTime immediately
    const slider = screen.getByTestId('music-range-scrubber');
    fireEvent.change(slider, { target: { value: '6.5' } });
    expect(audio.currentTime).toBeCloseTo(6.5, 1);

    // Keyboard shortcuts: ArrowRight (+10s), ArrowLeft (-10s), Space (play/pause)
    fireEvent.keyDown(window, { key: 'ArrowRight' });
    expect(audio.currentTime).toBeCloseTo(16.5, 1);
    fireEvent.keyDown(window, { key: 'ArrowLeft' });
    expect(audio.currentTime).toBeCloseTo(6.5, 1);
    fireEvent.keyDown(window, { key: ' ' });
    expect(playSpy).toHaveBeenCalledTimes(1);

    // Keyboard shortcut ignored while typing inside timestamp input
    fireEvent.keyDown(jumpInput, { key: 'ArrowRight' });
    expect(audio.currentTime).toBeCloseTo(6.5, 1);

    // Invalid jump input displays validation message cleanly
    fireEvent.change(jumpInput, { target: { value: 'invalid' } });
    fireEvent.click(screen.getByRole('button', { name: 'Jump' }));
    expect(await screen.findByText(/Enter a valid timestamp/i)).toBeInTheDocument();

    playSpy.mockRestore();
    pauseSpy.mockRestore();
  });
});
