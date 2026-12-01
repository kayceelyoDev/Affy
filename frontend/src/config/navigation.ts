import React from 'react';
import {
  LayoutDashboard,
  CalendarDays,
  PlayCircle,
  Video,
  FolderTree,
  Film,
  Sparkles,
  Music,
  HardDrive,
  UploadCloud,
  ShoppingBag,
  BarChart3,
  Clock,
  Settings as SettingsIcon,
  Inbox,
  Wallet,
  Activity,
  Trophy,
  DollarSign,
} from 'lucide-react';

export type NavGroupId =
  | 'Overview'
  | 'Create & Publish'
  | 'Media & Catalog'
  | 'Analytics'
  | 'Growth & Revenue'
  | 'Automation & System';

export interface NavItem {
  name: string;
  shortName?: string;
  description?: string;
  href: string;
  icon: React.ElementType;
  group: NavGroupId;
  badge?: string;
  featureKey?: string;
  keywords?: string[];
}

export const SIDEBAR_GROUPS: NavGroupId[] = [
  'Overview',
  'Create & Publish',
  'Media & Catalog',
  'Analytics',
  'Growth & Revenue',
  'Automation & System',
];

export const NAV_ITEMS: NavItem[] = [
  {
    name: 'Overview',
    description: "Today's pipeline progress, quick actions, and revenue summary",
    href: '/',
    icon: LayoutDashboard,
    group: 'Overview',
    keywords: ['dashboard', 'home', 'pipeline', 'summary'],
  },

  {
    name: "Today's Plan",
    shortName: "Today's Plan",
    description: 'Schedule daily posting slots using winning & discovery products',
    href: '/planner',
    icon: CalendarDays,
    group: 'Create & Publish',
    keywords: ['planner', 'slots', 'points', 'discovery', 'winner'],
  },
  {
    name: 'Video Queue',
    description: 'Preview FFmpeg renders, remix captions, and publish to TikTok',
    href: '/videos',
    icon: Video,
    group: 'Create & Publish',
    keywords: ['renders', 'ffmpeg', 'buffer', 'posts'],
  },
  {
    name: 'Style Studio',
    description: 'Customize text overlays, hooks, transitions, and music timing',
    href: '/styles',
    icon: Sparkles,
    group: 'Create & Publish',
    badge: 'Pro',
    keywords: ['templates', 'editor', 'capcut', 'fonts'],
  },

  {
    name: 'Products',
    description: 'Manage affiliate products, Yellow Basket IDs, and name aliases',
    href: '/products',
    icon: FolderTree,
    group: 'Media & Catalog',
    keywords: ['catalog', 'sku', 'aliases'],
  },
  {
    name: 'Clip Library',
    description: 'Browse product B-roll video clips and remove duplicates',
    href: '/clips',
    icon: Film,
    group: 'Media & Catalog',
    keywords: ['footage', 'thumbnails', 'dedupe'],
  },
  {
    name: 'Music Library',
    description: 'Upload background tracks with automatic BPM beat detection',
    href: '/music',
    icon: Music,
    group: 'Media & Catalog',
    keywords: ['tracks', 'bpm', 'beat'],
  },
  {
    name: 'Storage & Drive',
    description: 'Connect Google Drive folders and monitor local disk cache',
    href: '/storage',
    icon: HardDrive,
    group: 'Media & Catalog',
    keywords: ['google drive', 'cache', 'nvme', 'sync'],
  },

  {
    name: 'Analytics Overview',
    shortName: 'Overview',
    description: 'High-level views, orders, GMV, and cashflow health',
    href: '/analytics',
    icon: BarChart3,
    group: 'Analytics',
    keywords: ['analytics', 'overview', 'summary', 'views', 'gmv'],
  },
  {
    name: "Today's Video Pulse",
    shortName: "Today's Pulse",
    description: 'Live view gains and engagement for today’s published videos',
    href: '/analytics/today',
    icon: Activity,
    group: 'Analytics',
    badge: 'Live',
    keywords: ['today', 'pulse', 'live', 'views', 'zernio', 'realtime'],
  },
  {
    name: 'Video Performance',
    shortName: 'Videos',
    description: 'Ranked video leaderboard with views, watch time, and orders',
    href: '/analytics/videos',
    icon: PlayCircle,
    group: 'Analytics',
    keywords: ['videos', 'leaderboard', 'views', 'watch time', 'engagement', 'zernio', 'buffer'],
  },
  {
    name: 'Revenue & Hooks',
    shortName: 'Revenue & Hooks',
    description: 'Commission breakdown, top products, and winning hook styles',
    href: '/analytics/revenue',
    icon: DollarSign,
    group: 'Analytics',
    keywords: ['revenue', 'cashflow', 'commission', 'products', 'shops', 'hooks', 'attribution'],
  },
  {
    name: 'Points & Scorecards',
    shortName: 'Points & Strategy',
    description: '14-day product scores driving automated slot selection',
    href: '/analytics/points',
    icon: Trophy,
    group: 'Analytics',
    keywords: ['points', 'scorecards', 'ranking', 'winners', 'discovery', 'strategy'],
  },

  {
    name: 'Orders Ledger',
    description: 'Track every affiliate order from unpaid to settled or cancelled',
    href: '/orders',
    icon: ShoppingBag,
    group: 'Growth & Revenue',
    keywords: ['commission', 'gmv', 'settled', 'sales'],
  },
  {
    name: 'Withdrawals',
    description: 'Log commission payouts and attach withdrawal receipts',
    href: '/withdrawals',
    icon: Wallet,
    group: 'Growth & Revenue',
    featureKey: 'feature_withdrawal_tracker',
    keywords: ['payouts', 'withdrawals', 'gcash', 'bank', 'cashout', 'ledger'],
  },
  {
    name: 'Data Upload',
    description: 'Upload daily order screenshots and weekly XLSX exports',
    href: '/upload',
    icon: UploadCloud,
    group: 'Growth & Revenue',
    keywords: ['xlsx', 'screenshots', 'ocr', 'import'],
  },
  {
    name: 'Review Queue',
    description: 'Verify low-confidence OCR screenshot extractions',
    href: '/review',
    icon: Inbox,
    group: 'Growth & Revenue',
    keywords: ['extractions', 'aliases', 'approve'],
  },

  {
    name: 'Schedules',
    description: 'Manage nightly automation cron jobs and Safe Mode rules',
    href: '/schedules',
    icon: Clock,
    group: 'Automation & System',
    keywords: ['cron', 'automation', 'workflow'],
  },
  {
    name: 'Pipeline Runs',
    description: 'Inspect job run history and live execution logs',
    href: '/runs',
    icon: PlayCircle,
    group: 'Automation & System',
    keywords: ['jobs', 'logs', 'sse', 'worker'],
  },
  {
    name: 'Settings',
    description: 'API keys, Telegram bot, workspaces, timezone, and backups',
    href: '/settings',
    icon: SettingsIcon,
    group: 'Automation & System',
    keywords: ['vault', 'telegram', 'secrets', 'accounts', 'scoring'],
  },
];

