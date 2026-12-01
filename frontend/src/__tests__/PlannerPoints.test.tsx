import { describe, it, expect, vi } from 'vitest';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { StaticRouter } from 'react-router-dom/server';

vi.mock('../context/AccountContext', () => ({
  useAccount: () => ({
    accounts: [{ id: 1, slug: 'main', name: 'Main Account', handle: '@demo_creator', color: '#0ea5e9', is_default: true, is_active: true }],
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

import { PlannerPage } from '../pages/Planner';
import { AnalyticsPage } from '../pages/Analytics';
import { AnalyticsPointsPage } from '../pages/AnalyticsPoints';
import { AnalyticsRevenuePage } from '../pages/AnalyticsRevenue';
import { SettingsPage } from '../pages/Settings';

describe('Points-Based Planner UI Smoke & Integration', () => {
  it('renders PlannerPage SSR markup with Preview Tomorrow and title', () => {
    const html = renderToStaticMarkup(
      React.createElement(
        StaticRouter,
        { location: '/planner' },
        React.createElement(PlannerPage)
      )
    );
    expect(html).toContain("Today&#x27;s Strategy Plan");
    expect(html).toContain('Preview Tomorrow');
    expect(html).toContain('Regenerate Plan');
  });

  it('renders AnalyticsPage executive overview with date range and sync controls', () => {
    const html = renderToStaticMarkup(
      React.createElement(
        StaticRouter,
        { location: '/analytics' },
        React.createElement(AnalyticsPage)
      )
    );
    expect(html).toContain('Analytics Executive Overview');
    expect(html).toContain('Sync Buffer Now');
    expect(html).toContain('Digest to TG');
    expect(html).toContain('Today');
    expect(html).toContain('7D');
    expect(html).toContain('All Time');
  });

  it('renders AnalyticsPointsPage with Points Leaderboard & Growth Strategy header', () => {
    const html = renderToStaticMarkup(
      React.createElement(
        StaticRouter,
        { location: '/analytics/points' },
        React.createElement(AnalyticsPointsPage)
      )
    );
    expect(html).toContain('Points Leaderboard &amp; Growth Strategy');
    expect(html).toContain('14-day decayed product &amp; hook points');
    expect(html).toContain('Loading 14-day product points &amp; scorecards...');
  });

  it('renders AnalyticsRevenuePage with Revenue, Cashflow & Hook Attribution header', () => {
    const html = renderToStaticMarkup(
      React.createElement(
        StaticRouter,
        { location: '/analytics/revenue' },
        React.createElement(AnalyticsRevenuePage)
      )
    );
    expect(html).toContain('Revenue, Cashflow &amp; Hook Attribution');
    expect(html).toContain('Settled commissions, affiliate vs shop ads split');
    expect(html).toContain('Loading revenue &amp; cashflow attribution...');
  });

  it('renders SettingsPage scoring tab with grouped 2-column SaaS nav and no design gallery link', () => {
    const html = renderToStaticMarkup(
      React.createElement(
        StaticRouter,
        { location: '/settings?tab=scoring' },
        React.createElement(SettingsPage)
      )
    );
    expect(html).toContain('Settings &amp; Secrets Vault');
    expect(html).toContain('Points &amp; Scoring');
    expect(html).toContain('Telegram &amp; Analytics');
    expect(html).toContain('Integrations');
    expect(html).toContain('Workspace');
    expect(html).toContain('Planner &amp; Engine');
    expect(html).toContain('Security');
    expect(html).not.toContain('UI Design System');
    expect(html).not.toContain('/design');
  });
});
