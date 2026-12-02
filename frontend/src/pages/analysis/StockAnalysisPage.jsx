import PortfolioAnalysisPage from './PortfolioAnalysisPage'
import { ASSET } from '../../constants/portfolioAnalysis'

// The Analysis tab of the Stocks page (loaded on demand: it pulls in Plotly)
export default function StockAnalysisPage({ embedded = false }) {
  return <PortfolioAnalysisPage asset={ASSET.STOCKS} embedded={embedded} />
}
