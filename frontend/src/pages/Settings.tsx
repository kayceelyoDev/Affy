import React, { useState, useEffect } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Card, Button, Input, Badge, PageHeader, PageContainer, Switch, ConfirmDialog } from '../components/ui';
import { api } from '../api/client';
import { useAccount, AccountItem } from '../context/AccountContext';
import { useWorkspace } from '../context/WorkspaceContext';
import { GoogleDriveCredentialModal } from '../components/credentials/GoogleDriveCredentialModal';
import { ServiceCredentialModal, SupportedCredService } from '../components/credentials/ServiceCredentialModal';
import { MigrateAccountDataModal } from '../components/accounts/MigrateAccountDataModal';
import {
  Key,
  Shield,
  Globe,
  Sliders,
  AlertTriangle,
  CheckCircle2,
  XCircle,
  RefreshCw,
  Lock,
  Users,
  GitMerge,
  Plus,
  Unlink,
  Trash2,
  Edit3,
  Link2,
  ShieldCheck,
  Send,
  BarChart3,
  FolderSync,
  Download,
  Clock,
  X,
  Archive,
  Database,
  RotateCcw,
} from 'lucide-react';

interface SettingItem {
  key: string;
  value: string;
  is_secret: boolean;
  description?: string;
  service?: string | null;
  is_linked?: boolean;
  source_account_id?: number | null;
  source_account_name?: string | null;
}

const VALID_TABS = ['vault', 'features', 'accounts', 'telegram', 'regional', 'scoring', 'rules', 'security'] as const;
type SettingsTab = (typeof VALID_TABS)[number];

interface BackupItem {
  id: number;
  label: string;
  scope: string;
  size_bytes: number;
  summary?: Record<string, number>;
  created_by?: string | null;
  created_at?: string | null;
}

const RESET_SCOPE_OPTIONS = [
  { id: 'posts_renders', label: 'Posts & Render Jobs', desc: 'Clears video posts, daily post metrics, and FFmpeg render queue files' },
  { id: 'plans', label: 'Daily Planner & Slots', desc: 'Clears generated plans and slot allocations' },
  { id: 'orders', label: 'Orders & Daily Sales', desc: 'Clears imported TikTok affiliate orders and daily sales rollups' },
  { id: 'analytics', label: 'Scorecards & Point Events', desc: 'Clears Sunday scorecard snapshots and point ledger events' },
  { id: 'notifications', label: 'Notifications', desc: 'Clears workspace alert history' },
  { id: 'withdrawals', label: 'Withdrawal Ledger', desc: 'Clears payout & withdrawal records (keep unchecked to preserve payouts)' },
] as const;

