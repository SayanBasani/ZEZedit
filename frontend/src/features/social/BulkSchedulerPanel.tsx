import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  CalendarClock,
  CheckCircle2,
  Clock,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  Send,
  XCircle,
} from 'lucide-react';
import { Button } from '../../components/ui/Button';
import { Badge } from '../../components/ui/Badge';
import {
  cancelBulkJob,
  createBulkBatch,
  fetchProjectExports,
  fetchProjects,
  listBulkBatches,
  pauseBulkBatch,
  pauseBulkJob,
  recoverOverdueBulkJob,
  reorderBulkBatch,
  resumeBulkBatch,
  resumeBulkJob,
  retryBulkJob,
  validateBulkSchedule,
} from '../../services/apiClient';
import {
  BulkBatchValidateResponse,
  BulkScheduleItemInput,
  BulkScheduleMode,
  PublicationBatchResponse,
  ScheduledPublicationResponse,
  SocialAccountResponse,
} from '../../types/social';

interface CompletedExportOption {
  project_id: string;
  project_name: string;
  export_id: string;
  title: string;
  aspect_ratio: string;
}

interface ItemDraftConfig {
  selected: boolean;
  platforms: Record<'youtube' | 'facebook' | 'instagram', boolean>;
  accounts: Record<'youtube' | 'facebook' | 'instagram', string>;
  privacy: Record<'youtube' | 'facebook' | 'instagram', 'private' | 'unlisted' | 'public'>;
  titles: Record<'youtube' | 'facebook' | 'instagram', string>;
  descriptions: Record<'youtube' | 'facebook' | 'instagram', string>;
  customTimes: Record<'youtube' | 'facebook' | 'instagram', string>;
}

const INTERVAL_OPTIONS = [
  { value: 5, label: 'Every 5 minutes' },
  { value: 15, label: 'Every 15 minutes' },
  { value: 30, label: 'Every 30 minutes' },
  { value: 60, label: 'Every 1 hour' },
  { value: 360, label: 'Every 6 hours' },
  { value: 720, label: 'Every 12 hours' },
  { value: 1440, label: 'Every 1 day' },
];

const COMMON_TIMEZONES = [
  'UTC',
  'America/New_York',
  'America/Chicago',
  'America/Denver',
  'America/Los_Angeles',
  'Europe/London',
  'Europe/Berlin',
  'Asia/Kolkata',
  'Asia/Tokyo',
  'Australia/Sydney',
];

function statusVariant(status: string): 'success' | 'warning' | 'danger' | 'info' | 'default' {
  if (status === 'published' || status === 'scheduled_on_platform' || status === 'completed') return 'success';
  if (status === 'failed' || status === 'blocked' || status === 'requires_user_action' || status === 'overdue') return 'danger';
  if (status === 'paused' || status === 'outcome_unknown' || status === 'partially_failed') return 'warning';
  if (status === 'publishing' || status === 'running' || status === 'scheduled') return 'info';
  return 'default';
}

