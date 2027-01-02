import React, { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, Download, RefreshCw, ScrollText, Trash2 } from 'lucide-react';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { confirmDialog } from '../../components/system/FeedbackDialog';
import {
  clearSystemLogs,
  downloadDiagnosticBundle,
  fetchLogStats,
  LogStatsResponse,
  updateLogRetention,
} from '../../services/apiClient';

function fmtBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export const LogRetentionCard: React.FC = () => {
  const [stats, setStats] = useState<LogStatsResponse | null>(null);
  const [maxMb, setMaxMb] = useState<number>(40);
  const [maxDays, setMaxDays] = useState<number>(14);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);

  const loadStats = useCallback(async () => {
    try {
      const s = await fetchLogStats();
      setStats(s);
      setMaxMb(s.retention.max_total_mb);
      setMaxDays(s.retention.max_age_days);
    } catch {
      // ignore initial poll failure in offline/unit tests
    }
  }, []);

  useEffect(() => {
    void loadStats();
  }, [loadStats]);

  const handleSaveRetention = async () => {
    setBusy(true);
    setNotice(null);
    try {
      const res = await updateLogRetention({ max_total_mb: maxMb, max_age_days: maxDays });
      setNotice({
        type: 'ok',
        text: `Saved retention (${res.retention.max_total_mb} MB / ${res.retention.max_age_days}d). Pruned ${res.pruned_files} archive(s) (${fmtBytes(res.reclaimed_bytes)}).`,
      });
      await loadStats();
    } catch (err) {
      setNotice({ type: 'err', text: err instanceof Error ? err.message : 'Failed to save retention' });
    } finally {
      setBusy(false);
    }
  };

  const handleClear = async () => {
    const ok = await confirmDialog({
      title: 'Clear System Logs',
      message: 'Truncate active event/text logs and delete rotated .gz archives? App media and databases are untouched.',
      confirmLabel: 'Clear Logs',
      destructive: true,
    });
    if (!ok) return;
    setBusy(true);
    setNotice(null);
    try {
      const res = await clearSystemLogs(true);
      setNotice({
        type: 'ok',
        text: `Cleared ${res.cleared_files} file(s), reclaimed ${fmtBytes(res.reclaimed_bytes)}.`,
      });
      await loadStats();
    } catch (err) {
      setNotice({ type: 'err', text: err instanceof Error ? err.message : 'Failed to clear logs' });
    } finally {
      setBusy(false);
    }
  };

  const handleExport = async () => {
    setBusy(true);
    setNotice(null);
    try {
      const name = await downloadDiagnosticBundle();
      setNotice({ type: 'ok', text: `Exported redacted bundle: ${name}` });
    } catch (err) {
      setNotice({ type: 'err', text: err instanceof Error ? err.message : 'Export failed' });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2.5">
        <div className="flex items-center gap-2">
          <ScrollText className="w-4 h-4 text-brand" />
          <h2 className="text-xs font-semibold text-text-primary">
            System Logs, Retention &amp; Diagnostic Bundle
          </h2>
        </div>
        <div className="flex items-center gap-2 text-[11px] font-mono text-text-secondary">
          <span>
            {stats ? `${fmtBytes(stats.total_bytes)} · ${stats.archive_count} archive(s)` : 'events.jsonl'}
          </span>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => void loadStats()}
            className="h-7 px-2"
            title="Refresh log disk usage"
          >
            <RefreshCw className="w-3 h-3" />
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
        <label className="space-y-1">
          <span className="text-text-secondary font-medium">Max Log Storage Cap</span>
          <select
            aria-label="Max Log Storage Cap"
            value={maxMb}
            onChange={(e) => setMaxMb(Number(e.target.value))}
            className="w-full px-2.5 py-1.5 rounded-lg bg-canvas-subtle border border-border text-text-primary"
          >
            <option value={25}>25 MB (compact)</option>
            <option value={40}>40 MB (recommended)</option>
            <option value={50}>50 MB (extended)</option>
          </select>
        </label>

        <label className="space-y-1">
          <span className="text-text-secondary font-medium">Auto-Prune Archive Age</span>
          <select
            aria-label="Auto-Prune Archive Age"
            value={maxDays}
            onChange={(e) => setMaxDays(Number(e.target.value))}
            className="w-full px-2.5 py-1.5 rounded-lg bg-canvas-subtle border border-border text-text-primary"
          >
            <option value={7}>7 days</option>
            <option value={14}>14 days (recommended)</option>
            <option value={30}>30 days</option>
          </select>
        </label>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          variant="secondary"
          disabled={busy}
          onClick={() => void handleSaveRetention()}
        >
          Save Retention Policy
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={busy}
          onClick={() => void handleExport()}
          leftIcon={<Download className="w-3.5 h-3.5" />}
        >
          Export Diagnostic Bundle
        </Button>
        <Button
          size="sm"
          variant="danger"
          disabled={busy}
          onClick={() => void handleClear()}
          leftIcon={<Trash2 className="w-3.5 h-3.5" />}
        >
          Clear Logs
        </Button>
      </div>

      {notice && (
        <div
          className={`p-2.5 rounded-lg border text-xs flex items-center gap-2 ${
            notice.type === 'err'
              ? 'bg-red-500/10 border-red-500/30 text-red-500'
              : 'bg-emerald-500/10 border-emerald-500/30 text-emerald-500'
          }`}
        >
          {notice.type === 'ok' && <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />}
          <span>{notice.text}</span>
        </div>
      )}
    </Card>
  );
};
