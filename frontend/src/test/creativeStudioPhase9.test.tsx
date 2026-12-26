import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { CreativeStudioView } from '../features/creativeStudio/CreativeStudioView';
import * as apiClient from '../services/apiClient';
import { MediaAssetItem, ProjectItem } from '../types/projects';

vi.mock('../services/apiClient');

const mockProjects: ProjectItem[] = [
  {
    id: 'proj_1',
    name: 'Demo Studio Project',
    description: '',
    status: 'active',
    storage_subdir: 'proj_1',
    project_config: {},
    last_opened_at: null,
    archived_at: null,
    created_at: '2026-12-26T00:00:00Z',
    updated_at: '2026-12-26T00:00:00Z',
  },
];

const mockVideos: MediaAssetItem[] = [
  {
    id: 'med_1',
    project_id: 'proj_1',
    original_filename: 'clip_action.mp4',
    storage_path: 'media/clip_action.mp4',
    is_external: false,
    media_type: 'video',
    file_size_bytes: 120000,
    duration_seconds: 12.0,
    width: 1280,
    height: 720,
    fps: 30,
    video_codec: 'h264',
    audio_codec: 'aac',
    mime_type: 'video/mp4',
    availability_status: 'present',
    proxy_reference_path: null,
    thumbnail_reference_path: null,
    proxy_status: 'ready',
    metadata_status: 'extracted',
    created_at: '2026-12-26T00:00:00Z',
    updated_at: '2026-12-26T00:00:00Z',
    metadata: {},
  },
];