export const SettingsPage: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const {
    accounts,
    activeAccount,
    activeAccountId,
    switchAccount,
    refreshAccounts,
    setCreateModalOpen,
    openMergeModal,
  } = useAccount();
  const {
    timezone: workspaceTz,
    timezones: workspaceTimezones,
    featuresMeta,
    toggleFeature,
    refreshWorkspace,
  } = useWorkspace();

  const [activeTab, setActiveTab] = useState<SettingsTab>(() => {
    const t = searchParams.get('tab');
    return VALID_TABS.includes(t as SettingsTab) ? (t as SettingsTab) : 'vault';
  });
  const [settings, setSettings] = useState<SettingItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [successBanner, setSuccessBanner] = useState<string | null>(null);

  // Account editing state
  const [editingAccountId, setEditingAccountId] = useState<number | null>(null);
  const [editAccountName, setEditAccountName] = useState('');
  const [editAccountHandle, setEditAccountHandle] = useState('');
  const [editAccountNotes, setEditAccountNotes] = useState('');
  const [accountActionBusy, setAccountActionBusy] = useState(false);

  // Test connection states
  const [testStatus, setTestStatus] = useState<Record<string, { loading: boolean; ok?: boolean; message?: string }>>({});

  // Secret edit modals (n8n style) & account migration
  const [editingService, setEditingService] = useState<SupportedCredService | null>(null);
  const [gdriveModalOpen, setGdriveModalOpen] = useState(false);
  const [migrateModal, setMigrateModal] = useState<{ open: boolean; tab: 'share' | 'export' | 'import'; targetId?: number }>({
    open: false,
    tab: 'share',
  });
  const [publisherProvider, setPublisherProvider] = useState<'buffer' | 'zernio'>('buffer');
  const [plannerSlotTimes, setPlannerSlotTimes] = useState<string[]>(['09:00', '11:00', '14:00', '16:00', '19:00', '21:00']);
  const [newSlotTimeInput, setNewSlotTimeInput] = useState('12:00');

  // Password change
  const [oldPassword, setOldPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [passwordLoading, setPasswordLoading] = useState(false);

  // Form states for non-secret settings
  const [timezone, setTimezone] = useState('Asia/Manila');
  const [currency, setCurrency] = useState('PHP');
  const [scoringProfile, setScoringProfile] = useState('v2');
  const [dailyQuota, setDailyQuota] = useState('6');
  const [defaultRenderStyle, setDefaultRenderStyle] = useState('random');
  const [styleOptions, setStyleOptions] = useState<Array<{ id: string; name: string; description?: string }>>([]);
  const [bannedClaims, setBannedClaims] = useState('cure, guaranteed, 100% legit, fda approved, approved ng dti');
  const [enableTikTokAudio, setEnableTikTokAudio] = useState(false);

  // Telegram Analytics toggles
  const [tgAnalyticsCommandsEnabled, setTgAnalyticsCommandsEnabled] = useState(true);
  const [tgAnalyticsAutoUpdate, setTgAnalyticsAutoUpdate] = useState(false);

  // Optional feature inline config + Safe Data Reset & Backups state
  const [sheetsSpreadsheetId, setSheetsSpreadsheetId] = useState('');
  const [goalDailyGmvInput, setGoalDailyGmvInput] = useState('5000');
  const [goalMonthlyCommInput, setGoalMonthlyCommInput] = useState('15000');
  const [resetScopes, setResetScopes] = useState<string[]>(['posts_renders', 'plans']);
  const [backupBeforeReset, setBackupBeforeReset] = useState(true);
  const [resetPreview, setResetPreview] = useState<{ counts: Record<string, number>; total_records: number; scopes: string[] } | null>(null);
  const [previewingReset, setPreviewingReset] = useState(false);
  const [resetConfirmOpen, setResetConfirmOpen] = useState(false);
  const [resetBusy, setResetBusy] = useState(false);
  const [backups, setBackups] = useState<BackupItem[]>([]);
  const [loadingBackups, setLoadingBackups] = useState(false);
  const [creatingBackup, setCreatingBackup] = useState(false);
  const [restoreConfirmBackupId, setRestoreConfirmBackupId] = useState<number | null>(null);
  const [restoringBackup, setRestoringBackup] = useState(false);
  const [clearServiceConfirm, setClearServiceConfirm] = useState<{ apiSvc: string; label: string } | null>(null);
  const [deleteAccountConfirm, setDeleteAccountConfirm] = useState<AccountItem | null>(null);
  const [dialogBusy, setDialogBusy] = useState(false);
  const [tgAnalyticsRange, setTgAnalyticsRange] = useState('7d');
  const [sendingTgDigest, setSendingTgDigest] = useState(false);

  // Points-Based Planner configurable rules
  const [plannerSlotsPerDay, setPlannerSlotsPerDay] = useState('6');
  const [plannerDiscoveryMin, setPlannerDiscoveryMin] = useState('2');
  const [plannerDiscoveryMax, setPlannerDiscoveryMax] = useState('3');
  const [plannerDecayHalfLife, setPlannerDecayHalfLife] = useState('14');
  const [plannerMaturityHours, setPlannerMaturityHours] = useState('48');
  const [plannerCooldownDays, setPlannerCooldownDays] = useState('10');
  const [plannerWinnerThreshold, setPlannerWinnerThreshold] = useState('6.0');
  const [savingPlannerCfg, setSavingPlannerCfg] = useState(false);

  useEffect(() => {
    const urlTab = searchParams.get('tab');
    if (urlTab && VALID_TABS.includes(urlTab as SettingsTab) && urlTab !== activeTab) {
      setActiveTab(urlTab as SettingsTab);
    }
  }, [searchParams]);

  useEffect(() => {
    fetchSettings();
    fetchBackups();
    const onCredsUpdated = () => {
      fetchSettings();
      refreshAccounts();
    };
    window.addEventListener('account:credentials-updated', onCredsUpdated);
    return () => window.removeEventListener('account:credentials-updated', onCredsUpdated);
  }, [activeAccountId]);

  useEffect(() => {
    api.get<Array<{ id: string; name: string; description?: string }>>('/api/styles')
      .then((res) => setStyleOptions(res))
      .catch((e: any) => {
        setErrorBanner((prev) => prev || `Could not load style options: ${e?.message || 'Unknown error'}`);
      });
  }, []);

  const fetchSettings = async () => {
    setLoading(true);
    try {
      const items = await api.get<SettingItem[]>('/api/settings');
      setSettings(items);

      // Hydrate forms
      const tz = items.find((i) => i.key === 'TIMEZONE');
      if (tz) setTimezone(tz.value);

      const curr = items.find((i) => i.key === 'CURRENCY');
      if (curr) setCurrency(curr.value);

      const sp = items.find((i) => i.key === 'SCORING_PROFILE');
      if (sp) setScoringProfile(sp.value);

      const dq = items.find((i) => i.key === 'DAILY_QUOTA');
      if (dq) setDailyQuota(dq.value);

      const drs = items.find((i) => i.key === 'DEFAULT_RENDER_STYLE');
      if (drs) setDefaultRenderStyle(drs.value);

      const bc = items.find((i) => i.key === 'BANNED_CLAIMS');
      if (bc) setBannedClaims(bc.value);

      const tta = items.find((i) => i.key === 'ENABLE_TIKTOK_AUDIO');
      if (tta) setEnableTikTokAudio(tta.value === 'true');
      else setEnableTikTokAudio(false);

      const tgCmd = items.find((i) => i.key === 'TELEGRAM_ANALYTICS_COMMANDS_ENABLED');
      setTgAnalyticsCommandsEnabled(tgCmd ? tgCmd.value !== 'false' : true);

      const tgAuto = items.find((i) => i.key === 'TELEGRAM_ANALYTICS_AUTO_UPDATE');
      setTgAnalyticsAutoUpdate(tgAuto ? tgAuto.value === 'true' : false);

      const tgRng = items.find((i) => i.key === 'TELEGRAM_ANALYTICS_REPORT_RANGE');
      setTgAnalyticsRange(tgRng?.value || '7d');

      const findVal = (k: string, def: string) => items.find((i) => i.key === k)?.value || def;
      const rawProv = (findVal('PUBLISHER_PROVIDER', activeAccount?.publisher_provider || 'buffer')).toLowerCase();
      setPublisherProvider(rawProv === 'zernio' ? 'zernio' : 'buffer');

      const rawTimes = findVal('PLANNER_SLOT_TIMES', '');
      if (rawTimes) {
        try {
          const parsed = rawTimes.startsWith('[') ? JSON.parse(rawTimes) : rawTimes.split(',').map((t) => t.trim());
          if (Array.isArray(parsed) && parsed.length > 0) {
            setPlannerSlotTimes(parsed.filter((t: any) => typeof t === 'string' && /^\d{2}:\d{2}$/.test(t)));
          }
        } catch {
          setPlannerSlotTimes(['09:00', '11:00', '14:00', '16:00', '19:00', '21:00']);
        }
      } else {
        setPlannerSlotTimes(['09:00', '11:00', '14:00', '16:00', '19:00', '21:00']);
      }

      setPlannerSlotsPerDay(findVal('PLANNER_SLOTS_PER_DAY', '6'));
      setPlannerDiscoveryMin(findVal('PLANNER_DISCOVERY_MIN', '2'));
      setPlannerDiscoveryMax(findVal('PLANNER_DISCOVERY_MAX', '3'));
      setPlannerDecayHalfLife(findVal('PLANNER_DECAY_HALF_LIFE_DAYS', '14'));
      setPlannerMaturityHours(findVal('PLANNER_MATURITY_HOURS', '48'));
      setPlannerCooldownDays(findVal('PLANNER_COOLDOWN_DAYS', '10'));
      setPlannerWinnerThreshold(findVal('PLANNER_WINNER_THRESHOLD', '6.0'));
      setSheetsSpreadsheetId(findVal('GOOGLE_SHEETS_SPREADSHEET_ID', ''));
      setGoalDailyGmvInput(findVal('GOAL_DAILY_GMV', '5000'));
      setGoalMonthlyCommInput(findVal('GOAL_MONTHLY_COMMISSION', '15000'));
    } catch (e: any) {
      setErrorBanner('Failed to load settings: ' + e.message);
    } finally {
      setLoading(false);
    }
  };

  const fetchBackups = async () => {
    setLoadingBackups(true);
    try {
      const res = await api.get<{ backups: BackupItem[] }>('/api/settings/backups');
      setBackups(res?.backups || []);
    } catch {
      /* non-fatal */
    } finally {
      setLoadingBackups(false);
    }
  };

  const handleCreateBackupSnapshot = async () => {
    setCreatingBackup(true);
    setErrorBanner(null);
    try {
      const res = await api.post<{ backup: BackupItem }>('/api/settings/backups', {});
      setSuccessBanner(`Backup snapshot #${res.backup.id} created (${res.backup.label}).`);
      await fetchBackups();
    } catch (e: any) {
      setErrorBanner('Backup creation failed: ' + (e?.message || 'Unknown error'));
    } finally {
      setCreatingBackup(false);
    }
  };

  const handlePreviewResetImpact = async () => {
    if (resetScopes.length === 0) {
      setErrorBanner('Select at least one data scope to reset.');
      return;
    }
    setPreviewingReset(true);
    setErrorBanner(null);
    try {
      const res = await api.post<{ counts: Record<string, number>; total_records: number; scopes: string[] }>(
        '/api/settings/reset-data',
        { scopes: resetScopes, dry_run: true, create_backup: backupBeforeReset }
      );
      setResetPreview(res);
    } catch (e: any) {
      setErrorBanner('Reset impact preview failed: ' + (e?.message || 'Unknown error'));
    } finally {
      setPreviewingReset(false);
    }
  };

  const confirmAndRunReset = async () => {
    setResetBusy(true);
    setErrorBanner(null);
    try {
      const res = await api.post<{ message?: string }>('/api/settings/reset-data', {
        scopes: resetScopes,
        dry_run: false,
        create_backup: backupBeforeReset,
      });
      setSuccessBanner(res.message || 'Selected workspace data reset cleanly.');
      setResetConfirmOpen(false);
      setResetPreview(null);
      await fetchBackups();
    } catch (e: any) {
      setErrorBanner('Reset failed: ' + (e?.message || 'Unknown error'));
    } finally {
      setResetBusy(false);
    }
  };

  const confirmAndRestoreBackup = async () => {
    if (!restoreConfirmBackupId) return;
    setRestoringBackup(true);
    setErrorBanner(null);
    try {
      const res = await api.post<{ restored?: Record<string, number> }>(
        `/api/settings/backups/${restoreConfirmBackupId}/restore`,
        {}
      );
      const total = Object.values(res.restored || {}).reduce((acc, v) => acc + Number(v || 0), 0);
      setSuccessBanner(`Restored ${total} missing record(s) from snapshot #${restoreConfirmBackupId}.`);
      setRestoreConfirmBackupId(null);
      await fetchSettings();
    } catch (e: any) {
      setErrorBanner('Restore failed: ' + (e?.message || 'Unknown error'));
    } finally {
      setRestoringBackup(false);
    }
  };

  const handleSaveSetting = async (key: string, value: string, isSecret = false) => {
    setErrorBanner(null);
    setSuccessBanner(null);
    try {
      await api.put(`/api/settings/${key}`, { value, is_secret: isSecret });
      setSuccessBanner(`Setting "${key}" saved successfully.`);
      await fetchSettings();
      if (['TIMEZONE', 'CURRENCY', 'GOAL_DAILY_GMV', 'GOAL_MONTHLY_COMMISSION'].includes(key)) {
        await refreshWorkspace();
      }
    } catch (e: any) {
      setErrorBanner(`Error updating ${key}: ` + e.message);
    }
  };

  const handleTestConnection = async (service: string) => {
    setTestStatus((prev) => ({ ...prev, [service]: { loading: true } }));
    try {
      const res = await api.post(`/api/settings/test/${service}`);
      setTestStatus((prev) => ({
        ...prev,
        [service]: { loading: false, ok: res.ok, message: res.message },
      }));
    } catch (e: any) {
      setTestStatus((prev) => ({
        ...prev,
        [service]: { loading: false, ok: false, message: e.message },
      }));
    }
  };

  const handleTelegramTestPing = async () => {
    setTestStatus((prev) => ({ ...prev, telegram: { loading: true } }));
    try {
      const res = await api.post<any>('/api/settings/telegram/test-message', {});
      setTestStatus((prev) => ({
        ...prev,
        telegram: { loading: false, ok: true, message: res.message || 'Test ping delivered to Telegram!' },
      }));
    } catch (e: any) {
      setTestStatus((prev) => ({
        ...prev,
        telegram: { loading: false, ok: false, message: e.message },
      }));
    }
  };

  const handleTelegramDetectChat = async () => {
    setTestStatus((prev) => ({ ...prev, telegram: { loading: true } }));
    try {
      const res = await api.post<any>('/api/settings/telegram/detect-chat', {});
      const chats = res.chats || [];
      setTestStatus((prev) => ({
        ...prev,
        telegram: {
          loading: false,
          ok: Boolean(res.ok),
          message:
            chats.length > 0
              ? `Found ${chats.length} chat(s): ${chats.map((c: any) => c.chat_id).join(', ')}${res.auto_saved ? ' (saved!)' : ''}`
              : res.error || 'No recent chats found. Send /start to your bot in Telegram first.',
        },
      }));
      if (res.auto_saved) fetchSettings();
    } catch (e: any) {
      setTestStatus((prev) => ({
        ...prev,
        telegram: { loading: false, ok: false, message: e.message },
      }));
    }
  };

  const handleDiagnoseBuffer = async () => {
    setTestStatus((prev) => ({ ...prev, buffer: { loading: true } }));
    try {
      const res = await api.post<any>('/api/settings/buffer/diagnose', {});
      const warnings = (res.warnings || []).join(' • ');
      setTestStatus((prev) => ({
        ...prev,
        buffer: {
          loading: false,
          ok: Boolean(res.ok),
          message: res.ok
            ? `Buffer OK: ${res.channels?.length ?? 0} channel(s), insightsRead=${res.insights_read ? 'yes' : 'no/restricted'}${warnings ? ` — ${warnings}` : ''}`
            : res.error || 'Buffer diagnosis failed',
        },
      }));
    } catch (e: any) {
      setTestStatus((prev) => ({
        ...prev,
        buffer: { loading: false, ok: false, message: e.message },
      }));
    }
  };

  const handleDiagnoseZernio = async () => {
    setTestStatus((prev) => ({ ...prev, zernio: { loading: true } }));
    try {
      const res = await api.post<any>('/api/settings/zernio/diagnose', {});
      const warnings = (res.warnings || []).join(' • ');
      setTestStatus((prev) => ({
        ...prev,
        zernio: {
          loading: false,
          ok: Boolean(res.ok),
          message: res.ok
            ? `Zernio OK: ${res.tiktok_accounts?.length ?? 0} TikTok account(s), analytics=${res.analytics_readable ? 'ready' : 'limited'}${warnings ? ` — ${warnings}` : ''}`
            : res.error || 'Zernio diagnosis failed',
        },
      }));
    } catch (e: any) {
      setTestStatus((prev) => ({
        ...prev,
        zernio: { loading: false, ok: false, message: e.message },
      }));
    }
  };

  const handleSwitchPublisherProvider = async (nextProv: 'buffer' | 'zernio') => {
    setPublisherProvider(nextProv);
    setErrorBanner(null);
    setSuccessBanner(null);
    try {
      await api.put('/api/settings/PUBLISHER_PROVIDER', { value: nextProv, is_secret: false });
      await Promise.all([fetchSettings(), refreshAccounts()]);
      setSuccessBanner(
        nextProv === 'zernio'
          ? 'Switched active publisher to Zernio (In-App Scheduling, No Buffer/Cloudinary required).'
          : 'Switched active publisher to Buffer Queue (Classic).'
      );
    } catch (e: any) {
      setErrorBanner('Failed to update publisher mode: ' + e.message);
    }
  };

  const savePlannerSlotTimes = async (nextTimes: string[]) => {
    const cleaned = Array.from(new Set(nextTimes.filter((t) => /^\d{2}:\d{2}$/.test(t)))).sort().slice(0, 15);
    setPlannerSlotTimes(cleaned);
    await handleSaveSetting('PLANNER_SLOT_TIMES', JSON.stringify(cleaned));
    if (cleaned.length > 0) {
      setPlannerSlotsPerDay(String(cleaned.length));
      await api.put('/api/settings/PLANNER_SLOTS_PER_DAY', { value: String(cleaned.length), is_secret: false });
    }
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setPasswordLoading(true);
    setErrorBanner(null);
    setSuccessBanner(null);
    try {
      await api.post('/api/auth/change-password', {
        old_password: oldPassword,
        new_password: newPassword,
      });
      setSuccessBanner('Admin master password updated successfully.');
      setOldPassword('');
      setNewPassword('');
    } catch (e: any) {
      setErrorBanner('Failed to change password: ' + e.message);
    } finally {
      setPasswordLoading(false);
    }
  };

  const getSecretValue = (key: string) => {
    const s = settings.find((i) => i.key === key && i.is_secret);
    return s?.value || 'Not configured';
  };

  const getSettingValue = (key: string) => {
    return settings.find((i) => i.key === key && !i.is_secret)?.value || '';
  };

  const isServiceConfigured = (id: string) => {
    if (id === 'CLOUDINARY_URL') {
      const hasCloudAndPreset = Boolean(
        getSettingValue('CLOUDINARY_CLOUD_NAME') && getSettingValue('CLOUDINARY_UPLOAD_PRESET')
      );
      return Boolean(
        settings.find((i) => i.key === 'CLOUDINARY_URL' && i.is_secret)?.value ||
          (settings.find((i) => i.key === 'CLOUDINARY_API_KEY' && i.is_secret)?.value &&
            settings.find((i) => i.key === 'CLOUDINARY_API_SECRET' && i.is_secret)?.value) ||
          hasCloudAndPreset
      );
    }
    return Boolean(settings.find((i) => i.key === id && i.is_secret)?.value);
  };

  const getCloudinaryDisplay = () => {
    const cn = getSettingValue('CLOUDINARY_CLOUD_NAME');
    const preset = getSettingValue('CLOUDINARY_UPLOAD_PRESET');
    const urlMask = settings.find((i) => i.key === 'CLOUDINARY_URL' && i.is_secret)?.value;
    const keyMask = settings.find((i) => i.key === 'CLOUDINARY_API_KEY' && i.is_secret)?.value;
    if (cn) {
      const parts = [`Cloud: ${cn}`];
      if (keyMask || urlMask) parts.push(`Key: ${keyMask || urlMask}`);
      if (preset) parts.push(`Preset: ${preset}`);
      return parts.join(' | ');
    }
    return urlMask || keyMask || 'Not configured';
  };

  const toApiService = (svc: string) => (svc === 'drive' ? 'google_drive' : svc);

  const credStatusMap = new Map(
    (activeAccount?.credentials_status || []).map((c) => [c.service, c])
  );

  const handleDetachService = async (apiSvc: string, label: string) => {
    setErrorBanner(null);
    setSuccessBanner(null);
    try {
      await api.post(`/api/accounts/${activeAccountId}/credentials/${apiSvc}/unlink`, {
        keep_copy: true,
      });
      await Promise.all([fetchSettings(), refreshAccounts()]);
      setSuccessBanner(
        `Detached ${label} onto ${activeAccount?.name || `Account #${activeAccountId}`}'s own copy.`
      );
    } catch (e: any) {
      setErrorBanner(`Failed to detach ${label}: ` + e.message);
    }
  };

  const handleClearService = (apiSvc: string, label: string) => {
    setClearServiceConfirm({ apiSvc, label });
  };

  const confirmAndClearService = async () => {
    if (!clearServiceConfirm) return;
    setDialogBusy(true);
    setErrorBanner(null);
    setSuccessBanner(null);
    try {
      await api.delete(`/api/accounts/${activeAccountId}/credentials/${clearServiceConfirm.apiSvc}`);
      await Promise.all([fetchSettings(), refreshAccounts()]);
      setSuccessBanner(`Cleared ${clearServiceConfirm.label} credentials for this account only.`);
      setClearServiceConfirm(null);
    } catch (e: any) {
      setErrorBanner(`Failed to clear ${clearServiceConfirm.label}: ` + e.message);
    } finally {
      setDialogBusy(false);
    }
  };

  const handleStartEditAccount = (acc: AccountItem) => {
    setEditingAccountId(acc.id);
    setEditAccountName(acc.name);
    setEditAccountHandle(acc.handle || '');
    setEditAccountNotes(acc.notes || '');
  };

  const handleSaveAccountEdit = async (accId: number) => {
    if (!editAccountName.trim()) {
      setErrorBanner('Account name cannot be empty.');
      return;
    }
    setAccountActionBusy(true);
    setErrorBanner(null);
    try {
      await api.patch(`/api/accounts/${accId}`, {
        name: editAccountName.trim(),
        handle: editAccountHandle.trim() || null,
        notes: editAccountNotes.trim() || null,
      });
      setEditingAccountId(null);
      await refreshAccounts();
      setSuccessBanner('Account updated successfully.');
    } catch (e: any) {
      setErrorBanner('Failed to update account: ' + e.message);
    } finally {
      setAccountActionBusy(false);
    }
  };

  const handleDeleteAccount = (acc: AccountItem) => {
    if (acc.is_default || acc.id === 1) return;
    setDeleteAccountConfirm(acc);
  };

  const confirmAndDeleteAccount = async () => {
    const acc = deleteAccountConfirm;
    if (!acc || acc.is_default || acc.id === 1) return;
    setAccountActionBusy(true);
    setErrorBanner(null);
    try {
      await api.delete(`/api/accounts/${acc.id}`);
      if (acc.id === activeAccountId) {
        switchAccount(1);
      }
      await refreshAccounts();
      setSuccessBanner(`Deleted account "${acc.name}".`);
      setDeleteAccountConfirm(null);
    } catch (e: any) {
      setErrorBanner('Failed to delete account: ' + e.message);
    } finally {
      setAccountActionBusy(false);
    }
  };

  const settingsGroups: {
    group: string;
    items: { id: SettingsTab; label: string; icon: any; desc?: string }[];
  }[] = [
    {
      group: 'Integrations',
      items: [
        { id: 'vault', label: 'Secrets Vault & APIs', icon: Key },
        { id: 'telegram', label: 'Telegram & Analytics', icon: Send },
      ],
    },
    {
      group: 'Workspace',
      items: [
        { id: 'accounts', label: `Accounts (${accounts.length || 1})`, icon: Users },
        { id: 'features', label: 'Optional Features', icon: Sliders },
        { id: 'regional', label: 'Regional & Localization', icon: Globe },
      ],
    },
    {
      group: 'Planner & Engine',
      items: [
        { id: 'scoring', label: 'Points & Scoring', icon: Sliders },
        { id: 'rules', label: 'Publishing & Audio Safety', icon: Shield },
      ],
    },
    {
      group: 'Security',
      items: [{ id: 'security', label: 'Admin Security', icon: Lock }],
    },
  ];

  const allSettingsTabs = settingsGroups.flatMap((g) => g.items);

  const handleSelectSettingsTab = (tabId: SettingsTab) => {
    setActiveTab(tabId);
    setSearchParams(tabId === 'vault' ? {} : { tab: tabId });
  };

  return (
    <PageContainer size="wide">
      {/* Page Header */}
      <PageHeader
        title="Settings & Secrets Vault"
        subtitle="AES-256-GCM encrypted credentials, multi-account credential merging, and regional engine parameters."
        icon={<Sliders className="w-5 h-5 text-sky-500" />}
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
      />

      {/* Notifications */}
      {errorBanner && (
        <div className="rounded-card border border-red-500/25 bg-red-500/10 p-4 text-xs text-red-600 dark:text-red-400 flex items-center justify-between">
          <span>{errorBanner}</span>
          <button onClick={() => setErrorBanner(null)} className="text-xs underline ml-2">Dismiss</button>
        </div>
      )}
      {successBanner && (
        <div className="rounded-card border border-emerald-500/25 bg-emerald-500/10 p-4 text-xs text-emerald-600 dark:text-emerald-400 flex items-center justify-between">
          <span>{successBanner}</span>
          <button onClick={() => setSuccessBanner(null)} className="text-xs underline ml-2">Dismiss</button>
        </div>
      )}

      {/* Mobile / Tablet Scrollable Settings Pill Nav */}
      <div className="flex lg:hidden items-center gap-1.5 overflow-x-auto no-scrollbar p-1 rounded-xl bg-neutral-100/85 dark:bg-white/[0.05] hairline-border">
        {allSettingsTabs.map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              onClick={() => handleSelectSettingsTab(tab.id)}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium whitespace-nowrap transition-standard cursor-pointer ${
                active
                  ? 'bg-white text-neutral-950 shadow-sm dark:bg-white/15 dark:text-white font-semibold'
                  : 'text-neutral-500 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white'
              }`}
            >
              <Icon className="w-3.5 h-3.5 shrink-0" />
              {tab.label}
            </button>
          );
        })}
      </div>

      {/* 2-Column Grouped SaaS Settings Layout */}
      <div className="flex flex-col lg:flex-row gap-6 items-start">
        {/* Desktop Left Categorized Navigation */}
        <aside className="hidden lg:block w-60 shrink-0 sticky top-20 space-y-5 rounded-card bg-white dark:bg-[#131317] hairline-border p-3.5">
          {settingsGroups.map((grp) => (
            <div key={grp.group} className="space-y-1">
              <p className="px-2.5 text-[10px] font-semibold uppercase tracking-[0.08em] text-neutral-400 dark:text-neutral-500">
                {grp.group}
              </p>
              <div className="space-y-0.5">
                {grp.items.map((tab) => {
                  const Icon = tab.icon;
                  const active = activeTab === tab.id;
                  return (
                    <button
                      key={tab.id}
                      onClick={() => handleSelectSettingsTab(tab.id)}
                      className={`w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-xs font-medium text-left transition-standard cursor-pointer ${
                        active
                          ? 'bg-sky-500/10 text-sky-600 dark:text-sky-400 font-semibold border border-sky-500/20'
                          : 'text-neutral-600 dark:text-neutral-400 hover:bg-neutral-100/80 dark:hover:bg-white/[0.05] hover:text-neutral-900 dark:hover:text-white border border-transparent'
                      }`}
                    >
                      <Icon className={`w-3.5 h-3.5 shrink-0 ${active ? 'text-sky-500' : 'text-neutral-400'}`} />
                      <span className="truncate">{tab.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </aside>

        {/* Right Active Pane */}
        <div className="flex-1 min-w-0 w-full space-y-5">
      {loading ? (
        <div className="flex items-center justify-center p-12 text-neutral-400 text-xs rounded-card bg-white dark:bg-[#131317] hairline-border">
          <RefreshCw className="w-4 h-4 animate-spin mr-2" />
          Loading configuration...
        </div>
      ) : (
        <>
          {/* Tab: Workspaces & Accounts */}
          {activeTab === 'accounts' && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-sm font-semibold text-neutral-900 dark:text-white">
                    Multi-Account Workspaces
                  </h2>
                  <p className="text-xs text-neutral-500 dark:text-neutral-400 mt-0.5">
                    Each account has separate products, clips, orders, analytics, schedules, and credentials — with 1-click Copy or Link credential merging.
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => setMigrateModal({ open: true, tab: 'export', targetId: activeAccountId })}
                  >
                    <Download className="w-3.5 h-3.5" />
                    Export / Import
                  </Button>
                  {accounts.length > 1 && (
                    <>
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => setMigrateModal({ open: true, tab: 'share', targetId: activeAccountId })}
                      >
                        <FolderSync className="w-3.5 h-3.5" />
                        Migrate Data
                      </Button>
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => openMergeModal(activeAccountId)}
                      >
                        <GitMerge className="w-3.5 h-3.5" />
                        Merge Credentials
                      </Button>
                    </>
                  )}
                  <Button
                    variant="primary"
                    size="sm"
                    onClick={() => setCreateModalOpen(true)}
                  >
                    <Plus className="w-3.5 h-3.5" />
                    New Account
                  </Button>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-4">
                {accounts.map((acc) => {
                  const isCurrent = acc.id === activeAccountId;
                  const isEditing = editingAccountId === acc.id;
                  return (
                    <Card
                      key={acc.id}
                      className={`p-4 space-y-3 ${
                        isCurrent ? 'ring-2 ring-sky-500/40' : ''
                      }`}
                    >
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="flex items-start gap-3 min-w-0">
                          <span
                            className="w-3.5 h-3.5 rounded-full mt-1 shrink-0"
                            style={{ backgroundColor: acc.color || '#0ea5e9' }}
                          />
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <h3 className="text-sm font-semibold text-neutral-950 dark:text-white">
                                #{acc.id} {acc.name}
                              </h3>
                              <Badge variant={acc.publisher_provider === 'zernio' ? 'success' : 'neutral'}>
                                {acc.publisher_provider === 'zernio' ? 'Zernio (No Buffer)' : 'Buffer'}
                              </Badge>
                              {acc.is_default && <Badge variant="neutral">Main Account</Badge>}
                              {isCurrent && <Badge variant="info">Active Workspace</Badge>}
                            </div>
                            <div className="text-xs text-neutral-500 dark:text-neutral-400 mt-0.5">
                              {acc.handle || `@${acc.slug}`}
                              {acc.notes ? ` • ${acc.notes}` : ''}
                            </div>
                          </div>
                        </div>

                        <div className="flex flex-wrap items-center gap-1.5">
                          {!isCurrent && (
                            <Button
                              variant="primary"
                              size="sm"
                              onClick={() => switchAccount(acc.id)}
                            >
                              Switch Here
                            </Button>
                          )}
                          <Button
                            variant="secondary"
                            size="sm"
                            onClick={() => setMigrateModal({ open: true, tab: 'share', targetId: acc.id })}
                          >
                            <FolderSync className="w-3.5 h-3.5" />
                            Share / Export
                          </Button>
                          <Button
                            variant="secondary"
                            size="sm"
                            onClick={() => openMergeModal(acc.id)}
                          >
                            <GitMerge className="w-3.5 h-3.5" />
                            Merge Creds
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() =>
                              isEditing ? setEditingAccountId(null) : handleStartEditAccount(acc)
                            }
                          >
                            <Edit3 className="w-3.5 h-3.5" />
                            {isEditing ? 'Cancel' : 'Edit'}
                          </Button>
                          {!acc.is_default && acc.id !== 1 && (
                            <Button
                              variant="ghost"
                              size="sm"
                              disabled={accountActionBusy}
                              onClick={() => handleDeleteAccount(acc)}
                              className="text-rose-500 hover:text-rose-600"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                              Delete
                            </Button>
                          )}
                        </div>
                      </div>

                      {isEditing && (
                        <div className="p-3 rounded-xl bg-neutral-50 dark:bg-black/25 hairline-border grid grid-cols-1 sm:grid-cols-3 gap-2.5 items-end">
                          <div>
                            <label className="block text-[11px] font-medium text-neutral-500 mb-1">Name</label>
                            <Input
                              value={editAccountName}
                              onChange={(e) => setEditAccountName(e.target.value)}
                            />
                          </div>
                          <div>
                            <label className="block text-[11px] font-medium text-neutral-500 mb-1">Handle</label>
                            <Input
                              value={editAccountHandle}
                              onChange={(e) => setEditAccountHandle(e.target.value)}
                              placeholder="@handle"
                            />
                          </div>
                          <div className="flex items-center gap-2">
                            <div className="flex-1">
                              <label className="block text-[11px] font-medium text-neutral-500 mb-1">Notes</label>
                              <Input
                                value={editAccountNotes}
                                onChange={(e) => setEditAccountNotes(e.target.value)}
                                placeholder="Optional notes"
                              />
                            </div>
                            <Button
                              size="sm"
                              disabled={accountActionBusy}
                              onClick={() => handleSaveAccountEdit(acc.id)}
                            >
                              Save
                            </Button>
                          </div>
                        </div>
                      )}

                      {/* Stats Strip */}
                      <div className="grid grid-cols-3 sm:grid-cols-6 gap-2 text-center">
                        {[
                          { label: 'Products', val: acc.stats.products_count },
                          { label: 'Clips', val: acc.stats.clips_count },
                          { label: 'Orders', val: acc.stats.orders_count },
                          { label: 'GMV', val: `₱${Number(acc.stats.total_gmv || 0).toLocaleString()}` },
                          { label: 'Posts', val: acc.stats.posts_count },
                          { label: 'Schedules', val: acc.stats.schedules_enabled },
                        ].map((st) => (
                          <div
                            key={st.label}
                            className="px-2 py-1.5 rounded-lg bg-neutral-50/90 dark:bg-white/[0.03] hairline-border"
                          >
                            <div className="text-[10px] text-neutral-500">{st.label}</div>
                            <div className="text-xs font-semibold text-neutral-900 dark:text-white tabular-nums">
                              {st.val}
                            </div>
                          </div>
                        ))}
                      </div>

                      {/* 6-Service Credential Matrix */}
                      <div className="grid grid-cols-1 sm:grid-cols-3 lg:grid-cols-6 gap-2">
                        {acc.credentials_status.map((cs) => (
                          <div
                            key={cs.service}
                            className="p-2 rounded-xl hairline-border bg-white/70 dark:bg-[#181820] flex flex-col justify-between gap-1"
                          >
                            <div className="flex items-center justify-between gap-1">
                              <span className="text-[11px] font-medium text-neutral-800 dark:text-neutral-200 truncate">
                                {cs.label}
                              </span>
                            </div>
                            <div>
                              <span
                                className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium ${
                                  cs.ownership === 'linked'
                                    ? 'bg-violet-500/15 text-violet-600 dark:text-violet-300'
                                    : cs.configured
                                    ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400'
                                    : 'bg-neutral-100 dark:bg-white/10 text-neutral-500'
                                }`}
                              >
                                {cs.ownership === 'linked' ? (
                                  <>
                                    <Link2 className="w-2.5 h-2.5" />
                                    Linked: {cs.linked_from_account_name || `#${cs.linked_from_account_id}`}
                                  </>
                                ) : cs.configured ? (
                                  'Own Creds'
                                ) : (
                                  'Not Set'
                                )}
                              </span>
                            </div>
                          </div>
                        ))}
                      </div>
                    </Card>
                  );
                })}
              </div>
            </div>
          )}

          {/* Tab: Secrets Vault */}
      {activeTab === 'vault' && (
        <div className="space-y-4">
          <div className="p-3.5 rounded-card hairline-border bg-sky-50/60 dark:bg-sky-500/[0.06] flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-start gap-2.5">
              <ShieldCheck className="w-4 h-4 text-sky-500 shrink-0 mt-0.5" />
              <div className="text-xs">
                <div className="font-semibold text-neutral-900 dark:text-white flex items-center gap-2">
                  <span>Editing Credentials for:</span>
                  <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-white dark:bg-white/10 border border-black/[0.08] dark:border-white/[0.1]">
                    <span
                      className="w-2 h-2 rounded-full"
                      style={{ backgroundColor: activeAccount?.color || '#0ea5e9' }}
                    />
                    {activeAccount?.name || `Account #${activeAccountId}`}
                  </span>
                </div>
                <p className="text-[11px] text-neutral-600 dark:text-neutral-300 mt-0.5">
                  Editing any service below updates <strong>only this account</strong>. Linked services automatically detach into an independent override on save without changing other accounts.
                </p>
              </div>
            </div>
            {accounts.length > 1 && (
              <Button
                variant="secondary"
                size="sm"
                onClick={() => openMergeModal(activeAccountId)}
              >
                <GitMerge className="w-3.5 h-3.5" />
                Merge from Other Account
              </Button>
            )}
          </div>

          <p className="text-xs text-neutral-400">
            All credentials are encrypted at rest with hardware-backed AES-256-GCM. Raw plaintext keys are never returned by the API.
          </p>

          {/* Active Publisher Mode Selector */}
          <Card className="p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-neutral-900 dark:text-white">
                  Active Publisher Mode for {activeAccount?.name || `Account #${activeAccountId}`}
                </h3>
                <p className="text-xs text-neutral-500 mt-0.5">
                  Choose whether this account schedules posts via Buffer (existing setup) or directly via Zernio using flexible in-app scheduling.
                </p>
              </div>
              <Badge variant={publisherProvider === 'zernio' ? 'success' : 'neutral'}>
                {publisherProvider === 'zernio' ? 'Zernio Active (No Buffer)' : 'Buffer Active'}
              </Badge>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <button
                type="button"
                onClick={() => handleSwitchPublisherProvider('zernio')}
                className={`p-3 rounded-xl border text-left cursor-pointer transition-all ${
                  publisherProvider === 'zernio'
                    ? 'border-emerald-500 bg-emerald-500/10'
                    : 'border-black/[0.08] dark:border-white/[0.08] opacity-75 hover:opacity-100'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-neutral-900 dark:text-white">
                    Zernio Direct Publisher (No Buffer)
                  </span>
                  {publisherProvider === 'zernio' && <Badge variant="success">Active</Badge>}
                </div>
                <p className="text-[11px] text-neutral-500 mt-1">
                  All scheduling works inside Autopilot. Posts directly &amp; publicly to TikTok with zero Buffer or Cloudinary needed.
                </p>
              </button>

              <button
                type="button"
                onClick={() => handleSwitchPublisherProvider('buffer')}
                className={`p-3 rounded-xl border text-left cursor-pointer transition-all ${
                  publisherProvider === 'buffer'
                    ? 'border-sky-500 bg-sky-500/10'
                    : 'border-black/[0.08] dark:border-white/[0.08] opacity-75 hover:opacity-100'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-neutral-900 dark:text-white">
                    Buffer Publisher (Existing Setup)
                  </span>
                  {publisherProvider === 'buffer' && <Badge variant="info">Active</Badge>}
                </div>
                <p className="text-[11px] text-neutral-500 mt-1">
                  Uses your Buffer Access Token, Buffer Queue / Exact timing, and Cloudinary MediaHost config.
                </p>
              </button>
            </div>
          </Card>

          {[
            {
              id: 'BUFFER_ACCESS_TOKEN',
              label: 'Buffer Access Token',
              service: 'buffer' as const,
              desc: 'GraphQL API token & TikTok channel ID for scheduled post publishing.',
              meta: getSettingValue('BUFFER_CHANNEL_ID') ? `Channel: ${getSettingValue('BUFFER_CHANNEL_ID')}` : null,
              optionalNote: publisherProvider === 'zernio' ? 'Optional while Zernio is active' : null,
            },
            {
              id: 'ZERNIO_API_KEY',
              label: 'Zernio Direct Publisher API Key',
              service: 'zernio' as const,
              desc: 'Direct TikTok publishing, presigned video upload (no Cloudinary) & free analytics.',
              meta: getSettingValue('ZERNIO_ACCOUNT_NAME')
                ? `TikTok: ${getSettingValue('ZERNIO_ACCOUNT_NAME')} (${getSettingValue('ZERNIO_DISPATCH_MODE') || 'app_schedule'})`
                : getSettingValue('ZERNIO_ACCOUNT_ID')
                ? `Account: ${getSettingValue('ZERNIO_ACCOUNT_ID')}`
                : null,
              optionalNote: publisherProvider === 'buffer' ? 'Optional while Buffer is active' : null,
            },
            {
              id: 'GEMINI_API_KEY',
              label: 'Google Gemini API Key',
              service: 'gemini' as const,
              desc: 'Gemini vision & text model for OCR, transcripts, and Taglish SEO hooks.',
              meta: `Model: ${getSettingValue('ai_vision_model') || getSettingValue('GEMINI_MODEL') || 'gemini-3.5-flash-lite'}`,
            },
            {
              id: 'TELEGRAM_BOT_TOKEN',
              label: 'Telegram Bot Token',
              service: 'telegram' as const,
              desc: 'Token from @BotFather & allowed chat IDs for alerts and media intake.',
              meta: getSettingValue('TELEGRAM_ALLOWED_CHAT_IDS')
                ? `Chat IDs: ${getSettingValue('TELEGRAM_ALLOWED_CHAT_IDS')}`
                : 'Auto-detect via /start or Configure',
            },
            {
              id: 'GOOGLE_DRIVE_SERVICE_ACCOUNT',
              label: 'Google Drive Service Account / OAuth',
              service: 'drive' as const,
              desc: 'Google Drive credentials & Folder ID for 5-minute clip footage syncing.',
              meta: getSettingValue('GOOGLE_DRIVE_FOLDER_ID')
                ? `Folder ID: ${getSettingValue('GOOGLE_DRIVE_FOLDER_ID')}`
                : null,
            },
            {
              id: 'CLOUDINARY_URL',
              label: 'Cloudinary / MediaHost Provider',
              service: 'cloudinary' as const,
              desc: 'Cloud Name, API Key & API Secret (or CLOUDINARY_URL) hosting rendered MP4 files.',
              meta: `Provider: ${getSettingValue('MEDIA_HOST_PROVIDER') || 'cloudinary'}`,
              optionalNote: publisherProvider === 'zernio' ? 'Not needed for Zernio' : null,
            },
          ].map((sec) => {
            const status = testStatus[sec.service];
            const apiSvc = toApiService(sec.service);
            const svcOwnership = credStatusMap.get(apiSvc);
            const isLinked = svcOwnership?.ownership === 'linked';
            const configured = isServiceConfigured(sec.id) || Boolean(svcOwnership?.configured);
            const displayVal = sec.id === 'CLOUDINARY_URL' ? getCloudinaryDisplay() : getSecretValue(sec.id);
            return (
              <Card key={sec.id} className="p-4 space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-sm font-medium text-neutral-900 dark:text-white">{sec.label}</h3>
                      {isLinked ? (
                        <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded-full bg-violet-500/15 text-violet-600 dark:text-violet-300 border border-violet-500/30">
                          <Link2 className="w-2.5 h-2.5" />
                          Linked to {svcOwnership?.linked_from_account_name || `Account #${svcOwnership?.linked_from_account_id}`}
                        </span>
                      ) : (
                        <span
                          className={`text-[10px] font-semibold px-2 py-0.5 rounded-full ${
                            configured
                              ? 'bg-emerald-500/15 text-emerald-500 dark:text-emerald-400 border border-emerald-500/30'
                              : 'bg-amber-500/15 text-amber-500 dark:text-amber-400 border border-amber-500/30'
                          }`}
                        >
                          {configured ? 'Own Credential' : 'Not Set'}
                        </span>
                      )}
                      {(sec as any).optionalNote && (
                        <span className="text-[10px] px-2 py-0.5 rounded-full bg-neutral-100 dark:bg-white/[0.06] text-neutral-500">
                          {(sec as any).optionalNote}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-neutral-500 mt-0.5">{sec.desc}</p>
                    {sec.meta && (
                      <p className="text-[11px] font-mono text-neutral-400 mt-0.5">{sec.meta}</p>
                    )}
                  </div>
                  <Badge variant="neutral">AES-256-GCM</Badge>
                </div>

                <div className="flex flex-wrap sm:flex-nowrap items-center gap-2.5">
                  <div className="flex-1 min-w-[200px] font-mono text-xs px-3 py-2 rounded-xl bg-neutral-100/80 dark:bg-[#19191F] hairline-border select-none truncate">
                    {displayVal}
                  </div>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => {
                      if (sec.service === 'drive') {
                        setGdriveModalOpen(true);
                      } else {
                        setEditingService(sec.service);
                      }
                    }}
                  >
                    {isLinked ? 'Override for This Account' : 'Configure (n8n style)'}
                  </Button>
                  {isLinked && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => handleDetachService(apiSvc, sec.label)}
                      title="Make an independent copy of this linked credential for this account"
                    >
                      <Unlink className="w-3.5 h-3.5" />
                      Detach Copy
                    </Button>
                  )}
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={status?.loading}
                    onClick={() => handleTestConnection(sec.service)}
                    className="flex items-center gap-1.5"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${status?.loading ? 'animate-spin' : ''}`} />
                    Test Connection
                  </Button>
                  {configured && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => handleClearService(apiSvc, sec.label)}
                      className="text-rose-500 hover:text-rose-600"
                      title="Clear this service's credentials for the active account only"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </Button>
                  )}
                  {sec.service === 'telegram' && (
                    <>
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={status?.loading}
                        onClick={handleTelegramDetectChat}
                      >
                        Detect Chat ID
                      </Button>
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={status?.loading}
                        onClick={handleTelegramTestPing}
                      >
                        Send Test Ping
                      </Button>
                    </>
                  )}
                  {sec.service === 'buffer' && (
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={status?.loading}
                      onClick={handleDiagnoseBuffer}
                    >
                      Diagnose Metrics
                    </Button>
                  )}
                  {sec.service === 'zernio' && (
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={status?.loading}
                      onClick={handleDiagnoseZernio}
                    >
                      Diagnose Zernio
                    </Button>
                  )}
                </div>

                {status && (
                  <div
                    className={`rounded-xl p-2.5 text-xs flex items-center gap-2 ${
                      status.ok
                        ? 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400'
                        : 'bg-red-500/10 text-red-600 dark:text-red-400'
                    }`}
                  >
                    {status.ok ? <CheckCircle2 className="w-4 h-4 shrink-0" /> : <XCircle className="w-4 h-4 shrink-0" />}
                    <span>{status.message}</span>
                  </div>
                )}
              </Card>
            );
          })}
        </div>
      )}

      {/* Tab: Telegram & Analytics */}
      {activeTab === 'telegram' && (
        <Card className="p-6 space-y-6">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-neutral-900 dark:text-white flex items-center gap-2">
                <BarChart3 className="w-4 h-4 text-sky-500" />
                Telegram Analytics Queries & Auto-Updates
              </h3>
              <p className="text-xs text-neutral-500 mt-0.5">
                Control whether your Telegram bot answers analytics requests on demand and whether it automatically sends a digest after daily Buffer syncs.
              </p>
            </div>
            <Button
              variant="secondary"
              size="sm"
              disabled={sendingTgDigest}
              onClick={async () => {
                setSendingTgDigest(true);
                setErrorBanner(null);
                setSuccessBanner(null);
                try {
                  const res = await api.post<any>('/api/analytics/telegram/send', {
                    range: tgAnalyticsRange,
                    mode: 'overview',
                  });
                  setSuccessBanner(res.message || 'Analytics digest sent to Telegram!');
                } catch (e: any) {
                  setErrorBanner('Failed to send Telegram digest: ' + (e?.message || 'Unknown error'));
                } finally {
                  setSendingTgDigest(false);
                }
              }}
            >
              <Send className="w-3.5 h-3.5" />
              {sendingTgDigest ? 'Sending...' : 'Send Analytics Digest Now'}
            </Button>
          </div>

          <div className="space-y-4">
            <div className="flex items-center justify-between gap-4 p-4 rounded-xl bg-neutral-50/80 dark:bg-[#19191F] hairline-border">
              <div className="space-y-1">
                <div className="text-xs font-semibold text-neutral-900 dark:text-white">
                  Allow On-Demand Analytics Requests in Telegram
                </div>
                <p className="text-[11px] text-neutral-500 leading-relaxed">
                  When enabled, you can use <code>/analytics</code>, <code>/views</code>, or ask naturally in Telegram (e.g. &ldquo;how are my views for the past 7 days?&rdquo;) to receive live Buffer video views, engagement, and sales data.
                </p>
              </div>
              <Switch
                checked={tgAnalyticsCommandsEnabled}
                onChange={(checked) => {
                  setTgAnalyticsCommandsEnabled(checked);
                  handleSaveSetting('TELEGRAM_ANALYTICS_COMMANDS_ENABLED', checked ? 'true' : 'false');
                }}
                label="Allow On-Demand Analytics Requests in Telegram"
              />
            </div>

            <div className="flex items-center justify-between gap-4 p-4 rounded-xl bg-neutral-50/80 dark:bg-[#19191F] hairline-border">
              <div className="space-y-1">
                <div className="text-xs font-semibold text-neutral-900 dark:text-white">
                  Automatic Daily Analytics Updates to Telegram
                </div>
                <p className="text-[11px] text-neutral-500 leading-relaxed">
                  Automatically sends a Buffer video views + affiliate sales summary to your configured Telegram chat right after the daily 3:00 AM Buffer metrics sync completes.
                </p>
              </div>
              <Switch
                checked={tgAnalyticsAutoUpdate}
                onChange={(checked) => {
                  setTgAnalyticsAutoUpdate(checked);
                  handleSaveSetting('TELEGRAM_ANALYTICS_AUTO_UPDATE', checked ? 'true' : 'false');
                }}
                label="Automatic Daily Analytics Updates to Telegram"
              />
            </div>

            <div className="p-4 rounded-xl bg-neutral-50/80 dark:bg-[#19191F] hairline-border space-y-2">
              <label className="text-xs font-semibold text-neutral-900 dark:text-white block">
                Default Telegram Analytics Window
              </label>
              <p className="text-[11px] text-neutral-500">
                Date range used for automatic daily digests and when running <code>/analytics</code> or <code>/views</code> without a range argument.
              </p>
              <select
                value={tgAnalyticsRange}
                onChange={(e) => {
                  setTgAnalyticsRange(e.target.value);
                  handleSaveSetting('TELEGRAM_ANALYTICS_REPORT_RANGE', e.target.value);
                }}
                className="w-full sm:w-72 text-xs rounded-xl hairline-border bg-white dark:bg-[#131317] p-2.5 text-neutral-900 dark:text-white focus:outline-none"
              >
                <option value="7d">Last 7 Days (Recommended)</option>
                <option value="14d">Last 14 Days</option>
                <option value="30d">Last 30 Days</option>
                <option value="mtd">Month to Date</option>
                <option value="all">All Time</option>
              </select>
            </div>

            <div className="p-4 rounded-xl bg-sky-500/[0.06] dark:bg-sky-500/10 border border-sky-500/20 space-y-2 text-xs">
              <div className="font-semibold text-sky-700 dark:text-sky-300">
                Telegram Bot Analytics Commands Reference
              </div>
              <ul className="space-y-1 text-[11.5px] text-neutral-600 dark:text-neutral-300 list-disc pl-4">
                <li><code>/analytics</code> or <code>/analytics 30d</code> — Full views, reactions, watch time, GMV &amp; top videos</li>
                <li><code>/views</code> or <code>/views 7d</code> — Ranked top 10 videos leaderboard from Buffer</li>
                <li>Natural language — e.g. <em>&ldquo;show my video views for the past 7 days&rdquo;</em> or <em>&ldquo;top videos this month&rdquo;</em></li>
              </ul>
            </div>
          </div>
        </Card>
      )}

      {/* Tab: Optional Features */}
      {activeTab === 'features' && (
        <div className="space-y-4">
          <Card className="p-6 space-y-5">
            <div>
              <h3 className="text-sm font-semibold text-neutral-950 dark:text-white">
                Optional Modules &amp; Toggles
              </h3>
              <p className="text-xs text-neutral-500 dark:text-neutral-400 mt-0.5">
                Turn optional workspace capabilities on or off per account. Disabling a module hides extra clutter without deleting stored records.
              </p>
            </div>

            {Array.from(new Set(featuresMeta.map((f) => f.category))).map((cat) => (
              <div key={cat} className="space-y-2.5">
                <div className="text-[10px] font-semibold uppercase tracking-wider text-neutral-400">{cat}</div>
                <div className="divide-y divide-black/[0.06] dark:divide-white/[0.06] rounded-xl hairline-border bg-neutral-50/60 dark:bg-white/[0.02]">
                  {featuresMeta
                    .filter((f) => f.category === cat)
                    .map((feat) => (
                      <div key={feat.key} className="p-4 flex items-center justify-between gap-4">
                        <div className="min-w-0 space-y-0.5">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="text-xs font-semibold text-neutral-900 dark:text-neutral-100">
                              {feat.label}
                            </span>
                            <Badge variant="outline">Optional</Badge>
                          </div>
                          <p className="text-[11px] text-neutral-500 dark:text-neutral-400 leading-relaxed">
                            {feat.description}
                          </p>
                        </div>
                        <Switch
                          checked={Boolean(feat.enabled)}
                          onChange={(checked) => toggleFeature(feat.key, checked)}
                          label={feat.label}
                        />
                      </div>
                    ))}
                </div>
              </div>
            ))}

            {featuresMeta.some((f) => f.key === 'feature_google_sheets_sync' && f.enabled) && (
              <div className="p-4 rounded-xl bg-emerald-500/5 border border-emerald-500/20 space-y-2">
                <label className="text-xs font-semibold text-neutral-900 dark:text-white">
                  Default Google Sheets Spreadsheet ID
                </label>
                <p className="text-[11px] text-neutral-500">
                  Target spreadsheet ID from docs.google.com/spreadsheets/d/<b>SPREADSHEET_ID</b>/edit. Uses your connected Google Drive Service Account.
                </p>
                <div className="flex flex-col sm:flex-row gap-2">
                  <Input
                    value={sheetsSpreadsheetId}
                    onChange={(e) => setSheetsSpreadsheetId(e.target.value)}
                    placeholder="Paste Spreadsheet ID..."
                    className="font-mono text-xs flex-1"
                  />
                  <Button
                    type="button"
                    size="sm"
                    variant="primary"
                    onClick={() => handleSaveSetting('GOOGLE_SHEETS_SPREADSHEET_ID', sheetsSpreadsheetId.trim())}
                  >
                    Save Sheet ID
                  </Button>
                </div>
              </div>
            )}

            {featuresMeta.some((f) => f.key === 'feature_goal_tracker' && f.enabled) && (
              <div className="p-4 rounded-xl bg-sky-500/5 border border-sky-500/20 grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="space-y-1.5">
                  <label className="text-xs font-semibold text-neutral-900 dark:text-white">Daily GMV Target</label>
                  <div className="flex gap-2">
                    <Input
                      type="number"
                      value={goalDailyGmvInput}
                      onChange={(e) => setGoalDailyGmvInput(e.target.value)}
                      className="font-mono text-xs"
                    />
                    <Button
                      type="button"
                      size="sm"
                      variant="secondary"
                      onClick={() => handleSaveSetting('GOAL_DAILY_GMV', goalDailyGmvInput)}
                    >
                      Save
                    </Button>
                  </div>
                </div>
                <div className="space-y-1.5">
                  <label className="text-xs font-semibold text-neutral-900 dark:text-white">Monthly Commission Target</label>
                  <div className="flex gap-2">
                    <Input
                      type="number"
                      value={goalMonthlyCommInput}
                      onChange={(e) => setGoalMonthlyCommInput(e.target.value)}
                      className="font-mono text-xs"
                    />
                    <Button
                      type="button"
                      size="sm"
                      variant="secondary"
                      onClick={() => handleSaveSetting('GOAL_MONTHLY_COMMISSION', goalMonthlyCommInput)}
                    >
                      Save
                    </Button>
                  </div>
                </div>
              </div>
            )}
          </Card>
        </div>
      )}

      {/* Tab: Regional */}
      {activeTab === 'regional' && (
        <Card className="p-6 space-y-6">
          <div className="space-y-4">
            <div>
              <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">Display Timezone</label>
              <p className="text-[11px] text-neutral-500 mb-1.5">
                Default timezone for scheduling daily content slots, reminders, live header clock, and metrics aggregation.
              </p>
              <select
                value={timezone}
                onChange={(e) => {
                  const val = e.target.value;
                  setTimezone(val);
                  handleSaveSetting('TIMEZONE', val);
                }}
                className="w-full text-xs rounded-xl hairline-border bg-neutral-100/80 dark:bg-[#19191F] p-2.5 text-neutral-900 dark:text-white focus:outline-none"
              >
                {(workspaceTimezones.length > 0
                  ? workspaceTimezones
                  : [
                      { id: 'Asia/Manila', label: 'Manila (PHT, UTC+8)' },
                      { id: 'UTC', label: 'Coordinated Universal Time (UTC)' },
                      { id: 'America/New_York', label: 'New York (ET)' },
                      { id: 'America/Los_Angeles', label: 'Los Angeles (PT)' },
                    ]
                ).map((tz) => (
                  <option key={tz.id} value={tz.id}>
                    {tz.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">Creator Base Currency</label>
              <p className="text-[11px] text-neutral-500 mb-1.5">
                Currency used for GMV calculation, commission rates, withdrawals, and sales reporting.
              </p>
              <select
                value={currency}
                onChange={(e) => {
                  setCurrency(e.target.value);
                  handleSaveSetting('CURRENCY', e.target.value);
                }}
                className="w-full text-xs rounded-xl hairline-border bg-neutral-100/80 dark:bg-[#19191F] p-2.5 text-neutral-900 dark:text-white focus:outline-none"
              >
                <option value="PHP">PHP (₱ - Philippine Peso)</option>
                <option value="USD">USD ($ - United States Dollar)</option>
                <option value="SGD">SGD (S$ - Singapore Dollar)</option>
                <option value="MYR">MYR (RM - Malaysian Ringgit)</option>
              </select>
            </div>
          </div>
        </Card>
      )}

      {/* Tab: Scoring Profiles */}
      {activeTab === 'scoring' && (
        <div className="space-y-5">
          <Card className="p-6 space-y-6">
            <div>
              <h3 className="text-sm font-semibold">Sunday Strategy Scoring Profile</h3>
              <p className="text-xs text-neutral-500">
                Control the mathematical scoring model used by the Sunday Strategy Engine to prioritize daily products.
              </p>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div
                onClick={() => {
                  setScoringProfile('v1');
                  handleSaveSetting('SCORING_PROFILE', 'v1');
                }}
                className={`p-4 rounded-card hairline-border cursor-pointer transition-all ${
                  scoringProfile === 'v1'
                    ? 'border-black dark:border-white bg-neutral-100 dark:bg-neutral-800'
                    : 'bg-white dark:bg-neutral-900 opacity-60'
                }`}
              >
                <div className="flex items-center justify-between mb-2">
                  <span className="font-semibold text-xs">Profile v1: Exact Legacy Math</span>
                  {scoringProfile === 'v1' && <Badge variant="neutral">Active</Badge>}
                </div>
                <p className="text-xs text-neutral-500">
                  100% mathematical parity with n8n Workflow 2 formulas. Strict 70/30 weighting on raw units sold and commission percentages.
                </p>
              </div>

              <div
                onClick={() => {
                  setScoringProfile('v2');
                  handleSaveSetting('SCORING_PROFILE', 'v2');
                }}
                className={`p-4 rounded-card hairline-border cursor-pointer transition-all ${
                  scoringProfile === 'v2'
                    ? 'border-black dark:border-white bg-neutral-100 dark:bg-neutral-800'
                    : 'bg-white dark:bg-neutral-900 opacity-60'
                }`}
              >
                <div className="flex items-center justify-between mb-2">
                  <span className="font-semibold text-xs">Profile v2: Multi-Signal Recency Decay</span>
                  {scoringProfile === 'v2' && <Badge variant="neutral">Active</Badge>}
                </div>
                <p className="text-xs text-neutral-500">
                  Modern Bayesian smoothing, recency half-life weighting, and empirical Bayes shrinkage to prevent single-order flukes from dominating slots.
                </p>
              </div>
            </div>
          </Card>

          <Card className="p-6 space-y-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h3 className="text-sm font-semibold">Points-Based Planner &amp; Dynamic Discovery Rules</h3>
                <p className="text-xs text-neutral-500 mt-0.5">
                  Configure daily slot mix, 14-day exponential point decay, maturity waiting period, and auto-discovery expansion thresholds.
                </p>
              </div>
              <Button
                size="sm"
                variant="secondary"
                disabled={savingPlannerCfg}
                onClick={async () => {
                  setSavingPlannerCfg(true);
                  setErrorBanner(null);
                  setSuccessBanner(null);
                  try {
                    const pairs: Array<[string, string]> = [
                      ['PLANNER_SLOTS_PER_DAY', plannerSlotsPerDay],
                      ['PLANNER_DISCOVERY_MIN', plannerDiscoveryMin],
                      ['PLANNER_DISCOVERY_MAX', plannerDiscoveryMax],
                      ['PLANNER_DECAY_HALF_LIFE_DAYS', plannerDecayHalfLife],
                      ['PLANNER_MATURITY_HOURS', plannerMaturityHours],
                      ['PLANNER_COOLDOWN_DAYS', plannerCooldownDays],
                      ['PLANNER_WINNER_THRESHOLD', plannerWinnerThreshold],
                    ];
                    for (const [k, v] of pairs) {
                      await api.put(`/api/settings/${k}`, { value: String(v), is_secret: false });
                    }
                    setSuccessBanner('Points-Based Planner rules saved.');
                    await fetchSettings();
                  } catch (e: any) {
                    setErrorBanner('Failed saving planner settings: ' + (e?.message || 'Unknown error'));
                  } finally {
                    setSavingPlannerCfg(false);
                  }
                }}
              >
                {savingPlannerCfg ? 'Saving...' : 'Save Planner Rules'}
              </Button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              <div>
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">Daily Slots Count</label>
                <p className="text-[11px] text-neutral-500 mb-1">Distinct products scheduled/day (default 6)</p>
                <Input
                  type="number"
                  min={1}
                  max={12}
                  value={plannerSlotsPerDay}
                  onChange={(e) => setPlannerSlotsPerDay(e.target.value)}
                  onBlur={() => handleSaveSetting('PLANNER_SLOTS_PER_DAY', plannerSlotsPerDay)}
                />
              </div>

              <div>
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">Discovery Min Slots</label>
                <p className="text-[11px] text-neutral-500 mb-1">Baseline Discovery slots/day (default 2)</p>
                <Input
                  type="number"
                  min={0}
                  max={6}
                  value={plannerDiscoveryMin}
                  onChange={(e) => setPlannerDiscoveryMin(e.target.value)}
                  onBlur={() => handleSaveSetting('PLANNER_DISCOVERY_MIN', plannerDiscoveryMin)}
                />
              </div>

              <div>
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">Discovery Max Slots</label>
                <p className="text-[11px] text-neutral-500 mb-1">Auto-expanded ceiling when backlog waits (default 3)</p>
                <Input
                  type="number"
                  min={0}
                  max={6}
                  value={plannerDiscoveryMax}
                  onChange={(e) => setPlannerDiscoveryMax(e.target.value)}
                  onBlur={() => handleSaveSetting('PLANNER_DISCOVERY_MAX', plannerDiscoveryMax)}
                />
              </div>

              <div>
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">Point Decay Half-Life (Days)</label>
                <p className="text-[11px] text-neutral-500 mb-1">Days until a point is worth 50% (default 14)</p>
                <Input
                  type="number"
                  min={3}
                  max={60}
                  value={plannerDecayHalfLife}
                  onChange={(e) => setPlannerDecayHalfLife(e.target.value)}
                  onBlur={() => handleSaveSetting('PLANNER_DECAY_HALF_LIFE_DAYS', plannerDecayHalfLife)}
                />
              </div>

              <div>
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">Post Maturity Window (Hours)</label>
                <p className="text-[11px] text-neutral-500 mb-1">Wait before grading views/eng (default 48h)</p>
                <Input
                  type="number"
                  min={6}
                  max={168}
                  value={plannerMaturityHours}
                  onChange={(e) => setPlannerMaturityHours(e.target.value)}
                  onBlur={() => handleSaveSetting('PLANNER_MATURITY_HOURS', plannerMaturityHours)}
                />
              </div>

              <div>
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">Cold Cooldown (Days)</label>
                <p className="text-[11px] text-neutral-500 mb-1">Rest period after ≥3 negative posts (default 10)</p>
                <Input
                  type="number"
                  min={1}
                  max={30}
                  value={plannerCooldownDays}
                  onChange={(e) => setPlannerCooldownDays(e.target.value)}
                  onBlur={() => handleSaveSetting('PLANNER_COOLDOWN_DAYS', plannerCooldownDays)}
                />
              </div>

              <div>
                <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">Winner Points Threshold</label>
                <p className="text-[11px] text-neutral-500 mb-1">Decayed pts needed for Winner tier (default 6.0)</p>
                <Input
                  type="number"
                  step="0.5"
                  min={1}
                  max={50}
                  value={plannerWinnerThreshold}
                  onChange={(e) => setPlannerWinnerThreshold(e.target.value)}
                  onBlur={() => handleSaveSetting('PLANNER_WINNER_THRESHOLD', plannerWinnerThreshold)}
                />
              </div>
            </div>
          </Card>
        </div>
      )}

      {/* Tab: Publishing Rules */}
      {activeTab === 'rules' && (
        <Card className="p-6 space-y-6">
          <div className="space-y-4">
            <div>
              <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">Daily Target Posts Quota</label>
              <p className="text-[11px] text-neutral-500 mb-1.5">Maximum number of automated video posts per day.</p>
              <Input
                type="number"
                value={dailyQuota}
                onChange={(e) => setDailyQuota(e.target.value)}
                onBlur={() => handleSaveSetting('DAILY_QUOTA', dailyQuota)}
              />
            </div>

            <div className="p-4 rounded-xl bg-neutral-50/80 dark:bg-[#19191F] hairline-border space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <label className="text-xs font-semibold text-neutral-900 dark:text-white flex items-center gap-1.5">
                    <Clock className="w-3.5 h-3.5 text-emerald-500" />
                    Flexible Daily Posting Times ({plannerSlotTimes.length}/15 slots)
                  </label>
                  <p className="text-[11px] text-neutral-500 mt-0.5">
                    Used by the Daily Planner &amp; In-App Zernio Auto-Post Dispatcher ({workspaceTz}). Add up to 15 custom times per day.
                  </p>
                </div>
                <div className="flex items-center gap-1.5">
                  <input
                    type="time"
                    value={newSlotTimeInput}
                    onChange={(e) => setNewSlotTimeInput(e.target.value)}
                    className="h-8 px-2 text-xs font-mono rounded-lg hairline-border bg-white dark:bg-neutral-900 text-neutral-900 dark:text-white"
                  />
                  <Button
                    type="button"
                    size="sm"
                    variant="secondary"
                    disabled={plannerSlotTimes.length >= 15}
                    onClick={() => {
                      if (newSlotTimeInput && !plannerSlotTimes.includes(newSlotTimeInput)) {
                        savePlannerSlotTimes([...plannerSlotTimes, newSlotTimeInput]);
                      }
                    }}
                  >
                    <Plus className="w-3.5 h-3.5" /> Add Time
                  </Button>
                </div>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {plannerSlotTimes.map((t) => (
                  <span
                    key={t}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white dark:bg-neutral-900 hairline-border text-xs font-mono text-neutral-800 dark:text-neutral-200"
                  >
                    {t}
                    {plannerSlotTimes.length > 1 && (
                      <button
                        type="button"
                        onClick={() => savePlannerSlotTimes(plannerSlotTimes.filter((x) => x !== t))}
                        className="text-neutral-400 hover:text-rose-500 cursor-pointer"
                        title={`Remove ${t}`}
                      >
                        <X className="w-3 h-3" />
                      </button>
                    )}
                  </span>
                ))}
              </div>
            </div>

            <div>
              <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">Default Video Render Style</label>
              <p className="text-[11px] text-neutral-500 mb-1.5">
                Default editing and typography style for automated rendering. Choose "Random / Diverse" to rotate styles across videos, or select a specific default style to use across all videos.
              </p>
              <select
                value={defaultRenderStyle}
                onChange={(e) => {
                  setDefaultRenderStyle(e.target.value);
                  handleSaveSetting('DEFAULT_RENDER_STYLE', e.target.value);
                }}
                className="w-full text-xs rounded-xl hairline-border bg-neutral-100/80 dark:bg-[#19191F] p-2.5 text-neutral-900 dark:text-white focus:outline-none"
              >
                <option value="random">Random / Diverse Rotation (Rotates through auto-rotate styles)</option>
                {styleOptions.length > 0 ? (
                  styleOptions.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}{s.description ? ` — ${s.description.slice(0, 60)}` : ''}
                    </option>
                  ))
                ) : (
                  <>
                    <option value="classic_hook">Classic Hook</option>
                    <option value="clean_showcase">Clean Showcase</option>
                    <option value="promo_pop">Promo Pop</option>
                    <option value="punchy_zoom">Punchy Zoom</option>
                    <option value="smooth_flow">Smooth Flow</option>
                  </>
                )}
              </select>
            </div>

            <div>
              <label className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                Banned Claims & Prohibited Keywords Filter
              </label>
              <p className="text-[11px] text-neutral-500 mb-1.5">
                Comma-separated list of prohibited words. Videos containing these will be automatically flagged and rewritten.
              </p>
              <textarea
                rows={3}
                value={bannedClaims}
                onChange={(e) => setBannedClaims(e.target.value)}
                onBlur={() => handleSaveSetting('BANNED_CLAIMS', bannedClaims)}
                className="w-full text-xs font-mono rounded-xl hairline-border bg-white dark:bg-neutral-900 p-2.5 text-neutral-900 dark:text-white"
              />
            </div>

            {/* TikTok Audio Warning */}
            <div className="rounded-card hairline-border border-amber-500/30 bg-amber-500/10 p-4 space-y-3">
              <div className="flex items-start gap-3">
                <AlertTriangle className="w-5 h-5 text-amber-500 shrink-0 mt-0.5" />
                <div className="space-y-1">
                  <h4 className="text-xs font-semibold text-amber-600 dark:text-amber-400">
                    TikTok Sound Downloader Safety Warning
                  </h4>
                  <p className="text-xs text-neutral-600 dark:text-neutral-300">
                    Sounds downloaded from third-party TikTok videos are often copyrighted and can lead to videos being muted, disqualified from affiliate commissions, or flagged on commercial TikTok accounts.
                  </p>
                </div>
              </div>

              <div className="flex items-center justify-between gap-3 pt-2">
                <label className="text-xs font-medium cursor-pointer">
                  Enable experimental TikTok Audio Extraction (ENABLE_TIKTOK_AUDIO)
                </label>
                <Switch
                  checked={enableTikTokAudio}
                  onChange={(checked) => {
                    setEnableTikTokAudio(checked);
                    handleSaveSetting('ENABLE_TIKTOK_AUDIO', checked ? 'true' : 'false');
                  }}
                  label="Enable TikTok Audio Extraction"
                />
              </div>
            </div>
          </div>
        </Card>
      )}

      {/* Tab: Admin Security */}
      {activeTab === 'security' && (
        <Card className="p-6 space-y-6">
          <form onSubmit={handleChangePassword} className="max-w-md space-y-4">
            <h3 className="text-sm font-semibold">Change Creator Master Password</h3>
            <p className="text-xs text-neutral-500">
              Update the Argon2id-hashed master password for your creator admin account.
            </p>

            <div className="space-y-1">
              <label className="text-xs text-neutral-500">Current Password</label>
              <Input
                type="password"
                value={oldPassword}
                onChange={(e) => setOldPassword(e.target.value)}
                placeholder="••••••••"
                required
              />
            </div>

            <div className="space-y-1">
              <label className="text-xs text-neutral-500">New Master Password</label>
              <Input
                type="password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="At least 6 characters"
                required
              />
            </div>

            <Button type="submit" variant="primary" disabled={passwordLoading}>
              {passwordLoading ? 'Updating Password...' : 'Save New Password'}
            </Button>
          </form>

          {/* Granular Scoped Data Reset + Backup Snapshots */}
          <div className="pt-6 border-t border-neutral-200 dark:border-neutral-800 space-y-5">
            <div className="rounded-card hairline-border border-red-500/30 bg-red-500/5 p-6 space-y-4">
              <div className="flex items-start gap-3">
                <AlertTriangle className="w-5 h-5 text-red-500 shrink-0 mt-0.5" />
                <div className="space-y-1">
                  <h3 className="text-sm font-semibold text-red-600 dark:text-red-400">
                    Scoped Workspace Data Reset
                  </h3>
                  <p className="text-xs text-neutral-500 dark:text-neutral-400 leading-relaxed">
                    Choose exactly which data categories to clear for{' '}
                    <strong className="text-neutral-800 dark:text-neutral-200">
                      {activeAccount?.name || `Account #${activeAccountId}`}
                    </strong>
                    . Other accounts, credentials vault, settings, products, clips, and music are strictly preserved.
                  </p>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                {RESET_SCOPE_OPTIONS.map((opt) => {
                  const checked = resetScopes.includes(opt.id);
                  return (
                    <label
                      key={opt.id}
                      className={`p-3 rounded-xl hairline-border cursor-pointer flex items-start gap-2.5 text-xs transition-colors ${
                        checked
                          ? 'bg-red-500/10 border-red-500/40'
                          : 'bg-white/70 dark:bg-white/[0.03]'
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={(e) => {
                          setResetPreview(null);
                          setResetScopes((prev) =>
                            e.target.checked ? [...prev, opt.id] : prev.filter((s) => s !== opt.id)
                          );
                        }}
                        className="mt-0.5 accent-red-600"
                      />
                      <div>
                        <div className="font-semibold text-neutral-900 dark:text-neutral-100">{opt.label}</div>
                        <div className="text-[11px] text-neutral-500 dark:text-neutral-400">{opt.desc}</div>
                      </div>
                    </label>
                  );
                })}
              </div>

              <label className="flex items-center gap-2 text-xs text-neutral-700 dark:text-neutral-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={backupBeforeReset}
                  onChange={(e) => setBackupBeforeReset(e.target.checked)}
                  className="accent-emerald-600"
                />
                <span>Auto-save restorable JSON backup snapshot before resetting</span>
              </label>

              {resetPreview && (
                <div className="p-3 rounded-xl bg-white/90 dark:bg-black/30 hairline-border text-xs space-y-1.5">
                  <div className="font-semibold text-neutral-900 dark:text-white">
                    Dry-Run Preview: {resetPreview.total_records} record(s) will be removed
                  </div>
                  <div className="flex flex-wrap gap-2 text-[11px] font-mono text-neutral-600 dark:text-neutral-300">
                    {Object.entries(resetPreview.counts).map(([k, v]) => (
                      <span key={k} className="px-2 py-0.5 rounded bg-neutral-100 dark:bg-white/[0.06]">
                        {k}: {v}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={previewingReset || resetScopes.length === 0}
                  onClick={handlePreviewResetImpact}
                >
                  <Database className="w-3.5 h-3.5" />
                  {previewingReset ? 'Calculating...' : 'Preview Impact'}
                </Button>
                <Button
                  type="button"
                  variant="primary"
                  size="sm"
                  disabled={resetScopes.length === 0}
                  className="bg-red-600 hover:bg-red-700 text-white border-0 gap-1.5"
                  onClick={() => setResetConfirmOpen(true)}
                >
                  <AlertTriangle className="w-3.5 h-3.5" />
                  Reset Selected Data
                </Button>
              </div>
            </div>

            {/* Saved Snapshots & Archives */}
            <div className="rounded-card hairline-border bg-neutral-50/70 dark:bg-white/[0.02] p-6 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-start gap-2.5">
                  <Archive className="w-4 h-4 text-sky-500 mt-0.5 shrink-0" />
                  <div>
                    <h3 className="text-sm font-semibold text-neutral-950 dark:text-white">
                      Saved Snapshots &amp; Archives
                    </h3>
                    <p className="text-[11px] text-neutral-500 dark:text-neutral-400">
                      Create, download, or non-destructively restore missing records from automatic or manual JSON snapshots.
                    </p>
                  </div>
                </div>
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  disabled={creatingBackup}
                  onClick={handleCreateBackupSnapshot}
                >
                  <Plus className="w-3.5 h-3.5" />
                  {creatingBackup ? 'Creating...' : 'Create Snapshot'}
                </Button>
              </div>

              {loadingBackups ? (
                <div className="text-xs text-neutral-400 py-4">Loading backup snapshots...</div>
              ) : backups.length === 0 ? (
                <div className="text-xs text-neutral-500 py-3">
                  No snapshots saved yet for this account. Snapshots are created automatically before resets and every Sunday when Auto Backups is enabled.
                </div>
              ) : (
                <div className="divide-y divide-black/[0.06] dark:divide-white/[0.06] rounded-xl hairline-border bg-white dark:bg-[#131317]">
                  {backups.map((b) => (
                    <div key={b.id} className="p-3.5 flex flex-wrap items-center justify-between gap-3 text-xs">
                      <div className="min-w-0 space-y-0.5">
                        <div className="font-semibold text-neutral-900 dark:text-neutral-100 truncate">
                          #{b.id} · {b.label}
                        </div>
                        <div className="text-[11px] text-neutral-500 font-mono">
                          Scope: {b.scope} · {(b.size_bytes / 1024).toFixed(1)} KB
                          {b.created_at ? ` · ${b.created_at.slice(0, 16).replace('T', ' ')}` : ''}
                        </div>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <a
                          href={`/api/settings/backups/${b.id}/download`}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg hairline-border text-xs font-medium text-neutral-700 dark:text-neutral-200 hover:bg-neutral-100 dark:hover:bg-white/[0.06]"
                        >
                          <Download className="w-3.5 h-3.5" /> Download
                        </a>
                        <Button
                          type="button"
                          size="sm"
                          variant="secondary"
                          onClick={() => setRestoreConfirmBackupId(b.id)}
                        >
                          <RotateCcw className="w-3.5 h-3.5" /> Restore
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </Card>
      )}
      </>
      )}
        </div>
      </div>

      {/* Confirm Dialogs replacing native confirm() */}
      <ConfirmDialog
        open={resetConfirmOpen}
        onClose={() => !resetBusy && setResetConfirmOpen(false)}
        onConfirm={confirmAndRunReset}
        title="Reset selected workspace data?"
        description={`Selected scopes: ${resetScopes.join(', ')}. ${backupBeforeReset ? 'A pre-reset backup snapshot will be saved automatically.' : 'Auto-backup is unchecked.'}`}
        confirmPhrase="RESET"
        confirmLabel="Reset Selected Data"
        variant="danger"
        loading={resetBusy}
      />

      <ConfirmDialog
        open={restoreConfirmBackupId !== null}
        onClose={() => !restoringBackup && setRestoreConfirmBackupId(null)}
        onConfirm={confirmAndRestoreBackup}
        title={restoreConfirmBackupId ? `Restore snapshot #${restoreConfirmBackupId}?` : 'Restore snapshot?'}
        description="Non-destructively inserts any missing records from the snapshot without overwriting existing records."
        confirmLabel="Restore Snapshot"
        variant="primary"
        loading={restoringBackup}
      />

      <ConfirmDialog
        open={clearServiceConfirm !== null}
        onClose={() => !dialogBusy && setClearServiceConfirm(null)}
        onConfirm={confirmAndClearService}
        title={clearServiceConfirm ? `Clear ${clearServiceConfirm.label} credentials?` : 'Clear credentials?'}
        description={`Removes ${clearServiceConfirm?.label || ''} credentials for "${activeAccount?.name || `Account #${activeAccountId}`}" only. Other accounts are not affected.`}
        confirmLabel="Clear Credentials"
        variant="danger"
        loading={dialogBusy}
      />

      <ConfirmDialog
        open={deleteAccountConfirm !== null}
        onClose={() => !accountActionBusy && setDeleteAccountConfirm(null)}
        onConfirm={confirmAndDeleteAccount}
        title={deleteAccountConfirm ? `Delete workspace "${deleteAccountConfirm.name}"?` : 'Delete workspace?'}
        description="All products, clips, orders, posts, schedules, and credentials for this workspace will be removed. Downstream linked accounts keep their own copy."
        confirmLabel="Delete Workspace"
        variant="danger"
        loading={accountActionBusy}
      />

      {/* n8n-Style Credential Modal for Buffer, Gemini, Telegram & Cloudinary */}
      <ServiceCredentialModal
        service={editingService}
        settings={settings}
        onClose={() => setEditingService(null)}
        onSuccess={async (svc) => {
          await Promise.all([fetchSettings(), refreshAccounts()]);
          handleTestConnection(svc);
        }}
      />

      {/* Google Drive Credential Setup Modal (n8n style) */}
      <GoogleDriveCredentialModal
        isOpen={gdriveModalOpen}
        initialFolderId={getSettingValue('GOOGLE_DRIVE_FOLDER_ID')}
        onClose={() => setGdriveModalOpen(false)}
        onSuccess={async () => {
          await Promise.all([fetchSettings(), refreshAccounts()]);
          handleTestConnection('drive');
        }}
      />

      {/* Account Data Migration, Export & Share Modal */}
      <MigrateAccountDataModal
        isOpen={migrateModal.open}
        initialTab={migrateModal.tab}
        initialTargetAccountId={migrateModal.targetId}
        onClose={() => setMigrateModal((prev) => ({ ...prev, open: false }))}
        onCompleted={async () => {
          await Promise.all([fetchSettings(), refreshAccounts()]);
        }}
      />
    </PageContainer>
  );
};
