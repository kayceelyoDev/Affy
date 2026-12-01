import React, { useState, useEffect, useMemo } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import {
  PanelLeftClose,
  PanelLeftOpen,
  Sun,
  Moon,
  Search,
  LogOut,
  Menu,
  X,
  Command,
  ChevronRight,
  UploadCloud,
  Sparkles,
  Clock,
} from 'lucide-react';
import { cn, Button } from '../ui';
import { useAuth } from '../../context/AuthContext';
import { useAccount } from '../../context/AccountContext';
import { useWorkspace } from '../../context/WorkspaceContext';
import { api } from '../../api/client';
import {
  ALL_COMMAND_ITEMS,
  COMMAND_QUICK_ACTIONS,
  MOBILE_BOTTOM_TABS,
  NAV_ITEMS,
  SIDEBAR_GROUPS,
  getNavContext,
} from '../../config/navigation';
import { AccountSwitcher } from '../accounts/AccountSwitcher';
import { MascotLogo } from '../brand/MascotLogo';
import { NotificationBell } from '../notifications/NotificationBell';

interface SidebarLiveBadges {
  pendingReviews: number;
  uploadDue: boolean;
  plannedSlots: number;
}

export const Shell: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [collapsed, setCollapsed] = useState(false);
  const [dark, setDark] = useState(() => {
    try {
      if (typeof window !== 'undefined' && typeof localStorage !== 'undefined') {
        return localStorage.getItem('autopilot_theme') === 'dark';
      }
      return false;
    } catch {
      return false;
    }
  });
  const [cmdOpen, setCmdOpen] = useState(false);
  const [cmdQuery, setCmdQuery] = useState('');
  const [cmdActiveIdx, setCmdActiveIdx] = useState(0);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [badges, setBadges] = useState<SidebarLiveBadges>({
    pendingReviews: 0,
    uploadDue: false,
    plannedSlots: 0,
  });

  const location = useLocation();
  const navigate = useNavigate();
  const { user, logout, setLoginModalOpen } = useAuth();
  const { activeAccountId, activeAccount } = useAccount();
  const { timezone, liveClock, features } = useWorkspace();

  useEffect(() => {
    if (typeof document === 'undefined') return;
    const root = document.documentElement;
    if (dark) {
      root.classList.add('dark');
      try {
        localStorage.setItem('autopilot_theme', 'dark');
      } catch {}
    } else {
      root.classList.remove('dark');
      try {
        localStorage.setItem('autopilot_theme', 'light');
      } catch {}
    }
  }, [dark]);

  // Subtle non-blocking live counters for Review Queue, Upload Due & Daily Plan
  useEffect(() => {
    let cancelled = false;
    const loadBadges = async () => {
      try {
        const [revRes, upRes, planRes] = await Promise.allSettled([
          api.get<any>('/api/ingest/review-queue'),
          api.get<any>('/api/analytics/upload-status'),
          api.get<any>('/api/planner/today'),
        ]);
        if (cancelled) return;
        const revVal = revRes.status === 'fulfilled' ? revRes.value : null;
        const pendingReviews = Array.isArray(revVal?.items)
          ? revVal.items.length
          : typeof revVal?.count === 'number'
            ? revVal.count
            : Array.isArray(revVal)
              ? revVal.length
              : 0;
        const upVal = upRes.status === 'fulfilled' ? upRes.value : null;
        const uploadDue = Boolean(upVal?.daily_screenshot_due || upVal?.weekly_xlsx_due);
        const planVal = planRes.status === 'fulfilled' ? planRes.value : null;
        const plannedSlots = Array.isArray(planVal?.slots) ? planVal.slots.length : 0;
        setBadges({ pendingReviews, uploadDue, plannedSlots });
      } catch {
        /* silently ignore when offline or unauthenticated */
      }
    };
    loadBadges();
    return () => {
      cancelled = true;
    };
  }, [activeAccountId, location.pathname]);

  useEffect(() => {
    setMobileNavOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCmdQuery('');
        setCmdActiveIdx(0);
        setCmdOpen((prev) => !prev);
      }
      if (e.key === 'Escape') {
        setCmdOpen(false);
        setMobileNavOpen(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  const navContext = useMemo(
    () => getNavContext(location.pathname, features),
    [location.pathname, features]
  );
  const CurrentIcon = navContext.item.icon;
  const isFullBleedCanvas = location.pathname === '/styles';

  const visibleCommandItems = useMemo(
    () => ALL_COMMAND_ITEMS.filter((i) => !i.featureKey || features[i.featureKey] !== false),
    [features]
  );

  const commandResults = useMemo(() => {
    const q = cmdQuery.trim().toLowerCase();
    const pages = !q
      ? visibleCommandItems
      : visibleCommandItems.filter(
          (i) =>
            i.name.toLowerCase().includes(q) ||
            i.group.toLowerCase().includes(q) ||
            (i.keywords || []).some((k) => k.includes(q))
        );
    const actions = !q
      ? COMMAND_QUICK_ACTIONS
      : COMMAND_QUICK_ACTIONS.filter(
          (a) =>
            a.name.toLowerCase().includes(q) ||
            a.group.toLowerCase().includes(q)
        );
    return {
      pages,
      actions,
      combined: [
        ...pages.map((p) => ({
          kind: 'page' as const,
          id: p.href,
          label: p.name,
          description: p.description,
          group: p.group,
          icon: p.icon,
          href: p.href,
        })),
        ...actions.map((a) => ({
          kind: 'action' as const,
          id: a.id,
          label: a.name,
          description: undefined,
          group: a.group,
          href: a.href,
          action: a.action,
        })),
      ],
    };
  }, [cmdQuery, visibleCommandItems]);

  const executeCommandEntry = (entry: (typeof commandResults.combined)[number]) => {
    setCmdOpen(false);
    if (entry.kind === 'page' || entry.href) {
      if (entry.href) navigate(entry.href);
    } else if (entry.action === 'toggle_theme') {
      setDark((prev) => !prev);
    }
  };

  const renderBadgePill = (href: string, defaultBadge?: string) => {
    if (href === '/review' && badges.pendingReviews > 0) {
      return (
        <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded-full bg-amber-500/15 text-amber-700 dark:text-amber-300 tabular-nums">
          {badges.pendingReviews}
        </span>
      );
    }
    if (href === '/upload' && badges.uploadDue) {
      return <span className="w-2 h-2 rounded-full bg-amber-500 shrink-0" title="Upload due" />;
    }
    if (href === '/planner' && badges.plannedSlots > 0) {
      return (
        <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded-full bg-neutral-200/80 dark:bg-white/10 text-neutral-600 dark:text-neutral-300 tabular-nums">
          {badges.plannedSlots}
        </span>
      );
    }
    if (defaultBadge) {
      return (
        <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded-full bg-sky-50 text-sky-600 dark:bg-sky-500/15 dark:text-sky-400">
          {defaultBadge}
        </span>
      );
    }
    return null;
  };

  const renderNavGroups = (isMobileDrawer = false) => (
    <div className="space-y-4 py-1">
      {SIDEBAR_GROUPS.map((group) => {
        const items = NAV_ITEMS.filter(
          (i) => i.group === group && (!i.featureKey || features[i.featureKey] !== false)
        );
        if (items.length === 0) return null;
        const showGroupLabel = (!collapsed || isMobileDrawer) && group !== 'Overview';
        return (
          <div
            key={group}
            className={cn(
              'space-y-1',
              group !== 'Overview' && 'pt-2 border-t border-black/[0.045] dark:border-white/[0.05]'
            )}
          >
            {showGroupLabel && (
              <div className="px-3 pb-0.5 text-[10px] font-semibold uppercase tracking-wider text-neutral-400 dark:text-neutral-500">
                {group}
              </div>
            )}
            <div className="space-y-0.5">
              {items.map((item) => {
                const active = location.pathname === item.href;
                const Icon = item.icon;
                return (
                  <Link
                    key={item.href}
                    to={item.href}
                    onClick={() => isMobileDrawer && setMobileNavOpen(false)}
                    className={cn(
                      'relative flex items-center justify-between gap-2.5 px-3 py-2 text-[13px] rounded-xl transition-standard group',
                      isMobileDrawer && 'min-h-[42px]',
                      active
                        ? 'bg-[var(--raised)] text-[var(--text-primary)] font-semibold shadow-sm hairline-border'
                        : 'text-neutral-600 dark:text-neutral-400 font-medium hover:bg-black/[0.04] dark:hover:bg-white/[0.05] hover:text-neutral-950 dark:hover:text-white',
                      collapsed && !isMobileDrawer && 'justify-center px-0'
                    )}
                    title={collapsed && !isMobileDrawer ? `${item.name}${item.description ? ` — ${item.description}` : ''}` : item.description}
                  >
                    {active && (!collapsed || isMobileDrawer) && (
                      <span
                        className="absolute left-0 top-2 bottom-2 w-[3px] rounded-r-full bg-sky-500"
                        aria-hidden="true"
                      />
                    )}
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Icon
                        size={16}
                        className={cn(
                          'shrink-0 transition-opacity',
                          active
                            ? 'text-neutral-950 dark:text-white'
                            : 'text-neutral-400 dark:text-neutral-500 group-hover:text-neutral-700 dark:group-hover:text-neutral-300'
                        )}
                      />
                      {(!collapsed || isMobileDrawer) && (
                        <span className="truncate">{item.name}</span>
                      )}
                    </div>
                    {(!collapsed || isMobileDrawer) && renderBadgePill(item.href, item.badge)}
                  </Link>
                );
              })}
            </div>
          </div>
        );
      })}
    </div>
  );

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[var(--bg)] text-[var(--text-primary)]">
      {/* Desktop Notion/Linear-Style Workflow Sidebar */}
      <aside
        className={cn(
          'hidden md:flex flex-col hairline-r bg-[var(--surface)] transition-standard z-20 shrink-0',
          collapsed ? 'w-16' : 'w-64'
        )}
      >
        {/* Brand Header */}
        <div className="flex h-14 items-center justify-between px-3.5 hairline-b">
          {!collapsed ? (
            <Link to="/" className="hover:opacity-90 transition-opacity">
              <MascotLogo size={24} withWordmark subtitle="Creator Studio" />
            </Link>
          ) : (
            <Link to="/" className="mx-auto" title="Autopilot">
              <MascotLogo size={22} />
            </Link>
          )}
          {!collapsed && (
            <button
              onClick={() => setCollapsed(true)}
              className="p-1.5 rounded-lg text-neutral-400 hover:text-neutral-900 dark:hover:text-white hover:bg-black/[0.04] dark:hover:bg-white/[0.06] transition-standard"
              aria-label="Collapse sidebar"
              title="Collapse sidebar"
            >
              <PanelLeftClose size={16} />
            </button>
          )}
        </div>

        {collapsed && (
          <div className="px-2 pt-2.5 flex justify-center">
            <button
              onClick={() => setCollapsed(false)}
              className="p-1.5 rounded-lg text-neutral-400 hover:text-neutral-900 dark:hover:text-white hover:bg-black/[0.04] dark:hover:bg-white/[0.06] transition-standard"
              aria-label="Expand sidebar"
              title="Expand sidebar"
            >
              <PanelLeftOpen size={16} />
            </button>
          </div>
        )}

        {/* Active Account Switcher */}
        <div className={cn('px-2.5 pt-2.5 pb-1', collapsed && 'px-2 flex justify-center')}>
          <AccountSwitcher collapsed={collapsed} />
        </div>

        {/* Workflow Navigation */}
        <nav className="flex-1 overflow-y-auto px-2.5 py-2">{renderNavGroups(false)}</nav>

        {/* Footer controls */}
        <div className="p-3 hairline-t flex items-center justify-between gap-2">
          {!collapsed && (
            <div className="flex items-center gap-1.5 text-[11px] text-neutral-500 dark:text-neutral-400 font-medium truncate pr-1">
              <span
                className="w-1.5 h-1.5 rounded-full shrink-0"
                style={{ backgroundColor: activeAccount?.color || '#10b981' }}
              />
              <span className="truncate">{activeAccount?.name || 'Main Account'}</span>
            </div>
          )}
          <div className={cn('flex items-center gap-1', collapsed && 'mx-auto')}>
            <Button
              variant="ghost"
              size="sm"
              className="p-1.5 h-8 w-8 rounded-lg"
              onClick={() => setDark(!dark)}
              aria-label="Toggle theme"
              title={dark ? 'Switch to Light Mode' : 'Switch to Dark Mode'}
            >
              {dark ? <Sun size={15} /> : <Moon size={15} />}
            </Button>
          </div>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">
        {/* Top Frosted Breadcrumb Header */}
        <header className="flex h-14 items-center justify-between gap-3 px-3.5 sm:px-6 hairline-b bg-[var(--surface)]/85 glass-chrome z-10 shrink-0">
          <div className="flex items-center gap-2 sm:gap-2.5 min-w-0">
            {/* Mobile Hamburger */}
            <button
              onClick={() => setMobileNavOpen(true)}
              className="md:hidden p-1.5 -ml-1 text-neutral-600 dark:text-neutral-300 hover:bg-black/[0.05] dark:hover:bg-white/[0.08] rounded-xl transition-standard shrink-0"
              aria-label="Open navigation menu"
            >
              <Menu size={18} />
            </button>

            <Link to="/" className="md:hidden shrink-0">
              <MascotLogo size={20} />
            </Link>

            <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 min-w-0 text-xs sm:text-[13px]">
              <CurrentIcon
                size={15}
                className="hidden sm:inline-block text-neutral-400 dark:text-neutral-500 shrink-0"
              />
              {navContext.group !== 'Overview' && (
                <>
                  <span className="hidden lg:inline text-neutral-400 dark:text-neutral-500 font-medium truncate">
                    {navContext.group}
                  </span>
                  <ChevronRight
                    size={13}
                    className="hidden lg:inline text-neutral-300 dark:text-neutral-600 shrink-0"
                  />
                </>
              )}
              <span className="font-semibold text-neutral-900 dark:text-white truncate">
                {navContext.item.name}
              </span>
            </nav>
          </div>

          {/* Global Utility Bar */}
          <div className="flex items-center gap-2 sm:gap-2.5 shrink-0">
            <button
              type="button"
              onClick={() => {
                setCmdQuery('');
                setCmdActiveIdx(0);
                setCmdOpen(true);
              }}
              className="hidden sm:flex items-center justify-between gap-3 w-48 lg:w-64 h-9 px-3 rounded-full hairline-border bg-[#F8FAFC] dark:bg-white/[0.05] text-xs text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200 hover:bg-neutral-100/80 dark:hover:bg-white/[0.08] transition-standard cursor-pointer"
            >
              <span className="inline-flex items-center gap-2 truncate">
                <Search size={13.5} className="shrink-0" />
                <span className="truncate">Search pages &amp; actions...</span>
              </span>
              <span className="inline-flex items-center gap-0.5 text-[10px] font-medium px-1.5 py-0.5 rounded-md bg-white dark:bg-white/10 text-neutral-500 dark:text-neutral-400 hairline-border shrink-0">
                <Command size={10} />K
              </span>
            </button>

            <button
              type="button"
              onClick={() => {
                setCmdQuery('');
                setCmdActiveIdx(0);
                setCmdOpen(true);
              }}
              className="sm:hidden p-1.5 rounded-xl text-neutral-500 hover:bg-black/[0.05] dark:hover:bg-white/[0.08]"
              aria-label="Search"
            >
              <Search size={16} />
            </button>

            <Link
              to="/settings?tab=regional"
              className="hidden xl:inline-flex items-center gap-1.5 h-8 px-3 rounded-full text-xs font-medium hairline-border bg-[var(--raised)] text-neutral-700 dark:text-neutral-200 hover:bg-neutral-50 dark:hover:bg-white/[0.07] transition-standard tabular-nums"
              title={`Active workspace timezone: ${timezone}. Click to configure regional settings.`}
            >
              <Clock size={13} className="text-sky-500 shrink-0" />
              <span>{liveClock}</span>
              <span className="text-neutral-400 dark:text-neutral-500">·</span>
              <span className="text-neutral-500 dark:text-neutral-400 truncate max-w-[115px]">{timezone}</span>
            </Link>

            <Link
              to="/upload"
              className="hidden lg:inline-flex items-center gap-1.5 h-8 px-3 rounded-full text-xs font-medium hairline-border bg-[var(--raised)] text-neutral-700 dark:text-neutral-200 hover:bg-neutral-50 dark:hover:bg-white/[0.07] transition-standard"
              title="Upload TikTok screenshots or XLSX exports"
            >
              <UploadCloud size={13.5} className="text-sky-500" />
              <span>Upload Data</span>
              {badges.uploadDue && <span className="w-1.5 h-1.5 rounded-full bg-amber-500" />}
            </Link>

            <div className="md:hidden">
              <AccountSwitcher compact />
            </div>

            <NotificationBell key={activeAccountId} />

            <button
              type="button"
              onClick={() => setDark(!dark)}
              className="md:hidden p-1.5 rounded-xl text-neutral-500 hover:bg-black/[0.05] dark:hover:bg-white/[0.08]"
              aria-label="Toggle theme"
            >
              {dark ? <Sun size={16} /> : <Moon size={16} />}
            </button>

            {user?.authenticated ? (
              <div className="flex items-center gap-1.5 pl-0.5">
                <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-emerald-50 dark:bg-emerald-500/10 border border-emerald-200/70 dark:border-emerald-500/20 text-xs font-medium text-emerald-700 dark:text-emerald-400">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse shrink-0" />
                  <span className="truncate max-w-[75px] sm:max-w-none">{user.username}</span>
                </div>
                <button
                  onClick={logout}
                  className="p-1.5 rounded-xl text-neutral-400 hover:text-neutral-900 dark:hover:text-white hover:bg-black/[0.04] dark:hover:bg-white/[0.06] transition-standard"
                  title="Sign out"
                >
                  <LogOut size={15} />
                </button>
              </div>
            ) : (
              <Button
                variant="primary"
                size="sm"
                onClick={() => setLoginModalOpen(true)}
                className="rounded-full px-3.5"
              >
                Sign In
              </Button>
            )}
          </div>
        </header>

        {/* Contextual Workflow Sub-Nav Tabs */}
        {navContext.showSectionNav && (
          <div
            aria-label={`${navContext.group} workflow navigation`}
            className="flex items-center gap-1.5 px-3.5 sm:px-6 py-2 hairline-b bg-[var(--surface)]/70 overflow-x-auto no-scrollbar shrink-0"
          >
            <span className="text-[10px] font-semibold uppercase tracking-wider text-neutral-400 dark:text-neutral-500 mr-1 shrink-0 hidden sm:inline">
              {navContext.group}:
            </span>
            {navContext.siblings.map((sib) => {
              const sibActive = location.pathname === sib.href;
              const SibIcon = sib.icon;
              return (
                <Link
                  key={sib.href}
                  to={sib.href}
                  title={sib.description}
                  className={cn(
                    'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium whitespace-nowrap transition-standard shrink-0',
                    sibActive
                      ? 'bg-[var(--raised)] text-[var(--text-primary)] font-semibold shadow-sm hairline-border'
                      : 'text-neutral-500 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white hover:bg-black/[0.04] dark:hover:bg-white/[0.05]'
                  )}
                >
                  <SibIcon size={12.5} className={sibActive ? 'text-sky-500' : 'text-neutral-400'} />
                  <span>{sib.shortName || sib.name}</span>
                </Link>
              );
            })}
          </div>
        )}

        {/* Main Scrollable Canvas */}
        <main
          className={cn(
            'flex-1 overflow-y-auto min-w-0',
            isFullBleedCanvas ? 'p-0 sm:p-2 pb-20 md:pb-2' : 'p-3.5 sm:p-6 lg:p-7 pb-24 md:pb-10'
          )}
        >
          {children}
        </main>
      </div>

      {/* Mobile Slide-Over Drawer */}
      {mobileNavOpen && (
        <div
          className="fixed inset-0 z-50 md:hidden bg-black/45 backdrop-blur-sm animate-in fade-in duration-150"
          onClick={() => setMobileNavOpen(false)}
        >
          <div
            className="fixed inset-y-0 left-0 w-72 max-w-[85vw] bg-[var(--surface)] border-r hairline-border shadow-2xl flex flex-col p-4 animate-in slide-in-from-left duration-200"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex h-11 items-center justify-between hairline-b pb-3 mb-2">
              <MascotLogo size={24} withWordmark subtitle="Creator Studio" />
              <button
                onClick={() => setMobileNavOpen(false)}
                className="p-1.5 rounded-xl text-neutral-400 hover:text-neutral-900 dark:hover:text-white hover:bg-black/[0.05] dark:hover:bg-white/[0.08]"
                aria-label="Close menu"
              >
                <X size={18} />
              </button>
            </div>

            <div className="pb-2.5 mb-1 hairline-b">
              <AccountSwitcher onAfterAction={() => setMobileNavOpen(false)} />
            </div>

            <nav className="flex-1 overflow-y-auto py-1">{renderNavGroups(true)}</nav>

            <div className="pt-3 hairline-t flex items-center justify-between text-xs text-neutral-500">
              <button
                type="button"
                onClick={() => setDark(!dark)}
                className="inline-flex items-center gap-2 px-2.5 py-1.5 rounded-xl hover:bg-black/[0.04] dark:hover:bg-white/[0.06]"
              >
                {dark ? <Sun size={15} /> : <Moon size={15} />}
                <span>{dark ? 'Light Mode' : 'Dark Mode'}</span>
              </button>
              {user?.authenticated && (
                <button
                  onClick={() => {
                    setMobileNavOpen(false);
                    logout();
                  }}
                  className="text-xs text-rose-500 font-medium inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl hover:bg-rose-50 dark:hover:bg-rose-500/10"
                >
                  <LogOut size={13} />
                  <span>Sign Out</span>
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Mobile Frosted Bottom Navigation Bar */}
      <nav
        className="md:hidden fixed bottom-0 left-0 right-0 z-40 h-16 bg-white/90 dark:bg-[#0F0F13]/90 border-t hairline-border glass-chrome flex items-center justify-around px-1 pb-[env(safe-area-inset-bottom)]"
        aria-label="Mobile Navigation"
      >
        {MOBILE_BOTTOM_TABS.map((tab) => {
          const active = location.pathname === tab.href;
          const Icon = tab.icon;
          return (
            <Link
              key={tab.href}
              to={tab.href}
              className={cn(
                'flex flex-col items-center justify-center flex-1 h-full py-1 text-[10px] font-medium transition-colors select-none',
                active
                  ? 'text-neutral-950 dark:text-white font-semibold'
                  : 'text-neutral-400 dark:text-neutral-500'
              )}
            >
              <div
                className={cn(
                  'px-3 py-1 rounded-full mb-0.5 transition-colors',
                  active && 'bg-neutral-900/5 dark:bg-white/10'
                )}
              >
                <Icon size={17} />
              </div>
              <span>{tab.name}</span>
            </Link>
          );
        })}

        <button
          type="button"
          onClick={() => setMobileNavOpen(true)}
          className={cn(
            'flex flex-col items-center justify-center flex-1 h-full py-1 text-[10px] font-medium transition-colors select-none',
            mobileNavOpen || !MOBILE_BOTTOM_TABS.some((t) => t.href === location.pathname)
              ? 'text-sky-600 dark:text-sky-400 font-semibold'
              : 'text-neutral-400 dark:text-neutral-500'
          )}
          aria-label="Open all pages"
        >
          <div className="px-3 py-1 rounded-full mb-0.5">
            <Menu size={17} />
          </div>
          <span>More</span>
        </button>
      </nav>

      {/* Upgraded Command Palette (Pages + Quick Actions + Keyboard Nav) */}
      {cmdOpen && (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center pt-14 sm:pt-24 bg-black/45 backdrop-blur-sm px-3"
          onClick={() => setCmdOpen(false)}
        >
          <div
            className="w-full max-w-lg rounded-2xl hairline-border bg-[var(--raised)] shadow-2xl p-3.5 overflow-hidden animate-in fade-in zoom-in-95 duration-150"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center gap-2.5 hairline-b pb-3 mb-2 px-1">
              <Search size={16} className="text-neutral-400 shrink-0" />
              <input
                autoFocus
                value={cmdQuery}
                onChange={(e) => {
                  setCmdQuery(e.target.value);
                  setCmdActiveIdx(0);
                }}
                onKeyDown={(e) => {
                  const total = commandResults.combined.length;
                  if (total === 0) return;
                  if (e.key === 'ArrowDown') {
                    e.preventDefault();
                    setCmdActiveIdx((prev) => (prev + 1) % total);
                  } else if (e.key === 'ArrowUp') {
                    e.preventDefault();
                    setCmdActiveIdx((prev) => (prev - 1 + total) % total);
                  } else if (e.key === 'Enter') {
                    e.preventDefault();
                    const picked = commandResults.combined[cmdActiveIdx] || commandResults.combined[0];
                    if (picked) executeCommandEntry(picked);
                  }
                }}
                placeholder="Jump to page or run a workspace action..."
                className="w-full text-sm bg-transparent border-none outline-none text-current"
              />
              <kbd className="text-[10px] bg-neutral-100 dark:bg-white/10 px-1.5 py-0.5 rounded font-mono text-neutral-500">
                ESC
              </kbd>
            </div>
            <div className="max-h-80 overflow-y-auto space-y-1">
              {commandResults.combined.length === 0 ? (
                <div className="py-8 text-center text-xs text-neutral-400">
                  No matching pages or actions found.
                </div>
              ) : (
                commandResults.combined.map((entry, idx) => {
                  const isActive = idx === cmdActiveIdx;
                  const EntryIcon = entry.kind === 'page' ? entry.icon : Sparkles;
                  return (
                    <button
                      key={entry.id}
                      type="button"
                      onMouseEnter={() => setCmdActiveIdx(idx)}
                      onClick={() => executeCommandEntry(entry)}
                      className={cn(
                        'w-full flex items-center justify-between px-3 py-2 text-xs rounded-xl transition-standard text-left cursor-pointer',
                        isActive
                          ? 'bg-neutral-100 dark:bg-white/[0.08] text-neutral-950 dark:text-white'
                          : 'text-neutral-700 dark:text-neutral-300 hover:bg-neutral-50 dark:hover:bg-white/[0.04]'
                      )}
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <EntryIcon
                          size={14}
                          className={cn(
                            'shrink-0',
                            entry.kind === 'action' ? 'text-sky-500' : 'text-neutral-500'
                          )}
                        />
                        <div className="min-w-0">
                          <div className="font-medium truncate">{entry.label}</div>
                          {entry.description && (
                            <div className="text-[10.5px] text-neutral-400 truncate">
                              {entry.description}
                            </div>
                          )}
                        </div>
                      </div>
                      <span className="text-[10px] text-neutral-400 shrink-0 ml-2">{entry.group}</span>
                    </button>
                  );
                })
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
