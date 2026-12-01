import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { api, getActiveAccountId, setActiveAccountId } from '../api/client';
import { useAuth } from './AuthContext';

export interface CredentialServiceStatus {
  service: 'buffer' | 'zernio' | 'cloudinary' | 'google_drive' | 'gemini' | 'telegram' | string;
  label: string;
  configured: boolean;
  ownership: 'own' | 'linked' | 'unconfigured' | string;
  linked_from_account_id: number | null;
  linked_from_account_name: string | null;
  summary: string | null;
}

export interface AccountStats {
  products_count: number;
  clips_count: number;
  orders_count: number;
  total_gmv: number;
  posts_count: number;
  schedules_enabled: number;
}

export interface AccountItem {
  id: number;
  slug: string;
  name: string;
  handle: string | null;
  color: string;
  notes: string | null;
  publisher_provider?: 'buffer' | 'zernio' | string;
  zernio_dispatch_mode?: 'app_schedule' | 'zernio_cloud' | string;
  is_default: boolean;
  is_active: boolean;
  created_at: string | null;
  updated_at: string | null;
  configured_services_count: number;
  linked_services_count: number;
  credentials_status: CredentialServiceStatus[];
  stats: AccountStats;
}

interface MergeModalState {
  open: boolean;
  targetAccountId: number | null;
  sourceAccountId: number | null;
}

interface AccountContextType {
  accounts: AccountItem[];
  activeAccount: AccountItem | null;
  activeAccountId: number;
  loading: boolean;
  switchAccount: (id: number) => void;
  refreshAccounts: () => Promise<void>;
  createModalOpen: boolean;
  setCreateModalOpen: (open: boolean) => void;
  mergeModalState: MergeModalState;
  openMergeModal: (targetAccountId?: number, sourceAccountId?: number) => void;
  closeMergeModal: () => void;
}

const AccountContext = createContext<AccountContextType | undefined>(undefined);

export const AccountProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { user } = useAuth();
  const [accounts, setAccounts] = useState<AccountItem[]>([]);
  const [activeAccountId, setActiveAccountIdState] = useState<number>(() => {
    const initial = getActiveAccountId();
    setActiveAccountId(initial);
    return initial;
  });
  const [loading, setLoading] = useState(false);
  const [createModalOpen, setCreateModalOpen] = useState(false);
  const [mergeModalState, setMergeModalState] = useState<MergeModalState>({
    open: false,
    targetAccountId: null,
    sourceAccountId: null,
  });

  const refreshAccounts = useCallback(async () => {
    if (!user?.authenticated) {
      setAccounts([]);
      return;
    }
    setLoading(true);
    try {
      const res = await api.get<{ accounts: AccountItem[] }>('/api/accounts');
      const list = Array.isArray(res?.accounts) ? res.accounts : [];
      setAccounts(list);
      if (list.length > 0) {
        const current = getActiveAccountId();
        const exists = list.some((a) => a.id === current);
        if (!exists) {
          const fallback = list.find((a) => a.is_default) || list[0];
          setActiveAccountId(fallback.id);
          setActiveAccountIdState(fallback.id);
        }
      }
    } catch (e) {
      console.error('Failed to load workspace accounts', e);
    } finally {
      setLoading(false);
    }
  }, [user?.authenticated]);

  useEffect(() => {
    refreshAccounts();
  }, [refreshAccounts]);

  const switchAccount = useCallback((id: number) => {
    const cleanId = Number.isFinite(id) && id >= 1 ? Math.floor(id) : 1;
    setActiveAccountId(cleanId);
    setActiveAccountIdState(cleanId);
    window.dispatchEvent(new CustomEvent('account:switched', { detail: { accountId: cleanId } }));
  }, []);

  const openMergeModal = useCallback(
    (targetAccountId?: number, sourceAccountId?: number) => {
      setMergeModalState({
        open: true,
        targetAccountId: targetAccountId ?? activeAccountId,
        sourceAccountId: sourceAccountId ?? null,
      });
    },
    [activeAccountId]
  );

  const closeMergeModal = useCallback(() => {
    setMergeModalState({
      open: false,
      targetAccountId: null,
      sourceAccountId: null,
    });
  }, []);

  const activeAccount = useMemo(
    () => accounts.find((a) => a.id === activeAccountId) || accounts[0] || null,
    [accounts, activeAccountId]
  );

  return (
    <AccountContext.Provider
      value={{
        accounts,
        activeAccount,
        activeAccountId,
        loading,
        switchAccount,
        refreshAccounts,
        createModalOpen,
        setCreateModalOpen,
        mergeModalState,
        openMergeModal,
        closeMergeModal,
      }}
    >
      {children}
    </AccountContext.Provider>
  );
};

export const useAccount = () => {
  const ctx = useContext(AccountContext);
  if (!ctx) throw new Error('useAccount must be used within an AccountProvider');
  return ctx;
};