const mockPlan = {
  id: 'cep_1',
  project_id: 'proj_1',
  media_asset_id: 'med_1',
  timeline_id: 'tl_1',
  title: 'Multi-Clip Storytelling',
  style: {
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
  },
  segments: [
    {
      source_media_id: 'med_1',
      source_in: 0.0,
      source_out: 3.0,
      label: 'Opening Clash',
      speed: 1.0,
      speed_segments: [],
      track_slot: 'main',
      transition_in: null,
      transition_duration_sec: 0.0,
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
  total_duration_seconds: 3.0,
  status: 'compiled',
  created_at: '2026-12-26T00:00:00Z',
  updated_at: '2026-12-26T00:00:00Z',
};

describe('Phase 9 CreativeStudioView UX, Persistence & Recovery', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
    vi.mocked(apiClient.fetchCreativeStyles).mockResolvedValue([
      {
        id: 'multi_clip_storytelling',
        number: 1,
        name: 'Multi-Clip Storytelling',
        category: 'narrative',
        description: 'Story arc edit.',
        can_be_primary: true,
        can_be_modifier: false,
        requires_music: false,
        requires_tts: false,
        requires_avatar: false,
        required_capabilities: [],
        optional_capabilities: [],
        required_analysis: [],
        compatible_modifiers: ['cinematic_mood'],
        incompatible_styles: [],
        implementation_phase: 'ZE-4.1',
        defaults: mockPlan.style as any,
        user_options: [],
      },
      {
        id: 'cinematic_mood',
        number: 7,
        name: 'Cinematic / Mood Edit',
        category: 'visual',
        description: 'Moody grading.',
        can_be_primary: true,
        can_be_modifier: true,
        requires_music: false,
        requires_tts: false,
        requires_avatar: false,
        required_capabilities: [],
        optional_capabilities: [],
        required_analysis: [],
        compatible_modifiers: [],
        incompatible_styles: [],
        implementation_phase: 'ZE-5.2',
        defaults: mockPlan.style as any,
        user_options: [],
      },
    ]);
    vi.mocked(apiClient.fetchTtsProviders).mockResolvedValue([]);
    vi.mocked(apiClient.fetchPresenterPresets).mockResolvedValue([]);
    vi.mocked(apiClient.fetchProjectMedia).mockResolvedValue({ items: mockVideos, total: 1 });
    vi.mocked(apiClient.fetchProjectMusicTracks).mockResolvedValue([]);
    vi.mocked(apiClient.fetchCreativePresets).mockResolvedValue([]);
    vi.mocked(apiClient.listProjectCreativePlans).mockResolvedValue([]);
    vi.mocked(apiClient.getMediaEntityTimeline).mockResolvedValue([]);
    vi.mocked(apiClient.getGlobalThumbnailUrl).mockImplementation((id) => `/api/v1/media/${id}/thumbnail`);
    vi.mocked(apiClient.getStreamMediaUrl).mockImplementation((id) => `/api/v1/media/${id}/stream`);
    vi.mocked(apiClient.generateCreativeStyle).mockResolvedValue({
      plan: mockPlan,
      warnings: [],
    });
  });

  it('defaults subtitles to OFF, recovers interrupted render jobs on reload, and compiles editable sequence preview', async () => {
    window.localStorage.setItem('zezedit.creativeStudio.renderJob.proj_1', 'job_broken_1');
    vi.mocked(apiClient.listProjectCreativePlans).mockResolvedValue([mockPlan]);
    vi.mocked(apiClient.fetchJob).mockResolvedValue({
      id: 'job_broken_1',
      project_id: 'proj_1',
      job_type: 'timeline_render',
      status: 'interrupted',
      progress_pct: 42,
      current_stage: 'rendering_timeline',
      error_message: 'Backend restarted mid-render',
      retry_count: 0,
      max_attempts: 3,
      created_at: '2026-12-26T00:00:00Z',
      updated_at: '2026-12-26T00:00:00Z',
    } as any);
    vi.mocked(apiClient.retryJob).mockResolvedValue({
      id: 'job_recovered_2',
      project_id: 'proj_1',
      job_type: 'timeline_render',
      status: 'queued',
      progress_pct: 0,
      current_stage: 'queued',
      retry_count: 1,
      max_attempts: 3,
      created_at: '2026-12-26T00:01:00Z',
      updated_at: '2026-12-26T00:01:00Z',
    } as any);

    render(
      <CreativeStudioView
        projects={mockProjects}
        selectedProjectId="proj_1"
        onSelectProject={vi.fn()}
      />
    );

    const subBtn = await screen.findByTestId('studio-subtitles-toggle');
    expect(subBtn.textContent).toContain('Subtitles: OFF (default)');

    // Restored plan + interrupted render job are surfaced immediately on reload
    expect(await screen.findByText('Opening Clash')).toBeInTheDocument();
    const recoverBtn = await screen.findByTestId('recover-render-job-btn');
    fireEvent.click(recoverBtn);

    await waitFor(() => {
      expect(apiClient.retryJob).toHaveBeenCalledWith('job_broken_1', true);
    });

    const genBtn = screen.getByTestId('generate-creative-sequence-btn');
    fireEvent.click(genBtn);

    await waitFor(() => {
      expect(apiClient.generateCreativeStyle).toHaveBeenCalledWith(
        expect.objectContaining({
          project_id: 'proj_1',
          media_asset_ids: ['med_1'],
          overrides: { subtitles_enabled: false },
          compile_timeline: true,
        })
      );
    });
  });

  it('interprets custom prompt and saves reusable preset', async () => {
    vi.mocked(apiClient.previewCustomPrompt).mockResolvedValue({
      raw_prompt: '20s dark action montage',
      resolved_delegate_style_id: 'action_compilation',
      inferred_modifiers: ['cinematic_mood'],
      matched_emotions: [],
      matched_actions: ['physical_action_combat'],
      matched_genres: ['action'],
      cut_density: 'high',
      target_duration_sec: 20,
      subtitles_enabled: false,
      layout_mode: 'split_vertical',
      explanation: "routed to 'action_compilation'; subtitles=OFF (default)",
    });
    vi.mocked(apiClient.createCreativePreset).mockResolvedValue({
      id: 'pre_custom_1',
      project_id: 'proj_1',
      name: 'My Dark Action',
      description: '',
      primary_style_id: 'custom_prompt_edit',
      modifier_ids: [],
      prompt_text: '20s dark action montage',
      config: {},
      is_favorite: false,
      use_count: 0,
      created_at: '2026-12-26T00:00:00Z',
      updated_at: '2026-12-26T00:00:00Z',
    });

    render(
      <CreativeStudioView
        projects={mockProjects}
        selectedProjectId="proj_1"
        onSelectProject={vi.fn()}
      />
    );

    fireEvent.click(await screen.findByText('Custom Prompt'));
    const textarea = await screen.findByTestId('custom-prompt-textarea');
    fireEvent.change(textarea, { target: { value: '20s dark action montage' } });
    fireEvent.click(screen.getByTestId('preview-prompt-btn'));

    expect(await screen.findByTestId('prompt-preview-result')).toBeInTheDocument();
    expect(screen.getByText('Action Compilation')).toBeInTheDocument();

    fireEvent.click(screen.getByText('Save as Preset'));
    fireEvent.change(screen.getByTestId('preset-name-input'), { target: { value: 'My Dark Action' } });
    fireEvent.click(screen.getByTestId('confirm-save-preset-btn'));

    await waitFor(() => {
      expect(apiClient.createCreativePreset).toHaveBeenCalledWith(
        expect.objectContaining({
          name: 'My Dark Action',
          primary_style_id: 'custom_prompt_edit',
          prompt_text: '20s dark action montage',
        })
      );
    });
  });
});
