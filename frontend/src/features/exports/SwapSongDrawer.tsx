import React, { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Loader2,
  Music,
  Pause,
  Play,
  Sparkles,
  Star,
  Volume2,
  VolumeX,
  X,
  Zap,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import {
  fetchSwapSongSuggestions,
  getMusicStreamUrl,
  swapExportSong,
} from '../../services/apiClient';
import {
  ExportItem,
  SwapSongResult,
  SwapSongSuggestionsResponse,
} from '../../types/exports';
import { formatClockDuration } from '../../utils/formatters';

export interface SwapSongDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  exportItem: ExportItem | null;
  projectId: string;
  onSwapped: (result: SwapSongResult) => void;
}

export const SwapSongDrawer: React.FC<SwapSongDrawerProps> = ({
  isOpen,
  onClose,
  exportItem,
  projectId,
  onSwapped,
}) => {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [data, setData] = useState<SwapSongSuggestionsResponse | null>(null);

  const [selectedTrackId, setSelectedTrackId] = useState<string>('');
  const [selectedHookId, setSelectedHookId] = useState<string>('');
  const [musicVolume, setMusicVolume] = useState<number>(0.45);
  const [baseAudioVolume, setBaseAudioVolume] = useState<number>(1.0);
  const [fadeInSec, setFadeInSec] = useState<number>(0.25);
  const [fadeOutSec, setFadeOutSec] = useState<number>(0.6);
  const [duckingEnabled, setDuckingEnabled] = useState<boolean>(true);
  const [applying, setApplying] = useState<boolean>(false);

  const [previewTrackId, setPreviewTrackId] = useState<string | null>(null);
  const [isPreviewPlaying, setIsPreviewPlaying] = useState<boolean>(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const stopPreview = () => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.removeAttribute('src');
    }
    setPreviewTrackId(null);
    setIsPreviewPlaying(false);
  };

  useEffect(() => {
    if (!isOpen || !exportItem) {
      stopPreview();
      setData(null);
      setError(null);
      setNotice(null);
      return;
    }

    let alive = true;
    setLoading(true);
    setError(null);
    setNotice(null);
    fetchSwapSongSuggestions(projectId, exportItem.id)
      .then((res) => {
        if (!alive) return;
        setData(res);
        setMusicVolume(Number(res.current_audio?.music_volume ?? 0.45));
        setBaseAudioVolume(Number(res.current_audio?.base_audio_volume ?? 1.0));
        setDuckingEnabled(res.current_audio?.ducking_enabled ?? true);
        if (res.suggestions.length > 0) {
          const curId = res.current_audio?.music_track_id;
          const alt = res.suggestions.find((s) => s.track_id !== curId) || res.suggestions[0];
          setSelectedTrackId(alt.track_id);
          setSelectedHookId(alt.hook_id || '');
        } else {
          setSelectedTrackId('');
          setSelectedHookId('');
        }
      })
      .catch((err: any) => {
        if (!alive) return;
        setError(err?.message || 'Could not load song swap suggestions.');
      })
      .finally(() => {
        if (alive) setLoading(false);
      });

    return () => {
      alive = false;
      stopPreview();
    };
  }, [isOpen, exportItem?.id, projectId]);

  if (!isOpen || !exportItem) return null;

  const selectedTrack = data?.suggestions.find((s) => s.track_id === selectedTrackId) || null;
  const selectedTrackHooks = (selectedTrackId && data?.hooks_by_track?.[selectedTrackId]) || [];

  const handleTogglePreview = (trackId: string, startSec: number) => {
    const audio = audioRef.current;
    if (!audio) return;

    if (previewTrackId === trackId && isPreviewPlaying) {
      audio.pause();
      setIsPreviewPlaying(false);
      return;
    }

    const url = getMusicStreamUrl(trackId);
    if (previewTrackId !== trackId) {
      audio.src = url;
      setPreviewTrackId(trackId);
    }
    const seekAndPlay = () => {
      try {
        audio.currentTime = Math.max(0, startSec);
      } catch {
        // Ignore seek errors before metadata is loaded
      }
      audio.play().then(() => setIsPreviewPlaying(true)).catch(() => setIsPreviewPlaying(false));
    };
    if (audio.readyState >= 1) {
      seekAndPlay();
    } else {
      audio.onloadedmetadata = seekAndPlay;
      audio.load();
    }
  };

  const handleApplySwap = async (removeMusic = false) => {
    if (!removeMusic && !selectedTrackId) {
      setError('Select a song from the list first.');
      return;
    }
    stopPreview();
    setApplying(true);
    setError(null);
    setNotice(null);
    try {
      const hookObj = selectedTrackHooks.find((h) => h.id === selectedHookId);
      const startTime =
        !removeMusic && hookObj
          ? hookObj.start_time
          : !removeMusic && selectedTrack
          ? selectedTrack.recommended_start_time
          : undefined;

      const res = await swapExportSong(projectId, exportItem.id, {
        music_track_id: removeMusic ? null : selectedTrackId,
        remove_music: removeMusic,
        music_hook_id: removeMusic ? null : selectedHookId || null,
        music_start_time: removeMusic ? null : startTime,
        music_volume: musicVolume,
        base_audio_volume: baseAudioVolume,
        fade_in_sec: fadeInSec,
        fade_out_sec: fadeOutSec,
        ducking_enabled: duckingEnabled,
      });
      setNotice(
        removeMusic
          ? `Music removed in ${(res.elapsed_ms / 1000).toFixed(2)}s — video copied untouched.`
          : `Swapped song in ${(res.elapsed_ms / 1000).toFixed(2)}s — video stream copied (-c:v copy).`
      );
      setData((prev) =>
        prev
          ? {
              ...prev,
              current_audio: res.audio_config,
              has_base_no_music_stem: Boolean(res.audio_config?.has_base_no_music_stem ?? prev.has_base_no_music_stem),
            }
          : prev
      );
      onSwapped(res);
    } catch (err: any) {
      setError(err?.message || 'Song swap failed.');
    } finally {
      setApplying(false);
    }
  };

  const curTitle = data?.current_audio?.music_title || exportItem.audio_config?.music_title;
  const curMode = data?.current_audio?.music_mode || exportItem.audio_config?.music_mode || 'none';

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-xs"
      onClick={onClose}
      data-testid="swap-song-drawer-backdrop"
    >
      <audio
        ref={audioRef}
        onEnded={() => setIsPreviewPlaying(false)}
        className="hidden"
      />
      <div
        className="w-full max-w-xl bg-surface border-l border-border h-full flex flex-col shadow-2xl"
        onClick={(e) => e.stopPropagation()}
        data-testid="swap-song-drawer"
      >
        {/* Header */}
        <div className="px-5 py-4 border-b border-border bg-canvas/85 flex items-start justify-between gap-3 shrink-0">
          <div className="space-y-1 min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <div className="p-1.5 rounded-lg bg-emerald-500/15 border border-emerald-500/35 text-emerald-300">
                <Music className="w-4 h-4" />
              </div>
              <h2 className="text-sm font-semibold text-text-primary truncate">
                Swap Song
              </h2>
              <Badge variant="success" className="text-[10px] font-mono">
                <Zap className="w-2.5 h-2.5 mr-1 inline" />
                Instant -c:v copy
              </Badge>
            </div>
            <p className="text-[11px] text-text-secondary truncate">
              {exportItem.title || exportItem.output_filename} · {formatClockDuration(exportItem.duration_seconds)}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close swap song drawer"
            className="p-1.5 rounded-lg text-text-muted hover:text-text-primary hover:bg-surface-hover"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4 text-xs">
          {error && (
            <div className="p-3 rounded-xl bg-red-500/10 border border-red-500/30 text-red-300 flex items-start gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5 text-red-400" />
              <span>{error}</span>
            </div>
          )}
          {notice && (
            <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/35 text-emerald-300 flex items-start gap-2">
              <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5 text-emerald-400" />
              <span>{notice}</span>
            </div>
          )}

          {loading ? (
            <div className="py-12 flex flex-col items-center gap-2 text-text-secondary">
              <Loader2 className="w-5 h-5 animate-spin text-indigo-400" />
              <span>Ranking library songs &amp; pinned hooks...</span>
            </div>
          ) : data ? (
            <>
              {/* Current Track Status */}
              <div className="p-3.5 rounded-xl bg-canvas border border-border space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] font-semibold text-text-secondary">Current Audio</span>
                  <div className="flex items-center gap-1.5">
                    <Badge variant="info" className="text-[10px] font-mono">
                      Mood: {data.target_mood}
                    </Badge>
                    <Badge variant={curMode === 'none' ? 'default' : 'purple'} className="text-[10px] font-mono">
                      {curMode}
                    </Badge>
                  </div>
                </div>
                <div className="flex items-center justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-xs font-semibold text-text-primary truncate">
                      {curTitle || (curMode === 'none' ? 'No background music (original audio only)' : 'Embedded timeline audio')}
                    </p>
                    {data.current_audio?.music_match_reason && (
                      <p className="text-[10px] text-text-muted truncate mt-0.5">
                        {data.current_audio.music_match_reason}
                      </p>
                    )}
                  </div>
                  {curMode !== 'none' && data.has_base_no_music_stem && (
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      disabled={applying}
                      onClick={() => handleApplySwap(true)}
                      leftIcon={<VolumeX className="w-3.5 h-3.5" />}
                    >
                      Remove Song
                    </Button>
                  )}
                </div>
                {!data.has_base_no_music_stem && (
                  <p className="text-[10px] text-amber-300 bg-amber-500/10 border border-amber-500/25 rounded-lg p-2">
                    Older export has baked-in music without a saved base stem. Lower Base Audio to 0% to replace audio completely, or re-render once from Timeline Editor.
                  </p>
                )}
              </div>

              {/* AI-Ranked Alternative Songs */}
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-text-primary flex items-center gap-1.5">
                    <Sparkles className="w-3.5 h-3.5 text-emerald-400" />
                    AI-Ranked Songs &amp; Hooks ({data.suggestions.length})
                  </span>
                </div>

                {data.suggestions.length === 0 ? (
                  <div className="p-6 text-center rounded-xl bg-canvas border border-border text-text-muted">
                    No tracks in your Music Library yet. Upload songs on the Music Library page first.
                  </div>
                ) : (
                  <div className="space-y-2 max-h-64 overflow-y-auto pr-1">
                    {data.suggestions.map((s) => {
                      const active = s.track_id === selectedTrackId;
                      const isThisPlaying = previewTrackId === s.track_id && isPreviewPlaying;
                      return (
                        <div
                          key={s.track_id}
                          onClick={() => {
                            setSelectedTrackId(s.track_id);
                            setSelectedHookId(s.hook_id || '');
                          }}
                          className={`p-3 rounded-xl border cursor-pointer transition-colors space-y-1 ${
                            active
                              ? 'bg-emerald-500/10 border-emerald-500/50'
                              : 'bg-canvas border-border hover:border-border-focus/60'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-2 min-w-0">
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  handleTogglePreview(s.track_id, s.recommended_start_time);
                                }}
                                aria-label={`Preview ${s.title}`}
                                className="w-7 h-7 rounded-full bg-surface border border-border flex items-center justify-center text-text-primary hover:border-emerald-400 shrink-0"
                              >
                                {isThisPlaying ? (
                                  <Pause className="w-3 h-3" />
                                ) : (
                                  <Play className="w-3 h-3 ml-0.5" />
                                )}
                              </button>
                              <div className="min-w-0">
                                <p className="font-semibold text-text-primary truncate">{s.title}</p>
                                <p className="text-[10px] font-mono text-text-muted truncate">
                                  {Math.round(s.bpm)} BPM · {Math.round(s.bass_energy_ratio * 100)}% bass ·{' '}
                                  {s.recommended_start_time.toFixed(1)}s–{s.recommended_end_time.toFixed(1)}s
                                </p>
                              </div>
                            </div>
                            <div className="flex items-center gap-1.5 shrink-0">
                              {s.hook_is_pinned && (
                                <Star className="w-3 h-3 fill-amber-400 text-amber-400" aria-label="Pinned hook" />
                              )}
                              <span className="px-2 py-0.5 rounded-full bg-surface border border-emerald-500/35 text-[10px] font-mono text-emerald-300">
                                {s.match_score}%
                              </span>
                            </div>
                          </div>
                          {s.hook_label && (
                            <p className="text-[10px] text-emerald-300/90 pl-9 truncate">
                              Hook: {s.hook_label}
                              {s.hook_prompt_note ? ` — "${s.hook_prompt_note}"` : ''}
                            </p>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              {/* Hook Picker + Mix Controls */}
              {selectedTrack && (
                <div className="p-3.5 rounded-xl bg-canvas border border-border space-y-3">
                  {selectedTrackHooks.length > 0 && (
                    <label className="space-y-1 block">
                      <span className="text-[11px] font-medium text-text-secondary block">
                        Hook window for &ldquo;{selectedTrack.title}&rdquo;
                      </span>
                      <select
                        value={selectedHookId}
                        onChange={(e) => setSelectedHookId(e.target.value)}
                        className="w-full h-8 rounded-lg bg-surface border border-border px-2.5 text-xs text-text-primary"
                        data-testid="swap-hook-select"
                      >
                        <option value="">
                          Auto ({selectedTrack.hook_label || 'best quality hook'} @ {selectedTrack.recommended_start_time.toFixed(1)}s)
                        </option>
                        {selectedTrackHooks.map((hk) => (
                          <option key={hk.id} value={hk.id}>
                            {hk.is_pinned ? '★ ' : ''}{hk.label} ({hk.start_time.toFixed(1)}s–{hk.end_time.toFixed(1)}s)
                            {hk.mood_tag ? ` · ${hk.mood_tag}` : ''}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}

                  <div className="grid grid-cols-2 gap-3">
                    <label className="space-y-1">
                      <div className="flex justify-between text-[11px] text-text-secondary">
                        <span className="flex items-center gap-1">
                          <Music className="w-3 h-3 text-emerald-400" /> Song Vol
                        </span>
                        <span className="font-mono text-text-primary">{Math.round(musicVolume * 100)}%</span>
                      </div>
                      <input
                        type="range"
                        min={0}
                        max={1.5}
                        step={0.05}
                        value={musicVolume}
                        onChange={(e) => setMusicVolume(Number(e.target.value))}
                        className="w-full accent-emerald-500"
                      />
                    </label>

                    <label className="space-y-1">
                      <div className="flex justify-between text-[11px] text-text-secondary">
                        <span className="flex items-center gap-1">
                          <Volume2 className="w-3 h-3 text-indigo-400" /> Base Audio
                        </span>
                        <span className="font-mono text-text-primary">{Math.round(baseAudioVolume * 100)}%</span>
                      </div>
                      <input
                        type="range"
                        min={0}
                        max={1.5}
                        step={0.05}
                        value={baseAudioVolume}
                        onChange={(e) => setBaseAudioVolume(Number(e.target.value))}
                        className="w-full accent-indigo-500"
                      />
                    </label>
                  </div>

                  <div className="grid grid-cols-3 gap-2 items-end">
                    <label className="space-y-1">
                      <span className="text-[10px] text-text-muted block">Fade In (s)</span>
                      <input
                        type="number"
                        min={0}
                        max={3}
                        step={0.05}
                        value={fadeInSec}
                        onChange={(e) => setFadeInSec(Number(e.target.value) || 0)}
                        className="w-full h-7 rounded bg-surface border border-border px-2 text-xs font-mono text-text-primary"
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="text-[10px] text-text-muted block">Fade Out (s)</span>
                      <input
                        type="number"
                        min={0}
                        max={4}
                        step={0.05}
                        value={fadeOutSec}
                        onChange={(e) => setFadeOutSec(Number(e.target.value) || 0)}
                        className="w-full h-7 rounded bg-surface border border-border px-2 text-xs font-mono text-text-primary"
                      />
                    </label>
                    <label className="flex items-center gap-1.5 h-7 text-[11px] text-text-secondary cursor-pointer">
                      <input
                        type="checkbox"
                        checked={duckingEnabled}
                        onChange={(e) => setDuckingEnabled(e.target.checked)}
                        className="accent-indigo-500"
                      />
                      <span>Auto-duck</span>
                    </label>
                  </div>
                </div>
              )}
            </>
          ) : null}
        </div>

        {/* Footer */}
        <div className="px-5 py-3.5 border-t border-border bg-canvas/85 flex items-center justify-between gap-2 shrink-0">
          <span className="text-[10px] text-text-muted">
            Audio-only remux — video frames never re-encoded.
          </span>
          <div className="flex items-center gap-2">
            <Button type="button" variant="outline" size="sm" onClick={onClose}>
              Close
            </Button>
            <Button
              type="button"
              variant="primary"
              size="sm"
              disabled={applying || loading || !selectedTrackId}
              isLoading={applying}
              onClick={() => handleApplySwap(false)}
              leftIcon={<Zap className="w-3.5 h-3.5" />}
            >
              Apply Swap
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
};
