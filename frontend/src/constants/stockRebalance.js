// Stock Rebalance page: API paths, the agent's plan for the progress panel, labels.
import { REBALANCE_TEXT } from './mutualFunds'

export const STOCK_REBALANCE_API = {
  STREAM: (owner, cash, reinvestSales) =>
    `/api/stocks/rebalance/stream?owner=${encodeURIComponent(owner)}&reinvest_sales=${reinvestSales ? 'true' : 'false'}`
    + (cash ? `&cash=${encodeURIComponent(cash)}` : ''),
  SETTINGS: '/stocks/rebalance/settings',
  CHAT: '/stocks/rebalance/chat',
}

export const STOCK_REBALANCE_TEXT = {
  ...REBALANCE_TEXT,
  TITLE: 'Stock Rebalance',
  SUBTITLE: 'An AI strategist reviews your stocks against your sector targets, performance, tax and online research',
  RUN: 'Run review',
  RUNNING: 'This takes three to eight minutes (longer with web research). Each step shows below; Stop ends the run.',
  FAILED: 'The review failed. Please try again.',
  STOPPED: 'Stopped. The agent did not finish.',
  WRITING: 'Writing the review',
  PRICES_CURRENT: 'Prices were current, no refresh needed.',
  NO_RESEARCH: 'No web search used.',
  EMPTY_TITLE: 'No review run yet',
  EMPTY_HINT: 'Set the baseline and the cash to invest if you have them, then click "Run review". You can also ask the agent questions on the right.',
  BASELINE: 'Portfolio baseline (Rs)',
  BASELINE_HINT: 'Sector target amounts are this x target %. Empty: current market value.',
  BASELINE_SAVE: 'Save',
  BASELINE_SAVED: 'Baseline saved.',
  BASELINE_FAILED: 'Could not save the baseline.',
  CASH: 'Cash to invest now (Rs)',
  CASH_HINT: 'Optional. Used for the deployment plan of this review only.',
  REINVEST: 'Reinvest sale proceeds now',
  REINVEST_HINT: 'Money from any reduce or sell goes into the same deployment plan.',
  SELL_SHARES: 'shares, about',
  CASH_ENTERED: 'Cash entered',
  SALE_PROCEEDS: 'From sales',
  TO_DEPLOY: 'Total to deploy',
  PROCEEDS_KEPT: 'Sale proceeds kept as cash (reinvest was off)',
  PENDING: 'Pending reinvestment (tracker)',
  PRICES_REFRESHED: 'Prices were refreshed first.',
  PRICES_NOT_REFRESHED: 'Prices were current, no refresh needed.',
  SEARCHES: 'web searches',
  CHAT_TITLE: 'Ask the stock strategist',
  CHAT_SUBTITLE: 'Same agent and tools as the review; it can research online. Say "refresh prices" or "move X to sector Y" to let it change data.',
  CHAT_PLACEHOLDER: 'Ask about your stocks, sectors, what to buy with a given amount, or ask for a full review. Enter to send, Shift+Enter for a new line.',
  NONE: 'None',
  NOT_SET: 'not set',
  NO_TARGET: 'no target',
  USAGE: 'tokens',
  REQUESTS: 'model requests',
  INPUT: 'input',
  CACHED: 'read from cache',
  CACHE_WRITE: 'written to cache',
  OUTPUT: 'output (incl. thinking)',
}

// The agent's plan, in order; optional steps are skipped when not needed
export const STOCK_REBALANCE_STEPS = [
  { key: 'portfolio', label: 'Read holdings and sector targets', tools: ['get_stock_portfolio', 'get_sector_allocation'] },
  { key: 'prices', label: 'Refresh prices if stale', tools: ['refresh_stock_prices'] },
  { key: 'data', label: 'Read performance, tax and cash to invest', tools: ['get_stock_performance', 'get_stock_tax_position', 'get_investable_cash'] },
  { key: 'research', label: 'Research online (results, valuations, market news)', tools: ['web_search'], noteInput: 'query' },
  { key: 'report', label: 'Write the review', tools: [] },
]

export const STOCK_REBALANCE_PLAN = {
  steps: STOCK_REBALANCE_STEPS,
  optional: [
    { key: 'prices', after: ['data', 'research', 'report'], note: STOCK_REBALANCE_TEXT.PRICES_CURRENT },
    { key: 'research', after: ['report'], note: STOCK_REBALANCE_TEXT.NO_RESEARCH },
  ],
  reportAfter: ['data'],
}

export const STOCK_REPORT_TABS = [
  { key: 'summary', label: 'A. Summary' },
  { key: 'sectors', label: 'B. Sectors' },
  { key: 'stocks', label: 'C. Stocks' },
  { key: 'market', label: 'D. Market' },
  { key: 'actions', label: 'E. Actions' },
  { key: 'deploy', label: 'F. Deployment' },
  { key: 'risks', label: 'G. Risks & sources' },
]

export const ACTION_GROUPS = [
  { key: 'buy', label: 'Buy / Accumulate', classes: 'bg-green-50 border-green-200 text-green-800' },
  { key: 'hold', label: 'Hold', classes: 'bg-gray-50 border-gray-200 text-gray-700' },
  { key: 'reduce', label: 'Reduce', classes: 'bg-yellow-50 border-yellow-200 text-yellow-800' },
  { key: 'sell', label: 'Sell', classes: 'bg-red-50 border-red-200 text-red-800' },
  { key: 'watchlist', label: 'Watchlist', classes: 'bg-blue-50 border-blue-200 text-blue-800' },
]

export const SECTOR_STATUS_CLASSES = {
  Underfunded: 'bg-orange-100 text-orange-700',
  'On target': 'bg-green-100 text-green-700',
  Overfunded: 'bg-red-100 text-red-700',
  'No target': 'bg-gray-100 text-gray-500',
}

export const ASSESSMENT_CLASSES = {
  'Strong Buy Candidate': 'bg-green-100 text-green-800',
  Accumulate: 'bg-green-50 text-green-700',
  Hold: 'bg-gray-100 text-gray-700',
  Watch: 'bg-blue-50 text-blue-700',
  Reduce: 'bg-yellow-100 text-yellow-800',
  'Exit Candidate': 'bg-red-100 text-red-700',
}
