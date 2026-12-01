import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowDown,
  ArrowRight,
  Bell,
  CalendarDays,
  Check,
  Clock,
  Film,
  Play,
  RefreshCw,
  Save,
  Send,
  Sliders,
  Sparkles,
} from 'lucide-react';
import { Badge, Button, Card, Input, Switch } from '../ui';
import { useAccount } from '../../context/AccountContext';
import {
  JOB_PLAIN_DESCRIPTIONS,
  NumberField,
  getSettingMeta,
} from './scheduleHelpers';

export type SettingValue = string | number | boolean;

export interface DiagramScheduleItem {
  id: string;
  job_type?: string | null;
  name: string;
  description?: string | null;
  cron_expression: string;
  enabled: boolean;
  timezone: string;
  settings: Record<string, SettingValue>;
  is_builtin: boolean;
  next_run_at?: string | null;
  last_run_at?: string | null;
  last_status?: string | null;
}

interface StyleOption {
  id: string;
  name: string;
}

interface WorkflowDiagramProps {
  schedules: DiagramScheduleItem[];
  stylesList: StyleOption[];
  runningJobId: string | null;
  togglingJobId: string | null;
  describeCron: (expr: string) => string;
  onUpdateSchedule: (
    id: string,
    patch: {
      enabled?: boolean;
      cron_expression?: string;
      timezone?: string;
      settings?: Record<string, SettingValue>;
    }
  ) => Promise<void>;
  onRunNow: (item: DiagramScheduleItem) => Promise<void>;
  onOpenAdvancedModal: (item: DiagramScheduleItem) => void;
}

interface StageConfig {
  key: string;
  stepBadge: string;
  title: string;
  subtitle: string;
  jobIds: string[];
  accent: string;
  icon: React.ReactNode;
}

const DAILY_CORE_STAGES: StageConfig[] = [
  {
    key: 'intake',
    stepBadge: 'PREP',
    title: 'Data & Trends Intake',
    subtitle: 'Yesterday sales, screenshots & Buffer views',
    jobIds: ['upload_reminder_daily', 'nightly_orders_sync', 'metrics_sync'],
    accent: 'border-sky-500/30 bg-sky-500/[0.04]',
    icon: <RefreshCw className="w-4 h-4 text-sky-500" />,
  },
  {
    key: 'plan',
    stepBadge: 'STEP 1',
    title: "Today's 6-Slot Plan",
    subtitle: 'Trends + zero-sales rotation → Telegram',
    jobIds: ['daily_planner'],
    accent: 'border-violet-500/30 bg-violet-500/[0.04]',
    icon: <CalendarDays className="w-4 h-4 text-violet-500" />,
  },
  {
    key: 'render',
    stepBadge: 'STEP 2',
    title: 'Generate Videos',
    subtitle: 'Render 6 videos → Review alert on finish',
    jobIds: ['video_render_pipeline'],
    accent: 'border-amber-500/30 bg-amber-500/[0.04]',
    icon: <Film className="w-4 h-4 text-amber-500" />,
  },
  {
    key: 'buffer',
    stepBadge: 'STEP 3',
    title: 'Upload to Buffer Queue',
    subtitle: 'Buffer posts on its 6 daily slots → Update',
    jobIds: ['buffer_poster_sync'],
    accent: 'border-emerald-500/30 bg-emerald-500/[0.04]',
    icon: <Send className="w-4 h-4 text-emerald-500" />,
  },
];

function extractDailyMinutes(expr: string): number | null {
  const parts = expr.trim().split(/\s+/);
  if (parts.length !== 5) return null;
  const [min, hour, dom, mon, dow] = parts;
  if (/^\d+$/.test(min) && /^\d+$/.test(hour) && dom === '*' && mon === '*' && dow === '*') {
    return Number(hour) * 60 + Number(min);
  }
  return null;
}

