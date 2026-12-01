import React, { useState, useEffect, useMemo } from 'react';
import { Link } from 'react-router-dom';
import {
  CalendarDays,
  TrendingUp,
  HardDrive,
  RefreshCw,
  Video,
  UploadCloud,
  Clock,
  AlertCircle,
  ExternalLink,
  Sparkles,
  Send,
  Film,
  CheckCircle2,
  ArrowRight,
  Flame,
  Inbox,
  Award,
  Layers,
  X,
} from 'lucide-react';
import {
  Card,
  Button,
  Badge,
  PageHeader,
  PageContainer,
  SectionGroup,
  HeroSummaryBand,
  PipelineStepper,
  PageGuideBanner,
  StatCard,
  EmptyState,
  ErrorBanner,
  Tabs,
  cn,
} from '../components/ui';
import { AreaPerformanceChart, ChartPoint } from '../components/ui/AreaPerformanceChart';
import { HatchedBarChart, RadialArcGauge } from '../components/ui/Charts';
import { ExportMenu } from '../components/ui/ExportMenu';
import { api } from '../api/client';
import { useAccount } from '../context/AccountContext';
import { useWorkspace } from '../context/WorkspaceContext';

export const DashboardPage: React.FC = () => {
  const { activeAccount } = useAccount();
  const { currencySymbol, features, goalMonthlyCommission, timezone } = useWorkspace();
  const isZernio = activeAccount?.publisher_provider === 'zernio';
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [syncing, setSyncing] = useState(false);
  const [editing, setEditing] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [selectedBatchStyle, setSelectedBatchStyle] = useState('default');
  const [generatingPlan, setGeneratingPlan] = useState(false);
  const [actionAlert, setActionAlert] = useState<{
    type: 'success' | 'error' | 'info';
    message: string;
  } | null>(null);

  const [chartMetric, setChartMetric] = useState<'gmv' | 'commission' | 'orders'>('gmv');

  const [stats, setStats] = useState({
    productsCount: 0,
    clipsCount: 0,
    ordersCount: 0,
    todayGmv: 0,
    estCommission: 0,
    pendingReviews: 0,
    totalViews: 0,
  });
  const [todaySlots, setTodaySlots] = useState<any[]>([]);
  const [stylesList, setStylesList] = useState<Array<{ id: string; name: string }>>([]);
  const [topProducts, setTopProducts] = useState<any[]>([]);
  const [topPointEarners, setTopPointEarners] = useState<any[]>([]);
  const [timeseries, setTimeseries] = useState<any[]>([]);
  const [uploadStatus, setUploadStatus] = useState<any>(null);
  const [failedRuns, setFailedRuns] = useState<any[]>([]);

  useEffect(() => {
    fetchDashboardData();
  }, []);

  const fetchDashboardData = async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const results = await Promise.allSettled([
        api.get<any[]>('/api/catalog/products'),
        api.get<any>('/api/planner/today'),
        api.get<any>('/api/orders/summary'),
        api.get<any[]>('/api/catalog/aliases?status_filter=pending_review'),
        api.get<any>('/api/analytics/overview'),
        api.get<any>('/api/analytics/scorecards'),
        api.get<any[]>('/api/styles'),
        api.get<any>('/api/analytics/timeseries?days=30'),
        api.get<any>('/api/analytics/upload-status'),
        api.get<any>('/api/analytics/points'),
        api.get<any[]>('/api/runs?limit=12'),
      ]);

      const failures = results.filter((r): r is PromiseRejectedResult => r.status === 'rejected');
      if (failures.length === results.length) {
        throw new Error(failures[0].reason?.message || 'Failed to load dashboard API');
      }
      if (failures.length > 0) {
        setLoadError(
          `Partial load failure (${failures.length} endpoint(s)): ${failures[0].reason?.message || 'Check backend logs'}`
        );
      }

      const val = <T,>(idx: number, fallback: T): T =>
        results[idx].status === 'fulfilled' ? (results[idx] as PromiseFulfilledResult<T>).value : fallback;

      const products = val<any[]>(0, []);
      const planRes = val<any>(1, null);
      const summaryRes = val<any>(2, null);
      const aliases = val<any[]>(3, []);
      const overviewRes = val<any>(4, null);
      const scorecardsRes = val<any>(5, null);
      const stylesRes = val<any[]>(6, []);
      const tsRes = val<any>(7, null);
      const uStatusRes = val<any>(8, null);
      const pointsRes = val<any>(9, null);
      const runsRes = val<any[]>(10, []);

      const prodList = Array.isArray(products) ? products : [];
      const totalClips = prodList.reduce((acc: number, p: any) => acc + (p.clip_count || 0), 0);
      setTodaySlots(planRes?.slots || []);
      setStylesList(Array.isArray(stylesRes) ? stylesRes : []);
      setTimeseries(Array.isArray(tsRes?.series) ? tsRes.series : []);
      setUploadStatus(uStatusRes);
      setFailedRuns(
        Array.isArray(runsRes) ? runsRes.filter((r) => r?.status === 'failed').slice(0, 3) : []
      );

      setStats({
        productsCount: prodList.length,
        clipsCount: totalClips,
        ordersCount: summaryRes?.total_orders ?? overviewRes?.total_orders ?? 0,
        todayGmv: Math.round(summaryRes?.total_gmv ?? overviewRes?.total_gmv ?? 0),
        estCommission: Math.round(summaryRes?.total_est_commission ?? 0),
        pendingReviews: Array.isArray(aliases) ? aliases.length : 0,
        totalViews: overviewRes?.total_views ?? 0,
      });

      const cards = scorecardsRes?.scorecards || [];
      setTopProducts(cards.length > 0 ? cards.slice(0, 6) : []);
      const ptsProds = pointsRes?.products || [];
      setTopPointEarners(ptsProds.length > 0 ? ptsProds.slice(0, 5) : []);
    } catch (e: any) {
      setLoadError(e?.message || 'Error loading dashboard data');
    } finally {
      setLoading(false);
    }
  };

  const chartSeries: ChartPoint[] = useMemo(() => {
    if (timeseries.length > 0) {
      const points = timeseries.map((pt) => {
        const dt = pt.date ? new Date(`${pt.date}T00:00:00`) : null;
        const label =
          dt && !Number.isNaN(dt.getTime())
            ? dt.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
            : pt.date;
        const value =
          chartMetric === 'gmv'
            ? Math.round(pt.gmv || 0)
            : chartMetric === 'commission'
              ? Math.round(pt.est_commission || pt.actual_commission || 0)
              : Number(pt.orders || 0);
        return {
          label,
          value,
          secondary: `${pt.orders || 0} order${pt.orders === 1 ? '' : 's'} · ${pt.date}`,
        };
      });
      if (points.length === 1) return [{ label: 'Start', value: 0 }, points[0]];
      return points;
    }

    return [];
  }, [timeseries, chartMetric]);

  const weeklyComparisonData = useMemo(() => {
    if (!timeseries || timeseries.length === 0) return [];
    const sorted = [...timeseries].sort((a, b) => String(a.date).localeCompare(String(b.date)));
    const recent7 = sorted.slice(-7);
    const prev7 = sorted.slice(-14, -7);
    return recent7.map((pt, idx) => {
      const dt = pt.date ? new Date(`${pt.date}T00:00:00`) : null;
      const label =
        dt && !Number.isNaN(dt.getTime())
          ? dt.toLocaleDateString(undefined, { weekday: 'short' })
          : String(pt.date || `D${idx + 1}`);
      return {
        label,
        current: Math.round(Number(pt.gmv || 0)),
        previous: prev7[idx] ? Math.round(Number(prev7[idx].gmv || 0)) : 0,
        hint: `${pt.orders || 0} orders`,
      };
    });
  }, [timeseries]);

  const handleGeneratePlan = async () => {
    setGeneratingPlan(true);
    setActionAlert({ type: 'info', message: 'Generating strategic 6-slot plan for today...' });
    try {
      await api.post('/api/planner/generate', { force_regenerate: true });
      setActionAlert({ type: 'success', message: 'Generated daily plan with 6 strategic slots.' });
      await fetchDashboardData();
    } catch (e: any) {
      setActionAlert({ type: 'error', message: 'Plan generation failed: ' + e.message });
    } finally {
      setGeneratingPlan(false);
    }
  };

  const handleTriggerAutoEdit = async (slotId?: number, slotStyle?: string) => {
    setEditing(true);
    setActionAlert({
      type: 'info',
      message: slotId
        ? `Queuing FFmpeg render for slot #${slotId}...`
        : 'Scanning slots and queuing FFmpeg auto-edits...',
    });
    try {
      const payload: any = {};
      if (slotId) {
        payload.slot_id = slotId;
        if (slotStyle) payload.style_id = slotStyle;
      } else if (selectedBatchStyle !== 'default') {
        payload.style_id = selectedBatchStyle;
      }
      const res = await api.post('/api/renders/auto-edit', payload);
      setActionAlert({
        type: 'success',
        message: res.message || 'Render jobs queued successfully. FFmpeg worker is active.',
      });
      await fetchDashboardData();
    } catch (e: any) {
      setActionAlert({ type: 'error', message: 'Auto-edit failed: ' + e.message });
    } finally {
      setEditing(false);
    }
  };

  const handleUpdateSlotStyle = async (slotId: number, styleId: string) => {
    try {
      await api.put(`/api/planner/slots/${slotId}`, { style_id: styleId });
      setTodaySlots((prev) =>
        prev.map((s) => (s.id === slotId ? { ...s, style_id: styleId } : s))
      );
      setActionAlert({
        type: 'success',
        message: `Slot #${slotId} style updated to ${styleId.replace(/_/g, ' ')}.`,
      });
    } catch (e: any) {
      setActionAlert({ type: 'error', message: `Failed to update style: ${e.message}` });
    }
  };

  const handlePublishAll = async (slotId?: number) => {
    const provLabel = isZernio ? 'Zernio' : 'Buffer';
    setPublishing(true);
    setActionAlert({
      type: 'info',
      message: slotId
        ? `Publishing slot #${slotId} via ${provLabel}...`
        : `Publishing all ready rendered videos via ${provLabel}...`,
    });
    try {
      if (slotId) {
        await api.post('/api/posts/publish-slot', { slot_id: slotId, mode: 'queue' });
        setActionAlert({ type: 'success', message: `Slot #${slotId} published via ${provLabel}.` });
      } else {
        const res = await api.post('/api/posts/publish-all', { mode: 'queue' });
        setActionAlert({
          type: 'success',
          message: res.message || `Posts queued via ${provLabel} successfully.`,
        });
      }
      await fetchDashboardData();
    } catch (e: any) {
      setActionAlert({ type: 'error', message: `${provLabel} publishing failed: ` + e.message });
    } finally {
      setPublishing(false);
    }
  };

  const handleTriggerDriveSync = async () => {
    setSyncing(true);
    setActionAlert({ type: 'info', message: 'Syncing footage from Google Drive...' });
    try {
      const res = await api.post('/api/storage/sync');
      if (res.drive_error) {
        setActionAlert({ type: 'error', message: 'Google Drive: ' + res.drive_error });
      } else {
        setActionAlert({
          type: 'success',
          message: `Drive sync complete. ${res.new_clips_synced || 0} new clips indexed.`,
        });
      }
      await fetchDashboardData();
    } catch (e: any) {
      setActionAlert({ type: 'error', message: 'Drive sync error: ' + e.message });
    } finally {
      setSyncing(false);
    }
  };

  const postedCount = todaySlots.filter(
    (s) => s.status === 'posted' || s.status === 'published'
  ).length;
  const renderedCount = todaySlots.filter((s) => s.status === 'rendered').length;
  const pendingRenderCount = todaySlots.filter(
    (s) => s.status === 'pending' || s.status === 'approved'
  ).length;

  return (
    <PageContainer>
      <PageHeader
        title="Creator Overview"
        subtitle="End-to-end daily automation command center: plan, auto-edit, publish, and revenue telemetry."
        icon={<Flame className="w-4 h-4 text-orange-500" />}
        badge={
          activeAccount && (
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium bg-neutral-100 dark:bg-white/10 text-neutral-800 dark:text-neutral-200 border border-black/[0.06] dark:border-white/[0.08]">
              <span
                className="w-2 h-2 rounded-full"
                style={{ backgroundColor: activeAccount.color || '#0ea5e9' }}
              />
              {activeAccount.name}
            </span>
          )
        }
        actions={
          <>
            <ExportMenu dataset="analytics" label="Export" />

            <Button
              variant="secondary"
              size="sm"
              disabled={syncing}
              onClick={handleTriggerDriveSync}
              title="Sync raw video clips from Google Drive"
            >
              <RefreshCw className={cn('w-3.5 h-3.5', syncing && 'animate-spin')} />
              Sync Drive
            </Button>

            <Button
              variant="secondary"
              size="sm"
              disabled={generatingPlan}
              onClick={handleGeneratePlan}
            >
              <Sparkles className={cn('w-3.5 h-3.5', generatingPlan && 'animate-spin')} />
              Generate Plan
            </Button>

            {renderedCount > 0 ? (
              <Button
                variant="primary"
                size="sm"
                disabled={publishing}
                onClick={() => handlePublishAll()}
                className="bg-emerald-600 hover:bg-emerald-700 dark:bg-emerald-500 dark:hover:bg-emerald-400 dark:text-neutral-950 text-white"
              >
                <Send className={cn('w-3.5 h-3.5', publishing && 'animate-spin')} />
                {isZernio ? `Post via Zernio (${renderedCount})` : `Publish Ready (${renderedCount})`}
              </Button>
            ) : (
              <Link to="/planner">
                <Button variant="primary" size="sm">
                  <CalendarDays className="w-3.5 h-3.5" />
                  Open Planner
                </Button>
              </Link>
            )}
          </>
        }
      />

      {/* Plain-English Workflow Guide */}
      <PageGuideBanner
        storageKey="dashboard"
        title="How your daily Affiliate Autopilot works"
        summary="Follow these 4 steps from left to right. Nightly cron jobs automate them for you, or you can trigger any step manually below."
        steps={[
          'Pick 6 daily product slots in Plan',
          'Auto-Edit clips into TikTok videos',
          `Auto-Publish via ${isZernio ? 'Zernio' : 'Buffer'}`,
          'Upload daily order screenshots to track commission',
        ]}
      />

      {/* Load Error, Cron Attention & Upload Reminders */}
      <ErrorBanner
        error={loadError}
        onRetry={fetchDashboardData}
        onDismiss={() => setLoadError(null)}
      />

      {failedRuns.length > 0 && (
        <div className="rounded-2xl px-4 py-3 text-xs flex flex-wrap items-center justify-between gap-2 hairline-border bg-rose-50/90 dark:bg-rose-500/10 text-rose-800 dark:text-rose-300 border-rose-200 dark:border-rose-500/25">
          <div className="flex items-center gap-2 min-w-0">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span className="truncate sm:whitespace-normal">
              <strong>Attention needed:</strong> {failedRuns.length} recent automation run(s) failed ({failedRuns[0].job_name}
              {failedRuns[0].error_message ? `: ${String(failedRuns[0].error_message).slice(0, 90)}` : ''}).
            </span>
          </div>
          <Link
            to="/runs"
            className="font-semibold underline underline-offset-2 hover:opacity-80 shrink-0"
          >
            Inspect Run Logs →
          </Link>
        </div>
      )}

      {(uploadStatus?.daily_screenshot_due || uploadStatus?.weekly_xlsx_due) && (
        <div className="rounded-2xl px-4 py-3 text-xs flex flex-wrap items-center justify-between gap-2 hairline-border bg-amber-50/90 dark:bg-amber-500/10 text-amber-800 dark:text-amber-300 border-amber-200 dark:border-amber-500/25">
          <div className="flex items-center gap-2">
            <Clock className="w-4 h-4 shrink-0" />
            <span>
              {uploadStatus?.weekly_xlsx_due && 'Monday 00:00 Weekly XLSX sales export is due. '}
              {uploadStatus?.daily_screenshot_due && 'Daily 11:55 PM affiliate order screenshots haven’t been uploaded today.'}
            </span>
          </div>
          <Link
            to="/upload"
            className="font-semibold underline underline-offset-2 hover:opacity-80 shrink-0"
          >
            Upload Now →
          </Link>
        </div>
      )}

      {loading && stats.productsCount === 0 && (
        <div className="text-xs text-neutral-400 flex items-center gap-2 px-1">
          <RefreshCw className="w-3.5 h-3.5 animate-spin text-sky-500" /> Loading workspace metrics...
        </div>
      )}

      {/* Action Notification Banner */}
      {actionAlert && (
        <div
          className={cn(
            'rounded-2xl px-4 py-3 text-xs flex items-center justify-between hairline-border shadow-sm',
            actionAlert.type === 'success'
              ? 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-500/10 dark:border-emerald-500/25 dark:text-emerald-300'
              : actionAlert.type === 'error'
                ? 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-500/10 dark:border-rose-500/25 dark:text-rose-300'
                : 'bg-sky-50 text-sky-700 border-sky-200 dark:bg-sky-500/10 dark:border-sky-500/25 dark:text-sky-300'
          )}
        >
          <div className="flex items-center gap-2.5 min-w-0">
            {actionAlert.type === 'success' ? (
              <CheckCircle2 className="w-4 h-4 shrink-0" />
            ) : actionAlert.type === 'error' ? (
              <AlertCircle className="w-4 h-4 shrink-0" />
            ) : (
              <RefreshCw className="w-4 h-4 shrink-0 animate-spin" />
            )}
            <span className="truncate sm:whitespace-normal">{actionAlert.message}</span>
          </div>
          <button
            onClick={() => setActionAlert(null)}
            className="p-1 rounded-lg opacity-70 hover:opacity-100 shrink-0 ml-2"
            aria-label="Dismiss notification"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Warm Editorial Hero Band: 7d Hatched Comparison + Goal/Plan Gauge + Obsidian Focus Card */}
      <HeroSummaryBand>
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-center">
          <div className="lg:col-span-6 space-y-2">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-[var(--text-primary)]">
                7-Day GMV Pulse ({timezone})
              </span>
              <span className="text-[11px] text-neutral-500">Current vs prior 7 days</span>
            </div>
            <HatchedBarChart
              data={weeklyComparisonData}
              height={165}
              currentLabel="This 7d"
              previousLabel="Prior 7d"
              valueFormatter={(v) => `${currencySymbol}${v.toLocaleString()}`}
              emptyLabel="Upload orders to compare weekly GMV pulses."
            />
          </div>

          <div className="lg:col-span-3 flex flex-col items-center justify-center">
            {features.feature_goal_tracker && goalMonthlyCommission > 0 ? (
              <RadialArcGauge
                value={stats.estCommission}
                max={goalMonthlyCommission}
                label={`${Math.min(100, Math.round((stats.estCommission / goalMonthlyCommission) * 100))}%`}
                subtitle={`Goal: ${currencySymbol}${goalMonthlyCommission.toLocaleString()}`}
              />
            ) : (
              <RadialArcGauge
                value={todaySlots.length > 0 ? postedCount + renderedCount : stats.productsCount}
                max={Math.max(1, todaySlots.length > 0 ? todaySlots.length : stats.productsCount)}
                label={`${
                  todaySlots.length > 0
                    ? Math.round(((postedCount + renderedCount) / todaySlots.length) * 100)
                    : 0
                }%`}
                subtitle="Daily Pipeline Ready"
              />
            )}
          </div>

          <div className="lg:col-span-3 flex flex-col gap-2.5">
            <div className="p-4 rounded-2xl bg-[#141416] text-white dark:bg-[#F4F3EC] dark:text-neutral-950 space-y-2 shadow-apple">
              <div className="flex items-center justify-between text-[11px] opacity-80">
                <span>Active Publisher</span>
                <span className="font-semibold uppercase tracking-wider">
                  {isZernio ? 'Zernio Direct' : 'Buffer Queue'}
                </span>
              </div>
              <div className="text-2xl font-bold tabular-nums">
                {renderedCount > 0
                  ? `${renderedCount} Ready`
                  : postedCount > 0
                    ? `${postedCount} Live`
                    : `${pendingRenderCount} Queued`}
              </div>
              <div className="flex items-center justify-between text-[11px] opacity-85 pt-1 border-t border-white/15 dark:border-black/15">
                <Link to="/videos" className="hover:underline inline-flex items-center gap-1">
                  Video Queue <ArrowRight className="w-3 h-3" />
                </Link>
                <Link to="/orders" className="hover:underline inline-flex items-center gap-1">
                  {currencySymbol}{stats.todayGmv.toLocaleString()} GMV <ArrowRight className="w-3 h-3" />
                </Link>
              </div>
            </div>
          </div>
        </div>
      </HeroSummaryBand>

      {/* Section 1: Daily Content Pipeline */}
      <SectionGroup
        title="Daily Content Pipeline"
        subtitle={
          isZernio
            ? "Track today's 4 stages from in-app slot planning to Zernio publishing and points feedback."
            : "Track today's 4 stages from slot planning to Buffer distribution and synced points."
        }
      >
        <PipelineStepper
          steps={[
            {
              id: 'plan',
              step: 1,
              label: '1. Daily Plan',
              metric: todaySlots.length > 0 ? `${todaySlots.length} slots set` : 'Needs plan',
              status: todaySlots.length > 0 ? 'done' : 'warn',
              href: '/planner',
            },
            {
              id: 'renders',
              step: 2,
              label: '2. Video Renders',
              metric: `${renderedCount + postedCount} / ${todaySlots.length || 6} ready`,
              status:
                renderedCount + postedCount >= Math.max(1, todaySlots.length) && todaySlots.length > 0
                  ? 'done'
                  : renderedCount > 0 || pendingRenderCount > 0
                    ? 'active'
                    : 'pending',
              href: '/videos',
            },
            {
              id: 'publish',
              step: 3,
              label: isZernio ? '3. Zernio Dispatch' : '3. Buffer Queue',
              metric: `${postedCount} published`,
              status: postedCount > 0 && postedCount >= todaySlots.length ? 'done' : postedCount > 0 ? 'active' : 'pending',
              href: '/videos',
            },
            {
              id: 'analytics',
              step: 4,
              label: '4. Views & Points',
              metric: `${stats.totalViews.toLocaleString()} views`,
              status: stats.totalViews > 0 ? 'done' : 'pending',
              href: '/analytics?view=points',
            },
          ]}
        />
      </SectionGroup>

      {/* Section 2: Key Workspace Metrics */}
      <SectionGroup title="Workspace Telemetry">
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
          <Link to="/planner" className="block min-w-0">
            <StatCard
              label="Daily Posts Quota"
              value={`${postedCount} / ${todaySlots.length}`}
              icon={<CalendarDays className="w-4 h-4" />}
              tone="orange"
              delta={`${renderedCount} ready`}
              deltaTone={renderedCount > 0 ? 'positive' : 'neutral'}
              subtitle={`${todaySlots.length} planned TikTok slots`}
            />
          </Link>
          <Link to="/analytics?view=revenue" className="block min-w-0">
            <StatCard
              label="Affiliate Revenue (GMV)"
              value={`${currencySymbol}${stats.todayGmv.toLocaleString()}`}
              icon={<TrendingUp className="w-4 h-4" />}
              tone="sky"
              delta={`${currencySymbol}${stats.estCommission.toLocaleString()} comm`}
              deltaTone={stats.estCommission > 0 ? 'positive' : 'neutral'}
              subtitle={`${stats.ordersCount} tracked orders`}
            />
          </Link>
          <Link to="/products" className="block min-w-0">
            <StatCard
              label="Active Media Catalog"
              value={`${stats.productsCount} products`}
              icon={<HardDrive className="w-4 h-4" />}
              tone="emerald"
              delta={`${stats.clipsCount} clips`}
              deltaTone="neutral"
              subtitle="FFmpeg beat-sync ready"
            />
          </Link>
          <Link to="/products" className="block min-w-0">
            <StatCard
              label="Alias Review Queue"
              value={stats.pendingReviews}
              icon={<Inbox className="w-4 h-4" />}
              tone="violet"
              delta={stats.pendingReviews > 0 ? 'Needs review' : 'Synced'}
              deltaTone={stats.pendingReviews > 0 ? 'warning' : 'positive'}
              subtitle={stats.pendingReviews > 0 ? 'Tap to link in Products' : 'All aliases matched'}
            />
          </Link>
        </div>
      </SectionGroup>

      {/* Section 3: Today's Execution Queue */}
      <SectionGroup
        title="Today's Execution Queue"
        subtitle={
          isZernio
            ? 'Auto-edit pending slots with FFmpeg or dispatch rendered videos live via Zernio.'
            : 'Auto-edit pending slots with FFmpeg or push rendered videos straight to Buffer.'
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-1.5 bg-white dark:bg-[#16161B] p-1 rounded-xl hairline-border shadow-sm">
              <select
                value={selectedBatchStyle}
                onChange={(e) => setSelectedBatchStyle(e.target.value)}
                className="h-7 text-xs bg-transparent border-0 px-2 text-neutral-700 dark:text-neutral-200 cursor-pointer focus:outline-none truncate max-w-[140px]"
                title="Select editing style for Auto-Edit"
              >
                <option value="default" className="bg-white dark:bg-[#16161B]">
                  Default Style
                </option>
                <option value="random" className="bg-white dark:bg-[#16161B]">
                  Random / Diverse
                </option>
                {(stylesList.length > 0
                  ? stylesList
                  : [
                      { id: 'classic_hook', name: 'Classic Hook' },
                      { id: 'clean_showcase', name: 'Clean Showcase' },
                      { id: 'promo_pop', name: 'Promo Pop' },
                      { id: 'punchy_zoom', name: 'Punchy Zoom' },
                      { id: 'smooth_flow', name: 'Smooth Flow' },
                    ]
                ).map((s) => (
                  <option key={s.id} value={s.id} className="bg-white dark:bg-[#16161B]">
                    {s.name}
                  </option>
                ))}
              </select>
              <Button
                variant="primary"
                size="sm"
                disabled={editing || todaySlots.length === 0}
                onClick={() => handleTriggerAutoEdit()}
                className="h-7 px-2.5 text-xs"
              >
                <Film className={cn('w-3 h-3', editing && 'animate-spin')} />
                Auto-Edit All
              </Button>
            </div>
            <Link to="/planner">
              <Button variant="ghost" size="sm" className="text-xs">
                <span>Full Planner</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </Button>
            </Link>
          </div>
        }
      >
        <Card className="p-0 overflow-hidden">
          {todaySlots.length === 0 ? (
            <EmptyState
              icon={<Clock className="w-5 h-5" />}
              title="No content slots planned for today"
              description="Generate a 6-slot content schedule weighted by your top point-earning products and Discovery rotation."
              action={
                <Button
                  variant="primary"
                  size="sm"
                  onClick={handleGeneratePlan}
                  disabled={generatingPlan}
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  Generate Today&apos;s Plan
                </Button>
              }
            />
          ) : (
            <div className="divide-y divide-black/[0.05] dark:divide-white/[0.06]">
              {todaySlots.map((slot: any) => {
                const isRendered = slot.status === 'rendered';
                const isRendering = slot.status === 'rendering';
                const isPosted = slot.status === 'posted' || slot.status === 'published';
                const isPending = slot.status === 'pending' || slot.status === 'approved';
                const stype = slot.slot_type;

                return (
                  <div
                    key={slot.id ?? slot.slot_index}
                    className="px-4 sm:px-5 py-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:bg-neutral-50/70 dark:hover:bg-white/[0.02] transition-colors"
                  >
                    <div className="flex items-start sm:items-center gap-3 min-w-0">
                      <span className="font-mono text-xs font-semibold px-2.5 py-1 rounded-lg bg-neutral-100 dark:bg-white/[0.07] text-neutral-800 dark:text-neutral-200 tabular-nums shrink-0">
                        {slot.scheduled_time || `Slot #${slot.slot_index + 1}`}
                      </span>
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <h3 className="text-xs sm:text-[13px] font-semibold text-neutral-900 dark:text-white truncate">
                            {slot.product_name || `Product #${slot.product_id || '—'}`}
                          </h3>
                          {stype && (
                            <Badge
                              variant={
                                stype === 'winner' ? 'success' : stype === 'discovery' ? 'info' : 'secondary'
                              }
                            >
                              {stype}
                            </Badge>
                          )}
                          {slot.points_snapshot !== undefined && slot.points_snapshot !== null && (
                            <span className="text-[10.5px] font-mono text-neutral-500 tabular-nums">
                              {slot.points_snapshot > 0 ? `+${slot.points_snapshot.toFixed(1)}` : slot.points_snapshot.toFixed(1)} pts
                            </span>
                          )}
                        </div>
                        <div className="flex flex-wrap items-center gap-2 text-[11px] text-neutral-500">
                          <span>
                            Hook:{' '}
                            <strong className="font-medium text-neutral-700 dark:text-neutral-300">
                              {slot.hook_style}
                            </strong>
                          </span>
                          <span className="text-neutral-300 dark:text-neutral-700">•</span>
                          <select
                            value={slot.style_id?.replace(/^style_\d+_/, '') || 'classic_hook'}
                            onChange={(e) => handleUpdateSlotStyle(slot.id, e.target.value)}
                            disabled={isRendering || isRendered || isPosted}
                            className="text-[11px] font-medium rounded-lg bg-neutral-50 dark:bg-white/[0.06] hairline-border px-2 py-0.5 text-neutral-800 dark:text-neutral-200 cursor-pointer focus:outline-none"
                            title="Change editing style"
                          >
                            <option value="classic_hook">Classic Hook</option>
                            <option value="clean_showcase">Clean Showcase</option>
                            <option value="promo_pop">Promo Pop</option>
                            <option value="punchy_zoom">Punchy Zoom</option>
                            <option value="smooth_flow">Smooth Flow</option>
                          </select>
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center justify-between sm:justify-end gap-2 shrink-0">
                      <Badge
                        variant={
                          isPosted
                            ? 'success'
                            : isRendered
                              ? 'info'
                              : isRendering
                                ? 'warning'
                                : 'neutral'
                        }
                      >
                        {slot.status ? slot.status.toUpperCase() : 'PENDING'}
                      </Badge>

                      {isPending && (
                        <Button
                          variant="secondary"
                          size="sm"
                          disabled={editing}
                          onClick={() => handleTriggerAutoEdit(slot.id, slot.style_id)}
                        >
                          <Film className="w-3.5 h-3.5" />
                          Auto-Edit
                        </Button>
                      )}

                      {isRendering && (
                        <span className="inline-flex items-center gap-1.5 text-xs text-amber-600 dark:text-amber-400 font-medium">
                          <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                          Rendering...
                        </span>
                      )}

                      {isRendered && (
                        <Button
                          variant="primary"
                          size="sm"
                          disabled={publishing}
                          onClick={() => handlePublishAll(slot.id)}
                          className="bg-emerald-600 hover:bg-emerald-700 text-white"
                        >
                          <Send className="w-3.5 h-3.5" />
                          Publish
                        </Button>
                      )}

                      {isPosted && (
                        <Link to="/videos">
                          <Button variant="ghost" size="sm">
                            <span>View</span>
                            <ArrowRight className="w-3.5 h-3.5" />
                          </Button>
                        </Link>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </Card>
      </SectionGroup>

      {/* Section 4: Revenue Trend & Top Point Earners */}
      <SectionGroup
        title="Revenue & Top Point Earners"
        subtitle="30-day affiliate revenue performance alongside the highest-scoring products driving upcoming plans."
        actions={
          <Link
            to="/analytics"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-neutral-500 hover:text-neutral-900 dark:hover:text-white transition-colors"
          >
            <span>Full Analytics</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </Link>
        }
      >
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <Card className="lg:col-span-8 space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-semibold text-neutral-950 dark:text-white">
                  Revenue &amp; Output Trend
                </h3>
                <p className="text-[11px] text-neutral-400">
                  Daily GMV, estimated commission, and order volume
                </p>
              </div>

              <Tabs
                value={chartMetric}
                onChange={(v) => setChartMetric(v as any)}
                items={[
                  { id: 'gmv', label: 'GMV' },
                  { id: 'commission', label: 'Commission' },
                  { id: 'orders', label: 'Orders' },
                ]}
              />
            </div>

            {chartSeries.length > 0 ? (
              <AreaPerformanceChart
                data={chartSeries}
                valuePrefix={chartMetric === 'orders' ? '' : currencySymbol}
                seriesLabel={
                  chartMetric === 'gmv'
                    ? 'Total GMV'
                    : chartMetric === 'commission'
                      ? 'Est. Commission'
                      : 'Orders'
                }
                accentColor={chartMetric === 'commission' ? 'emerald' : 'sky'}
              />
            ) : (
              <EmptyState
                icon={<TrendingUp className="w-5 h-5 text-neutral-400" />}
                title="No order revenue data yet"
                description="Upload TikTok Shop order screenshots or CSV reports to plot real-time GMV and commission trends."
                action={
                  <Link to="/upload">
                    <Button variant="secondary" size="sm">
                      Upload Orders
                    </Button>
                  </Link>
                }
              />
            )}
          </Card>

          <div className="lg:col-span-4 flex flex-col gap-3.5">
            <Card className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-2 text-xs font-semibold text-neutral-900 dark:text-white">
                  <Award className="w-4 h-4 text-emerald-500" />
                  {topPointEarners.length > 0 ? 'Top Point Earners (14d)' : 'Top Strategy Products'}
                </span>
                <Link
                  to="/analytics?view=points"
                  className="text-[11px] font-medium text-sky-600 dark:text-sky-400 hover:underline"
                >
                  Leaderboard →
                </Link>
              </div>

              {topPointEarners.length > 0 ? (
                <div className="divide-y divide-black/[0.05] dark:divide-white/[0.06]">
                  {topPointEarners.map((item: any, idx: number) => (
                    <div key={item.product_id} className="py-2 flex items-center justify-between gap-2 text-xs">
                      <div className="min-w-0">
                        <div className="font-medium text-neutral-900 dark:text-white truncate">
                          #{idx + 1} {item.product_name}
                        </div>
                        <div className="text-[10.5px] text-neutral-500">
                          {item.tier} · {item.total_views.toLocaleString()} views · {item.total_orders} orders
                        </div>
                      </div>
                      <span
                        className={cn(
                          'font-mono text-xs font-semibold shrink-0 tabular-nums',
                          item.points > 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-neutral-500'
                        )}
                      >
                        {item.points > 0 ? `+${item.points.toFixed(1)}` : item.points.toFixed(1)}
                      </span>
                    </div>
                  ))}
                </div>
              ) : topProducts.length > 0 ? (
                <div className="divide-y divide-black/[0.05] dark:divide-white/[0.06]">
                  {topProducts.slice(0, 5).map((item: any, idx: number) => (
                    <div key={idx} className="py-2 flex items-center justify-between gap-2 text-xs">
                      <span className="font-medium text-neutral-900 dark:text-white truncate">
                        {item.product_name}
                      </span>
                      <Badge variant="secondary">{item.tier}</Badge>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-neutral-500 py-2">
                  Points populate automatically as {isZernio ? 'Zernio' : 'Buffer'} metrics mature after 48h.
                </p>
              )}
            </Card>

            <Card className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-2 text-xs font-semibold text-neutral-900 dark:text-white">
                  <Layers className="w-4 h-4 text-sky-500" />
                  Quick Studio &amp; Vault
                </span>
                <Badge variant="secondary">{stylesList.length} Styles</Badge>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <Link to="/styles">
                  <Button variant="primary" size="sm" className="w-full justify-center">
                    Style Studio
                  </Button>
                </Link>
                <Link to="/upload">
                  <Button variant="secondary" size="sm" className="w-full justify-center">
                    <UploadCloud className="w-3.5 h-3.5" />
                    Upload
                  </Button>
                </Link>
                <Link to="/videos">
                  <Button variant="secondary" size="sm" className="w-full justify-center">
                    <Video className="w-3.5 h-3.5" />
                    Videos
                  </Button>
                </Link>
                <Link to="/settings">
                  <Button variant="secondary" size="sm" className="w-full justify-center">
                    <ExternalLink className="w-3.5 h-3.5" />
                    API Vault
                  </Button>
                </Link>
              </div>
            </Card>
          </div>
        </div>
      </SectionGroup>
    </PageContainer>
  );
};
