import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { GenerateShortModal } from '../features/videos/GenerateShortModal';
import * as apiClient from '../services/apiClient';

vi.mock('../services/apiClient');

describe('ZE-12.2 Unified GenerateShortModal Mode Switcher', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchCreativeStyles).mockResolvedValue([
      {
        id: 'multi_clip_storytelling',
        number: 1,
        name: 'Multi-Clip Storytelling',
        category: 'narrative',
        description: 'Selects related scenes and compiles a cohesive arc.',
        can_be_primary: true,
        can_be_modifier: false,
        requires_music: false,
        requires_tts: false,
        requires_avatar: false,
        required_capabilities: [],
        optional_capabilities: [],
        required_analysis: [],
        incompatible_styles: [],
        user_options: [],
        compatible_modifiers: ['cinematic_mood'],
        implementation_phase: 'ZE-4.1',
        defaults: {} as any,
      },
      {
        id: 'cinematic_mood',
        number: 8,
        name: 'Cinematic Mood Edit',
        category: 'visual',
        description: 'Applies mood color grading.',
        can_be_primary: true,
        can_be_modifier: true,
        requires_music: false,
        requires_tts: false,
        requires_avatar: false,
        required_capabilities: [],
        optional_capabilities: [],
        required_analysis: [],
        incompatible_styles: [],
        user_options: [],
        compatible_modifiers: [],
        implementation_phase: 'ZE-4.4',
        defaults: {} as any,
      },
    ]);
    vi.mocked(apiClient.fetchCreativePresets).mockResolvedValue([
      {
        id: 'pre_1',
        project_id: 'proj_1',
        name: 'My Action Recipe',
        description: '',
        primary_style_id: 'custom_prompt_edit',
        modifier_ids: [],
        prompt_text: '20s action cut',
        config: {},
        is_favorite: true,
        use_count: 1,
        created_at: '2026-12-26T00:00:00Z',
        updated_at: '2026-12-26T00:00:00Z',
      },
    ]);
    vi.mocked(apiClient.fetchProjectMusicTracks).mockResolvedValue([]);
    vi.mocked(apiClient.fetchPresenterPresets).mockResolvedValue([]);
  });

  it('switches between Discovery Batch, 25 Creative Styles, Custom Prompt, and Saved Presets without extra requests on discovery', async () => {
    const onGenerate = vi.fn().mockResolvedValue(undefined);
    const onClose = vi.fn();

    render(
      <GenerateShortModal
        isOpen={true}
        onClose={onClose}
        onGenerate={onGenerate}
        isGenerating={false}
        generationStage={null}
        projectId="proj_1"
        assetId="med_1"
        isVideoAnalyzed={false}
      />
    );

    // Auto-analysis banner shown for unanalyzed videos
    expect(screen.getByText(/automatically run Whisper/i)).toBeInTheDocument();
    // Discovery Batch lazy-loads nothing from Creative Studio APIs
    expect(apiClient.fetchCreativeStyles).not.toHaveBeenCalled();

    // Switch to 25 Creative Styles
    fireEvent.click(screen.getByTestId('modal-mode-creative_style'));
    expect(await screen.findByText('Multi-Clip Storytelling')).toBeInTheDocument();
    fireEvent.click(screen.getByText('+ Cinematic Mood Edit'));
    fireEvent.click(screen.getByRole('button', { name: 'Generate Styled Short' }));

    await waitFor(() => {
      expect(onGenerate).toHaveBeenCalledWith(
        expect.objectContaining({
          generationMode: 'creative_style',
          primaryStyleId: 'multi_clip_storytelling',
          modifierIds: ['cinematic_mood'],
          subtitlesEnabled: false,
          autoRender: true,
        })
      );
    });
  });

  it('validates custom prompt and allows applying a saved preset directly', async () => {
    const onGenerate = vi.fn().mockResolvedValue(undefined);
    const onClose = vi.fn();

    render(
      <GenerateShortModal
        isOpen={true}
        onClose={onClose}
        onGenerate={onGenerate}
        isGenerating={false}
        generationStage={null}
        projectId="proj_1"
        assetId="med_1"
        initialMode="custom_prompt"
      />
    );

    // Empty prompt shows inline validation error and keeps modal open
    fireEvent.click(screen.getByRole('button', { name: 'Generate from Prompt' }));
    expect(screen.getByText(/Describe the Short you want/i)).toBeInTheDocument();
    expect(onGenerate).not.toHaveBeenCalled();

    // Switching to Saved Presets shows singular '1 use' grammar and applies preset
    fireEvent.click(screen.getByTestId('modal-mode-preset'));
    expect(await screen.findByText('My Action Recipe')).toBeInTheDocument();
    expect(screen.getByText(/1 use$/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Apply & Generate/i }));
    await waitFor(() => {
      expect(onGenerate).toHaveBeenCalledWith(
        expect.objectContaining({
          generationMode: 'preset',
          presetId: 'pre_1',
          presetName: 'My Action Recipe',
        })
      );
    });
  });
});
