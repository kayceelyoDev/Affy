import React, { useCallback, useEffect, useState } from 'react';
import { PlayCircle } from 'lucide-react';
import { PageContainer } from '../components/ui';
import {
  AnalyticsDateRange,
  AnalyticsPageShell,
} from '../components/analytics/AnalyticsPageShell';
import {
  PostPerformancePanel,
  PostPerformancePayload,
  PostSortKey,
} from '../components/analytics/PostPerformancePanel';
import { api } from '../api/client';
import { useAccount } from '../context/AccountContext';
import { useWorkspace } from '../context/WorkspaceContext';

export const AnalyticsVideosPage: React.FC = () => {
  const { activeAccountId, activeAccount } = useAccount();
  const { timezone } = useWorkspace();
  const activeProv = activeAccount?.publisher_provider === 'zernio' ? 'zernio' : 'buffer';

  const [dateRange, setDateRange] = useState<AnalyticsDateRange>('7d');
  const [customStartDate, setCustomStartDate] = useState('');
  const [customEndDate, setCustomEndDate] = useState('');
  const [sortBy, setSortBy] = useState<PostSortKey>('views');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');
  const [search, setSearch] = useState('');

  const [postPerf, setPostPerf] = useState<PostPerformancePayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [syncing, setSyncing] = useState(false);
  const [sendingTelegram, setSendingTelegram] = useState(false);
  const [autoRefreshSec, setAutoRefreshSec] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  const fetchPosts = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({
        range: dateRange,
        period: 'current',
        sort_by: sortBy,
        sort_dir: sortDir,
      });
      if (customStartDate) params.set('start_date', customStartDate);
      if (customEndDate) params.set('end_date', customEndDate);
      if (search.trim()) params.set('search', search.trim());
      const res = await api.get<PostPerformancePayload>(`/api/analytics/posts?${params.toString()}`);
      setPostPerf(res);
    } catch (err: any) {
      setError(err?.message || 'Failed to load video performance leaderboard.');
    } finally {
      setLoading(false);
    }
  }, [dateRange, customStartDate, customEndDate, sortBy, sortDir, search]);

  useEffect(() => {
    const t = window.setTimeout(() => {
      fetchPosts();
    }, search ? 220 : 0);
    return () => window.clearTimeout(t);
  }, [fetchPosts, activeAccountId, search]);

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
          setInfoMsg(res?.message || 'Video analytics synced cleanly.');
        }
        await fetchPosts();
      } catch (err: any) {
        if (!silent) setError(`Sync failed: ${err?.message || 'Unknown error'}`);
      } finally {
        setSyncing(false);
      }
    },
    [fetchPosts]
  );

  useEffect(() => {
    if (!autoRefreshSec || autoRefreshSec <= 0) return;
    const id = window.setInterval(() => {
      handleSync(true);
    }, autoRefreshSec * 1000);
    return () => window.clearInterval(id);
  }, [autoRefreshSec, handleSync]);

  const handleSendTelegram = async () => {
    setSendingTelegram(true);
    setError(null);
    setInfoMsg(null);
    try {
      const res = await api.post<{ message?: string }>('/api/analytics/telegram/send', {
        range: dateRange,
        mode: 'videos',
      });
      setInfoMsg(res?.message || 'Video leaderboard digest sent to Telegram.');
    } catch (err: any) {
      setError(`Telegram digest failed: ${err?.message || 'Unknown error'}`);
    } finally {
      setSendingTelegram(false);
    }
  };

  const handleSort = (key: PostSortKey) => {
    if (sortBy === key) {
      setSortDir((d) => (d === 'desc' ? 'asc' : 'desc'));
    } else {
      setSortBy(key);
      setSortDir('desc');
    }
  };

  return (
    <PageContainer>
      <AnalyticsPageShell
        title="Video Performance Leaderboard"
        subtitle={
          (postPerf?.provider || activeProv) === 'zernio'
            ? `Every TikTok post published via Zernio ranked by views, engagement, watch time, and attributed orders (${timezone}).`
            : `Every Buffer post ranked by views, engagement, watch time, and attributed orders (${timezone}).`
        }
        icon={<PlayCircle className="w-5 h-5 text-sky-500" />}
        provider={postPerf?.provider || activeProv}
        lastSyncedAt={postPerf?.last_metrics_sync_at}
        syncing={syncing}
        onSync={() => handleSync(false)}
        loading={loading}
        onRefresh={fetchPosts}
        sendingTelegram={sendingTelegram}
        onSendTelegramDigest={handleSendTelegram}
        autoRefreshSec={autoRefreshSec}
        onAutoRefreshSecChange={setAutoRefreshSec}
        dateRange={dateRange}
        onDateRangeChange={setDateRange}
        customStartDate={customStartDate}
        customEndDate={customEndDate}
        onCustomStartDateChange={setCustomStartDate}
        onCustomEndDateChange={setCustomEndDate}
        error={error}
        onDismissError={() => setError(null)}
        onRetry={fetchPosts}
        infoMsg={infoMsg}
        exportFilters={{
          range: dateRange,
          start_date: customStartDate || undefined,
          end_date: customEndDate || undefined,
        }}
      />

      <PostPerformancePanel
        data={postPerf}
        loading={loading}
        syncing={syncing}
        provider={postPerf?.provider || activeProv}
        sortBy={sortBy}
        sortDir={sortDir}
        search={search}
        onSortChange={handleSort}
        onSearchChange={setSearch}
        onSync={() => handleSync(false)}
      />
    </PageContainer>
  );
};
