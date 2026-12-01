import React, { useState, useEffect, useMemo } from 'react';
import { Link } from 'react-router-dom';
import {
  Clock,
  Play,
  Save,
  Check,
  RefreshCw,
  Layers,
  Sliders,
  Plus,
  Trash2,
  RotateCcw,
  X,
  Search,
  Power,
  AlertCircle,
  CheckCircle2,
  CalendarClock,
  Terminal,
  ShieldCheck,
} from 'lucide-react';
import { useWorkspace } from '../context/WorkspaceContext';
import {
  Button,
  Card,
  Input,
  Badge,
  Table,
  PageHeader,
  PageContainer,
  SectionGroup,
  StatCard,
  Switch,
  EmptyState,
  HeroSummaryBand,
  PageGuideBanner,
  ConfirmDialog,
  useToast,
  ToastContainer,
} from '../components/ui';
import { Timeline24hStrip } from '../components/ui/Charts';
import { WorkflowDiagram } from '../components/schedules/WorkflowDiagram';
import {
  JOB_PLAIN_DESCRIPTIONS,
  NumberField,
  describeCronReadable,
  formatCompactSettingBadges,
  getSettingMeta,
} from '../components/schedules/scheduleHelpers';
import { api } from '../api/client';

type SettingValue = string | number | boolean;

interface ScheduleItem {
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

const TIMEZONES = [
  'Asia/Manila',
  'UTC',
  'Asia/Singapore',
  'Asia/Tokyo',
  'Asia/Jakarta',
  'America/Los_Angeles',
  'America/New_York',
  'Europe/London',
];

const WEEKDAYS = [
  { label: 'Sunday', value: '0' },
  { label: 'Monday', value: '1' },
  { label: 'Tuesday', value: '2' },
  { label: 'Wednesday', value: '3' },
  { label: 'Thursday', value: '4' },
  { label: 'Friday', value: '5' },
  { label: 'Saturday', value: '6' },
];

function formatUtcTimestamp(iso?: string | null): string {
  if (!iso) return '—';
  const normalized = iso.endsWith('Z') || /[+-]\d{2}:\d{2}$/.test(iso) ? iso : `${iso}Z`;
  const d = new Date(normalized);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });
}

function describeCron(expr: string): string {
  return describeCronReadable(expr);
}

type PresetMode = 'interval' | 'hourly' | 'daily' | 'weekly' | 'custom';

function parseCronToBuilder(expr: string): {
  mode: PresetMode;
  intervalMin: number;
  minute: number;
  hour: number;
  weekday: string;
} {
  const parts = expr.trim().split(/\s+/);
  if (parts.length === 5) {
    const [min, hour, dom, mon, dow] = parts;
    if (min.startsWith('*/') && hour === '*' && dom === '*' && mon === '*' && dow === '*') {
      const iv = Number(min.slice(2));
      if (Number.isFinite(iv) && iv >= 1 && iv <= 59) {
        return { mode: 'interval', intervalMin: iv, minute: 0, hour: 0, weekday: '0' };
      }
    }
    if (/^\d+$/.test(min) && hour === '*' && dom === '*' && mon === '*' && dow === '*') {
      return { mode: 'hourly', intervalMin: 5, minute: Number(min), hour: 0, weekday: '0' };
    }
    if (/^\d+$/.test(min) && /^\d+$/.test(hour) && dom === '*' && mon === '*' && dow === '*') {
      return { mode: 'daily', intervalMin: 5, minute: Number(min), hour: Number(hour), weekday: '0' };
    }
    if (/^\d+$/.test(min) && /^\d+$/.test(hour) && dom === '*' && mon === '*' && /^[0-6]$/.test(dow)) {
      return { mode: 'weekly', intervalMin: 5, minute: Number(min), hour: Number(hour), weekday: dow };
    }
  }
  return { mode: 'custom', intervalMin: 5, minute: 0, hour: 0, weekday: '0' };
}

interface EditorDraft {
  isNew: boolean;
  id: string;
  name: string;
  description: string;
  cron_expression: string;
  enabled: boolean;
  timezone: string;
  is_builtin: boolean;
  settings: Record<string, SettingValue>;
}

