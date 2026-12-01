import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Play,
  Pause,
  RefreshCw,
  Download,
  Search,
  ChevronDown,
  ChevronUp,
  ChevronLeft,
  ChevronRight,
  X,
  ExternalLink,
  Copy,
  Check,
  Film,
  Eye,
  Heart,
  MessageCircle,
  Share2,
  Clock,
  TrendingUp,
  ShoppingBag,
  Sparkles,
  Scale,
} from 'lucide-react';
import { Badge, Button, Card, EmptyState, Input, LoadingState } from '../ui';
import { useWorkspace } from '../../context/WorkspaceContext';

export interface PostDailyPoint {
  date: string;
  views: number;
  reactions: number;
  comments: number;
  shares: number;
}

export interface PostPerformanceItem {
  id: number;
  rank: number;
  product_id?: number | null;
  product_name: string;
  render_id?: number | null;
  publish_provider?: string | null;
  metric_source?: string | null;
  buffer_post_id?: string | null;
  zernio_post_id?: string | null;
  tiktok_item_id?: string | null;
  external_link?: string | null;
  caption: string;
  hook_style?: string | null;
  style_id?: string | null;
  status: string;
  posted_date: string;
  posted_at?: string | null;
  metrics_updated_at?: string | null;
  duration?: number | null;
  playable_url?: string | null;
  fallback_video_url?: string | null;
  poster_url?: string | null;
  views: number;
  views_period_gain: number;
  views_gained_today?: number;
  reactions: number;
  comments: number;
  shares: number;
  reach: number;
  eng_rate: number;
  watch_time_min?: number | null;
  avg_watch_time_sec?: number | null;
  orders_count: number;
  gmv: number;
  commission: number;
  daily_history: PostDailyPoint[];
}

export interface PostPerformanceSummary {
  posts_count: number;
  total_views: number;
  total_views_gained: number;
  total_reactions: number;
  total_comments: number;
  total_shares: number;
  avg_eng_rate: number;
  total_watch_time_min: number;
  avg_watch_time_sec: number;
  total_orders: number;
  total_gmv: number;
  views_delta_pct?: number | null;
  reactions_delta_pct?: number | null;
  eng_rate_delta?: number | null;
}

export interface PostPerformancePayload {
  account_id: number;
  provider?: 'buffer' | 'zernio';
  timezone?: string;
  live_sync_supported?: boolean;
  last_metrics_sync_at?: string | null;
  window_label?: string | null;
  comparison_label?: string | null;
  range: string;
  period: string;
  start_date?: string | null;
  end_date?: string | null;
  previous_start_date?: string | null;
  previous_end_date?: string | null;
  total_posts: number;
  summary: PostPerformanceSummary;
  previous_summary?: PostPerformanceSummary | null;
  posts: PostPerformanceItem[];
}

export type PostSortKey =
  | 'views'
  | 'reactions'
  | 'comments'
  | 'shares'
  | 'eng_rate'
  | 'avg_watch_time_sec'
  | 'orders_count';

interface PostPerformancePanelProps {
  data: PostPerformancePayload | null;
  loading: boolean;
  syncing: boolean;
  provider?: 'buffer' | 'zernio';
  period?: 'current' | 'previous';
  sortBy: PostSortKey;
  sortDir: 'asc' | 'desc';
  search: string;
  onPeriodChange?: (period: 'current' | 'previous') => void;
  onSortChange: (key: PostSortKey) => void;
  onSearchChange: (val: string) => void;
  onSync?: () => void;
  onSyncBuffer?: () => void;
}

const formatDisplayDate = (dateStr?: string | null) => {
  if (!dateStr) return '—';
  const dt = new Date(`${dateStr}T00:00:00`);
  if (Number.isNaN(dt.getTime())) return dateStr;
  return dt.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
};

const formatDateWindow = (start?: string | null, end?: string | null) => {
  if (!start || !end) return 'All tracked posts';
  const s = new Date(`${start}T00:00:00`);
  const e = new Date(`${end}T00:00:00`);
  if (Number.isNaN(s.getTime()) || Number.isNaN(e.getTime())) return `${start} – ${end}`;
  const sameYear = s.getFullYear() === e.getFullYear();
  const sTxt = s.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    ...(sameYear ? {} : { year: 'numeric' }),
  });
  const eTxt = e.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });
  return `${sTxt} – ${eTxt}`;
};

export function buildPostsCsv(posts: PostPerformanceItem[]): string {
  const esc = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""').replace(/\r?\n/g, ' ')}"`;
  const headers = [
    'Rank',
    'Date',
    'Product',
    'Hook Style',
    'Caption',
    'Video Views',
    'Reactions',
    'Comments',
    'Shares',
    'Eng. Rate (%)',
    'Watch Time (min)',
    'Avg Watch (sec)',
    'Orders',
    'GMV',
    'External Link',
  ];
  const rows = posts.map((p) => [
    p.rank,
    p.posted_date,
    p.product_name,
    p.hook_style || '',
    p.caption || '',
    p.views,
    p.reactions,
    p.comments,
    p.shares,
    p.eng_rate.toFixed(2),
    p.watch_time_min ?? '',
    p.avg_watch_time_sec ?? '',
    p.orders_count,
    p.gmv.toFixed(2),
    p.external_link || '',
  ]);
  return [headers.map(esc).join(','), ...rows.map((r) => r.map(esc).join(','))].join('\n');
}

