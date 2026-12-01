import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { api } from '../api/client';
import { useAccount } from './AccountContext';
import { useAuth } from './AuthContext';

export interface TimezoneOption {
  id: string;
  label: string;
}

export interface FeatureMeta {
  key: string;
  label: string;
  description: string;
  category: string;
  default: boolean;
  enabled: boolean;
}

export interface WorkspaceContextType {
  timezone: string;
  timezones: TimezoneOption[];
  localNowIso: string | null;
  liveClock: string;
  setTimezone: (tz: string) => Promise<void>;
  features: Record<string, boolean>;
  featuresMeta: FeatureMeta[];
  toggleFeature: (key: string, enabled: boolean) => Promise<void>;
  updateFeatures: (updates: Record<string, boolean>) => Promise<void>;
  currency: string;
  currencySymbol: string;
  goalDailyGmv: number;
  goalMonthlyCommission: number;
  loading: boolean;
  refreshWorkspace: () => Promise<void>;
  formatInTimezone: (
    isoOrDate: string | Date | number | null | undefined,
    opts?: Intl.DateTimeFormatOptions
  ) => string;
}

const FALLBACK_TIMEZONES: TimezoneOption[] = [
  { id: 'Asia/Manila', label: 'Manila (PHT, UTC+8)' },
  { id: 'Asia/Singapore', label: 'Singapore (SGT, UTC+8)' },
  { id: 'Asia/Hong_Kong', label: 'Hong Kong (HKT, UTC+8)' },
  { id: 'Asia/Tokyo', label: 'Tokyo (JST, UTC+9)' },
  { id: 'Asia/Seoul', label: 'Seoul (KST, UTC+9)' },
  { id: 'Asia/Jakarta', label: 'Jakarta (WIB, UTC+7)' },
  { id: 'Asia/Bangkok', label: 'Bangkok (ICT, UTC+7)' },
  { id: 'Asia/Kolkata', label: 'India (IST, UTC+5:30)' },
  { id: 'Australia/Sydney', label: 'Sydney (AEST/AEDT)' },
  { id: 'UTC', label: 'Coordinated Universal Time (UTC)' },
  { id: 'Europe/London', label: 'London (GMT/BST)' },
  { id: 'Europe/Berlin', label: 'Berlin (CET/CEST)' },
  { id: 'America/New_York', label: 'New York (ET)' },
  { id: 'America/Chicago', label: 'Chicago (CT)' },
  { id: 'America/Los_Angeles', label: 'Los Angeles (PT)' },
];

export const DEFAULT_FEATURE_FLAGS: Record<string, boolean> = {
  feature_withdrawal_tracker: false,
  feature_telegram_exports: true,
  feature_yellow_basket_assist: true,
  feature_auto_edit_lead: true,
  feature_low_clip_alerts: false,
  feature_auto_backups: true,
  feature_goal_tracker: false,
  feature_google_sheets_sync: false,
};

const CURRENCY_SYMBOLS: Record<string, string> = {
  PHP: '₱',
  USD: '$',
  SGD: 'S$',
  MYR: 'RM',
  THB: '฿',
  IDR: 'Rp',
  VND: '₫',
  EUR: '€',
  GBP: '£',
  JPY: '¥',
};

function parseFlexibleDate(value: string | Date | number | null | undefined): Date | null {
  if (value === null || value === undefined || value === '') return null;
  if (value instanceof Date) {
    return Number.isNaN(value.getTime()) ? null : value;
  }
  if (typeof value === 'number') {
    const d = new Date(value);
    return Number.isNaN(d.getTime()) ? null : d;
  }
  const raw = String(value).trim();
  if (!raw) return null;
  // Backend often stores naive UTC ISO strings without trailing Z
  const hasTzSuffix = /([zZ]|[+-]\d{2}:?\d{2})$/.test(raw);
  const normalized = !hasTzSuffix && raw.includes('T') ? `${raw}Z` : raw;
  const parsed = new Date(normalized);
  if (!Number.isNaN(parsed.getTime())) return parsed;
  const fallback = new Date(raw);
  return Number.isNaN(fallback.getTime()) ? null : fallback;
}

function formatDateInTz(
  value: string | Date | number | null | undefined,
  timezone: string,
  opts?: Intl.DateTimeFormatOptions
): string {
  const date = parseFlexibleDate(value);
  if (!date) return '-';
  const formatOptions: Intl.DateTimeFormatOptions = opts ?? {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  };
  try {
    return new Intl.DateTimeFormat('en-US', {
      ...formatOptions,
      timeZone: timezone || 'Asia/Manila',
    }).format(date);
  } catch {
    try {
      return new Intl.DateTimeFormat('en-US', {
        ...formatOptions,
        timeZone: 'Asia/Manila',
      }).format(date);
    } catch {
      return date.toLocaleString();
    }
  }
}

