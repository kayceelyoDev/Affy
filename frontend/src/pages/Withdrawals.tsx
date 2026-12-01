import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Wallet,
  Plus,
  RefreshCw,
  Edit2,
  Trash2,
  Receipt,
  CheckCircle2,
  Send,
  ArrowRight,
  ToggleRight,
} from 'lucide-react';
import {
  Button,
  Card,
  Badge,
  PageHeader,
  PageContainer,
  SectionGroup,
  HeroSummaryBand,
  GroupHeader,
  FilterToolbar,
  Table,
  EmptyState,
  ErrorBanner,
  LoadingState,
  Modal,
  ConfirmDialog,
  Input,
  Select,
  Textarea,
  ToastContainer,
  useToast,
} from '../components/ui';
import { RadialArcGauge, StackedDistributionBar } from '../components/ui/Charts';
import { ExportMenu } from '../components/ui/ExportMenu';
import { api } from '../api/client';
import { useWorkspace } from '../context/WorkspaceContext';

interface WithdrawalItem {
  id: number;
  account_id: number;
  amount: number;
  currency: string;
  channel: string;
  reference_no?: string | null;
  withdrawal_date: string;
  status: string;
  notes?: string | null;
  receipt_path?: string | null;
  has_receipt?: boolean;
  receipt_url?: string | null;
  source?: string;
  created_at?: string | null;
  updated_at?: string | null;
}

interface WithdrawalSummary {
  total_withdrawn: number;
  settled_commission: number;
  estimated_balance: number;
  count: number;
  by_channel: Record<string, number>;
}

const CHANNEL_COLORS: Record<string, string> = {
  gcash: '#0EA5E9',
  maya: '#10B981',
  bank: '#6366F1',
  tiktok_wallet: '#F59E0B',
  other: '#71717A',
};

const CHANNEL_OPTIONS = [
  { value: 'gcash', label: 'GCash' },
  { value: 'maya', label: 'Maya' },
  { value: 'bank', label: 'Bank Transfer' },
  { value: 'tiktok_wallet', label: 'TikTok Wallet' },
  { value: 'other', label: 'Other' },
];

const STATUS_OPTIONS = [
  { value: 'recorded', label: 'Recorded' },
  { value: 'verified', label: 'Verified' },
  { value: 'pending', label: 'Pending' },
  { value: 'cancelled', label: 'Cancelled' },
];

