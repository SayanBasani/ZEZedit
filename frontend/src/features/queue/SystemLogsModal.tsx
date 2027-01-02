import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Archive,
  ChevronLeft,
  ChevronRight,
  Copy,
  Download,
  RefreshCw,
  ScrollText,
  Search,
  Trash2,
  X,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { confirmDialog } from '../../components/system/FeedbackDialog';
import {
  clearSystemLogs,
  downloadDiagnosticBundle,
  fetchSystemLogs,
  SystemLogRecord,
  SystemLogsResponse,
} from '../../services/apiClient';

export interface SystemLogsModalProps {
  open: boolean;
  onClose: () => void;
  initialJobId?: string;
}

const LEVELS = ['ALL', 'INFO', 'WARNING', 'ERROR'] as const;

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export const SystemLogsModal: React.FC<SystemLogsModalProps> = ({
  open,
  onClose,
  initialJobId = '',
}) => {
  const [level, setLevel] = useState<string>('ALL');
  const [jobIdFilter, setJobIdFilter] = useState<string>(initialJobId);
  const [moduleFilter, setModuleFilter] = useState<string>('');
  const [search, setSearch] = useState<string>('');
  const [anomaliesOnly, setAnomaliesOnly] = useState(false);
  const [includeArchives, setIncludeArchives] = useState(false);
  const [page, setPage] = useState(1);
  const [autoTail, setAutoTail] = useState(true);
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<SystemLogsResponse | null>(null);
  const [notice, setNotice] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (open) {
      setJobIdFilter(initialJobId);
      setPage(1);
      setNotice(null);
    }
  }, [open, initialJobId]);

  const loadLogs = useCallback(async () => {
    if (!open) return;
    setLoading(true);
    try {
      const res = await fetchSystemLogs({
        level,
        job_id: jobIdFilter.trim() || undefined,
        module: moduleFilter.trim() || undefined,
        search: search.trim() || undefined,
        anomalies_only: anomaliesOnly,
        include_archives: includeArchives,
        page,
        page_size: 100,
      });
      setData(res);
      if (autoTail && page === 1 && scrollRef.current) {
        scrollRef.current.scrollTop = 0;
      }
    } catch (err) {
      setNotice({ type: 'err', text: err instanceof Error ? err.message : 'Failed to load logs' });
    } finally {
      setLoading(false);
    }
  }, [open, level, jobIdFilter, moduleFilter, search, anomaliesOnly, includeArchives, page, autoTail]);

  useEffect(() => {
    void loadLogs();
  }, [loadLogs]);

  useEffect(() => {
    if (!open || !autoTail) return;
    const t = window.setInterval(() => {
      void loadLogs();
    }, 4000);
    return () => window.clearInterval(t);
  }, [open, autoTail, loadLogs]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const items: SystemLogRecord[] = data?.items ?? [];

  const handleCopy = async () => {
    const text = items
      .map((r) => {
        const meta = [r.job_id && `job=${r.job_id}`, r.media_asset_id && `asset=${r.media_asset_id}`, r.stage && `stage=${r.stage}`, r.anomaly && `anomaly=${r.anomaly}`]
          .filter(Boolean)
          .join(' ');
        return `${r.ts} | ${r.level} | ${r.module}${meta ? ` | ${meta}` : ''} | ${r.message}`;
      })
      .join('\n');
    try {
      await navigator.clipboard.writeText(text);
      setNotice({ type: 'ok', text: `Copied ${items.length} log entries.` });
    } catch {
      setNotice({ type: 'err', text: 'Clipboard permission denied.' });
    }
  };

  const handleDownload = async () => {
    try {
      const name = await downloadDiagnosticBundle();
      setNotice({ type: 'ok', text: `Downloaded ${name}` });
    } catch (err) {
      setNotice({ type: 'err', text: err instanceof Error ? err.message : 'Download failed' });
    }
  };

  const handleClear = async () => {
    const ok = await confirmDialog({
      title: 'Clear All System Logs',
      message: 'Truncate active event/text logs and delete all rotated .gz archives? This cannot be undone.',
      confirmLabel: 'Clear Logs',
      destructive: true,
    });
    if (!ok) return;
    try {
      const res = await clearSystemLogs(true);
      setNotice({
        type: 'ok',
        text: `Cleared ${res.cleared_files} file(s), reclaimed ${formatBytes(res.reclaimed_bytes)}.`,
      });
      setPage(1);
      await loadLogs();
    } catch (err) {
      setNotice({ type: 'err', text: err instanceof Error ? err.message : 'Failed to clear logs' });
    }
  };

  const levelBadgeVariant = (lvl: string): 'danger' | 'warning' | 'purple' | 'default' => {
    const u = (lvl || '').toUpperCase();
    if (u === 'ERROR' || u === 'CRITICAL') return 'danger';
    if (u === 'WARNING' || u === 'WARN') return 'warning';
    if (u === 'INFO') return 'purple';
    return 'default';
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-label="System Logs Viewer"
    >
      <div className="w-full max-w-5xl max-h-[88vh] flex flex-col rounded-2xl bg-surface border border-border shadow-2xl overflow-hidden">
        {/* Header */}
        <div className="px-4 py-3 border-b border-border bg-surface-hover flex flex-wrap items-center justify-between gap-2 shrink-0">
          <div className="flex items-center gap-2 min-w-0">
            <ScrollText className="w-4 h-4 text-brand shrink-0" />
            <h2 className="text-sm font-semibold text-text-primary">All System Logs</h2>
            <span className="text-[11px] font-mono text-text-muted px-2 py-0.5 rounded bg-canvas-subtle border border-border">
              {data ? `${data.total} events · ${formatBytes(data.total_bytes)}` : 'events.jsonl'}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <Button
              size="sm"
              variant={autoTail ? 'secondary' : 'ghost'}
              onClick={() => setAutoTail((v) => !v)}
              className="text-xs h-7 px-2"
            >
              {autoTail ? 'Tail On' : 'Tail Off'}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => void loadLogs()}
              disabled={loading}
              className="text-xs h-7 px-2"
              title="Refresh logs"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => void handleCopy()}
              disabled={items.length === 0}
              className="text-xs h-7 px-2"
              leftIcon={<Copy className="w-3.5 h-3.5" />}
            >
              Copy
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={() => void handleDownload()}
              className="text-xs h-7 px-2"
              leftIcon={<Download className="w-3.5 h-3.5" />}
            >
              Bundle
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => void handleClear()}
              className="text-xs h-7 px-2 text-red-500 hover:text-red-400"
              leftIcon={<Trash2 className="w-3.5 h-3.5" />}
            >
              Clear
            </Button>
            <button
              onClick={onClose}
              aria-label="Close System Logs"
              className="p-1.5 rounded-lg text-text-secondary hover:text-text-primary hover:bg-surface"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Filter Bar */}
        <div className="px-4 py-2.5 border-b border-border bg-canvas-subtle flex flex-wrap items-center gap-2 shrink-0 text-xs">
          <div className="flex items-center gap-1">
            {LEVELS.map((lv) => (
              <button
                key={lv}
                onClick={() => {
                  setLevel(lv);
                  setPage(1);
                }}
                className={`px-2 py-1 rounded-md text-[11px] font-medium border transition ${
                  level === lv
                    ? 'bg-surface border-border-focus text-text-primary'
                    : 'bg-transparent border-transparent text-text-secondary hover:text-text-primary'
                }`}
              >
                {lv}
              </button>
            ))}
          </div>

          <div className="relative flex-1 min-w-[160px]">
            <Search className="w-3.5 h-3.5 text-text-muted absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              placeholder="Search message, stage, asset..."
              className="w-full pl-8 pr-2.5 py-1 rounded-md bg-surface border border-border text-text-primary placeholder:text-text-muted text-xs focus:outline-none focus:border-border-focus"
            />
          </div>

          <input
            value={jobIdFilter}
            onChange={(e) => {
              setJobIdFilter(e.target.value);
              setPage(1);
            }}
            placeholder="job_id"
            className="w-32 px-2.5 py-1 rounded-md bg-surface border border-border text-text-primary placeholder:text-text-muted font-mono text-[11px] focus:outline-none focus:border-border-focus"
          />

          <input
            value={moduleFilter}
            onChange={(e) => {
              setModuleFilter(e.target.value);
              setPage(1);
            }}
            placeholder="module"
            className="w-28 px-2.5 py-1 rounded-md bg-surface border border-border text-text-primary placeholder:text-text-muted font-mono text-[11px] focus:outline-none focus:border-border-focus"
          />

          <label className="flex items-center gap-1.5 text-[11px] text-text-secondary cursor-pointer select-none">
            <input
              type="checkbox"
              checked={anomaliesOnly}
              onChange={(e) => {
                setAnomaliesOnly(e.target.checked);
                setPage(1);
              }}
              className="rounded border-border"
            />
            <AlertTriangle className="w-3 h-3 text-amber-500" />
            <span>Anomalies</span>
          </label>

          <label className="flex items-center gap-1.5 text-[11px] text-text-secondary cursor-pointer select-none">
            <input
              type="checkbox"
              checked={includeArchives}
              onChange={(e) => {
                setIncludeArchives(e.target.checked);
                setPage(1);
              }}
              className="rounded border-border"
            />
            <Archive className="w-3 h-3" />
            <span>Archives ({data?.archive_count ?? 0})</span>
          </label>
        </div>

        {notice && (
          <div
            className={`px-4 py-1.5 text-xs border-b border-border flex items-center justify-between shrink-0 ${
              notice.type === 'err' ? 'bg-red-500/10 text-red-500' : 'bg-emerald-500/10 text-emerald-500'
            }`}
          >
            <span>{notice.text}</span>
            <button onClick={() => setNotice(null)} className="hover:opacity-75">
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        {/* Log Rows */}
        <div ref={scrollRef} className="flex-1 overflow-y-auto bg-canvas p-3 font-mono text-[11px] space-y-1.5 select-text">
          {items.length === 0 ? (
            <div className="py-16 text-center text-text-muted font-sans text-xs">
              {loading ? 'Loading events...' : 'No structured log entries match the current filters.'}
            </div>
          ) : (
            items.map((r, i) => (
              <div
                key={`${r.ts}-${i}`}
                className="p-2 rounded-lg bg-surface border border-border/80 hover:border-border-focus/60 transition space-y-1"
              >
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-text-muted">{r.ts ? r.ts.replace('T', ' ').slice(0, 19) : '—'}</span>
                  <Badge variant={levelBadgeVariant(r.level)}>{r.level}</Badge>
                  <span className="text-text-secondary truncate max-w-[190px]">{r.module}</span>
                  {r.anomaly && (
                    <span className="px-1.5 py-0.5 rounded bg-amber-500/15 border border-amber-500/30 text-amber-500 text-[10px]">
                      {r.anomaly}
                    </span>
                  )}
                  {r.job_id && (
                    <span className="px-1.5 py-0.5 rounded bg-indigo-500/10 text-indigo-400 text-[10px]">
                      job:{r.job_id}
                    </span>
                  )}
                  {r.stage && (
                    <span className="px-1.5 py-0.5 rounded bg-canvas-subtle text-text-secondary text-[10px]">
                      {r.stage}
                    </span>
                  )}
                  {typeof r.duration_ms === 'number' && (
                    <span className="text-text-muted text-[10px]">{Math.round(r.duration_ms)}ms</span>
                  )}
                </div>
                <div className="text-text-primary whitespace-pre-wrap break-words leading-relaxed">
                  {r.message}
                </div>
                {r.exc_text && (
                  <pre className="mt-1 p-2 rounded bg-red-500/5 border border-red-500/20 text-red-400 overflow-x-auto text-[10px]">
                    {r.exc_text}
                  </pre>
                )}
              </div>
            ))
          )}
        </div>

        {/* Pagination Footer */}
        <div className="px-4 py-2 border-t border-border bg-surface-hover flex items-center justify-between text-xs shrink-0">
          <span className="text-text-secondary font-mono text-[11px]">
            Page {data?.page ?? page} / {data?.total_pages ?? 1} · Retention {data?.retention.max_total_mb ?? 40} MB / {data?.retention.max_age_days ?? 14}d
          </span>
          <div className="flex items-center gap-1.5">
            <Button
              size="sm"
              variant="outline"
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="h-7 px-2 text-xs"
              leftIcon={<ChevronLeft className="w-3.5 h-3.5" />}
            >
              Prev
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={page >= (data?.total_pages ?? 1)}
              onClick={() => setPage((p) => p + 1)}
              className="h-7 px-2 text-xs"
              rightIcon={<ChevronRight className="w-3.5 h-3.5" />}
            >
              Next
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
};
