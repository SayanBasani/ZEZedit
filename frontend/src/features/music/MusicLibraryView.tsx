import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  Globe,
  Link2,
  Loader2,
  Music,
  Pause,
  Pin,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  RotateCw,
  Save,
  Search,
  Sparkles,
  Trash2,
  Upload,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { Tooltip } from '../../components/ui/Tooltip';
import {
  analyzeMusicTrack,
  createMusicHook,
  deleteMusicHook,
  deleteMusicTrack,
  fetchMusicAnalysis,
  fetchMusicHooks,
  fetchMusicLibrary,
  getMusicStreamUrl,
  importMusicFromUrl,
  updateMusicHook,
  updateMusicTrack,
  uploadProjectMusic,
} from '../../services/apiClient';
import {
  MUSIC_MOOD_TAGS,
  MusicHookRecord,
  MusicTrackAnalysis,
  MusicTrackRecord,
} from '../../types/creativeStudio';
import { ProjectItem } from '../../types/projects';
import { fmtSecondsTenths } from '../../constants/creativeStyles';

interface MusicLibraryViewProps {
  projects: ProjectItem[];
  selectedProjectId: string;
}

export function parseTimestampInput(raw: string): number | null {
  const s = raw.trim();
  if (!s) return null;
  if (/^\d+(?:\.\d+)?$/.test(s)) {
    const val = Number(s);
    return Number.isFinite(val) && val >= 0 ? val : null;
  }
  const parts = s.split(':');
  if (parts.length === 2 || parts.length === 3) {
    const nums = parts.map((p) => (/^\d+(?:\.\d+)?$/.test(p.trim()) ? Number(p.trim()) : NaN));
    if (nums.some((n) => !Number.isFinite(n) || n < 0)) return null;
    if (parts.length === 2) {
      const [mins, secs] = nums;
      return secs < 60 ? mins * 60 + secs : null;
    }
    const [hrs, mins, secs] = nums;
    return mins < 60 && secs < 60 ? hrs * 3600 + mins * 60 + secs : null;
  }
  return null;
}

const MOOD_COLORS: Record<string, string> = {
  action: 'bg-rose-500/15 border-rose-500/40 text-rose-700 dark:text-rose-200',
  sad: 'bg-sky-500/15 border-sky-500/40 text-sky-700 dark:text-sky-200',
  romantic: 'bg-pink-500/15 border-pink-500/40 text-pink-700 dark:text-pink-200',
  suspense: 'bg-amber-500/15 border-amber-500/40 text-amber-800 dark:text-amber-200',
  dramatic: 'bg-indigo-500/15 border-indigo-500/40 text-indigo-700 dark:text-indigo-200',
  comedy: 'bg-lime-500/15 border-lime-500/40 text-lime-800 dark:text-lime-200',
  nostalgic: 'bg-orange-500/15 border-orange-500/40 text-orange-800 dark:text-orange-200',
  ambient: 'bg-teal-500/15 border-teal-500/40 text-teal-800 dark:text-teal-200',
};

