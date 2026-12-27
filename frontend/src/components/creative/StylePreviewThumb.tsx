import React from 'react';
import { Mic, Music, User } from 'lucide-react';
import { StyleSpec } from '../../types/creativeStudio';

const KNOWN_STYLE_THUMBS = new Set([
  'multi_clip_storytelling',
  'moment_highlight',
  'action_music_sync',
  'anime_cartoon_action',
  'character_edit',
  'velocity_edit',
  'cinematic_mood',
  'action_compilation',
  'beat_sync',
  'emotional_montage',
  'typography_based',
  'transcript_based',
  'ai_voice_commentary',
  'ai_avatar_presenter',
  'parallel_comparison',
  'transition_based',
  'sound_design',
  'music_driven_montage',
  'trailer_teaser',
  'comedy_meme',
  'educational_explainer',
  'sports_highlight',
  'gaming_montage',
  'travel_aesthetic',
  'custom_prompt_edit',
  'aura_sigma_freeze',
  'sfx_amv_flash',
  'vs_crossover_blur',
  'season_round_progression',
  'split_commentary_presenter',
  'meme_card_comedy',
  'twixtor_scenic_aesthetic',
  'two_phase_narrative_drop',
]);

/** Minimal editorial overlay label matching what a real creator preset actually produces */
const STYLE_OVERLAY_CUE: Partial<Record<string, string>> = {
  typography_based: 'Aa',
  transcript_based: '“Captions”',
  meme_card_comedy: 'TOP TEXT',
  vs_crossover_blur: 'VS',
  two_phase_narrative_drop: 'BUILD → DROP',
  aura_sigma_freeze: 'FREEZE',
  sfx_amv_flash: 'FLASH',
};

export interface StylePreviewThumbProps {
  style: Pick<StyleSpec, 'id' | 'number' | 'category' | 'requires_music' | 'requires_tts' | 'requires_avatar'>;
  active?: boolean;
  className?: string;
}

/**
 * CapCut / OpusClip / Frame.io style preview frame.
 * Renders real, dark-graded film-still JPEG thumbnails from /assets/styles/<id>.jpg
 * with quiet neutral chrome and zero rainbow CSS gradients.
 */
export const StylePreviewThumb: React.FC<StylePreviewThumbProps> = ({
  style,
  active = false,
  className = '',
}) => {
  const thumbSrc = KNOWN_STYLE_THUMBS.has(style.id)
    ? `/assets/styles/${style.id}.jpg`
    : '/assets/styles/cinematic_mood.jpg';
  const overlayCue = STYLE_OVERLAY_CUE[style.id];

  return (
    <div
      className={`relative aspect-video w-full rounded-lg overflow-hidden bg-zinc-950 border transition-colors ${
        active ? 'border-indigo-500' : 'border-border'
      } ${className}`}
      aria-hidden="true"
    >
      <img
        src={thumbSrc}
        alt=""
        loading="lazy"
        className="w-full h-full object-cover"
      />

      {/* Subtle neutral scrim for legible quiet stamps */}
      <div className="absolute inset-0 bg-gradient-to-t from-black/70 via-transparent to-black/25 pointer-events-none" />

      {/* Center editorial preview cue only on typography/split styles */}
      {overlayCue && (
        <span className="absolute inset-0 flex items-center justify-center pointer-events-none">
          <span
            className={`font-semibold tracking-tight text-white drop-shadow-[0_1px_6px_rgba(0,0,0,0.9)] ${
              overlayCue === 'Aa' ? 'text-xl' : 'text-[11px] font-mono tracking-wider px-1.5 py-0.5 rounded bg-black/55'
            }`}
          >
            {overlayCue}
          </span>
        </span>
      )}

      {/* Quiet style index */}
      <span className="absolute top-1.5 left-1.5 px-1.5 py-0.5 rounded bg-black/65 font-mono tabular-nums text-[10px] text-white/90">
        {String(style.number).padStart(2, '0')}
      </span>

      {/* Quiet capability dots/glyphs (single muted white role, zero rainbow icons) */}
      {(style.requires_music || style.requires_tts || style.requires_avatar) && (
        <div className="absolute bottom-1.5 right-1.5 flex items-center gap-1 px-1.5 py-0.5 rounded bg-black/65 text-white/85">
          {style.requires_music && <Music className="w-2.5 h-2.5" />}
          {style.requires_tts && <Mic className="w-2.5 h-2.5" />}
          {style.requires_avatar && <User className="w-2.5 h-2.5" />}
        </div>
      )}
    </div>
  );
};

/** Compact visual aspect ratio frame icon for 9:16, 1:1, 16:9 pickers */
export const AspectMiniFrame: React.FC<{ ratio: '9:16' | '1:1' | '16:9'; className?: string }> = ({
  ratio,
  className = '',
}) => {
  const size =
    ratio === '9:16' ? 'w-2.5 h-3.5' : ratio === '1:1' ? 'w-3 h-3' : 'w-4 h-2.5';
  return (
    <span
      aria-hidden="true"
      className={`inline-block rounded-[2px] border-[1.5px] border-current shrink-0 ${size} ${className}`}
    />
  );
};

/** Compact visual presenter placement diagram for pip_br/bl/tr/tl & split layouts */
export const LayoutMiniDiagram: React.FC<{ layout: string }> = ({ layout }) => {
  if (layout === 'split_50_50') {
    return (
      <span aria-hidden="true" className="inline-flex flex-col w-4 h-5 rounded-[2px] border border-current overflow-hidden shrink-0">
        <span className="flex-1 bg-current opacity-15" />
        <span className="flex-1 bg-current opacity-65 border-t border-current" />
      </span>
    );
  }
  if (layout === 'side_by_side') {
    return (
      <span aria-hidden="true" className="inline-flex w-5 h-3.5 rounded-[2px] border border-current overflow-hidden shrink-0">
        <span className="flex-1 bg-current opacity-15" />
        <span className="flex-1 bg-current opacity-65 border-l border-current" />
      </span>
    );
  }
  if (layout === 'fullscreen' || layout === 'fullscreen_intro') {
    return (
      <span aria-hidden="true" className="inline-block w-4 h-5 rounded-[2px] border border-current bg-current/55 shrink-0" />
    );
  }
  const pos =
    layout === 'pip_bl'
      ? 'bottom-0.5 left-0.5'
      : layout === 'pip_tr'
      ? 'top-0.5 right-0.5'
      : layout === 'pip_tl'
      ? 'top-0.5 left-0.5'
      : 'bottom-0.5 right-0.5';
  return (
    <span aria-hidden="true" className="relative inline-block w-4 h-5 rounded-[2px] border border-current bg-current/10 shrink-0">
      <span className={`absolute w-1.5 h-1.5 rounded-[1px] bg-current opacity-85 ${pos}`} />
    </span>
  );
};
