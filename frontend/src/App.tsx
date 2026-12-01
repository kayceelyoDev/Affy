import React from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider } from './context/AuthContext';
import { AccountProvider, useAccount } from './context/AccountContext';
import { WorkspaceProvider } from './context/WorkspaceContext';
import { LoginModal } from './components/auth/LoginModal';
import { CreateAccountModal } from './components/accounts/CreateAccountModal';
import { MergeCredentialsModal } from './components/accounts/MergeCredentialsModal';
import { Shell } from './components/layout/Shell';
import { DashboardPage } from './pages/Dashboard';
import { StoragePage } from './pages/Storage';
import { ProductsPage } from './pages/Products';
import { ClipsPage } from './pages/Clips';
import { UploadPage } from './pages/Upload';
import { ReviewQueuePage } from './pages/ReviewQueue';
import { OrdersPage } from './pages/Orders';
import { AnalyticsPage } from './pages/Analytics';
import { AnalyticsTodayPage } from './pages/AnalyticsToday';
import { AnalyticsVideosPage } from './pages/AnalyticsVideos';
import { AnalyticsRevenuePage } from './pages/AnalyticsRevenue';
import { AnalyticsPointsPage } from './pages/AnalyticsPoints';
import { PlannerPage } from './pages/Planner';
import { StyleStudioPage } from './pages/StyleStudio';
import { MusicLibraryPage } from './pages/MusicLibrary';
import { VideosPage } from './pages/Videos';
import { RunsPage } from './pages/Runs';
import { SchedulesPage } from './pages/Schedules';
import { SettingsPage } from './pages/Settings';
import { WithdrawalsPage } from './pages/Withdrawals';

const AccountScopedRoutes: React.FC = () => {
  const { activeAccountId } = useAccount();
  return (
    <React.Fragment key={activeAccountId}>
      <Routes>
        <Route path="/" element={<DashboardPage />} />
        <Route path="/planner" element={<PlannerPage />} />
        <Route path="/runs" element={<RunsPage />} />
        <Route path="/videos" element={<VideosPage />} />
        <Route path="/products" element={<ProductsPage />} />
        <Route path="/clips" element={<ClipsPage />} />
        <Route path="/styles" element={<StyleStudioPage />} />
        <Route path="/music" element={<MusicLibraryPage />} />
        <Route path="/storage" element={<StoragePage />} />
        <Route path="/upload" element={<UploadPage />} />
        <Route path="/review" element={<ReviewQueuePage />} />
        <Route path="/orders" element={<OrdersPage />} />
        <Route path="/withdrawals" element={<WithdrawalsPage />} />
        <Route path="/analytics" element={<AnalyticsPage />} />
        <Route path="/analytics/today" element={<AnalyticsTodayPage />} />
        <Route path="/analytics/videos" element={<AnalyticsVideosPage />} />
        <Route path="/analytics/revenue" element={<AnalyticsRevenuePage />} />
        <Route path="/analytics/points" element={<AnalyticsPointsPage />} />
        <Route path="/schedules" element={<SchedulesPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </React.Fragment>
  );
};

export const App: React.FC = () => {
  return (
    <BrowserRouter>
      <AuthProvider>
        <AccountProvider>
          <WorkspaceProvider>
            <LoginModal />
            <CreateAccountModal />
            <MergeCredentialsModal />
            <Shell>
              <AccountScopedRoutes />
            </Shell>
          </WorkspaceProvider>
        </AccountProvider>
      </AuthProvider>
    </BrowserRouter>
  );
};
