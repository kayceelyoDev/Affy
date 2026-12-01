import React from 'react';
import { Link } from 'react-router-dom';
import {
  RefreshCw,
  Send,
  Sliders,
  Clock,
  CheckCircle2,
  Radio,
  Layers,
} from 'lucide-react';
import {
  Badge,
  Button,
  FilterToolbar,
  Input,
  PageHeader,
  ErrorBanner,
} from '../ui';
import { ExportMenu } from '../ui/ExportMenu';
import { useAccount } from '../../context/AccountContext';
import { useWorkspace } from '../../context/WorkspaceContext';
import { PostPerformanceItem } from './PostPerformancePanel';

export type AnalyticsDateRange = 'today' | '7d' | '14d' | '30d' | '90d' | 'mtd' | 'all';

export interface AnalyticsOverview {
  account_id: number;
  provider?: 'buffer' | 'zernio';
  live_sync_supported?: boolean;
  timezone?: string;
  range?: string;
  start_date?: string | null;
  end_date?: string | null;
  total_views: number;
  total_reactions: number;
  total_comments: number;
  total_shares: number;
  avg_eng_rate: number;
  total_watch_time_min: number;
  avg_watch_time_sec: number;
  total_videos: number;
  total_orders: number;
  all_orders_count: number;
  settled_orders: number;
  unpaid_orders: number;
  cancelled_orders: number;
  shop_ads_orders: number;
  total_gmv: number;
  orders_per_1000_views: number | null;
  commission_per_video: number | null;
  cancel_rate_pct: number;
  cashflow: {
    settled: number;
    settling_soon: number;
    pending_raw: number;
    risk_adjusted_pending: number;
  };
  today_pulse?: {
    date: string;
    posts_published_today: number;
    todays_posts_views: number;
    all_posts_views_gained_today: number;
    orders_today: number;
    gmv_today: number;
    last_synced_at?: string | null;
  };
  freshness: {
    first_order_date: string | null;
    last_order_date: string | null;
    last_xlsx_at: string | null;
    last_screenshot_at: string | null;
    last_metrics_sync_at?: string | null;
    last_buffer_sync_at: string | null;
    pending_reviews: number;
  };
}

export interface AnalyticsTodayPost extends PostPerformanceItem {
  posted_time_local?: string;
  views_gained_today: number;
  publish_provider?: string;
  metric_source?: string | null;
  waiting_for_telemetry?: boolean;
}

export interface AnalyticsTodayPayload {
  account_id: number;
  date: string;
  yesterday_date: string;
  timezone: string;
  provider: 'buffer' | 'zernio';
  live_sync_supported: boolean;
  auto_sync_interval_minutes?: number | null;
  last_synced_at?: string | null;
  summary: {
    posts_published_today: number;
    todays_posts_views: number;
    all_posts_views_gained_today: number;
    likes_today: number;
    comments_today: number;
    shares_today: number;
    avg_eng_rate: number;
    orders_today: number;
    gmv_today: number;
    est_commission_today: number;
    yesterday_views_gained: number;
    views_delta_pct?: number | null;
  };
  todays_posts: AnalyticsTodayPost[];
  active_movers_today: AnalyticsTodayPost[];
}

export interface ScorecardItem {
  id: number;
  product_id: number;
  product_name: string;
  score: number;
  tier: string;
  trend: string;
  explanation?: string;
  components?: {
    weighted_commission: number;
    weighted_views: number;
    orders_total: number;
    videos_posted: number;
  };
}

export interface PointsLeaderboardProduct {
  product_id: number;
  product_name: string;
  points: number;
  raw_points: number;
  delta_7d: number;
  trend: string;
  tier: string;
  matured_posts: number;
  total_posts: number;
  total_views: number;
  total_orders: number;
  in_cooldown: boolean;
  cooldown_remaining_days: number;
  days_since_last_post: number | null;
}

export interface PointsHookRow {
  hook_style: string;
  decayed_points: number;
  raw_points: number;
  posts_count: number;
}

export interface PointsLeaderboardPayload {
  learning_mode: boolean;
  matured_posts_count: number;
  baselines: {
    median_views: number;
    median_orders: number;
  };
  products: PointsLeaderboardProduct[];
  hooks: PointsHookRow[];
}

export interface AccountOverviewCompareItem {
  id: number;
  slug: string;
  name: string;
  handle: string | null;
  color: string;
  is_default: boolean;
  products_count: number;
  posts_count: number;
  total_views: number;
  total_orders: number;
  settled_orders: number;
  total_gmv: number;
  settled_payout: number;
  est_commission: number;
}