export const EXTRA_NAV_ITEMS: NavItem[] = [];

export const ALL_COMMAND_ITEMS: NavItem[] = [...NAV_ITEMS, ...EXTRA_NAV_ITEMS];

export interface CommandQuickAction {
  id: string;
  name: string;
  group: string;
  href?: string;
  action?: 'toggle_theme';
}

export const COMMAND_QUICK_ACTIONS: CommandQuickAction[] = [
  {
    id: 'qa-points-settings',
    name: 'Configure Points & Planner Rules',
    group: 'Quick Actions',
    href: '/settings?tab=scoring',
  },
  {
    id: 'qa-tg-analytics',
    name: 'Configure Telegram Analytics Alerts',
    group: 'Quick Actions',
    href: '/settings?tab=telegram',
  },
  {
    id: 'qa-analytics-today',
    name: "Open Today's Video Pulse",
    group: 'Quick Actions',
    href: '/analytics/today',
  },
  {
    id: 'qa-analytics-videos',
    name: 'Open Video Performance Leaderboard',
    group: 'Quick Actions',
    href: '/analytics/videos',
  },
  {
    id: 'qa-analytics-points',
    name: 'Jump to Product Points Leaderboard',
    group: 'Quick Actions',
    href: '/analytics/points',
  },
  {
    id: 'qa-toggle-theme',
    name: 'Toggle Light / Dark Theme',
    group: 'Quick Actions',
    action: 'toggle_theme',
  },
];

export const MOBILE_BOTTOM_TABS = [
  { name: 'Overview', href: '/', icon: LayoutDashboard },
  { name: 'Plan', href: '/planner', icon: CalendarDays },
  { name: 'Videos', href: '/videos', icon: Video },
  { name: 'Analytics', href: '/analytics', icon: BarChart3 },
];

export interface NavContext {
  item: NavItem;
  group: NavGroupId;
  siblings: NavItem[];
  showSectionNav: boolean;
}

const SECTION_NAV_ENABLED_GROUPS: Set<NavGroupId> = new Set([
  'Create & Publish',
  'Media & Catalog',
  'Analytics',
  'Growth & Revenue',
  'Automation & System',
]);

export function getNavContext(
  pathname: string,
  features?: Record<string, boolean>
): NavContext {
  const cleanPath = (pathname || '/').split('?')[0] || '/';
  const found =
    ALL_COMMAND_ITEMS.find((n) => n.href === cleanPath) ||
    NAV_ITEMS[0];

  const siblings = NAV_ITEMS.filter(
    (n) =>
      n.group === found.group &&
      (!n.featureKey || (features ? features[n.featureKey] !== false : n.href === cleanPath))
  );
  // Show contextual horizontal workflow bar on multi-page workflow groups
  // excluding fullscreen studio canvas & settings (which has its own 2-column sub-nav)
  const showSectionNav =
    SECTION_NAV_ENABLED_GROUPS.has(found.group) &&
    cleanPath !== '/styles' &&
    cleanPath !== '/settings' &&
    siblings.length > 1;

  return {
    item: found,
    group: found.group,
    siblings,
    showSectionNav,
  };
}
