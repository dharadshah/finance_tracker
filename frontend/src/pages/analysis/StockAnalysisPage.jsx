import PortfolioAnalysisPage from './PortfolioAnalysisPage'
import { ASSET } from '../../constants/portfolioAnalysis'

export default function StockAnalysisPage() {
  return <PortfolioAnalysisPage asset={ASSET.STOCKS} />
}
