import { CreativeEditingPlan, StyleCategory } from '../types/creativeStudio';

export const CATEGORY_TABS: Array<{ id: 'all' | StyleCategory; label: string }> = [
  { id: 'all', label: 'All (25)' },
  { id: 'narrative', label: 'Narrative' },
  { id: 'highlight', label: 'Highlight' },
  { id: 'action', label: 'Action' },
  { id: 'character', label: 'Character' },
  { id: 'visual', label: 'Visual' },
  { id: 'music', label: 'Music' },
  { id: 'dialogue', label: 'Dialogue' },
  { id: 'voice_ai', label: 'Voice & Avatar' },
  { id: 'content', label: 'Content' },
  { id: 'custom', label: 'Prompt' },
];

export const CATEGORY_DOT_COLORS: Record<StyleCategory, string> = {
  narrative: 'bg-sky-400',
  highlight: 'bg-amber-400',
  action: 'bg-rose-400',
  character: 'bg-indigo-400',
  visual: 'bg-cyan-400',
  music: 'bg-emerald-400',
  dialogue: 'bg-teal-400',
  voice_ai: 'bg-blue-400',
  content: 'bg-lime-400',
  custom: 'bg-indigo-300',
};

export const STORY_THEMES = [
  'character_journey',
  'friendship',
  'betrayal',
  'revenge',
  'sacrifice',
  'victory',
  'failure',
  'dramatic_decision',
  'mystery',
  'transformation',
];

export const CHARACTER_THEMES = [
  'powerful',
  'hero',
  'villain',
  'transformation',
  'emotional_journey',
  'best_action',
  'introduction',
  'vs_opponent',
  'personality',
];

export const EMOTIONAL_THEMES = [
  'sadness',
  'friendship',
  'love',
  'loss',
  'hope',
  'revenge',
  'loneliness',
  'sacrifice',
  'determination',
  'triumph',
  'memories',
  'nostalgia',
  'fear',
  'suspense',
];

export const HIGHLIGHT_CATEGORIES = [
  'best_overall',
  'exciting',
  'funny',
  'emotional',
  'dramatic',
  'surprising',
  'informative',
  'dialogue',
  'visually_impressive',
];

export const MOOD_PRESETS = [
  'dark_cinematic',
  'warm_cinematic',
  'cool_cinematic',
  'moody',
  'dreamy',
  'dramatic',
  'suspenseful',
  'nostalgic',
  'romantic',
  'epic',
  'minimal',
  'vintage',
  'futuristic',
  'documentary',
  'atmospheric',
];

export const CANVAS_PRESETS: Record<
  '9:16' | '1:1' | '16:9',
  { w: number; h: number; preset: string; label: string }
> = {
  '9:16': { w: 720, h: 1280, preset: 'shorts_reels_9_16', label: '9:16 Portrait' },
  '1:1': { w: 1080, h: 1080, preset: 'square_1_1', label: '1:1 Square' },
  '16:9': { w: 1280, h: 720, preset: 'landscape_16_9', label: '16:9 Landscape' },
};

export function fmtSecondsTenths(sec: number): string {
  const s = Math.max(0, sec);
  const mins = Math.floor(s / 60);
  const rem = (s % 60).toFixed(1).padStart(4, '0');
  return mins > 0 ? `${mins}:${rem}` : `${rem}s`;
}

export function buildCssColorFilter(plan?: CreativeEditingPlan | null): string | undefined {
  const c = plan?.style?.color;
  if (!c) return undefined;
  const parts: string[] = [];
  if (Math.abs(c.brightness) > 0.01) parts.push(`brightness(${(1 + c.brightness).toFixed(2)})`);
  if (Math.abs(c.contrast - 1.0) > 0.01) parts.push(`contrast(${c.contrast.toFixed(2)})`);
  if (c.is_grayscale) parts.push('grayscale(1)');
  else if (Math.abs(c.saturation - 1.0) > 0.01) parts.push(`saturate(${c.saturation.toFixed(2)})`);
  if (c.blur > 0.1) parts.push(`blur(${Math.min(4, c.blur).toFixed(1)}px)`);
  return parts.length > 0 ? parts.join(' ') : undefined;
}
