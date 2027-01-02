import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ArrowUpCircle,
  ChevronDown,
  ChevronRight,
  Download,
  Loader2,
  Package,
  RefreshCw,
  RotateCcw,
  Search,
  Terminal,
  Trash2,
  X,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { confirmDialog, notifyToast } from '../../components/system/FeedbackDialog';
import {
  cancelManagedToolJob,
  fetchManagedToolJob,
  fetchManagedTools,
  ManagedToolAction,
  ManagedToolCategory,
  ManagedToolItem,
  ToolJobStatusResponse,
  triggerManagedToolAction,
} from '../../services/apiClient';
import { sharedPollingCoordinator } from '../../services/pollingCoordinator';
import { formatBytesDetailed as formatBytes } from '../../utils/formatters';

type CategoryFilter = 'all' | ManagedToolCategory;

const CATEGORY_LABELS: Record<CategoryFilter, string> = {
  all: 'All Tools',
  python_package: 'Python Packages',
  external_cli: 'External CLIs',
  model_weight: 'Model Weights',
};

export const DependencyToolsManager: React.FC = () => {
  const [tools, setTools] = useState<ManagedToolItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [category, setCategory] = useState<CategoryFilter>('all');
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [activeJob, setActiveJob] = useState<ToolJobStatusResponse | null>(null);
  const [logsExpanded, setLogsExpanded] = useState<boolean>(false);

  const loadTools = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const items = await fetchManagedTools();
      setTools(items);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load managed dependencies');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadTools();
  }, [loadTools]);

  useEffect(() => {
    if (!activeJob) return;
    if (['completed', 'failed', 'cancelled'].includes(activeJob.status)) return;

    const taskId = `tool-mgr-job-${activeJob.job_id}`;
    const unsubscribe = sharedPollingCoordinator.subscribe<ToolJobStatusResponse>(taskId, {
      intervalMs: 1200,
      shouldPoll: () => true,
      fetcher: () => fetchManagedToolJob(activeJob.job_id),
      onData: (updated) => {
        setActiveJob(updated);
        if (['completed', 'failed', 'cancelled'].includes(updated.status)) {
          void loadTools();
          if (updated.status === 'completed') {
            notifyToast(`${updated.tool_id} ${updated.action} completed`, 'success');
          } else if (updated.status === 'failed') {
            notifyToast(updated.error_message || `${updated.tool_id} ${updated.action} failed`, 'error');
          }
        }
      },
    });

    return () => {
      unsubscribe();
    };
  }, [activeJob, loadTools]);

  const filteredTools = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return tools.filter((t) => {
      if (category !== 'all' && t.category !== category) return false;
      if (!q) return true;
      return (
        t.name.toLowerCase().includes(q) ||
        t.description.toLowerCase().includes(q) ||
        (t.version || '').toLowerCase().includes(q)
      );
    });
  }, [tools, category, searchQuery]);

  const handleAction = async (tool: ManagedToolItem, action: ManagedToolAction) => {
    const verb = action.charAt(0).toUpperCase() + action.slice(1);
    const confirmed = await confirmDialog({
      title: `${verb} ${tool.name}`,
      message: `${verb} "${tool.name}"?\n\n${
        action === 'delete'
          ? 'This will remove the package, CLI, or model weights from disk.'
          : `This will run allowlisted ${action} via the backend job orchestrator.`
      }`,
      confirmLabel: verb,
      destructive: action === 'delete',
    });
    if (!confirmed) return;

    try {
      const job = await triggerManagedToolAction(tool.id, action);
      setActiveJob(job);
      setLogsExpanded(false);
    } catch (err) {
      notifyToast(err instanceof Error ? err.message : `Failed to start ${action}`, 'error');
    }
  };

  const handleCancelJob = async () => {
    if (!activeJob) return;
    try {
      const res = await cancelManagedToolJob(activeJob.job_id);
      setActiveJob(res);
    } catch (err) {
      notifyToast(err instanceof Error ? err.message : 'Cancel failed', 'error');
    }
  };

  const isJobRunning = Boolean(
    activeJob && !['completed', 'failed', 'cancelled'].includes(activeJob.status)
  );

  return (
    <div data-testid="dependency-tools-manager" className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-text-primary flex items-center gap-2">
            <Package className="w-4 h-4 text-indigo-400" />
            Dependency &amp; External Tool Manager
          </h2>
          <p className="text-xs text-text-secondary mt-0.5">
            Inspect versions, disk footprints, and run allowlisted Install, Upgrade, Reinstall, or Delete jobs.
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => void loadTools()}
          isLoading={loading}
          leftIcon={<RefreshCw className="w-3.5 h-3.5" />}
        >
          Refresh
        </Button>
      </div>

      {activeJob && (
        <Card data-testid="tool-job-progress-card" className="p-3.5 space-y-2.5 border-indigo-500/30">
          <div className="flex items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2 min-w-0">
              {isJobRunning && <Loader2 className="w-3.5 h-3.5 text-indigo-400 animate-spin shrink-0" />}
              <span className="font-semibold text-text-primary truncate">{activeJob.stage_label}</span>
              <Badge
                variant={
                  activeJob.status === 'completed'
                    ? 'success'
                    : activeJob.status === 'failed'
                    ? 'danger'
                    : activeJob.status === 'cancelled'
                    ? 'warning'
                    : 'purple'
                }
              >
                {activeJob.status}
              </Badge>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <span className="font-mono font-semibold tabular-nums text-text-primary">
                {Math.round(activeJob.progress_pct)}%
              </span>
              {isJobRunning ? (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => void handleCancelJob()}
                  leftIcon={<X className="w-3 h-3" />}
                >
                  Cancel
                </Button>
              ) : (
                <button
                  type="button"
                  onClick={() => setActiveJob(null)}
                  aria-label="Dismiss tool job banner"
                  className="p-1 rounded text-text-muted hover:text-text-primary"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
          </div>

          <div className="w-full h-1.5 bg-canvas rounded-full overflow-hidden">
            <div
              className={`h-full rounded-full transition-all duration-300 ${
                activeJob.status === 'failed'
                  ? 'bg-red-500'
                  : activeJob.status === 'completed'
                  ? 'bg-emerald-500'
                  : 'bg-indigo-500'
              }`}
              style={{ width: `${Math.max(4, activeJob.progress_pct)}%` }}
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-text-muted font-mono tabular-nums">
            <span>
              {activeJob.total_mb > 0
                ? `${activeJob.downloaded_mb.toFixed(1)} / ${activeJob.total_mb.toFixed(1)} MB`
                : 'Streamed via job orchestrator'}
              {activeJob.speed_mbps > 0 ? ` · ${activeJob.speed_mbps.toFixed(2)} MB/s` : ''}
              {activeJob.eta_seconds != null ? ` · ETA ${Math.round(activeJob.eta_seconds)}s` : ''}
            </span>
            <button
              type="button"
              data-testid="tool-job-logs-toggle"
              aria-expanded={logsExpanded}
              onClick={() => setLogsExpanded((prev) => !prev)}
              className="inline-flex items-center gap-1 text-text-secondary hover:text-text-primary font-sans"
            >
              {logsExpanded ? <ChevronDown className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />}
              <Terminal className="w-3 h-3" />
              <span>Logs ({activeJob.logs.length})</span>
            </button>
          </div>

          {logsExpanded && (
            <div
              data-testid="tool-job-logs-drawer"
              className="max-h-48 overflow-y-auto rounded-lg border border-border bg-canvas p-2.5 font-mono text-[11px] space-y-1 text-text-secondary"
            >
              {activeJob.logs.length === 0 ? (
                <span>No log output yet.</span>
              ) : (
                activeJob.logs.map((line, idx) => (
                  <div key={idx} className="break-words">
                    {line}
                  </div>
                ))
              )}
            </div>
          )}
        </Card>
      )}

      {/* Filter & Search Bar */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-2.5">
        <div className="flex flex-wrap items-center gap-1.5">
          {(['all', 'python_package', 'external_cli', 'model_weight'] as CategoryFilter[]).map((cat) => (
            <button
              key={cat}
              type="button"
              onClick={() => setCategory(cat)}
              className={`h-8 px-3 rounded-lg text-xs font-medium transition-colors ${
                category === cat
                  ? 'bg-indigo-600 text-white'
                  : 'bg-surface border border-border text-text-secondary hover:text-text-primary'
              }`}
            >
              {CATEGORY_LABELS[cat]}
            </button>
          ))}
        </div>

        <div className="relative w-full md:w-64">
          <Search className="w-3.5 h-3.5 text-text-muted absolute left-2.5 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Filter packages, CLIs, models..."
            className="w-full h-8 pl-8 pr-3 rounded-lg border border-border bg-surface text-xs text-text-primary placeholder:text-text-muted focus:outline-none focus:border-border-focus"
          />
        </div>
      </div>

      {error && (
        <Card className="p-3 border-red-500/30 bg-red-500/10 text-xs text-red-400">{error}</Card>
      )}

      {/* Tools Inventory */}
      <Card className="divide-y divide-border overflow-hidden">
        {loading && tools.length === 0 ? (
          <div className="p-6 text-center text-xs text-text-muted">Inspecting local packages, CLIs, and models...</div>
        ) : filteredTools.length === 0 ? (
          <div className="p-6 text-center text-xs text-text-muted">No tools match the current filter.</div>
        ) : (
          filteredTools.map((tool) => (
            <div
              key={tool.id}
              data-testid={`tool-row-${tool.id}`}
              className="p-3.5 flex flex-col lg:flex-row lg:items-center justify-between gap-3"
            >
              <div className="space-y-1 min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-semibold text-text-primary">{tool.name}</span>
                  <Badge variant="default" className="text-[10px]">
                    {CATEGORY_LABELS[tool.category]}
                  </Badge>
                  <Badge
                    variant={
                      tool.installed ? 'success' : tool.required ? 'danger' : 'warning'
                    }
                    className="text-[10px]"
                  >
                    {tool.installed ? (tool.protected_from_delete ? 'Installed (Core)' : 'Installed') : tool.required ? 'Missing' : 'Optional'}
                  </Badge>
                  {tool.version && (
                    <span className="text-[11px] font-mono text-text-secondary">v{tool.version}</span>
                  )}
                  {tool.size_bytes > 0 && (
                    <span className="text-[11px] font-mono text-text-muted tabular-nums">
                      {formatBytes(tool.size_bytes)}
                    </span>
                  )}
                </div>
                <p className="text-[11px] text-text-secondary">{tool.description}</p>
                {tool.path && (
                  <p className="text-[10px] font-mono text-text-muted truncate" title={tool.path}>
                    {tool.path}
                  </p>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                {tool.allowed_actions.includes('install') && (
                  <Button
                    variant="primary"
                    size="sm"
                    disabled={isJobRunning}
                    onClick={() => void handleAction(tool, 'install')}
                    leftIcon={<Download className="w-3 h-3" />}
                  >
                    Install
                  </Button>
                )}
                {tool.allowed_actions.includes('upgrade') && (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={isJobRunning}
                    onClick={() => void handleAction(tool, 'upgrade')}
                    leftIcon={<ArrowUpCircle className="w-3 h-3" />}
                  >
                    Upgrade
                  </Button>
                )}
                {tool.allowed_actions.includes('reinstall') && (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={isJobRunning}
                    onClick={() => void handleAction(tool, 'reinstall')}
                    leftIcon={<RotateCcw className="w-3 h-3" />}
                  >
                    Reinstall
                  </Button>
                )}
                {tool.allowed_actions.includes('delete') && (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={isJobRunning}
                    onClick={() => void handleAction(tool, 'delete')}
                    leftIcon={<Trash2 className="w-3 h-3 text-red-400" />}
                  >
                    Delete
                  </Button>
                )}
              </div>
            </div>
          ))
        )}
      </Card>
    </div>
  );
};

export default DependencyToolsManager;
