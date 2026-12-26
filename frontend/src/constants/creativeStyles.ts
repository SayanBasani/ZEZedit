import { CreativeEditingPlan, StyleCategory, StyleSpec } from '../types/creativeStudio';

export type StyleFilterId = 'all' | 'montage' | StyleCategory;

export interface StyleCreatorInfo {
  isMontage: boolean;
  shortTag: string;
  editType: string;
  bestFor: string;
  keywords: string[];
  samplePrompt: string;
}

export const CATEGORY_TABS: Array<{ id: StyleFilterId; label: string }> = [
  { id: 'all', label: 'All (25)' },
  { id: 'montage', label: 'Montage' },
  { id: 'action', label: 'Action' },
  { id: 'music', label: 'Music' },
  { id: 'narrative', label: 'Narrative' },
  { id: 'character', label: 'Character' },
  { id: 'visual', label: 'Visual' },
  { id: 'voice_ai', label: 'Voice & Avatar' },
  { id: 'content', label: 'Content' },
  { id: 'dialogue', label: 'Dialogue' },
  { id: 'highlight', label: 'Highlight' },
  { id: 'custom', label: 'Prompt' },
];

export const STYLE_CREATOR_GUIDE: Record<string, StyleCreatorInfo> = {
  multi_clip_storytelling: {
    isMontage: true,
    shortTag: 'Story Arc',
    editType: 'Non-contiguous story montage',
    bestFor: 'Movie/anime recaps, character journeys, plot turning points',
    keywords: ['story', 'recap', 'arc', 'journey', 'movie', 'episode', 'montage'],
    samplePrompt: '45s dramatic story montage following the main turning points with smooth fades and no subtitles',
  },
  moment_highlight: {
    isMontage: false,
    shortTag: 'Single Clip',
    editType: 'Single continuous scene',
    bestFor: 'One standout funny, emotional, or viral moment kept intact',
    keywords: ['single', 'continuous', 'clip', 'highlight', 'best moment', 'viral'],
    samplePrompt: '30s best single continuous highlight moment with natural audio',
  },
  action_music_sync: {
    isMontage: true,
    shortTag: 'Phonk / Beat Fight',
    editType: 'Non-contiguous beat-synced montage',
    bestFor: 'Fights, stunts, aggressive action cuts hit on music drops',
    keywords: ['phonk', 'fight', 'action', 'beat drop', 'amv', 'hardstyle', 'montage', 'combat', 'reels'],
    samplePrompt: '25s high-energy action fight montage synced to music drops with fast cuts and crisp contrast',
  },
  anime_cartoon_action: {
    isMontage: true,
    shortTag: 'AMV / Anime Fight',
    editType: 'Non-contiguous animated montage',
    bestFor: 'Anime/cartoon fights, transformations, power-ups, flash cuts',
    keywords: ['amv', 'anime', 'cartoon', 'fight', 'sakuga', 'flash cut', 'transformation', 'phonk', 'montage'],
    samplePrompt: '25s anime AMV fight montage with flash cuts on beats, high contrast, and no subtitles',
  },
  character_edit: {
    isMontage: true,
    shortTag: 'Sigma / Aura / Fan',
    editType: 'Non-contiguous character montage',
    bestFor: 'Cool looks, badass entrances, aura/sigma edits, fan cams of one person',
    keywords: ['sigma', 'aura', 'attitude', 'swag', 'fancam', 'character', 'hero', 'villain', 'cool', 'tribute', 'montage'],
    samplePrompt: '25s moody attitude character edit highlighting cool looks and dominant moments with sharp contrast',
  },
  velocity_edit: {
    isMontage: true,
    shortTag: 'Speed Ramp / Twixtor',
    editType: 'Non-contiguous velocity montage',
    bestFor: 'Smooth slow-mo to fast whip ramps synced to motion and beats',
    keywords: ['velocity', 'twixtor', 'slow mo', 'speed ramp', 'smooth', 'reels', 'tiktok', 'montage'],
    samplePrompt: '20s velocity edit with slow-motion to fast speed ramps aligned to high-motion beats',
  },
  cinematic_mood: {
    isMontage: true,
    shortTag: 'Cinematic / Film Look',
    editType: 'Non-contiguous mood montage',
    bestFor: 'Atmospheric reels, dark/warm/cool film grades, moody pacing',
    keywords: ['cinematic', 'mood', 'color grade', 'film', 'dark', 'moody', 'aesthetic', 'montage'],
    samplePrompt: '30s dark cinematic mood montage with slow dissolves and cool teal-shadow grading',
  },
  action_compilation: {
    isMontage: true,
    shortTag: 'Action Mashup',
    editType: 'Non-contiguous action montage',
    bestFor: 'Pure visual action mashups with zero talking and non-duplicate shots',
    keywords: ['compilation', 'mashup', 'action', 'fight', 'no talking', 'visual', 'montage', 'stunt'],
    samplePrompt: '30s pure action compilation of diverse high-impact visual shots with no dialogue focus',
  },
  beat_sync: {
    isMontage: true,
    shortTag: 'Beat-Drop Cuts',
    editType: 'Non-contiguous music-cut montage',
    bestFor: 'Flash cuts & visual hits snapped strictly to track beats/downbeats',
    keywords: ['beat', 'sync', 'drop', 'music', 'flash cut', 'tiktok', 'reels', 'phonk', 'montage'],
    samplePrompt: '20s beat-sync montage cutting sharply on every major downbeat with music only',
  },
  emotional_montage: {
    isMontage: true,
    shortTag: 'Sad / Love / Nostalgia',
    editType: 'Non-contiguous emotional montage',
    bestFor: 'Love scenes, sadness, heartbreak, friendship, sacrifice, tribute reels',
    keywords: ['sad', 'love', 'emotional', 'heartbreak', 'friendship', 'nostalgia', 'tribute', 'memories', 'montage'],
    samplePrompt: '35s emotional sadness and nostalgia montage with soft dissolves and muted somber grading',
  },
  typography_based: {
    isMontage: true,
    shortTag: 'Hook Text Edit',
    editType: 'Non-contiguous visual + hook text',
    bestFor: 'Bold punchy hook headline or quote over curated visual shots',
    keywords: ['typography', 'text', 'quote', 'hook', 'title', 'kinetic', 'montage'],
    samplePrompt: '25s dramatic montage with a bold opening hook text overlay and clean visuals',
  },
  transcript_based: {
    isMontage: true,
    shortTag: 'Speech Clean Cut',
    editType: 'Sentence-safe spoken montage',
    bestFor: 'Podcasts, interviews, speeches with dead pauses stripped out',
    keywords: ['speech', 'dialogue', 'podcast', 'interview', 'talk', 'jump cut', 'silence trim'],
    samplePrompt: '45s clean dialogue cut keeping complete meaningful sentences with dead pauses removed',
  },
  ai_voice_commentary: {
    isMontage: true,
    shortTag: 'AI Narration',
    editType: 'Narrated multi-clip montage',
    bestFor: 'Voiceover recaps, commentary, explainers with auto-ducked music',
    keywords: ['voiceover', 'narration', 'tts', 'commentary', 'recap', 'storyteller', 'voice'],
    samplePrompt: '35s narrated recap montage explaining the key scenes with subtle ducked music',
  },
  ai_avatar_presenter: {
    isMontage: true,
    shortTag: 'Corner Face Commentary',
    editType: 'PiP/side-by-side presenter montage',
    bestFor: 'Virtual host sitting in the corner analyzing & commenting on scenes',
    keywords: ['avatar', 'presenter', 'face', 'corner', 'pip', 'commentary', 'reaction', 'analysis', 'host'],
    samplePrompt: '35s corner PiP presenter analyzing the video highlights with friendly commentary',
  },
  parallel_comparison: {
    isMontage: true,
    shortTag: 'Split Screen / Vs',
    editType: 'Dual-scene comparison montage',
    bestFor: 'Before/after, side-by-side, top/bottom, PiP, versus edits',
    keywords: ['split', 'comparison', 'vs', 'before after', 'side by side', 'parallel', 'dual'],
    samplePrompt: '25s side-by-side comparison edit contrasting two key scenes',
  },
  transition_based: {
    isMontage: true,
    shortTag: 'Match / Whip Cuts',
    editType: 'Non-contiguous transition montage',
    bestFor: 'Zoom, whip-pan, slide, flash, and optical-flow match cuts',
    keywords: ['transition', 'match cut', 'whip', 'zoom', 'seamless', 'slide', 'radial', 'montage'],
    samplePrompt: '25s fast transition montage using match cuts, zooms, and smooth whip slides',
  },
  sound_design: {
    isMontage: true,
    shortTag: 'SFX / Whoosh / Boom',
    editType: 'Non-contiguous SFX-layered montage',
    bestFor: 'Cinematic booms, risers, impacts, whooshes, suspense drops',
    keywords: ['sfx', 'sound design', 'whoosh', 'boom', 'riser', 'impact', 'cinematic', 'montage'],
    samplePrompt: '25s suspense montage layered with risers, booms, and punchy impact whooshes',
  },
  music_driven_montage: {
    isMontage: true,
    shortTag: 'Full Song-Arc Edit',
    editType: 'Non-contiguous song-arc montage',
    bestFor: 'Visual edits shaped to intro -> build-up -> drop -> outro',
    keywords: ['music', 'song arc', 'buildup', 'drop', 'amv', 'visual', 'montage', 'no talking'],
    samplePrompt: '30s music-driven visual montage pacing shots across intro, build-up, drop, and outro',
  },
  trailer_teaser: {
    isMontage: true,
    shortTag: 'Trailer / Teaser',
    editType: 'Spoiler-safe teaser montage',
    bestFor: 'Movie/series hype teasers with hook, tension build, and climax flash',
    keywords: ['trailer', 'teaser', 'hype', 'suspense', 'cliffhanger', 'preview', 'montage'],
    samplePrompt: '30s spoiler-free trailer teaser with a tense build-up, climax flash, and fade-to-black',
  },
  comedy_meme: {
    isMontage: true,
    shortTag: 'Funny / Meme',
    editType: 'Setup-to-punchline montage',
    bestFor: 'Funny moments, comedic timing, reaction cuts, meme edits',
    keywords: ['comedy', 'funny', 'meme', 'humor', 'punchline', 'laugh', 'reaction'],
    samplePrompt: '25s funny meme edit preserving setup-to-punchline timing with snappy pacing',
  },
  educational_explainer: {
    isMontage: true,
    shortTag: 'How-To / Explainer',
    editType: 'Structured learning montage',
    bestFor: 'Tutorials, breakdowns, study tips in logical order',
    keywords: ['educational', 'explainer', 'tutorial', 'lesson', 'how to', 'tips', 'learn'],
    samplePrompt: '45s clear educational explainer keeping complete key points in logical order',
  },
  sports_highlight: {
    isMontage: true,
    shortTag: 'Sports Reel',
    editType: 'Non-contiguous sports montage',
    bestFor: 'Goals, dunks, saves, tackles, peak slow-mo replays',
    keywords: ['sports', 'goal', 'football', 'cricket', 'basketball', 'highlight', 'montage', 'slow mo'],
    samplePrompt: '30s sports highlight montage with peak slow-motion replays and upbeat pacing',
  },
  gaming_montage: {
    isMontage: true,
    shortTag: 'Frag / Clutch Edit',
    editType: 'Non-contiguous gaming montage',
    bestFor: 'Clutches, kills, boss fights, rapid beat-synced gameplay',
    keywords: ['gaming', 'frag', 'clutch', 'kill', 'gameplay', 'esports', 'montage', 'phonk'],
    samplePrompt: '25s fast gaming frag montage cutting aggressively to peak action moments',
  },
  travel_aesthetic: {
    isMontage: true,
    shortTag: 'Aesthetic / Vibe',
    editType: 'Non-contiguous scenic montage',
    bestFor: 'Travel reels, chill vibes, golden-hour beauty shots, soft dissolves',
    keywords: ['travel', 'aesthetic', 'vibe', 'scenic', 'cinematic', 'warm', 'love', 'montage', 'chill'],
    samplePrompt: '30s warm travel aesthetic montage with slow scenic dissolves and music only',
  },
  custom_prompt_edit: {
    isMontage: true,
    shortTag: 'Any Custom Style',
    editType: 'Prompt-routed custom edit',
    bestFor: 'Describing any niche mashup (phonk drift, love edit, dark aura, etc.)',
    keywords: ['custom', 'prompt', 'describe', 'ai', 'phonk', 'sigma', 'amv', 'montage'],
    samplePrompt: '25s dark aura anime montage with velocity ramps on beat drops, no talking, and no subtitles',
  },
};

export function matchesStyleFilterAndQuery(
  spec: StyleSpec,
  filter: StyleFilterId,
  rawQuery: string
): boolean {
  const info = STYLE_CREATOR_GUIDE[spec.id];
  if (filter === 'montage') {
    if (!info?.isMontage) return false;
  } else if (filter !== 'all' && spec.category !== filter) {
    return false;
  }

  const q = rawQuery.trim().toLowerCase();
  if (!q) return true;

  const haystack = [
    spec.name,
    spec.description,
    spec.category,
    spec.id.replace(/_/g, ' '),
    info?.shortTag || '',
    info?.editType || '',
    info?.bestFor || '',
    ...(info?.keywords || []),
  ]
    .join(' ')
    .toLowerCase();

  return q.split(/\s+/).every((tok) => haystack.includes(tok));
}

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
