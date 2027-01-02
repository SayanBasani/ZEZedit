import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { VoiceStudioView } from '../legacy_archive/voiceStudio/VoiceStudioView';
import { MediaAssetItem } from '../types/projects';
import {
  AudioInspectionResponse,
  VoiceJobResponse,
  VoiceProviderInfo,
} from '../types/voiceStudio';

describe('Phase 8: ZEZ Voice Studio UI Foundation', () => {
  it('renders audio inspection, unsupported provider gate, authorization safeguard, disabled button, and output', () => {
    const providers: VoiceProviderInfo[] = [
      {
        provider_id: 'rvc_v2',
        model_id: 'RVC-Project/RVC-v2',
        display_name: 'RVC v2 Voice Conversion',
        capability: 'voice_conversion',
        description: 'Voice conversion',
        license_name: 'MIT',
        required_env: 'voice-studio',
        required_python: '>=3.10,<3.13',
        min_vram_gb: 4,
        estimated_weights_gb: 1.5,
        expected_weight_files: ['hubert_base.pt'],
        weights_installed: false,
        env_ready: false,
        hardware_compatible: false,
        availability_status: 'unsupported_hardware',
        availability_reason: 'Requires NVIDIA CUDA GPU with >= 4.0 GB VRAM.',
        experimental: false,
      },
    ];

    const assets: MediaAssetItem[] = [
      {
        id: 'm1',
        project_id: 'p1',
        original_filename: 'speaker.mp4',
        storage_path: 'speaker.mp4',
        is_external: false,
        media_type: 'video',
        mime_type: 'video/mp4',
        duration_seconds: 10.0,
        width: 1280,
        height: 720,
        fps: 30,
        video_codec: 'h264',
        audio_codec: 'aac',
        availability_status: 'present',
        proxy_reference_path: null,
        thumbnail_reference_path: null,
        proxy_status: 'none',
        metadata_status: 'ready',
        metadata: {},
        file_size_bytes: 512000,
        created_at: '2026-12-03T12:00:00Z',
        updated_at: '2026-12-03T12:00:00Z',
      },
    ];

    const inspection: AudioInspectionResponse = {
      source_asset_id: 'm1',
      media_type: 'video',
      has_audio: true,
      audio_stream_count: 1,
      codec: 'aac',
      sample_rate: 44100,
      channels: 2,
      duration_seconds: 10.0,
      silence_segments_count: 1,
      max_volume_db: -2.0,
      mean_volume_db: -18.5,
      clipping_detected: false,
      low_volume_detected: false,
      warnings: [],
    };

    const jobs: VoiceJobResponse[] = [
      {
        id: 'vs_done_1',
        project_id: 'p1',
        source_asset_id: 'm1',
        output_asset_id: 'med_vs_1',
        output_export_id: 'exp_vs_1',
        provider_id: 'rvc_v2',
        model_id: 'RVC-Project/RVC-v2',
        model_version: '1.0',
        mode: 'preview',
        selected_speaker_label: 'speaker_0',
        authorization_confirmed: true,
        authorization_statement: 'Owner',
        audio_metadata: {},
        processing_plan: {},
        mix_config: {},
        validation_report: { validated: true },
        status: 'completed',
        progress_pct: 100,
        current_stage: 'completed',
        cancel_requested: false,
        created_at: '2026-12-03T12:00:00Z',
        updated_at: '2026-12-03T12:01:00Z',
      },
    ];

    render(
      <VoiceStudioView
        initialProviders={providers}
        initialAssets={assets}
        initialInspection={inspection}
        initialJobs={jobs}
      />
    );

    expect(screen.getByText(/44100 Hz/i)).toBeInTheDocument();
    expect(screen.getByText('unsupported_hardware')).toBeInTheDocument();
    expect(screen.getByText(/Voice Transformation Authorization Safeguard/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Start Voice Studio Job/i })).toBeDisabled();
    expect(screen.getByText(/Registered output asset \(med_vs_1\)/i)).toBeInTheDocument();
  });
});
