import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  ArrowRight,
  Clock,
  Copy,
  Check,
  DollarSign,
  ExternalLink,
  Eye,
  Film,
  Heart,
  MessageCircle,
  Play,
  Share2,
  ShoppingBag,
  Sparkles,
  TrendingUp,
} from 'lucide-react';
import {
  Badge,
  Button,
  Card,
  EmptyState,
  HeroSummaryBand,
  LoadingState,
  PageContainer,
  SectionGroup,
  StatCard,
} from '../components/ui';
import { RadialArcGauge } from '../components/ui/Charts';
import {
  AnalyticsPageShell,
  AnalyticsTodayPayload,
  AnalyticsTodayPost,
} from '../components/analytics/AnalyticsPageShell';
import { api } from '../api/client';
import { useAccount } from '../context/AccountContext';
import { useWorkspace } from '../context/WorkspaceContext';

export const AnalyticsTodayPage: React.FC = () => {
  const { activeAccountId, activeAccount } = useAccount();
  const { currencySymbol, timezone } = useWorkspace();
  const isZernio = activeAccount?.publisher_provider === 'zernio';

  const [data, setData] = useState<AnalyticsTodayPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [sendingTelegram, setSendingTelegram] = useState(false);
  const [autoRefreshSec, setAutoRefreshSec] = useState<number>(0);
  const [error, setError] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const [selectedPostId, setSelectedPostId] = useState<number | null>(null);
  const [useFallbackVideo, setUseFallbackVideo] = useState(false);
  const [copiedId, setCopiedId] = useState<number | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  const fetchToday = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.get<AnalyticsTodayPayload>('/api/analytics/today');
      setData(res);
    } catch (err: any) {
      setError(err?.message || "Failed to load Today's Video Pulse");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchToday();
  }, [fetchToday, activeAccountId]);

  const handleSync = useCallback(
    async (silent = false) => {
      setSyncing(true);
      if (!silent) {
        setError(null);
        setInfoMsg(null);
      }
      try {
        const res = await api.post<{ ok: boolean; provider?: string; message?: string }>('/api/analytics/sync', {});
        if (!silent) {
          setInfoMsg(
            res?.message || `${res?.provider === 'zernio' ? 'Zernio' : 'Buffer'} video metrics refreshed.`
          );
        }
        await fetchToday();
      } catch (err: any) {
        if (!silent) {
          setError(`Sync failed: ${err?.message || 'Unknown error'}`);
        }
      } finally {
        setSyncing(false);
      }
    },
    [fetchToday]
  );

  // Optional tab auto-poll (calls provider sync + refreshes today pulse when user enables 5m/15m)
  useEffect(() => {
    if (!autoRefreshSec || autoRefreshSec <= 0) return;
    const timer = window.setInterval(() => {
      handleSync(true);
    }, autoRefreshSec * 1000);
    return () => window.clearInterval(timer);
  }, [autoRefreshSec, handleSync]);

  const handleSendTelegram = async () => {
    setSendingTelegram(true);
    setError(null);
    setInfoMsg(null);
    try {
      const res = await api.post<{ message?: string }>('/api/analytics/telegram/send', {
        range: 'today',
        mode: 'videos',
      });
      setInfoMsg(res?.message || "Today's video digest sent to Telegram.");
    } catch (err: any) {
      setError(`Telegram digest failed: ${err?.message || 'Unknown error'}`);
    } finally {
      setSendingTelegram(false);
    }
  };

  const allInteractablePosts: AnalyticsTodayPost[] = useMemo(() => {
    if (!data) return [];
    return [...(data.todays_posts || []), ...(data.active_movers_today || [])];
  }, [data]);

  useEffect(() => {
    if (allInteractablePosts.length === 0) {
      setSelectedPostId(null);
      return;
    }
    if (selectedPostId === null || !allInteractablePosts.some((p) => p.id === selectedPostId)) {
      setSelectedPostId(allInteractablePosts[0].id);
      setUseFallbackVideo(false);
    }
  }, [allInteractablePosts, selectedPostId]);

  const selectedPost = useMemo(
    () => allInteractablePosts.find((p) => p.id === selectedPostId) || null,
    [allInteractablePosts, selectedPostId]
  );

  const activeVideoSrc = useMemo(() => {
    if (!selectedPost) return null;
    if (useFallbackVideo && selectedPost.fallback_video_url) {
      return selectedPost.fallback_video_url;
    }
    return selectedPost.playable_url || selectedPost.fallback_video_url || null;
  }, [selectedPost, useFallbackVideo]);

  const sum = data?.summary;
  const prov = data?.provider || (isZernio ? 'zernio' : 'buffer');
  const provLabel = prov === 'zernio' ? 'Zernio' : 'Buffer';

  return (
    <PageContainer>
      <AnalyticsPageShell
        title={`Today's Video Pulse${data?.date ? ` · ${data.date}` : ''}`}
        subtitle={
          prov === 'zernio'
            ? `Real-time Zernio TikTok video views gained today and fresh uploads (${data?.timezone || timezone}).`
            : `Today's Buffer posts and views gained today (${data?.timezone || timezone}).`
        }
        icon={<Activity className="w-5 h-5 text-emerald-500" />}
        provider={prov}
        lastSyncedAt={data?.last_synced_at}
        syncing={syncing}
        onSync={() => handleSync(false)}
        loading={loading}
        onRefresh={fetchToday}
        sendingTelegram={sendingTelegram}
        onSendTelegramDigest={handleSendTelegram}
        autoRefreshSec={autoRefreshSec}
        onAutoRefreshSecChange={setAutoRefreshSec}
        showDateControls={false}
        error={error}
        onDismissError={() => setError(null)}
        onRetry={fetchToday}
        infoMsg={infoMsg}
        exportFilters={{ range: 'today' }}
      />

      {loading && !data ? (
        <Card className="p-6">
          <LoadingState label={`Loading Today's ${provLabel} Video Pulse...`} />
        </Card>
      ) : (
        <div className="space-y-6">
          {/* Warm Editorial Today Hero Band */}
          <HeroSummaryBand>
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-center">
              <div className="lg:col-span-5 space-y-2">
                <div className="flex items-center gap-2 text-xs text-neutral-500 dark:text-neutral-400">
                  <Sparkles className="w-3.5 h-3.5 text-emerald-500" />
                  <span>All New Views Gained Today</span>
                  {sum?.views_delta_pct !== null && sum?.views_delta_pct !== undefined && (
                    <Badge variant={sum.views_delta_pct >= 0 ? 'success' : 'warning'} className="tabular-nums">
                      {sum.views_delta_pct >= 0 ? '+' : ''}
                      {sum.views_delta_pct}% vs yesterday
                    </Badge>
                  )}
                </div>
                <div className="text-3xl sm:text-4xl font-bold tabular-nums text-neutral-950 dark:text-white">
                  +{(sum?.all_posts_views_gained_today ?? 0).toLocaleString()}
                  <span className="text-sm font-medium text-neutral-500 ml-2">views today</span>
                </div>
                <div className="text-xs text-neutral-500 dark:text-neutral-400 tabular-nums">
                  Yesterday gained: {(sum?.yesterday_views_gained ?? 0).toLocaleString()} views · Today&apos;s new uploads:{' '}
                  <strong className="text-neutral-900 dark:text-neutral-200">
                    {(sum?.todays_posts_views ?? 0).toLocaleString()}
                  </strong>
                </div>
              </div>

              <div className="lg:col-span-3 flex flex-col items-center justify-center">
                <RadialArcGauge
                  value={Math.min(100, Math.round((sum?.avg_eng_rate ?? 0) * 10))}
                  max={100}
                  label={`${(sum?.avg_eng_rate ?? 0).toFixed(2)}%`}
                  subtitle="Today's Engagement"
                />
              </div>

              <div className="lg:col-span-4 p-4 rounded-2xl bg-[#141416] text-white dark:bg-[#F4F3EC] dark:text-neutral-950 space-y-2">
                <div className="flex items-center justify-between text-[11px] opacity-75">
                  <span>Today&apos;s Sales Snapshot</span>
                  <span>{data?.date}</span>
                </div>
                <div className="text-2xl font-bold tabular-nums">
                  {currencySymbol}
                  {(sum?.gmv_today ?? 0).toLocaleString(undefined, { minimumFractionDigits: 2 })}
                </div>
                <div className="text-[11px] opacity-80 flex items-center justify-between">
                  <span>{sum?.orders_today ?? 0} orders today</span>
                  <span>
                    Est. {currencySymbol}
                    {(sum?.est_commission_today ?? 0).toFixed(2)}
                  </span>
                </div>
              </div>
            </div>
          </HeroSummaryBand>

          {/* 4 Plain-English KPI Cards */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
            <StatCard
              label="Videos Posted Today"
              value={sum?.posts_published_today ?? 0}
              tone="sky"
              icon={<Film className="w-4 h-4" />}
              subtitle={`${(sum?.todays_posts_views ?? 0).toLocaleString()} views on today's posts`}
            />
            <StatCard
              label="Views Gained Today"
              value={`+${(sum?.all_posts_views_gained_today ?? 0).toLocaleString()}`}
              tone="emerald"
              icon={<Eye className="w-4 h-4" />}
              delta={
                sum?.views_delta_pct !== null && sum?.views_delta_pct !== undefined
                  ? `${sum.views_delta_pct >= 0 ? '+' : ''}${sum.views_delta_pct}% vs yest.`
                  : 'tracking daily'
              }
              deltaTone={sum?.views_delta_pct != null && sum.views_delta_pct >= 0 ? 'positive' : 'neutral'}
              subtitle={`Yesterday: ${(sum?.yesterday_views_gained ?? 0).toLocaleString()}`}
            />
            <StatCard
              label="Reactions & Shares Today"
              value={(sum?.likes_today ?? 0).toLocaleString()}
              tone="orange"
              icon={<Heart className="w-4 h-4" />}
              subtitle={`${sum?.comments_today ?? 0} comments · ${sum?.shares_today ?? 0} shares`}
            />
            <StatCard
              label="Orders & GMV Today"
              value={`${currencySymbol}${(sum?.gmv_today ?? 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}`}
              tone="violet"
              icon={<DollarSign className="w-4 h-4" />}
              delta={`${sum?.orders_today ?? 0} orders`}
              deltaTone={(sum?.orders_today ?? 0) > 0 ? 'positive' : 'neutral'}
              subtitle={`Est. comm: ${currencySymbol}${(sum?.est_commission_today ?? 0).toFixed(2)}`}
            />
          </div>

          {/* Main Split: Videos Posted Today + Sticky Player */}
          <SectionGroup
            title="Videos Published Today"
            subtitle={`Videos posted on ${data?.date || 'today'} sorted by views. Fresh TikTok posts can take 24–48h for full insight telemetry.`}
            actions={
              <Link to="/analytics/videos">
                <Button variant="secondary" size="sm">
                  Full Video Leaderboard <ArrowRight className="w-3.5 h-3.5 ml-1" />
                </Button>
              </Link>
            }
          >
            <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
              <div className={selectedPost ? 'xl:col-span-8 space-y-3' : 'xl:col-span-12 space-y-3'}>
                {!data?.todays_posts || data.todays_posts.length === 0 ? (
                  <Card className="p-6">
                    <EmptyState
                      icon={<Film className="w-5 h-5" />}
                      title="No videos published yet today"
                      description="Check Today's Plan or the Video Queue to render and dispatch scheduled slots, then click Sync to pull fresh views."
                      action={
                        <div className="flex flex-wrap items-center justify-center gap-2">
                          <Link to="/planner">
                            <Button size="sm" variant="primary">Open Today&apos;s Plan</Button>
                          </Link>
                          <Link to="/videos">
                            <Button size="sm" variant="secondary">Open Video Queue</Button>
                          </Link>
                        </div>
                      }
                    />
                  </Card>
                ) : (
                  <Card className="divide-y divide-black/[0.06] dark:divide-white/[0.06] overflow-hidden">
                    {data.todays_posts.map((post) => {
                      const isSel = selectedPost?.id === post.id;
                      return (
                        <div
                          key={post.id}
                          onClick={() => {
                            setSelectedPostId(post.id);
                            setUseFallbackVideo(false);
                          }}
                          className={`p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 cursor-pointer transition-colors ${
                            isSel
                              ? 'bg-emerald-500/[0.08] dark:bg-white/[0.06]'
                              : 'hover:bg-neutral-50 dark:hover:bg-white/[0.03]'
                          }`}
                        >
                          <div className="min-w-0 space-y-1 flex-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-mono text-[11px] text-neutral-400">#{post.rank}</span>
                              <span className="text-xs font-semibold text-neutral-950 dark:text-white truncate">
                                {post.product_name}
                              </span>
                              <Badge variant="outline" className="text-[10px]">
                                {post.posted_time_local || 'Today'}
                              </Badge>
                              <Badge variant="secondary" className="text-[10px] capitalize">
                                {post.publish_provider || post.metric_source || prov}
                              </Badge>
                              {post.waiting_for_telemetry && (
                                <Badge variant="warning" className="text-[10px]">
                                  Awaiting TikTok stats
                                </Badge>
                              )}
                            </div>
                            <p className="text-xs text-neutral-600 dark:text-neutral-400 line-clamp-1">
                              {post.caption || post.hook_style || 'No caption saved'}
                            </p>
                          </div>

                          <div className="flex items-center gap-4 text-xs tabular-nums shrink-0">
                            <div className="text-right">
                              <div className="font-bold text-neutral-950 dark:text-white">
                                {post.views.toLocaleString()} views
                              </div>
                              <div className="text-[10.5px] text-neutral-500">
                                {post.reactions} likes · {post.comments} cmt · {post.shares} sh
                              </div>
                            </div>
                            <div className="text-right hidden md:block">
                              <div className="font-semibold text-emerald-600 dark:text-emerald-400">
                                {post.eng_rate.toFixed(2)}%
                              </div>
                              <div className="text-[10.5px] text-neutral-500">
                                {post.orders_count > 0 ? `${post.orders_count} ord` : '0 ord'}
                              </div>
                            </div>
                            <button
                              type="button"
                              aria-label={`Preview ${post.product_name}`}
                              className={`w-8 h-8 rounded-full inline-flex items-center justify-center ${
                                isSel
                                  ? 'bg-emerald-500 text-white'
                                  : 'bg-neutral-100 dark:bg-white/[0.08] text-neutral-700 dark:text-neutral-300'
                              }`}
                            >
                              <Play className="w-3.5 h-3.5 fill-current ml-0.5" />
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </Card>
                )}

                {/* Older Videos Still Getting Views Today */}
                {data?.active_movers_today && data.active_movers_today.length > 0 && (
                  <Card className="p-4 sm:p-5 space-y-3">
                    <div className="flex items-center justify-between">
                      <div>
                        <h3 className="text-sm font-semibold text-neutral-950 dark:text-white flex items-center gap-2">
                          <TrendingUp className="w-4 h-4 text-sky-500" />
                          Older Videos Still Getting Views Today
                        </h3>
                        <p className="text-xs text-neutral-500">
                          Previously published videos whose total views increased in today&apos;s {provLabel} snapshots.
                        </p>
                      </div>
                      <Badge variant="info">{data.active_movers_today.length} active</Badge>
                    </div>

                    <div className="divide-y divide-black/[0.05] dark:divide-white/[0.06]">
                      {data.active_movers_today.map((mv) => {
                        const isSel = selectedPost?.id === mv.id;
                        return (
                          <div
                            key={mv.id}
                            onClick={() => {
                              setSelectedPostId(mv.id);
                              setUseFallbackVideo(false);
                            }}
                            className={`py-2.5 px-2 -mx-2 rounded-lg flex items-center justify-between gap-3 cursor-pointer transition-colors text-xs ${
                              isSel
                                ? 'bg-sky-500/10'
                                : 'hover:bg-neutral-50 dark:hover:bg-white/[0.03]'
                            }`}
                          >
                            <div className="min-w-0">
                              <div className="font-medium text-neutral-900 dark:text-neutral-100 truncate">
                                {mv.product_name}
                              </div>
                              <div className="text-[10.5px] text-neutral-500">
                                Posted {mv.posted_date} · {mv.views.toLocaleString()} total views
                                {mv.orders_count > 0 ? ` · ${mv.orders_count} orders` : ''}
                              </div>
                            </div>
                            <div className="text-right shrink-0 tabular-nums">
                              <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-500/15 text-emerald-600 dark:text-emerald-400">
                                +{mv.views_gained_today.toLocaleString()} today
                              </span>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </Card>
                )}
              </div>

              {/* Side Video Player Preview */}
              {selectedPost && (
                <div className="xl:col-span-4 sticky top-4 rounded-2xl hairline-border bg-white/95 dark:bg-[#15151B] p-4 shadow-lg space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-neutral-900 dark:text-white truncate">
                      {selectedPost.product_name}
                    </span>
                    <Badge variant="outline" className="text-[10px]">
                      {selectedPost.posted_date === data?.date ? selectedPost.posted_time_local || 'Today' : selectedPost.posted_date}
                    </Badge>
                  </div>

                  <div className="bg-neutral-950 rounded-xl p-2 border border-black/10 dark:border-white/10">
                    <div className="relative aspect-[9/16] max-h-[340px] mx-auto rounded-lg overflow-hidden bg-black flex items-center justify-center">
                      {activeVideoSrc ? (
                        <video
                          ref={videoRef}
                          key={`${selectedPost.id}-${activeVideoSrc}`}
                          src={activeVideoSrc}
                          poster={selectedPost.poster_url || undefined}
                          controls
                          preload="metadata"
                          playsInline
                          onError={() => {
                            if (!useFallbackVideo && selectedPost.fallback_video_url) {
                              setUseFallbackVideo(true);
                            }
                          }}
                          className="w-full h-full object-contain"
                        />
                      ) : (
                        <div className="text-center p-4 text-xs text-neutral-500">
                          <Film className="w-6 h-6 mx-auto mb-1 opacity-60" />
                          Video preview unavailable
                        </div>
                      )}
                    </div>
                  </div>

                  <div className="grid grid-cols-3 gap-2 text-xs">
                    <div className="p-2 rounded-xl bg-neutral-50 dark:bg-[#19191F] hairline-border">
                      <div className="text-[10px] text-neutral-500 flex items-center gap-1">
                        <Eye className="w-3 h-3 text-sky-500" /> Views
                      </div>
                      <div className="font-semibold tabular-nums mt-0.5">{selectedPost.views.toLocaleString()}</div>
                    </div>
                    <div className="p-2 rounded-xl bg-neutral-50 dark:bg-[#19191F] hairline-border">
                      <div className="text-[10px] text-neutral-500 flex items-center gap-1">
                        <Heart className="w-3 h-3 text-rose-500" /> Likes
                      </div>
                      <div className="font-semibold tabular-nums mt-0.5">{selectedPost.reactions.toLocaleString()}</div>
                    </div>
                    <div className="p-2 rounded-xl bg-neutral-50 dark:bg-[#19191F] hairline-border">
                      <div className="text-[10px] text-neutral-500 flex items-center gap-1">
                        <ShoppingBag className="w-3 h-3 text-emerald-500" /> Orders
                      </div>
                      <div className="font-semibold tabular-nums mt-0.5">{selectedPost.orders_count}</div>
                    </div>
                  </div>

                  <div className="p-3 rounded-xl bg-neutral-50 dark:bg-[#19191F] hairline-border text-xs space-y-1.5">
                    <div className="flex items-center justify-between text-[10.5px] text-neutral-400">
                      <span className="uppercase font-semibold">Caption</span>
                      <div className="flex items-center gap-2">
                        {selectedPost.caption && (
                          <button
                            type="button"
                            onClick={() => {
                              navigator.clipboard.writeText(selectedPost.caption);
                              setCopiedId(selectedPost.id);
                              setTimeout(() => setCopiedId(null), 1500);
                            }}
                            className="inline-flex items-center gap-1 hover:text-neutral-900 dark:hover:text-white"
                          >
                            {copiedId === selectedPost.id ? <Check className="w-3 h-3 text-emerald-500" /> : <Copy className="w-3 h-3" />}
                            {copiedId === selectedPost.id ? 'Copied' : 'Copy'}
                          </button>
                        )}
                        {selectedPost.external_link && (
                          <a
                            href={selectedPost.external_link}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-sky-600 dark:text-sky-400 hover:underline"
                          >
                            TikTok <ExternalLink className="w-3 h-3" />
                          </a>
                        )}
                      </div>
                    </div>
                    <p className="text-neutral-700 dark:text-neutral-300 line-clamp-3">
                      {selectedPost.caption || 'No caption stored.'}
                    </p>
                  </div>

                  <div className="flex items-center justify-between text-[11px] text-neutral-400 pt-1">
                    <span className="inline-flex items-center gap-1">
                      <MessageCircle className="w-3 h-3" /> {selectedPost.comments}
                      <Share2 className="w-3 h-3 ml-2" /> {selectedPost.shares}
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <Clock className="w-3 h-3" />
                      {selectedPost.avg_watch_time_sec ? `${selectedPost.avg_watch_time_sec}s avg` : 'Watch —'}
                    </span>
                  </div>
                </div>
              )}
            </div>
          </SectionGroup>
        </div>
      )}
    </PageContainer>
  );
};
