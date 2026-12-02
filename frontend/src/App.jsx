import { lazy, Suspense } from 'react'
import { Routes, Route, Navigate } from 'react-router-dom'
import Layout from './components/Layout'
import AccountsPage from './pages/accounts/AccountsPage'
import ImportPage from './pages/import/ImportPage'
import TransactionsPage from './pages/transactions/TransactionsPage'
import CategoriesPage from './pages/categories/CategoriesPage'
import RulesPage from './pages/rules/RulesPage'
import MutualFundsPage from './pages/mutualfunds/MutualFundsPage'
import DashboardPage from './pages/dashboard/DashboardPage'
import DividendsPage from './pages/dividends/DividendsPage'
import StocksPage from './pages/stocks/StocksPage'
import SpeedForcePage from './pages/alternative/SpeedForcePage'
import RebalancePage from './pages/mutualfunds/RebalancePage'
import MFAnalysisPage from './pages/mutualfunds/MFAnalysisPage'
import StockRebalancePage from './pages/stocks/StockRebalancePage'

// Loaded on demand: this page pulls in Plotly (several MB)
const MFPortfolioAnalysisPage = lazy(() => import('./pages/analysis/MFPortfolioAnalysisPage'))

export default function App() {
  return (
    <Layout>
      <Suspense fallback={<div className="text-sm text-gray-500">Loading...</div>}>
      <Routes>
        <Route path="/" element={<AccountsPage />} />
        <Route path="/transactions" element={<TransactionsPage />} />
        <Route path="/mutual-funds" element={<MutualFundsPage />} />
        <Route path="/categories" element={<CategoriesPage />} />
        <Route path="/import" element={<ImportPage />} />
        <Route path="/rules" element={<RulesPage />} />
        <Route path="/dashboard" element={<DashboardPage />} />
        <Route path="/dividends" element={<DividendsPage />} />
        <Route path="/stocks" element={<StocksPage />} />
        <Route path="/stock-rebalance" element={<StockRebalancePage />} />
        <Route path="/stock-reinvestment" element={<Navigate to="/stocks?tab=reinvestment" replace />} />
        <Route path="/mf-investment" element={<Navigate to="/mutual-funds?tab=investment" replace />} />
        <Route path="/speedforce" element={<SpeedForcePage />} />
        <Route path="/rebalance" element={<RebalancePage />} />
        <Route path="/mf-analysis" element={<MFAnalysisPage />} />
        <Route path="/mf-portfolio-analysis" element={<MFPortfolioAnalysisPage />} />
        <Route path="/stock-analysis" element={<Navigate to="/stocks?tab=analysis" replace />} />
      </Routes>
      </Suspense>
    </Layout>
  )
}