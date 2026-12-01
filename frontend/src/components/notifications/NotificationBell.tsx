import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Bell,
  CheckCheck,
  AlertTriangle,
  CheckCircle2,
  Info,
  Clock,
  ExternalLink,
  RefreshCw,
} from 'lucide-react';
import { api } from '../../api/client';
import { cn } from '../ui';

export interface NotificationItem {
  id: number;
  level: 'info' | 'success' | 'warning' | 'error' | string;
  category: string;
  title: string;
  message: string;
  link?: string | null;
  is_read: boolean;
  created_at?: string | null;
}

export const NotificationBell: React.FC = () => {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [loading, setLoading] = useState(false);
  const [markingAll, setMarkingAll] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();

  const fetchNotifications = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data = await api.get<{ unread_count: number; items: NotificationItem[] }>(
        '/api/notifications?limit=25'
      );
      setItems(data.items || []);
      setUnreadCount(data.unread_count || 0);
      setError(null);
    } catch (err: any) {
      setError(err?.message || 'Failed to load notifications');
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchNotifications(false);
    const id = setInterval(() => fetchNotifications(true), 30000);
    return () => clearInterval(id);
  }, [fetchNotifications]);

  useEffect(() => {
    if (!open) return;
    const handleOutside = (e: MouseEvent) => {
      if (panelRef.current && !panelRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', handleOutside);
    return () => document.removeEventListener('mousedown', handleOutside);
  }, [open]);

  const handleMarkRead = async (item: NotificationItem) => {
    try {
      if (!item.is_read) {
        await api.post(`/api/notifications/${item.id}/read`, {});
        setItems((prev) => prev.map((n) => (n.id === item.id ? { ...n, is_read: true } : n)));
        setUnreadCount((c) => Math.max(0, c - 1));
      }
      if (item.link) {
        setOpen(false);
        navigate(item.link);
      }
    } catch (err: any) {
      setError(err?.message || 'Failed to mark notification read');
    }
  };

  const handleMarkAllRead = async () => {
    setMarkingAll(true);
    try {
      await api.post('/api/notifications/read-all', {});
      setItems((prev) => prev.map((n) => ({ ...n, is_read: true })));
      setUnreadCount(0);
      setError(null);
    } catch (err: any) {
      setError(err?.message || 'Failed to clear unread notifications');
    } finally {
      setMarkingAll(false);
    }
  };

  const renderLevelIcon = (level: string) => {
    switch (level) {
      case 'success':
        return <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0 mt-0.5" />;
      case 'warning':
        return <Clock className="w-4 h-4 text-amber-500 shrink-0 mt-0.5" />;
      case 'error':
        return <AlertTriangle className="w-4 h-4 text-rose-500 shrink-0 mt-0.5" />;
      default:
        return <Info className="w-4 h-4 text-sky-500 shrink-0 mt-0.5" />;
    }
  };

  return (
    <div className="relative" ref={panelRef}>
      <button
        type="button"
        onClick={() => {
          const next = !open;
          setOpen(next);
          if (next) fetchNotifications(false);
        }}
        className="relative p-1.5 rounded-xl text-neutral-500 hover:text-neutral-900 dark:hover:text-white hover:bg-black/[0.05] dark:hover:bg-white/[0.08] transition-standard cursor-pointer"
        aria-label="Notifications"
        title="Notifications & Upload Reminders"
      >
        <Bell size={16} />
        {unreadCount > 0 && (
          <span className="absolute -top-0.5 -right-0.5 min-w-[16px] h-4 px-1 rounded-full bg-rose-500 text-white text-[10px] font-semibold flex items-center justify-center tabular-nums leading-none">
            {unreadCount > 99 ? '99+' : unreadCount}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 mt-2 w-80 sm:w-96 rounded-2xl bg-white dark:bg-[#16161B] border border-black/[0.08] dark:border-white/[0.1] shadow-2xl overflow-hidden z-50">
          <div className="flex items-center justify-between px-4 py-3 border-b border-black/[0.06] dark:border-white/[0.08]">
            <div>
              <div className="text-xs font-semibold text-neutral-900 dark:text-neutral-100">
                Notifications & Reminders
              </div>
              <div className="text-[11px] text-neutral-500">
                {unreadCount > 0 ? `${unreadCount} unread` : 'All caught up'}
              </div>
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => fetchNotifications(false)}
                disabled={loading}
                className="p-1.5 rounded-lg text-neutral-400 hover:text-neutral-800 dark:hover:text-white hover:bg-black/[0.04] dark:hover:bg-white/[0.06] cursor-pointer"
                title="Refresh notifications"
              >
                <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
              </button>
              {unreadCount > 0 && (
                <button
                  type="button"
                  onClick={handleMarkAllRead}
                  disabled={markingAll}
                  className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-medium text-sky-600 dark:text-sky-400 hover:bg-sky-500/10 cursor-pointer disabled:opacity-50"
                >
                  <CheckCheck size={12} />
                  {markingAll ? 'Marking...' : 'Mark all read'}
                </button>
              )}
            </div>
          </div>

          {error && (
            <div className="px-4 py-2.5 bg-rose-500/10 border-b border-rose-500/20 text-[11px] text-rose-600 dark:text-rose-400 flex items-center justify-between gap-2">
              <span className="truncate">{error}</span>
              <button
                type="button"
                onClick={() => fetchNotifications(false)}
                className="underline font-medium shrink-0 cursor-pointer"
              >
                Retry
              </button>
            </div>
          )}

          <div className="max-h-96 overflow-y-auto divide-y divide-black/[0.05] dark:divide-white/[0.06]">
            {loading && items.length === 0 ? (
              <div className="py-8 text-center text-xs text-neutral-400">Loading alerts...</div>
            ) : items.length === 0 ? (
              <div className="py-8 px-4 text-center text-xs text-neutral-500">
                No notifications yet. Nightly 11:55 PM screenshot reminders, Monday 00:00 XLSX reminders, and cron job alerts appear here.
              </div>
            ) : (
              items.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => handleMarkRead(item)}
                  className={cn(
                    'w-full text-left px-4 py-3 flex items-start gap-2.5 transition-standard cursor-pointer hover:bg-black/[0.03] dark:hover:bg-white/[0.04]',
                    !item.is_read && 'bg-sky-500/[0.04] dark:bg-sky-500/[0.06]'
                  )}
                >
                  {renderLevelIcon(item.level)}
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className={cn(
                          'text-xs font-medium truncate',
                          item.is_read
                            ? 'text-neutral-700 dark:text-neutral-300'
                            : 'text-neutral-950 dark:text-white font-semibold'
                        )}
                      >
                        {item.title}
                      </span>
                      {!item.is_read && (
                        <span className="w-1.5 h-1.5 rounded-full bg-sky-500 shrink-0" />
                      )}
                    </div>
                    <p className="text-[11px] text-neutral-500 dark:text-neutral-400 mt-0.5 line-clamp-2">
                      {item.message}
                    </p>
                    <div className="flex items-center justify-between mt-1.5 text-[10px] text-neutral-400">
                      <span>{item.category}</span>
                      <span className="flex items-center gap-1 tabular-nums">
                        {item.created_at
                          ? new Date(item.created_at).toLocaleString([], {
                              month: 'short',
                              day: 'numeric',
                              hour: '2-digit',
                              minute: '2-digit',
                            })
                          : ''}
                        {item.link && <ExternalLink size={10} />}
                      </span>
                    </div>
                  </div>
                </button>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
};
