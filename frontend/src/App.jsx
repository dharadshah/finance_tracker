import { lazy, Suspense } from 'react'
import { Routes, Route } from 'react-router-dom'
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
import MFInvestmentTrackerPage from './pages/mutualfunds/MFInvestmentTrackerPage'
import SpeedForcePage from './pages/alternative/SpeedForcePage'
import RebalancePage from './pages/mutualfunds/RebalancePage'
import MFAnalysisPage from './pages/mutualfunds/MFAnalysisPage'
import StockReinvestmentPage from './pages/stocks/StockReinvestmentPage'

// Loaded on demand: these pages pull in Plotly (several MB)
const StockAnalysisPage = lazy(() => import('./pages/analysis/StockAnalysisPage'))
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
        <Route path="/stock-reinvestment" element={<StockReinvestmentPage />} />
        <Route path="/mf-investment" element={<MFInvestmentTrackerPage />} />
        <Route path="/speedforce" element={<SpeedForcePage />} />
        <Route path="/rebalance" element={<RebalancePage />} />
        <Route path="/mf-analysis" element={<MFAnalysisPage />} />
        <Route path="/mf-portfolio-analysis" element={<MFPortfolioAnalysisPage />} />
        <Route path="/stock-analysis" element={<StockAnalysisPage />} />
      </Routes>
      </Suspense>
    </Layout>
  )
}