const PostThumbnail: React.FC<{
  post: PostPerformanceItem;
  isSelected: boolean;
}> = ({ post, isSelected }) => {
  const [imgFailed, setImgFailed] = useState(false);

  useEffect(() => {
    setImgFailed(false);
  }, [post.id, post.poster_url]);

  return (
    <div
      className={`relative w-11 h-14 sm:w-12 sm:h-16 rounded-lg overflow-hidden shrink-0 bg-neutral-900 border transition-all ${
        isSelected
          ? 'border-emerald-400 ring-2 ring-emerald-500/35'
          : 'border-black/10 dark:border-white/10 group-hover:border-emerald-400/60'
      }`}
    >
      {post.poster_url && !imgFailed ? (
        <img
          src={post.poster_url}
          alt={post.product_name}
          loading="lazy"
          onError={() => setImgFailed(true)}
          className="w-full h-full object-cover"
        />
      ) : post.playable_url ? (
        <video
          src={post.playable_url}
          preload="metadata"
          muted
          playsInline
          className="w-full h-full object-cover"
        />
      ) : (
        <div className="w-full h-full flex items-center justify-center text-neutral-500">
          <Film className="w-4 h-4" />
        </div>
      )}
      <div className="absolute inset-0 bg-gradient-to-t from-black/70 via-black/15 to-transparent flex items-end justify-end p-1">
        <span
          className={`w-5 h-5 rounded-full flex items-center justify-center backdrop-blur-sm transition-transform group-hover:scale-110 ${
            isSelected ? 'bg-emerald-500 text-white' : 'bg-black/70 text-white'
          }`}
        >
          <Play className="w-2.5 h-2.5 fill-current ml-0.5" />
        </span>
      </div>
    </div>
  );
};

