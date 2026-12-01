import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import {
  Activity,
  ArrowRight,
  BarChart3,
  DollarSign,
  Eye,
  Heart,
  PlayCircle,
  ShoppingBag,
  Sparkles,
} from 'lucide-react';
import {
  Badge,
  Button,
  Card,
  EmptyState,
  HeroSummaryBand,
  LoadingState,
  PageContainer,
  PageGuideBanner,
  SectionGroup,
  StatCard,
} from '../components/ui';
import { AreaPerformanceChart, ChartPoint } from '../components/ui/AreaPerformanceChart';
import { HatchedBarChart, RadialArcGauge } from '../components/ui/Charts';
import {
  AnalyticsDateRange,
  AnalyticsOverview,
  AnalyticsPageShell,
} from '../components/analytics/AnalyticsPageShell';
import { PostPerformancePayload } from '../components/analytics/PostPerformancePanel';
import { api } from '../api/client';
import { useAccount } from '../context/AccountContext';
import { useWorkspace } from '../context/WorkspaceContext';

export const AnalyticsPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { activeAccountId, activeAccount } = useAccount();
  const { currencySymbol, timezone } = useWorkspace();
  const activeProv = activeAccount?.publisher_provider === 'zernio' ? 'zernio' : 'buffer';

  // Preserve legacy deep links (?view=points | ?view=revenue)
  useEffect(() => {
    const legacy = searchParams.get('view');
    if (legacy === 'points') {
      navigate('/analytics/points', { replace: true });
    } else if (legacy === 'revenue') {
      navigate('/analytics/revenue', { replace: true });
    }
  }, [searchParams, navigate]);

  const [dateRange, setDateRange] = useState<AnalyticsDateRange>('7d');
  const [customStartDate, setCustomStartDate] = useState('');
  const [customEndDate, setCustomEndDate] = useState('');
  const [tsMetric, setTsMetric] = useState<'gmv' | 'est_commission' | 'actual_commission' | 'orders' | 'views'>('gmv');

  const [overview, setOverview] = useState<AnalyticsOverview | null>(null);
  const [timeseries, setTimeseries] = useState<any[]>([]);
  const [topPosts, setTopPosts] = useState<PostPerformancePayload | null>(null);
  const [breakdowns, setBreakdowns] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [sendingTelegram, setSendingTelegram] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const p = new URLSearchParams({ range: dateRange });
      if (customStartDate) p.set('start_date', customStartDate);
      if (customEndDate) p.set('end_date', customEndDate);
      const q = p.toString();

      const [ov, ts, ps, bd] = await Promise.all([
        api.get<AnalyticsOverview>(`/api/analytics/overview?${q}`),
        api.get<{ series: any[] }>(`/api/analytics/timeseries?${q}&days=365`),
        api.get<PostPerformancePayload>(`/api/analytics/posts?${q}&sort_by=views&sort_dir=desc`),
        api.get<any>(`/api/analytics/breakdowns?${q}`),
      ]);
      setOverview(ov);
      setTimeseries(ts?.series || []);
      setTopPosts(ps);
      setBreakdowns(bd);
    } catch (err: any) {
      setError(err?.message || 'Failed to load executive analytics overview.');
    } finally {
      setLoading(false);
    }
  }, [dateRange, customStartDate, customEndDate]);

  useEffect(() => {
    loadData();
  }, [loadData, activeAccountId]);

  const handleSync = async () => {
    setSyncing(true);
    setError(null);
    setInfoMsg(null);
    try {
      const res = await api.post<{ message?: string }>('/api/analytics/sync', {});
      setInfoMsg(res?.message || 'Analytics metrics synced cleanly.');
      await loadData();
    } catch (err: any) {
      setError(`Sync failed: ${err?.message || 'Unknown error'}`);
    } finally {
      setSyncing(false);
    }
  };

  const handleSendTelegram = async () => {
    setSendingTelegram(true);
    setError(null);
    setInfoMsg(null);
    try {
      const res = await api.post<{ message?: string }>('/api/analytics/telegram/send', {
        range: dateRange,
        mode: 'overview',
      });
      setInfoMsg(res?.message || 'Analytics digest sent to Telegram.');
    } catch (err: any) {
      setError(`Telegram digest failed: ${err?.message || 'Unknown error'}`);
    } finally {
      setSendingTelegram(false);
    }
  };

  const tsChartData: ChartPoint[] = useMemo(() => {
    if (!timeseries || timeseries.length === 0) return [];
    const pts = timeseries.map((pt) => {
      const dt = pt.date ? new Date(`${pt.date}T00:00:00`) : null;
      const label =
        dt && !Number.isNaN(dt.getTime())
          ? dt.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
          : pt.date;
      return {
        label,
        value: Number(Number(pt[tsMetric] || 0).toFixed(2)),
        secondary:
          tsMetric === 'views'
            ? `${pt.reactions || 0} reactions · ${pt.orders || 0} orders`
            : `${pt.orders || 0} orders · Shop Ads ${currencySymbol}${(pt.shop_ads_gmv || 0).toFixed(0)}`,
      };
    });
    return pts.length === 1 ? [{ label: 'Start', value: 0 }, pts[0]] : pts;
  }, [timeseries, tsMetric, currencySymbol]);

  const heroComparisonBars = useMemo(() => {
    if (!timeseries || timeseries.length === 0) return [];
    const recent = timeseries.slice(-7);
    const prev = timeseries.slice(-14, -7);
    return recent.map((pt, idx) => ({
      label: pt.date ? String(pt.date).slice(5) : `D${idx + 1}`,
      current: Math.round(Number(pt.gmv || 0)),
      previous: prev[idx] ? Math.round(Number(prev[idx].gmv || 0)) : 0,
      hint: `${pt.orders || 0} orders · ${Number(pt.views || 0).toLocaleString()} views`,
    }));
  }, [timeseries]);

  const cashTotal =
    (overview?.cashflow.settled ?? 0) +
    (overview?.cashflow.settling_soon ?? 0) +
    (overview?.cashflow.pending_raw ?? 0);
  const settledPct = cashTotal > 0 ? Math.min(100, Math.round(((overview?.cashflow.settled ?? 0) / cashTotal) * 100)) : 0;
  const prov = overview?.provider || activeProv;

  return (
    <PageContainer>
      <AnalyticsPageShell
        title="Analytics Executive Overview"
        subtitle={
          prov === 'zernio'
            ? `High-level Zernio video reach, daily orders, and sales health — open sub-pages for deep-dives (${timezone}).`
            : `High-level Buffer video reach, daily orders, and sales health — open sub-pages for deep-dives (${timezone}).`
        }
        icon={<BarChart3 className="w-5 h-5 text-violet-500" />}
        provider={prov}
        lastSyncedAt={overview?.freshness?.last_metrics_sync_at || overview?.freshness?.last_buffer_sync_at}
        syncing={syncing}
        onSync={handleSync}
        loading={loading}
        onRefresh={loadData}
        sendingTelegram={sendingTelegram}
        onSendTelegramDigest={handleSendTelegram}
        dateRange={dateRange}
        onDateRangeChange={setDateRange}
        customStartDate={customStartDate}
        customEndDate={customEndDate}
        onCustomStartDateChange={setCustomStartDate}
        onCustomEndDateChange={setCustomEndDate}
        error={error}
        onDismissError={() => setError(null)}
        onRetry={loadData}
        infoMsg={infoMsg}
        exportFilters={{
          range: dateRange,
          start_date: customStartDate || undefined,
          end_date: customEndDate || undefined,
        }}
      />

      {loading && !overview ? (
        <Card className="p-6">
          <LoadingState label="Loading analytics overview..." />
        </Card>
      ) : (
        <div className="space-y-6">
          <PageGuideBanner
            storageKey="analytics"
            title="Track views, cashflow & winning product points"
            summary="Use the tabs above to switch between live Today's Pulse, per-video leaderboards, Revenue & Hooks, and 14-day Product Points."
          />
          {/* Today's Pulse Quick Highlight Card -> /analytics/today */}
          {overview?.today_pulse && (
            <Link to="/analytics/today" className="block group">
              <Card className="p-4 border-emerald-500/25 bg-emerald-500/[0.04] hover:border-emerald-500/45 transition-colors">
                <div className="flex flex-wrap items-center justify-between gap-3 text-xs">
                  <div className="flex flex-wrap items-center gap-3">
                    <span className="inline-flex items-center gap-1.5 font-semibold text-emerald-700 dark:text-emerald-400">
                      <Activity className="w-4 h-4" /> Today&apos;s Pulse ({overview.today_pulse.date})
                    </span>
                    <Badge variant="success">+{overview.today_pulse.all_posts_views_gained_today.toLocaleString()} views today</Badge>
                    <span className="text-neutral-600 dark:text-neutral-300 tabular-nums">
                      {overview.today_pulse.posts_published_today} video(s) posted ·{' '}
                      {overview.today_pulse.orders_today} orders ({currencySymbol}
                      {overview.today_pulse.gmv_today.toLocaleString(undefined, { maximumFractionDigits: 0 })})
                    </span>
                  </div>
                  <span className="inline-flex items-center gap-1 font-medium text-emerald-700 dark:text-emerald-400 group-hover:translate-x-0.5 transition-transform">
                    Open Today&apos;s Video Pulse <ArrowRight className="w-3.5 h-3.5" />
                  </span>
                </div>
              </Card>
            </Link>
          )}

          {/* Warm Editorial Hero Band */}
          <HeroSummaryBand>
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-center">
              <div className="lg:col-span-6 space-y-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-[var(--text-primary)]">
                    Recent 7-Day GMV vs Prior 7 Days
                  </span>
                  <span className="text-[11px] text-neutral-500">Order-date aligned</span>
                </div>
                <HatchedBarChart
                  data={heroComparisonBars}
                  height={165}
                  currentLabel="Recent 7d"
                  previousLabel="Prior 7d"
                  valueFormatter={(v) => `${currencySymbol}${v.toLocaleString()}`}
                />
              </div>
              <div className="lg:col-span-3 flex flex-col items-center justify-center">
                <RadialArcGauge
                  value={settledPct}
                  max={100}
                  label={`${settledPct}%`}
                  subtitle="Commission Settled"
                />
              </div>
              <div className="lg:col-span-3 p-4 rounded-2xl bg-[#141416] text-white dark:bg-[#F4F3EC] dark:text-neutral-950 space-y-2">
                <div className="text-[11px] opacity-75">Window Conversion Yield</div>
                <div className="text-2xl font-bold tabular-nums">
                  {overview?.orders_per_1000_views != null ? `${overview.orders_per_1000_views.toFixed(2)} / 1K` : '—'}
                </div>
                <div className="text-[11px] opacity-80">
                  {overview?.total_orders ?? 0} orders · {currencySymbol}
                  {(overview?.commission_per_video ?? 0).toFixed(2)}/video
                </div>
              </div>
            </div>
          </HeroSummaryBand>

          {/* 4 Clear Top-Line KPI Cards */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
            <StatCard
              label="Total Video Views"
              value={(overview?.total_views ?? 0).toLocaleString()}
              tone="sky"
              icon={<Eye className="w-4 h-4" />}
              delta={`${overview?.total_videos ?? 0} videos`}
              deltaTone="neutral"
              subtitle={`${(overview?.total_reactions ?? 0).toLocaleString()} reactions · ${overview?.total_shares ?? 0} shares`}
            />
            <StatCard
              label="Avg Eng. Rate"
              value={`${(overview?.avg_eng_rate ?? 0).toFixed(2)}%`}
              tone="orange"
              icon={<Heart className="w-4 h-4" />}
              delta={
                overview?.avg_watch_time_sec && overview.avg_watch_time_sec > 0
                  ? `${overview.avg_watch_time_sec.toFixed(1)}s avg watch`
                  : 'watch time —'
              }
              deltaTone="neutral"
              subtitle={`Watch time ${(overview?.total_watch_time_min ?? 0).toFixed(1)} min`}
            />
            <StatCard
              label="Gross GMV & Orders"
              value={`${currencySymbol}${(overview?.total_gmv ?? 0).toLocaleString(undefined, { minimumFractionDigits: 2 })}`}
              tone="emerald"
              icon={<DollarSign className="w-4 h-4" />}
              delta={`${overview?.total_orders ?? 0} orders`}
              deltaTone="positive"
              subtitle={`Settled: ${currencySymbol}${(overview?.cashflow.settled ?? 0).toFixed(2)}`}
            />
            <StatCard
              label="Orders / 1K Views"
              value={overview?.orders_per_1000_views != null ? overview.orders_per_1000_views.toFixed(2) : '—'}
              tone="amber"
              icon={<ShoppingBag className="w-4 h-4" />}
              delta={
                overview?.commission_per_video != null
                  ? `${currencySymbol}${overview.commission_per_video.toFixed(2)} / vid`
                  : 'awaiting data'
              }
              deltaTone="neutral"
              subtitle={`${(overview?.cancel_rate_pct ?? 0).toFixed(1)}% cancel rate`}
            />
          </div>

          {/* Daily Trend Chart */}
          <SectionGroup
            title="Daily Trend Timeline"
            subtitle={`Order-date aligned GMV, commission, order volume, and ${prov === 'zernio' ? 'Zernio' : 'Buffer'} video views.`}
          >
            <Card className="p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <span className="text-xs text-neutral-500">Metric series ({tsChartData.length} day points)</span>
                <div className="flex items-center gap-1 p-1 rounded-xl bg-neutral-100 dark:bg-white/[0.06] text-[11px] overflow-x-auto no-scrollbar max-w-full">
                  {[
                    { id: 'gmv', label: 'GMV' },
                    { id: 'est_commission', label: 'Est. Comm' },
                    { id: 'actual_commission', label: 'Settled' },
                    { id: 'orders', label: 'Orders' },
                    { id: 'views', label: 'Views' },
                  ].map((m) => (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() => setTsMetric(m.id as any)}
                      className={`px-2.5 py-1 rounded-lg font-medium cursor-pointer transition-standard whitespace-nowrap ${
                        tsMetric === m.id
                          ? 'bg-white dark:bg-white/15 text-neutral-950 dark:text-white shadow-sm'
                          : 'text-neutral-500 hover:text-neutral-900 dark:hover:text-white'
                      }`}
                    >
                      {m.label}
                    </button>
                  ))}
                </div>
              </div>

              {tsChartData.length > 0 ? (
                <AreaPerformanceChart
                  data={tsChartData}
                  valuePrefix={tsMetric === 'orders' || tsMetric === 'views' ? '' : currencySymbol}
                  seriesLabel={
                    tsMetric === 'gmv'
                      ? 'GMV'
                      : tsMetric === 'orders'
                      ? 'Orders'
                      : tsMetric === 'views'
                      ? 'Views'
                      : 'Commission'
                  }
                  accentColor={tsMetric === 'views' ? 'sky' : 'emerald'}
                  height={220}
                />
              ) : (
                <EmptyState
                  icon={<BarChart3 className="w-5 h-5" />}
                  title="No time-series order data yet"
                  description="Upload your weekly XLSX export or nightly screenshots to plot historical curves."
                />
              )}
            </Card>
          </SectionGroup>

          {/* Compact Top 5 Summaries Linking Deep */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Card className="p-5 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold text-neutral-950 dark:text-white flex items-center gap-2">
                  <PlayCircle className="w-4 h-4 text-sky-500" /> Top Videos This Window
                </h3>
                <Link to="/analytics/videos">
                  <Button size="sm" variant="ghost" className="text-xs">
                    See All Videos <ArrowRight className="w-3.5 h-3.5 ml-1" />
                  </Button>
                </Link>
              </div>
              {!topPosts?.posts || topPosts.posts.length === 0 ? (
                <p className="text-xs text-neutral-500 py-4">No tracked posts in this window yet.</p>
              ) : (
                <div className="divide-y divide-black/[0.05] dark:divide-white/[0.06] text-xs">
                  {topPosts.posts.slice(0, 5).map((p) => (
                    <div key={p.id} className="py-2.5 flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <div className="font-medium text-neutral-900 dark:text-neutral-100 truncate">
                          #{p.rank} {p.product_name}
                        </div>
                        <div className="text-[10.5px] text-neutral-500 truncate">{p.posted_date} · {p.eng_rate.toFixed(2)}% eng</div>
                      </div>
                      <div className="text-right font-semibold tabular-nums shrink-0">
                        {p.views.toLocaleString()} views
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Card>

            <Card className="p-5 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold text-neutral-950 dark:text-white flex items-center gap-2">
                  <Sparkles className="w-4 h-4 text-emerald-500" /> Top Products by GMV
                </h3>
                <Link to="/analytics/revenue">
                  <Button size="sm" variant="ghost" className="text-xs">
                    Full Revenue Breakdown <ArrowRight className="w-3.5 h-3.5 ml-1" />
                  </Button>
                </Link>
              </div>
              {!breakdowns?.by_product || breakdowns.by_product.length === 0 ? (
                <p className="text-xs text-neutral-500 py-4">No product sales recorded in this window yet.</p>
              ) : (
                <div className="divide-y divide-black/[0.05] dark:divide-white/[0.06] text-xs">
                  {breakdowns.by_product.slice(0, 5).map((prod: any, idx: number) => (
                    <div key={idx} className="py-2.5 flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <div className="font-medium text-neutral-900 dark:text-neutral-100 truncate">{prod.name}</div>
                        <div className="text-[10.5px] text-neutral-500">{prod.orders} orders</div>
                      </div>
                      <div className="text-right font-semibold tabular-nums text-emerald-600 dark:text-emerald-400 shrink-0">
                        {currencySymbol}
                        {(prod.gmv || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          </div>
        </div>
      )}
    </PageContainer>
  );
};