function formatClockInTz(timezone: string): string {
  return formatDateInTz(new Date(), timezone, {
    hour: '2-digit',
    minute: '2-digit',
    hour12: true,
  });
}

const DEFAULT_WORKSPACE_CONTEXT: WorkspaceContextType = {
  timezone: 'Asia/Manila',
  timezones: FALLBACK_TIMEZONES,
  localNowIso: null,
  liveClock: formatClockInTz('Asia/Manila'),
  setTimezone: async () => {},
  features: { ...DEFAULT_FEATURE_FLAGS },
  featuresMeta: [],
  toggleFeature: async () => {},
  updateFeatures: async () => {},
  currency: 'PHP',
  currencySymbol: '₱',
  goalDailyGmv: 0,
  goalMonthlyCommission: 0,
  loading: false,
  refreshWorkspace: async () => {},
  formatInTimezone: (isoOrDate, opts) => formatDateInTz(isoOrDate, 'Asia/Manila', opts),
};

const WorkspaceContext = createContext<WorkspaceContextType>(DEFAULT_WORKSPACE_CONTEXT);

export const WorkspaceProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { activeAccountId } = useAccount();
  const { user } = useAuth();

  const [timezone, setTimezoneState] = useState<string>('Asia/Manila');
  const [timezones, setTimezones] = useState<TimezoneOption[]>(FALLBACK_TIMEZONES);
  const [localNowIso, setLocalNowIso] = useState<string | null>(null);
  const [liveClock, setLiveClock] = useState<string>(() => formatClockInTz('Asia/Manila'));
  const [features, setFeatures] = useState<Record<string, boolean>>({ ...DEFAULT_FEATURE_FLAGS });
  const [featuresMeta, setFeaturesMeta] = useState<FeatureMeta[]>([]);
  const [currency, setCurrency] = useState<string>('PHP');
  const [goalDailyGmv, setGoalDailyGmv] = useState<number>(0);
  const [goalMonthlyCommission, setGoalMonthlyCommission] = useState<number>(0);
  const [loading, setLoading] = useState<boolean>(false);

  const refreshWorkspace = useCallback(async () => {
    if (!user?.authenticated) {
      setTimezoneState('Asia/Manila');
      setFeatures({ ...DEFAULT_FEATURE_FLAGS });
      setFeaturesMeta([]);
      return;
    }
    setLoading(true);
    try {
      const [tzRes, featRes, settingsRes] = await Promise.allSettled([
        api.get<any>('/api/settings/timezones'),
        api.get<any>('/api/settings/features'),
        api.get<Array<{ key: string; value: string }>>('/api/settings'),
      ]);

      if (tzRes.status === 'fulfilled' && tzRes.value) {
        const data = tzRes.value;
        const resolvedTz = String(data.timezone || data.current_timezone || 'Asia/Manila').trim() || 'Asia/Manila';
        setTimezoneState(resolvedTz);
        setLiveClock(formatClockInTz(resolvedTz));
        if (Array.isArray(data.timezones) && data.timezones.length > 0) {
          setTimezones(data.timezones);
        }
        setLocalNowIso(data.local_now_iso || data.localNowIso || null);
      }

      if (featRes.status === 'fulfilled' && featRes.value) {
        const raw = featRes.value;
        const nextFlags: Record<string, boolean> = { ...DEFAULT_FEATURE_FLAGS };
        let nextMeta: FeatureMeta[] = [];

        if (Array.isArray(raw)) {
          nextMeta = raw;
        } else if (Array.isArray(raw.items)) {
          nextMeta = raw.items;
        } else if (Array.isArray(raw.definitions)) {
          nextMeta = raw.definitions;
        } else if (Array.isArray(raw.features)) {
          nextMeta = raw.features;
        }

        for (const item of nextMeta) {
          if (item && typeof item.key === 'string') {
            nextFlags[item.key] = Boolean(item.enabled ?? item.default);
          }
        }

        const flagObj =
          raw.features && !Array.isArray(raw.features) && typeof raw.features === 'object'
            ? raw.features
            : raw.flags && typeof raw.flags === 'object'
              ? raw.flags
              : null;

        if (flagObj) {
          for (const [k, v] of Object.entries(flagObj)) {
            nextFlags[k] = Boolean(v);
          }
          if (nextMeta.length > 0) {
            nextMeta = nextMeta.map((m) => ({
              ...m,
              enabled: m.key in nextFlags ? Boolean(nextFlags[m.key]) : Boolean(m.enabled),
            }));
          }
        }

        setFeatures(nextFlags);
        setFeaturesMeta(nextMeta);
      }

      if (settingsRes.status === 'fulfilled' && Array.isArray(settingsRes.value)) {
        const map = new Map<string, string>();
        for (const row of settingsRes.value) {
          if (row && typeof row.key === 'string') {
            map.set(row.key, String(row.value ?? ''));
          }
        }
        const cur = (map.get('DEFAULT_CURRENCY') || 'PHP').trim().toUpperCase() || 'PHP';
        setCurrency(cur);
        const dailyGoal = parseFloat(map.get('GOAL_DAILY_GMV') || '0');
        setGoalDailyGmv(Number.isFinite(dailyGoal) && dailyGoal > 0 ? dailyGoal : 0);
        const monthlyGoal = parseFloat(map.get('GOAL_MONTHLY_COMMISSION') || '0');
        setGoalMonthlyCommission(Number.isFinite(monthlyGoal) && monthlyGoal > 0 ? monthlyGoal : 0);
        const tzSetting = map.get('TIMEZONE');
        if (tzSetting && tzSetting.trim() && tzRes.status !== 'fulfilled') {
          setTimezoneState(tzSetting.trim());
          setLiveClock(formatClockInTz(tzSetting.trim()));
        }
      }
    } catch (err) {
      console.error('Failed to refresh workspace configuration', err);
    } finally {
      setLoading(false);
    }
  }, [user?.authenticated]);

  useEffect(() => {
    refreshWorkspace();
  }, [refreshWorkspace, activeAccountId]);

  useEffect(() => {
    setLiveClock(formatClockInTz(timezone));
    const timer = window.setInterval(() => {
      setLiveClock(formatClockInTz(timezone));
    }, 30_000);
    return () => window.clearInterval(timer);
  }, [timezone]);

  const setTimezone = useCallback(
    async (tz: string) => {
      const clean = tz.trim() || 'Asia/Manila';
      await api.put('/api/settings/TIMEZONE', {
        value: clean,
        is_secret: false,
        description: 'Workspace display & schedule timezone',
      });
      setTimezoneState(clean);
      setLiveClock(formatClockInTz(clean));
      await refreshWorkspace();
    },
    [refreshWorkspace]
  );

  const updateFeatures = useCallback(
    async (updates: Record<string, boolean>) => {
      if (!updates || Object.keys(updates).length === 0) return;
      try {
        await api.put('/api/settings/features', { features: updates });
      } catch {
        // Fallback for individual setting keys if bulk feature endpoint uses a different payload
        await Promise.all(
          Object.entries(updates).map(([key, val]) =>
            api.put(`/api/settings/${encodeURIComponent(key)}`, {
              value: val ? 'true' : 'false',
              is_secret: false,
            })
          )
        );
      }
      setFeatures((prev) => ({ ...prev, ...updates }));
      setFeaturesMeta((prev) =>
        prev.map((item) =>
          item.key in updates ? { ...item, enabled: Boolean(updates[item.key]) } : item
        )
      );
      await refreshWorkspace();
    },
    [refreshWorkspace]
  );

  const toggleFeature = useCallback(
    async (key: string, enabled: boolean) => {
      await updateFeatures({ [key]: enabled });
    },
    [updateFeatures]
  );

  const formatInTimezone = useCallback(
    (
      isoOrDate: string | Date | number | null | undefined,
      opts?: Intl.DateTimeFormatOptions
    ) => formatDateInTz(isoOrDate, timezone, opts),
    [timezone]
  );

  const currencySymbol = useMemo(
    () => CURRENCY_SYMBOLS[currency] || `${currency} `,
    [currency]
  );

  const value = useMemo<WorkspaceContextType>(
    () => ({
      timezone,
      timezones,
      localNowIso,
      liveClock,
      setTimezone,
      features,
      featuresMeta,
      toggleFeature,
      updateFeatures,
      currency,
      currencySymbol,
      goalDailyGmv,
      goalMonthlyCommission,
      loading,
      refreshWorkspace,
      formatInTimezone,
    }),
    [
      timezone,
      timezones,
      localNowIso,
      liveClock,
      setTimezone,
      features,
      featuresMeta,
      toggleFeature,
      updateFeatures,
      currency,
      currencySymbol,
      goalDailyGmv,
      goalMonthlyCommission,
      loading,
      refreshWorkspace,
      formatInTimezone,
    ]
  );

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
};

export const useWorkspace = (): WorkspaceContextType => useContext(WorkspaceContext);