export const PostPerformancePanel: React.FC<PostPerformancePanelProps> = ({
  data,
  loading,
  syncing,
  provider: propProvider,
  period = 'current',
  sortBy,
  sortDir,
  search,
  onSortChange,
  onSearchChange,
  onSync,
  onSyncBuffer,
}) => {
  const { currencySymbol } = useWorkspace();
  const resolvedProvider = propProvider || data?.provider || 'buffer';
  const isZernio = resolvedProvider === 'zernio';
  const providerLabel = isZernio ? 'Zernio' : 'Buffer';
  const triggerSync = onSync || onSyncBuffer || (() => {});

  const posts = data?.posts || [];
  const summary = data?.summary;
  const prevSummary = data?.previous_summary;
  const [selectedPostId, setSelectedPostId] = useState<number | null>(null);
  const [useFallbackVideo, setUseFallbackVideo] = useState(false);
  const [copiedId, setCopiedId] = useState<number | null>(null);
  const [mobilePlayerOpen, setMobilePlayerOpen] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [showCompare, setShowCompare] = useState(false);
  const [isDesktopXl, setIsDesktopXl] = useState<boolean>(() =>
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(min-width: 1280px)').matches
      : true
  );
  const videoRef = useRef<HTMLVideoElement | null>(null);

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(min-width: 1280px)');
    const onChange = (e: MediaQueryListEvent) => setIsDesktopXl(e.matches);
    setIsDesktopXl(mq.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  // Auto-select top post when posts arrive if none selected (or selection vanished)
  useEffect(() => {
    if (posts.length === 0) {
      setSelectedPostId(null);
      setMobilePlayerOpen(false);
      return;
    }
    if (selectedPostId === null || !posts.some((p) => p.id === selectedPostId)) {
      setSelectedPostId(posts[0].id);
      setUseFallbackVideo(false);
    }
  }, [posts, selectedPostId]);

  const selectedIndex = useMemo(
    () => posts.findIndex((p) => p.id === selectedPostId),
    [posts, selectedPostId]
  );
  const selectedPost = selectedIndex >= 0 ? posts[selectedIndex] : null;

  const activeVideoSrc = useMemo(() => {
    if (!selectedPost) return null;
    if (useFallbackVideo && selectedPost.fallback_video_url) {
      return selectedPost.fallback_video_url;
    }
    return selectedPost.playable_url || selectedPost.fallback_video_url || null;
  }, [selectedPost, useFallbackVideo]);

  // Ensure any previously mounted video element pauses & releases audio cleanly on switch/close/unmount
  useEffect(() => {
    setIsPlaying(false);
    const el = videoRef.current;
    return () => {
      if (!el) return;
      try {
        el.pause();
        el.currentTime = 0;
      } catch (_) {}
    };
  }, [selectedPost?.id, activeVideoSrc, isDesktopXl, mobilePlayerOpen]);

  const handleSelectPost = (post: PostPerformanceItem, openDrawerOnMobile = true, toggleIfSame = false) => {
    if (toggleIfSame && selectedPostId === post.id && (isDesktopXl || mobilePlayerOpen)) {
      const el = videoRef.current;
      if (el) {
        if (el.paused) {
          el.play().catch(() => {});
        } else {
          el.pause();
        }
      }
      return;
    }
    if (videoRef.current && selectedPostId !== post.id) {
      try {
        videoRef.current.pause();
      } catch (_) {}
    }
    setIsPlaying(false);
    setSelectedPostId(post.id);
    setUseFallbackVideo(false);
    if (openDrawerOnMobile && !isDesktopXl) {
      setMobilePlayerOpen(true);
    }
  };

  const handleStep = (delta: -1 | 1) => {
    if (posts.length === 0 || selectedIndex < 0) return;
    const nextIdx = (selectedIndex + delta + posts.length) % posts.length;
    setSelectedPostId(posts[nextIdx].id);
    setUseFallbackVideo(false);
  };

  const handleCopyCaption = (post: PostPerformanceItem) => {
    if (!post.caption) return;
    navigator.clipboard.writeText(post.caption);
    setCopiedId(post.id);
    setTimeout(() => setCopiedId(null), 1800);
  };

  const handleExportCsv = () => {
    if (!posts.length) return;
    const csv = buildPostsCsv(posts);
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${resolvedProvider}_post_performance_${data?.range || '7d'}_${period}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const renderSortIcon = (key: PostSortKey) => {
    if (sortBy !== key) {
      return <ChevronDown className="w-3 h-3 opacity-35 inline ml-0.5" />;
    }
    return sortDir === 'asc' ? (
      <ChevronUp className="w-3 h-3 text-emerald-500 inline ml-0.5" />
    ) : (
      <ChevronDown className="w-3 h-3 text-emerald-500 inline ml-0.5" />
    );
  };

  const renderSidePlayerBody = (post: PostPerformanceItem) => {
    const history = post.daily_history || [];
    const maxHistViews = Math.max(1, ...history.map((h) => h.views));

    return (
      <div className="space-y-3.5">
        {/* Player Top Controls */}
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <span className="inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-semibold bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 tabular-nums">
              #{post.rank}
            </span>
            <span className="text-xs font-semibold text-neutral-900 dark:text-white truncate">
              {post.product_name}
            </span>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            <button
              type="button"
              onClick={() => handleStep(-1)}
              aria-label="Previous video"
              className="p-1.5 rounded-lg text-neutral-500 hover:text-neutral-900 dark:hover:text-white hover:bg-black/5 dark:hover:bg-white/10 cursor-pointer"
            >
              <ChevronLeft className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={() => handleStep(1)}
              aria-label="Next video"
              className="p-1.5 rounded-lg text-neutral-500 hover:text-neutral-900 dark:hover:text-white hover:bg-black/5 dark:hover:bg-white/10 cursor-pointer"
            >
              <ChevronRight className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={() => {
                setSelectedPostId(null);
                setMobilePlayerOpen(false);
              }}
              aria-label="Close video player"
              className="p-1.5 rounded-lg text-neutral-500 hover:text-neutral-900 dark:hover:text-white hover:bg-black/5 dark:hover:bg-white/10 cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* 9:16 Video Player */}
        <div className="bg-neutral-950 rounded-xl p-2 border border-black/10 dark:border-white/10">
          <div className="relative aspect-[9/16] max-h-[380px] mx-auto rounded-lg overflow-hidden bg-black flex items-center justify-center">
            {activeVideoSrc ? (
              <video
                ref={videoRef}
                key={`${post.id}-${activeVideoSrc}`}
                src={activeVideoSrc}
                poster={post.poster_url || undefined}
                controls
                preload="metadata"
                loop
                playsInline
                onPlay={() => setIsPlaying(true)}
                onPause={() => setIsPlaying(false)}
                onEnded={() => setIsPlaying(false)}
                onError={() => {
                  if (!useFallbackVideo && post.fallback_video_url && post.fallback_video_url !== activeVideoSrc) {
                    setUseFallbackVideo(true);
                  }
                }}
                className="w-full h-full object-contain"
              />
            ) : (
              <div className="text-center p-4 space-y-1.5 text-neutral-500">
                <Film className="w-6 h-6 mx-auto opacity-60" />
                <p className="text-xs">Video file unavailable for inline playback</p>
              </div>
            )}
          </div>
          <div className="flex items-center justify-between text-[10.5px] text-neutral-400 px-1 pt-2">
            <span>{formatDisplayDate(post.posted_date)}</span>
            <span className="truncate max-w-[140px]">{post.hook_style || 'Classic Hook'}</span>
            <span>{post.duration ? `${post.duration}s` : 'TikTok 9:16'}</span>
          </div>
        </div>

        {/* Metric Tiles */}
        <div className="grid grid-cols-3 gap-2 text-xs">
          <div className="p-2.5 rounded-xl bg-neutral-50 dark:bg-[#19191F] border border-black/[0.05] dark:border-white/[0.06]">
            <div className="text-[10px] text-neutral-500 flex items-center gap-1">
              <Eye className="w-3 h-3 text-sky-500" /> Views
            </div>
            <div className="text-sm font-semibold tabular-nums text-neutral-950 dark:text-white mt-0.5">
              {post.views.toLocaleString()}
            </div>
          </div>
          <div className="p-2.5 rounded-xl bg-neutral-50 dark:bg-[#19191F] border border-black/[0.05] dark:border-white/[0.06]">
            <div className="text-[10px] text-neutral-500 flex items-center gap-1">
              <Heart className="w-3 h-3 text-rose-500" /> Reactions
            </div>
            <div className="text-sm font-semibold tabular-nums text-neutral-950 dark:text-white mt-0.5">
              {post.reactions.toLocaleString()}
            </div>
          </div>
          <div className="p-2.5 rounded-xl bg-neutral-50 dark:bg-[#19191F] border border-black/[0.05] dark:border-white/[0.06]">
            <div className="text-[10px] text-neutral-500 flex items-center gap-1">
              <TrendingUp className="w-3 h-3 text-emerald-500" /> Eng. Rate
            </div>
            <div className="text-sm font-semibold tabular-nums text-emerald-600 dark:text-emerald-400 mt-0.5">
              {post.eng_rate.toFixed(2)}%
            </div>
          </div>
          <div className="p-2.5 rounded-xl bg-neutral-50 dark:bg-[#19191F] border border-black/[0.05] dark:border-white/[0.06]">
            <div className="text-[10px] text-neutral-500 flex items-center gap-1">
              <MessageCircle className="w-3 h-3 text-violet-500" /> Comments
            </div>
            <div className="text-sm font-semibold tabular-nums text-neutral-950 dark:text-white mt-0.5">
              {post.comments.toLocaleString()}
            </div>
          </div>
          <div className="p-2.5 rounded-xl bg-neutral-50 dark:bg-[#19191F] border border-black/[0.05] dark:border-white/[0.06]">
            <div className="text-[10px] text-neutral-500 flex items-center gap-1">
              <Share2 className="w-3 h-3 text-amber-500" /> Shares
            </div>
            <div className="text-sm font-semibold tabular-nums text-neutral-950 dark:text-white mt-0.5">
              {post.shares.toLocaleString()}
            </div>
          </div>
          <div className="p-2.5 rounded-xl bg-neutral-50 dark:bg-[#19191F] border border-black/[0.05] dark:border-white/[0.06]">
            <div className="text-[10px] text-neutral-500 flex items-center gap-1">
              <Clock className="w-3 h-3 text-sky-500" /> Avg Watch
            </div>
            <div className="text-sm font-semibold tabular-nums text-neutral-950 dark:text-white mt-0.5">
              {post.avg_watch_time_sec != null ? `${post.avg_watch_time_sec}s` : '—'}
            </div>
          </div>
        </div>

        {/* Watch Time & Attribution Summary */}
        <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-xl bg-neutral-50/80 dark:bg-[#19191F] border border-black/[0.05] dark:border-white/[0.06] text-[11px] text-neutral-500">
          <span>
            Watch Time:{' '}
            <strong className="text-neutral-800 dark:text-neutral-200 tabular-nums">
              {post.watch_time_min != null ? `${post.watch_time_min.toFixed(1)} min` : '—'}
            </strong>
          </span>
          <span className="inline-flex items-center gap-1">
            <ShoppingBag className="w-3 h-3 text-emerald-500" />
            Orders:{' '}
            <strong className="text-neutral-800 dark:text-neutral-200 tabular-nums">
              {post.orders_count}
            </strong>
            {post.gmv > 0 && (
              <span className="text-emerald-600 dark:text-emerald-400 font-semibold tabular-nums">
                ({currencySymbol}{post.gmv.toLocaleString(undefined, { maximumFractionDigits: 0 })})
              </span>
            )}
          </span>
        </div>

        {/* Daily Snapshot Progression Mini Bars */}
        {history.length > 0 && (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-[10.5px] text-neutral-500">
              <span>Daily Views Snapshots</span>
              <span className="tabular-nums">{history.length} day(s)</span>
            </div>
            <div className="flex items-end gap-1 h-12 px-2 py-1.5 rounded-xl bg-neutral-50 dark:bg-[#19191F] border border-black/[0.04] dark:border-white/[0.06]">
              {history.slice(-14).map((h) => {
                const pct = Math.max(12, Math.round((h.views / maxHistViews) * 100));
                return (
                  <div
                    key={h.date}
                    title={`${h.date}: ${h.views.toLocaleString()} views · ${h.reactions} reactions`}
                    className="flex-1 flex flex-col items-center justify-end h-full group/bar"
                  >
                    <div
                      className="w-full rounded-sm bg-sky-500/75 group-hover/bar:bg-emerald-400 transition-colors min-h-[3px]"
                      style={{ height: `${pct}%` }}
                    />
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* Caption & Links */}
        <div className="p-3 rounded-xl bg-neutral-50 dark:bg-[#19191F] border border-black/[0.05] dark:border-white/[0.06] space-y-2">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[10px] uppercase tracking-wider font-semibold text-neutral-400">
              Post Caption
            </span>
            <div className="flex items-center gap-1.5">
              {post.caption && (
                <button
                  type="button"
                  onClick={() => handleCopyCaption(post)}
                  className="inline-flex items-center gap-1 text-[10.5px] text-neutral-500 hover:text-neutral-900 dark:hover:text-white cursor-pointer"
                >
                  {copiedId === post.id ? (
                    <>
                      <Check className="w-3 h-3 text-emerald-500" /> Copied
                    </>
                  ) : (
                    <>
                      <Copy className="w-3 h-3" /> Copy
                    </>
                  )}
                </button>
              )}
              {post.external_link && (
                <a
                  href={post.external_link}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-[10.5px] text-sky-600 dark:text-sky-400 hover:underline"
                >
                  TikTok <ExternalLink className="w-3 h-3" />
                </a>
              )}
            </div>
          </div>
          <p className="text-xs text-neutral-700 dark:text-neutral-300 leading-relaxed max-h-24 overflow-y-auto whitespace-pre-wrap">
            {post.caption || 'No caption stored for this post.'}
          </p>
        </div>
      </div>
    );
  };

  const topViewed = useMemo(() => {
    if (!posts.length) return null;
    return [...posts].sort((a, b) => b.views - a.views)[0];
  }, [posts]);
  const topEngaged = useMemo(() => {
    if (!posts.length) return null;
    return [...posts].filter((p) => p.views > 0).sort((a, b) => b.eng_rate - a.eng_rate)[0] || null;
  }, [posts]);
  const topSeller = useMemo(() => {
    if (!posts.length) return null;
    return [...posts].filter((p) => p.orders_count > 0).sort((a, b) => b.gmv - a.gmv || b.orders_count - a.orders_count)[0] || null;
  }, [posts]);

  return (
    <Card className="p-4 sm:p-5 space-y-4 overflow-hidden">
      {/* Header Bar */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm sm:text-base font-semibold text-neutral-950 dark:text-white">
              Performance per Post
            </h3>
            <Badge variant="neutral" className="tabular-nums">
              {data?.total_posts ?? posts.length} Posts
            </Badge>
            {summary?.views_delta_pct !== null && summary?.views_delta_pct !== undefined && (
              <Badge variant={summary.views_delta_pct >= 0 ? 'success' : 'warning'} className="tabular-nums">
                {summary.views_delta_pct >= 0 ? '+' : ''}
                {summary.views_delta_pct}% vs {data?.comparison_label || 'prior window'}
              </Badge>
            )}
          </div>
          <p className="text-xs text-neutral-500 mt-0.5">
            {data?.window_label || formatDateWindow(data?.start_date, data?.end_date)} · Click any video row or thumbnail to preview side-by-side.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {prevSummary && (
            <Button
              type="button"
              variant={showCompare ? 'primary' : 'secondary'}
              size="sm"
              onClick={() => setShowCompare((v) => !v)}
              title="Toggle plain side-by-side comparison against the prior time window"
            >
              <Scale className="w-3.5 h-3.5 mr-1.5" />
              {showCompare ? 'Hide Comparison' : 'Compare vs Prior Window'}
            </Button>
          )}

          {/* Search */}
          <div className="relative w-full sm:w-48">
            <Search className="w-3.5 h-3.5 text-neutral-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <Input
              value={search}
              onChange={(e) => onSearchChange(e.target.value)}
              placeholder="Filter product or caption..."
              className="pl-8 h-8 text-xs"
            />
          </div>

          <Button
            variant="secondary"
            size="sm"
            onClick={handleExportCsv}
            disabled={posts.length === 0}
            title="Export post analytics to CSV"
          >
            <Download className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">CSV</span>
          </Button>

          <Button
            variant="secondary"
            size="sm"
            onClick={triggerSync}
            disabled={syncing}
            title={`Pull latest metrics from ${providerLabel} now`}
          >
            <RefreshCw className={`w-3.5 h-3.5 ${syncing ? 'animate-spin' : ''}`} />
            <span>{syncing ? 'Syncing...' : `Sync ${providerLabel}`}</span>
          </Button>
        </div>
      </div>

      {/* Optional Plain-English Prior Window Comparison Card */}
      {showCompare && summary && prevSummary && (
        <div className="p-3.5 rounded-2xl bg-neutral-50/90 dark:bg-[#19191F] hairline-border grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
          <div>
            <div className="text-[10.5px] text-neutral-500">Views ({data?.window_label || 'Selected'})</div>
            <div className="font-semibold tabular-nums text-neutral-950 dark:text-white mt-0.5">
              {summary.total_views.toLocaleString()}
            </div>
            <div className="text-[10.5px] text-neutral-500 tabular-nums">
              Prior: {prevSummary.total_views.toLocaleString()}
            </div>
          </div>
          <div>
            <div className="text-[10.5px] text-neutral-500">Reactions</div>
            <div className="font-semibold tabular-nums text-neutral-950 dark:text-white mt-0.5">
              {summary.total_reactions.toLocaleString()}
            </div>
            <div className="text-[10.5px] text-neutral-500 tabular-nums">
              Prior: {prevSummary.total_reactions.toLocaleString()}
            </div>
          </div>
          <div>
            <div className="text-[10.5px] text-neutral-500">Avg Eng. Rate</div>
            <div className="font-semibold tabular-nums text-emerald-600 dark:text-emerald-400 mt-0.5">
              {summary.avg_eng_rate.toFixed(2)}%
            </div>
            <div className="text-[10.5px] text-neutral-500 tabular-nums">
              Prior: {prevSummary.avg_eng_rate.toFixed(2)}%
            </div>
          </div>
          <div>
            <div className="text-[10.5px] text-neutral-500">Orders &amp; GMV</div>
            <div className="font-semibold tabular-nums text-neutral-950 dark:text-white mt-0.5">
              {summary.total_orders} · {currencySymbol}{summary.total_gmv.toLocaleString(undefined, { maximumFractionDigits: 0 })}
            </div>
            <div className="text-[10.5px] text-neutral-500 tabular-nums">
              Prior: {prevSummary.total_orders} · {currencySymbol}{prevSummary.total_gmv.toLocaleString(undefined, { maximumFractionDigits: 0 })}
            </div>
          </div>
        </div>
      )}

      {/* Quick Highlights Strip */}
      {posts.length > 0 && (topViewed || topEngaged || topSeller) && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 text-xs">
          {topViewed && (
            <button
              type="button"
              onClick={() => handleSelectPost(topViewed, true)}
              className="text-left p-3 rounded-xl bg-sky-500/[0.06] dark:bg-sky-500/10 border border-sky-500/20 hover:border-sky-500/40 transition-colors cursor-pointer"
            >
              <div className="text-[10px] font-semibold uppercase tracking-wider text-sky-600 dark:text-sky-400 flex items-center gap-1">
                <Eye className="w-3 h-3" /> Top Viewed
              </div>
              <div className="font-semibold text-neutral-900 dark:text-white truncate mt-0.5">{topViewed.product_name}</div>
              <div className="text-[11px] text-neutral-500 tabular-nums">
                {topViewed.views.toLocaleString()} views · {topViewed.eng_rate.toFixed(2)}% eng
              </div>
            </button>
          )}
          {topEngaged && (
            <button
              type="button"
              onClick={() => handleSelectPost(topEngaged, true)}
              className="text-left p-3 rounded-xl bg-amber-500/[0.06] dark:bg-amber-500/10 border border-amber-500/20 hover:border-amber-500/40 transition-colors cursor-pointer"
            >
              <div className="text-[10px] font-semibold uppercase tracking-wider text-amber-600 dark:text-amber-400 flex items-center gap-1">
                <Sparkles className="w-3 h-3" /> Highest Engagement
              </div>
              <div className="font-semibold text-neutral-900 dark:text-white truncate mt-0.5">{topEngaged.product_name}</div>
              <div className="text-[11px] text-neutral-500 tabular-nums">
                {topEngaged.eng_rate.toFixed(2)}% eng · {topEngaged.reactions.toLocaleString()} reactions
              </div>
            </button>
          )}
          {topSeller && (
            <button
              type="button"
              onClick={() => handleSelectPost(topSeller, true)}
              className="text-left p-3 rounded-xl bg-emerald-500/[0.06] dark:bg-emerald-500/10 border border-emerald-500/20 hover:border-emerald-500/40 transition-colors cursor-pointer"
            >
              <div className="text-[10px] font-semibold uppercase tracking-wider text-emerald-600 dark:text-emerald-400 flex items-center gap-1">
                <ShoppingBag className="w-3 h-3" /> Top Sales Driver
              </div>
              <div className="font-semibold text-neutral-900 dark:text-white truncate mt-0.5">{topSeller.product_name}</div>
              <div className="text-[11px] text-neutral-500 tabular-nums">
                {topSeller.orders_count} orders · {currencySymbol}{topSeller.gmv.toLocaleString(undefined, { maximumFractionDigits: 0 })} GMV
              </div>
            </button>
          )}
        </div>
      )}

      {/* Period Summary Strip */}
      {summary && (
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
          <div className="px-3 py-2 rounded-xl bg-neutral-50/80 dark:bg-[#19191F] border border-black/[0.04] dark:border-white/[0.06]">
            <div className="text-[10.5px] text-neutral-500">Video Views</div>
            <div className="text-sm font-semibold tabular-nums text-neutral-950 dark:text-white">
              {summary.total_views.toLocaleString()}
            </div>
          </div>
          <div className="px-3 py-2 rounded-xl bg-neutral-50/80 dark:bg-[#19191F] border border-black/[0.04] dark:border-white/[0.06]">
            <div className="text-[10.5px] text-neutral-500">Reactions</div>
            <div className="text-sm font-semibold tabular-nums text-neutral-950 dark:text-white">
              {summary.total_reactions.toLocaleString()}
            </div>
          </div>
          <div className="px-3 py-2 rounded-xl bg-neutral-50/80 dark:bg-[#19191F] border border-black/[0.04] dark:border-white/[0.06]">
            <div className="text-[10.5px] text-neutral-500">Comments · Shares</div>
            <div className="text-sm font-semibold tabular-nums text-neutral-950 dark:text-white">
              {summary.total_comments} · {summary.total_shares}
            </div>
          </div>
          <div className="px-3 py-2 rounded-xl bg-neutral-50/80 dark:bg-[#19191F] border border-black/[0.04] dark:border-white/[0.06]">
            <div className="text-[10.5px] text-neutral-500">Avg Eng. Rate</div>
            <div className="text-sm font-semibold tabular-nums text-emerald-600 dark:text-emerald-400">
              {summary.avg_eng_rate.toFixed(2)}%
            </div>
          </div>
          <div className="px-3 py-2 rounded-xl bg-neutral-50/80 dark:bg-[#19191F] border border-black/[0.04] dark:border-white/[0.06]">
            <div className="text-[10.5px] text-neutral-500">Avg Watch Time</div>
            <div className="text-sm font-semibold tabular-nums text-neutral-950 dark:text-white">
              {summary.avg_watch_time_sec > 0 ? `${summary.avg_watch_time_sec.toFixed(2)}s` : '—'}
            </div>
          </div>
          <div className="px-3 py-2 rounded-xl bg-neutral-50/80 dark:bg-[#19191F] border border-black/[0.04] dark:border-white/[0.06]">
            <div className="text-[10.5px] text-neutral-500">Watch Time Total</div>
            <div className="text-sm font-semibold tabular-nums text-neutral-950 dark:text-white">
              {summary.total_watch_time_min > 0 ? `${summary.total_watch_time_min.toFixed(1)}m` : '—'}
            </div>
          </div>
        </div>
      )}

      {/* Split Layout: Post Table + Side Video Player */}
      {loading && !data ? (
        <LoadingState label={`Loading ${providerLabel} per-video analytics...`} />
      ) : posts.length === 0 ? (
        <EmptyState
          icon={<Film className="w-5 h-5" />}
          title={`No ${providerLabel} posts in this window`}
          description={`Try Today, 30D, or All Time above, or click Sync ${providerLabel} to pull latest post metrics.`}
          action={
            <Button variant="secondary" size="sm" onClick={triggerSync} disabled={syncing}>
              <RefreshCw className={`w-3.5 h-3.5 ${syncing ? 'animate-spin' : ''}`} />
              Sync {providerLabel} Now
            </Button>
          }
        />
      ) : (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
          {/* Left: Ranked Posts Table */}
          <div className={isDesktopXl && selectedPost ? 'xl:col-span-8 overflow-x-auto' : 'xl:col-span-12 overflow-x-auto'}>
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-black/[0.08] dark:border-white/[0.08] text-[11px] font-medium text-neutral-500">
                  <th className="py-2.5 pr-2 w-9">#</th>
                  <th className="py-2.5 pr-3 min-w-[240px]">Post</th>
                  <th className="py-2.5 px-2 text-right whitespace-nowrap">
                    <button
                      type="button"
                      onClick={() => onSortChange('reactions')}
                      className="hover:text-neutral-900 dark:hover:text-white cursor-pointer"
                    >
                      Reactions{renderSortIcon('reactions')}
                    </button>
                  </th>
                  <th className="py-2.5 px-2 text-right whitespace-nowrap hidden sm:table-cell">
                    <button
                      type="button"
                      onClick={() => onSortChange('comments')}
                      className="hover:text-neutral-900 dark:hover:text-white cursor-pointer"
                    >
                      Comments{renderSortIcon('comments')}
                    </button>
                  </th>
                  <th className="py-2.5 px-2 text-right whitespace-nowrap hidden md:table-cell">
                    <button
                      type="button"
                      onClick={() => onSortChange('shares')}
                      className="hover:text-neutral-900 dark:hover:text-white cursor-pointer"
                    >
                      Shares{renderSortIcon('shares')}
                    </button>
                  </th>
                  <th className="py-2.5 px-2 text-right whitespace-nowrap">
                    <button
                      type="button"
                      onClick={() => onSortChange('eng_rate')}
                      className="hover:text-neutral-900 dark:hover:text-white cursor-pointer"
                    >
                      Eng. Rate{renderSortIcon('eng_rate')}
                    </button>
                  </th>
                  <th className="py-2.5 px-2 text-right whitespace-nowrap hidden lg:table-cell">
                    <button
                      type="button"
                      onClick={() => onSortChange('avg_watch_time_sec')}
                      className="hover:text-neutral-900 dark:hover:text-white cursor-pointer"
                    >
                      Avg Watch{renderSortIcon('avg_watch_time_sec')}
                    </button>
                  </th>
                  <th className="py-2.5 px-2 text-right whitespace-nowrap">
                    <button
                      type="button"
                      onClick={() => onSortChange('views')}
                      className="hover:text-neutral-900 dark:hover:text-white cursor-pointer"
                    >
                      Video Views{renderSortIcon('views')}
                    </button>
                  </th>
                  <th className="py-2.5 pl-2 pr-1 text-right w-14">Play</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-black/[0.05] dark:divide-white/[0.06] text-xs">
                {posts.map((post) => {
                  const isSelected = selectedPost?.id === post.id;
                  return (
                    <tr
                      key={post.id}
                      onClick={() => handleSelectPost(post, true)}
                      className={`group cursor-pointer transition-colors ${
                        isSelected
                          ? 'bg-emerald-500/[0.08] dark:bg-white/[0.07]'
                          : 'hover:bg-neutral-50/90 dark:hover:bg-white/[0.03]'
                      }`}
                    >
                      <td className="py-3 pr-2 font-mono text-[11px] text-neutral-400 tabular-nums align-middle">
                        #{post.rank}
                      </td>
                      <td className="py-3 pr-3 align-middle">
                        <div className="flex items-center gap-3 min-w-0">
                          <PostThumbnail post={post} isSelected={isSelected} />
                          <div className="min-w-0 space-y-1">
                            <p className="text-xs font-medium text-neutral-900 dark:text-neutral-100 line-clamp-2 leading-snug">
                              {post.caption || post.product_name}
                            </p>
                            <div className="flex flex-wrap items-center gap-1.5 text-[10.5px] text-neutral-500">
                              <span>{formatDisplayDate(post.posted_date)}</span>
                              <span>·</span>
                              <span className="truncate max-w-[160px] text-neutral-600 dark:text-neutral-400 font-medium">
                                {post.product_name}
                              </span>
                              {post.orders_count > 0 && (
                                <Badge variant="success" className="text-[10px] px-1.5 py-0">
                                  {post.orders_count} ord
                                </Badge>
                              )}
                              {(post.metric_source || post.publish_provider) && (
                                <Badge variant="outline" className="text-[9.5px] px-1.5 py-0 capitalize">
                                  {post.metric_source || post.publish_provider}
                                </Badge>
                              )}
                              {post.views === 0 && post.status === 'published' && (
                                <span className="text-[10px] text-amber-600 dark:text-amber-400">
                                  · Awaiting telemetry
                                </span>
                              )}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td className="py-3 px-2 text-right tabular-nums text-neutral-800 dark:text-neutral-200 align-middle">
                        {post.reactions}
                      </td>
                      <td className="py-3 px-2 text-right tabular-nums text-neutral-600 dark:text-neutral-400 hidden sm:table-cell align-middle">
                        {post.comments}
                      </td>
                      <td className="py-3 px-2 text-right tabular-nums text-neutral-600 dark:text-neutral-400 hidden md:table-cell align-middle">
                        {post.shares}
                      </td>
                      <td className="py-3 px-2 text-right tabular-nums text-neutral-800 dark:text-neutral-200 align-middle">
                        {post.eng_rate.toFixed(2)}%
                      </td>
                      <td className="py-3 px-2 text-right tabular-nums text-neutral-600 dark:text-neutral-400 hidden lg:table-cell align-middle">
                        {post.avg_watch_time_sec != null ? `${post.avg_watch_time_sec.toFixed(1)}s` : '—'}
                      </td>
                      <td className="py-3 px-2 text-right tabular-nums align-middle">
                        <div className="font-semibold text-neutral-950 dark:text-white">
                          {post.views.toLocaleString()}
                        </div>
                        {post.views_period_gain > 0 && post.views_period_gain < post.views && (
                          <div className="text-[10px] text-emerald-600 dark:text-emerald-400">
                            +{post.views_period_gain.toLocaleString()}
                          </div>
                        )}
                      </td>
                      <td
                        className="py-3 pl-2 pr-1 text-right align-middle"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <div className="inline-flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => handleSelectPost(post, true, true)}
                            aria-label={
                              isSelected && isPlaying
                                ? `Pause video ${post.product_name}`
                                : `Play video ${post.product_name}`
                            }
                            className={`w-7 h-7 rounded-full inline-flex items-center justify-center transition-colors cursor-pointer ${
                              isSelected
                                ? 'bg-emerald-500 text-white'
                                : 'bg-neutral-100 dark:bg-white/[0.08] text-neutral-700 dark:text-neutral-300 hover:bg-emerald-500 hover:text-white'
                            }`}
                          >
                            {isSelected && isPlaying ? (
                              <Pause className="w-3 h-3 fill-current" />
                            ) : (
                              <Play className="w-3 h-3 fill-current ml-0.5" />
                            )}
                          </button>
                          {post.external_link && (
                            <a
                              href={post.external_link}
                              target="_blank"
                              rel="noopener noreferrer"
                              title="Open post on TikTok"
                              className="p-1 text-neutral-400 hover:text-sky-500"
                            >
                              <ExternalLink className="w-3.5 h-3.5" />
                            </a>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Right: Sticky Side Video Player (Desktop xl+ ONLY - single mounted <video> prevents hidden background audio) */}
          {isDesktopXl && selectedPost && (
            <div className="xl:col-span-4 sticky top-4 rounded-2xl hairline-border bg-white/95 dark:bg-[#15151B] p-4 shadow-lg">
              {renderSidePlayerBody(selectedPost)}
            </div>
          )}
        </div>
      )}

      {/* Mobile / Tablet Video Player Overlay (< xl ONLY) */}
      {!isDesktopXl && mobilePlayerOpen && selectedPost && (
        <div
          className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-3 overflow-y-auto"
          onClick={() => {
            if (videoRef.current) {
              try {
                videoRef.current.pause();
              } catch (_) {}
            }
            setMobilePlayerOpen(false);
          }}
        >
          <div
            className="w-full max-w-md rounded-2xl hairline-border bg-white dark:bg-[#131317] p-4 shadow-2xl my-auto max-h-[92vh] overflow-y-auto"
            onClick={(e) => e.stopPropagation()}
          >
            {renderSidePlayerBody(selectedPost)}
          </div>
        </div>
      )}
    </Card>
  );
};
