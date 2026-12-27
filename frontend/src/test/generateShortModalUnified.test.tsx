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
    vi.mocked(apiClient.fetchMusicHooks).mockResolvedValue([]);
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

  it('supports 3-mode generation music toggle (No Song / Auto-Attach / Specific Track + Hook) (ZE-16.5)', async () => {
    vi.mocked(apiClient.fetchProjectMusicTracks).mockResolvedValue([
      {
        id: 'mus_1',
        project_id: 'proj_1',
        media_asset_id: 'med_a1',
        title: 'Phonk Boss',
        source_type: 'upload',
        rights_note: '',
        duration_seconds: 18,
        mood_tags: ['action'],
        created_at: '2026-12-26T00:00:00Z',
      },
    ]);
    vi.mocked(apiClient.fetchMusicHooks).mockResolvedValue([
      {
        id: 'hk_pin',
        music_track_id: 'mus_1',
        source: 'manual',
        label: 'Boss Drop',
        start_time: 4.0,
        end_time: 9.0,
        duration: 5.0,
        is_pinned: true,
        created_at: '2026-12-26T00:00:00Z',
        updated_at: '2026-12-26T00:00:00Z',
      },
    ]);

    const onGenerate = vi.fn().mockResolvedValue(undefined);
    render(
      <GenerateShortModal
        isOpen={true}
        onClose={vi.fn()}
        onGenerate={onGenerate}
        isGenerating={false}
        generationStage={null}
        projectId="proj_1"
        assetId="med_1"
      />
    );

    expect(await screen.findByText('Multi-Clip Storytelling')).toBeInTheDocument();
    expect(screen.getByTestId('music-mode-selector')).toBeInTheDocument();

    // Switch to Specific Track without picking one -> inline validation blocks submit
    fireEvent.click(screen.getByTestId('music-mode-specific'));
    fireEvent.click(screen.getByRole('button', { name: 'Generate Styled Short' }));
    expect(screen.getByText(/Select a specific music track/i)).toBeInTheDocument();
    expect(onGenerate).not.toHaveBeenCalled();

    // Switch to Auto-Attach Best Song -> submits cleanly with musicMode: 'auto'
    fireEvent.click(screen.getByTestId('music-mode-auto'));
    fireEvent.click(screen.getByRole('button', { name: 'Generate Styled Short' }));

    await waitFor(() => {
      expect(onGenerate).toHaveBeenCalledWith(
        expect.objectContaining({
          generationMode: 'creative_style',
          musicMode: 'auto',
          musicTrackId: undefined,
        })
      );
    });
  });

  it('allows toggling AI Avatar Presenter ON/OFF cleanly and forwards avatarEnabled=false (ZE-17.3)', async () => {
    vi.mocked(apiClient.fetchCreativeStyles).mockResolvedValue([
      {
        id: 'split_commentary_presenter',
        number: 30,
        name: '50/50 Split B-Roll + Presenter',
        category: 'voice_ai',
        description: 'Top B-roll with bottom presenter or voiceover-only.',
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
        implementation_phase: 'ZE-15.4',
        defaults: {} as any,
      },
    ]);

    const onGenerate = vi.fn().mockResolvedValue(undefined);
    render(
      <GenerateShortModal
        isOpen={true}
        onClose={vi.fn()}
        onGenerate={onGenerate}
        isGenerating={false}
        generationStage={null}
        projectId="proj_1"
        assetId="med_1"
      />
    );

    expect(await screen.findByText('50/50 Split B-Roll + Presenter')).toBeInTheDocument();
    fireEvent.click(screen.getByText('50/50 Split B-Roll + Presenter'));
    expect(screen.getByTestId('conditional-avatar-card')).toBeInTheDocument();
    expect(screen.getByTestId('conditional-presenter-select')).toBeInTheDocument();

    // Toggle AI Avatar OFF
    fireEvent.click(screen.getByTestId('toggle-avatar-enabled'));
    expect(screen.getByTestId('avatar-disabled-notice')).toBeInTheDocument();
    expect(screen.queryByTestId('conditional-presenter-select')).not.toBeInTheDocument();
    expect(screen.getByPlaceholderText(/Leave blank to auto-generate commentary script/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Generate Styled Short' }));
    await waitFor(() => {
      expect(onGenerate).toHaveBeenCalledWith(
        expect.objectContaining({
          generationMode: 'creative_style',
          primaryStyleId: 'split_commentary_presenter',
          avatarEnabled: false,
          subtitlesEnabled: false,
        })
      );
    });
  });

  it('supports custom batch count from 1 to 100 with clamping and overlap badge (ZE-17.4)', async () => {
    const onGenerate = vi.fn().mockResolvedValue(undefined);
    render(
      <GenerateShortModal
        isOpen={true}
        onClose={vi.fn()}
        onGenerate={onGenerate}
        isGenerating={false}
        generationStage={null}
        projectId="proj_1"
        assetId="med_1"
      />
    );

    expect(await screen.findByText('Multi-Clip Storytelling')).toBeInTheDocument();
    const countInput = screen.getByTestId('style-output-count-input') as HTMLInputElement;
    expect(countInput.value).toBe('1');
    expect(screen.queryByTestId('diversity-gate-badge')).not.toBeInTheDocument();

    // Clamp > 100 to 100
    fireEvent.change(countInput, { target: { value: '150' } });
    expect(countInput.value).toBe('100');
    expect(screen.getByTestId('diversity-gate-badge')).toHaveTextContent('≤60% overlap');

    // Custom value 25 forwards cleanly
    fireEvent.change(countInput, { target: { value: '25' } });
    expect(countInput.value).toBe('25');

    fireEvent.click(screen.getByRole('button', { name: 'Generate Styled Short' }));
    await waitFor(() => {
      expect(onGenerate).toHaveBeenCalledWith(
        expect.objectContaining({
          generationMode: 'creative_style',
          outputCount: 25,
        })
      );
    });
  });

  it('shows custom presenter photo preview, explicit host mode pill, and inline Delete Photo confirmation (ZE-19.1)', async () => {
    vi.mocked(apiClient.fetchCreativeStyles).mockResolvedValue([
      {
        id: 'split_commentary_presenter',
        number: 30,
        name: '50/50 Split B-Roll + Presenter',
        category: 'voice_ai',
        description: 'B-roll with presenter overlay.',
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
        implementation_phase: 'ZE-15.4',
        defaults: {} as any,
      },
    ]);
    vi.mocked(apiClient.fetchPresenterProfiles).mockResolvedValue([
      {
        id: 'prs_trial_1',
        project_id: 'proj_1',
        name: 'my_face_trial',
        source_type: 'reference_photo',
        provider_id: 'cpu_photo_rig',
        has_reference_image: true,
        reference_image_url: '/api/v1/voice-studio/presenters/prs_trial_1/reference-image',
        reference_image_sha256: 'b7b88c73100fab64',
        expression_pack: {},
        default_layout: 'pip_br',
        consent_confirmed: true,
        is_locked: true,
        created_at: '2026-12-27T00:00:00Z',
        updated_at: '2026-12-27T00:00:00Z',
      },
    ]);
    vi.mocked(apiClient.getPresenterReferenceImageUrl).mockReturnValue(
      '/api/v1/voice-studio/presenters/prs_trial_1/reference-image'
    );
    vi.mocked(apiClient.deletePresenterProfile).mockResolvedValue({
      deleted: true,
      id: 'prs_trial_1',
    });

    const onGenerate = vi.fn().mockResolvedValue(undefined);
    render(
      <GenerateShortModal
        isOpen={true}
        onClose={vi.fn()}
        onGenerate={onGenerate}
        isGenerating={false}
        generationStage={null}
        projectId="proj_1"
        assetId="med_1"
      />
    );

    expect(await screen.findByText('50/50 Split B-Roll + Presenter')).toBeInTheDocument();
    fireEvent.click(screen.getByText('50/50 Split B-Roll + Presenter'));

    // Defaults cleanly to Built-in 2D Host even when a saved custom photo exists
    expect(await screen.findByTestId('presenter-active-mode-pill')).toHaveTextContent(
      'Using Built-in 2D Host'
    );
    expect(screen.queryByTestId('presenter-photo-preview')).not.toBeInTheDocument();

    // Selecting the custom photo shows thumbnail preview + updated mode pill
    fireEvent.change(screen.getByTestId('conditional-profile-select'), {
      target: { value: 'prs_trial_1' },
    });
    expect(screen.getByTestId('presenter-active-mode-pill')).toHaveTextContent(
      'Using Custom Photo: my_face_trial'
    );
    const img = screen.getByTestId('presenter-photo-preview') as HTMLImageElement;
    expect(img.getAttribute('src')).toBe('/api/v1/voice-studio/presenters/prs_trial_1/reference-image');

    // Inline delete confirmation removes profile & switches back to Built-in 2D Host
    fireEvent.click(screen.getByRole('button', { name: 'Delete Photo' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm Delete' }));

    await waitFor(() => {
      expect(apiClient.deletePresenterProfile).toHaveBeenCalledWith('prs_trial_1');
    });
    expect(screen.queryByTestId('presenter-photo-preview')).not.toBeInTheDocument();
  });

  it('displays explicit Male/Female and Kokoro Neural vs SAPI Fallback labels in Presenter host dropdown (ZE-19.2)', async () => {
    vi.mocked(apiClient.fetchCreativeStyles).mockResolvedValue([
      {
        id: 'split_commentary_presenter',
        number: 30,
        name: '50/50 Split B-Roll + Presenter',
        category: 'voice_ai',
        description: 'B-roll with presenter overlay.',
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
        implementation_phase: 'ZE-15.4',
        defaults: {} as any,
      },
    ]);
    vi.mocked(apiClient.fetchPresenterPresets).mockResolvedValue([
      { presenter_id: 'alex_studio', name: 'Alex', role: 'Studio Host', gender: 'male' },
      { presenter_id: 'maya_creator', name: 'Maya', role: 'Tech & Explainer', gender: 'female' },
    ]);
    vi.mocked(apiClient.fetchOfflineVoiceModelsStatus).mockResolvedValue({
      kokoro: { ready: true, package_installed: true, weights_ready: true, voice_count: 13 } as any,
      windows_sapi: { ready: true, voice_count: 2 } as any,
      whisper: { ready: true } as any,
      ollama: { reachable: true } as any,
    });

    render(
      <GenerateShortModal
        isOpen={true}
        onClose={vi.fn()}
        onGenerate={vi.fn()}
        isGenerating={false}
        generationStage={null}
        projectId="proj_1"
        assetId="med_1"
      />
    );

    expect(await screen.findByText('50/50 Split B-Roll + Presenter')).toBeInTheDocument();
    fireEvent.click(screen.getByText('50/50 Split B-Roll + Presenter'));

    expect(await screen.findByTestId('voice-engine-status-pill')).toHaveTextContent('Kokoro Neural');
    const select = screen.getByTestId('conditional-presenter-select');
    const optionTexts = Array.from(select.querySelectorAll('option')).map((o) => o.textContent);
    expect(optionTexts).toEqual([
      'Alex — Male · Kokoro Neural',
      'Maya — Female · Kokoro Neural',
    ]);
  });

  it('ZE-24.5: previews the matched voice right inside the GenerateShortModal', async () => {
    vi.mocked(apiClient.fetchCreativeStyles).mockResolvedValue([
      {
        id: 'split_commentary_presenter',
        number: 30,
        name: '50/50 Split B-Roll + Presenter',
        category: 'voice_ai',
        description: 'Presenter commentary over B-roll.',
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
        implementation_phase: 'ZE-15.4',
        defaults: {} as any,
      },
    ]);
    vi.mocked(apiClient.fetchPresenterPresets).mockResolvedValue([
      { presenter_id: 'alex_studio', name: 'Alex', role: 'Studio Host', gender: 'male' },
      { presenter_id: 'maya_creator', name: 'Maya', role: 'Tech & Explainer', gender: 'female' },
    ]);
    vi.mocked(apiClient.fetchOfflineVoiceModelsStatus).mockResolvedValue({
      kokoro: { ready: true, package_installed: true, weights_ready: true, voice_count: 13 } as any,
      windows_sapi: { ready: true, voice_count: 2 } as any,
      whisper: { ready: true } as any,
      ollama: { reachable: true } as any,
    });
    vi.mocked(apiClient.previewTtsVoice).mockResolvedValue('blob:http://localhost/voice-preview.wav');

    render(
      <GenerateShortModal
        isOpen={true}
        onClose={vi.fn()}
        onGenerate={vi.fn()}
        isGenerating={false}
        generationStage={null}
        projectId="proj_1"
        assetId="med_1"
      />
    );

    fireEvent.click(await screen.findByText('50/50 Split B-Roll + Presenter'));
    fireEvent.change(await screen.findByTestId('modal-voice-language-select'), {
      target: { value: 'en' },
    });
    fireEvent.change(await screen.findByTestId('conditional-presenter-select'), {
      target: { value: 'maya_creator' },
    });

    const previewBtn = await screen.findByTestId('modal-preview-voice-btn');
    fireEvent.click(previewBtn);

    await waitFor(() => {
      expect(apiClient.previewTtsVoice).toHaveBeenCalledWith(
        expect.objectContaining({
          provider_id: 'kokoro_onnx',
          voice_id: 'af_heart',
          delivery_style: 'storytelling',
        })
      );
      expect(screen.getByTestId('modal-voice-preview-audio')).toBeInTheDocument();
    });
  });

  it('Option A: exposes all 17 Hindi & English Kokoro voices in GenerateShortModal and forwards selected voice_id', async () => {
    const onGenerate = vi.fn().mockResolvedValue(undefined);
    vi.mocked(apiClient.fetchCreativeStyles).mockResolvedValue([
      {
        id: 'split_commentary_presenter',
        number: 30,
        name: '50/50 Split B-Roll + Presenter',
        category: 'voice_ai',
        description: 'Presenter commentary over B-roll.',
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
        implementation_phase: 'ZE-15.4',
        defaults: {} as any,
      },
    ]);
    vi.mocked(apiClient.fetchPresenterPresets).mockResolvedValue([
      { presenter_id: 'alex_studio', name: 'Alex', role: 'Studio Host', gender: 'male' },
    ]);
    vi.mocked(apiClient.fetchOfflineVoiceModelsStatus).mockResolvedValue({
      kokoro: { ready: true, package_installed: true, weights_ready: true, voice_count: 17, voices: [] } as any,
      windows_sapi: { ready: true, voice_count: 2 } as any,
      whisper: { ready: true } as any,
      ollama: { reachable: true } as any,
    });
    vi.mocked(apiClient.previewTtsVoice).mockResolvedValue('blob:http://localhost/alpha-hi.wav');

    render(
      <GenerateShortModal
        isOpen={true}
        onClose={vi.fn()}
        onGenerate={onGenerate}
        isGenerating={false}
        generationStage={null}
        projectId="proj_1"
        assetId="med_1"
      />
    );

    fireEvent.click(await screen.findByText('50/50 Split B-Roll + Presenter'));
    const langSelect = await screen.findByTestId('modal-voice-language-select');
    expect((langSelect as HTMLSelectElement).value).toBe('hi');

    const voiceSelect = await screen.findByTestId('modal-voice-select');
    // Default Hindi mode: 1 auto-match + 2 Hindi female + 2 Hindi male = 5 options
    expect(voiceSelect.querySelectorAll('option').length).toBe(5);

    // Switch to All Languages: 1 auto-match + 4 Hindi + 13 English = 18 options
    fireEvent.change(langSelect, { target: { value: 'all' } });
    expect(voiceSelect.querySelectorAll('option').length).toBe(18);

    fireEvent.change(voiceSelect, { target: { value: 'hf_alpha' } });
    fireEvent.click(screen.getByTestId('modal-preview-voice-btn'));

    await waitFor(() => {
      expect(apiClient.previewTtsVoice).toHaveBeenCalledWith(
        expect.objectContaining({
          provider_id: 'kokoro_onnx',
          voice_id: 'hf_alpha',
          text: expect.stringContaining('नमस्ते'),
        })
      );
    });

    fireEvent.click(screen.getByRole('button', { name: 'Generate Styled Short' }));
    await waitFor(() => {
      expect(onGenerate).toHaveBeenCalledWith(
        expect.objectContaining({
          ttsVoiceId: 'hf_alpha',
        })
      );
    });
  });

  it('Edge Neural Hindi: shows HD Hindi & Hinglish voices first when edge_tts is ready and forwards ttsProviderId', async () => {
    const onGenerate = vi.fn().mockResolvedValue(undefined);
    vi.mocked(apiClient.fetchCreativeStyles).mockResolvedValue([
      {
        id: 'split_commentary_presenter',
        number: 30,
        name: '50/50 Split B-Roll + Presenter',
        category: 'voice_ai',
        description: 'Presenter commentary over B-roll.',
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
        implementation_phase: 'ZE-15.4',
        defaults: {} as any,
      },
    ]);
    vi.mocked(apiClient.fetchPresenterPresets).mockResolvedValue([
      { presenter_id: 'maya_creator', name: 'Maya', role: 'Tech & Explainer', gender: 'female' },
    ]);
    vi.mocked(apiClient.fetchOfflineVoiceModelsStatus).mockResolvedValue({
      kokoro: { ready: true, package_installed: true, weights_ready: true, voice_count: 17, voices: [] } as any,
      edge_tts: { ready: true, provider_id: 'edge_tts', display_name: 'Edge Neural', requires_network: true, voice_count: 10, voices: [] },
      windows_sapi: { ready: true, voice_count: 2 } as any,
      whisper: { ready: true } as any,
      ollama: { reachable: true } as any,
    });
    vi.mocked(apiClient.previewTtsVoice).mockResolvedValue('blob:http://localhost/swara-hi.wav');

    render(
      <GenerateShortModal
        isOpen={true}
        onClose={vi.fn()}
        onGenerate={onGenerate}
        isGenerating={false}
        generationStage={null}
        projectId="proj_1"
        assetId="med_1"
      />
    );

    fireEvent.click(await screen.findByText('50/50 Split B-Roll + Presenter'));
    const voiceSelect = await screen.findByTestId('modal-voice-select');
    // Default Hindi with Edge ready: 1 auto-match + 7 HD Hindi/Multilingual + 4 Offline Kokoro Hindi = 12 options
    expect(voiceSelect.querySelectorAll('option').length).toBe(12);

    fireEvent.change(voiceSelect, { target: { value: 'hi-IN-MadhurNeural' } });
    fireEvent.click(screen.getByTestId('modal-preview-voice-btn'));

    await waitFor(() => {
      expect(apiClient.previewTtsVoice).toHaveBeenCalledWith(
        expect.objectContaining({
          provider_id: 'edge_tts',
          voice_id: 'hi-IN-MadhurNeural',
          text: expect.stringContaining('नमस्ते'),
        })
      );
    });

    fireEvent.click(screen.getByRole('button', { name: 'Generate Styled Short' }));
    await waitFor(() => {
      expect(onGenerate).toHaveBeenCalledWith(
        expect.objectContaining({
          ttsProviderId: 'edge_tts',
          ttsVoiceId: 'hi-IN-MadhurNeural',
        })
      );
    });
  });
});