export const WithdrawalsPage: React.FC = () => {
  const { features, toggleFeature, currency, currencySymbol, timezone, formatInTimezone } = useWorkspace();
  const { toasts, push, dismiss } = useToast();

  const [items, setItems] = useState<WithdrawalItem[]>([]);
  const [summary, setSummary] = useState<WithdrawalSummary>({
    total_withdrawn: 0,
    settled_commission: 0,
    estimated_balance: 0,
    count: 0,
    by_channel: {},
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [enabling, setEnabling] = useState(false);

  // Filters
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [channelFilter, setChannelFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');

  // Create / Edit modal
  const [formOpen, setFormOpen] = useState(false);
  const [editingItem, setEditingItem] = useState<WithdrawalItem | null>(null);
  const [saving, setSaving] = useState(false);
  const [formAmount, setFormAmount] = useState('');
  const [formChannel, setFormChannel] = useState('gcash');
  const [formRef, setFormRef] = useState('');
  const [formDate, setFormDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [formStatus, setFormStatus] = useState('recorded');
  const [formNotes, setFormNotes] = useState('');
  const [formNotifyTg, setFormNotifyTg] = useState(true);

  // Delete & Receipt Modals
  const [deleteTarget, setDeleteTarget] = useState<WithdrawalItem | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [receiptTarget, setReceiptTarget] = useState<WithdrawalItem | null>(null);

  const trackerEnabled = Boolean(features.feature_withdrawal_tracker);

  const fetchWithdrawals = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (startDate) params.set('start_date', startDate);
      if (endDate) params.set('end_date', endDate);
      if (channelFilter) params.set('channel', channelFilter);
      if (statusFilter) params.set('status', statusFilter);
      const q = params.toString();
      const res = await api.get<{ items: WithdrawalItem[]; summary: WithdrawalSummary }>(
        `/api/withdrawals${q ? `?${q}` : ''}`
      );
      setItems(Array.isArray(res?.items) ? res.items : []);
      if (res?.summary) {
        setSummary(res.summary);
      }
    } catch (e: any) {
      setError(e?.message || 'Failed to load withdrawals');
    } finally {
      setLoading(false);
    }
  }, [startDate, endDate, channelFilter, statusFilter]);

  useEffect(() => {
    if (trackerEnabled) {
      fetchWithdrawals();
    } else {
      setLoading(false);
    }
  }, [trackerEnabled, fetchWithdrawals]);

  const handleEnableFeature = async () => {
    setEnabling(true);
    try {
      await toggleFeature('feature_withdrawal_tracker', true);
      push('Payout & Withdrawal Tracker enabled!', 'success');
    } catch (e: any) {
      setError(e?.message || 'Failed to enable feature');
    } finally {
      setEnabling(false);
    }
  };

  const openCreateModal = () => {
    setEditingItem(null);
    setFormAmount('');
    setFormChannel('gcash');
    setFormRef('');
    setFormDate(new Date().toISOString().slice(0, 10));
    setFormStatus('recorded');
    setFormNotes('');
    setFormNotifyTg(true);
    setFormOpen(true);
  };

  const openEditModal = (w: WithdrawalItem) => {
    setEditingItem(w);
    setFormAmount(String(w.amount));
    setFormChannel(w.channel || 'gcash');
    setFormRef(w.reference_no || '');
    setFormDate(w.withdrawal_date || new Date().toISOString().slice(0, 10));
    setFormStatus(w.status || 'recorded');
    setFormNotes(w.notes || '');
    setFormNotifyTg(false);
    setFormOpen(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    const amt = parseFloat(formAmount);
    if (!Number.isFinite(amt) || amt <= 0) {
      push('Enter a valid withdrawal amount greater than 0.', 'error');
      return;
    }
    setSaving(true);
    try {
      if (editingItem) {
        await api.patch(`/api/withdrawals/${editingItem.id}`, {
          amount: amt,
          currency,
          channel: formChannel,
          reference_no: formRef.trim() || null,
          withdrawal_date: formDate,
          status: formStatus,
          notes: formNotes.trim() || null,
        });
        push(`Withdrawal #${editingItem.id} updated.`, 'success');
      } else {
        await api.post('/api/withdrawals', {
          amount: amt,
          currency,
          channel: formChannel,
          reference_no: formRef.trim() || null,
          withdrawal_date: formDate,
          status: formStatus,
          notes: formNotes.trim() || null,
          notify_telegram: formNotifyTg,
        });
        push('Withdrawal logged to ledger.', 'success');
      }
      setFormOpen(false);
      await fetchWithdrawals();
    } catch (e: any) {
      push(e?.message || 'Save failed', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await api.delete(`/api/withdrawals/${deleteTarget.id}`);
      push(`Deleted withdrawal #${deleteTarget.id}.`, 'success');
      setDeleteTarget(null);
      await fetchWithdrawals();
    } catch (e: any) {
      push(e?.message || 'Delete failed', 'error');
    } finally {
      setDeleting(false);
    }
  };

  const payoutRatioPct = useMemo(() => {
    if (summary.settled_commission <= 0) return summary.total_withdrawn > 0 ? 100 : 0;
    return Math.min(100, Math.round((summary.total_withdrawn / summary.settled_commission) * 100));
  }, [summary]);

  const channelSegments = useMemo(
    () =>
      Object.entries(summary.by_channel || {}).map(([ch, val]) => ({
        id: ch,
        label: ch.replace(/_/g, ' ').toUpperCase(),
        value: Number(val) || 0,
        color: CHANNEL_COLORS[ch] || '#71717A',
      })),
    [summary.by_channel]
  );

  if (!trackerEnabled) {
    return (
      <PageContainer>
        <ToastContainer toasts={toasts} onDismiss={dismiss} />
        <PageHeader
          title="Payout & Withdrawal Ledger"
          subtitle="Optional finance ledger + Telegram /withdraw payout recording."
          icon={<Wallet className="w-5 h-5 text-emerald-500" />}
        />
        <HeroSummaryBand className="max-w-2xl">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div className="space-y-1.5">
              <div className="inline-flex items-center gap-1.5 text-xs font-semibold text-amber-600 dark:text-amber-400">
                <ToggleRight className="w-4 h-4" /> Optional Module Currently Turned Off
              </div>
              <h2 className="text-base font-semibold text-neutral-950 dark:text-white">
                Track Payouts &amp; Submit Withdrawals via Telegram
              </h2>
              <p className="text-xs text-neutral-600 dark:text-neutral-300 leading-relaxed">
                Turn on this optional tracker to record every GCash, Maya, or Bank payout, attach Telegram receipt
                screenshots via <code className="font-mono px-1 py-0.5 rounded bg-black/5 dark:bg-white/10">/withdraw</code>,
                and compare settled commissions against withdrawn totals.
              </p>
            </div>
            <Button
              variant="primary"
              size="md"
              onClick={handleEnableFeature}
              disabled={enabling}
              className="shrink-0"
            >
              {enabling ? 'Enabling...' : 'Enable Withdrawal Tracker'}
            </Button>
          </div>
        </HeroSummaryBand>
      </PageContainer>
    );
  }

  return (
    <PageContainer>
      <ToastContainer toasts={toasts} onDismiss={dismiss} />
      <PageHeader
        title="Payout & Withdrawal Ledger"
        subtitle={`Record payouts, verify receipts, and compare against settled commission (${timezone}).`}
        icon={<Wallet className="w-5 h-5 text-emerald-500" />}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <ExportMenu
              dataset="withdrawals"
              filters={{
                start_date: startDate || undefined,
                end_date: endDate || undefined,
                channel: channelFilter || undefined,
                status: statusFilter || undefined,
              }}
            />
            <Button variant="secondary" size="sm" onClick={fetchWithdrawals} disabled={loading}>
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
            <Button variant="primary" size="sm" onClick={openCreateModal}>
              <Plus className="w-3.5 h-3.5" />
              Log Withdrawal
            </Button>
          </div>
        }
      />

      <ErrorBanner error={error} onRetry={fetchWithdrawals} onDismiss={() => setError(null)} />

      {/* Warm Editorial Hero Band */}
      <HeroSummaryBand>
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-center">
          <div className="lg:col-span-5 grid grid-cols-2 gap-3">
            <div className="p-4 rounded-2xl bg-[var(--raised)] hairline-border space-y-1">
              <div className="text-[11px] font-medium text-neutral-500 flex items-center justify-between">
                <span>Settled Commission</span>
                <ArrowRight className="w-3 h-3 text-neutral-400" />
              </div>
              <div className="text-xl font-bold tabular-nums text-[var(--text-primary)]">
                {currencySymbol}{summary.settled_commission.toLocaleString(undefined, { minimumFractionDigits: 2 })}
              </div>
            </div>
            <div className="p-4 rounded-2xl bg-[var(--raised)] hairline-border space-y-1">
              <div className="text-[11px] font-medium text-neutral-500 flex items-center justify-between">
                <span>Total Withdrawn</span>
                <ArrowRight className="w-3 h-3 text-neutral-400" />
              </div>
              <div className="text-xl font-bold tabular-nums text-emerald-600 dark:text-emerald-400">
                {currencySymbol}{summary.total_withdrawn.toLocaleString(undefined, { minimumFractionDigits: 2 })}
              </div>
            </div>
            <div className="col-span-2 p-4 rounded-2xl bg-[#141416] text-white dark:bg-[#F4F3EC] dark:text-neutral-950 flex items-center justify-between gap-3">
              <div>
                <div className="text-[11px] opacity-75">Estimated Available Balance</div>
                <div className="text-2xl font-bold tabular-nums mt-0.5">
                  {currencySymbol}{summary.estimated_balance.toLocaleString(undefined, { minimumFractionDigits: 2 })}
                </div>
              </div>
              <Badge variant="neutral">{summary.count} entries</Badge>
            </div>
          </div>

          <div className="lg:col-span-3 flex flex-col items-center justify-center">
            <RadialArcGauge
              value={payoutRatioPct}
              max={100}
              label={`${payoutRatioPct}%`}
              subtitle="Withdrawn vs Settled"
            />
          </div>

          <div className="lg:col-span-4 space-y-3">
            <div className="p-3.5 rounded-2xl bg-[var(--raised)] hairline-border space-y-2">
              <div className="text-xs font-semibold text-[var(--text-primary)] flex items-center gap-1.5">
                <Send className="w-3.5 h-3.5 text-sky-500" /> Log Fast from Telegram
              </div>
              <p className="text-[11px] text-neutral-500 dark:text-neutral-400 leading-relaxed">
                Send <code className="font-mono px-1 py-0.5 rounded bg-[var(--well)]">/withdraw 2500 gcash REF9981 Payout</code>{' '}
                in Telegram (or attach a receipt photo with the caption) to save automatically here.
              </p>
            </div>
            {channelSegments.length > 0 && (
              <div className="p-3.5 rounded-2xl bg-[var(--raised)] hairline-border space-y-2">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-neutral-500">
                  Channel Mix
                </div>
                <StackedDistributionBar
                  segments={channelSegments}
                  valueFormatter={(v) => `${currencySymbol}${v.toLocaleString(undefined, { minimumFractionDigits: 0 })}`}
                />
              </div>
            )}
          </div>
        </div>
      </HeroSummaryBand>

      {/* Filters */}
      <FilterToolbar>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <div className="w-36">
            <Select
              aria-label="Filter by channel"
              value={channelFilter}
              onChange={(e) => setChannelFilter(e.target.value)}
            >
              <option value="">All Channels</option>
              {CHANNEL_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </Select>
          </div>
          <div className="w-36">
            <Select
              aria-label="Filter by status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="">All Statuses</option>
              {STATUS_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </Select>
          </div>
          <Input
            type="date"
            aria-label="Start date"
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
            className="w-36 text-xs"
          />
          <span className="text-neutral-400">to</span>
          <Input
            type="date"
            aria-label="End date"
            value={endDate}
            onChange={(e) => setEndDate(e.target.value)}
            className="w-36 text-xs"
          />
          {(startDate || endDate || channelFilter || statusFilter) && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setStartDate('');
                setEndDate('');
                setChannelFilter('');
                setStatusFilter('');
              }}
            >
              Clear Filters
            </Button>
          )}
        </div>
      </FilterToolbar>

      {/* Ledger Table / Cards */}
      <SectionGroup>
        <GroupHeader title="Withdrawal History" count={items.length} />
        <Card className="p-0 overflow-hidden">
          {loading && items.length === 0 ? (
            <LoadingState label="Loading withdrawals..." />
          ) : items.length === 0 ? (
            <EmptyState
              icon={<Wallet className="w-5 h-5" />}
              title="No withdrawals logged yet"
              description="Click Log Withdrawal or send /withdraw in Telegram to keep complete payout records."
              action={
                <Button variant="primary" size="sm" onClick={openCreateModal}>
                  <Plus className="w-3.5 h-3.5" /> Log First Withdrawal
                </Button>
              }
            />
          ) : (
            <>
              <div className="md:hidden divide-y divide-black/[0.06] dark:divide-white/[0.06]">
                {items.map((w) => (
                  <div key={w.id} className="p-4 space-y-2 text-xs">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="text-sm font-bold tabular-nums text-[var(--text-primary)]">
                          {w.currency} {w.amount.toLocaleString(undefined, { minimumFractionDigits: 2 })}
                        </div>
                        <div className="text-[11px] text-neutral-500">
                          {w.withdrawal_date} · {w.channel.toUpperCase()} {w.reference_no ? `· ${w.reference_no}` : ''}
                        </div>
                      </div>
                      <Badge variant={w.status === 'verified' ? 'success' : w.status === 'cancelled' ? 'destructive' : 'info'}>
                        {w.status}
                      </Badge>
                    </div>
                    {w.notes && <p className="text-neutral-500">{w.notes}</p>}
                    <div className="flex items-center justify-end gap-1.5 pt-1">
                      {w.has_receipt && (
                        <Button variant="ghost" size="sm" onClick={() => setReceiptTarget(w)}>
                          <Receipt className="w-3.5 h-3.5" /> Receipt
                        </Button>
                      )}
                      <Button variant="secondary" size="sm" onClick={() => openEditModal(w)}>
                        <Edit2 className="w-3.5 h-3.5" /> Edit
                      </Button>
                      <Button variant="ghost" size="sm" onClick={() => setDeleteTarget(w)} className="text-rose-500">
                        <Trash2 className="w-3.5 h-3.5" />
                      </Button>
                    </div>
                  </div>
                ))}
              </div>

              <div className="hidden md:block p-4 overflow-x-auto">
                <Table>
                  <thead>
                    <tr className="border-b border-black/[0.06] dark:border-white/[0.08] text-left text-[11px] uppercase tracking-wider font-semibold text-neutral-500">
                      <th className="py-2.5">Date</th>
                      <th className="py-2.5">Channel</th>
                      <th className="py-2.5">Reference</th>
                      <th className="py-2.5">Source</th>
                      <th className="py-2.5">Status</th>
                      <th className="py-2.5 text-right">Amount</th>
                      <th className="py-2.5 pl-4">Notes</th>
                      <th className="py-2.5 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-black/[0.05] dark:divide-white/[0.06] text-xs">
                    {items.map((w) => (
                      <tr key={w.id} className="hover:bg-black/[0.02] dark:hover:bg-white/[0.02]">
                        <td className="py-3 tabular-nums font-medium">{w.withdrawal_date}</td>
                        <td className="py-3">
                          <Badge variant="neutral">{w.channel.replace(/_/g, ' ').toUpperCase()}</Badge>
                        </td>
                        <td className="py-3 font-mono text-[11px] text-neutral-600 dark:text-neutral-300">
                          {w.reference_no || '—'}
                        </td>
                        <td className="py-3 text-[11px] text-neutral-500">{w.source || 'web'}</td>
                        <td className="py-3">
                          <Badge
                            variant={
                              w.status === 'verified'
                                ? 'success'
                                : w.status === 'cancelled'
                                ? 'destructive'
                                : w.status === 'pending'
                                ? 'warning'
                                : 'info'
                            }
                          >
                            {w.status}
                          </Badge>
                        </td>
                        <td className="py-3 text-right font-semibold tabular-nums">
                          {w.currency} {w.amount.toLocaleString(undefined, { minimumFractionDigits: 2 })}
                        </td>
                        <td className="py-3 pl-4 max-w-xs truncate text-neutral-500" title={w.notes || ''}>
                          {w.notes || '—'}
                        </td>
                        <td className="py-3 text-right space-x-1 whitespace-nowrap">
                          {w.has_receipt && (
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => setReceiptTarget(w)}
                              title="View uploaded receipt"
                            >
                              <Receipt className="w-3.5 h-3.5" />
                            </Button>
                          )}
                          <Button variant="ghost" size="sm" onClick={() => openEditModal(w)} title="Edit withdrawal">
                            <Edit2 className="w-3.5 h-3.5" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => setDeleteTarget(w)}
                            className="text-rose-500"
                            title="Delete withdrawal"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </div>
            </>
          )}
        </Card>
      </SectionGroup>

      {/* Create / Edit Modal */}
      <Modal
        open={formOpen}
        onClose={() => !saving && setFormOpen(false)}
        title={editingItem ? `Edit Withdrawal #${editingItem.id}` : 'Log New Withdrawal'}
      >
        <form onSubmit={handleSave} className="space-y-3.5 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1">
              <label className="block font-medium text-neutral-600 dark:text-neutral-300">
                Amount ({currency})
              </label>
              <Input
                type="number"
                step="0.01"
                min="0.01"
                required
                value={formAmount}
                onChange={(e) => setFormAmount(e.target.value)}
                placeholder="2500.00"
              />
            </div>
            <div className="space-y-1">
              <label className="block font-medium text-neutral-600 dark:text-neutral-300">Date</label>
              <Input
                type="date"
                required
                value={formDate}
                onChange={(e) => setFormDate(e.target.value)}
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <Select
              label="Channel"
              value={formChannel}
              onChange={(e) => setFormChannel(e.target.value)}
            >
              {CHANNEL_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </Select>
            <Select
              label="Status"
              value={formStatus}
              onChange={(e) => setFormStatus(e.target.value)}
            >
              {STATUS_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </Select>
          </div>

          <div className="space-y-1">
            <label className="block font-medium text-neutral-600 dark:text-neutral-300">
              Reference / Transaction ID (Optional)
            </label>
            <Input
              value={formRef}
              onChange={(e) => setFormRef(e.target.value)}
              placeholder="e.g. GCASH-REF-99182"
              className="font-mono"
            />
          </div>

          <Textarea
            label="Notes (Optional)"
            rows={2}
            value={formNotes}
            onChange={(e) => setFormNotes(e.target.value)}
            placeholder="Monthly payout batch, fee notes..."
          />

          {!editingItem && (
            <label className="flex items-center gap-2 pt-1 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={formNotifyTg}
                onChange={(e) => setFormNotifyTg(e.target.checked)}
                className="rounded border-neutral-300 text-sky-500"
              />
              <span className="text-neutral-600 dark:text-neutral-300">
                Send Telegram confirmation receipt message
              </span>
            </label>
          )}

          <div className="flex justify-end gap-2 pt-2 hairline-t">
            <Button type="button" variant="secondary" size="sm" onClick={() => setFormOpen(false)} disabled={saving}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" size="sm" disabled={saving}>
              <CheckCircle2 className="w-3.5 h-3.5" />
              {saving ? 'Saving...' : editingItem ? 'Save Changes' : 'Save Withdrawal'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Receipt Preview Modal */}
      {receiptTarget && (
        <Modal
          open={Boolean(receiptTarget)}
          onClose={() => setReceiptTarget(null)}
          title={`Receipt · ${receiptTarget.currency} ${receiptTarget.amount.toLocaleString()}`}
        >
          <div className="space-y-3 text-xs">
            <div className="text-neutral-500">
              {receiptTarget.withdrawal_date} · {receiptTarget.channel.toUpperCase()} · Logged{' '}
              {formatInTimezone(receiptTarget.created_at)}
            </div>
            {receiptTarget.receipt_url ? (
              <img
                src={receiptTarget.receipt_url}
                alt="Withdrawal receipt"
                className="w-full max-h-[60vh] object-contain rounded-xl hairline-border bg-[var(--well)]"
              />
            ) : (
              <div className="py-8 text-center text-neutral-400">No receipt image attached.</div>
            )}
          </div>
        </Modal>
      )}

      <ConfirmDialog
        open={Boolean(deleteTarget)}
        onClose={() => !deleting && setDeleteTarget(null)}
        onConfirm={handleDelete}
        title="Delete Withdrawal Record?"
        description={
          deleteTarget
            ? `Remove payout record of ${deleteTarget.currency} ${deleteTarget.amount.toLocaleString()} (${deleteTarget.withdrawal_date})?`
            : undefined
        }
        confirmLabel="Delete Record"
        variant="danger"
        loading={deleting}
      />
    </PageContainer>
  );
};

export default WithdrawalsPage;