function toTimeInputValue(expr: string): string {
  const parts = expr.trim().split(/\s+/);
  if (parts.length !== 5) return '';
  const [min, hour, dom, mon, dow] = parts;
  if (/^\d+$/.test(min) && /^\d+$/.test(hour) && dom === '*' && mon === '*' && (dow === '*' || /^[0-6]$/.test(dow))) {
    return `${hour.padStart(2, '0')}:${min.padStart(2, '0')}`;
  }
  return '';
}

function applyTimeToDailyOrWeeklyCron(currentExpr: string, hhmm: string): string {
  const [hh, mm] = hhmm.split(':');
  const h = Number(hh);
  const m = Number(mm);
  if (!Number.isFinite(h) || !Number.isFinite(m)) return currentExpr;
  const parts = currentExpr.trim().split(/\s+/);
  if (parts.length === 5 && parts[2] === '*' && parts[3] === '*' && /^[0-6]$/.test(parts[4])) {
    return `${m} ${h} * * ${parts[4]}`;
  }
  return `${m} ${h} * * *`;
}

export const WorkflowDiagram: React.FC<WorkflowDiagramProps> = ({
  schedules,
  stylesList,
  runningJobId,
  togglingJobId,
  describeCron,
  onUpdateSchedule,
  onRunNow,
  onOpenAdvancedModal,
}) => {
  const { activeAccount } = useAccount();
  const isZernio = activeAccount?.publisher_provider === 'zernio';
  const coreStages = useMemo<StageConfig[]>(() => {
    if (!isZernio) return DAILY_CORE_STAGES;
    return DAILY_CORE_STAGES.map((st) =>
      st.key === 'buffer'
        ? {
            ...st,
            title: 'In-App Schedule → Zernio',
            subtitle: 'Autopilot dispatches slots directly to TikTok',
            jobIds: ['app_slot_dispatcher', 'buffer_poster_sync'],
          }
        : st
    );
  }, [isZernio]);

  const { scheduleById, scheduleByType } = useMemo(() => {
    const byId: Record<string, DiagramScheduleItem> = {};
    const byType: Record<string, DiagramScheduleItem> = {};
    schedules.forEach((s) => {
      byId[s.id] = s;
      const jt = s.job_type || s.id;
      if (!byType[jt]) {
        byType[jt] = s;
      }
    });
    return { scheduleById: byId, scheduleByType: byType };
  }, [schedules]);

  const [selectedJobId, setSelectedJobId] = useState<string>('daily_planner');
  const [draftCron, setDraftCron] = useState('');
  const [draftSettings, setDraftSettings] = useState<Record<string, SettingValue>>({});
  const [draftEnabled, setDraftEnabled] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [justSaved, setJustSaved] = useState(false);

  const coreIds = useMemo(
    () => new Set(coreStages.flatMap((st) => st.jobIds)),
    [coreStages]
  );
  const supportingJobs = useMemo(
    () => schedules.filter((s) => !coreIds.has(s.job_type || s.id)),
    [schedules, coreIds]
  );

  const selectedJob = scheduleById[selectedJobId] || scheduleByType[selectedJobId] || scheduleByType['daily_planner'] || schedules[0];

  useEffect(() => {
    if (!selectedJob) return;
    setDraftCron(selectedJob.cron_expression);
    setDraftSettings({ ...(selectedJob.settings || {}) });
    setDraftEnabled(selectedJob.enabled);
    setJustSaved(false);
  }, [selectedJob?.id, selectedJob?.cron_expression, selectedJob?.enabled, JSON.stringify(selectedJob?.settings || {})]);

  const sequenceChecks = useMemo(() => {
    const warnings: string[] = [];
    const plan = scheduleByType['daily_planner'];
    const render = scheduleByType['video_render_pipeline'];
    const buffer = scheduleByType['buffer_poster_sync'];
    const dispatcher = scheduleByType['app_slot_dispatcher'];

    if (plan && !plan.enabled) warnings.push('Step 1 (Daily Plan) is paused.');
    if (render && !render.enabled) warnings.push('Step 2 (Video Render) is paused.');
    if (isZernio) {
      if (dispatcher && !dispatcher.enabled) warnings.push('Step 3 (Zernio Auto-Post Dispatcher) is paused.');
    } else if (buffer && !buffer.enabled) {
      warnings.push('Step 3 (Buffer Upload) is paused.');
    }

    const tPlan = plan ? extractDailyMinutes(plan.cron_expression) : null;
    const tRender = render ? extractDailyMinutes(render.cron_expression) : null;
    const tBuffer = buffer ? extractDailyMinutes(buffer.cron_expression) : null;

    if (tPlan !== null && tRender !== null && tRender <= tPlan) {
      warnings.push('Video Render time should run AFTER Daily Plan time.');
    }
    if (!isZernio && tRender !== null && tBuffer !== null && tBuffer <= tRender) {
      warnings.push('Buffer Upload time should run AFTER Video Render has time to finish.');
    }
    return warnings;
  }, [scheduleByType, isZernio]);

  if (schedules.length === 0) return null;

  const isDirty =
    selectedJob &&
    (draftCron.trim() !== selectedJob.cron_expression.trim() ||
      draftEnabled !== selectedJob.enabled ||
      JSON.stringify(draftSettings) !== JSON.stringify(selectedJob.settings || {}));

  const timeValue = toTimeInputValue(draftCron);

  const handleSaveSelected = async () => {
    if (!selectedJob) return;
    setIsSaving(true);
    try {
      await onUpdateSchedule(selectedJob.id, {
        enabled: draftEnabled,
        cron_expression: draftCron.trim(),
        settings: draftSettings,
      });
      setJustSaved(true);
      setTimeout(() => setJustSaved(false), 1800);
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <Card className="p-4 sm:p-5 space-y-5">
      {/* Top Row */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div>
          <div className="flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-emerald-500" />
            <h2 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
              Interactive Daily Workflow Diagram
            </h2>
          </div>
          <p className="text-xs text-neutral-500 dark:text-neutral-400 mt-0.5">
            Click any block below to adjust its schedule time, toggle it on/off, or configure slots, notifications, and Buffer delivery.
          </p>
        </div>
        {sequenceChecks.length === 0 ? (
          <Badge variant="success" className="self-start sm:self-auto gap-1 text-[11px]">
            <Check className="w-3 h-3" />
            {isZernio ? 'Daily sequence aligned (Plan → Render → Zernio)' : 'Daily sequence aligned (Plan → Render → Buffer)'}
          </Badge>
        ) : (
          <Badge variant="warning" className="self-start sm:self-auto gap-1 text-[11px]">
            <AlertTriangle className="w-3 h-3" />
            {sequenceChecks[0]}
          </Badge>
        )}
      </div>

      {/* Connected Core Pipeline Nodes */}
      <div className="grid grid-cols-1 lg:grid-cols-[1fr_auto_1fr_auto_1fr_auto_1fr] items-stretch gap-2.5">
        {coreStages.map((stage, idx) => (
          <React.Fragment key={stage.key}>
            <div className={`rounded-xl border p-3 space-y-2.5 flex flex-col justify-between ${stage.accent}`}>
              <div>
                <div className="flex items-center justify-between gap-1.5">
                  <span className="inline-flex items-center gap-1.5 text-[10px] font-bold tracking-wider uppercase text-neutral-500 dark:text-neutral-400">
                    {stage.icon}
                    {stage.stepBadge}
                  </span>
                </div>
                <div className="text-xs font-semibold text-neutral-900 dark:text-neutral-100 mt-1">
                  {stage.title}
                </div>
                <div className="text-[11px] text-neutral-500 dark:text-neutral-400">
                  {stage.subtitle}
                </div>
              </div>

              <div className="space-y-1.5">
                {stage.jobIds.map((jid) => {
                  const job = scheduleByType[jid];
                  if (!job) return null;
                  const isSelected = selectedJob?.id === job.id;
                  return (
                    <div
                      key={job.id}
                      onClick={() => setSelectedJobId(job.id)}
                      role="button"
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          setSelectedJobId(job.id);
                        }
                      }}
                      className={`w-full text-left rounded-lg border px-2.5 py-2 transition-all cursor-pointer ${
                        isSelected
                          ? 'bg-white dark:bg-neutral-900 border-neutral-900 dark:border-white shadow-sm ring-1 ring-neutral-900/10 dark:ring-white/20'
                          : 'bg-white/80 dark:bg-neutral-900/60 border-black/[0.07] dark:border-white/[0.08] hover:border-neutral-400 dark:hover:border-neutral-600'
                      } ${!job.enabled ? 'opacity-65' : ''}`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[11px] font-semibold text-neutral-900 dark:text-neutral-100 truncate">
                          {job.name}
                        </span>
                        <span
                          className={`w-2 h-2 rounded-full shrink-0 ${
                            !job.enabled
                              ? 'bg-neutral-400'
                              : job.last_status === 'failed'
                              ? 'bg-red-500'
                              : 'bg-emerald-500'
                          }`}
                        />
                      </div>
                      <div className="flex items-center justify-between gap-2 mt-1 text-[10px] text-neutral-500 dark:text-neutral-400">
                        <span className="inline-flex items-center gap-1 font-mono">
                          <Clock className="w-2.5 h-2.5" />
                          {describeCron(job.cron_expression)}
                        </span>
                        <span>{job.enabled ? 'On' : 'Paused'}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            {idx < coreStages.length - 1 && (
              <div className="flex items-center justify-center py-0.5 lg:py-0 text-neutral-400">
                <ArrowRight className="hidden lg:block w-4 h-4 shrink-0" />
                <ArrowDown className="lg:hidden w-4 h-4 shrink-0" />
              </div>
            )}
          </React.Fragment>
        ))}
      </div>

      {/* Supporting Background & Weekly Jobs Strip */}
      {supportingJobs.length > 0 && (
        <div className="space-y-1.5">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-neutral-400">
            Background Sync, Weekly Reports & Custom Jobs
          </div>
          <div className="flex flex-wrap gap-1.5">
            {supportingJobs.map((job) => {
              const isSelected = selectedJob?.id === job.id;
              return (
                <button
                  key={job.id}
                  type="button"
                  onClick={() => setSelectedJobId(job.id)}
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-[11px] transition-all ${
                    isSelected
                      ? 'bg-neutral-900 text-white border-neutral-900 dark:bg-white dark:text-neutral-900 dark:border-white font-semibold'
                      : 'bg-neutral-50 dark:bg-white/[0.04] border-black/[0.08] dark:border-white/[0.08] text-neutral-700 dark:text-neutral-300 hover:border-neutral-400'
                  } ${!job.enabled ? 'opacity-60' : ''}`}
                >
                  <span
                    className={`w-1.5 h-1.5 rounded-full ${
                      job.enabled ? 'bg-emerald-500' : 'bg-neutral-400'
                    }`}
                  />
                  <span>{job.name}</span>
                  <span className="text-[10px] opacity-75">
                    {describeCron(job.cron_expression)}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Interactive Node Inspector */}
      {selectedJob && (
        <div className="rounded-xl border border-black/[0.08] dark:border-white/[0.1] bg-neutral-50/70 dark:bg-white/[0.02] p-3.5 sm:p-4 space-y-3.5">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 border-b border-black/[0.06] dark:border-white/[0.08] pb-3">
            <div className="space-y-1">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                  {selectedJob.name}
                </span>
                <span className="font-mono text-[10px] text-neutral-400">{selectedJob.id}</span>
                {selectedJob.last_status && (
                  <Badge
                    variant={
                      selectedJob.last_status === 'completed'
                        ? 'success'
                        : selectedJob.last_status === 'skipped'
                        ? 'warning'
                        : 'destructive'
                    }
                    className="text-[9px] uppercase"
                  >
                    Last: {selectedJob.last_status}
                  </Badge>
                )}
              </div>
              <p className="text-xs text-neutral-600 dark:text-neutral-300 leading-relaxed">
                {selectedJob.description || JOB_PLAIN_DESCRIPTIONS[selectedJob.job_type || selectedJob.id] || ''}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="flex items-center gap-2 px-2.5 py-1 rounded-lg border border-black/[0.08] dark:border-white/[0.08] bg-white dark:bg-neutral-900">
                <Switch
                  checked={draftEnabled}
                  disabled={togglingJobId === selectedJob.id}
                  onChange={() => setDraftEnabled((prev) => !prev)}
                  label={selectedJob.name}
                />
                <span className="text-[11px] font-medium text-neutral-700 dark:text-neutral-300">
                  {draftEnabled ? 'Active' : 'Paused'}
                </span>
              </div>

              <Button
                size="sm"
                variant="secondary"
                onClick={() => onRunNow(selectedJob)}
                disabled={runningJobId === selectedJob.id}
                className="h-8 text-xs gap-1"
              >
                <Play className={`w-3 h-3 fill-current ${runningJobId === selectedJob.id ? 'animate-spin' : ''}`} />
                {runningJobId === selectedJob.id ? 'Running...' : 'Run Now'}
              </Button>

              <Button
                size="sm"
                variant="secondary"
                onClick={() => onOpenAdvancedModal(selectedJob)}
                className="h-8 text-xs gap-1"
              >
                <Sliders className="w-3 h-3" />
                Full Settings
              </Button>

              <Button
                size="sm"
                variant={isDirty ? 'primary' : 'secondary'}
                onClick={handleSaveSelected}
                disabled={isSaving || !isDirty}
                className="h-8 text-xs gap-1"
              >
                {justSaved ? <Check className="w-3.5 h-3.5 text-emerald-500" /> : <Save className="w-3.5 h-3.5" />}
                {isSaving ? 'Saving...' : justSaved ? 'Saved' : 'Save Node'}
              </Button>
            </div>
          </div>

          {/* Interactive Timing + Parameters Grid */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
            {timeValue !== '' && (
              <div className="space-y-1">
                <label className="text-[11px] font-medium text-neutral-600 dark:text-neutral-300 flex items-center gap-1">
                  <Clock className="w-3 h-3" />
                  Run Time ({selectedJob.timezone})
                </label>
                <input
                  type="time"
                  value={timeValue}
                  onChange={(e) => {
                    if (e.target.value) {
                      setDraftCron(applyTimeToDailyOrWeeklyCron(draftCron, e.target.value));
                    }
                  }}
                  className="w-full h-8 rounded-xl border border-black/[0.12] dark:border-white/[0.12] bg-white dark:bg-neutral-900 px-2.5 text-xs font-mono text-neutral-900 dark:text-neutral-100"
                />
              </div>
            )}

            <div className="space-y-1">
              <label className="text-[11px] font-medium text-neutral-600 dark:text-neutral-300">
                Cron Expression
              </label>
              <Input
                value={draftCron}
                onChange={(e) => setDraftCron(e.target.value)}
                className="h-8 font-mono text-xs"
              />
              <div className="text-[10px] text-neutral-400">{describeCron(draftCron)}</div>
            </div>

            {Object.entries(draftSettings)
              .filter(([k]) => !['retry_on_failure', 'max_retries', 'timeout_minutes', 'safe_mode_skip_missed'].includes(k))
              .map(([key, val]) => {
                const meta = getSettingMeta(key);
                if (typeof val === 'boolean') {
                  return (
                    <div
                      key={key}
                      className="flex items-center justify-between gap-2 rounded-lg border border-black/[0.08] dark:border-white/[0.08] bg-white dark:bg-neutral-900 px-3 py-2"
                    >
                      <div className="min-w-0">
                        <span className="text-[11px] font-medium text-neutral-800 dark:text-neutral-200 flex items-center gap-1.5">
                          {key === 'notify_telegram' && <Bell className="w-3 h-3 text-sky-500 shrink-0" />}
                          {meta.label}
                        </span>
                        <p className="text-[10px] text-neutral-500 dark:text-neutral-400 mt-0.5 leading-snug">
                          {meta.hint}
                        </p>
                      </div>
                      <Switch
                        checked={val}
                        onChange={() => setDraftSettings({ ...draftSettings, [key]: !val })}
                        label={meta.label}
                      />
                    </div>
                  );
                }

                if (key === 'default_style_id') {
                  return (
                    <div key={key} className="space-y-1">
                      <label className="text-[11px] font-medium text-neutral-700 dark:text-neutral-200">
                        {meta.label}
                      </label>
                      <select
                        value={String(val)}
                        onChange={(e) => setDraftSettings({ ...draftSettings, [key]: e.target.value })}
                        className="w-full h-8 rounded-xl border border-black/[0.12] dark:border-white/[0.12] bg-white dark:bg-neutral-900 px-2 text-xs text-neutral-900 dark:text-neutral-100"
                      >
                        <option value="default">System Default Style</option>
                        <option value="random">Random Rotation</option>
                        {stylesList.map((st) => (
                          <option key={st.id} value={st.id}>
                            {st.name}
                          </option>
                        ))}
                      </select>
                      <div className="text-[10px] text-neutral-500 dark:text-neutral-400">{meta.hint}</div>
                    </div>
                  );
                }

                if (key === 'publish_mode') {
                  return (
                    <div key={key} className="space-y-1">
                      <label className="text-[11px] font-medium text-neutral-700 dark:text-neutral-200">
                        {meta.label}
                      </label>
                      <select
                        value={String(val)}
                        onChange={(e) => setDraftSettings({ ...draftSettings, [key]: e.target.value })}
                        className="w-full h-8 rounded-xl border border-black/[0.12] dark:border-white/[0.12] bg-white dark:bg-neutral-900 px-2 text-xs text-neutral-900 dark:text-neutral-100"
                      >
                        <option value="queue">Buffer Queue (Recommended — Buffer schedules)</option>
                        <option value="exact">Exact Slot Schedule Time</option>
                        <option value="draft">Save as Draft</option>
                      </select>
                      <div className="text-[10px] text-neutral-500 dark:text-neutral-400">{meta.hint}</div>
                    </div>
                  );
                }

                if (typeof val === 'number') {
                  return (
                    <div key={key} className="space-y-1">
                      <label className="text-[11px] font-medium text-neutral-700 dark:text-neutral-200">
                        {meta.label}
                        {meta.unit ? ` (${meta.unit})` : ''}
                      </label>
                      <NumberField
                        value={val}
                        min={meta.min}
                        max={meta.max}
                        fallback={meta.min ?? 0}
                        onChange={(next) => setDraftSettings({ ...draftSettings, [key]: next })}
                        ariaLabel={meta.label}
                        className="h-8 font-mono text-xs tabular-nums"
                      />
                      <div className="text-[10px] text-neutral-500 dark:text-neutral-400">{meta.hint}</div>
                    </div>
                  );
                }

                return (
                  <div key={key} className="space-y-1">
                    <label className="text-[11px] font-medium text-neutral-700 dark:text-neutral-200">
                      {meta.label}
                    </label>
                    <Input
                      value={String(val)}
                      onChange={(e) => setDraftSettings({ ...draftSettings, [key]: e.target.value })}
                      className="h-8 text-xs"
                    />
                    <div className="text-[10px] text-neutral-500 dark:text-neutral-400">{meta.hint}</div>
                  </div>
                );
              })}
          </div>
        </div>
      )}
    </Card>
  );
};