export const MusicLibraryView: React.FC<MusicLibraryViewProps> = ({
  projects,
  selectedProjectId,
}) => {
  const [tracks, setTracks] = useState<MusicTrackRecord[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [moodFilter, setMoodFilter] = useState<string>('all');
  const [selectedTrackId, setSelectedTrackId] = useState<string | null>(null);
  const [analysis, setAnalysis] = useState<MusicTrackAnalysis | null>(null);
  const [hooks, setHooks] = useState<MusicHookRecord[]>([]);
  const [detailLoading, setDetailLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Audio playback state
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [isPlaying, setIsPlaying] = useState<boolean>(false);
  const [currentTime, setCurrentTime] = useState<number>(0);
  const [isScrubbing, setIsScrubbing] = useState<boolean>(false);
  const [scrubValue, setScrubValue] = useState<number>(0);
  const [jumpInput, setJumpInput] = useState<string>('');
  const [activeHookStopAt, setActiveHookStopAt] = useState<number | null>(null);
  const [activeHookId, setActiveHookId] = useState<string | null>(null);

  // Upload & URL ingest state
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [uploading, setUploading] = useState<boolean>(false);
  const [showUrlIngest, setShowUrlIngest] = useState<boolean>(false);
  const [urlInput, setUrlInput] = useState<string>('');
  const [urlNotes, setUrlNotes] = useState<string>('');
  const [urlBusy, setUrlBusy] = useState<boolean>(false);

  // Metadata edit state
  const [editNotes, setEditNotes] = useState<string>('');
  const [editTags, setEditTags] = useState<string>('');
  const [editMoods, setEditMoods] = useState<string[]>([]);
  const [savingMeta, setSavingMeta] = useState<boolean>(false);

  // Manual Hook form
  const [newHookLabel, setNewHookLabel] = useState<string>('');
  const [newHookStart, setNewHookStart] = useState<string>('0');
  const [newHookEnd, setNewHookEnd] = useState<string>('6');
  const [newHookMood, setNewHookMood] = useState<string>('action');
  const [newHookPrompt, setNewHookPrompt] = useState<string>('');
  const [savingHook, setSavingHook] = useState<boolean>(false);

  // Confirm delete track
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const uploadProjectId = useMemo(() => {
    if (selectedProjectId && selectedProjectId !== 'all') return selectedProjectId;
    return projects[0]?.id || '';
  }, [selectedProjectId, projects]);

  const loadTracks = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await fetchMusicLibrary({
        includeGlobal: true,
        mood: moodFilter !== 'all' ? moodFilter : undefined,
        query: searchQuery || undefined,
      });
      setTracks(list);
      setSelectedTrackId((prev) => {
        if (prev && list.some((t) => t.id === prev)) return prev;
        return list[0]?.id || null;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load music library.');
    } finally {
      setLoading(false);
    }
  }, [moodFilter, searchQuery]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadTracks();
    }, 150);
    return () => window.clearTimeout(timer);
  }, [loadTracks]);

  const selectedTrack = useMemo(
    () => tracks.find((t) => t.id === selectedTrackId) || null,
    [tracks, selectedTrackId]
  );

  useEffect(() => {
    if (!selectedTrack) {
      setAnalysis(null);
      setHooks([]);
      return;
    }
    setEditNotes(selectedTrack.user_notes || '');
    setEditTags((selectedTrack.tags || []).join(', '));
    setEditMoods(selectedTrack.mood_tags || []);
    setCurrentTime(0);
    setScrubValue(0);
    setIsScrubbing(false);
    setJumpInput('');
    setIsPlaying(false);
    setActiveHookId(null);
    setActiveHookStopAt(null);

    let cancelled = false;
    setDetailLoading(true);
    Promise.all([
      fetchMusicAnalysis(selectedTrack.id, 15.0).catch(() => null),
      fetchMusicHooks(selectedTrack.id).catch(() => []),
    ])
      .then(([an, hk]) => {
        if (cancelled) return;
        setAnalysis(an);
        setHooks(Array.isArray(hk) ? hk : []);
        const dur = an?.duration_seconds || selectedTrack.duration_seconds || 10;
        setNewHookStart('0');
        setNewHookEnd(String(Math.min(Math.max(1.5, Math.round(dur * 0.4 * 10) / 10), Math.round(dur * 10) / 10)));
      })
      .finally(() => {
        if (!cancelled) setDetailLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedTrack?.id]);

  const totalDur = Math.max(0.5, analysis?.duration_seconds || selectedTrack?.duration_seconds || 1);

  const seekTo = useCallback(
    (targetSec: number, opts?: { preserveHook?: boolean }) => {
      if (!selectedTrack) return;
      const clamped = Math.max(0, Math.min(totalDur, targetSec));
      if (!opts?.preserveHook) {
        setActiveHookStopAt(null);
        setActiveHookId(null);
      }
      setCurrentTime(clamped);
      setScrubValue(clamped);
      const el = audioRef.current;
      if (el) {
        try {
          el.currentTime = clamped;
        } catch {
          // media not ready yet; UI state still reflects requested position
        }
      }
    },
    [selectedTrack, totalDur]
  );

  const seekBy = useCallback(
    (deltaSec: number) => {
      const base = audioRef.current && Number.isFinite(audioRef.current.currentTime)
        ? audioRef.current.currentTime
        : currentTime;
      seekTo(base + deltaSec);
    },
    [currentTime, seekTo]
  );

  const handleJumpSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const parsed = parseTimestampInput(jumpInput);
    if (parsed === null) {
      setError('Enter a valid timestamp such as 1:30 or 45.');
      return;
    }
    setError(null);
    seekTo(parsed);
  };

  const handlePlayFrom = (startSec: number, stopAtSec?: number | null, hookId?: string | null) => {
    const el = audioRef.current;
    if (!el || !selectedTrack) return;
    const clamped = Math.max(0, Math.min(totalDur, startSec));
    setActiveHookStopAt(stopAtSec ?? null);
    setActiveHookId(hookId ?? null);
    try {
      el.currentTime = clamped;
      setCurrentTime(clamped);
      setScrubValue(clamped);
      void el.play();
      setIsPlaying(true);
    } catch {
      // autoplay blocked or media not ready
    }
  };

  const togglePlayPause = useCallback(() => {
    const el = audioRef.current;
    if (!el) return;
    if (el.paused) {
      setActiveHookStopAt(null);
      setActiveHookId(null);
      void el.play();
      setIsPlaying(true);
    } else {
      el.pause();
      setIsPlaying(false);
    }
  }, []);

  useEffect(() => {
    if (!selectedTrack) return;
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as EventTarget | null;
      const el = target instanceof HTMLElement ? target : null;
      const tag = el?.tagName?.toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || el?.isContentEditable) {
        return;
      }
      if (e.key === 'ArrowLeft') {
        e.preventDefault();
        seekBy(-10);
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        seekBy(10);
      } else if (e.key === ' ' && tag !== 'button' && el?.getAttribute('role') !== 'button') {
        e.preventDefault();
        togglePlayPause();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [selectedTrack, seekBy, togglePlayPause]);

  const handleUploadFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    if (!uploadProjectId) {
      setError('Create a project first before uploading music.');
      return;
    }
    setUploading(true);
    setError(null);
    setNotice(null);
    try {
      let lastId: string | null = null;
      for (const file of Array.from(files)) {
        const rec = await uploadProjectMusic(uploadProjectId, file, undefined, { isGlobal: true });
        lastId = rec.id;
      }
      setNotice(`Uploaded ${files.length} track(s) with automatic mood & tag extraction.`);
      await loadTracks();
      if (lastId) setSelectedTrackId(lastId);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Music upload failed.');
    } finally {
      setUploading(false);
    }
  };

  const handleUrlImport = async () => {
    if (!urlInput.trim()) {
      setError('Paste a YouTube or public audio URL first.');
      return;
    }
    if (!uploadProjectId) {
      setError('Create a project first before importing music from a URL.');
      return;
    }
    setUrlBusy(true);
    setError(null);
    setNotice(null);
    try {
      const rec = await importMusicFromUrl(uploadProjectId, {
        url: urlInput.trim(),
        user_notes: urlNotes.trim() || undefined,
        is_global: true,
      });
      setUrlInput('');
      setUrlNotes('');
      setShowUrlIngest(false);
      setNotice(
        `Imported "${rec.title}" (${Math.round(rec.duration_seconds)}s${
          rec.mood_tags && rec.mood_tags.length > 0 ? ` · ${rec.mood_tags.join(', ')}` : ''
        }).`
      );
      await loadTracks();
      setSelectedTrackId(rec.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'URL import failed. Upload a local audio file instead.');
    } finally {
      setUrlBusy(false);
    }
  };

  const handleSaveMeta = async () => {
    if (!selectedTrack) return;
    setSavingMeta(true);
    setError(null);
    try {
      const updated = await updateMusicTrack(selectedTrack.id, {
        user_notes: editNotes,
        tags: editTags
          .split(',')
          .map((t) => t.trim())
          .filter(Boolean),
        mood_tags: editMoods,
      });
      setTracks((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
      setNotice('Saved track notes, tags, and moods.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not update track metadata.');
    } finally {
      setSavingMeta(false);
    }
  };

  const handleReanalyze = async () => {
    if (!selectedTrack) return;
    setDetailLoading(true);
    setError(null);
    try {
      const fresh = await analyzeMusicTrack(selectedTrack.id, 15.0, true);
      setAnalysis(fresh);
      const hk = await fetchMusicHooks(selectedTrack.id);
      setHooks(hk);
      setNotice('Re-analyzed multi-mood DSP & AI hooks (manual pinned hooks preserved).');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Track re-analysis failed.');
    } finally {
      setDetailLoading(false);
    }
  };

  const handleAddManualHook = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedTrack) return;
    const s = Number(newHookStart);
    const end = Number(newHookEnd);
    if (!Number.isFinite(s) || !Number.isFinite(end) || end <= s) {
      setError('Hook end time must be greater than start time.');
      return;
    }
    setSavingHook(true);
    setError(null);
    try {
      await createMusicHook(selectedTrack.id, {
        label: newHookLabel.trim() || 'Pinned Hook',
        start_time: s,
        end_time: end,
        mood_tag: newHookMood || undefined,
        prompt_note: newHookPrompt.trim() || undefined,
        is_pinned: true,
      });
      const hk = await fetchMusicHooks(selectedTrack.id);
      setHooks(hk);
      setNewHookLabel('');
      setNewHookPrompt('');
      setNotice('Saved manual pinned hook window.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save hook window.');
    } finally {
      setSavingHook(false);
    }
  };

  const handleTogglePin = async (hook: MusicHookRecord) => {
    if (!selectedTrack) return;
    try {
      await updateMusicHook(selectedTrack.id, hook.id, { is_pinned: !hook.is_pinned });
      const hk = await fetchMusicHooks(selectedTrack.id);
      setHooks(hk);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not update hook pin.');
    }
  };

  const handleDeleteHook = async (hookId: string) => {
    if (!selectedTrack) return;
    try {
      await deleteMusicHook(selectedTrack.id, hookId);
      setHooks((prev) => prev.filter((h) => h.id !== hookId));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete hook.');
    }
  };

  const handleDeleteTrack = async (trackId: string) => {
    setDeletingId(trackId);
    setError(null);
    try {
      const res = await deleteMusicTrack(trackId, true);
      setConfirmDeleteId(null);
      setNotice(
        res.file_deleted
          ? 'Track and unreferenced audio file deleted cleanly.'
          : `Track removed from library (${res.reason || 'file kept safely'}).`
      );
      await loadTracks();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete track.');
    } finally {
      setDeletingId(null);
    }
  };

  const energyCurve = analysis?.energy_curve || [];
  const topMoods = useMemo(() => {
    const ms = analysis?.mood_scores || {};
    return Object.entries(ms)
      .sort((a, b) => b[1] - a[1])
      .slice(0, 8);
  }, [analysis?.mood_scores]);

  return (
    <div className="p-4 sm:p-6 space-y-5 max-w-[1440px] mx-auto">
      {/* Header */}
      <div className="rounded-xl border border-border bg-surface p-4 sm:p-5 flex flex-wrap items-center justify-between gap-4 shadow-xs">
        <div className="space-y-1 min-w-0">
          <div className="flex items-center gap-2.5 flex-wrap">
            <div className="p-2 rounded-lg bg-surface-hover border border-border text-indigo-600 dark:text-indigo-400">
              <Music className="w-4 h-4" />
            </div>
            <h1 className="text-xl font-semibold text-text-primary tracking-tight">Music Library &amp; Hooks</h1>
            <Tooltip content="Manage reusable songs, auto-extracted mood tags, bar-by-bar energy hooks, and pinned prompt notes for auto-matching & swaps." side="bottom">
              <span className="inline-flex items-center justify-center w-4 h-4 rounded-full border border-border text-[10px] text-text-muted cursor-help">?</span>
            </Tooltip>
            <span className="px-2.5 py-0.5 rounded-full bg-emerald-500/10 border border-emerald-500/30 text-[11px] font-mono tabular-nums text-emerald-700 dark:text-emerald-300">
              {tracks.length} tracks · 8 Moods
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => setShowUrlIngest((v) => !v)}
            leftIcon={<Link2 className="w-3.5 h-3.5" />}
          >
            Import Permitted URL
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void loadTracks()}
            isLoading={loading}
            leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
          >
            Refresh
          </Button>
          <Button
            variant="primary"
            size="sm"
            isLoading={uploading}
            onClick={() => fileInputRef.current?.click()}
            leftIcon={<Upload className="w-3.5 h-3.5" />}
          >
            Upload Audio
          </Button>
          <input
            ref={fileInputRef}
            type="file"
            accept="audio/*,.mp3,.wav,.m4a,.flac,.ogg,.aac"
            multiple
            className="hidden"
            onChange={(e) => {
              void handleUploadFiles(e.target.files);
              e.target.value = '';
            }}
          />
        </div>
      </div>

      {showUrlIngest && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void handleUrlImport();
          }}
          className="rounded-xl border border-indigo-500/30 bg-surface p-4 space-y-2.5 text-xs"
        >
          <p className="text-text-secondary">
            Paste a public YouTube or direct audio URL to download, extract metadata, and analyze hooks automatically (no DRM/auth bypass; verify rights before publishing).
          </p>
          <div className="flex flex-wrap gap-2">
            <input
              type="url"
              value={urlInput}
              onChange={(e) => setUrlInput(e.target.value)}
              placeholder="https://youtu.be/... or https://example.com/track.mp3"
              className="flex-1 min-w-[240px] h-8 rounded-lg bg-canvas border border-border px-2.5 text-text-primary"
            />
            <input
              type="text"
              value={urlNotes}
              onChange={(e) => setUrlNotes(e.target.value)}
              placeholder="Optional prompt note / mood cue"
              className="w-60 h-8 rounded-lg bg-canvas border border-border px-2.5 text-text-primary"
            />
            <Button type="submit" size="sm" variant="primary" isLoading={urlBusy} disabled={!urlInput.trim() || urlBusy}>
              {urlBusy ? 'Downloading...' : 'Import'}
            </Button>
          </div>
        </form>
      )}

      {error && (
        <div className="p-3 rounded-xl bg-red-500/10 border border-red-500/30 text-xs text-red-700 dark:text-red-300 flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span className="flex-1">{error}</span>
          <button type="button" onClick={() => setError(null)} className="underline hover:opacity-80">
            Dismiss
          </button>
        </div>
      )}
      {notice && (
        <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-700 dark:text-emerald-300 flex items-center justify-between gap-2">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice(null)} className="underline hover:opacity-80">
            OK
          </button>
        </div>
      )}

      {/* Search & 8-Mood Filter Bar */}
      <div className="flex flex-wrap items-center gap-2.5">
        <div className="relative flex-1 min-w-[220px] max-w-md">
          <Search className="w-3.5 h-3.5 text-text-muted absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search title, artist, tag, or notes..."
            className="w-full h-9 pl-9 pr-3 rounded-lg bg-surface border border-border text-xs text-text-primary placeholder:text-text-muted"
          />
        </div>
        <div className="flex flex-wrap gap-1.5">
          {['all', ...MUSIC_MOOD_TAGS].map((m) => (
            <button
              key={m}
              type="button"
              onClick={() => setMoodFilter(m)}
              className={`h-8 px-2.5 rounded-lg border text-[11px] font-medium capitalize transition-colors ${
                moodFilter === m
                  ? 'bg-indigo-600 border-indigo-500 text-white'
                  : 'bg-surface border-border text-text-secondary hover:text-text-primary'
              }`}
            >
              {m}
            </button>
          ))}
        </div>
      </div>

      {/* Main Split Workspace */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        {/* Track List */}
        <div className="lg:col-span-4 min-w-0 space-y-2 max-h-[680px] overflow-y-auto pr-1">
          {loading && tracks.length === 0 ? (
            <div className="p-8 text-center text-xs text-text-muted flex items-center justify-center gap-2 bg-surface rounded-xl border border-border">
              <Loader2 className="w-4 h-4 animate-spin text-indigo-400" />
              Loading tracks...
            </div>
          ) : tracks.length === 0 ? (
            <div className="p-8 text-center text-xs text-text-muted bg-surface rounded-xl border border-border space-y-2">
              <Music className="w-6 h-6 mx-auto text-text-muted/60" />
              <p>No music tracks match your filter yet.</p>
              <Button size="sm" variant="outline" onClick={() => fileInputRef.current?.click()}>
                Upload First Track
              </Button>
            </div>
          ) : (
            tracks.map((tr) => {
              const active = tr.id === selectedTrackId;
              return (
                <div
                  key={tr.id}
                  onClick={() => setSelectedTrackId(tr.id)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') setSelectedTrackId(tr.id);
                  }}
                  className={`p-3.5 rounded-xl border cursor-pointer transition-colors space-y-2 ${
                    active
                      ? 'bg-indigo-500/12 border-indigo-500/50'
                      : 'bg-surface border-border hover:border-indigo-500/30'
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-xs font-semibold text-text-primary truncate">{tr.title}</p>
                      <p className="text-[11px] text-text-muted truncate">
                        {tr.artist || tr.source_type} · {fmtSecondsTenths(tr.duration_seconds)}
                      </p>
                    </div>
                    {tr.is_global !== false && (
                      <span title="Available across all projects" className="text-indigo-600 dark:text-indigo-300 shrink-0">
                        <Globe className="w-3.5 h-3.5" />
                      </span>
                    )}
                  </div>
                  {(tr.mood_tags || []).length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {(tr.mood_tags || []).slice(0, 3).map((m) => (
                        <span
                          key={m}
                          className={`px-1.5 py-0.5 rounded border text-[10px] capitalize ${
                            MOOD_COLORS[m] || 'bg-canvas border-border text-text-secondary'
                          }`}
                        >
                          {m}
                        </span>
                      ))}
                      {tr.genre_hint && (
                        <span className="px-1.5 py-0.5 rounded bg-canvas border border-border text-[10px] font-mono text-text-muted">
                          {tr.genre_hint}
                        </span>
                      )}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>

        {/* Selected Track Inspector, Energy-Bar Hook Scrubber & Manual Hook Editor */}
        <div className="lg:col-span-8 min-w-0 space-y-4">
          {!selectedTrack ? (
            <div className="p-10 text-center text-xs text-text-muted bg-surface rounded-xl border border-border">
              Select a music track to inspect energy bars, moods, and play or pin hook windows.
            </div>
          ) : (
            <div className="rounded-xl border border-border bg-surface p-4 sm:p-5 space-y-5 shadow-xs">
              {/* Top Track Bar */}
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="space-y-1 min-w-0">
                  <h2 className="text-base font-semibold text-text-primary truncate">{selectedTrack.title}</h2>
                  <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono text-text-secondary">
                    <span>{fmtSecondsTenths(selectedTrack.duration_seconds)}</span>
                    {analysis?.bpm ? <span>· {Math.round(analysis.bpm)} BPM</span> : null}
                    {analysis?.audio_profile ? (
                      <>
                        <span>· {Math.round(analysis.audio_profile.bass_energy_ratio * 100)}% bass</span>
                        <Badge variant="info">{analysis.audio_profile.profile_id.replace(/_/g, ' ')}</Badge>
                      </>
                    ) : null}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    isLoading={detailLoading}
                    onClick={() => void handleReanalyze()}
                    leftIcon={<Sparkles className="w-3.5 h-3.5" />}
                  >
                    Re-Analyze Hooks
                  </Button>
                  {confirmDeleteId === selectedTrack.id ? (
                    <div className="flex items-center gap-1.5">
                      <Button
                        size="sm"
                        variant="danger"
                        isLoading={deletingId === selectedTrack.id}
                        onClick={() => void handleDeleteTrack(selectedTrack.id)}
                      >
                        Confirm Delete
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => setConfirmDeleteId(null)}>
                        Cancel
                      </Button>
                    </div>
                  ) : (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => setConfirmDeleteId(selectedTrack.id)}
                      leftIcon={<Trash2 className="w-3.5 h-3.5 text-red-400" />}
                    >
                      Delete
                    </Button>
                  )}
                </div>
              </div>

              {/* Hidden/Native Audio Streaming Player (RFC 7233 Byte-Range) */}
              <audio
                ref={audioRef}
                src={getMusicStreamUrl(selectedTrack.id)}
                preload="metadata"
                onTimeUpdate={(e) => {
                  const t = e.currentTarget.currentTime;
                  if (!isScrubbing) {
                    setCurrentTime(t);
                    setScrubValue(t);
                  }
                  if (activeHookStopAt !== null && t >= activeHookStopAt) {
                    e.currentTarget.pause();
                    setIsPlaying(false);
                    setActiveHookStopAt(null);
                    setActiveHookId(null);
                  }
                }}
                onPlay={() => setIsPlaying(true)}
                onPause={() => setIsPlaying(false)}
                onEnded={() => {
                  setIsPlaying(false);
                  setActiveHookStopAt(null);
                  setActiveHookId(null);
                }}
              />

              {/* Interactive Energy-Bar Scrubber */}
              <div className="rounded-xl border border-border bg-canvas p-3.5 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => seekBy(-10)}
                      aria-label="Seek back 10 seconds"
                      title="Back 10s (←)"
                      className="h-8 px-2 rounded-lg border border-border bg-surface hover:border-indigo-500/50 text-text-secondary hover:text-text-primary inline-flex items-center gap-1 text-[11px] font-mono transition-colors"
                    >
                      <RotateCcw className="w-3.5 h-3.5" />
                      -10s
                    </button>
                    <button
                      type="button"
                      onClick={togglePlayPause}
                      aria-label={isPlaying ? 'Pause track' : 'Play track'}
                      className="w-8 h-8 rounded-full bg-indigo-600 hover:bg-indigo-500 text-white flex items-center justify-center transition-colors"
                    >
                      {isPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5 ml-0.5" />}
                    </button>
                    <button
                      type="button"
                      onClick={() => seekBy(10)}
                      aria-label="Seek forward 10 seconds"
                      title="Forward 10s (→)"
                      className="h-8 px-2 rounded-lg border border-border bg-surface hover:border-indigo-500/50 text-text-secondary hover:text-text-primary inline-flex items-center gap-1 text-[11px] font-mono transition-colors"
                    >
                      +10s
                      <RotateCw className="w-3.5 h-3.5" />
                    </button>
                    <span
                      className="font-mono tabular-nums text-text-primary ml-1"
                      data-testid="music-time-readout"
                    >
                      {fmtSecondsTenths(isScrubbing ? scrubValue : currentTime)} / {fmtSecondsTenths(totalDur)}
                    </span>
                    {activeHookId && (
                      <Badge variant="success">Playing Hook</Badge>
                    )}
                  </div>

                  <form onSubmit={handleJumpSubmit} className="flex items-center gap-1.5">
                    <input
                      type="text"
                      value={jumpInput}
                      onChange={(e) => setJumpInput(e.target.value)}
                      placeholder="mm:ss or s"
                      aria-label="Jump to timestamp"
                      className="w-24 h-7 rounded-lg bg-surface border border-border px-2 text-[11px] font-mono text-text-primary placeholder:text-text-muted"
                    />
                    <button
                      type="submit"
                      className="h-7 px-2.5 rounded-lg border border-border bg-surface hover:border-indigo-500/50 text-[11px] font-medium text-text-primary transition-colors"
                    >
                      Jump
                    </button>
                  </form>
                </div>

                <div
                  className="relative h-24 w-full flex items-end gap-[2px] rounded-lg bg-surface p-2 overflow-hidden border border-border"
                  data-testid="energy-bar-scrubber"
                >
                  {/* Highlighted Hook Bands */}
                  {hooks.map((hk) => {
                    const leftPct = Math.max(0, Math.min(100, (hk.start_time / totalDur) * 100));
                    const widthPct = Math.max(1.5, Math.min(100 - leftPct, (hk.duration / totalDur) * 100));
                    return (
                      <button
                        key={hk.id}
                        type="button"
                        title={`${hk.label} (${fmtSecondsTenths(hk.start_time)}–${fmtSecondsTenths(hk.end_time)}) — Click to play`}
                        onClick={() => handlePlayFrom(hk.start_time, hk.end_time, hk.id)}
                        className={`absolute top-0 h-2 rounded-b transition-opacity ${
                          hk.is_pinned || hk.source === 'manual'
                            ? 'bg-emerald-400/90 hover:bg-emerald-300'
                            : 'bg-indigo-400/75 hover:bg-indigo-300'
                        }`}
                        style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                      />
                    );
                  })}

                  {/* Playhead Cursor */}
                  <div
                    className="absolute top-0 bottom-0 w-0.5 bg-white/90 pointer-events-none z-10"
                    style={{ left: `${Math.min(100, ((isScrubbing ? scrubValue : currentTime) / totalDur) * 100)}%` }}
                  />

                  {/* Energy Bars */}
                  {(energyCurve.length > 0 ? energyCurve : Array.from({ length: 24 }, () => 0.25)).map((val, idx, arr) => {
                    const pct = Math.max(8, Math.round(val * 100));
                    const isDip = val < 0.28;
                    const barSec = (idx / Math.max(1, arr.length)) * totalDur;
                    return (
                      <button
                        key={idx}
                        type="button"
                        onClick={() => handlePlayFrom(barSec, null, null)}
                        title={`Seek to ${fmtSecondsTenths(barSec)} (${pct}% energy)`}
                        className={`flex-1 min-w-[2px] rounded-t transition-colors ${
                          isDip
                            ? 'bg-slate-600/45 hover:bg-slate-500/70'
                            : val >= 0.72
                            ? 'bg-indigo-400 hover:bg-indigo-300'
                            : 'bg-indigo-500/65 hover:bg-indigo-400'
                        }`}
                        style={{ height: `${pct}%` }}
                      />
                    );
                  })}
                </div>

                {/* Smooth Range-Stream Scrubber + Shortcut Hint */}
                <div className="space-y-1">
                  <input
                    type="range"
                    min={0}
                    max={totalDur}
                    step={0.1}
                    value={Math.max(0, Math.min(totalDur, isScrubbing ? scrubValue : currentTime))}
                    aria-label="Seek audio position"
                    data-testid="music-range-scrubber"
                    onPointerDown={() => setIsScrubbing(true)}
                    onMouseDown={() => setIsScrubbing(true)}
                    onTouchStart={() => setIsScrubbing(true)}
                    onChange={(e) => {
                      const val = Number(e.target.value);
                      setScrubValue(val);
                      seekTo(val);
                    }}
                    onPointerUp={() => setIsScrubbing(false)}
                    onMouseUp={() => setIsScrubbing(false)}
                    onTouchEnd={() => setIsScrubbing(false)}
                    onKeyUp={() => setIsScrubbing(false)}
                    className="w-full h-1.5 accent-indigo-500 cursor-pointer bg-surface rounded-lg"
                  />
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-text-muted">
                    <span>Click any bar or drag slider to scrub · Dim bars mark flat/low-energy dips</span>
                    <span className="font-mono">Keys: Space play/pause · ←/→ ±10s</span>
                  </div>
                </div>
              </div>

              {/* 8-Mood Score Breakdown */}
              {topMoods.length > 0 && (
                <div className="space-y-1.5">
                  <span className="text-[11px] font-medium text-text-secondary">
                    Multi-Mood DSP Profile
                  </span>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    {topMoods.map(([mood, score]) => (
                      <div key={mood} className="p-2 rounded-lg bg-canvas border border-border space-y-1">
                        <div className="flex items-center justify-between text-[11px]">
                          <span className="capitalize text-text-primary">{mood}</span>
                          <span className="font-mono text-text-muted">{Math.round(score * 100)}%</span>
                        </div>
                        <div className="h-1.5 rounded-full bg-surface overflow-hidden">
                          <div
                            className="h-full bg-indigo-500 rounded-full"
                            style={{ width: `${Math.round(score * 100)}%` }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Hook Windows (Manual/Pinned First + AI Detected) */}
              <div className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-semibold text-text-primary">
                    Hook Windows ({hooks.length}) — Manual Pinned Hooks Take Priority
                  </h3>
                </div>
                <div className="space-y-2 max-h-56 overflow-y-auto pr-1">
                  {hooks.map((hk) => (
                    <div
                      key={hk.id}
                      className={`p-2.5 rounded-xl border flex flex-wrap items-center justify-between gap-2 text-xs ${
                        activeHookId === hk.id
                          ? 'bg-emerald-500/10 border-emerald-500/40'
                          : hk.is_pinned || hk.source === 'manual'
                          ? 'bg-canvas border-emerald-500/25'
                          : 'bg-canvas border-border'
                      }`}
                    >
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => handlePlayFrom(hk.start_time, hk.end_time, hk.id)}
                            className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-indigo-600 hover:bg-indigo-500 text-white text-[10px] font-medium"
                          >
                            <Play className="w-2.5 h-2.5" />
                            Play
                          </button>
                          <span className="font-medium text-text-primary">{hk.label}</span>
                          <span className="font-mono text-[10px] text-text-muted">
                            {fmtSecondsTenths(hk.start_time)}–{fmtSecondsTenths(hk.end_time)} ({hk.duration.toFixed(1)}s)
                          </span>
                          <Badge variant={hk.source === 'manual' || hk.is_pinned ? 'success' : 'default'}>
                            {hk.source === 'manual' ? 'Manual' : 'AI'}
                          </Badge>
                          {hk.mood_tag && (
                            <span className={`px-1.5 py-0.5 rounded border text-[10px] capitalize ${MOOD_COLORS[hk.mood_tag] || 'border-border text-text-secondary'}`}>
                              {hk.mood_tag}
                            </span>
                          )}
                        </div>
                        {hk.prompt_note && (
                          <p className="text-[11px] text-text-secondary truncate">{hk.prompt_note}</p>
                        )}
                      </div>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => void handleTogglePin(hk)}
                          title={hk.is_pinned ? 'Unpin hook' : 'Pin & protect hook'}
                          className={`p-1.5 rounded border transition-colors ${
                            hk.is_pinned
                              ? 'border-emerald-500/40 text-emerald-300 bg-emerald-500/10'
                              : 'border-border text-text-muted hover:text-text-primary'
                          }`}
                        >
                          <Pin className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleDeleteHook(hk.id)}
                          title="Delete hook"
                          className="p-1.5 rounded border border-border text-text-muted hover:text-red-400"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>

                {/* Add Manual Hook Form */}
                <form onSubmit={handleAddManualHook} className="p-3 rounded-xl bg-canvas border border-border space-y-2.5 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-text-primary flex items-center gap-1.5">
                      <Plus className="w-3.5 h-3.5 text-emerald-400" />
                      Add Manual Hook Window &amp; Prompt Note
                    </span>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => setNewHookStart(currentTime.toFixed(1))}
                        className="px-2 py-0.5 rounded bg-surface border border-border text-[10px] text-text-secondary hover:text-text-primary"
                      >
                        Set Start ({fmtSecondsTenths(currentTime)})
                      </button>
                      <button
                        type="button"
                        onClick={() => setNewHookEnd(currentTime.toFixed(1))}
                        className="px-2 py-0.5 rounded bg-surface border border-border text-[10px] text-text-secondary hover:text-text-primary"
                      >
                        Set End ({fmtSecondsTenths(currentTime)})
                      </button>
                    </div>
                  </div>
                  <div className="grid grid-cols-2 sm:grid-cols-12 gap-2">
                    <input
                      value={newHookLabel}
                      onChange={(e) => setNewHookLabel(e.target.value)}
                      placeholder="Label (e.g. Chorus Drop)"
                      className="col-span-2 sm:col-span-5 h-8 rounded-lg bg-surface border border-border px-2.5 text-text-primary"
                    />
                    <input
                      type="number"
                      step="0.1"
                      min="0"
                      value={newHookStart}
                      onChange={(e) => setNewHookStart(e.target.value)}
                      aria-label="Hook start seconds"
                      className="sm:col-span-2 h-8 rounded-lg bg-surface border border-border px-2.5 text-text-primary font-mono"
                    />
                    <input
                      type="number"
                      step="0.1"
                      min="0.5"
                      value={newHookEnd}
                      onChange={(e) => setNewHookEnd(e.target.value)}
                      aria-label="Hook end seconds"
                      className="sm:col-span-2 h-8 rounded-lg bg-surface border border-border px-2.5 text-text-primary font-mono"
                    />
                    <select
                      value={newHookMood}
                      onChange={(e) => setNewHookMood(e.target.value)}
                      aria-label="Hook mood"
                      className="col-span-2 sm:col-span-3 h-8 rounded-lg bg-surface border border-border px-2 text-text-primary capitalize"
                    >
                      {MUSIC_MOOD_TAGS.map((m) => (
                        <option key={m} value={m}>
                          {m}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <input
                      value={newHookPrompt}
                      onChange={(e) => setNewHookPrompt(e.target.value)}
                      placeholder='Prompt note (e.g. "Best for romantic slow-mo reveal or climax fight")'
                      className="flex-1 min-w-[200px] h-8 rounded-lg bg-surface border border-border px-2.5 text-text-primary"
                    />
                    <Button type="submit" size="sm" variant="primary" isLoading={savingHook}>
                      Pin Hook
                    </Button>
                  </div>
                </form>
              </div>

              {/* Editable Track Notes, Tags & Mood Overrides */}
              <div className="pt-3 border-t border-border space-y-2.5 text-xs">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <label className="space-y-1 block">
                    <span className="text-text-secondary">Tags (comma-separated)</span>
                    <input
                      value={editTags}
                      onChange={(e) => setEditTags(e.target.value)}
                      className="w-full h-8 rounded-lg bg-canvas border border-border px-2.5 text-text-primary"
                    />
                  </label>
                  <label className="space-y-1 block">
                    <span className="text-text-secondary">User notes / prompt hints</span>
                    <input
                      value={editNotes}
                      onChange={(e) => setEditNotes(e.target.value)}
                      placeholder="When should auto-match pick this song?"
                      className="w-full h-8 rounded-lg bg-canvas border border-border px-2.5 text-text-primary"
                    />
                  </label>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap gap-1.5">
                    {MUSIC_MOOD_TAGS.map((m) => {
                      const on = editMoods.includes(m);
                      return (
                        <button
                          key={m}
                          type="button"
                          onClick={() =>
                            setEditMoods((prev) =>
                              prev.includes(m) ? prev.filter((x) => x !== m) : [...prev, m]
                            )
                          }
                          className={`px-2 py-0.5 rounded border text-[10px] capitalize transition-colors ${
                            on
                              ? MOOD_COLORS[m] || 'bg-indigo-500/20 border-indigo-400 text-indigo-200'
                              : 'bg-canvas border-border text-text-muted hover:text-text-primary'
                          }`}
                        >
                          {m}
                        </button>
                      );
                    })}
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    isLoading={savingMeta}
                    onClick={() => void handleSaveMeta()}
                    leftIcon={<Save className="w-3.5 h-3.5" />}
                  >
                    Save Metadata
                  </Button>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
