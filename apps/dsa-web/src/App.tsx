import type React from 'react';
import { lazy } from 'react';
import { BrowserRouter as Router, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import SettingsPage from './pages/SettingsPage';
import LoginPage from './pages/LoginPage';
import NotFoundPage from './pages/NotFoundPage';
import AgentTracePage from './pages/AgentTracePage';
import AgentVerdictReviewsPage from './pages/AgentVerdictReviewsPage';
import CandidatePoolPage from './pages/CandidatePoolPage';
import NewsSignalsPage from './pages/NewsSignalsPage';
import { ApiErrorAlert, Shell } from './components/common';
import { AuthProvider, useAuth } from './contexts/AuthContext';
import './App.css';

const ChartLoadError = () => (
  <div role="alert" className="flex flex-wrap items-center gap-3 p-6 text-sm">
    页面资源加载失败，请检查网络或刷新页面。
    <button className="btn-primary" onClick={() => window.location.reload()}>刷新页面</button>
  </div>
);

const chartPage = (load: () => Promise<{ default: React.ComponentType }>) =>
  lazy(() => load().catch(() => ({ default: ChartLoadError })));

const BacktestCenterPage = chartPage(() => import('./pages/BacktestCenterPage'));
const PortfolioPage = chartPage(() => import('./pages/PortfolioPage'));
const PaperTradingPage = chartPage(() => import('./pages/PaperTradingPage'));
const SignalPreviewPage = chartPage(() => import('./pages/SignalPreviewPage'));
const AgentEntryExecutionBacktestsPage = chartPage(() => import('./pages/AgentEntryExecutionBacktestsPage'));
const SeedPoolQualityPage = chartPage(() => import('./pages/SeedPoolQualityPage'));
const KronosPage = chartPage(() => import('./pages/KronosPage'));

const AppContent: React.FC = () => {
  const location = useLocation();
  const { authEnabled, loggedIn, isLoading, loadError, refreshStatus } = useAuth();

  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background">
        <div className="h-6 w-6 animate-spin rounded-full border-2 border-border border-t-primary" />
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-4 bg-background px-4">
        <div className="w-full max-w-lg">
          <ApiErrorAlert error={loadError} />
        </div>
        <button
          type="button"
          className="btn-primary"
          onClick={() => void refreshStatus()}
        >
          重试
        </button>
      </div>
    );
  }

  if (authEnabled && !loggedIn) {
    if (location.pathname === '/login') {
      return <LoginPage />;
    }
    const redirect = encodeURIComponent(location.pathname + location.search);
    return <Navigate to={`/login?redirect=${redirect}`} replace />;
  }

  if (location.pathname === '/login') {
    return <Navigate to="/" replace />;
  }

  return (
    <Routes>
      <Route element={<Shell />}>
        <Route path="/" element={<Navigate to="/agent-trace" replace />} />
        <Route path="/agent-trace" element={<AgentTracePage />} />
        <Route path="/agent-trace/:sessionId" element={<AgentTracePage />} />
        <Route path="/signal-preview" element={<SignalPreviewPage />} />
        <Route path="/agent-verdict-reviews" element={<AgentVerdictReviewsPage />} />
        {/* Historical typo alias kept so old bookmarks still land on the canonical page. */}
        <Route path="/agent-verdict-reviewsz" element={<Navigate to="/agent-verdict-reviews" replace />} />
        <Route path="/agent-entry-execution-backtests" element={<AgentEntryExecutionBacktestsPage />} />
        <Route path="/candidate-pool" element={<CandidatePoolPage />} />
        <Route path="/seed-pool-quality" element={<SeedPoolQualityPage />} />
        <Route path="/news-signals" element={<NewsSignalsPage />} />
        <Route path="/kronos" element={<KronosPage />} />
        <Route path="/portfolio" element={<PortfolioPage />} />
        <Route path="/paper-trading" element={<PaperTradingPage />} />
        <Route path="/backtest" element={<BacktestCenterPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
      <Route path="/login" element={<LoginPage />} />
    </Routes>
  );
};

const App: React.FC = () => {
  return (
    <Router>
      <AuthProvider>
        <AppContent />
      </AuthProvider>
    </Router>
  );
};

export default App;