export const SchedulesPage: React.FC = () => {
  const { timezone, timezones: workspaceTimezones, liveClock } = useWorkspace();
  const [schedules, setSchedules] = useState<ScheduleItem[]>([]);
  const [confirmDeleteSched, setConfirmDeleteSched] = useState<ScheduleItem | null>(null);
  const [deletingSched, setDeletingSched] = useState(false);
  const [stylesList, setStylesList] = useState<StyleOption[]>([]);
  const [cronDrafts, setCronDrafts] = useState<Record<string, string>>({});
  const [isLoading, setIsLoading] = useState(true);
  const [runningJobId, setRunningJobId] = useState<string | null>(null);
  const [savedJobId, setSavedJobId] = useState<string | null>(null);
  const [togglingJobId, setTogglingJobId] = useState<string | null>(null);
  const [isChainRunning, setIsChainRunning] = useState(false);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [safeMode, setSafeMode] = useState<{
    enabled: boolean;
    missed_grace_minutes: number;
    min_post_spacing_minutes: number;
  }>({
    enabled: true,
    missed_grace_minutes: 10,
    min_post_spacing_minutes: 15,
  });
  const [savingSafeMode, setSavingSafeMode] = useState(false);

  const [filterStatus, setFilterStatus] = useState<'all' | 'active' | 'paused'>('all');
  const [search, setSearch] = useState('');
  const [alert, setAlert] = useState<{ type: 'success' | 'error'; text: string } | null>(null);

  const toast = useToast();
  const [lastRunResult, setLastRunResult] = useState<{
    jobName: string;
    runId: string;
    status: string;
    summary?: string | null;
    logs: { id: number; timestamp: string; level: string; message: string }[];
  } | null>(null);
  const [showRunLogsModal, setShowRunLogsModal] = useState(false);

  // Full Edit & Settings Modal state
  const [editor, setEditor] = useState<EditorDraft | null>(null);
  const [isSavingEditor, setIsSavingEditor] = useState(false);
  const [newParamKey, setNewParamKey] = useState('');
  const [newParamType, setNewParamType] = useState<'string' | 'number' | 'boolean'>('string');
  const [newParamValue, setNewParamValue] = useState('');

  const fetchSchedules = async () => {
    setIsLoading(true);
    try {
      const data = await api.get<ScheduleItem[]>('/api/schedules');
      const list = data || [];
      setSchedules(list);
      const drafts: Record<string, string> = {};
      list.forEach((s) => {
        drafts[s.id] = s.cron_expression;
      });
      setCronDrafts(drafts);
    } catch (e: any) {
      setAlert({ type: 'error', text: 'Failed to load schedules: ' + (e.message || 'Unknown error') });
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchSchedules();
    api
      .get<StyleOption[]>('/api/styles')
      .then((res) => setStylesList(res || []))
      .catch((e: any) => showError('Could not load render styles: ' + (e?.message || 'Unknown error')));
    api
      .get<{ enabled: boolean; missed_grace_minutes: number; min_post_spacing_minutes: number }>('/api/schedules/safe-mode')
      .then((res) => {
        if (res) setSafeMode(res);
      })
      .catch(() => {});
  }, []);

  const handleSaveSafeMode = async () => {
    setSavingSafeMode(true);
    try {
      const updated = await api.put<{
        enabled: boolean;
        missed_grace_minutes: number;
        min_post_spacing_minutes: number;
      }>('/api/schedules/safe-mode', safeMode);
      if (updated) setSafeMode(updated);
      showSuccess(
        updated?.enabled
          ? `Safe Mode active (${updated.missed_grace_minutes}m buffer, ${updated.min_post_spacing_minutes}m min post spacing).`
          : 'Schedule Safe Mode disabled for this account.'
      );
    } catch (e: any) {
      showError('Failed to save Safe Mode: ' + (e.message || 'Unknown error'));
    } finally {
      setSavingSafeMode(false);
    }
  };

  const showSuccess = (text: string) => {
    setAlert({ type: 'success', text });
    toast.push(text, 'success');
  };

  const showError = (text: string) => {
    setAlert({ type: 'error', text });
    toast.push(text, 'error');
  };

  const handleCronChange = (id: string, val: string) => {
    setCronDrafts((prev) => ({ ...prev, [id]: val }));
  };

  const handleToggle = async (item: ScheduleItem) => {
    const newEnabled = !item.enabled;
    setTogglingJobId(item.id);
    setAlert(null);
    try {
      const updated = await api.put<ScheduleItem>(`/api/schedules/${item.id}`, { enabled: newEnabled });
      setSchedules((prev) => prev.map((s) => (s.id === item.id ? updated : s)));
      showSuccess(`${item.name} ${newEnabled ? 'activated' : 'deactivated'}.`);
    } catch (e: any) {
      showError('Failed to update status: ' + (e.message || 'Unknown error'));
    } finally {
      setTogglingJobId(null);
    }
  };

  const handleBulkToggle = async (enabled: boolean) => {
    setBulkBusy(true);
    setAlert(null);
    try {
      const updated = await api.post<ScheduleItem[]>('/api/schedules/bulk-toggle', { enabled });
      setSchedules(updated || []);
      showSuccess(enabled ? 'All cron jobs activated.' : 'All cron jobs deactivated.');
    } catch (e: any) {
      showError('Bulk toggle failed: ' + (e.message || 'Unknown error'));
    } finally {
      setBulkBusy(false);
    }
  };

  const handleSaveCron = async (item: ScheduleItem) => {
    const cron = (cronDrafts[item.id] ?? item.cron_expression).trim();
    setAlert(null);
    try {
      const updated = await api.put<ScheduleItem>(`/api/schedules/${item.id}`, { cron_expression: cron });
      setSchedules((prev) => prev.map((s) => (s.id === item.id ? updated : s)));
      setCronDrafts((prev) => ({ ...prev, [item.id]: updated.cron_expression }));
      setSavedJobId(item.id);
      setTimeout(() => setSavedJobId(null), 2000);
      showSuccess(`Updated cron schedule for "${item.name}".`);
    } catch (e: any) {
      showError(e.message || `Invalid cron expression "${cron}"`);
    }
  };

  const handleDiagramUpdateSchedule = async (
    id: string,
    patch: {
      enabled?: boolean;
      cron_expression?: string;
      timezone?: string;
      settings?: Record<string, SettingValue>;
    }
  ) => {
    setAlert(null);
    try {
      const updated = await api.put<ScheduleItem>(`/api/schedules/${id}`, patch);
      setSchedules((prev) => prev.map((s) => (s.id === id ? updated : s)));
      setCronDrafts((prev) => ({ ...prev, [id]: updated.cron_expression }));
      showSuccess(`Updated workflow node "${updated.name}".`);
    } catch (e: any) {
      showError(e.message || `Failed to update "${id}"`);
      throw e;
    }
  };

  const handleRunNow = async (item: ScheduleItem) => {
    setRunningJobId(item.id);
    setAlert(null);
    toast.push(`Running "${item.name}"...`, 'info');
    try {
      const res = await api.post<any>(`/api/schedules/${item.id}/run`);
      await fetchSchedules();
      if (res && res.run_id) {
        setLastRunResult({
          jobName: item.name,
          runId: res.run_id,
          status: res.status || 'completed',
          summary: res.summary || res.error || null,
          logs: Array.isArray(res.logs) ? res.logs : [],
        });
      }
      if (res && res.ok === false) {
        showError(`"${item.name}" failed: ${res.error || res.summary || res.status || 'Check Pipeline & Runs logs'}`);
      } else {
        const detail = res?.summary ? ` — ${res.summary}` : '';
        showSuccess(`"${item.name}" finished${detail}`);
      }
    } catch (e: any) {
      showError('Run failed: ' + (e.message || 'Unknown error'));
    } finally {
      setRunningJobId(null);
    }
  };

  const handleRunChain = async () => {
    setIsChainRunning(true);
    setAlert(null);
    toast.push('Running Full Automation Chain (Drive → Plan → Render → Buffer)...', 'info');
    try {
      const res = await api.post<any>('/api/schedules/chain');
      await fetchSchedules();
      if (res && res.run_id) {
        setLastRunResult({
          jobName: 'Full Automation Chain',
          runId: res.run_id,
          status: res.status || 'completed',
          summary: res.summary || res.error || null,
          logs: Array.isArray(res.logs) ? res.logs : [],
        });
      }
      if (res && res.ok === false) {
        showError(`Chain failed: ${res.error || res.summary || res.status || 'Check logs'}`);
      } else {
        const detail = res?.summary ? ` — ${res.summary}` : '';
        showSuccess(`Full automation chain finished${detail}`);
      }
    } catch (e: any) {
      showError('Chain run failed: ' + (e.message || 'Unknown error'));
    } finally {
      setIsChainRunning(false);
    }
  };

  const openEditModal = (item: ScheduleItem) => {
    setAlert(null);
    setNewParamKey('');
    setNewParamValue('');
    setNewParamType('string');
    setEditor({
      isNew: false,
      id: item.id,
      name: item.name,
      description: item.description || '',
      cron_expression: item.cron_expression,
      enabled: item.enabled,
      timezone: item.timezone || 'Asia/Manila',
      is_builtin: item.is_builtin,
      settings: { ...(item.settings || {}) },
    });
  };

  const openNewModal = () => {
    setAlert(null);
    setNewParamKey('');
    setNewParamValue('');
    setNewParamType('string');
    setEditor({
      isNew: true,
      id: '',
      name: '',
      description: '',
      cron_expression: '0 * * * *',
      enabled: true,
      timezone: 'Asia/Manila',
      is_builtin: false,
      settings: {
        notify_telegram: false,
        retry_on_failure: true,
        max_retries: 2,
        timeout_minutes: 15,
      },
    });
  };

  const handleSaveEditor = async () => {
    if (!editor) return;
    if (!editor.name.trim()) {
      showError('Job name is required.');
      return;
    }
    setIsSavingEditor(true);
    setAlert(null);
    try {
      if (editor.isNew) {
        const created = await api.post<ScheduleItem>('/api/schedules', {
          id: editor.id.trim() || undefined,
          name: editor.name.trim(),
          description: editor.description.trim() || null,
          cron_expression: editor.cron_expression.trim(),
          enabled: editor.enabled,
          timezone: editor.timezone,
          settings: editor.settings,
        });
        setSchedules((prev) => [...prev, created]);
        setCronDrafts((prev) => ({ ...prev, [created.id]: created.cron_expression }));
        showSuccess(`Created cron job "${created.name}".`);
      } else {
        const updated = await api.put<ScheduleItem>(`/api/schedules/${editor.id}`, {
          name: editor.name.trim(),
          description: editor.description.trim(),
          cron_expression: editor.cron_expression.trim(),
          enabled: editor.enabled,
          timezone: editor.timezone,
          settings: editor.settings,
        });
        setSchedules((prev) => prev.map((s) => (s.id === editor.id ? updated : s)));
        setCronDrafts((prev) => ({ ...prev, [editor.id]: updated.cron_expression }));
        showSuccess(`Saved changes & settings for "${updated.name}".`);
      }
      setEditor(null);
    } catch (e: any) {
      showError(e.message || 'Failed to save schedule changes.');
    } finally {
      setIsSavingEditor(false);
    }
  };

  const handleResetDefaults = async () => {
    if (!editor || editor.isNew || !editor.is_builtin) return;
    setIsSavingEditor(true);
    try {
      const reset = await api.post<ScheduleItem>(`/api/schedules/${editor.id}/reset`, {});
      setSchedules((prev) => prev.map((s) => (s.id === editor.id ? reset : s)));
      setCronDrafts((prev) => ({ ...prev, [editor.id]: reset.cron_expression }));
      setEditor({
        isNew: false,
        id: reset.id,
        name: reset.name,
        description: reset.description || '',
        cron_expression: reset.cron_expression,
        enabled: reset.enabled,
        timezone: reset.timezone,
        is_builtin: reset.is_builtin,
        settings: { ...(reset.settings || {}) },
      });
      showSuccess(`Reset "${reset.name}" to factory defaults.`);
    } catch (e: any) {
      showError('Reset failed: ' + (e.message || 'Unknown error'));
    } finally {
      setIsSavingEditor(false);
    }
  };

  const handleDeleteSchedule = (item: ScheduleItem) => {
    setConfirmDeleteSched(item);
  };

  const confirmAndDeleteSchedule = async () => {
    if (!confirmDeleteSched) return;
    setDeletingSched(true);
    try {
      await api.delete(`/api/schedules/${confirmDeleteSched.id}`);
      setSchedules((prev) => prev.filter((s) => s.id !== confirmDeleteSched.id));
      showSuccess(`Deleted custom job "${confirmDeleteSched.name}".`);
      setConfirmDeleteSched(null);
    } catch (e: any) {
      showError('Delete failed: ' + (e.message || 'Unknown error'));
    } finally {
      setDeletingSched(false);
    }
  };

  const updateBuilderPreset = (mode: PresetMode, intervalMin: number, hour: number, minute: number, weekday: string) => {
    if (!editor) return;
    let nextExpr = editor.cron_expression;
    if (mode === 'interval') {
      const iv = Math.max(1, Math.min(59, intervalMin || 5));
      nextExpr = `*/${iv} * * * *`;
    } else if (mode === 'hourly') {
      const m = Math.max(0, Math.min(59, minute || 0));
      nextExpr = `${m} * * * *`;
    } else if (mode === 'daily') {
      const h = Math.max(0, Math.min(23, hour || 0));
      const m = Math.max(0, Math.min(59, minute || 0));
      nextExpr = `${m} ${h} * * *`;
    } else if (mode === 'weekly') {
      const h = Math.max(0, Math.min(23, hour || 0));
      const m = Math.max(0, Math.min(59, minute || 0));
      nextExpr = `${m} ${h} * * ${weekday}`;
    }
    setEditor({ ...editor, cron_expression: nextExpr });
  };

  const addCustomSetting = () => {
    if (!editor) return;
    const cleanKey = newParamKey.trim().toLowerCase().replace(/[^a-z0-9_]+/g, '_');
    if (!cleanKey) return;
    let parsedVal: SettingValue = newParamValue;
    if (newParamType === 'number') {
      const num = Number(newParamValue);
      parsedVal = Number.isFinite(num) ? num : 0;
    } else if (newParamType === 'boolean') {
      parsedVal = newParamValue.toLowerCase() === 'true' || newParamValue === '1';
    }
    setEditor({
      ...editor,
      settings: {
        ...editor.settings,
        [cleanKey]: parsedVal,
      },
    });
    setNewParamKey('');
    setNewParamValue('');
  };

  const filteredSchedules = useMemo(() => {
    const q = search.trim().toLowerCase();
    return schedules.filter((s) => {
      if (filterStatus === 'active' && !s.enabled) return false;
      if (filterStatus === 'paused' && s.enabled) return false;
      if (!q) return true;
      return (
        s.name.toLowerCase().includes(q) ||
        s.id.toLowerCase().includes(q) ||
        (s.description || '').toLowerCase().includes(q)
      );
    });
  }, [schedules, filterStatus, search]);

  const activeCount = schedules.filter((s) => s.enabled).length;
  const pausedCount = schedules.length - activeCount;
  const problemSchedules = useMemo(
    () => schedules.filter((s) => s.enabled && (s.last_status === 'failed' || s.last_status === 'error')),
    [schedules]
  );

  const builderState = useMemo(
    () => (editor ? parseCronToBuilder(editor.cron_expression) : null),
    [editor?.cron_expression]
  );

  return (
    <PageContainer>
      {/* Header */}
      <PageHeader
        title="Schedules & Automation"
        subtitle="Activate or pause cron jobs, adjust schedules & timezones, and configure per-job settings."
        icon={<Clock className="w-5 h-5 text-emerald-500" />}
        actions={
          <div className="flex flex-wrap items-center gap-2 w-full lg:w-auto">
            <Button
              onClick={() => handleBulkToggle(true)}
              disabled={bulkBusy || activeCount === schedules.length}
              variant="secondary"
              size="sm"
              className="gap-1.5 text-xs flex-1 sm:flex-initial"
            >
              <Power className="w-3.5 h-3.5 text-emerald-500" />
              Activate All
            </Button>
            <Button
              onClick={() => handleBulkToggle(false)}
              disabled={bulkBusy || pausedCount === schedules.length}
              variant="secondary"
              size="sm"
              className="gap-1.5 text-xs flex-1 sm:flex-initial"
            >
              <Power className="w-3.5 h-3.5 text-neutral-400" />
              Pause All
            </Button>
            <Button onClick={openNewModal} variant="secondary" size="sm" className="gap-1.5 text-xs">
              <Plus className="w-3.5 h-3.5" />
              New Cron Job
            </Button>
            <Button
              onClick={handleRunChain}
              disabled={isChainRunning}
              size="sm"
              className="gap-1.5 text-xs flex-1 sm:flex-initial"
            >
              <Layers className="w-3.5 h-3.5" />
              Run Full Chain
            </Button>
            <Button onClick={fetchSchedules} variant="secondary" size="sm" className="gap-1.5 text-xs">
              <RefreshCw className={`w-3.5 h-3.5 ${isLoading ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
          </div>
        }
      />

      <PageGuideBanner
        storageKey="schedules"
        title="How nightly automation & Safe Mode work"
        summary="Your cron jobs run in chronological order each night in your account timezone. Safe Mode prevents bursts by skipping slots whose scheduled window passed over 10 minutes ago."
        steps={[
          '23:55 Upload Check → 23:57 Orders Sync → 23:59 Sales Pulse',
          '00:30 Daily Plan → 01:00 Render Videos → 02:30 Batch Queue',
          'Every 2m Auto-Post Dispatcher posts due slots on time',
        ]}
      />

      {problemSchedules.length > 0 && (
        <div className="rounded-2xl px-4 py-3 text-xs flex flex-wrap items-center justify-between gap-2 hairline-border bg-rose-50/90 dark:bg-rose-500/10 text-rose-800 dark:text-rose-300 border-rose-200 dark:border-rose-500/25">
          <div className="flex items-center gap-2 min-w-0">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>
              <strong>{problemSchedules.length} active cron job(s) failed on last run:</strong>{' '}
              {problemSchedules.map((s) => s.name).join(', ')}
            </span>
          </div>
          <Link to="/runs" className="font-semibold underline underline-offset-2 hover:opacity-80 shrink-0">
            Inspect Run Logs →
          </Link>
        </div>
      )}

      {/* Feedback Banner */}
      {alert && (
        <div
          className={`flex items-center justify-between gap-2 px-4 py-2.5 rounded-card border text-xs ${
            alert.type === 'success'
              ? 'bg-emerald-500/10 border-emerald-500/25 text-emerald-700 dark:text-emerald-300'
              : 'bg-red-500/10 border-red-500/25 text-red-700 dark:text-red-300'
          }`}
        >
          <div className="flex items-center gap-2 min-w-0">
            {alert.type === 'success' ? (
              <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
            ) : (
              <AlertCircle className="w-4 h-4 text-red-500 shrink-0" />
            )}
            <span className="break-words">{alert.text}</span>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {lastRunResult && (
              <Button
                size="sm"
                variant="secondary"
                onClick={() => setShowRunLogsModal(true)}
                className="h-6 px-2 text-[11px] gap-1"
              >
                <Terminal className="w-3 h-3" />
                View Logs
              </Button>
            )}
            <button onClick={() => setAlert(null)} className="opacity-70 hover:opacity-100">
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      )}

      {/* Summary Cards & Filters */}
      <SectionGroup
        title="Scheduler Health"
        subtitle="Active cron automation counts, live timeline, and workspace timezone."
      >
      <HeroSummaryBand className="mb-4">
        <Timeline24hStrip
          timezoneLabel={timezone}
          currentTimeLabel={liveClock}
          currentHour={(() => {
            const m = /(\d{2}):(\d{2})/.exec(liveClock || '');
            return m ? Number(m[1]) + Number(m[2]) / 60 : undefined;
          })()}
          markers={schedules
            .map((s) => {
              const parts = (s.cron_expression || '').trim().split(/\s+/);
              if (parts.length !== 5) return null;
              const min = Number(parts[0]);
              const hr = Number(parts[1]);
              if (!Number.isFinite(min) || !Number.isFinite(hr)) return null;
              const hh = String(hr).padStart(2, '0');
              const mm = String(min).padStart(2, '0');
              const isDone = s.last_status === 'completed' || s.last_status === 'success';
              const isErr = s.last_status === 'failed' || s.last_status === 'error';
              return {
                id: s.id,
                hour: hr + min / 60,
                label: `${hh}:${mm}`,
                detail: `${s.name} (${describeCron(s.cron_expression)})`,
                status: !s.enabled ? ('muted' as const) : isErr ? ('warning' as const) : isDone ? ('done' as const) : ('scheduled' as const),
              };
            })
            .filter((x): x is NonNullable<typeof x> => x !== null)}
        />
      </HeroSummaryBand>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 sm:gap-4">
        <StatCard
          label="Total Jobs"
          value={schedules.length}
          tone="sky"
          icon={<CalendarClock className="w-4 h-4" />}
        />
        <StatCard
          label="Active Jobs"
          value={activeCount}
          tone="emerald"
          icon={<Power className="w-4 h-4" />}
          delta="running on cron"
          deltaTone="positive"
        />
        <StatCard
          label="Paused Jobs"
          value={pausedCount}
          tone="amber"
          icon={<Clock className="w-4 h-4" />}
        />
        <StatCard
          label="Timezone"
          value={timezone || schedules[0]?.timezone || 'Asia/Manila'}
          tone="violet"
          icon={<Sliders className="w-4 h-4" />}
        />
      </div>

      {/* Safe Mode Guard Bar */}
      <div className="mt-4 p-4 rounded-card bg-[var(--raised)] hairline-border flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="flex items-start gap-3 min-w-0">
          <div className="w-9 h-9 rounded-xl bg-emerald-500/10 border border-emerald-500/25 flex items-center justify-center shrink-0 mt-0.5">
            <ShieldCheck className="w-4 h-4 text-emerald-500" />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-xs font-semibold text-neutral-900 dark:text-neutral-100">
                Schedule Safe Mode (Missed-Window Protection)
              </h3>
              <Badge variant={safeMode.enabled ? 'success' : 'neutral'} className="text-[10px]">
                {safeMode.enabled ? 'Protected' : 'Off'}
              </Badge>
            </div>
            <p className="text-xs text-neutral-600 dark:text-neutral-300 mt-1 leading-relaxed">
              Allows a short grace buffer (default 10 min) if a schedule fires slightly late. Any slot or cron older than the buffer is automatically skipped instead of auto-editing or posting expired morning slots late at night, and posts enforce cooldown spacing so multiple videos never burst at once.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-end gap-3 shrink-0">
          <label className="flex items-center gap-2 text-xs font-medium text-neutral-700 dark:text-neutral-200 cursor-pointer h-8">
            <Switch
              checked={safeMode.enabled}
              onChange={(v: boolean) => setSafeMode((prev) => ({ ...prev, enabled: v }))}
              label="Toggle Schedule Safe Mode"
            />
            <span>{safeMode.enabled ? 'Enabled' : 'Disabled'}</span>
          </label>
          <div className="space-y-1">
            <span className="block text-[10px] font-medium text-neutral-500 dark:text-neutral-400">
              Grace Buffer (1–120m)
            </span>
            <NumberField
              value={safeMode.missed_grace_minutes}
              min={1}
              max={120}
              fallback={10}
              onChange={(next) => setSafeMode((prev) => ({ ...prev, missed_grace_minutes: next }))}
              ariaLabel="Grace buffer minutes"
              className="w-20 h-8 text-xs tabular-nums text-center font-mono"
            />
          </div>
          <div className="space-y-1">
            <span className="block text-[10px] font-medium text-neutral-500 dark:text-neutral-400">
              Min Spacing (0–240m)
            </span>
            <NumberField
              value={safeMode.min_post_spacing_minutes}
              min={0}
              max={240}
              fallback={15}
              onChange={(next) => setSafeMode((prev) => ({ ...prev, min_post_spacing_minutes: next }))}
              ariaLabel="Minimum post spacing minutes"
              className="w-20 h-8 text-xs tabular-nums text-center font-mono"
            />
          </div>
          <Button
            onClick={handleSaveSafeMode}
            disabled={savingSafeMode}
            size="sm"
            variant="secondary"
            className="gap-1.5 text-xs h-8"
          >
            <Save className="w-3.5 h-3.5" />
            {savingSafeMode ? 'Saving...' : 'Save Safe Mode'}
          </Button>
        </div>
      </div>
      </SectionGroup>

      {/* Interactive Workflow Pipeline Diagram */}
      <SectionGroup
        title="Interactive Pipeline Flow"
        subtitle="Click any node or timing edge to inspect dependencies and trigger individual steps."
      >
      <WorkflowDiagram
        schedules={schedules}
        stylesList={stylesList}
        runningJobId={runningJobId}
        togglingJobId={togglingJobId}
        describeCron={describeCron}
        onUpdateSchedule={handleDiagramUpdateSchedule}
        onRunNow={handleRunNow}
        onOpenAdvancedModal={openEditModal}
      />
      </SectionGroup>

      {/* Search & Status Filter + Cron Job Matrix */}
      <SectionGroup
        title="Cron Job Matrix"
        subtitle="Inline-edit cron expressions or inspect execution logs per job."
      >
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="relative flex-1 max-w-sm">
          <Search className="w-3.5 h-3.5 text-neutral-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter jobs by name, id, or description..."
            className="pl-8 h-9 text-xs"
          />
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {(['all', 'active', 'paused'] as const).map((tab) => (
            <button
              key={tab}
              onClick={() => setFilterStatus(tab)}
              className={`px-3 py-1.5 rounded-full text-xs font-medium capitalize transition-colors ${
                filterStatus === tab
                  ? 'bg-neutral-900 text-white dark:bg-white dark:text-neutral-900 shadow-sm'
                  : 'bg-neutral-100 dark:bg-white/[0.06] text-neutral-600 dark:text-neutral-300 hover:text-neutral-900 dark:hover:text-white'
              }`}
            >
              {tab} {tab === 'all' ? `(${schedules.length})` : tab === 'active' ? `(${activeCount})` : `(${pausedCount})`}
            </button>
          ))}
        </div>
      </div>

      {/* Schedules Card */}
      <Card className="overflow-hidden">
        {/* Mobile Schedule Cards */}
        <div className="md:hidden divide-y divide-black/[0.06] dark:divide-white/[0.06]">
          {filteredSchedules.length === 0 ? (
            <EmptyState
              icon={<Clock className="w-5 h-5" />}
              title="No matching schedules"
              description="Try clearing your search or status filter."
            />
          ) : (
            filteredSchedules.map((s) => {
              const draft = cronDrafts[s.id] ?? s.cron_expression;
              const isDirty = draft.trim() !== s.cron_expression.trim();
              const plainDesc = s.description || JOB_PLAIN_DESCRIPTIONS[s.job_type || s.id] || '';
              const summaryBadges = formatCompactSettingBadges(s.settings || {});
              return (
                <div key={s.id} className={`p-4 space-y-3 ${s.enabled ? '' : 'opacity-75'}`}>
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">{s.name}</span>
                        {!s.is_builtin && <Badge variant="outline">Custom</Badge>}
                      </div>
                      <div className="font-mono text-[10px] text-neutral-400 mt-0.5">{s.id}</div>
                      {plainDesc && (
                        <p className="text-xs text-neutral-600 dark:text-neutral-300 mt-1 leading-relaxed">{plainDesc}</p>
                      )}
                      {summaryBadges.length > 0 && (
                        <div className="flex flex-wrap gap-1.5 mt-2">
                          {summaryBadges.map((b) => (
                            <span
                              key={b.key}
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-neutral-100 dark:bg-white/[0.06] text-[10px] text-neutral-700 dark:text-neutral-300"
                            >
                              <span className="text-neutral-500 dark:text-neutral-400">{b.label}:</span>
                              <span className="font-medium">{b.value}</span>
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                    <Switch
                      checked={s.enabled}
                      disabled={togglingJobId === s.id}
                      onChange={() => handleToggle(s)}
                      label={s.name}
                    />
                  </div>

                  <div className="flex items-center gap-2">
                    <Input
                      value={draft}
                      onChange={(e) => handleCronChange(s.id, e.target.value)}
                      className={`font-mono text-xs h-8 flex-1 ${isDirty ? 'border-amber-500/60' : ''}`}
                    />
                    <Button
                      size="sm"
                      variant={isDirty ? 'primary' : 'secondary'}
                      onClick={() => handleSaveCron(s)}
                      className="h-8 px-2.5"
                    >
                      {savedJobId === s.id ? <Check className="w-3.5 h-3.5 text-emerald-500" /> : <Save className="w-3.5 h-3.5" />}
                    </Button>
                  </div>
                  <div className="flex items-center justify-between text-xs text-neutral-600 dark:text-neutral-300">
                    <span className="font-medium">{describeCron(draft)} · {s.timezone}</span>
                    <span className="text-[11px] text-neutral-500">{s.last_run_at ? formatUtcTimestamp(s.last_run_at) : 'Never run'}</span>
                  </div>

                  <div className="flex items-center gap-2 pt-1">
                    <Button size="sm" variant="secondary" onClick={() => openEditModal(s)} className="flex-1 h-8 text-xs gap-1">
                      <Sliders className="w-3 h-3" /> Settings
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => handleRunNow(s)}
                      disabled={runningJobId === s.id}
                      className="flex-1 h-8 text-xs gap-1"
                    >
                      <Play className={`w-3 h-3 fill-current ${runningJobId === s.id ? 'animate-spin' : ''}`} />
                      {runningJobId === s.id ? 'Running...' : 'Run Now'}
                    </Button>
                    {!s.is_builtin && (
                      <Button size="sm" variant="ghost" onClick={() => handleDeleteSchedule(s)} className="h-8 px-2 text-red-500">
                        <Trash2 className="w-3.5 h-3.5" />
                      </Button>
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>

        <div className="hidden md:block overflow-x-auto">
          <Table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-black/[0.06] dark:border-white/[0.08] bg-neutral-50/70 dark:bg-[#19191F] text-neutral-500 text-[11px] uppercase tracking-wider font-semibold">
                <th className="p-3 w-32">Status</th>
                <th className="p-3">Job & Settings</th>
                <th className="p-3 w-56">Cron Expression</th>
                <th className="p-3">Timezone & Next Run</th>
                <th className="p-3">Last Execution</th>
                <th className="p-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-black/[0.05] dark:divide-white/[0.06]">
              {filteredSchedules.length === 0 ? (
                <tr>
                  <td colSpan={6} className="p-8 text-center text-neutral-400">
                    No matching schedules found.
                  </td>
                </tr>
              ) : (
                filteredSchedules.map((s) => {
                  const draft = cronDrafts[s.id] ?? s.cron_expression;
                  const isDirty = draft.trim() !== s.cron_expression.trim();
                  const plainDesc = s.description || JOB_PLAIN_DESCRIPTIONS[s.job_type || s.id] || '';
                  const summaryBadges = formatCompactSettingBadges(s.settings || {});

                  return (
                    <tr
                      key={s.id}
                      className={`transition-colors ${
                        s.enabled
                          ? 'hover:bg-neutral-50/80 dark:hover:bg-white/[0.02]'
                          : 'opacity-75 bg-neutral-50/30 dark:bg-black/20 hover:opacity-100'
                      }`}
                    >
                      <td className="p-3 align-top">
                        <div className="flex items-center gap-2 pt-0.5">
                          <Switch
                            checked={s.enabled}
                            disabled={togglingJobId === s.id}
                            onChange={() => handleToggle(s)}
                            label={s.name}
                          />
                          <span
                            className={`text-[10px] font-semibold uppercase tracking-wide ${
                              s.enabled ? 'text-emerald-500' : 'text-neutral-500'
                            }`}
                          >
                            {s.enabled ? 'Active' : 'Paused'}
                          </span>
                        </div>
                      </td>

                      <td className="p-3 space-y-1.5">
                        <div className="flex items-center gap-2">
                          <span className="text-xs font-semibold text-neutral-900 dark:text-neutral-100">{s.name}</span>
                          {!s.is_builtin && (
                            <Badge variant="outline" className="text-[9px] uppercase">
                              Custom
                            </Badge>
                          )}
                        </div>
                        <div className="font-mono text-[10px] text-neutral-400">{s.id}</div>
                        {plainDesc && (
                          <div className="text-xs text-neutral-600 dark:text-neutral-300 max-w-lg leading-relaxed line-clamp-2">
                            {plainDesc}
                          </div>
                        )}
                        {summaryBadges.length > 0 && (
                          <div className="flex flex-wrap gap-1.5 pt-0.5">
                            {summaryBadges.map((b) => (
                              <span
                                key={b.key}
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-neutral-100 dark:bg-white/[0.06] text-[10px] text-neutral-700 dark:text-neutral-300"
                              >
                                <span className="text-neutral-500 dark:text-neutral-400">{b.label}:</span>
                                <span className="font-medium">{b.value}</span>
                              </span>
                            ))}
                            {Object.keys(s.settings || {}).length > summaryBadges.length && (
                              <span className="text-[10px] text-neutral-400 px-1 py-0.5">
                                +{Object.keys(s.settings).length - summaryBadges.length} more
                              </span>
                            )}
                          </div>
                        )}
                      </td>

                      <td className="p-3 align-top">
                        <div className="space-y-1.5">
                          <div className="text-xs font-medium text-neutral-800 dark:text-neutral-200">
                            {describeCron(draft)}
                          </div>
                          <div className="flex items-center gap-1.5">
                            <Input
                              value={draft}
                              onChange={(e) => handleCronChange(s.id, e.target.value)}
                              className={`font-mono text-[11px] h-7 py-0 px-2 w-36 ${
                                isDirty ? 'border-amber-500/60' : ''
                              }`}
                            />
                            <Button
                              size="sm"
                              variant={isDirty ? 'primary' : 'ghost'}
                              onClick={() => handleSaveCron(s)}
                              className="h-7 px-2"
                              title="Save Cron Expression"
                            >
                              {savedJobId === s.id ? (
                                <Check className="w-3.5 h-3.5 text-emerald-500" />
                              ) : (
                                <Save className={`w-3.5 h-3.5 ${isDirty ? 'text-amber-400' : 'text-neutral-500'}`} />
                              )}
                            </Button>
                          </div>
                        </div>
                      </td>

                      <td className="p-3 align-top space-y-1">
                        <Badge variant="outline" className="text-[10px] font-mono">
                          {s.timezone}
                        </Badge>
                        <div className="text-[11px] text-neutral-600 dark:text-neutral-300 flex items-center gap-1 tabular-nums">
                          <CalendarClock className="w-3 h-3 shrink-0" />
                          <span>{s.enabled ? formatUtcTimestamp(s.next_run_at) : 'Paused'}</span>
                        </div>
                      </td>

                      <td className="p-3 align-top space-y-1">
                        <div className="text-neutral-600 dark:text-neutral-300 text-[11px] tabular-nums">
                          {s.last_run_at ? formatUtcTimestamp(s.last_run_at) : 'Never run'}
                        </div>
                        {s.last_status && (
                          <Badge
                            variant={
                              s.last_status === 'completed'
                                ? 'success'
                                : s.last_status === 'skipped'
                                ? 'warning'
                                : 'destructive'
                            }
                            className="text-[9px] uppercase"
                          >
                            {s.last_status}
                          </Badge>
                        )}
                      </td>

                      <td className="p-3 align-top text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5">
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => openEditModal(s)}
                            className="h-7 px-2.5 text-xs gap-1"
                            title="Edit Schedule & Job Settings"
                          >
                            <Sliders className="w-3 h-3" />
                            Settings
                          </Button>
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => handleRunNow(s)}
                            disabled={runningJobId === s.id}
                            className="h-7 px-2.5 text-xs gap-1"
                          >
                            <Play className={`w-3 h-3 fill-current ${runningJobId === s.id ? 'animate-spin' : ''}`} />
                            {runningJobId === s.id ? 'Running...' : 'Run'}
                          </Button>
                          {!s.is_builtin && (
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => handleDeleteSchedule(s)}
                              className="h-7 px-2 text-neutral-400 hover:text-red-500"
                              title="Delete custom job"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </Table>
        </div>
      </Card>
      </SectionGroup>

      {/* Full Cron & Settings Editor Modal */}
      {editor && builderState && (
        <div
          className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-2 sm:p-4 overflow-y-auto"
          onClick={() => !isSavingEditor && setEditor(null)}
        >
          <div
            className="w-full max-w-2xl bg-white dark:bg-[#131317] border border-black/[0.08] dark:border-white/[0.08] text-neutral-900 dark:text-neutral-100 rounded-2xl shadow-2xl overflow-hidden flex flex-col max-h-[94vh] my-auto"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Modal Header */}
            <div className="px-4 sm:px-5 py-3.5 border-b border-black/[0.06] dark:border-white/[0.08] flex items-center justify-between shrink-0">
              <div>
                <h2 className="text-base font-bold text-neutral-950 dark:text-white flex items-center gap-2">
                  <Sliders className="w-4 h-4 text-emerald-500" />
                  {editor.isNew ? 'Create New Cron Job' : `Configure: ${editor.name}`}
                </h2>
                <p className="text-[11px] font-mono text-neutral-500 dark:text-neutral-400 mt-0.5">
                  {editor.isNew ? 'Define schedule, timezone, and automation parameters' : `Job ID: ${editor.id}`}
                </p>
              </div>
              <button
                onClick={() => !isSavingEditor && setEditor(null)}
                className="p-1.5 rounded-lg text-neutral-400 hover:text-neutral-900 dark:hover:text-white hover:bg-neutral-100 dark:hover:bg-white/10"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Modal Body */}
            <div className="p-5 overflow-y-auto space-y-5 text-xs">
              {/* General Info & Active Toggle */}
              <div className="space-y-3">
                <div className="flex items-center justify-between bg-neutral-50 dark:bg-[#18181F] border border-black/[0.06] dark:border-white/[0.08] rounded-xl px-3.5 py-2.5">
                  <div>
                    <div className="font-semibold text-neutral-900 dark:text-neutral-100">Automation Active</div>
                    <div className="text-[11px] text-neutral-500 dark:text-neutral-400">
                      Turn off to pause automatic cron triggers while keeping your settings saved.
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setEditor({ ...editor, enabled: !editor.enabled })}
                    className={`w-10 h-5 rounded-full transition-colors relative cursor-pointer ${
                      editor.enabled ? 'bg-emerald-500' : 'bg-neutral-300 dark:bg-neutral-700'
                    }`}
                  >
                    <span
                      className={`absolute top-0.5 left-0.5 w-4 h-4 rounded-full bg-white transition-transform ${
                        editor.enabled ? 'translate-x-5' : 'translate-x-0'
                      }`}
                    />
                  </button>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div className="space-y-1">
                    <label className="text-neutral-700 dark:text-neutral-300 font-medium">Job Name</label>
                    <Input
                      value={editor.name}
                      onChange={(e) => setEditor({ ...editor, name: e.target.value })}
                      placeholder="e.g. Nightly Orders Sync"
                      className="text-xs"
                    />
                  </div>
                  {editor.isNew ? (
                    <div className="space-y-1">
                      <label className="text-neutral-700 dark:text-neutral-300 font-medium">Custom Job ID (optional)</label>
                      <Input
                        value={editor.id}
                        onChange={(e) => setEditor({ ...editor, id: e.target.value })}
                        placeholder="auto_generated_from_name"
                        className="font-mono text-xs"
                      />
                    </div>
                  ) : (
                    <div className="space-y-1">
                      <label className="text-neutral-700 dark:text-neutral-300 font-medium">Timezone</label>
                      <select
                        value={editor.timezone}
                        onChange={(e) => setEditor({ ...editor, timezone: e.target.value })}
                        className="w-full h-9 rounded-xl bg-white dark:bg-[#19191F] border border-black/[0.08] dark:border-white/[0.1] px-2.5 text-neutral-900 dark:text-white text-xs focus:outline-none focus:border-emerald-500"
                      >
                        {(workspaceTimezones.length > 0
                          ? workspaceTimezones
                          : TIMEZONES.map((tz) => ({ id: tz, label: tz }))
                        ).map((tz) => (
                          <option key={tz.id} value={tz.id}>
                            {tz.label}
                          </option>
                        ))}
                        {!workspaceTimezones.some((t) => t.id === editor.timezone) &&
                          !TIMEZONES.includes(editor.timezone) && (
                            <option value={editor.timezone}>{editor.timezone}</option>
                          )}
                      </select>
                    </div>
                  )}
                </div>

                {editor.isNew && (
                  <div className="space-y-1">
                    <label className="text-neutral-700 dark:text-neutral-300 font-medium">Timezone</label>
                    <select
                      value={editor.timezone}
                      onChange={(e) => setEditor({ ...editor, timezone: e.target.value })}
                      className="w-full h-9 rounded-xl bg-white dark:bg-[#19191F] border border-black/[0.08] dark:border-white/[0.1] px-2.5 text-neutral-900 dark:text-white text-xs focus:outline-none focus:border-emerald-500"
                    >
                      {(workspaceTimezones.length > 0
                        ? workspaceTimezones
                        : TIMEZONES.map((tz) => ({ id: tz, label: tz }))
                      ).map((tz) => (
                        <option key={tz.id} value={tz.id}>
                          {tz.label}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                <div className="space-y-1">
                  <label className="text-neutral-700 dark:text-neutral-300 font-medium">Description</label>
                  <Input
                    value={editor.description}
                    onChange={(e) => setEditor({ ...editor, description: e.target.value })}
                    placeholder="What this job automates..."
                    className="text-xs"
                  />
                </div>
              </div>

              {/* Cron Schedule Builder */}
              <div className="p-3.5 rounded-xl bg-neutral-50 dark:bg-[#18181F] border border-black/[0.06] dark:border-white/[0.08] space-y-3">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-neutral-900 dark:text-neutral-200">Schedule Timing Builder</span>
                  <span className="text-[11px] text-emerald-600 dark:text-emerald-400 font-medium">
                    {describeCron(editor.cron_expression)}
                  </span>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {(
                    [
                      { id: 'interval', label: 'Every X Min' },
                      { id: 'hourly', label: 'Hourly' },
                      { id: 'daily', label: 'Daily' },
                      { id: 'weekly', label: 'Weekly' },
                      { id: 'custom', label: 'Custom Cron' },
                    ] as const
                  ).map((preset) => (
                    <button
                      key={preset.id}
                      type="button"
                      onClick={() => {
                        if (preset.id === 'custom') return;
                        updateBuilderPreset(
                          preset.id,
                          builderState.intervalMin,
                          builderState.hour,
                          builderState.minute,
                          builderState.weekday
                        );
                      }}
                      className={`px-2.5 py-1 rounded-lg text-[11px] font-medium transition-colors ${
                        builderState.mode === preset.id
                          ? 'bg-emerald-500 text-black font-semibold'
                          : 'bg-neutral-200/80 dark:bg-white/[0.08] text-neutral-700 dark:text-neutral-300 hover:bg-neutral-300/80 dark:hover:bg-white/[0.14]'
                      }`}
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>

                {/* Preset Sub-controls */}
                {builderState.mode === 'interval' && (
                  <div className="flex items-center gap-2">
                    <span className="text-neutral-600 dark:text-neutral-300">Run every</span>
                    <NumberField
                      value={builderState.intervalMin}
                      min={1}
                      max={59}
                      fallback={5}
                      onChange={(next) =>
                        updateBuilderPreset(
                          'interval',
                          next,
                          builderState.hour,
                          builderState.minute,
                          builderState.weekday
                        )
                      }
                      ariaLabel="Interval minutes"
                      className="w-20 h-8 text-xs font-mono text-center tabular-nums"
                    />
                    <span className="text-neutral-600 dark:text-neutral-300">minute(s)</span>
                  </div>
                )}

                {builderState.mode === 'hourly' && (
                  <div className="flex items-center gap-2">
                    <span className="text-neutral-600 dark:text-neutral-300">Run at minute past each hour (0–59):</span>
                    <NumberField
                      value={builderState.minute}
                      min={0}
                      max={59}
                      fallback={0}
                      pad2
                      onChange={(next) =>
                        updateBuilderPreset(
                          'hourly',
                          builderState.intervalMin,
                          builderState.hour,
                          next,
                          builderState.weekday
                        )
                      }
                      ariaLabel="Hourly minute"
                      className="w-20 h-8 text-xs font-mono text-center tabular-nums"
                    />
                  </div>
                )}

                {(builderState.mode === 'daily' || builderState.mode === 'weekly') && (
                  <div className="flex flex-wrap items-center gap-3">
                    {builderState.mode === 'weekly' && (
                      <div className="flex items-center gap-2">
                        <span className="text-neutral-600 dark:text-neutral-300">Day:</span>
                        <select
                          value={builderState.weekday}
                          onChange={(e) =>
                            updateBuilderPreset(
                              'weekly',
                              builderState.intervalMin,
                              builderState.hour,
                              builderState.minute,
                              e.target.value
                            )
                          }
                          className="h-8 rounded-xl bg-white dark:bg-[#19191F] border border-black/[0.08] dark:border-white/[0.1] px-2 text-neutral-900 dark:text-white text-xs"
                        >
                          {WEEKDAYS.map((d) => (
                            <option key={d.value} value={d.value}>
                              {d.label}
                            </option>
                          ))}
                        </select>
                      </div>
                    )}
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-neutral-600 dark:text-neutral-300">Time:</span>
                      <input
                        type="time"
                        value={`${String(builderState.hour).padStart(2, '0')}:${String(builderState.minute).padStart(2, '0')}`}
                        onChange={(e) => {
                          if (!e.target.value) return;
                          const [hhStr, mmStr] = e.target.value.split(':');
                          const hh = Number(hhStr);
                          const mm = Number(mmStr);
                          if (Number.isFinite(hh) && Number.isFinite(mm)) {
                            updateBuilderPreset(
                              builderState.mode,
                              builderState.intervalMin,
                              hh,
                              mm,
                              builderState.weekday
                            );
                          }
                        }}
                        className="h-8 rounded-xl bg-white dark:bg-[#19191F] border border-black/[0.08] dark:border-white/[0.1] px-2.5 text-neutral-900 dark:text-white text-xs font-mono"
                      />
                      <span className="text-neutral-400 text-[11px]">or 24h:</span>
                      <NumberField
                        value={builderState.hour}
                        min={0}
                        max={23}
                        fallback={0}
                        pad2
                        onChange={(next) =>
                          updateBuilderPreset(
                            builderState.mode,
                            builderState.intervalMin,
                            next,
                            builderState.minute,
                            builderState.weekday
                          )
                        }
                        ariaLabel="Hour (0-23)"
                        className="w-16 h-8 text-xs font-mono text-center tabular-nums"
                      />
                      <span className="text-neutral-500 dark:text-neutral-400 font-bold">:</span>
                      <NumberField
                        value={builderState.minute}
                        min={0}
                        max={59}
                        fallback={0}
                        pad2
                        onChange={(next) =>
                          updateBuilderPreset(
                            builderState.mode,
                            builderState.intervalMin,
                            builderState.hour,
                            next,
                            builderState.weekday
                          )
                        }
                        ariaLabel="Minute (0-59)"
                        className="w-16 h-8 text-xs font-mono text-center tabular-nums"
                      />
                    </div>
                  </div>
                )}

                <div className="space-y-1">
                  <label className="text-[11px] text-neutral-500 dark:text-neutral-400">
                    Raw 5-Field Cron Expression (minute · hour · day · month · weekday)
                  </label>
                  <Input
                    value={editor.cron_expression}
                    onChange={(e) => setEditor({ ...editor, cron_expression: e.target.value })}
                    className="font-mono text-xs"
                  />
                </div>
              </div>

              {/* Per-Job Settings */}
              <div className="p-3.5 rounded-xl bg-neutral-50 dark:bg-[#18181F] border border-black/[0.06] dark:border-white/[0.08] space-y-3">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-neutral-900 dark:text-neutral-200">
                    Job Execution Settings &amp; Parameters
                  </span>
                  <span className="text-[11px] text-neutral-500 dark:text-neutral-400">
                    {Object.keys(editor.settings).length} setting(s)
                  </span>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {Object.entries(editor.settings).map(([key, val]) => {
                    const meta = getSettingMeta(key);
                    const removeKeyBtn = (
                      <button
                        type="button"
                        onClick={() => {
                          const next = { ...editor.settings };
                          delete next[key];
                          setEditor({ ...editor, settings: next });
                        }}
                        className="text-neutral-400 hover:text-rose-500 p-0.5 rounded shrink-0"
                        title={`Remove ${meta.label}`}
                      >
                        <X className="w-3 h-3" />
                      </button>
                    );

                    if (typeof val === 'boolean') {
                      return (
                        <div
                          key={key}
                          className="flex items-start justify-between gap-2.5 bg-white dark:bg-[#131317] border border-black/[0.06] dark:border-white/[0.08] rounded-xl px-3 py-2.5"
                        >
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5">
                              <span className="text-neutral-800 dark:text-neutral-200 font-medium">
                                {meta.label}
                              </span>
                              {removeKeyBtn}
                            </div>
                            <p className="text-[11px] text-neutral-500 dark:text-neutral-400 mt-0.5 leading-snug">
                              {meta.hint}
                            </p>
                          </div>
                          <button
                            type="button"
                            onClick={() =>
                              setEditor({
                                ...editor,
                                settings: { ...editor.settings, [key]: !val },
                              })
                            }
                            className={`w-8 h-4 rounded-full transition-colors relative cursor-pointer shrink-0 mt-0.5 ${
                              val ? 'bg-emerald-500' : 'bg-neutral-300 dark:bg-neutral-700'
                            }`}
                          >
                            <span
                              className={`absolute top-0.5 left-0.5 w-3 h-3 rounded-full bg-white transition-transform ${
                                val ? 'translate-x-4' : 'translate-x-0'
                              }`}
                            />
                          </button>
                        </div>
                      );
                    }

                    if (key === 'default_style_id') {
                      return (
                        <div key={key} className="space-y-1">
                          <div className="flex items-center justify-between">
                            <label className="text-neutral-800 dark:text-neutral-200 font-medium">
                              {meta.label}
                            </label>
                            {removeKeyBtn}
                          </div>
                          <select
                            value={String(val)}
                            onChange={(e) =>
                              setEditor({
                                ...editor,
                                settings: { ...editor.settings, [key]: e.target.value },
                              })
                            }
                            className="w-full h-8 rounded-xl bg-white dark:bg-[#19191F] border border-black/[0.08] dark:border-white/[0.1] px-2 text-neutral-900 dark:text-white text-xs"
                          >
                            <option value="default">System Default Style</option>
                            <option value="random">Random Rotation</option>
                            {stylesList.map((st) => (
                              <option key={st.id} value={st.id}>
                                {st.name}
                              </option>
                            ))}
                          </select>
                          <p className="text-[11px] text-neutral-500 dark:text-neutral-400 leading-snug">{meta.hint}</p>
                        </div>
                      );
                    }

                    if (key === 'publish_mode') {
                      return (
                        <div key={key} className="space-y-1">
                          <div className="flex items-center justify-between">
                            <label className="text-neutral-800 dark:text-neutral-200 font-medium">
                              {meta.label}
                            </label>
                            {removeKeyBtn}
                          </div>
                          <select
                            value={String(val)}
                            onChange={(e) =>
                              setEditor({
                                ...editor,
                                settings: { ...editor.settings, [key]: e.target.value },
                              })
                            }
                            className="w-full h-8 rounded-xl bg-white dark:bg-[#19191F] border border-black/[0.08] dark:border-white/[0.1] px-2 text-neutral-900 dark:text-white text-xs"
                          >
                            <option value="queue">Buffer Queue</option>
                            <option value="exact">Exact Scheduled Slot</option>
                            <option value="draft">Save as Draft</option>
                          </select>
                          <p className="text-[11px] text-neutral-500 dark:text-neutral-400 leading-snug">{meta.hint}</p>
                        </div>
                      );
                    }

                    if (key === 'channel') {
                      return (
                        <div key={key} className="space-y-1">
                          <div className="flex items-center justify-between">
                            <label className="text-neutral-800 dark:text-neutral-200 font-medium">
                              {meta.label}
                            </label>
                            {removeKeyBtn}
                          </div>
                          <select
                            value={String(val)}
                            onChange={(e) =>
                              setEditor({
                                ...editor,
                                settings: { ...editor.settings, [key]: e.target.value },
                              })
                            }
                            className="w-full h-8 rounded-xl bg-white dark:bg-[#19191F] border border-black/[0.08] dark:border-white/[0.1] px-2 text-neutral-900 dark:text-white text-xs"
                          >
                            <option value="stable">Stable</option>
                            <option value="nightly">Nightly</option>
                          </select>
                          <p className="text-[11px] text-neutral-500 dark:text-neutral-400 leading-snug">{meta.hint}</p>
                        </div>
                      );
                    }

                    if (typeof val === 'number') {
                      return (
                        <div key={key} className="space-y-1">
                          <div className="flex items-center justify-between">
                            <label className="text-neutral-800 dark:text-neutral-200 font-medium">
                              {meta.label}
                              {meta.unit ? ` (${meta.unit})` : ''}
                            </label>
                            {removeKeyBtn}
                          </div>
                          <NumberField
                            value={val}
                            min={meta.min}
                            max={meta.max}
                            fallback={meta.min ?? 0}
                            onChange={(next) =>
                              setEditor({
                                ...editor,
                                settings: { ...editor.settings, [key]: next },
                              })
                            }
                            ariaLabel={meta.label}
                            className="h-8 text-xs font-mono tabular-nums"
                          />
                          <p className="text-[11px] text-neutral-500 dark:text-neutral-400 leading-snug">{meta.hint}</p>
                        </div>
                      );
                    }

                    return (
                      <div key={key} className="space-y-1">
                        <div className="flex items-center justify-between">
                          <label className="text-neutral-800 dark:text-neutral-200 font-medium">
                            {meta.label}
                          </label>
                          {removeKeyBtn}
                        </div>
                        <Input
                          value={String(val)}
                          onChange={(e) =>
                            setEditor({
                              ...editor,
                              settings: { ...editor.settings, [key]: e.target.value },
                            })
                          }
                          className="h-8 text-xs"
                        />
                        <p className="text-[11px] text-neutral-500 dark:text-neutral-400 leading-snug">{meta.hint}</p>
                      </div>
                    );
                  })}
                </div>

                {/* Add custom setting parameter */}
                <div className="pt-2 border-t border-black/[0.06] dark:border-white/[0.08] flex flex-wrap items-center gap-2">
                  <Input
                    value={newParamKey}
                    onChange={(e) => setNewParamKey(e.target.value)}
                    placeholder="custom_param_key"
                    className="flex-1 min-w-[130px] h-8 font-mono text-xs"
                  />
                  <select
                    value={newParamType}
                    onChange={(e) => setNewParamType(e.target.value as 'string' | 'number' | 'boolean')}
                    className="h-8 rounded-xl bg-white dark:bg-[#19191F] border border-black/[0.08] dark:border-white/[0.1] px-2 text-neutral-900 dark:text-white text-xs"
                  >
                    <option value="string">Text</option>
                    <option value="number">Number</option>
                    <option value="boolean">Boolean</option>
                  </select>
                  <Input
                    value={newParamValue}
                    onChange={(e) => setNewParamValue(e.target.value)}
                    placeholder={newParamType === 'boolean' ? 'true / false' : 'value'}
                    className="w-32 h-8 text-xs"
                  />
                  <Button type="button" size="sm" variant="secondary" onClick={addCustomSetting} className="h-8 text-xs gap-1">
                    <Plus className="w-3 h-3" /> Add
                  </Button>
                </div>
              </div>
            </div>

            {/* Modal Footer */}
            <div className="px-4 sm:px-5 py-3 border-t border-black/[0.06] dark:border-white/[0.08] flex flex-wrap sm:flex-nowrap items-center justify-between gap-2 bg-neutral-50/80 dark:bg-black/20 shrink-0">
              <div>
                {!editor.isNew && editor.is_builtin && (
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    disabled={isSavingEditor}
                    onClick={handleResetDefaults}
                    className="text-xs text-neutral-500 hover:text-neutral-900 dark:text-neutral-400 dark:hover:text-white gap-1.5"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    Reset to Defaults
                  </Button>
                )}
              </div>
              <div className="flex items-center gap-2 flex-1 sm:flex-initial justify-end">
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  disabled={isSavingEditor}
                  onClick={() => setEditor(null)}
                  className="text-xs flex-1 sm:flex-initial justify-center"
                >
                  Cancel
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="primary"
                  disabled={isSavingEditor}
                  onClick={handleSaveEditor}
                  className="text-xs bg-emerald-500 hover:bg-emerald-600 text-black font-semibold gap-1.5 flex-1 sm:flex-initial justify-center"
                >
                  <Save className="w-3.5 h-3.5" />
                  {isSavingEditor ? 'Saving...' : editor.isNew ? 'Create Cron Job' : 'Save Changes'}
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}
      {/* Last Run Logs Modal */}
      {showRunLogsModal && lastRunResult && (
        <div
          className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-3"
          onClick={(e) => {
            if (e.target === e.currentTarget) setShowRunLogsModal(false);
          }}
        >
          <div className="w-full max-w-2xl bg-white dark:bg-[#131317] border border-black/[0.08] dark:border-white/[0.08] rounded-2xl shadow-2xl overflow-hidden flex flex-col max-h-[80vh]">
            <div className="px-4 py-3 border-b border-black/[0.06] dark:border-white/[0.08] flex items-center justify-between gap-2 bg-neutral-50 dark:bg-[#18181F]">
              <div className="flex items-center gap-2 min-w-0">
                <Terminal className="w-4 h-4 text-emerald-500 shrink-0" />
                <span className="text-xs font-semibold text-neutral-950 dark:text-white truncate">
                  {lastRunResult.jobName} · Run {lastRunResult.runId.slice(0, 8)}
                </span>
                <Badge
                  variant={
                    lastRunResult.status === 'completed'
                      ? 'success'
                      : lastRunResult.status === 'skipped'
                      ? 'warning'
                      : 'destructive'
                  }
                  className="text-[10px] uppercase"
                >
                  {lastRunResult.status}
                </Badge>
              </div>
              <button
                onClick={() => setShowRunLogsModal(false)}
                className="p-1.5 rounded-lg hover:bg-neutral-200/70 dark:hover:bg-white/10 text-neutral-500 hover:text-neutral-900 dark:text-neutral-400 dark:hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-4 font-mono text-xs overflow-y-auto space-y-2 text-neutral-700 dark:text-neutral-300">
              {lastRunResult.logs.length === 0 ? (
                <div className="text-neutral-500">
                  {lastRunResult.summary || 'No detailed log entries recorded for this run.'}
                </div>
              ) : (
                lastRunResult.logs.map((l) => (
                  <div key={l.id} className="flex items-start gap-2 leading-relaxed">
                    <span className="text-[10px] text-neutral-400 dark:text-neutral-500 shrink-0 tabular-nums">
                      {formatUtcTimestamp(l.timestamp)}
                    </span>
                    <span
                      className={`text-[10px] px-1 rounded shrink-0 ${
                        l.level === 'ERROR'
                          ? 'bg-red-500/15 text-red-600 dark:text-red-400'
                          : l.level === 'WARN' || l.level === 'WARNING'
                          ? 'bg-amber-500/15 text-amber-600 dark:text-amber-400'
                          : 'bg-neutral-100 dark:bg-neutral-800 text-neutral-500 dark:text-neutral-400'
                      }`}
                    >
                      {l.level}
                    </span>
                    <span className="flex-1 break-words text-neutral-800 dark:text-neutral-200">{l.message}</span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={confirmDeleteSched !== null}
        onClose={() => !deletingSched && setConfirmDeleteSched(null)}
        onConfirm={confirmAndDeleteSchedule}
        title={confirmDeleteSched ? `Delete schedule "${confirmDeleteSched.name}"?` : 'Delete schedule?'}
        description="This deletes the custom cron job configuration from this workspace."
        confirmLabel="Delete Schedule"
        variant="danger"
        loading={deletingSched}
      />

      <ToastContainer toasts={toast.toasts} onDismiss={toast.dismiss} />
    </PageContainer>
  );
};