export const BulkSchedulerPanel: React.FC<{
  accounts: SocialAccountResponse[];
  initialBatches?: PublicationBatchResponse[];
  initialExports?: CompletedExportOption[];
}> = ({ accounts, initialBatches, initialExports }) => {
  const detectedTz = useMemo(() => {
    try {
      const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
      if (tz && (tz.toLowerCase() === 'asia/calcutta' || tz.toLowerCase() === 'calcutta')) {
        return 'Asia/Kolkata';
      }
      return tz || 'UTC';
    } catch {
      return 'UTC';
    }
  }, []);

  const timezoneOptions = useMemo(() => {
    return Array.from(new Set([detectedTz, ...COMMON_TIMEZONES]));
  }, [detectedTz]);

  const [exportsList, setExportsList] = useState<CompletedExportOption[]>(initialExports || []);
  const [drafts, setDrafts] = useState<Record<string, ItemDraftConfig>>({});
  const [batches, setBatches] = useState<PublicationBatchResponse[]>(initialBatches || []);
  const [loading, setLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [toastMsg, setToastMsg] = useState<string | null>(null);
  const [validationRes, setValidationRes] = useState<BulkBatchValidateResponse | null>(null);

  const [batchName, setBatchName] = useState('Scheduled Release Batch');
  const [scheduleMode, setScheduleMode] = useState<BulkScheduleMode>('sequential');
  const [intervalMinutes, setIntervalMinutes] = useState<number>(60);
  const [selectedTz, setSelectedTz] = useState<string>(detectedTz);
  const [startAt, setStartAt] = useState<string>(() => {
    const d = new Date(Date.now() + 30 * 60 * 1000);
    return d.toISOString().slice(0, 16);
  });
  const [confirmed, setConfirmed] = useState(false);
  const [idempotencyKey, setIdempotencyKey] = useState(
    () => `spbatch_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
  );

  const defaultAccountFor = (plat: 'youtube' | 'facebook' | 'instagram'): string => {
    return accounts.find((a) => a.platform === plat)?.id || '';
  };

  const loadAll = async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [projRes, batchRes] = await Promise.all([
        initialExports ? Promise.resolve(null) : fetchProjects(),
        listBulkBatches(25),
      ]);
      setBatches(batchRes);
      if (projRes) {
        const collected: CompletedExportOption[] = [];
        for (const p of projRes.items.slice(0, 10)) {
          try {
            const exps = await fetchProjectExports(p.id);
            for (const ex of exps.items) {
              if (ex.status === 'completed') {
                collected.push({
                  project_id: p.id,
                  project_name: p.name,
                  export_id: ex.id,
                  title: ex.title || ex.output_filename || ex.id,
                  aspect_ratio: ex.target_aspect_ratio,
                });
              }
            }
          } catch {
            // Skip inaccessible project exports
          }
        }
        setExportsList(collected);
      }
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to load bulk scheduling state.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!initialBatches) {
      void loadAll();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    setDrafts((prev) => {
      const next = { ...prev };
      for (const exp of exportsList) {
        if (!next[exp.export_id]) {
          next[exp.export_id] = {
            selected: false,
            platforms: { youtube: true, facebook: false, instagram: false },
            accounts: {
              youtube: defaultAccountFor('youtube'),
              facebook: defaultAccountFor('facebook'),
              instagram: defaultAccountFor('instagram'),
            },
            privacy: { youtube: 'private', facebook: 'public', instagram: 'public' },
            titles: { youtube: exp.title, facebook: exp.title, instagram: exp.title },
            descriptions: {
              youtube: `${exp.title} — Published via ZEZEdit`,
              facebook: `${exp.title} — Published via ZEZEdit`,
              instagram: `${exp.title} — Published via ZEZEdit`,
            },
            customTimes: { youtube: startAt, facebook: startAt, instagram: startAt },
          };
        }
      }
      return next;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [exportsList, accounts]);

  const plannedItems: BulkScheduleItemInput[] = useMemo(() => {
    const items: BulkScheduleItemInput[] = [];
    for (const exp of exportsList) {
      const cfg = drafts[exp.export_id];
      if (!cfg?.selected) continue;
      (['youtube', 'facebook', 'instagram'] as const).forEach((plat) => {
        if (!cfg.platforms[plat] || !cfg.accounts[plat]) return;
        items.push({
          project_id: exp.project_id,
          export_id: exp.export_id,
          account_id: cfg.accounts[plat],
          platform: plat,
          privacy_status: cfg.privacy[plat],
          metadata:
            plat === 'youtube'
              ? { title: cfg.titles[plat], description: cfg.descriptions[plat] }
              : plat === 'facebook'
              ? { description: cfg.descriptions[plat] }
              : { caption: cfg.descriptions[plat] },
          custom_scheduled_at: scheduleMode === 'custom' ? cfg.customTimes[plat] : undefined,
        });
      });
    }
    return items;
  }, [exportsList, drafts, scheduleMode]);

  const handleValidate = async () => {
    if (plannedItems.length === 0) return;
    setErrorMsg(null);
    try {
      const res = await validateBulkSchedule(plannedItems);
      setValidationRes(res);
    } catch (err: any) {
      setErrorMsg(err?.message || 'Eligibility validation failed.');
    }
  };

  const handleSubmitBatch = async () => {
    if (plannedItems.length === 0 || !confirmed) return;
    setSubmitting(true);
    setErrorMsg(null);
    setToastMsg(null);
    try {
      const created = await createBulkBatch({
        name: batchName.trim() || 'Scheduled Release Batch',
        idempotency_key: idempotencyKey,
        schedule_mode: scheduleMode,
        interval_minutes: scheduleMode === 'sequential' ? intervalMinutes : undefined,
        timezone: selectedTz,
        start_at: scheduleMode === 'sequential' ? startAt : undefined,
        confirmed_by_user: true,
        items: plannedItems,
      });
      setBatches((prev) => [created, ...prev.filter((b) => b.id !== created.id)]);
      setToastMsg(`Batch "${created.name}" created with ${created.jobs.length} job(s).`);
      setConfirmed(false);
      setIdempotencyKey(`spbatch_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`);
      setValidationRes(null);
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to create scheduled batch.');
    } finally {
      setSubmitting(false);
    }
  };

  const runAction = async (fn: () => Promise<any>, successText: string) => {
    setErrorMsg(null);
    setToastMsg(null);
    try {
      await fn();
      setToastMsg(successText);
      const updated = await listBulkBatches(25);
      setBatches(updated);
    } catch (err: any) {
      setErrorMsg(err?.message || 'Action failed.');
    }
  };

  const moveJob = (batch: PublicationBatchResponse, jobIndex: number, dir: -1 | 1) => {
    const targetIdx = jobIndex + dir;
    if (targetIdx < 0 || targetIdx >= batch.jobs.length) return;
    const ids = batch.jobs.map((j) => j.id);
    const [moved] = ids.splice(jobIndex, 1);
    ids.splice(targetIdx, 0, moved);
    void runAction(() => reorderBulkBatch(batch.id, ids), 'Updated job execution order.');
  };

  return (
    <div className="space-y-6">
      <div className="p-4 rounded-xl bg-slate-900 border border-slate-800 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-bold text-white flex items-center gap-2">
              <CalendarClock className="w-4 h-4 text-indigo-400" />
              Bulk Publishing &amp; Local Scheduler
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              Schedule multiple exports across YouTube, Facebook Pages, and Instagram Reels. Local scheduled jobs execute while ZEZEdit is running; overdue jobs missed during sleep/shutdown require explicit recovery.
            </p>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void loadAll()}
            disabled={loading}
            leftIcon={<RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />}
          >
            Refresh Queue
          </Button>
        </div>

        {errorMsg && (
          <div className="p-3 rounded-lg bg-red-950/60 border border-red-800/60 text-xs text-red-200 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-red-400 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}
        {toastMsg && (
          <div className="p-3 rounded-lg bg-emerald-950/60 border border-emerald-800/60 text-xs text-emerald-200 flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
            <span>{toastMsg}</span>
          </div>
        )}
      </div>

      {/* Step 1: Select Completed Exports & Per-Platform Metadata */}
      <div className="p-4 rounded-xl bg-slate-900 border border-slate-800 space-y-3">
        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-300">
          1. Select Exports, Destinations &amp; Platform Metadata
        </h3>

        {exportsList.length === 0 ? (
          <div className="p-4 rounded-lg bg-slate-950 border border-slate-800 text-xs text-slate-400">
            No completed exports found. Render an export in a project first to schedule bulk publishing.
          </div>
        ) : (
          <div className="space-y-3">
            {exportsList.map((exp) => {
              const cfg = drafts[exp.export_id];
              if (!cfg) return null;
              return (
                <div
                  key={exp.export_id}
                  className={`p-3 rounded-lg border space-y-3 ${
                    cfg.selected ? 'bg-indigo-950/20 border-indigo-500/50' : 'bg-slate-950 border-slate-800'
                  }`}
                >
                  <label className="flex items-center justify-between gap-2 cursor-pointer">
                    <div className="flex items-center gap-2 min-w-0">
                      <input
                        type="checkbox"
                        checked={cfg.selected}
                        onChange={(e) =>
                          setDrafts((prev) => ({
                            ...prev,
                            [exp.export_id]: { ...cfg, selected: e.target.checked },
                          }))
                        }
                        className="rounded bg-slate-900 border-slate-700 text-indigo-500"
                      />
                      <span className="text-xs font-semibold text-white truncate">{exp.title}</span>
                    </div>
                    <span className="text-[10px] font-mono text-slate-400 shrink-0">
                      {exp.project_name} • {exp.aspect_ratio}
                    </span>
                  </label>

                  {cfg.selected && (
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 pt-2 border-t border-slate-800">
                      {(['youtube', 'facebook', 'instagram'] as const).map((plat) => {
                        const platAccounts = accounts.filter((a) => a.platform === plat);
                        const enabled = cfg.platforms[plat];
                        return (
                          <div key={plat} className="p-2.5 rounded-lg bg-slate-900/90 border border-slate-800 space-y-2 text-xs">
                            <label className="flex items-center justify-between font-semibold text-slate-200 capitalize cursor-pointer">
                              <span className="flex items-center gap-1.5">
                                <input
                                  type="checkbox"
                                  checked={enabled}
                                  onChange={(e) =>
                                    setDrafts((prev) => ({
                                      ...prev,
                                      [exp.export_id]: {
                                        ...cfg,
                                        platforms: { ...cfg.platforms, [plat]: e.target.checked },
                                      },
                                    }))
                                  }
                                />
                                {plat}
                              </span>
                              <span className="text-[10px] text-slate-400">
                                {platAccounts.length} connected
                              </span>
                            </label>

                            {enabled && (
                              <div className="space-y-1.5">
                                <select
                                  aria-label={`${exp.title} ${plat} account`}
                                  value={cfg.accounts[plat]}
                                  onChange={(e) =>
                                    setDrafts((prev) => ({
                                      ...prev,
                                      [exp.export_id]: {
                                        ...cfg,
                                        accounts: { ...cfg.accounts, [plat]: e.target.value },
                                      },
                                    }))
                                  }
                                  className="w-full rounded bg-slate-950 border border-slate-700 px-2 py-1 text-[11px] text-slate-200"
                                >
                                  <option value="">Select {plat} account...</option>
                                  {platAccounts.map((a) => (
                                    <option key={a.id} value={a.id}>
                                      {a.user_label || a.account_name}
                                    </option>
                                  ))}
                                </select>

                                {plat === 'youtube' && (
                                  <input
                                    type="text"
                                    value={cfg.titles.youtube}
                                    onChange={(e) =>
                                      setDrafts((prev) => ({
                                        ...prev,
                                        [exp.export_id]: {
                                          ...cfg,
                                          titles: { ...cfg.titles, youtube: e.target.value },
                                        },
                                      }))
                                    }
                                    placeholder="YouTube Title"
                                    className="w-full rounded bg-slate-950 border border-slate-700 px-2 py-1 text-[11px] text-slate-200"
                                  />
                                )}

                                <textarea
                                  rows={2}
                                  value={cfg.descriptions[plat]}
                                  onChange={(e) =>
                                    setDrafts((prev) => ({
                                      ...prev,
                                      [exp.export_id]: {
                                        ...cfg,
                                        descriptions: { ...cfg.descriptions, [plat]: e.target.value },
                                      },
                                    }))
                                  }
                                  placeholder={plat === 'instagram' ? 'Instagram Caption' : 'Description'}
                                  className="w-full rounded bg-slate-950 border border-slate-700 px-2 py-1 text-[11px] text-slate-200"
                                />

                                {scheduleMode === 'custom' && (
                                  <input
                                    type="datetime-local"
                                    value={cfg.customTimes[plat]}
                                    onChange={(e) =>
                                      setDrafts((prev) => ({
                                        ...prev,
                                        [exp.export_id]: {
                                          ...cfg,
                                          customTimes: { ...cfg.customTimes, [plat]: e.target.value },
                                        },
                                      }))
                                    }
                                    className="w-full rounded bg-slate-950 border border-slate-700 px-2 py-1 text-[11px] text-slate-200"
                                  />
                                )}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Step 2: Schedule Mode, Timezone & Confirmation */}
      <div className="p-4 rounded-xl bg-slate-900 border border-slate-800 space-y-3">
        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-300">
          2. Schedule Cadence, Timezone &amp; Review ({plannedItems.length} jobs)
        </h3>

        <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
          <div>
            <label className="block text-[11px] text-slate-400 mb-1">Batch Name</label>
            <input
              type="text"
              value={batchName}
              onChange={(e) => setBatchName(e.target.value)}
              className="w-full rounded bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-slate-200"
            />
          </div>
          <div>
            <label className="block text-[11px] text-slate-400 mb-1">Schedule Mode</label>
            <select
              aria-label="Schedule Mode"
              value={scheduleMode}
              onChange={(e) => setScheduleMode(e.target.value as BulkScheduleMode)}
              className="w-full rounded bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-slate-200"
            >
              <option value="immediate">Publish Now</option>
              <option value="sequential">Sequential Intervals</option>
              <option value="custom">Custom Per-Job Dates</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] text-slate-400 mb-1">Timezone</label>
            <select
              aria-label="Timezone"
              value={selectedTz}
              onChange={(e) => setSelectedTz(e.target.value)}
              className="w-full rounded bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-slate-200"
            >
              {timezoneOptions.map((tz) => (
                <option key={tz} value={tz}>
                  {tz}
                </option>
              ))}
            </select>
          </div>
          {scheduleMode === 'sequential' && (
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Start At</label>
                <input
                  type="datetime-local"
                  value={startAt}
                  onChange={(e) => setStartAt(e.target.value)}
                  className="w-full rounded bg-slate-950 border border-slate-700 px-2 py-1.5 text-slate-200"
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-400 mb-1">Interval</label>
                <select
                  aria-label="Interval"
                  value={intervalMinutes}
                  onChange={(e) => setIntervalMinutes(Number(e.target.value))}
                  className="w-full rounded bg-slate-950 border border-slate-700 px-2 py-1.5 text-slate-200"
                >
                  {INTERVAL_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          )}
        </div>

        {validationRes && (
          <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 space-y-1.5 text-xs">
            <div className="font-semibold text-slate-200">
              Preflight Eligibility: {validationRes.all_eligible ? 'All Eligible' : 'Issues Detected'}
            </div>
            {validationRes.items
              .filter((i) => !i.eligible)
              .map((i, idx) => (
                <div key={idx} className="text-amber-300 flex items-center gap-1.5">
                  <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                  <span>
                    {i.platform.toUpperCase()} ({i.export_id}): {i.reason_message}
                  </span>
                </div>
              ))}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-800">
          <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
              className="rounded bg-slate-950 border-slate-700 text-indigo-500"
            />
            I confirm these {plannedItems.length} scheduled publication(s) and reviewed each platform&apos;s metadata.
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={plannedItems.length === 0}
              onClick={() => void handleValidate()}
            >
              Validate Eligibility
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={plannedItems.length === 0 || !confirmed || submitting}
              onClick={() => void handleSubmitBatch()}
              leftIcon={<Send className="w-3.5 h-3.5" />}
            >
              {submitting ? 'Scheduling...' : 'Confirm & Schedule Batch'}
            </Button>
          </div>
        </div>
      </div>

      {/* Step 3: Persisted Batches & Per-Job Controls */}
      <div className="space-y-4">
        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-300">
          3. Scheduled Batches &amp; Job Queue ({batches.length})
        </h3>
        {batches.length === 0 ? (
          <div className="p-4 rounded-xl bg-slate-900 border border-slate-800 text-xs text-slate-400">
            No scheduled batches yet.
          </div>
        ) : (
          batches.map((batch) => (
            <div key={batch.id} className="p-4 rounded-xl bg-slate-900 border border-slate-800 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="space-y-0.5">
                  <div className="text-sm font-bold text-white flex flex-wrap items-center gap-2">
                    <span>{batch.name}</span>
                    <Badge variant={statusVariant(batch.status)}>{batch.status}</Badge>
                  </div>
                  <div className="text-[11px] text-slate-400 font-mono">
                    {batch.id} • {batch.schedule_mode} • TZ: {batch.timezone}
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => void runAction(() => pauseBulkBatch(batch.id), 'Batch paused.')}
                    leftIcon={<Pause className="w-3 h-3" />}
                  >
                    Pause Batch
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => void runAction(() => resumeBulkBatch(batch.id), 'Batch resumed.')}
                    leftIcon={<Play className="w-3 h-3" />}
                  >
                    Resume Batch
                  </Button>
                </div>
              </div>

              <div className="space-y-2">
                {batch.jobs.map((job: ScheduledPublicationResponse, idx: number) => {
                  const canPause = job.status === 'scheduled' || job.status === 'overdue';
                  const canResume = job.status === 'paused';
                  const canCancel = !['publishing', 'published', 'scheduled_on_platform', 'cancelled'].includes(job.status);
                  const canReorder = ['scheduled', 'paused', 'overdue'].includes(job.status);
                  const canRetry = ['failed', 'blocked', 'requires_user_action', 'outcome_unknown'].includes(job.status);
                  return (
                    <div
                      key={job.id}
                      className="p-3 rounded-lg bg-slate-950 border border-slate-800 flex flex-col md:flex-row md:items-center justify-between gap-3 text-xs"
                    >
                      <div className="space-y-1 min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-bold text-white capitalize">{job.platform}</span>
                          <span className="text-slate-300 truncate">
                            {job.export_title || job.export_id} → {job.account_name || job.account_id}
                          </span>
                          <Badge variant={statusVariant(job.status)}>{job.status}</Badge>
                        </div>
                        <div className="text-[11px] text-slate-400 flex flex-wrap items-center gap-3">
                          <span className="flex items-center gap-1">
                            <Clock className="w-3 h-3" />
                            {job.scheduled_at_utc} ({job.timezone})
                          </span>
                          <span>Attempts: {job.attempt_count}</span>
                        </div>
                        {job.last_error_message && (
                          <div className="text-[11px] text-amber-300">
                            {job.last_error_code ? `[${job.last_error_code}] ` : ''}
                            {job.last_error_message}
                          </div>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                        {canReorder && (
                          <>
                            <Button
                              variant="outline"
                              size="sm"
                              aria-label={`Move ${job.id} up`}
                              disabled={idx === 0}
                              onClick={() => moveJob(batch, idx, -1)}
                            >
                              <ArrowUp className="w-3 h-3" />
                            </Button>
                            <Button
                              variant="outline"
                              size="sm"
                              aria-label={`Move ${job.id} down`}
                              disabled={idx === batch.jobs.length - 1}
                              onClick={() => moveJob(batch, idx, 1)}
                            >
                              <ArrowDown className="w-3 h-3" />
                            </Button>
                          </>
                        )}
                        {canPause && (
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => void runAction(() => pauseBulkJob(job.id), 'Job paused.')}
                          >
                            Pause
                          </Button>
                        )}
                        {canResume && (
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => void runAction(() => resumeBulkJob(job.id), 'Job resumed.')}
                          >
                            Resume
                          </Button>
                        )}
                        {job.status === 'overdue' && (
                          <Button
                            variant="primary"
                            size="sm"
                            onClick={() =>
                              void runAction(
                                () => recoverOverdueBulkJob(job.id, 'publish_now'),
                                'Overdue job queued for immediate execution.'
                              )
                            }
                          >
                            Publish Overdue Now
                          </Button>
                        )}
                        {canRetry && (
                          <Button
                            variant="primary"
                            size="sm"
                            onClick={() => void runAction(() => retryBulkJob(job.id), 'Job retry dispatched.')}
                            leftIcon={<RotateCcw className="w-3 h-3" />}
                          >
                            Retry
                          </Button>
                        )}
                        {canCancel && (
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => void runAction(() => cancelBulkJob(job.id), 'Job cancelled.')}
                            leftIcon={<XCircle className="w-3 h-3" />}
                          >
                            Cancel
                          </Button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
};
