import React, { useMemo } from 'react';
import {
  Activity,
  Cpu,
  Film,
  Music,
  Play,
  Settings as SettingsIcon,
  Sliders,
  Sparkles,
  Upload,
  Video,
} from 'lucide-react';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Skeleton } from '../../components/ui/States';
import { Tooltip } from '../../components/ui/Tooltip';
import { getGlobalThumbnailUrl } from '../../services/apiClient';
import { JobItem, MediaAssetItem, ProjectItem } from '../../types/projects';
import {
  formatBytes,
  formatClockPadded as formatSeconds,
  formatCompactDuration,
} from '../../utils/formatters';

export interface DashboardViewProps {
  projects: ProjectItem[];
  jobs: JobItem[];
  loading: boolean;
  media?: MediaAssetItem[];
  onNavigate: (tab: any) => void;
  onCreateProject?: () => void;
  onOpenProject?: (projectId: string) => void;
  onOpenVideo?: (asset: MediaAssetItem) => void;
}

export const DashboardView: React.FC<DashboardViewProps> = ({
  projects: _projects,
  jobs,
  loading,
  media = [],
  onNavigate,
  onOpenVideo,
}) => {
  const activeJobs = jobs.filter((j) => j.status === 'running' || j.status === 'queued');
  const videoMedia = useMemo(() => media.filter((m) => m.media_type === 'video'), [media]);
  const featuredVideo = videoMedia[0] || null;

  const totalDurationSec = useMemo(() => {
    return media.reduce((acc, m) => acc + (m.duration_seconds || 0), 0);
  }, [media]);

  return (
    <div className="max-w-7xl mx-auto p-4 sm:p-6 lg:p-8 space-y-6 select-none">
      {/* Visual Hero Stage: Featured Video Thumbnail + Compact Icon KPIs */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-stretch">
        {/* Left: Visual Launchpad */}
        <div className="lg:col-span-7 flex flex-col justify-between p-5 sm:p-6 rounded-2xl bg-surface border border-border space-y-5">
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <Tooltip content="Local-first CPU engine — no cloud fees required" side="bottom">
                <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-[11px] font-mono text-text-secondary bg-canvas-subtle border border-border cursor-default">
                  <Cpu className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400" />
                  v2.0 · CPU-First
                </span>
              </Tooltip>
              <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-[11px] font-mono text-text-secondary bg-canvas-subtle border border-border">
                <Sparkles className="w-3 h-3 text-emerald-600 dark:text-emerald-400" />
                33 Styles
              </span>
            </div>

            <h1 className="text-xl sm:text-2xl font-semibold text-text-primary tracking-tight">
              ZEZEdit Studio
            </h1>

            <div className="flex flex-wrap items-center gap-2.5 pt-1">
              <Button
                variant="primary"
                onClick={() => onNavigate('videos')}
                leftIcon={<Upload className="w-4 h-4" />}
              >
                Import &amp; Generate
              </Button>
              <Button
                variant="outline"
                onClick={() => onNavigate('creative-studio')}
                leftIcon={<Sliders className="w-4 h-4" />}
              >
                Creative Studio
              </Button>
              <Tooltip content="View live rendering & analysis queue" side="bottom">
                <Button
                  variant="outline"
                  onClick={() => onNavigate('queue')}
                  aria-label="Inspect Working Queue"
                  leftIcon={<Activity className="w-4 h-4" />}
                >
                  Queue ({activeJobs.length})
                </Button>
              </Tooltip>
            </div>
          </div>

          {/* Visual 4-KPI Icon Strip */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 pt-4 border-t border-border">
            <Tooltip content="Total videos & audio indexed in your studio" side="top">
              <div className="w-full p-3 rounded-xl bg-canvas-subtle border border-border flex items-center gap-2.5">
                <Film className="w-4 h-4 text-indigo-600 dark:text-indigo-400 shrink-0" />
                <div className="min-w-0">
                  <div className="text-base font-semibold text-text-primary font-mono tabular-nums leading-tight">
                    {loading ? <Skeleton className="h-5 w-8" /> : media.length}
                  </div>
                  <span className="text-[10px] text-text-muted">Videos</span>
                </div>
              </div>
            </Tooltip>

            <Tooltip content="Combined runtime of all uploaded media" side="top">
              <div className="w-full p-3 rounded-xl bg-canvas-subtle border border-border flex items-center gap-2.5">
                <Video className="w-4 h-4 text-sky-600 dark:text-sky-400 shrink-0" />
                <div className="min-w-0">
                  <div className="text-base font-semibold text-text-primary font-mono tabular-nums leading-tight truncate">
                    {loading ? <Skeleton className="h-5 w-12" /> : formatCompactDuration(totalDurationSec)}
                  </div>
                  <span className="text-[10px] text-text-muted">Runtime</span>
                </div>
              </div>
            </Tooltip>

            <Tooltip content="Running or queued background tasks" side="top">
              <div className="w-full p-3 rounded-xl bg-canvas-subtle border border-border flex items-center gap-2.5">
                <Activity className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
                <div className="min-w-0">
                  <div className="text-base font-semibold text-text-primary font-mono tabular-nums leading-tight">
                    {loading ? <Skeleton className="h-5 w-6" /> : activeJobs.length}
                  </div>
                  <span className="text-[10px] text-text-muted">Active</span>
                </div>
              </div>
            </Tooltip>

            <Tooltip content="Hardware acceleration & local inference mode" side="top">
              <div className="w-full p-3 rounded-xl bg-canvas-subtle border border-border flex items-center gap-2.5">
                <Cpu className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0" />
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-text-primary font-mono leading-tight whitespace-nowrap">
                    Local
                  </div>
                  <span className="text-[10px] text-text-muted">Offline AI</span>
                </div>
              </div>
            </Tooltip>
          </div>
        </div>

        {/* Right: Real Visual Featured Media Card (replaces JSON code block) */}
        <div
          onClick={() => (featuredVideo ? onOpenVideo?.(featuredVideo) : onNavigate('videos'))}
          className="lg:col-span-5 relative rounded-2xl border border-border bg-black overflow-hidden min-h-[220px] flex items-end cursor-pointer group"
        >
          {featuredVideo ? (
            <>
              <img
                src={getGlobalThumbnailUrl(featuredVideo.id)}
                alt={(featuredVideo.metadata?.title as string) || featuredVideo.original_filename}
                className="absolute inset-0 w-full h-full object-cover opacity-85 group-hover:opacity-100 transition-opacity duration-200"
                onError={(e) => {
                  (e.target as HTMLElement).style.display = 'none';
                }}
              />
              <div className="absolute inset-0 bg-gradient-to-t from-black/85 via-black/25 to-transparent" />
              <div className="absolute inset-0 flex items-center justify-center">
                <span className="w-12 h-12 rounded-full bg-black/55 border border-white/30 text-white flex items-center justify-center group-hover:bg-indigo-600/90 transition-colors">
                  <Play className="w-5 h-5 fill-current ml-0.5" />
                </span>
              </div>
              <div className="relative z-10 w-full p-4 flex items-end justify-between gap-3">
                <div className="min-w-0">
                  <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-indigo-500/80 text-white inline-block mb-1">
                    Latest
                  </span>
                  <h3 className="text-sm font-semibold text-white truncate">
                    {(featuredVideo.metadata?.title as string) || featuredVideo.original_filename}
                  </h3>
                </div>
                <span className="text-[11px] font-mono tabular-nums px-2 py-0.5 rounded bg-black/75 border border-white/15 text-white shrink-0">
                  {formatSeconds(featuredVideo.duration_seconds)}
                </span>
              </div>
            </>
          ) : (
            <div className="w-full h-full bg-canvas-subtle flex flex-col items-center justify-center gap-3 p-6 text-center">
              <div className="w-12 h-12 rounded-2xl bg-surface border border-border flex items-center justify-center text-indigo-600 dark:text-indigo-400">
                <Upload className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-sm font-medium text-text-primary">Drop your first video</h3>
                <p className="text-xs text-text-muted mt-0.5">MP4, MKV, MOV or YouTube URL</p>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Visual Media Gallery (Thumbnails First, Metadata on Hover/Footer) */}
      <div className="space-y-3.5">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-text-primary flex items-center gap-2">
            <Film className="w-4 h-4 text-text-muted" />
            Your Videos
          </h2>
          <button
            onClick={() => onNavigate('videos')}
            className="text-xs text-text-secondary hover:text-text-primary font-medium transition-colors"
          >
            All videos →
          </button>
        </div>

        {loading ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            <Skeleton className="h-44 w-full rounded-2xl" />
            <Skeleton className="h-44 w-full rounded-2xl" />
            <Skeleton className="h-44 w-full rounded-2xl" />
          </div>
        ) : media.length === 0 ? (
          <Card className="p-8 rounded-2xl text-center space-y-3">
            <div className="w-10 h-10 rounded-full bg-surface-hover border border-border flex items-center justify-center mx-auto text-text-muted">
              <Video className="w-5 h-5" />
            </div>
            <h3 className="text-sm font-medium text-text-primary">No videos yet</h3>
            <Button
              variant="outline"
              size="sm"
              onClick={() => onNavigate('videos')}
              leftIcon={<Upload className="w-3.5 h-3.5" />}
            >
              Upload Video
            </Button>
          </Card>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {media.slice(0, 6).map((v) => {
              const title = (v.metadata?.title as string) || v.original_filename;
              const badgeLabel =
                v.width && v.height
                  ? `${v.width}x${v.height}`
                  : v.audio_codec?.toUpperCase() || v.media_type.toUpperCase();
              return (
                <Tooltip
                  key={v.id}
                  content={`${title} · ${formatSeconds(v.duration_seconds)} · ${formatBytes(v.file_size_bytes)}`}
                  side="top"
                  className="w-full"
                >
                  <button
                    type="button"
                    onClick={() => onOpenVideo?.(v)}
                    className="w-full min-w-0 rounded-2xl bg-surface border border-border hover:border-border-focus overflow-hidden text-left transition-colors group flex flex-col"
                  >
                    <div className="relative aspect-video w-full bg-black overflow-hidden">
                      <img
                        src={getGlobalThumbnailUrl(v.id)}
                        alt={title}
                        loading="lazy"
                        className="w-full h-full object-cover opacity-85 group-hover:opacity-100 transition-opacity duration-200"
                        onError={(e) => {
                          (e.target as HTMLElement).style.display = 'none';
                        }}
                      />
                      <div className="absolute inset-0 bg-black/20 group-hover:bg-black/40 transition-colors flex items-center justify-center">
                        <span className="w-9 h-9 rounded-full bg-black/60 border border-white/25 text-white flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity">
                          <Play className="w-4 h-4 fill-current ml-0.5" />
                        </span>
                      </div>
                      <span className="absolute top-2 left-2 text-[10px] font-mono tabular-nums px-1.5 py-0.5 rounded bg-black/75 border border-white/10 text-white">
                        {badgeLabel}
                      </span>
                      <span className="absolute bottom-2 right-2 text-[10px] font-mono tabular-nums px-1.5 py-0.5 rounded bg-black/75 border border-white/10 text-white">
                        {formatSeconds(v.duration_seconds)}
                      </span>
                    </div>
                    <div className="px-3.5 py-2.5 flex items-center justify-between gap-2">
                      <span className="text-xs font-medium text-text-primary truncate">{title}</span>
                      <span className="text-[11px] font-mono tabular-nums text-text-muted shrink-0">
                        {formatBytes(v.file_size_bytes)}
                      </span>
                    </div>
                  </button>
                </Tooltip>
              );
            })}
          </div>
        )}
      </div>

      {/* Compact Icon-Led Quick Actions (Tooltips show details on hover) */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {[
          { tab: 'videos', icon: Sparkles, label: 'Videos', tip: 'Short Video Generator & central media library', color: 'text-indigo-600 dark:text-indigo-400' },
          { tab: 'music', icon: Music, label: 'Music', tip: 'Multi-mood music library, hooks & waveforms', color: 'text-emerald-600 dark:text-emerald-400' },
          { tab: 'queue', icon: Activity, label: `Queue (${activeJobs.length})`, tip: 'Live background render & analysis tasks', color: 'text-sky-600 dark:text-sky-400' },
          { tab: 'settings', icon: SettingsIcon, label: 'Settings', tip: '7 themes, AI models, voices, storage & backups', color: 'text-amber-600 dark:text-amber-400' },
        ].map((item) => {
          const Icon = item.icon;
          return (
            <Tooltip key={item.tab} content={item.tip} side="top" className="w-full">
              <button
                type="button"
                onClick={() => onNavigate(item.tab)}
                className="w-full p-3.5 rounded-xl bg-surface border border-border hover:border-border-focus hover:bg-surface-hover/50 transition-colors flex items-center justify-center gap-2.5"
              >
                <Icon className={`w-4 h-4 shrink-0 ${item.color}`} />
                <span className="text-xs font-medium text-text-primary truncate">{item.label}</span>
              </button>
            </Tooltip>
          );
        })}
      </div>
    </div>
  );
};
