import React, { useCallback, useEffect, useState } from 'react';
import {
  BarChart3,
  Calculator,
  Minus,
  Sparkles,
  TrendingDown,
  TrendingUp,
  Trophy,
} from 'lucide-react';
import {
  Badge,
  Button,
  Card,
  EmptyState,
  LoadingState,
  PageContainer,
  SectionGroup,
  Table,
} from '../components/ui';
import { HorizontalBarChart } from '../components/ui/Charts';
import {
  AccountOverviewCompareItem,
  AnalyticsPageShell,
  PointsLeaderboardPayload,
  ScorecardItem,
} from '../components/analytics/AnalyticsPageShell';
import { api } from '../api/client';
import { useAccount } from '../context/AccountContext';
import { useWorkspace } from '../context/WorkspaceContext';

export const AnalyticsPointsPage: React.FC = () => {
  const { accounts, activeAccount, activeAccountId, switchAccount } = useAccount();
  const { currencySymbol, timezone } = useWorkspace();
  const activeProv = activeAccount?.publisher_provider === 'zernio' ? 'zernio' : 'buffer';

  const [pointsData, setPointsData] = useState<PointsLeaderboardPayload | null>(null);
  const [scorecards, setScorecards] = useState<ScorecardItem[]>([]);
  const [compareAccounts, setCompareAccounts] = useState<AccountOverviewCompareItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [evaluatingPoints, setEvaluatingPoints] = useState(false);
  const [scoringTriggered, setScoringTriggered] = useState(false);
  const [sendingTelegram, setSendingTelegram] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [pt, sc] = await Promise.all([
        api.get<PointsLeaderboardPayload>('/api/analytics/points'),
        api.get<{ scorecards: ScorecardItem[] }>('/api/analytics/scorecards'),
      ]);
      setPointsData(pt);
      setScorecards(sc?.scorecards || []);
    } catch (err: any) {
      setError(err?.message || 'Failed to load points & strategy scorecards.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData, activeAccountId]);

  useEffect(() => {
    if (accounts.length > 1) {
      api
        .get<{ accounts: AccountOverviewCompareItem[] }>('/api/accounts/overview-compare')
        .then((res) => setCompareAccounts(res?.accounts || []))
        .catch(() => setCompareAccounts([]));
    } else {
      setCompareAccounts([]);
    }
  }, [accounts.length, activeAccountId]);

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

  const handleRecalculatePoints = async () => {
    setEvaluatingPoints(true);
    setError(null);
    setInfoMsg(null);
    try {
      const res = await api.post<{
        evaluation?: { matured_posts?: number; events_upserted?: number };
        leaderboard?: PointsLeaderboardPayload;
      }>('/api/analytics/points/evaluate', {});
      if (res?.leaderboard) setPointsData(res.leaderboard);
      setInfoMsg(
        `Points recalculated (${res?.evaluation?.matured_posts ?? 0} matured posts graded, ${res?.evaluation?.events_upserted ?? 0} events updated).`
      );
    } catch (err: any) {
      setError(`Points recalculation failed: ${err?.message || 'Unknown error'}`);
    } finally {
      setEvaluatingPoints(false);
    }
  };

  const handleRunSundaySync = async () => {
    setScoringTriggered(true);
    setError(null);
    setInfoMsg(null);
    try {
      await api.post('/api/analytics/scorecards/run', { period: 'weekly', profile_version: 'v2' });
      setInfoMsg('Sunday Strategy scorecards refreshed cleanly.');
      await loadData();
    } catch (err: any) {
      setError(`Scoring run failed: ${err?.message || 'Unknown error'}`);
    } finally {
      setScoringTriggered(false);
    }
  };

  const handleSendTelegram = async () => {
    setSendingTelegram(true);
    setError(null);
    setInfoMsg(null);
    try {
      const res = await api.post<{ message?: string }>('/api/analytics/telegram/send', {
        range: '7d',
        mode: 'overview',
      });
      setInfoMsg(res?.message || 'Analytics digest sent to Telegram.');
    } catch (err: any) {
      setError(`Telegram digest failed: ${err?.message || 'Unknown error'}`);
    } finally {
      setSendingTelegram(false);
    }
  };

  const getTierBadge = (tier: string) => {
    switch (tier) {
      case 'SCALE':
        return <Badge variant="default">SCALE</Badge>;
      case 'STEADY':
        return <Badge variant="secondary">STEADY</Badge>;
      case 'COOLDOWN':
        return <Badge variant="destructive">COOLDOWN</Badge>;
      default:
        return <Badge variant="warning">TEST</Badge>;
    }
  };

  const getTrendIcon = (trend: string) => {
    switch (trend) {
      case 'UP':
        return <TrendingUp className="w-4 h-4 text-emerald-500 inline mr-1" />;
      case 'DOWN':
        return <TrendingDown className="w-4 h-4 text-red-500 inline mr-1" />;
      case 'STABLE':
        return <Minus className="w-4 h-4 text-neutral-400 inline mr-1" />;
      default:
        return <Sparkles className="w-4 h-4 text-amber-500 inline mr-1" />;
    }
  };

  return (
    <PageContainer>
      <AnalyticsPageShell
        title="Points Leaderboard & Growth Strategy"
        subtitle={`14-day decayed product & hook points powering daily slot allocation and Sunday scorecards (${timezone}).`}
        icon={<Trophy className="w-5 h-5 text-emerald-500" />}
        provider={activeProv}
        syncing={syncing}
        onSync={handleSync}
        loading={loading}
        onRefresh={loadData}
        sendingTelegram={sendingTelegram}
        onSendTelegramDigest={handleSendTelegram}
        showDateControls={false}
        error={error}
        onDismissError={() => setError(null)}
        onRetry={loadData}
        infoMsg={infoMsg}
        exportFilters={{ range: '14d' }}
      />

      {loading && !pointsData ? (
        <Card className="p-6">
          <LoadingState label="Loading 14-day product points & scorecards..." />
        </Card>
      ) : (
        <div className="space-y-6">
          <SectionGroup
            title="Product Points Leaderboard (14-Day Decay)"
            subtitle="Drives daily slot allocation: earned winners stay on top until points decay, while low/new items cycle through Discovery slots."
            icon={<Trophy className="w-4 h-4 text-emerald-500" />}
            actions={
              <Button
                size="sm"
                variant="secondary"
                disabled={evaluatingPoints}
                onClick={handleRecalculatePoints}
              >
                <Calculator className={`w-3.5 h-3.5 mr-1.5 ${evaluatingPoints ? 'animate-spin' : ''}`} />
                {evaluatingPoints ? 'Evaluating...' : 'Recalculate Points'}
              </Button>
            }
          >
            <Card className="p-5 overflow-hidden space-y-4">
              {pointsData && (
                <div className="flex flex-wrap items-center gap-3 text-xs text-neutral-500 pb-2 hairline-b">
                  <span>
                    30d Median Views:{' '}
                    <strong className="text-neutral-800 dark:text-neutral-200">
                      {pointsData.baselines?.median_views ?? 250}
                    </strong>
                  </span>
                  <span>
                    Matured Posts:{' '}
                    <strong className="text-neutral-800 dark:text-neutral-200">
                      {pointsData.matured_posts_count}
                    </strong>
                  </span>
                  {pointsData.learning_mode && <Badge variant="warning">Learning Mode (&lt; 12 matured)</Badge>}
                </div>
              )}

              {!pointsData || pointsData.products.length === 0 ? (
                <EmptyState
                  icon={<Trophy className="w-5 h-5" />}
                  title="No product points evaluated yet"
                  description="Click Recalculate Points above to grade your published videos into the 14-day decay ledger."
                />
              ) : (
                <>
                  <div className="md:hidden divide-y divide-black/[0.06] dark:divide-white/[0.06]">
                    {pointsData.products.map((row, idx) => (
                      <div key={row.product_id} className="py-3 space-y-1.5 text-xs">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold text-neutral-900 dark:text-neutral-100 truncate">
                            #{idx + 1} {row.product_name}
                          </span>
                          <Badge variant={row.tier === 'WINNER' ? 'success' : row.tier === 'COLD' ? 'destructive' : 'secondary'}>
                            {row.tier}
                          </Badge>
                        </div>
                        <div className="flex items-center justify-between text-neutral-500 tabular-nums">
                          <span>
                            {getTrendIcon(row.trend)} {row.trend} ({row.delta_7d > 0 ? `+${row.delta_7d.toFixed(1)}` : row.delta_7d.toFixed(1)} 7d)
                          </span>
                          <span className="font-mono font-semibold text-neutral-900 dark:text-neutral-100">
                            {row.points > 0 ? `+${row.points.toFixed(1)}` : row.points.toFixed(1)} pts
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>

                  <div className="hidden md:block overflow-x-auto">
                    <Table>
                      <thead>
                        <tr className="border-b border-black/[0.06] dark:border-white/[0.08] text-left text-[11px] uppercase tracking-wider font-semibold text-neutral-500">
                          <th className="py-2.5 w-10">#</th>
                          <th className="py-2.5">Product</th>
                          <th className="py-2.5">Tier</th>
                          <th className="py-2.5 text-right">Points (Decayed)</th>
                          <th className="py-2.5">7d Trend</th>
                          <th className="py-2.5 text-right">Matured Posts</th>
                          <th className="py-2.5 text-right">Views</th>
                          <th className="py-2.5 text-right">Orders</th>
                          <th className="py-2.5 text-right">Last Posted</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-black/[0.05] dark:divide-white/[0.06] text-xs">
                        {pointsData.products.map((row, idx) => (
                          <tr key={row.product_id} className="hover:bg-neutral-50/80 dark:hover:bg-white/[0.02]">
                            <td className="py-2.5 font-mono text-neutral-400">{idx + 1}</td>
                            <td className="py-2.5 font-medium text-neutral-900 dark:text-neutral-100">
                              {row.product_name}
                              {row.in_cooldown && (
                                <span className="ml-2 px-1.5 py-0.5 rounded bg-red-500/15 text-red-600 dark:text-red-300 text-[10px]">
                                  Cooldown {row.cooldown_remaining_days}d
                                </span>
                              )}
                            </td>
                            <td className="py-2.5">
                              <Badge variant={row.tier === 'WINNER' ? 'success' : row.tier === 'COLD' ? 'destructive' : 'secondary'}>
                                {row.tier}
                              </Badge>
                            </td>
                            <td className="py-2.5 text-right font-mono font-semibold tabular-nums">
                              <span className={row.points > 0 ? 'text-emerald-600 dark:text-emerald-400' : row.points < 0 ? 'text-red-500' : 'text-neutral-500'}>
                                {row.points > 0 ? `+${row.points.toFixed(1)}` : row.points.toFixed(1)}
                              </span>
                            </td>
                            <td className="py-2.5 tabular-nums">
                              {getTrendIcon(row.trend)}
                              <span>{row.trend === 'NEW' ? 'NEW' : `${row.delta_7d > 0 ? '+' : ''}${row.delta_7d.toFixed(1)}`}</span>
                            </td>
                            <td className="py-2.5 text-right tabular-nums text-neutral-500">
                              {row.matured_posts} / {row.total_posts}
                            </td>
                            <td className="py-2.5 text-right tabular-nums">{row.total_views.toLocaleString()}</td>
                            <td className="py-2.5 text-right tabular-nums">{row.total_orders}</td>
                            <td className="py-2.5 text-right tabular-nums text-neutral-500">
                              {row.days_since_last_post === null
                                ? 'Never'
                                : row.days_since_last_post === 0
                                  ? 'Today'
                                  : `${row.days_since_last_post}d ago`}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </Table>
                  </div>

                  {pointsData.hooks && pointsData.hooks.length > 0 && (
                    <div className="pt-3 border-t border-black/[0.06] dark:border-white/[0.08]">
                      <div className="text-[11px] uppercase tracking-wider font-semibold text-neutral-500 mb-2">
                        Hook Angle Points (Thompson Sampling Prior)
                      </div>
                      <div className="flex flex-wrap gap-2">
                        {pointsData.hooks.map((h) => (
                          <div
                            key={h.hook_style}
                            className="px-2.5 py-1.5 rounded-lg bg-neutral-50 dark:bg-[#19191F] hairline-border text-[11px] flex items-center gap-2"
                          >
                            <span className="font-medium text-neutral-800 dark:text-neutral-200">{h.hook_style}</span>
                            <span className={`font-mono font-semibold ${h.decayed_points > 0 ? 'text-emerald-600 dark:text-emerald-400' : h.decayed_points < 0 ? 'text-red-500' : 'text-neutral-500'}`}>
                              {h.decayed_points > 0 ? `+${h.decayed_points.toFixed(1)}` : h.decayed_points.toFixed(1)} pts
                            </span>
                            <span className="text-neutral-400">({h.posts_count}p)</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              )}
            </Card>
          </SectionGroup>

          <SectionGroup
            title="Sunday Strategy Scorecards"
            subtitle="Weekly tier classification (SCALE / STEADY / TEST / COOLDOWN)."
            actions={
              <Button size="sm" variant="secondary" disabled={scoringTriggered} onClick={handleRunSundaySync}>
                <Sparkles className="w-3.5 h-3.5 mr-1.5" />
                {scoringTriggered ? 'Scoring...' : 'Run Sunday Strategy Sync'}
              </Button>
            }
          >
            {pointsData && pointsData.products.length > 0 && (
              <Card className="p-5 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                    Net Points Ranking (Top 12)
                  </span>
                  <Badge variant="neutral">{Math.min(12, pointsData.products.length)} products</Badge>
                </div>
                <HorizontalBarChart
                  diverging
                  data={pointsData.products.slice(0, 12).map((p) => ({
                    label: p.product_name,
                    value: Number(p.points.toFixed(1)),
                    secondaryLabel: p.tier,
                    hint: `${p.total_views.toLocaleString()} views · ${p.total_orders} orders`,
                  }))}
                  valueFormatter={(v) => `${v > 0 ? `+${v}` : v} pts`}
                />
              </Card>
            )}

            <Card className="p-5 overflow-hidden">
              {scorecards.length === 0 ? (
                <EmptyState
                  icon={<BarChart3 className="w-5 h-5" />}
                  title="No scorecards generated yet"
                  description='Click "Run Sunday Strategy Sync" above to classify catalog products.'
                />
              ) : (
                <div className="overflow-x-auto">
                  <Table>
                    <thead>
                      <tr className="border-b border-black/[0.06] dark:border-white/[0.08] text-left text-[11px] uppercase tracking-wider font-semibold text-neutral-500">
                        <th className="py-2.5">Product</th>
                        <th className="py-2.5">Tier</th>
                        <th className="py-2.5">Trend</th>
                        <th className="py-2.5 text-right">Score</th>
                        <th className="py-2.5 text-right">Videos</th>
                        <th className="py-2.5 text-right">Orders</th>
                        <th className="py-2.5 text-right">Weighted Comm</th>
                        <th className="py-2.5 pl-4">Reasoning</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-black/[0.05] dark:divide-white/[0.06] text-xs">
                      {scorecards.map((sc) => (
                        <tr key={sc.id} className="hover:bg-neutral-50/80 dark:hover:bg-white/[0.02]">
                          <td className="py-3 font-medium text-neutral-900 dark:text-neutral-100">{sc.product_name}</td>
                          <td className="py-3">{getTierBadge(sc.tier)}</td>
                          <td className="py-3">
                            {getTrendIcon(sc.trend)}
                            <span>{sc.trend}</span>
                          </td>
                          <td className="py-3 text-right font-semibold tabular-nums font-mono">{sc.score.toFixed(1)}</td>
                          <td className="py-3 text-right tabular-nums text-neutral-500">{sc.components?.videos_posted ?? '-'}</td>
                          <td className="py-3 text-right tabular-nums text-neutral-500">{sc.components?.orders_total ?? '-'}</td>
                          <td className="py-3 text-right font-medium tabular-nums text-emerald-600 dark:text-emerald-400">
                            {sc.components ? `${currencySymbol}${sc.components.weighted_commission.toFixed(2)}` : '-'}
                          </td>
                          <td className="py-3 pl-4 text-[11px] text-neutral-500 max-w-xs truncate" title={sc.explanation}>
                            {sc.explanation || '-'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </Table>
                </div>
              )}
            </Card>
          </SectionGroup>

          {compareAccounts.length > 1 && (
            <SectionGroup
              title="All Accounts Overview Comparison"
              subtitle="Side-by-side isolated analytics across your workspaces."
              badge={<Badge variant="info">{compareAccounts.length} Accounts</Badge>}
            >
              <Card className="p-4 sm:p-5 overflow-hidden">
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-black/[0.06] dark:border-white/[0.08] text-left text-[11px] text-neutral-500">
                        <th className="py-2 pr-3 font-medium">Account</th>
                        <th className="py-2 px-3 font-medium text-right">GMV</th>
                        <th className="py-2 px-3 font-medium text-right">Est. Comm</th>
                        <th className="py-2 px-3 font-medium text-right">Settled</th>
                        <th className="py-2 px-3 font-medium text-right">Orders</th>
                        <th className="py-2 px-3 font-medium text-right">Posts</th>
                        <th className="py-2 px-3 font-medium text-right">Views</th>
                        <th className="py-2 pl-3 font-medium text-right">Action</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-black/[0.04] dark:divide-white/[0.05]">
                      {compareAccounts.map((acc) => {
                        const isCurrent = acc.id === activeAccountId;
                        return (
                          <tr key={acc.id} className={isCurrent ? 'bg-sky-50/60 dark:bg-sky-500/[0.08]' : ''}>
                            <td className="py-2.5 pr-3 font-semibold text-neutral-900 dark:text-white">
                              {acc.name} {isCurrent && <Badge variant="info">Active</Badge>}
                            </td>
                            <td className="py-2.5 px-3 text-right font-semibold tabular-nums">
                              {currencySymbol}
                              {acc.total_gmv.toLocaleString(undefined, { minimumFractionDigits: 2 })}
                            </td>
                            <td className="py-2.5 px-3 text-right tabular-nums text-emerald-600 dark:text-emerald-400">
                              {currencySymbol}
                              {acc.est_commission.toLocaleString(undefined, { minimumFractionDigits: 2 })}
                            </td>
                            <td className="py-2.5 px-3 text-right tabular-nums">
                              {currencySymbol}
                              {acc.settled_payout.toLocaleString(undefined, { minimumFractionDigits: 2 })}
                            </td>
                            <td className="py-2.5 px-3 text-right tabular-nums">{acc.total_orders}</td>
                            <td className="py-2.5 px-3 text-right tabular-nums">{acc.posts_count}</td>
                            <td className="py-2.5 px-3 text-right tabular-nums">{acc.total_views.toLocaleString()}</td>
                            <td className="py-2.5 pl-3 text-right">
                              {isCurrent ? (
                                <span className="text-[11px] font-medium text-sky-600 dark:text-sky-400">Viewing</span>
                              ) : (
                                <Button variant="secondary" size="sm" onClick={() => switchAccount(acc.id)}>
                                  View
                                </Button>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </Card>
            </SectionGroup>
          )}
        </div>
      )}
    </PageContainer>
  );
};