interface AnalyticsPageShellProps {
  title: string;
  subtitle: string;
  icon: React.ReactNode;
  provider?: 'buffer' | 'zernio';
  lastSyncedAt?: string | null;
  syncing: boolean;
  onSync: () => void;
  loading?: boolean;
  onRefresh?: () => void;
  sendingTelegram?: boolean;
  onSendTelegramDigest?: () => void;
  autoRefreshSec?: number;
  onAutoRefreshSecChange?: (sec: number) => void;
  showDateControls?: boolean;
  dateRange?: AnalyticsDateRange;
  onDateRangeChange?: (r: AnalyticsDateRange) => void;
  customStartDate?: string;
  customEndDate?: string;
  onCustomStartDateChange?: (v: string) => void;
  onCustomEndDateChange?: (v: string) => void;
  extraFilters?: React.ReactNode;
  freshnessExtras?: React.ReactNode;
  error?: string | null;
  onDismissError?: () => void;
  onRetry?: () => void;
  infoMsg?: string | null;
  exportFilters?: Record<string, string | undefined>;
}

const DATE_RANGE_OPTIONS: { id: AnalyticsDateRange; label: string }[] = [
  { id: 'today', label: 'Today' },
  { id: '7d', label: '7D' },
  { id: '14d', label: '14D' },
  { id: '30d', label: '30D' },
  { id: '90d', label: '90D' },
  { id: 'mtd', label: 'MTD' },
  { id: 'all', label: 'All Time' },
];

