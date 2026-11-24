import React, { useState } from 'react';
import { X, Layers, Check, AlertCircle, HardDrive } from 'lucide-react';
import { Button } from '../../components/ui/Button';
import { CaptionConfigItem, MultiTargetExportPayload } from '../../types/exports';

export interface MultiTargetExportModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSubmit: (payload: MultiTargetExportPayload) => Promise<void>;
  candidateId?: string;
  timelineId?: string;
  defaultTitle?: string;
  videoDuration?: number;
}

export const MultiTargetExportModal: React.FC<MultiTargetExportModalProps> = ({
  isOpen,
  onClose,
  onSubmit,
  candidateId,
  timelineId,
  defaultTitle = 'Multi-Target Export',
  videoDuration = 15,
}) => {
  const [title, setTitle] = useState(defaultTitle);
  const [selectedRatios, setSelectedRatios] = useState<string[]>(['9:16', '16:9', '1:1', '4:5']);
  const [crf, setCrf] = useState<number>(22);
  const [captionMode, setCaptionMode] = useState<string>('word_highlight');
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  if (!isOpen) return null;

  const toggleRatio = (ratio: string) => {
    if (selectedRatios.includes(ratio)) {
      if (selectedRatios.length === 1) return; // Keep at least one
      setSelectedRatios(selectedRatios.filter((r) => r !== ratio));
    } else {
      setSelectedRatios([...selectedRatios, ratio]);
    }
  };

  const targetsInfo = [
    {
      ratio: '9:16',
      label: 'Vertical Portrait',
      resolution: '1080x1920',
      platforms: 'TikTok, Reels, Shorts',
    },
    {
      ratio: '16:9',
      label: 'Widescreen Landscape',
      resolution: '1920x1080',
      platforms: 'YouTube, Desktop, TV',
    },
    {
      ratio: '1:1',
      label: 'Square Post',
      resolution: '1080x1080',
      platforms: 'Instagram Post, LinkedIn',
    },
    {
      ratio: '4:5',
      label: 'Portrait Social',
      resolution: '1080x1350',
      platforms: 'Instagram Feed, Facebook',
    },
  ];

  const estimatedMb = (selectedRatios.length * Math.max(2, videoDuration * 0.45)).toFixed(1);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (selectedRatios.length === 0) {
      setError('Select at least one target aspect ratio.');
      return;
    }

    setIsSubmitting(true);
    setError(null);

    const captionCfg: CaptionConfigItem = {
      mode: captionMode as any,
      font_family: 'Arial',
      font_size: 24,
      bold: true,
      text_color: '#FFFFFF',
      highlight_color: '#FACC15',
      outline_color: '#000000',
      outline_width: 2.5,
      shadow_depth: 1.5,
      alignment: 2,
      margin_v: 90,
      max_words_per_line: 5,
      max_lines: 2,
      burn_in: captionMode !== 'none',
    };

    const payload: MultiTargetExportPayload = {
      candidate_id: candidateId,
      timeline_id: timelineId,
      target_aspect_ratios: selectedRatios,
      title: title.trim() || defaultTitle,
      crf,
      caption_config: captionCfg,
    };

    try {
      await onSubmit(payload);
      onClose();
    } catch (err: any) {
      setError(err?.message || 'Failed to submit multi-target export batch.');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 overflow-hidden bg-black/70 backdrop-blur-xs flex items-center justify-center p-4 animate-in fade-in duration-200"
      onClick={onClose}
    >
      <div
        className="relative w-full max-w-xl bg-surface border border-border rounded-xl shadow-2xl overflow-hidden flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Modal Header */}
        <div className="p-4 border-b border-border flex items-center justify-between bg-surface-subtle">
          <div className="flex items-center gap-2">
            <Layers className="w-5 h-5 text-indigo-400" />
            <div>
              <h2 className="text-sm font-semibold text-text-primary">Multi-Target Export Batch</h2>
              <p className="text-[11px] text-text-muted">
                Render multiple aspect-ratio outputs in parallel with bounded resource safety
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 text-text-muted hover:text-text-primary rounded-md hover:bg-surface-hover transition"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Modal Form */}
        <form onSubmit={handleSubmit} className="p-5 space-y-5">
          {error && (
            <div className="p-3 rounded-lg bg-red-950/40 border border-red-800 text-xs text-red-200 flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 text-red-400" />
              <span>{error}</span>
            </div>
          )}

          {/* Title input */}
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-text-secondary">Export Batch Title</label>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="w-full px-3 py-2 text-xs rounded-lg bg-surface-subtle border border-border focus:border-indigo-500 focus:outline-hidden text-text-primary font-mono"
              placeholder="e.g. Highlight Teaser Batch"
              required
            />
          </div>

          {/* Target Aspect Ratios Grid */}
          <div className="space-y-2">
            <label className="text-xs font-medium text-text-secondary flex justify-between items-center">
              <span>Select Target Aspect Ratios ({selectedRatios.length} selected)</span>
              <span className="text-[10px] text-text-muted">Preserves reframing & geometry</span>
            </label>

            <div className="grid grid-cols-2 gap-2.5">
              {targetsInfo.map((target) => {
                const isSelected = selectedRatios.includes(target.ratio);
                return (
                  <div
                    key={target.ratio}
                    onClick={() => toggleRatio(target.ratio)}
                    className={`p-3 rounded-lg border cursor-pointer transition select-none flex flex-col justify-between ${
                      isSelected
                        ? 'bg-indigo-950/30 border-indigo-500/80 text-text-primary shadow-xs'
                        : 'bg-surface-subtle border-border/80 text-text-muted hover:border-border hover:text-text-secondary'
                    }`}
                  >
                    <div className="flex items-start justify-between">
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-bold text-sm text-indigo-400">
                          {target.ratio}
                        </span>
                        <span className="text-xs font-semibold">{target.label}</span>
                      </div>
                      <div
                        className={`w-4 h-4 rounded-xs border flex items-center justify-center transition ${
                          isSelected
                            ? 'bg-indigo-600 border-indigo-600 text-white'
                            : 'border-border bg-surface'
                        }`}
                      >
                        {isSelected && <Check className="w-3 h-3 stroke-[3]" />}
                      </div>
                    </div>
                    <div className="mt-2 text-[10px] text-text-muted font-mono flex justify-between">
                      <span>{target.resolution}</span>
                      <span className="text-zinc-500">{target.platforms}</span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Encoding Quality & Captions */}
          <div className="grid grid-cols-2 gap-3 pt-1">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-text-secondary">Quality Preset</label>
              <select
                value={crf}
                onChange={(e) => setCrf(Number(e.target.value))}
                className="w-full px-3 py-2 text-xs rounded-lg bg-surface-subtle border border-border text-text-primary font-mono focus:border-indigo-500 focus:outline-hidden"
              >
                <option value={18}>Master Quality (CRF 18)</option>
                <option value={22}>Standard Social (CRF 22)</option>
                <option value={26}>Compressed / Fast (CRF 26)</option>
              </select>
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-medium text-text-secondary">Burned Captions</label>
              <select
                value={captionMode}
                onChange={(e) => setCaptionMode(e.target.value)}
                className="w-full px-3 py-2 text-xs rounded-lg bg-surface-subtle border border-border text-text-primary font-mono focus:border-indigo-500 focus:outline-hidden"
              >
                <option value="word_highlight">Karaoke Word Highlight</option>
                <option value="standard">Standard Subtitles</option>
                <option value="none">None (Clean Video)</option>
              </select>
            </div>
          </div>

          {/* Resource & Disk Safety Notice */}
          <div className="p-3 rounded-lg bg-surface-subtle border border-border/80 flex items-center justify-between text-xs font-mono text-text-muted">
            <div className="flex items-center gap-1.5">
              <HardDrive className="w-3.5 h-3.5 text-indigo-400" />
              <span>Estimated Storage Allocation:</span>
            </div>
            <span className="text-text-primary font-bold">~{estimatedMb} MB total</span>
          </div>

          {/* Actions */}
          <div className="flex items-center justify-end gap-2 pt-2 border-t border-border">
            <Button variant="ghost" size="sm" type="button" onClick={onClose} disabled={isSubmitting}>
              Cancel
            </Button>
            <Button
              variant="primary"
              size="sm"
              type="submit"
              disabled={isSubmitting || selectedRatios.length === 0}
              className="bg-indigo-600 hover:bg-indigo-500 text-white font-semibold"
            >
              {isSubmitting ? 'Dispatching Batch...' : `Render ${selectedRatios.length} Formats`}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
};
