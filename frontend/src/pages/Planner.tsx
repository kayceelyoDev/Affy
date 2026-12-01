import React, { useState, useEffect } from 'react';
import {
  Calendar,
  Lock,
  Unlock,
  CheckCircle2,
  Sparkles,
  RefreshCw,
  Film,
  Send,
  Clock,
  Shuffle,
  TrendingUp,
  Trophy,
  Compass,
  Sliders,
  ChevronDown,
  ChevronUp,
  Eye,
  X,
  Info,
  Plus,
  Trash2,
  Edit3,
  History,
} from 'lucide-react';
import { useAccount } from '../context/AccountContext';
import { useWorkspace } from '../context/WorkspaceContext';
import {
  Button,
  Card,
  Badge,
  PageHeader,
  PageContainer,
  SectionGroup,
  HeroSummaryBand,
  PageGuideBanner,
  ConfirmDialog,
  Modal,
  Input,
  Textarea,
  Switch,
  EmptyState,
  ErrorBanner,
  LoadingState,
  cn,
} from '../components/ui';
import { Timeline24hStrip, StackedDistributionBar } from '../components/ui/Charts';
import { api } from '../api/client';

interface PointLedgerEvent {
  post_id: number;
  stage: string;
  kind: string;
  raw_points: number;
  decayed_points: number;
  event_date: string;
  hook_style?: string | null;
  detail?: Record<string, any>;
}

interface SlotSelectionMeta {
  slot_type?: string;
  points?: number;
  raw_points?: number;
  delta_7d?: number;
  tier?: string;
  trend?: string;
  matured_posts?: number;
  total_posts?: number;
  total_views?: number;
  total_orders?: number;
  days_since_last_post?: number | null;
  in_cooldown?: boolean;
  rank_score?: number;
  exploration_score?: number;
  discovery_quota?: number;
  discovery_reason?: string;
  hook_reason?: string;
  recent_events?: PointLedgerEvent[];
  alternatives?: Array<{
    product_id: number;
    product_name: string;
    points: number;
    tier: string;
  }>;
}

interface PlanSlotItem {
  id?: number;
  slot_index: number;
  scheduled_time: string;
  product_id: number | null;
  product_name: string;
  style_id: string;
  hook_style: string;
  hook_text: string | null;
  reason: string;
  locked: boolean;
  source: string;
  status: string;
  slot_type?: 'winner' | 'explore' | 'discovery' | string | null;
  points_snapshot?: number | null;
  selection?: SlotSelectionMeta;
}

interface PlanResponse {
  plan_id?: number;
  date: string;
  status: string;
  dry_run: boolean;
  learning_mode?: boolean;
  matured_posts_count?: number;
  discovery_quota?: number;
  discovery_reason?: string | null;
  summary?: {
    winner_count: number;
    explore_count: number;
    discovery_count: number;
  };
  slots_count: number;
  slots: PlanSlotItem[];
}

interface ProductOption {
  id: number;
  name: string;
  active?: boolean;
}

interface PlanHistoryItem {
  id: number;
  date: string;
  status: string;
  slots_count: number;
  published_count: number;
  rendered_count: number;
}