export const AnalyticsPageShell: React.FC<AnalyticsPageShellProps> = ({
  title,
  subtitle,
  icon,
  provider,
  lastSyncedAt,
  syncing,
  onSync,
  loading = false,
  onRefresh,
  sendingTelegram = false,
  onSendTelegramDigest,
  autoRefreshSec,
  onAutoRefreshSecChange,
  showDateControls = true,
  dateRange = '7d',
  onDateRangeChange,
  customStartDate = '',
  customEndDate = '',
  onCustomStartDateChange,
  onCustomEndDateChange,
  extraFilters,
  freshnessExtras,
  error,
  onDismissError,
  onRetry,
  infoMsg,
  exportFilters,
}) => {
  const { activeAccount } = useAccount();
  const { timezone, formatInTimezone } = useWorkspace();

  const resolvedProvider = provider || (activeAccount?.publisher_provider === 'zernio' ? 'zernio' : 'buffer');
  const isZernio = resolvedProvider === 'zernio';
  const syncLabel = isZernio ? 'Sync Zernio Now' : 'Sync Buffer Now';

  return (
    <>
      <PageHeader
        title={title}
        subtitle={subtitle}
        icon={icon}
        badge={
          <div className="flex flex-wrap items-center gap-1.5">
            {activeAccount && (
              <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium bg-neutral-100 dark:bg-white/10 text-neutral-800 dark:text-neutral-200 border border-black/[0.06] dark:border-white/[0.08]">
                <span
                  className="w-2 h-2 rounded-full"
                  style={{ backgroundColor: activeAccount.color || '#0ea5e9' }}
                />
                {activeAccount.name}
              </span>
            )}
            <Badge variant={isZernio ? 'success' : 'secondary'} className="gap-1">
              {isZernio ? <Radio className="w-3 h-3" /> : <Layers className="w-3 h-3" />}
              {isZernio ? 'Zernio Live' : 'Buffer Insights'}
            </Badge>
          </div>
        }
        actions={
          <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto">
            <ExportMenu dataset="analytics" filters={exportFilters} />
            <Button
              variant="primary"
              size="sm"
              onClick={onSync}
              disabled={syncing}
              className="flex-1 sm:flex-initial"
              title={
                isZernio
                  ? 'Pull latest TikTok video views & engagement from Zernio immediately'
                  : 'Pull latest video metrics from Buffer'
              }
            >
              <RefreshCw className={`w-3.5 h-3.5 mr-1.5 ${syncing ? 'animate-spin' : ''}`} />
              {syncing ? 'Syncing...' : syncLabel}
            </Button>
            {onSendTelegramDigest && (
              <Button
                variant="secondary"
                size="sm"
                onClick={onSendTelegramDigest}
                disabled={sendingTelegram}
                className="flex-1 sm:flex-initial"
              >
                <Send className="w-3.5 h-3.5 mr-1.5" />
                {sendingTelegram ? 'Sending...' : 'Digest to TG'}
              </Button>
            )}
            {onRefresh && (
              <Button
                variant="secondary"
                size="sm"
                onClick={onRefresh}
                disabled={loading}
                className="flex-1 sm:flex-initial"
              >
                <RefreshCw className={`w-3.5 h-3.5 mr-1.5 ${loading ? 'animate-spin' : ''}`} />
                Refresh
              </Button>
            )}
            <Link
              to="/settings?tab=telegram"
              title="Configure Telegram analytics alerts"
              className="inline-flex items-center justify-center w-8 h-8 rounded-control hairline-border bg-white dark:bg-[#16161B] text-neutral-600 dark:text-neutral-300 hover:text-neutral-950 dark:hover:text-white"
            >
              <Sliders className="w-3.5 h-3.5" />
            </Link>
          </div>
        }
      />

      {/* Date Range & Live Auto-Refresh Controls */}
      {(showDateControls || onAutoRefreshSecChange || extraFilters) && (
        <FilterToolbar>
          <div className="flex flex-wrap items-center gap-2">
            {showDateControls && onDateRangeChange && (
              <>
                <div className="inline-flex items-center gap-1 p-1 rounded-xl bg-neutral-100/90 dark:bg-white/[0.05] hairline-border overflow-x-auto no-scrollbar max-w-full">
                  {DATE_RANGE_OPTIONS.map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => {
                        onCustomStartDateChange?.('');
                        onCustomEndDateChange?.('');
                        onDateRangeChange(opt.id);
                      }}
                      className={`px-2.5 py-1 rounded-lg text-xs font-medium whitespace-nowrap transition-standard cursor-pointer ${
                        dateRange === opt.id && !customStartDate && !customEndDate
                          ? 'bg-white dark:bg-white/15 text-neutral-950 dark:text-white shadow-sm font-semibold'
                          : 'text-neutral-500 hover:text-neutral-900 dark:hover:text-white'
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
                {onCustomStartDateChange && onCustomEndDateChange && (
                  <div className="flex items-center gap-1.5 text-xs">
                    <Input
                      type="date"
                      aria-label="Custom start date"
                      value={customStartDate}
                      onChange={(e) => onCustomStartDateChange(e.target.value)}
                      className="w-32 h-8 text-xs"
                    />
                    <span className="text-neutral-400">–</span>
                    <Input
                      type="date"
                      aria-label="Custom end date"
                      value={customEndDate}
                      onChange={(e) => onCustomEndDateChange(e.target.value)}
                      className="w-32 h-8 text-xs"
                    />
                  </div>
                )}
              </>
            )}
            {extraFilters}
          </div>

          {onAutoRefreshSecChange && (
            <div className="flex items-center gap-2 text-xs text-neutral-500">
              <span>Live Poll:</span>
              <select
                value={autoRefreshSec ?? 0}
                onChange={(e) => onAutoRefreshSecChange(Number(e.target.value))}
                className="h-8 rounded-xl hairline-border bg-white dark:bg-[#19191F] px-2.5 text-xs text-neutral-900 dark:text-white focus:outline-none"
                title="Automatically refresh dashboard & trigger Zernio view updates"
              >
                <option value={0}>Manual / Cron Only</option>
                <option value={300}>Every 5 min</option>
                <option value={900}>Every 15 min</option>
              </select>
            </div>
          )}
        </FilterToolbar>
      )}

      {/* Provider Telemetry Freshness Strip */}
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 px-3.5 py-2 rounded-xl bg-neutral-100/70 dark:bg-white/[0.03] hairline-border text-[11px] text-neutral-500">
        <span className="inline-flex items-center gap-1.5">
          <Clock className={`w-3.5 h-3.5 ${isZernio ? 'text-emerald-500' : 'text-sky-500'}`} />
          <span>{isZernio ? 'Zernio Video Sync:' : 'Buffer Video Sync:'}</span>
          <strong className="text-neutral-800 dark:text-neutral-200">
            {lastSyncedAt
              ? formatInTimezone(lastSyncedAt, {
                  month: 'short',
                  day: 'numeric',
                  hour: '2-digit',
                  minute: '2-digit',
                })
              : 'Not synced yet'}
          </strong>
        </span>
        <span>
          {isZernio
            ? 'Auto-syncs every 15m via Zernio cron · Fresh TikTok insights may take 24–48h to finalize'
            : 'Buffer posts sync daily at 08:30 (click Sync Buffer Now anytime)'}
        </span>
        <span className="text-neutral-400">Timezone: {timezone}</span>
        {freshnessExtras}
      </div>

      {error && (
        <ErrorBanner error={error} onRetry={onRetry} onDismiss={onDismissError} />
      )}

      {infoMsg && (
        <div className="p-3 rounded-card bg-emerald-500/10 border border-emerald-500/20 text-xs text-emerald-700 dark:text-emerald-300 flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{infoMsg}</span>
        </div>
      )}
    </>
  );
};
