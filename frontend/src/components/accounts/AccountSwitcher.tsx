import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Check, ChevronDown, GitMerge, Plus, Settings2, Users } from 'lucide-react';
import { cn } from '../ui';
import { useAccount } from '../../context/AccountContext';

interface AccountSwitcherProps {
  collapsed?: boolean;
  compact?: boolean;
  onAfterAction?: () => void;
}

export const AccountSwitcher: React.FC<AccountSwitcherProps> = ({
  collapsed = false,
  compact = false,
  onAfterAction,
}) => {
  const {
    accounts,
    activeAccount,
    activeAccountId,
    switchAccount,
    setCreateModalOpen,
    openMergeModal,
  } = useAccount();

  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const handleOutside = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', handleOutside);
    window.addEventListener('keydown', handleEsc);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      window.removeEventListener('keydown', handleEsc);
    };
  }, [open]);

  const currentColor = activeAccount?.color || '#0ea5e9';
  const currentName = activeAccount?.name || `Account #${activeAccountId}`;
  const currentSub = activeAccount?.handle || (activeAccount?.is_default ? 'Main Workspace' : `Account #${activeAccountId}`);

  return (
    <div ref={rootRef} className={cn('relative', compact ? '' : 'w-full')}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        title={collapsed ? `Workspace: ${currentName}` : undefined}
        className={cn(
          'flex items-center gap-2.5 rounded-xl border transition-standard text-left cursor-pointer select-none',
          'bg-neutral-50/90 dark:bg-white/[0.04] border-black/[0.07] dark:border-white/[0.08]',
          'hover:bg-neutral-100/90 dark:hover:bg-white/[0.08]',
          compact
            ? 'px-2.5 py-1.5 h-8 max-w-[165px]'
            : collapsed
            ? 'w-10 h-10 mx-auto justify-center p-0'
            : 'w-full px-2.5 py-2'
        )}
      >
        <span
          className="w-2.5 h-2.5 rounded-full shrink-0 ring-2 ring-white dark:ring-[#111116]"
          style={{ backgroundColor: currentColor }}
        />

        {!collapsed && (
          <>
            <div className="min-w-0 flex-1">
              <div className={cn('font-semibold text-neutral-900 dark:text-neutral-100 truncate', compact ? 'text-xs' : 'text-[12.5px] leading-tight')}>
                {currentName}
              </div>
              {!compact && (
                <div className="text-[10.5px] text-neutral-500 dark:text-neutral-400 truncate mt-0.5">
                  {currentSub}
                </div>
              )}
            </div>
            <ChevronDown
              size={14}
              className={cn(
                'text-neutral-400 shrink-0 transition-transform',
                open && 'rotate-180'
              )}
            />
          </>
        )}
      </button>

      {open && (
        <div
          className={cn(
            'absolute z-50 mt-1.5 rounded-2xl border border-black/[0.08] dark:border-white/[0.1] bg-white dark:bg-[#17171D] shadow-xl overflow-hidden',
            collapsed ? 'left-0 w-72' : compact ? 'right-0 w-72' : 'left-0 right-0 min-w-[240px]'
          )}
        >
          <div className="px-3 py-2 border-b border-black/[0.06] dark:border-white/[0.07] flex items-center justify-between">
            <span className="text-[10.5px] font-semibold uppercase tracking-wider text-neutral-500 dark:text-neutral-400 flex items-center gap-1.5">
              <Users size={11} /> Workspaces ({accounts.length})
            </span>
            <Link
              to="/settings?tab=accounts"
              onClick={() => {
                setOpen(false);
                onAfterAction?.();
              }}
              className="text-[11px] font-medium text-sky-600 dark:text-sky-400 hover:underline flex items-center gap-1"
            >
              <Settings2 size={11} /> Manage
            </Link>
          </div>

          <div className="max-h-60 overflow-y-auto py-1 divide-y divide-black/[0.03] dark:divide-white/[0.04]">
            {accounts.map((acc) => {
              const selected = acc.id === activeAccountId;
              return (
                <button
                  key={acc.id}
                  type="button"
                  onClick={() => {
                    switchAccount(acc.id);
                    setOpen(false);
                    onAfterAction?.();
                  }}
                  className={cn(
                    'w-full px-3 py-2 flex items-center gap-2.5 text-left transition-colors cursor-pointer',
                    selected
                      ? 'bg-sky-50/70 dark:bg-sky-500/10'
                      : 'hover:bg-neutral-50 dark:hover:bg-white/[0.04]'
                  )}
                >
                  <span
                    className="w-2.5 h-2.5 rounded-full shrink-0"
                    style={{ backgroundColor: acc.color || '#0ea5e9' }}
                  />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <span className="text-xs font-semibold text-neutral-900 dark:text-neutral-100 truncate">
                        {acc.name}
                      </span>
                      {acc.is_default && (
                        <span className="text-[9.5px] px-1.5 py-0.2 rounded bg-neutral-100 dark:bg-white/10 text-neutral-600 dark:text-neutral-300 font-medium">
                          Main
                        </span>
                      )}
                    </div>
                    <div className="text-[10.5px] text-neutral-500 dark:text-neutral-400 truncate">
                      {acc.handle || `#${acc.id}`} • {acc.configured_services_count}/5 creds
                      {acc.linked_services_count > 0 ? ` (${acc.linked_services_count} linked)` : ''}
                    </div>
                  </div>
                  {selected && <Check size={14} className="text-sky-600 dark:text-sky-400 shrink-0" />}
                </button>
              );
            })}
          </div>

          <div className="p-2 border-t border-black/[0.06] dark:border-white/[0.07] bg-neutral-50/70 dark:bg-white/[0.02] space-y-1">
            <button
              type="button"
              onClick={() => {
                setOpen(false);
                setCreateModalOpen(true);
                onAfterAction?.();
              }}
              className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-xs font-medium text-neutral-800 dark:text-neutral-200 hover:bg-black/[0.05] dark:hover:bg-white/[0.07] transition-colors cursor-pointer"
            >
              <Plus size={14} className="text-emerald-500" />
              Create New Account
            </button>
            {accounts.length > 1 && (
              <button
                type="button"
                onClick={() => {
                  setOpen(false);
                  openMergeModal(activeAccountId);
                  onAfterAction?.();
                }}
                className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-xs font-medium text-neutral-800 dark:text-neutral-200 hover:bg-black/[0.05] dark:hover:bg-white/[0.07] transition-colors cursor-pointer"
              >
                <GitMerge size={14} className="text-sky-500" />
                Merge Credentials into Current
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
