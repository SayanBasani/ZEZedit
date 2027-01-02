import React, { useMemo, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Copy,
  Terminal,
} from 'lucide-react';
import type { AnalysisRunItem } from '../../types/analysis';
import { Badge } from '../../components/ui/Badge';

export interface AnalysisJobSummary {
  id: string;
  job_type: string;
  status: string;
  progress_pct?: number | null;
  current_stage?: string | null;
  error_message?: string | null;
}

export interface AnalysisLogsPanelProps {
  latestRun?: AnalysisRunItem | null;
  telemetryInfo?: any;
  videoJobs?: AnalysisJobSummary[];
  compact?: boolean;
  defaultExpanded?: boolean;
}

type LogFilter = 'all' | 'timings' | 'issues';

interface LogEntry {
  id: string;
  level: 'info' | 'warn' | 'error' | 'timing';
  category: string;
  message: string;
  meta?: string;
}

export const AnalysisLogsPanel: React.FC<AnalysisLogsPanelProps> = ({
  latestRun,
  telemetryInfo,
  videoJobs = [],
  compact = false,
  defaultExpanded = false,
}) => {
  const [isExpanded, setIsExpanded] = useState<boolean>(defaultExpanded);
  const [filter, setFilter] = useState<LogFilter>('all');
  const [copied, setCopied] = useState(false);

  const stageDetails = useMemo<Record<string, any>>(() => {
    const runDetails = latestRun?.stage_details;
    const telDetails = telemetryInfo?.stage_details;
    return {
      ...(telDetails && typeof telDetails === 'object' ? telDetails : {}),
      ...(runDetails && typeof runDetails === 'object' ? runDetails : {}),
    };
  }, [latestRun, telemetryInfo]);

  const entries = useMemo<LogEntry[]>(() => {
    const list: LogEntry[] = [];

    if (latestRun) {
      list.push({
        id: `run-${latestRun.id}`,
        level: latestRun.status === 'failed' ? 'error' : 'info',
        category: 'run',
        message: `Run ${latestRun.id} (${latestRun.profile}) — ${latestRun.status} (${Math.round(latestRun.progress_pct ?? 0)}%)`,
        meta: latestRun.current_stage ? `stage: ${latestRun.current_stage}` : undefined,
      });
      if (latestRun.error_message) {
        list.push({
          id: `run-err-${latestRun.id}`,
          level: 'error',
          category: 'error',
          message: latestRun.error_message,
        });
      }
    }

    if (stageDetails.stage || stageDetails.operation_description) {
      list.push({
        id: 'active-stage',
        level: 'info',
        category: String(stageDetails.stage || 'stage'),
        message: String(stageDetails.operation_description || stageDetails.stage),
        meta:
          stageDetails.elapsed_seconds != null
            ? `${Number(stageDetails.elapsed_seconds).toFixed(2)}s elapsed`
            : undefined,
      });
    }

    const timings = stageDetails.stage_timings_sec;
    if (timings && typeof timings === 'object') {
      Object.entries(timings).forEach(([stageName, sec]) => {
        const val = typeof sec === 'number' ? `${sec.toFixed(2)}s` : String(sec);
        list.push({
          id: `timing-${stageName}`,
          level: 'timing',
          category: 'timing',
          message: stageName.replace(/_/g, ' '),
          meta: val,
        });
      });
    }

    const cov = stageDetails.coverage;
    if (cov && typeof cov === 'object') {
      list.push({
        id: 'coverage-summary',
        level: cov.is_fallback_mode ? 'warn' : 'info',
        category: 'coverage',
        message: `Scenes: ${cov.semantically_inspected_scenes_count ?? '—'}/${cov.total_scenes_count ?? '—'} inspected · Sampled: ${cov.sampled_frames_count ?? '—'} frames`,
        meta: cov.is_fallback_mode ? 'heuristic fallback' : `${cov.semantic_coverage_pct ?? 0}% semantic`,
      });
    }

    const anime = stageDetails.anime_action_telemetry;
    if (anime && typeof anime === 'object') {
      const flashCount = Array.isArray(anime.flash_events) ? anime.flash_events.length : anime.flash_count;
      const burstCount = Array.isArray(anime.burst_windows) ? anime.burst_windows.length : anime.burst_count;
      const audioCount = Array.isArray(anime.audio_impacts) ? anime.audio_impacts.length : anime.audio_impact_count;
      list.push({
        id: 'anime-telemetry',
        level: 'info',
        category: 'anime_cv',
        message: `Anime Action Telemetry — flashes: ${flashCount ?? 0}, bursts: ${burstCount ?? 0}, 50ms impacts: ${audioCount ?? 0}`,
      });
    }

    const warnings = Array.isArray(stageDetails.warnings) ? stageDetails.warnings : [];
    warnings.forEach((w: unknown, idx: number) => {
      if (w) {
        list.push({
          id: `warn-${idx}`,
          level: 'warn',
          category: 'warning',
          message: String(w),
        });
      }
    });

    videoJobs.slice(0, 8).forEach((job) => {
      list.push({
        id: `job-${job.id}`,
        level: job.status === 'failed' || job.status === 'interrupted' ? 'error' : 'info',
        category: job.job_type,
        message: `${job.job_type.replace(/_/g, ' ')} — ${job.status} (${Math.round(job.progress_pct ?? 0)}%)`,
        meta: job.error_message || job.current_stage || undefined,
      });
    });

    return list;
  }, [latestRun, stageDetails, videoJobs]);

  const filteredEntries = useMemo(() => {
    if (filter === 'timings') return entries.filter((e) => e.level === 'timing');
    if (filter === 'issues') return entries.filter((e) => e.level === 'warn' || e.level === 'error');
    return entries;
  }, [entries, filter]);

  const issueCount = useMemo(
    () => entries.filter((e) => e.level === 'warn' || e.level === 'error').length,
    [entries]
  );

  const handleCopy = async () => {
    const text = entries
      .map((e) => `[${e.level.toUpperCase()}][${e.category}] ${e.message}${e.meta ? ` (${e.meta})` : ''}`)
      .join('\n');
    try {
      await navigator.clipboard?.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard unavailable in non-secure / headless contexts
    }
  };

  return (
    <div
      data-testid="analysis-logs-panel"
      className={`rounded-xl border border-border bg-surface text-text-primary ${
        compact ? 'mt-1.5' : ''
      }`}
    >
      <div className="flex items-center justify-between gap-2 px-3 py-2">
        <button
          type="button"
          data-testid="analysis-logs-toggle"
          aria-expanded={isExpanded}
          onClick={() => setIsExpanded((prev) => !prev)}
          className="flex items-center gap-2 text-xs font-medium text-text-primary hover:text-indigo-400 transition-colors min-w-0 text-left"
        >
          {isExpanded ? (
            <ChevronDown className="w-3.5 h-3.5 text-text-muted shrink-0" />
          ) : (
            <ChevronRight className="w-3.5 h-3.5 text-text-muted shrink-0" />
          )}
          <Terminal className="w-3.5 h-3.5 text-indigo-400 shrink-0" />
          <span className="truncate">Analysis Logs &amp; Stage Diagnostics</span>
          <Badge variant="default">{entries.length}</Badge>
          {issueCount > 0 && <Badge variant="warning">{issueCount} issues</Badge>}
        </button>

        {isExpanded && (
          <div className="flex items-center gap-1 shrink-0">
            {(['all', 'timings', 'issues'] as LogFilter[]).map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => setFilter(mode)}
                className={`px-2 py-0.5 rounded text-[11px] font-medium capitalize transition-colors ${
                  filter === mode
                    ? 'bg-indigo-600 text-white'
                    : 'bg-canvas border border-border text-text-secondary hover:text-text-primary'
                }`}
              >
                {mode}
              </button>
            ))}
            <button
              type="button"
              onClick={() => void handleCopy()}
              title="Copy diagnostics to clipboard"
              className="ml-1 inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-medium bg-canvas border border-border text-text-secondary hover:text-text-primary transition-colors"
            >
              <Copy className="w-3 h-3" />
              {copied ? 'Copied' : 'Copy'}
            </button>
          </div>
        )}
      </div>

      {isExpanded && (
        <div
          data-testid="analysis-logs-scroll-body"
          className="border-t border-border bg-canvas/60 max-h-64 overflow-y-auto px-3 py-2 space-y-1.5 font-mono text-[11px]"
        >
          {filteredEntries.length === 0 ? (
            <p className="text-text-muted py-3 text-center font-sans text-xs">
              No analysis log entries match this filter yet.
            </p>
          ) : (
            filteredEntries.map((entry) => (
              <div
                key={entry.id}
                className="flex items-start justify-between gap-2 py-1 border-b border-border/50 last:border-b-0"
              >
                <div className="flex items-start gap-1.5 min-w-0">
                  {entry.level === 'error' || entry.level === 'warn' ? (
                    <AlertTriangle
                      className={`w-3.5 h-3.5 mt-0.5 shrink-0 ${
                        entry.level === 'error' ? 'text-red-400' : 'text-amber-400'
                      }`}
                    />
                  ) : entry.level === 'timing' ? (
                    <Clock className="w-3.5 h-3.5 mt-0.5 text-indigo-400 shrink-0" />
                  ) : (
                    <CheckCircle2 className="w-3.5 h-3.5 mt-0.5 text-emerald-400 shrink-0" />
                  )}
                  <span className="text-text-muted shrink-0">[{entry.category}]</span>
                  <span className="text-text-primary break-words">{entry.message}</span>
                </div>
                {entry.meta && (
                  <span className="text-text-secondary shrink-0 tabular-nums">{entry.meta}</span>
                )}
              </div>
            ))
          )}
        </div>
      )}
    </div>
  );
};

export default AnalysisLogsPanel;
