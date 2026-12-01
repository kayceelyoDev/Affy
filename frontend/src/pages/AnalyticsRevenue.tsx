import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { DollarSign, Layers, ShieldAlert } from 'lucide-react';
import {
  Badge,
  Card,
  EmptyState,
  LoadingState,
  PageContainer,
  SectionGroup,
  Table,
  Tabs,
} from '../components/ui';
import { StackedDistributionBar } from '../components/ui/Charts';
import {
  AnalyticsDateRange,
  AnalyticsOverview,
  AnalyticsPageShell,
} from '../components/analytics/AnalyticsPageShell';
import { api } from '../api/client';
import { useAccount } from '../context/AccountContext';
import { useWorkspace } from '../context/WorkspaceContext';

interface StylePerformance {
  hook_style: string;
  videos_count: number;
  total_views: number;
  avg_views_per_video: number;
}

export const AnalyticsRevenuePage: React.FC = () => {
  const { activeAccountId, activeAccount } = useAccount();
  const { currencySymbol, timezone } = useWorkspace();
  const activeProv = activeAccount?.publisher_provider === 'zernio' ? 'zernio' : 'buffer';

  const [dateRange, setDateRange] = useState<AnalyticsDateRange>('7d');
  const [customStartDate, setCustomStartDate] = useState('');
  const [customEndDate, setCustomEndDate] = useState('');
  const [breakdownTab, setBreakdownTab] = useState<'type' | 'product' | 'shop' | 'video'>('product');

  const [overview, setOverview] = useState<AnalyticsOverview | null>(null);
  const [breakdowns, setBreakdowns] = useState<any>(null);
  const [reconciliation, setReconciliation] = useState<any>(null);
  const [styles, setStyles] = useState<StylePerformance[]>([]);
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

      const [ov, bd, rc, st] = await Promise.all([
        api.get<AnalyticsOverview>(`/api/analytics/overview?${q}`),
        api.get<any>(`/api/analytics/breakdowns?${q}`),
        api.get<any>('/api/analytics/reconciliation'),
        api.get<{ styles: StylePerformance[] }>('/api/analytics/styles'),
      ]);
      setOverview(ov);
      setBreakdowns(bd);
      setReconciliation(rc);
      setStyles(st?.styles || []);
    } catch (err: any) {
      setError(err?.message || 'Failed to load revenue & attribution data.');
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
      setInfoMsg(res?.message || 'Metrics synced cleanly.');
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
      setInfoMsg(res?.message || 'Revenue & analytics digest sent to Telegram.');
    } catch (err: any) {
      setError(`Telegram digest failed: ${err?.message || 'Unknown error'}`);
    } finally {
      setSendingTelegram(false);
    }
  };

  const cashTotal =
    (overview?.cashflow.settled ?? 0) +
    (overview?.cashflow.settling_soon ?? 0) +
    (overview?.cashflow.pending_raw ?? 0);
  const settledPct = cashTotal > 0 ? Math.min(100, Math.round(((overview?.cashflow.settled ?? 0) / cashTotal) * 100)) : 0;

  const cashflowSegments = useMemo(
    () => [
      { id: 'settled', label: 'Settled', value: overview?.cashflow.settled ?? 0, color: '#10B981' },
      { id: 'settling', label: 'Settling Soon', value: overview?.cashflow.settling_soon ?? 0, color: '#0EA5E9' },
      { id: 'pending', label: 'Pending', value: overview?.cashflow.pending_raw ?? 0, color: '#F59E0B' },
    ],
    [overview]
  );

  const channelSplitSegments = useMemo(() => {
    const types = breakdowns?.by_order_type || [];
    return types.map((t: any, idx: number) => ({
      id: t.order_type || `type-${idx}`,
      label: t.order_type || 'Order',
      value: Number(t.gmv || 0),
      color: idx === 0 ? '#141416' : idx === 1 ? '#0EA5E9' : '#10B981',
    }));
  }, [breakdowns]);

  const maxStyleAvg = Math.max(1, ...styles.map((s) => s.avg_views_per_video));

  return (
    <PageContainer>
      <AnalyticsPageShell
        title="Revenue, Cashflow & Hook Attribution"
        subtitle={`Settled commissions, affiliate vs shop ads split, product ROI, and hook angle performance (${timezone}).`}
        icon={<DollarSign className="w-5 h-5 text-emerald-500" />}
        provider={overview?.provider || activeProv}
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
          <LoadingState label="Loading revenue & cashflow attribution..." />
        </Card>
      ) : (
        <div className="space-y-6">
          <SectionGroup
            title="Cashflow & Attribution Health"
            subtitle="Track settled payouts, risk-adjusted pending commissions, and source reconciliation."
          >
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
              <Card className="lg:col-span-6 p-5 flex flex-col justify-between space-y-4">
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <h3 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100 flex items-center gap-2">
                      <DollarSign className="w-4 h-4 text-emerald-500" /> Cashflow &amp; Payout Pipeline
                    </h3>
                    <span className="text-[11px] font-medium text-emerald-600 dark:text-emerald-400 tabular-nums">
                      {settledPct}% settled
                    </span>
                  </div>
                  <p className="text-xs text-neutral-500 mb-3">Settlement progress factoring order cancel risk.</p>
                  <StackedDistributionBar
                    segments={cashflowSegments}
                    valueFormatter={(v) => `${currencySymbol}${v.toLocaleString(undefined, { minimumFractionDigits: 2 })}`}
                  />
                  {channelSplitSegments.length > 0 && (
                    <div className="pt-3 mt-3 hairline-t space-y-1.5">
                      <div className="text-[11px] font-semibold text-neutral-500 uppercase tracking-wider">
                        Affiliate vs Shop Ads GMV
                      </div>
                      <StackedDistributionBar
                        segments={channelSplitSegments}
                        valueFormatter={(v) => `${currencySymbol}${v.toLocaleString(undefined, { minimumFractionDigits: 0 })}`}
                      />
                    </div>
                  )}
                </div>

                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div className="p-3 bg-neutral-50 dark:bg-[#19191F] rounded-xl border border-black/[0.04] dark:border-white/[0.06]">
                    <span className="text-neutral-500 block mb-1">Settled (Paid Out)</span>
                    <span className="text-base font-semibold tabular-nums text-emerald-600 dark:text-emerald-400">
                      {currencySymbol}
                      {(overview?.cashflow.settled ?? 0).toFixed(2)}
                    </span>
                  </div>

                  <div className="p-3 bg-neutral-50 dark:bg-[#19191F] rounded-xl border border-black/[0.04] dark:border-white/[0.06]">
                    <span className="text-neutral-500 block mb-1">Settling Soon</span>
                    <span className="text-base font-semibold tabular-nums text-neutral-900 dark:text-neutral-100">
                      {currencySymbol}
                      {(overview?.cashflow.settling_soon ?? 0).toFixed(2)}
                    </span>
                  </div>

                  <div className="p-3 bg-neutral-50 dark:bg-[#19191F] rounded-xl border border-black/[0.04] dark:border-white/[0.06]">
                    <span className="text-neutral-500 block mb-1">Raw Pending</span>
                    <span className="text-base font-semibold tabular-nums text-neutral-900 dark:text-neutral-100">
                      {currencySymbol}
                      {(overview?.cashflow.pending_raw ?? 0).toFixed(2)}
                    </span>
                  </div>

                  <div className="p-3 bg-amber-500/[0.06] dark:bg-amber-500/10 rounded-xl border border-amber-500/20">
                    <span className="text-neutral-600 dark:text-neutral-400 block mb-1 flex items-center justify-between">
                      <span>Risk-Adjusted</span>
                      <ShieldAlert className="w-3.5 h-3.5 text-amber-500" />
                    </span>
                    <span className="text-base font-semibold tabular-nums text-amber-600 dark:text-amber-400">
                      {currencySymbol}
                      {(overview?.cashflow.risk_adjusted_pending ?? 0).toFixed(2)}
                    </span>
                    <span className="text-[10px] text-neutral-500 block mt-0.5">
                      {(overview?.cancel_rate_pct ?? 0).toFixed(1)}% cancel rate
                    </span>
                  </div>
                </div>
              </Card>

              <Card className="lg:col-span-6 p-5 flex flex-col justify-between space-y-4">
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <h3 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                      Order Attribution &amp; Source Reconciliation
                    </h3>
                    <Badge variant={(reconciliation?.unlinked_products_count ?? 0) > 0 ? 'warning' : 'success'}>
                      {(reconciliation?.unlinked_products_count ?? 0) > 0
                        ? `${reconciliation.unlinked_products_count} unlinked`
                        : 'Fully Linked'}
                    </Badge>
                  </div>
                  <p className="text-xs text-neutral-500">
                    Monotonic XLSX &amp; screenshot ingestion status across {reconciliation?.total_orders ?? 0} total orders.
                  </p>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5 text-xs">
                  <div className="p-3 rounded-xl bg-neutral-50 dark:bg-[#19191F] hairline-border">
                    <span className="text-neutral-500 block text-[11px]">Total Logged Orders</span>
                    <span className="text-base font-semibold tabular-nums text-neutral-900 dark:text-white">
                      {reconciliation?.total_orders ?? 0}
                    </span>
                  </div>
                  <div className="p-3 rounded-xl bg-neutral-50 dark:bg-[#19191F] hairline-border">
                    <span className="text-neutral-500 block text-[11px]">Unlinked Products</span>
                    <span className="text-base font-semibold tabular-nums text-amber-600 dark:text-amber-400">
                      {reconciliation?.unlinked_products_count ?? 0}
                    </span>
                  </div>
                  <div className="p-3 rounded-xl bg-neutral-50 dark:bg-[#19191F] hairline-border col-span-2 sm:col-span-1">
                    <span className="text-neutral-500 block text-[11px]">Settle Date Shifts</span>
                    <span className="text-base font-semibold tabular-nums text-neutral-900 dark:text-white">
                      {reconciliation?.settle_date_shifts_count ?? 0}
                    </span>
                  </div>
                </div>

                {reconciliation?.by_source && Object.keys(reconciliation.by_source).length > 0 && (
                  <div className="flex flex-wrap items-center gap-2 pt-1 border-t border-black/[0.06] dark:border-white/[0.08]">
                    <span className="text-[11px] font-medium text-neutral-500">By Source:</span>
                    {Object.entries(reconciliation.by_source).map(([src, cnt]: any) => (
                      <Badge key={src} variant="secondary">
                        {src}: {cnt}
                      </Badge>
                    ))}
                  </div>
                )}
              </Card>
            </div>
          </SectionGroup>

          {breakdowns && (
            <SectionGroup
              title="Revenue & Commission Breakdowns"
              subtitle="Compare Organic Affiliate vs Shop Ads, top earning products, TikTok shops, and Content IDs."
              actions={
                <Tabs
                  value={breakdownTab}
                  onChange={(v) => setBreakdownTab(v as any)}
                  items={[
                    { id: 'product', label: 'Products', badge: (breakdowns.by_product || []).length },
                    { id: 'type', label: 'Order Type', badge: (breakdowns.by_order_type || []).length },
                    { id: 'shop', label: 'Shops', badge: (breakdowns.by_shop || []).length },
                    { id: 'video', label: 'TikTok Videos', badge: (breakdowns.by_video || []).length },
                  ]}
                />
              }
            >
              <Card className="p-5 overflow-hidden">
                <div className="overflow-x-auto">
                  {breakdownTab === 'type' && (
                    <Table>
                      <thead>
                        <tr className="border-b border-black/[0.06] dark:border-white/[0.08] text-left text-[11px] uppercase tracking-wider text-neutral-500">
                          <th className="py-2">Order Type</th>
                          <th className="py-2 text-right">Orders</th>
                          <th className="py-2 text-right">GMV</th>
                          <th className="py-2 text-right">Est. Comm</th>
                          <th className="py-2 text-right">Actual Settled</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-black/[0.05] dark:divide-white/[0.06] text-xs">
                        {(breakdowns.by_order_type || []).map((row: any, i: number) => (
                          <tr key={i}>
                            <td className="py-2.5 font-medium">{row.order_type}</td>
                            <td className="py-2.5 text-right tabular-nums">{row.orders}</td>
                            <td className="py-2.5 text-right tabular-nums">
                              {currencySymbol}
                              {(row.gmv || 0).toFixed(2)}
                            </td>
                            <td className="py-2.5 text-right tabular-nums text-amber-500">
                              {currencySymbol}
                              {(row.est_commission || 0).toFixed(2)}
                            </td>
                            <td className="py-2.5 text-right tabular-nums text-emerald-500 font-semibold">
                              {currencySymbol}
                              {(row.actual_commission || 0).toFixed(2)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </Table>
                  )}

                  {breakdownTab === 'product' && (
                    <Table>
                      <thead>
                        <tr className="border-b border-black/[0.06] dark:border-white/[0.08] text-left text-[11px] uppercase tracking-wider text-neutral-500">
                          <th className="py-2">Product</th>
                          <th className="py-2">Linked</th>
                          <th className="py-2 text-right">Orders (Qty)</th>
                          <th className="py-2 text-right">GMV</th>
                          <th className="py-2 text-right">Est. Comm</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-black/[0.05] dark:divide-white/[0.06] text-xs">
                        {(breakdowns.by_product || []).map((row: any, i: number) => (
                          <tr key={i}>
                            <td className="py-2.5 font-medium max-w-xs truncate" title={row.name}>
                              {row.name}
                            </td>
                            <td className="py-2.5">
                              <Badge variant={row.linked ? 'success' : 'warning'}>
                                {row.linked ? 'Matched' : 'Unlinked'}
                              </Badge>
                            </td>
                            <td className="py-2.5 text-right tabular-nums">
                              {row.orders} ({row.quantity})
                            </td>
                            <td className="py-2.5 text-right tabular-nums">
                              {currencySymbol}
                              {(row.gmv || 0).toFixed(2)}
                            </td>
                            <td className="py-2.5 text-right tabular-nums text-emerald-500 font-medium">
                              {currencySymbol}
                              {(row.est_commission || 0).toFixed(2)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </Table>
                  )}

                  {breakdownTab === 'shop' && (
                    <Table>
                      <thead>
                        <tr className="border-b border-black/[0.06] dark:border-white/[0.08] text-left text-[11px] uppercase tracking-wider text-neutral-500">
                          <th className="py-2">Shop Name</th>
                          <th className="py-2 text-right">Orders</th>
                          <th className="py-2 text-right">GMV</th>
                          <th className="py-2 text-right">Commission</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-black/[0.05] dark:divide-white/[0.06] text-xs">
                        {(breakdowns.by_shop || []).map((row: any, i: number) => (
                          <tr key={i}>
                            <td className="py-2.5 font-medium">{row.shop_name}</td>
                            <td className="py-2.5 text-right tabular-nums">{row.orders}</td>
                            <td className="py-2.5 text-right tabular-nums">
                              {currencySymbol}
                              {(row.gmv || 0).toFixed(2)}
                            </td>
                            <td className="py-2.5 text-right tabular-nums text-emerald-500 font-medium">
                              {currencySymbol}
                              {(row.commission || 0).toFixed(2)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </Table>
                  )}

                  {breakdownTab === 'video' && (
                    <Table>
                      <thead>
                        <tr className="border-b border-black/[0.06] dark:border-white/[0.08] text-left text-[11px] uppercase tracking-wider text-neutral-500">
                          <th className="py-2">TikTok Content ID</th>
                          <th className="py-2">Type</th>
                          <th className="py-2 text-right">Orders</th>
                          <th className="py-2 text-right">GMV</th>
                          <th className="py-2 text-right">Commission</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-black/[0.05] dark:divide-white/[0.06] text-xs">
                        {(breakdowns.by_video || []).map((row: any, i: number) => (
                          <tr key={i}>
                            <td className="py-2.5 font-mono">{row.content_id}</td>
                            <td className="py-2.5">
                              <Badge variant="outline">{row.content_type}</Badge>
                            </td>
                            <td className="py-2.5 text-right tabular-nums">{row.orders}</td>
                            <td className="py-2.5 text-right tabular-nums">
                              {currencySymbol}
                              {(row.gmv || 0).toFixed(2)}
                            </td>
                            <td className="py-2.5 text-right tabular-nums text-emerald-500 font-medium">
                              {currencySymbol}
                              {(row.commission || 0).toFixed(2)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </Table>
                  )}
                </div>
              </Card>
            </SectionGroup>
          )}

          {/* Hook & Style Yield */}
          <SectionGroup
            title="Hook Angle & Style Velocity"
            subtitle="Which opening hook angles drive the highest average views across published videos."
          >
            <Card className="p-5">
              {styles.length === 0 ? (
                <EmptyState
                  icon={<Layers className="w-5 h-5" />}
                  title="No video performance logs yet"
                  description="Once videos publish and accumulate views, hook styles rank automatically here."
                />
              ) : (
                <div className="space-y-3">
                  {styles.map((st, i) => {
                    const barPct = Math.max(4, Math.round((st.avg_views_per_video / maxStyleAvg) * 100));
                    return (
                      <div
                        key={i}
                        className="p-3 rounded-xl bg-neutral-50/80 dark:bg-[#19191F] border border-black/[0.04] dark:border-white/[0.06] space-y-2"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                          <span className="font-semibold text-neutral-900 dark:text-neutral-100">{st.hook_style}</span>
                          <div className="flex items-center gap-4 text-[11px] text-neutral-500 tabular-nums">
                            <span>{st.videos_count} videos</span>
                            <span>{st.total_views.toLocaleString()} total</span>
                            <span className="font-semibold text-neutral-900 dark:text-neutral-100">
                              {st.avg_views_per_video.toLocaleString()} avg
                            </span>
                          </div>
                        </div>
                        <div className="w-full h-1.5 rounded-full bg-neutral-200/80 dark:bg-white/[0.08] overflow-hidden">
                          <div className="h-full rounded-full bg-sky-500" style={{ width: `${barPct}%` }} />
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </Card>
          </SectionGroup>
        </div>
      )}
    </PageContainer>
  );
};
