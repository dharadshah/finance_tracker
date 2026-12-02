// Stocks page: tabs and the Sector Allocation tab.

export const STOCK_TABS = [
  { key: 'holdings', label: 'Holdings' },
  { key: 'transactions', label: 'Transactions' },
  { key: 'sectors', label: 'Sector Allocation' },
  { key: 'analysis', label: 'Analysis' },
  { key: 'reinvestment', label: 'Reinvestment Tracker' },
]

export const STOCK_DEFAULT_TAB = 'holdings'
export const STOCK_TAB_LOADING = 'Loading...'

// Tabs the symbol search box applies to
export const STOCK_SEARCH_TABS = ['holdings', 'transactions']

export const SECTOR_API = {
  ALLOCATION: '/stocks/sector-allocation',
  TARGETS: '/stocks/sector-targets',
  ASSIGN: (symbol) => `/stocks/sector-assignments/${encodeURIComponent(symbol)}`,
}

export const SECTOR_TARGET_TOLERANCE = 0.5   // the total may differ from 100 by this much

export const SECTOR_TEXT = {
  TITLE: 'Planned sector allocation',
  BASIS: 'Targets and gaps are on the invested amount (quantity x average buy price). Current value is shown for reference.',
  SECTOR: 'Sector',
  TARGET: 'Target',
  INVESTED: 'Invested',
  INVESTED_PCT: 'Invested %',
  GAP: 'Gap',
  GAP_VALUE: 'Gap (Rs)',
  CURRENT: 'Current value',
  CURRENT_PCT: 'Current %',
  STOCKS: 'Stocks',
  TOTAL: 'Total',
  SAVE: 'Save targets',
  SAVING: 'Saving...',
  SAVED: 'Targets saved.',
  MUST_ADD_UP: 'Targets must add up to 100%.',
  NO_TARGET: 'no target',
  LOADING: 'Loading sector allocation...',
  LOAD_FAILED: 'Could not load the sector allocation. Restart the backend (poetry run python main.py) so it creates the sector tables, then reload this tab.',
  SAVE_FAILED: 'Could not save.',
  STOCKS_TITLE: 'Sector of each stock',
  STOCKS_NOTE: 'Sectors marked "suggested" were filled in for you; change any of them and it is saved straight away.',
  SYMBOL: 'Symbol',
  SOURCE: 'Source',
  SUGGESTED: 'suggested',
  UNASSIGNED: 'Unassigned',
  MOVED: 'Sector updated.',
}

export const HOLDINGS_TEXT = {
  SECTOR: 'Sector',
  ALL_SECTORS: 'All sectors',
  SHOWING: 'Showing',
  OF: 'of',
  HOLDINGS: 'holdings',
  INVESTED: 'invested',
  CURRENT: 'current value',
  NO_MATCH: 'No holdings match this search or sector.',
  CLEAR: 'Clear',
}
