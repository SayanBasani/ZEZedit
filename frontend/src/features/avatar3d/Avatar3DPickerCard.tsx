import React, { Suspense, lazy, useState } from 'react';
import { Box, Eye, Loader2, Sparkles } from 'lucide-react';
import { AVATAR_3D_PRESETS, Avatar3DMood } from './avatar3dConfig';

const Avatar3DPreviewStage = lazy(() =>
  import('./Avatar3DPreviewStage').then((m) => ({ default: m.Avatar3DPreviewStage })),
);

export interface Avatar3DPickerCardProps {
  selectedPresetId: string;
  onSelectPreset: (presetId: string) => void;
  mood: Avatar3DMood;
  onChangeMood: (mood: Avatar3DMood) => void;
  silentObserver: boolean;
  onToggleSilentObserver: (enabled: boolean) => void;
}

export const Avatar3DPickerCard: React.FC<Avatar3DPickerCardProps> = ({
  selectedPresetId,
  onSelectPreset,
  mood,
  onChangeMood,
  silentObserver,
  onToggleSilentObserver,
}) => {
  const [showPreview, setShowPreview] = useState<boolean>(false);

  return (
    <div
      data-testid="avatar-3d-picker-card"
      className="p-3 rounded-xl border border-indigo-500/35 bg-indigo-500/5 space-y-2.5 text-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 font-medium text-text-primary">
          <Box className="w-3.5 h-3.5 text-indigo-400" />
          <span>Modular 3D Avatar Engine</span>
          <span className="px-1.5 py-0.5 rounded bg-indigo-500/20 border border-indigo-500/40 text-[9px] font-mono text-indigo-200">
            Removable Plug-in
          </span>
        </div>
        <button
          type="button"
          onClick={() => setShowPreview((v) => !v)}
          className="h-7 px-2.5 rounded-lg border border-border bg-surface hover:border-indigo-500/40 text-[10px] font-medium text-text-primary inline-flex items-center gap-1"
        >
          <Sparkles className="w-3 h-3 text-indigo-400" />
          {showPreview ? 'Hide 3D Preview' : 'Live 3D Preview'}
        </button>
      </div>

      <p className="text-[11px] text-text-secondary">
        Articulated 3D host with viseme lip-sync, eye blinks, smiles, head nods, and hand gestures (CPU-safe MP4 export + live Three.js preview).
      </p>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
        <label className="space-y-1">
          <span className="text-text-secondary block">3D Character</span>
          <select
            value={selectedPresetId}
            onChange={(e) => onSelectPreset(e.target.value)}
            data-testid="avatar-3d-preset-select"
            className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-xs text-text-primary"
          >
            {AVATAR_3D_PRESETS.map((p) => (
              <option key={p.preset_id} value={p.preset_id}>
                {p.name} — {p.gender === 'male' ? 'Male' : 'Female'} ({p.role})
              </option>
            ))}
          </select>
        </label>

        <label className="space-y-1">
          <span className="text-text-secondary block">Expression &amp; Gesture Mood</span>
          <select
            value={mood}
            onChange={(e) => onChangeMood(e.target.value as Avatar3DMood)}
            data-testid="avatar-3d-mood-select"
            className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-xs text-text-primary"
          >
            <option value="neutral">Neutral Conversational</option>
            <option value="smile">Smiling &amp; Friendly</option>
            <option value="excited">Excited &amp; High-Gesture</option>
            <option value="serious">Serious &amp; Focused</option>
          </select>
        </label>
      </div>

      <label className="flex items-center gap-2 text-[11px] text-text-secondary cursor-pointer select-none">
        <input
          type="checkbox"
          checked={silentObserver}
          onChange={(e) => onToggleSilentObserver(e.target.checked)}
          data-testid="avatar-3d-silent-observer-toggle"
          className="accent-indigo-500"
        />
        <Eye className="w-3.5 h-3.5 text-indigo-300" />
        <span>Silent Observer mode (nods, blinks, smiles &amp; subtle reactions without speaking)</span>
      </label>

      {showPreview && (
        <div className="pt-1 flex justify-center">
          <Suspense
            fallback={
              <div className="w-[180px] h-[180px] rounded-xl border border-border bg-canvas/60 flex flex-col items-center justify-center gap-2 text-[11px] text-text-muted">
                <Loader2 className="w-4 h-4 animate-spin text-indigo-400" />
                <span>Loading 3D preview…</span>
              </div>
            }
          >
            <Avatar3DPreviewStage
              presetId={selectedPresetId}
              mood={mood}
              silentObserver={silentObserver}
              width={180}
              height={180}
            />
          </Suspense>
        </div>
      )}
    </div>
  );
};
