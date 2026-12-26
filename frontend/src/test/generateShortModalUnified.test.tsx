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

  it('puts 25 Creative Styles first and selected by default, followed by Discovery Batch, Custom Prompt, and Saved Presets', async () => {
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

    // Exact requested tab order
    const switcher = screen.getByTestId('generate-modal-mode-switcher');
    const modeButtons = Array.from(switcher.querySelectorAll('button')).map((b) =>
      b.getAttribute('data-testid')
    );
    expect(modeButtons).toEqual([
      'modal-mode-creative_style',
      'modal-mode-discovery',
      'modal-mode-custom_prompt',
      'modal-mode-preset',
    ]);

    // Auto-analysis banner shown for unanalyzed videos & default loads 25 Creative Styles
    expect(screen.getByText(/automatically run Whisper/i)).toBeInTheDocument();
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

  it('does not fetch Creative Studio metadata when opened directly in Discovery Batch mode', () => {
    render(
      <GenerateShortModal
        isOpen={true}
        onClose={vi.fn()}
        onGenerate={vi.fn().mockResolvedValue(undefined)}
        isGenerating={false}
        generationStage={null}
        projectId="proj_1"
        assetId="med_1"
        initialMode="discovery"
      />
    );
    expect(apiClient.fetchCreativeStyles).not.toHaveBeenCalled();
    expect(screen.getByText('Creative Direction')).toBeInTheDocument();
  });

  it('filters Montage styles, searches creator keywords, and opens the style info guide with sample prompt', async () => {
    render(
      <GenerateShortModal
        isOpen={true}
        onClose={vi.fn()}
        onGenerate={vi.fn().mockResolvedValue(undefined)}
        isGenerating={false}
        generationStage={null}
        projectId="proj_1"
        assetId="med_1"
      />
    );

    expect(await screen.findByText('Multi-Clip Storytelling')).toBeInTheDocument();

    // Montage tab shows non-contiguous montage styles
    fireEvent.click(screen.getByRole('button', { name: 'Montage' }));
    expect(screen.getByText('Multi-Clip Storytelling')).toBeInTheDocument();

    // Creator keyword search matches style aliases
    fireEvent.change(screen.getByTestId('modal-style-search'), { target: { value: 'moody' } });
    expect(screen.getByText('Cinematic Mood Edit')).toBeInTheDocument();
    expect(screen.queryByText('Multi-Clip Storytelling')).not.toBeInTheDocument();

    // Info button opens details drawer with keywords and Try Sample Prompt action
    fireEvent.click(screen.getByTestId('style-info-btn-cinematic_mood'));
    expect(screen.getByTestId('style-info-drawer')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Try Sample Prompt' }));
    expect((screen.getByTestId('modal-prompt-textarea') as HTMLTextAreaElement).value).toContain(
      'dark cinematic mood montage'
    );
  });

  it('auto-shows conditional Avatar and Voice setup cards only when #14 or #13 is selected (ZE-13.1)', async () => {
    vi.mocked(apiClient.fetchCreativeStyles).mockResolvedValue([
      {
        id: 'multi_clip_storytelling',
        number: 1,
        name: 'Multi-Clip Storytelling',
        category: 'narrative',
        description: 'Story arc.',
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
        compatible_modifiers: [],
        implementation_phase: 'ZE-4.1',
        defaults: {} as any,
      },
      {
        id: 'ai_voice_commentary',
        number: 13,
        name: 'AI Voice Commentary',
        category: 'voice_ai',
        description: 'Narration voiceover.',
        can_be_primary: true,
        can_be_modifier: false,
        requires_music: false,
        requires_tts: true,
        requires_avatar: false,
        required_capabilities: [],
        optional_capabilities: [],
        required_analysis: [],
        incompatible_styles: [],
        user_options: [],
        compatible_modifiers: [],
        implementation_phase: 'ZE-7.1',
        defaults: {} as any,
      },
      {
        id: 'ai_avatar_presenter',
        number: 14,
        name: 'AI Avatar Presenter / Face Commentary',
        category: 'voice_ai',
        description: 'Corner presenter.',
        can_be_primary: true,
        can_be_modifier: false,
        requires_music: false,
        requires_tts: true,
        requires_avatar: true,
        required_capabilities: [],
        optional_capabilities: [],
        required_analysis: [],
        incompatible_styles: [],
        user_options: [],
        compatible_modifiers: [],
        implementation_phase: 'ZE-7.2',
        defaults: {} as any,
      },
    ]);

    render(
      <GenerateShortModal
        isOpen={true}
        onClose={vi.fn()}
        onGenerate={vi.fn().mockResolvedValue(undefined)}
        isGenerating={false}
        generationStage={null}
        projectId="proj_1"
        assetId="med_1"
      />
    );

    expect(await screen.findByText('Multi-Clip Storytelling')).toBeInTheDocument();
    expect(screen.queryByTestId('conditional-avatar-card')).not.toBeInTheDocument();
    expect(screen.queryByTestId('conditional-voice-card')).not.toBeInTheDocument();

    // Selecting #14 auto-shows the Avatar Presenter card
    fireEvent.click(screen.getByText('AI Avatar Presenter / Face Commentary'));
    expect(screen.getByTestId('conditional-avatar-card')).toBeInTheDocument();
    expect(screen.queryByTestId('conditional-voice-card')).not.toBeInTheDocument();
    expect(screen.getByTestId('conditional-presenter-select')).toBeInTheDocument();
    expect(screen.getByTestId('conditional-layout-select')).toBeInTheDocument();

    // Selecting #13 hides Avatar card and auto-shows Voice Commentary card
    fireEvent.click(screen.getByText('AI Voice Commentary'));
    expect(screen.queryByTestId('conditional-avatar-card')).not.toBeInTheDocument();
    expect(screen.getByTestId('conditional-voice-card')).toBeInTheDocument();

    // Selecting #1 hides both conditional cards again
    fireEvent.click(screen.getByText('Multi-Clip Storytelling'));
    expect(screen.queryByTestId('conditional-avatar-card')).not.toBeInTheDocument();
    expect(screen.queryByTestId('conditional-voice-card')).not.toBeInTheDocument();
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
