import { describe, it, expect, vi } from 'vitest';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { StaticRouter } from 'react-router-dom/server';

vi.mock('../context/AccountContext', () => ({
  useAccount: () => ({
    accounts: [
      { id: 1, slug: 'main', name: 'Main Account', handle: '@demo_creator', color: '#0ea5e9', is_default: true, is_active: true },
    ],
    activeAccount: { id: 1, slug: 'main', name: 'Main Account', handle: '@demo_creator', color: '#0ea5e9', is_default: true, is_active: true },
    activeAccountId: 1,
    loading: false,
    switchAccount: () => {},
    refreshAccounts: async () => {},
    createModalOpen: false,
    setCreateModalOpen: () => {},
    mergeModalState: { open: false, targetAccountId: null, sourceAccountId: null },
    openMergeModal: () => {},
    closeMergeModal: () => {},
  }),
}));

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    user: { username: 'admin', authenticated: true, csrf_token: 'test-csrf' },
    loading: false,
    loginModalOpen: false,
    setLoginModalOpen: () => {},
    login: async () => {},
    logout: async () => {},
    refresh: async () => {},
  }),
}));

import { SIDEBAR_GROUPS, getNavContext } from '../config/navigation';
import { Shell } from '../components/layout/Shell';
import { DashboardPage } from '../pages/Dashboard';
import { OrdersPage } from '../pages/Orders';
import { ProductsPage } from '../pages/Products';
import { UploadPage } from '../pages/Upload';
import { SchedulesPage } from '../pages/Schedules';
import { RunsPage } from '../pages/Runs';
import { VideosPage } from '../pages/Videos';
import { ClipsPage } from '../pages/Clips';
import { MusicLibraryPage } from '../pages/MusicLibrary';
import { StoragePage } from '../pages/Storage';
import { ReviewQueuePage } from '../pages/ReviewQueue';

describe('SaaS Navigation Architecture & Workflow Grouping', () => {
  it('defines the 6 workflow groups cleanly and excludes /design', () => {
    expect(SIDEBAR_GROUPS).toEqual([
      'Overview',
      'Create & Publish',
      'Media & Catalog',
      'Analytics',
      'Growth & Revenue',
      'Automation & System',
    ]);
  });

  it('resolves group, siblings, and contextual section nav state accurately', () => {
    const homeCtx = getNavContext('/');
    expect(homeCtx.group).toBe('Overview');
    expect(homeCtx.showSectionNav).toBe(false);

    const plannerCtx = getNavContext('/planner');
    expect(plannerCtx.group).toBe('Create & Publish');
    expect(plannerCtx.showSectionNav).toBe(true);
    expect(plannerCtx.siblings.map((s) => s.href)).toEqual(['/planner', '/videos', '/styles']);

    const analyticsCtx = getNavContext('/analytics');
    expect(analyticsCtx.group).toBe('Analytics');
    expect(analyticsCtx.showSectionNav).toBe(true);
    expect(analyticsCtx.siblings.map((s) => s.href)).toEqual([
      '/analytics',
      '/analytics/today',
      '/analytics/videos',
      '/analytics/revenue',
      '/analytics/points',
    ]);

    const ordersCtx = getNavContext('/orders');
    expect(ordersCtx.group).toBe('Growth & Revenue');
    expect(ordersCtx.showSectionNav).toBe(true);

    const videosCtx = getNavContext('/videos');
    expect(videosCtx.group).toBe('Create & Publish');
    expect(videosCtx.showSectionNav).toBe(true);

    const schedulesCtx = getNavContext('/schedules');
    expect(schedulesCtx.group).toBe('Automation & System');
    expect(schedulesCtx.showSectionNav).toBe(true);

    const settingsCtx = getNavContext('/settings');
    expect(settingsCtx.group).toBe('Automation & System');
    expect(settingsCtx.showSectionNav).toBe(false);

    const stylesCtx = getNavContext('/styles');
    expect(stylesCtx.showSectionNav).toBe(false);
  });

  it('renders Shell on /planner with sidebar groups, breadcrumb, Upload Data pill, sibling WorkspaceSectionNav, and no /design link', () => {
    const html = renderToStaticMarkup(
      React.createElement(
        StaticRouter,
        { location: '/planner' },
        React.createElement(Shell, null, React.createElement('div', null, 'Planner Content'))
      )
    );
    expect(html).toContain('Create &amp; Publish');
    expect(html).toContain('Media &amp; Catalog');
    expect(html).toContain('Analytics');
    expect(html).toContain('Growth &amp; Revenue');
    expect(html).toContain('Automation &amp; System');
    expect(html).toContain('Upload Data');
    expect(html).toContain('Today&#x27;s Plan');
    expect(html).toContain('Video Queue');
    expect(html).toContain('Style Studio');
    expect(html).toContain('Planner Content');
    expect(html).not.toContain('/design');
    expect(html).not.toContain('Design System');
  });

  it('renders Shell on /analytics with Analytics sibling workflow tabs', () => {
    const html = renderToStaticMarkup(
      React.createElement(
        StaticRouter,
        { location: '/analytics' },
        React.createElement(Shell, null, React.createElement('div', null, 'Analytics Content'))
      )
    );
    expect(html).toContain('Analytics');
    expect(html).toContain('Today&#x27;s Pulse');
    expect(html).toContain('Revenue &amp; Hooks');
    expect(html).toContain('Analytics Content');
  });
});

