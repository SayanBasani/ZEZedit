import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { OfflineVoiceModelsCard } from '../features/settings/OfflineVoiceModelsCard';
import * as apiClient from '../services/apiClient';

vi.mock('../services/apiClient');

const READY_STATUS = {
  kokoro: {
    provider_id: 'kokoro_onnx',
    display_name: 'Kokoro-82M v1.0 (Offline Neural TTS)',
    license: 'Apache-2.0',
    requires_network: false,
    package_installed: true,
    weights_ready: true,
    ready: true,
    size_bytes: 353746785,
    estimated_download_mb: 337.0,
    weights_dir: 'D:/ZezEdit/storage/models/tts/kokoro',
    manifest: {},
    voice_count: 2,
    voices: [
      { voice_id: 'am_michael', display_name: 'Michael (Warm Male Narrator)', language: 'en-US', gender: 'male', provider_id: 'kokoro_onnx' },
      { voice_id: 'af_heart', display_name: 'Heart (Expressive Female Host)', language: 'en-US', gender: 'female', provider_id: 'kokoro_onnx' },
    ],
  },
  windows_sapi: { provider_id: 'windows_sapi', display_name: 'Windows SAPI', ready: true, quality_tier: 'standard_desktop', requires_network: false },
  whisper: { provider_id: 'faster_whisper', display_name: 'Faster-Whisper', ready: true, requires_network: false },
  ollama: { provider_id: 'ollama', display_name: 'Ollama', base_url: 'http://127.0.0.1:11434', online: true, models: ['qwen3-vl:4b-instruct'] },
};

describe('ZE-18.3 OfflineVoiceModelsCard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchOfflineVoiceModelsStatus).mockResolvedValue(READY_STATUS);
    vi.mocked(apiClient.verifyKokoroVoiceModel).mockResolvedValue({
      ok: true,
      ready: true,
      total_bytes: 353746785,
      weights_dir: 'D:/ZezEdit/storage/models/tts/kokoro',
      files: {},
    });
    vi.mocked(apiClient.deleteKokoroVoiceModel).mockResolvedValue({
      deleted: true,
      removed_files: ['kokoro-v1.0.onnx', 'voices-v1.0.bin'],
      freed_bytes: 353746785,
    });
    vi.mocked(apiClient.previewTtsVoice).mockResolvedValue('blob:http://localhost/fake-wav');
  });

  it('renders Kokoro ready state, verifies checksums, previews voice, and confirms delete', async () => {
    render(<OfflineVoiceModelsCard />);
    expect(await screen.findByText('Kokoro-82M Ready')).toBeInTheDocument();
    expect(screen.getByText('qwen3-vl:4b-instruct')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('kokoro-verify-btn'));
    await waitFor(() => expect(apiClient.verifyKokoroVoiceModel).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(/Checksums verified cleanly/i)).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('preview-voice-af_heart'));
    await waitFor(() =>
      expect(apiClient.previewTtsVoice).toHaveBeenCalledWith(
        expect.objectContaining({ voice_id: 'af_heart', provider_id: 'kokoro_onnx' })
      )
    );
    expect(await screen.findByTestId('kokoro-preview-audio')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('kokoro-delete-btn'));
    fireEvent.click(screen.getByTestId('kokoro-confirm-delete-btn'));
    await waitFor(() => expect(apiClient.deleteKokoroVoiceModel).toHaveBeenCalledTimes(1));
  });

  it('shows Download button when Kokoro weights are missing', async () => {
    vi.mocked(apiClient.fetchOfflineVoiceModelsStatus).mockResolvedValue({
      ...READY_STATUS,
      kokoro: { ...READY_STATUS.kokoro, weights_ready: false, ready: false, size_bytes: 0 },
    });
    render(<OfflineVoiceModelsCard />);
    expect(await screen.findByText('Weights Missing')).toBeInTheDocument();
    expect(screen.getByTestId('kokoro-download-btn')).toBeInTheDocument();
  });
});
