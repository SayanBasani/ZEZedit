import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AVATAR_3D_PRESETS, Avatar3DPickerCard } from '../features/avatar3d';

describe('ZE-21.1 Modular 3D Avatar Engine UI', () => {
  it('renders 3D character picker, mood selector, silent observer toggle, and safe WebGL fallback preview', async () => {
    const onSelectPreset = vi.fn();
    const onChangeMood = vi.fn();
    const onToggleSilent = vi.fn();

    render(
      <Avatar3DPickerCard
        selectedPresetId={AVATAR_3D_PRESETS[0].preset_id}
        onSelectPreset={onSelectPreset}
        mood="neutral"
        onChangeMood={onChangeMood}
        silentObserver={false}
        onToggleSilentObserver={onToggleSilent}
      />
    );

    expect(screen.getByTestId('avatar-3d-picker-card')).toBeInTheDocument();
    expect(screen.getByText('Removable Plug-in')).toBeInTheDocument();

    fireEvent.change(screen.getByTestId('avatar-3d-preset-select'), {
      target: { value: 'aria_3d' },
    });
    expect(onSelectPreset).toHaveBeenCalledWith('aria_3d');

    fireEvent.change(screen.getByTestId('avatar-3d-mood-select'), {
      target: { value: 'excited' },
    });
    expect(onChangeMood).toHaveBeenCalledWith('excited');

    fireEvent.click(screen.getByTestId('avatar-3d-silent-observer-toggle'));
    expect(onToggleSilent).toHaveBeenCalledWith(true);

    // Toggling Live 3D Preview in headless jsdom lazy-loads Avatar3DPreviewStage and displays the WebGL fallback (zero crash)
    fireEvent.click(screen.getByRole('button', { name: /Live 3D Preview/i }));
    expect(await screen.findByTestId('avatar-3d-fallback')).toBeInTheDocument();
  });
});