describe('SaaS Pages Responsive & Section Framing Smoke Tests', () => {
  it('renders DashboardPage SSR with PipelineStepper stages', () => {
    const html = renderToStaticMarkup(
      React.createElement(
        StaticRouter,
        { location: '/' },
        React.createElement(DashboardPage)
      )
    );
    expect(html).toContain('1. Daily Plan');
    expect(html).toContain('2. Video Renders');
    expect(html).toContain('3. Buffer Queue');
    expect(html).toContain('4. Views &amp; Points');
    expect(html).toContain('Execution Queue');
  });

  it('renders all supporting SaaS workflow pages in StaticRouter with section groups', () => {
    const cases: Array<{ route: string; comp: React.ComponentType; expected: string[] }> = [
      { route: '/orders', comp: OrdersPage, expected: ['Orders Ledger', 'Commission &amp; Settlement Summary'] },
      { route: '/products', comp: ProductsPage, expected: ['Products &amp; Catalog', 'Active Product Catalog'] },
      { route: '/upload', comp: UploadPage, expected: ['Data Upload &amp; OCR Ingest', 'Ingestion Cadence &amp; AI Quota', 'Batch Upload &amp; OCR Parsing'] },
      { route: '/schedules', comp: SchedulesPage, expected: ['Schedules &amp; Automation', 'Scheduler Health', 'Interactive Pipeline Flow', 'Cron Job Matrix'] },
      { route: '/runs', comp: RunsPage, expected: ['Pipeline &amp; Runs', 'Autonomous Chain Pipeline', 'Execution History &amp; Live Telemetry'] },
      { route: '/videos', comp: VideosPage, expected: ['Video Catalog &amp; Execution', 'Render &amp; Publishing Overview', 'Distribution Queue &amp; FFmpeg Renders'] },
      { route: '/clips', comp: ClipsPage, expected: ['Clips &amp; B-Roll Library', 'Cloud Mirror Sync', 'Media Library &amp; Deduplication'] },
      { route: '/music', comp: MusicLibraryPage, expected: ['Music &amp; Beat Library', 'Import Audio &amp; Beat Analysis', 'Normalized Track Catalog'] },
      { route: '/storage', comp: StoragePage, expected: ['Storage &amp; Sync Manager', 'Storage &amp; Cache Utilization', 'Cloud Integration &amp; Folder Sync', 'Asset Browser'] },
      { route: '/review', comp: ReviewQueuePage, expected: ['Extraction Review Queue'] },
    ];

    for (const c of cases) {
      const html = renderToStaticMarkup(
        React.createElement(StaticRouter, { location: c.route }, React.createElement(c.comp))
      );
      for (const expectedText of c.expected) {
        expect(html).toContain(expectedText);
      }
    }
  });
});