function getTomorrowDateStr(tz: string): string {
  const nowStr = new Intl.DateTimeFormat('en-CA', {
    timeZone: tz || 'Asia/Manila',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(new Date());
  const base = new Date(`${nowStr}T00:00:00Z`);
  base.setUTCDate(base.getUTCDate() + 1);
  return base.toISOString().slice(0, 10);
}

function hhmmToHour(hhmm?: string): number {
  const m = /^(\d{1,2}):(\d{2})$/.exec((hhmm || '').trim());
  if (!m) return 12;
  return Number(m[1]) + Number(m[2]) / 60;
}

export const PlannerPage: React.FC = () => {
  const { activeAccount } = useAccount();
  const { timezone, liveClock } = useWorkspace();
  const isZernio = activeAccount?.publisher_provider === 'zernio';
  const [plan, setPlan] = useState<PlanResponse | null>(null);
  const [selectedDate, setSelectedDate] = useState<string>('');
  const [planHistory, setPlanHistory] = useState<PlanHistoryItem[]>([]);
  const [showAddSlot, setShowAddSlot] = useState(false);
  const [newSlotProductId, setNewSlotProductId] = useState<number>(0);
  const [newSlotTime, setNewSlotTime] = useState('12:00');
  const [addingSlot, setAddingSlot] = useState(false);
  const [dryRunMode, setDryRunMode] = useState(false);
  const [autoApproveMode, setAutoApproveMode] = useState(true);
  const [selectedBatchStyle, setSelectedBatchStyle] = useState<string>('default');
  const [availableStyles, setAvailableStyles] = useState<{ id: string; name: string }[]>([]);
  const [availableProducts, setAvailableProducts] = useState<ProductOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewPlan, setPreviewPlan] = useState<PlanResponse | null>(null);
  const [expandedWhySlots, setExpandedWhySlots] = useState<Record<number, boolean>>({});
  const [editing, setEditing] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [confirmDeleteSlotId, setConfirmDeleteSlotId] = useState<number | null>(null);
  const [deletingSlot, setDeletingSlot] = useState(false);
  const [showTimesModal, setShowTimesModal] = useState(false);
  const [dailyTimes, setDailyTimes] = useState<string[]>(['09:00', '11:00', '14:00', '16:00', '19:00', '21:00']);
  const [newDailyTime, setNewDailyTime] = useState('12:30');
  const [savingTimes, setSavingTimes] = useState(false);
  const [hookModalSlot, setHookModalSlot] = useState<{
    id: number;
    productName: string;
    hookStyle: string;
    hookText: string;
    scheduledTime: string;
  } | null>(null);
  const [savingHook, setSavingHook] = useState(false);

  const toggleWhySlot = (slotIdx: number) => {
    setExpandedWhySlots((prev) => ({ ...prev, [slotIdx]: !prev[slotIdx] }));
  };

  const handlePreviewTomorrow = async () => {
    setPreviewLoading(true);
    setErrorMsg(null);
    try {
      const tomorrow = getTomorrowDateStr(timezone);
      const data = await api.post<PlanResponse>('/api/planner/generate', {
        date: tomorrow,
        dry_run: true,
        auto_approve: autoApproveMode,
      });
      setPreviewPlan(data);
    } catch (err: any) {
      setErrorMsg(`Tomorrow preview failed: ${err?.message || 'Unknown error'}`);
    } finally {
      setPreviewLoading(false);
    }
  };

  const fetchPlanHistory = async () => {
    try {
      const res = await api.get<{ items: PlanHistoryItem[] }>('/api/planner/plans?limit=30');
      setPlanHistory(res?.items || []);
    } catch {
      /* non-fatal */
    }
  };

  const fetchTodayPlan = async (dateOverride?: string) => {
    const target = dateOverride !== undefined ? dateOverride : selectedDate;
    setLoading(true);
    setErrorMsg(null);
    try {
      const url = target ? `/api/planner/today?date=${encodeURIComponent(target)}` : '/api/planner/today';
      const data = await api.get<PlanResponse>(url);
      setPlan(data);
      fetchPlanHistory();
    } catch (err: any) {
      setErrorMsg(`Failed to load daily plan: ${err?.message || 'Unknown error'}`);
    } finally {
      setLoading(false);
    }
  };

  const openDailyTimesModal = async () => {
    try {
      const items = await api.get<Array<{ key: string; value: string }>>('/api/settings');
      const raw = items.find((i) => i.key === 'PLANNER_SLOT_TIMES')?.value || '';
      if (raw) {
        const parsed = raw.startsWith('[') ? JSON.parse(raw) : raw.split(',').map((t) => t.trim());
        const valid = Array.isArray(parsed)
          ? parsed.filter((t: any) => typeof t === 'string' && /^\d{2}:\d{2}$/.test(t))
          : [];
        if (valid.length > 0) setDailyTimes(valid.sort());
      }
    } catch {
      /* fallback to existing state */
    }
    setShowTimesModal(true);
  };

  const handleSaveDailyTimes = async () => {
    const cleaned = Array.from(new Set(dailyTimes.filter((t) => /^\d{2}:\d{2}$/.test(t)))).sort().slice(0, 15);
    if (cleaned.length === 0) {
      setErrorMsg('Please keep at least one HH:MM daily posting time.');
      return;
    }
    setSavingTimes(true);
    setErrorMsg(null);
    try {
      await api.put('/api/settings/PLANNER_SLOT_TIMES', { value: JSON.stringify(cleaned), is_secret: false });
      await api.put('/api/settings/PLANNER_SLOTS_PER_DAY', { value: String(cleaned.length), is_secret: false });
      setDailyTimes(cleaned);
      setShowTimesModal(false);
      setActionMsg(`Saved ${cleaned.length} daily posting time(s) (${timezone}). Regenerate or refresh to apply.`);
    } catch (err: any) {
      setErrorMsg(`Failed to save daily times: ${err?.message || 'Unknown error'}`);
    } finally {
      setSavingTimes(false);
    }
  };

  useEffect(() => {
    fetchTodayPlan();
    api
      .get<any[]>('/api/styles')
      .then((res) => {
        if (res) setAvailableStyles(res);
      })
      .catch((err: any) => {
        setErrorMsg(`Failed to load render styles: ${err?.message || 'Unknown error'}`);
      });
    api
      .get<ProductOption[]>('/api/products')
      .then((res) => {
        if (res) setAvailableProducts(res.filter((p) => p.active !== false));
      })
      .catch(() => {
        /* non-fatal; product selector simply falls back to current label */
      });
  }, []);

  const handleGeneratePlan = async () => {
    setGenerating(true);
    setErrorMsg(null);
    setActionMsg(null);
    try {
      const data = await api.post<PlanResponse>('/api/planner/generate', {
        dry_run: dryRunMode,
        auto_approve: autoApproveMode,
        force_regenerate: true,
      });

      setPlan(data);
      setActionMsg(
        dryRunMode
          ? 'Dry-run simulation generated (not saved to database).'
          : "Today's plan regenerated using yesterday's trends and zero-sales product rotation."
      );
    } catch (err: any) {
      setErrorMsg(`Plan generation failed: ${err?.message || 'Unknown error'}`);
    } finally {
      setGenerating(false);
    }
  };

  const handleRunAutoEdit = async (slotId?: number, slotStyle?: string) => {
    setEditing(true);
    setErrorMsg(null);
    setActionMsg(null);
    try {
      const payload: any = {};
      if (slotId) {
        payload.slot_id = slotId;
        if (slotStyle) payload.style_id = slotStyle;
      } else if (selectedBatchStyle !== 'default') {
        payload.style_id = selectedBatchStyle;
      }
      const res = await api.post<{ message?: string }>('/api/renders/auto-edit', payload);
      setActionMsg(res.message || 'FFmpeg auto-edit jobs queued. Telegram will notify once renders finish.');
      await fetchTodayPlan();
    } catch (err: any) {
      setErrorMsg(`Auto-edit failed: ${err?.message || 'Unknown error'}`);
    } finally {
      setEditing(false);
    }
  };

  const handleUpdateSlotStyle = async (slotId: number, styleId: string) => {
    setErrorMsg(null);
    try {
      await api.put(`/api/planner/slots/${slotId}`, { style_id: styleId });
      setPlan((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          slots: prev.slots.map((s) => (s.id === slotId ? { ...s, style_id: styleId } : s)),
        };
      });
      setActionMsg(`Updated slot style to ${styleId.replace(/_/g, ' ')}.`);
    } catch (err: any) {
      setErrorMsg(`Failed to update style: ${err?.message || 'Unknown error'}`);
    }
  };

  const handleUpdateSlotProduct = async (slotId: number, productId: number) => {
    setErrorMsg(null);
    const chosen = availableProducts.find((p) => p.id === productId);
    try {
      await api.put(`/api/planner/slots/${slotId}`, { product_id: productId });
      setPlan((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          slots: prev.slots.map((s) =>
            s.id === slotId
              ? {
                  ...s,
                  product_id: productId,
                  product_name: chosen?.name || s.product_name,
                  source: 'user',
                }
              : s
          ),
        };
      });
      setActionMsg(`Swapped slot product to "${chosen?.name || productId}".`);
    } catch (err: any) {
      setErrorMsg(`Failed to swap product: ${err?.message || 'Unknown error'}`);
    }
  };

  const handleUpdateSlotTime = async (slotId: number, scheduledTime: string) => {
    if (!/^\d{2}:\d{2}$/.test(scheduledTime)) return;
    setErrorMsg(null);
    try {
      await api.put(`/api/planner/slots/${slotId}`, { scheduled_time: scheduledTime });
      setPlan((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          slots: prev.slots.map((s) => (s.id === slotId ? { ...s, scheduled_time: scheduledTime } : s)),
        };
      });
      setActionMsg(`Updated slot posting time to ${scheduledTime} (${timezone}).`);
    } catch (err: any) {
      setErrorMsg(`Failed to update slot time: ${err?.message || 'Unknown error'}`);
    }
  };

  const handleSaveSlotHook = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!hookModalSlot) return;
    setSavingHook(true);
    setErrorMsg(null);
    try {
      await api.patch(`/api/planner/slots/${hookModalSlot.id}`, {
        hook_style: hookModalSlot.hookStyle.trim(),
        hook_text: hookModalSlot.hookText.trim(),
        scheduled_time: hookModalSlot.scheduledTime,
      });
      setPlan((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          slots: prev.slots.map((s) =>
            s.id === hookModalSlot.id
              ? {
                  ...s,
                  hook_style: hookModalSlot.hookStyle.trim(),
                  hook_text: hookModalSlot.hookText.trim(),
                  scheduled_time: hookModalSlot.scheduledTime,
                }
              : s
          ),
        };
      });
      setActionMsg(`Updated hook & timing for ${hookModalSlot.productName}.`);
      setHookModalSlot(null);
    } catch (err: any) {
      setErrorMsg(`Failed to save slot hook: ${err?.message || 'Unknown error'}`);
    } finally {
      setSavingHook(false);
    }
  };

  const handleAddExtraSlot = async (e: React.FormEvent) => {
    e.preventDefault();
    const pid = newSlotProductId || availableProducts[0]?.id;
    if (!pid) {
      setErrorMsg('No active product available to add.');
      return;
    }
    setAddingSlot(true);
    setErrorMsg(null);
    try {
      await api.post('/api/planner/slots', {
        date: plan?.date,
        product_id: pid,
        scheduled_time: newSlotTime,
        style_id: selectedBatchStyle !== 'default' && selectedBatchStyle !== 'random' ? selectedBatchStyle : 'punchy_zoom',
      });
      setShowAddSlot(false);
      setActionMsg(`Added flexible slot at ${newSlotTime} (${timezone}).`);
      await fetchTodayPlan();
    } catch (err: any) {
      setErrorMsg(`Failed to add slot: ${err?.message || 'Unknown error'}`);
    } finally {
      setAddingSlot(false);
    }
  };

  const confirmAndDeleteSlot = async () => {
    if (!confirmDeleteSlotId) return;
    setDeletingSlot(true);
    setErrorMsg(null);
    try {
      await api.delete(`/api/planner/slots/${confirmDeleteSlotId}`);
      setActionMsg('Removed slot from plan.');
      setConfirmDeleteSlotId(null);
      await fetchTodayPlan();
    } catch (err: any) {
      setErrorMsg(`Failed to delete slot: ${err?.message || 'Unknown error'}`);
    } finally {
      setDeletingSlot(false);
    }
  };

  const handlePublishAll = async (slotId?: number) => {
    setPublishing(true);
    setErrorMsg(null);
    setActionMsg(null);
    const provLabel = isZernio ? 'Zernio' : 'Buffer Queue';
    try {
      if (slotId) {
        await api.post('/api/posts/publish-slot', { slot_id: slotId, mode: isZernio ? 'now' : 'queue' });
        setActionMsg(`Slot #${slotId} published via ${provLabel}.`);
      } else {
        const res = await api.post<{ message?: string }>('/api/posts/publish-all', { mode: isZernio ? 'now' : 'queue' });
        setActionMsg(res.message || `All rendered videos pushed via ${provLabel}.`);
      }
      await fetchTodayPlan();
    } catch (err: any) {
      setErrorMsg(`${provLabel} publish error: ${err?.message || 'Unknown error'}`);
    } finally {
      setPublishing(false);
    }
  };

  const handleToggleLock = async (slotId: number) => {
    setErrorMsg(null);
    try {
      await api.post(`/api/planner/slots/${slotId}/lock`);
      await fetchTodayPlan();
    } catch (err: any) {
      setErrorMsg(`Failed to toggle slot lock: ${err?.message || 'Unknown error'}`);
    }
  };

  const handleApproveAll = async () => {
    setErrorMsg(null);
    try {
      await api.post('/api/planner/approve');
      setActionMsg('All slots approved for rendering and Buffer queue upload.');
      await fetchTodayPlan();
    } catch (err: any) {
      setErrorMsg(`Approval failed: ${err?.message || 'Unknown error'}`);
    }
  };

  return (
    <PageContainer>
      <PageHeader
        title={`${selectedDate ? `Plan · ${selectedDate}` : `Today's Strategy Plan${plan?.date ? ` · ${plan.date}` : ''}`}`}
        subtitle={
          isZernio
            ? 'Flexible in-app slots (up to 15/day) feeding FFmpeg auto-edit and Zernio direct TikTok publishing.'
            : 'Points-based daily allocation (Winners + Dynamic 2–3 Discovery) feeding FFmpeg auto-edit and Buffer Queue.'
        }
        icon={<Calendar className="w-4 h-4 text-sky-500" />}
        actions={
          <>
            <Button variant="secondary" size="sm" onClick={() => fetchTodayPlan()} disabled={loading}>
              <RefreshCw className={cn('w-3.5 h-3.5', loading && 'animate-spin')} />
              Refresh
            </Button>

            <Button variant="secondary" size="sm" onClick={openDailyTimesModal}>
              <Clock className="w-3.5 h-3.5" />
              Edit Daily Times
            </Button>

            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                setNewSlotProductId(availableProducts[0]?.id || 0);
                setShowAddSlot((v) => !v);
              }}
            >
              <Plus className="w-3.5 h-3.5" />
              Add Slot
            </Button>

            <Button size="sm" variant="secondary" disabled={previewLoading} onClick={handlePreviewTomorrow}>
              <Eye className={cn('w-3.5 h-3.5', previewLoading && 'animate-spin')} />
              {previewLoading ? 'Simulating...' : 'Preview Tomorrow'}
            </Button>

            <Button size="sm" variant="secondary" disabled={generating} onClick={handleGeneratePlan}>
              <Sparkles className={cn('w-3.5 h-3.5', generating && 'animate-spin')} />
              {generating ? 'Generating...' : 'Regenerate Plan'}
            </Button>

            <Button
              size="sm"
              variant="primary"
              disabled={editing || !plan || plan.slots.length === 0}
              onClick={() => handleRunAutoEdit()}
              className="justify-center"
            >
              <Film className={cn('w-3.5 h-3.5', editing && 'animate-spin')} />
              Run Auto-Edit All
            </Button>

            <Button
              size="sm"
              variant="primary"
              disabled={publishing || !plan || plan.slots.length === 0}
              onClick={() => handlePublishAll()}
              className="bg-emerald-600 hover:bg-emerald-700 dark:bg-emerald-500 dark:hover:bg-emerald-400 dark:text-neutral-950 text-white justify-center"
            >
              <Send className={cn('w-3.5 h-3.5', publishing && 'animate-spin')} />
              {isZernio ? 'Post All via Zernio' : 'Push All to Buffer'}
            </Button>
          </>
        }
      />

      {/* Plain-English Workflow Guide */}
      <PageGuideBanner
        storageKey="planner"
        title="How Today's Plan chooses products & posting times"
        summary="Autopilot fills your daily slots with top-scoring Winners plus Discovery items to test new products. Lock any slot to keep it across regenerations."
        steps={[
          'Set your posting times with Edit Daily Times',
          'Regenerate Plan or swap any slot product/style',
          'Run Auto-Edit All to render videos, then Post All',
        ]}
      />

      {/* Warm Editorial Timeline & Historical Lookback Hero Band */}
      <HeroSummaryBand>
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-center">
          <div className="lg:col-span-5 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-[11px] font-semibold uppercase tracking-wider text-neutral-500 dark:text-neutral-400">
                  Daily Cadence &amp; History
                </div>
                <div className="flex items-baseline gap-2.5 mt-0.5">
                  <span className="text-2xl font-bold tabular-nums text-neutral-950 dark:text-white">
                    {plan?.slots.length ?? 0} Slots
                  </span>
                  <span className="text-xs text-emerald-600 dark:text-emerald-400 font-medium tabular-nums">
                    {plan?.slots.filter((s) => s.status === 'posted' || s.status === 'published').length ?? 0} posted ·{' '}
                    {plan?.slots.filter((s) => s.status === 'rendered').length ?? 0} rendered
                  </span>
                </div>
              </div>
              <div className="text-right">
                <div className="text-[10px] uppercase tracking-wider text-neutral-400">{timezone}</div>
                <div className="text-xs font-mono font-semibold text-neutral-800 dark:text-neutral-200 tabular-nums">
                  {liveClock}
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <div className="flex items-center gap-1.5 text-xs text-neutral-500 dark:text-neutral-400">
                <History className="w-3.5 h-3.5" />
                <span>Date:</span>
              </div>
              <input
                type="date"
                value={selectedDate || plan?.date || ''}
                onChange={(e) => {
                  const val = e.target.value;
                  setSelectedDate(val);
                  fetchTodayPlan(val);
                }}
                className="h-8 px-2.5 rounded-lg bg-white/90 dark:bg-[#1C1C24] hairline-border text-xs font-mono text-neutral-900 dark:text-white"
              />
              {planHistory.length > 0 && (
                <select
                  value={selectedDate || plan?.date || ''}
                  onChange={(e) => {
                    const val = e.target.value;
                    setSelectedDate(val);
                    fetchTodayPlan(val);
                  }}
                  className="h-8 px-2.5 rounded-lg bg-white/90 dark:bg-[#1C1C24] hairline-border text-xs text-neutral-800 dark:text-neutral-200 max-w-[190px]"
                  title="Jump to saved plan"
                >
                  {planHistory.map((p) => (
                    <option key={p.id} value={p.date}>
                      {p.date} ({p.published_count}/{p.slots_count} posted)
                    </option>
                  ))}
                </select>
              )}
              {selectedDate && (
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-8 px-2 text-xs"
                  onClick={() => {
                    setSelectedDate('');
                    fetchTodayPlan('');
                  }}
                >
                  Today
                </Button>
              )}
            </div>
          </div>

          <div className="lg:col-span-7">
            <Timeline24hStrip
              timezoneLabel={timezone}
              currentTimeLabel={liveClock}
              currentHour={(() => {
                const m = /(\d{2}):(\d{2})/.exec(liveClock || '');
                return m ? Number(m[1]) + Number(m[2]) / 60 : undefined;
              })()}
              markers={(plan?.slots || []).map((s, idx) => ({
                id: `slot-${s.id ?? idx}`,
                hour: hhmmToHour(s.scheduled_time),
                label: s.scheduled_time || `Slot ${idx + 1}`,
                detail: `${s.product_name} (${s.slot_type || s.source || 'slot'})`,
                status:
                  s.status === 'posted' || s.status === 'published'
                    ? 'done'
                    : s.status === 'rendering'
                      ? 'active'
                      : s.status === 'rendered'
                        ? 'scheduled'
                        : 'warning',
              }))}
            />
          </div>
        </div>
      </HeroSummaryBand>

      {/* Unified Strategy Controls & Slot Mix Card */}
      <Card className="p-0 overflow-hidden">
        {/* Top Row: Slot Mix Summary + Approve */}
        {plan && plan.slots.length > 0 && (() => {
          const winCnt = plan.summary?.winner_count ?? plan.slots.filter((s) => s.slot_type === 'winner').length;
          const expCnt = plan.summary?.explore_count ?? plan.slots.filter((s) => s.slot_type === 'explore').length;
          const discCnt =
            plan.summary?.discovery_count ??
            plan.slots.filter(
              (s) => s.slot_type === 'discovery' || (!s.slot_type && (s.reason || '').toLowerCase().includes('discovery'))
            ).length;
          return (
            <div className="px-4 py-3 hairline-b bg-[#FBFBFC] dark:bg-white/[0.02] space-y-2.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[11px] font-semibold text-neutral-500 uppercase tracking-wider mr-1">
                    Slot Mix
                  </span>
                  {winCnt + expCnt + discCnt > 0 ? (
                    <>
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-medium">
                        <Trophy className="w-3 h-3" /> {winCnt} Winner
                      </span>
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-sky-500/10 text-sky-700 dark:text-sky-300 font-medium">
                        <Sliders className="w-3 h-3" /> {expCnt} Explore
                      </span>
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-violet-500/10 text-violet-700 dark:text-violet-300 font-medium">
                        <Compass className="w-3 h-3" /> {discCnt} Discovery
                      </span>
                    </>
                  ) : (
                    <span className="text-neutral-500">{plan.slots.length} active slots queued</span>
                  )}
                  {plan.discovery_reason && (
                    <span className="text-[11px] text-neutral-500 dark:text-neutral-400">
                      · {plan.discovery_reason}
                    </span>
                  )}
                </div>

                {plan.status !== 'approved' && !dryRunMode && (
                  <Button size="sm" variant="secondary" onClick={handleApproveAll}>
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500" />
                    Approve All Today
                  </Button>
                )}
              </div>
              {winCnt + expCnt + discCnt > 0 && (
                <StackedDistributionBar
                  valueFormatter={(v) => `${v} slots`}
                  segments={[
                    { id: 'winner', label: 'Winner', value: winCnt, color: '#10b981' },
                    { id: 'explore', label: 'Explore', value: expCnt, color: '#0ea5e9' },
                    { id: 'discovery', label: 'Discovery', value: discCnt, color: '#8b5cf6' },
                  ]}
                />
              )}
            </div>
          );
        })()}

        {/* Bottom Row: Batch Style + Planner Simulation Controls */}
        <div className="px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
          <div className="flex flex-wrap items-center gap-5">
            <label className="flex items-center gap-2.5 cursor-pointer select-none">
              <Switch
                checked={autoApproveMode}
                onChange={setAutoApproveMode}
                label="Auto-Approve Slots"
              />
              <span className="font-medium text-neutral-800 dark:text-neutral-200">
                Auto-Approve Slots
              </span>
            </label>

            <label className="flex items-center gap-2.5 cursor-pointer select-none">
              <Switch
                checked={dryRunMode}
                onChange={setDryRunMode}
                label="Dry-Run Mode"
              />
              <span className="font-medium text-neutral-800 dark:text-neutral-200">
                Dry-Run Simulation
              </span>
            </label>
          </div>

          <div className="flex items-center gap-2">
            <span className="text-[11px] text-neutral-500 shrink-0">Batch Render Style:</span>
            <select
              value={selectedBatchStyle}
              onChange={(e) => setSelectedBatchStyle(e.target.value)}
              className="h-8 text-xs rounded-lg bg-[#F8FAFC] dark:bg-[#1C1C24] hairline-border px-2.5 text-neutral-700 dark:text-neutral-200 cursor-pointer focus:outline-none truncate max-w-[200px]"
              title="Select rendering style"
            >
              <option value="default">Default Style (Settings)</option>
              <option value="random">Random / Diverse (All Styles)</option>
              {(availableStyles.length > 0
                ? availableStyles
                : [
                    { id: 'classic_hook', name: 'Classic Hook' },
                    { id: 'clean_showcase', name: 'Clean Showcase' },
                    { id: 'promo_pop', name: 'Promo Pop' },
                    { id: 'punchy_zoom', name: 'Punchy Zoom' },
                    { id: 'smooth_flow', name: 'Smooth Flow' },
                  ]
              ).map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </div>
        </div>
      </Card>

      {errorMsg && (
        <ErrorBanner
          error={errorMsg}
          onRetry={fetchTodayPlan}
          onDismiss={() => setErrorMsg(null)}
        />
      )}

      {actionMsg && (
        <div className="p-3.5 rounded-2xl text-xs flex items-center gap-2.5 hairline-border bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-500/10 dark:border-emerald-500/25 dark:text-emerald-300">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{actionMsg}</span>
        </div>
      )}

      {showAddSlot && (
        <Card className="p-4">
          <form onSubmit={handleAddExtraSlot} className="flex flex-wrap items-end gap-3 text-xs">
            <div className="flex-1 min-w-[200px]">
              <label className="block text-[11px] font-medium text-neutral-600 dark:text-neutral-300 mb-1">
                Product for Extra Slot
              </label>
              <select
                value={newSlotProductId || availableProducts[0]?.id || ''}
                onChange={(e) => setNewSlotProductId(Number(e.target.value))}
                className="w-full h-9 rounded-lg bg-[#F7F8FA] dark:bg-[#1C1C24] hairline-border px-2.5 text-xs text-neutral-900 dark:text-white"
              >
                {availableProducts.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-medium text-neutral-600 dark:text-neutral-300 mb-1">
                Posting Time ({timezone})
              </label>
              <input
                type="time"
                value={newSlotTime}
                onChange={(e) => setNewSlotTime(e.target.value)}
                className="h-9 px-2.5 rounded-lg bg-[#F7F8FA] dark:bg-[#1C1C24] hairline-border text-xs font-mono text-neutral-900 dark:text-white"
              />
            </div>
            <div className="flex items-center gap-2">
              <Button type="submit" size="sm" variant="primary" disabled={addingSlot}>
                {addingSlot ? 'Adding...' : 'Add to Plan'}
              </Button>
              <Button type="button" size="sm" variant="secondary" onClick={() => setShowAddSlot(false)}>
                Cancel
              </Button>
            </div>
          </form>
        </Card>
      )}

      {/* Learning Mode Banner (< 12 matured posts) */}
      {plan?.learning_mode && (
        <div className="p-3.5 rounded-2xl text-xs flex items-start gap-2.5 hairline-border bg-amber-50/90 text-amber-800 border-amber-200/80 dark:bg-amber-500/10 dark:border-amber-500/25 dark:text-amber-300">
          <Info className="w-4 h-4 shrink-0 mt-0.5" />
          <div>
            <span className="font-semibold">
              Learning Mode Active ({plan.matured_posts_count ?? 0} / 12 matured posts):
            </span>{' '}
            Posts earn points once they reach 48h maturity against account medians. Until then, Discovery rotates untested products fairly so every item gets equal opportunity.
          </div>
        </div>
      )}

      {/* Tomorrow Dry-Run Preview Modal/Drawer (non-destructive) */}
      {previewPlan && (
        <Card className="p-4 sm:p-5 space-y-3.5 border-sky-500/30 bg-sky-500/[0.03] dark:bg-sky-500/[0.06]">
          <div className="flex items-start justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <Badge variant="secondary">DRY-RUN PREVIEW · {previewPlan.date}</Badge>
                <span className="text-xs font-semibold text-neutral-900 dark:text-white">
                  Tomorrow&apos;s Points-Based Plan Preview
                </span>
              </div>
              <p className="text-[11px] text-neutral-500 dark:text-neutral-400 mt-1">
                {previewPlan.discovery_reason || 'Simulation only — today’s saved plan and database remain untouched.'}
              </p>
            </div>
            <button
              onClick={() => setPreviewPlan(null)}
              className="p-1.5 rounded-lg hover:bg-neutral-200/70 dark:hover:bg-white/10 text-neutral-500"
              aria-label="Close tomorrow preview"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5 text-xs">
            {previewPlan.slots.map((ps) => {
              const st = ps.slot_type || 'explore';
              const badgeCls =
                st === 'winner'
                  ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                  : st === 'discovery'
                    ? 'bg-violet-500/15 text-violet-700 dark:text-violet-300'
                    : 'bg-sky-500/15 text-sky-700 dark:text-sky-300';
              const pts = ps.points_snapshot ?? 0;
              return (
                <div
                  key={`prev-${ps.slot_index}`}
                  className="p-3 rounded-xl bg-white dark:bg-[#16161B] hairline-border space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[11px] text-neutral-500">
                      #{ps.slot_index + 1} · {ps.scheduled_time}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <span className={cn('px-2 py-0.5 rounded-full text-[10px] font-semibold capitalize', badgeCls)}>
                        {st}
                      </span>
                      <span className="font-mono text-[10px] font-semibold text-neutral-700 dark:text-neutral-200">
                        {pts > 0 ? `+${pts.toFixed(1)}` : pts.toFixed(1)} pts
                      </span>
                    </div>
                  </div>
                  <div className="font-semibold text-neutral-900 dark:text-white truncate">{ps.product_name}</div>
                  <div className="text-[11px] text-neutral-500 truncate">
                    Hook: {ps.hook_style} {ps.hook_text ? `— "${ps.hook_text}"` : ''}
                  </div>
                </div>
              );
            })}
          </div>
        </Card>
      )}

      {/* Strategy Quota Slots Grid */}
      <SectionGroup
        title="Daily Content Slots"
        subtitle="Click any product or edit style to customize before running FFmpeg auto-edit."
      >
        {loading && !plan ? (
          <LoadingState label="Loading today's strategy plan..." />
        ) : !plan || plan.slots.length === 0 ? (
          <Card>
            <EmptyState
              icon={<Clock className="w-5 h-5" />}
              title="No plan slots generated yet"
              description='Click "Regenerate Plan" to build 6 product-rotated slots for today.'
              action={
                <Button size="sm" onClick={handleGeneratePlan} disabled={generating}>
                  <Sparkles className="w-3.5 h-3.5" />
                  Generate Today&apos;s Plan
                </Button>
              }
            />
          </Card>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5 sm:gap-4">
          {plan.slots.map((slot) => {
            const isPending = slot.status === 'pending' || slot.status === 'approved';
            const isRendering = slot.status === 'rendering';
            const isRendered = slot.status === 'rendered';
            const isPosted = slot.status === 'posted' || slot.status === 'published';
            const slotType = slot.slot_type;
            const isDiscovery =
              slotType === 'discovery' ||
              (!slotType &&
                ((slot.reason || '').toLowerCase().includes('discovery') ||
                  (slot.reason || '').toLowerCase().includes('rotation')));
            const isWinner = slotType === 'winner';
            const isExplore = slotType === 'explore';
            const isTrending = !slotType && (slot.reason || '').toLowerCase().includes('yesterday trend');
            const ptsVal = slot.points_snapshot;
            const hasPointsChip = ptsVal !== undefined && ptsVal !== null;
            const isNewCandidate = (slot.selection?.matured_posts ?? null) === 0 && (ptsVal ?? 0) === 0;
            const isWhyOpen = Boolean(expandedWhySlots[slot.slot_index]);

            return (
              <Card
                key={slot.id ?? `dry-${slot.slot_index}`}
                className={cn(
                  'p-4 sm:p-5 flex flex-col justify-between gap-4 hover:shadow-apple-hover',
                  slot.locked && 'ring-1 ring-neutral-900/20 dark:ring-white/25'
                )}
              >
                <div className="space-y-3">
                  {/* Top Meta Row */}
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-xs font-semibold px-2.5 py-1 rounded-lg bg-neutral-900 text-white dark:bg-white dark:text-neutral-950 tabular-nums">
                        Queue #{slot.slot_index + 1}
                      </span>
                      {slot.id && !isPosted ? (
                        <input
                          type="time"
                          value={slot.scheduled_time || '09:00'}
                          onChange={(e) => handleUpdateSlotTime(slot.id!, e.target.value)}
                          className="h-6 px-1.5 rounded-md hairline-border bg-white dark:bg-neutral-900 text-[11px] font-mono text-neutral-800 dark:text-neutral-200"
                          title={`Edit posting time (${timezone})`}
                        />
                      ) : (
                        <span className="text-[11px] font-mono text-neutral-500">{slot.scheduled_time}</span>
                      )}
                      {isWinner ? (
                        <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
                          <Trophy className="w-2.5 h-2.5" /> Winner
                        </span>
                      ) : isDiscovery ? (
                        <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded-full bg-violet-500/15 text-violet-700 dark:text-violet-300">
                          <Compass className="w-2.5 h-2.5" /> Discovery
                        </span>
                      ) : isExplore ? (
                        <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded-full bg-sky-500/15 text-sky-700 dark:text-sky-300">
                          <Sliders className="w-2.5 h-2.5" /> Explore
                        </span>
                      ) : isTrending ? (
                        <span className="inline-flex items-center gap-1 text-[10px] font-medium px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-600 dark:text-emerald-300">
                          <TrendingUp className="w-2.5 h-2.5" /> Trending
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 text-[10px] font-medium px-2 py-0.5 rounded-full bg-neutral-500/10 text-neutral-600 dark:text-neutral-300">
                          <Shuffle className="w-2.5 h-2.5" /> Rotation
                        </span>
                      )}
                      {hasPointsChip && (
                        <span
                          className={cn(
                            'font-mono text-[10px] font-semibold px-2 py-0.5 rounded-full tabular-nums',
                            isNewCandidate
                              ? 'bg-amber-500/10 text-amber-700 dark:text-amber-300'
                              : ptsVal! > 0
                                ? 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                                : ptsVal! < 0
                                  ? 'bg-red-500/10 text-red-600 dark:text-red-300'
                                  : 'bg-neutral-500/10 text-neutral-600 dark:text-neutral-300'
                          )}
                        >
                          {isNewCandidate ? 'NEW' : `${ptsVal! > 0 ? '+' : ''}${ptsVal!.toFixed(1)} pts`}
                        </span>
                      )}
                    </div>

                    <div className="flex items-center gap-1.5">
                      {slot.id && !isPosted && (
                        <>
                          <button
                            onClick={() =>
                              setHookModalSlot({
                                id: slot.id!,
                                productName: slot.product_name,
                                hookStyle: slot.hook_style || '',
                                hookText: slot.hook_text || '',
                                scheduledTime: slot.scheduled_time || '09:00',
                              })
                            }
                            className="p-1.5 rounded-lg hover:bg-sky-500/10 text-neutral-400 hover:text-sky-500 transition-colors"
                            title="Edit hook & time"
                          >
                            <Edit3 className="w-3.5 h-3.5" />
                          </button>
                          <button
                            onClick={() => setConfirmDeleteSlotId(slot.id!)}
                            className="p-1.5 rounded-lg hover:bg-rose-500/10 text-neutral-400 hover:text-rose-500 transition-colors"
                            title="Remove slot"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </>
                      )}
                      {slot.id && (
                        <button
                          onClick={() => handleToggleLock(slot.id!)}
                          className="p-1.5 rounded-lg hover:bg-neutral-100 dark:hover:bg-white/[0.08] transition-colors"
                          title={slot.locked ? 'Unlock slot' : 'Lock slot'}
                        >
                          {slot.locked ? (
                            <Lock className="w-3.5 h-3.5 text-neutral-900 dark:text-white" />
                          ) : (
                            <Unlock className="w-3.5 h-3.5 text-neutral-400" />
                          )}
                        </button>
                      )}
                      <Badge
                        variant={
                          isPosted
                            ? 'default'
                            : isRendered
                              ? 'secondary'
                              : isRendering
                                ? 'warning'
                                : 'neutral'
                        }
                      >
                        {slot.status ? slot.status.toUpperCase() : 'PENDING'}
                      </Badge>
                    </div>
                  </div>

                  {/* Product Title / Selector */}
                  <div>
                    <div className="text-[10px] text-neutral-400 uppercase tracking-wider font-semibold">
                      Target Product
                    </div>
                    {slot.id && availableProducts.length > 0 && isPending && !slot.locked ? (
                      <select
                        value={slot.product_id ?? ''}
                        onChange={(e) => handleUpdateSlotProduct(slot.id!, Number(e.target.value))}
                        className="mt-1 w-full text-xs font-semibold rounded-lg bg-[#F7F8FA] dark:bg-white/[0.04] hairline-border px-2.5 py-1.5 text-neutral-950 dark:text-white cursor-pointer focus:outline-none truncate"
                        title="Swap target product for this slot"
                      >
                        {!availableProducts.some((p) => p.id === slot.product_id) && slot.product_id && (
                          <option value={slot.product_id}>{slot.product_name}</option>
                        )}
                        {availableProducts.map((p) => (
                          <option key={p.id} value={p.id} className="bg-white dark:bg-[#18181D]">
                            {p.name}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <h3 className="text-sm font-semibold text-neutral-950 dark:text-white truncate mt-0.5">
                        {slot.product_name}
                      </h3>
                    )}
                  </div>

                  {/* Hook, SEO Subtitle & Style Properties */}
                  <div className="space-y-2 text-xs bg-[#F7F8FA] dark:bg-white/[0.04] p-3 rounded-xl hairline-border">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-neutral-400">Hook Angle</span>
                      <span className="font-medium text-neutral-800 dark:text-neutral-200 truncate">
                        {slot.hook_style}
                      </span>
                    </div>
                    {slot.hook_text && (
                      <div className="text-[11px] text-neutral-700 dark:text-neutral-200 italic line-clamp-2 border-t border-black/[0.05] dark:border-white/[0.06] pt-1.5">
                        &ldquo;{slot.hook_text}&rdquo;
                      </div>
                    )}
                    <div className="flex items-center justify-between gap-2 pt-0.5">
                      <span className="text-neutral-400 shrink-0">Edit Style</span>
                      <select
                        value={slot.style_id?.replace(/^style_\d+_/, '') || 'classic_hook'}
                        onChange={(e) => slot.id && handleUpdateSlotStyle(slot.id, e.target.value)}
                        disabled={!slot.id || isRendering || isRendered || isPosted}
                        className="text-[11px] font-medium rounded-lg bg-white dark:bg-[#18181D] hairline-border px-2 py-1 text-neutral-800 dark:text-neutral-200 cursor-pointer focus:outline-none max-w-[155px] truncate"
                        title="Change editing style for this slot"
                      >
                        {(availableStyles.length > 0
                          ? availableStyles
                          : [
                              { id: 'classic_hook', name: 'Classic Hook' },
                              { id: 'clean_showcase', name: 'Clean Showcase' },
                              { id: 'promo_pop', name: 'Promo Pop' },
                              { id: 'punchy_zoom', name: 'Punchy Zoom' },
                              { id: 'smooth_flow', name: 'Smooth Flow' },
                            ]
                        ).map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  {/* Strategy Rationale + Expandable "Why this slot?" Breakdown */}
                  <div className="space-y-2">
                    <p className="text-[11px] text-neutral-500 dark:text-neutral-400 line-clamp-2 leading-relaxed">
                      {slot.reason}
                    </p>
                    {slot.selection && Object.keys(slot.selection).length > 0 && (
                      <div>
                        <button
                          type="button"
                          onClick={() => toggleWhySlot(slot.slot_index)}
                          className="inline-flex items-center gap-1 text-[11px] font-medium text-sky-600 dark:text-sky-400 hover:underline"
                        >
                          {isWhyOpen ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
                          Why this slot?
                        </button>
                        {isWhyOpen && (
                          <div className="mt-2 p-2.5 rounded-xl bg-neutral-50 dark:bg-white/[0.03] hairline-border text-[11px] space-y-2">
                            <div className="flex flex-wrap items-center justify-between gap-1 text-neutral-600 dark:text-neutral-300">
                              <span>
                                Tier: <strong className="uppercase">{slot.selection.tier || 'NEUTRAL'}</strong> ({slot.selection.trend || 'NEW'})
                              </span>
                              <span className="tabular-nums">
                                {slot.selection.matured_posts ?? 0} matured · {slot.selection.total_views ?? 0} views
                              </span>
                            </div>
                            {slot.selection.hook_reason && (
                              <div className="text-neutral-500 dark:text-neutral-400">
                                <span className="font-medium text-neutral-700 dark:text-neutral-200">Hook:</span>{' '}
                                {slot.selection.hook_reason}
                              </div>
                            )}
                            {slot.selection.recent_events && slot.selection.recent_events.length > 0 && (
                              <div className="space-y-1">
                                <div className="font-medium text-neutral-700 dark:text-neutral-200">Point Ledger:</div>
                                {slot.selection.recent_events.slice(0, 4).map((ev, i) => (
                                  <div key={i} className="flex items-center justify-between text-[10.5px] text-neutral-500 tabular-nums">
                                    <span>
                                      {ev.event_date} · {ev.stage} {ev.kind}
                                    </span>
                                    <span
                                      className={cn(
                                        'font-mono font-semibold',
                                        ev.decayed_points > 0
                                          ? 'text-emerald-600 dark:text-emerald-400'
                                          : ev.decayed_points < 0
                                            ? 'text-red-500'
                                            : 'text-neutral-500'
                                      )}
                                    >
                                      {ev.decayed_points > 0 ? '+' : ''}
                                      {ev.decayed_points.toFixed(2)} pts
                                    </span>
                                  </div>
                                ))}
                              </div>
                            )}
                            {slot.selection.alternatives && slot.selection.alternatives.length > 0 && (
                              <div className="text-[10.5px] text-neutral-500 border-t border-black/[0.05] dark:border-white/[0.06] pt-1.5">
                                <span className="font-medium">Runner-ups:</span>{' '}
                                {slot.selection.alternatives
                                  .map((a) => `${a.product_name} (${a.points > 0 ? '+' : ''}${a.points.toFixed(1)})`)
                                  .join(', ')}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </div>

                {/* Slot Action */}
                <div className="pt-3 hairline-t">
                  {isPending && slot.id && (
                    <Button
                      size="sm"
                      variant="secondary"
                      className="w-full justify-center"
                      disabled={editing}
                      onClick={() => handleRunAutoEdit(slot.id, slot.style_id)}
                    >
                      <Film className="w-3.5 h-3.5" />
                      Auto-Edit This Slot
                    </Button>
                  )}

                  {isRendering && (
                    <div className="flex items-center justify-center gap-2 text-xs text-amber-600 dark:text-amber-400 py-1 font-medium">
                      <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                      <span>Rendering with FFmpeg...</span>
                    </div>
                  )}

                  {isRendered && slot.id && (
                    <Button
                      size="sm"
                      variant="primary"
                      className="w-full justify-center bg-emerald-600 hover:bg-emerald-700 text-white"
                      disabled={publishing}
                      onClick={() => handlePublishAll(slot.id)}
                    >
                      <Send className="w-3.5 h-3.5" />
                      {isZernio ? 'Post Now via Zernio' : 'Push to Buffer Queue'}
                    </Button>
                  )}

                  {isPosted && (
                    <div className="text-center text-xs text-emerald-600 dark:text-emerald-400 py-1 flex items-center justify-center gap-1.5 font-medium">
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      <span>{isZernio ? 'Dispatched via Zernio' : 'Queued in Buffer'}</span>
                    </div>
                  )}
                </div>
              </Card>
            );
          })}
          </div>
        )}
      </SectionGroup>

      {/* Edit Daily Times Modal */}
      <Modal
        open={showTimesModal}
        onClose={() => !savingTimes && setShowTimesModal(false)}
        title={`Edit Daily Posting Times (${timezone})`}
      >
        <div className="space-y-4 text-xs">
          <p className="text-neutral-500 dark:text-neutral-400">
            Configure the daily schedule timestamps used by the planner (up to 15 slots/day).
          </p>
          <div className="flex flex-wrap gap-2">
            {dailyTimes.map((tm, idx) => (
              <div key={`${tm}-${idx}`} className="inline-flex items-center gap-1 bg-neutral-100 dark:bg-white/[0.06] px-2 py-1 rounded-lg hairline-border">
                <input
                  type="time"
                  value={tm}
                  onChange={(e) => {
                    const next = [...dailyTimes];
                    next[idx] = e.target.value;
                    setDailyTimes(next);
                  }}
                  className="bg-transparent font-mono text-xs text-neutral-900 dark:text-white focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => setDailyTimes((prev) => prev.filter((_, i) => i !== idx))}
                  className="text-neutral-400 hover:text-rose-500"
                  title="Remove time"
                >
                  <X className="w-3 h-3" />
                </button>
              </div>
            ))}
          </div>
          <div className="flex items-center gap-2 pt-1">
            <input
              type="time"
              value={newDailyTime}
              onChange={(e) => setNewDailyTime(e.target.value)}
              className="h-9 px-2.5 rounded-lg bg-[#F7F8FA] dark:bg-[#1C1C24] hairline-border text-xs font-mono text-neutral-900 dark:text-white"
            />
            <Button
              type="button"
              size="sm"
              variant="secondary"
              disabled={dailyTimes.length >= 15}
              onClick={() => {
                if (/^\d{2}:\d{2}$/.test(newDailyTime) && !dailyTimes.includes(newDailyTime)) {
                  setDailyTimes((prev) => [...prev, newDailyTime].sort());
                }
              }}
            >
              <Plus className="w-3.5 h-3.5" /> Add Time
            </Button>
          </div>
          <div className="flex justify-end gap-2 pt-2 border-t border-black/[0.06] dark:border-white/[0.08]">
            <Button type="button" size="sm" variant="secondary" onClick={() => setShowTimesModal(false)}>
              Cancel
            </Button>
            <Button type="button" size="sm" variant="primary" disabled={savingTimes} onClick={handleSaveDailyTimes}>
              {savingTimes ? 'Saving...' : 'Save Times'}
            </Button>
          </div>
        </div>
      </Modal>

      {/* Edit Slot Hook Modal */}
      <Modal
        open={Boolean(hookModalSlot)}
        onClose={() => !savingHook && setHookModalSlot(null)}
        title={hookModalSlot ? `Edit Slot Hook · ${hookModalSlot.productName}` : 'Edit Slot Hook'}
      >
        {hookModalSlot && (
          <form onSubmit={handleSaveSlotHook} className="space-y-3 text-xs">
            <div className="space-y-1">
              <label className="block font-medium text-neutral-700 dark:text-neutral-300">
                Scheduled Time ({timezone})
              </label>
              <Input
                type="time"
                value={hookModalSlot.scheduledTime}
                onChange={(e) => setHookModalSlot({ ...hookModalSlot, scheduledTime: e.target.value })}
              />
            </div>
            <div className="space-y-1">
              <label className="block font-medium text-neutral-700 dark:text-neutral-300">Hook Angle / Style</label>
              <Input
                value={hookModalSlot.hookStyle}
                onChange={(e) => setHookModalSlot({ ...hookModalSlot, hookStyle: e.target.value })}
                placeholder="e.g. Problem-Agitation"
              />
            </div>
            <Textarea
              label="Hook Subtitle / Overlay Text"
              rows={3}
              value={hookModalSlot.hookText}
              onChange={(e) => setHookModalSlot({ ...hookModalSlot, hookText: e.target.value })}
              placeholder="On-screen opening hook..."
            />
            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" size="sm" variant="secondary" onClick={() => setHookModalSlot(null)}>
                Cancel
              </Button>
              <Button type="submit" size="sm" variant="primary" disabled={savingHook}>
                {savingHook ? 'Saving...' : 'Save Slot'}
              </Button>
            </div>
          </form>
        )}
      </Modal>

      <ConfirmDialog
        open={confirmDeleteSlotId !== null}
        onClose={() => !deletingSlot && setConfirmDeleteSlotId(null)}
        onConfirm={confirmAndDeleteSlot}
        title="Remove plan slot?"
        description="This removes the scheduled slot from this daily plan without deleting your rendered videos or product catalog."
        confirmLabel="Remove Slot"
        variant="danger"
        loading={deletingSlot}
      />
    </PageContainer>
  );
};
