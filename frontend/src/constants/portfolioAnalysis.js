export const ANALYSIS_API = {
  ANALYSIS: (asset) => `/analysis/${asset}`,
  PRICE_HISTORY: (asset) => `/analysis/${asset}/price-history`,
  REFRESH: '/analysis/market-data/refresh',
  STATUS: '/analysis/market-data/status',
}

export const ASSET = {
  STOCKS: 'stocks',
  FUNDS: 'mutual-funds',
}

export const BENCHMARK_OPTIONS = [
  { value: 'total', label: 'Nifty 50 total return' },
  { value: 'price', label: 'Nifty 50 price only' },
]

export const DEFAULT_PERIOD = '1 Month'
export const MOVERS_RANGE = { min: 5, max: 30, default: 10 }
export const HOLDINGS_RANGE = { min: 10, max: 50, default: 20 }
export const LOOK_AHEAD_RANGE = { min: 15, max: 180, default: 60 }
export const PRICE_WINDOWS = [1, 2, 3, 5]
export const DEFAULT_PRICE_WINDOW = 2

// Colours from Dhara_portfolio.py
export const COLORS = {
  GAIN_LIGHT: '#8fd18f',
  GAIN_DARK: '#0a5c0a',
  LOSS_LIGHT: '#f09a9a',
  LOSS_DARK: '#9e1b1b',
  BAR_BLUE: '#9ec5f4',
  UP: '#2e7d32',
  DOWN: '#c62828',
  PRIMARY: '#1f77b4',
  COMPARE: '#ff7f0e',
  BENCH_FILL: '#2b2b2b',
  BENCH_EDGE: '#ffffff',
}
export const SHADE_CAP = 30   // % per year at which the colour is darkest
export const GAP_CAP = 10     // pts per year at which the gap colour is darkest

export const PAGE_TEXT = {
  [ASSET.STOCKS]: {
    title: 'Stock Analysis',
    subtitle: 'Zerodha holdings: returns vs the Nifty 50, movers, allocation and capital gains',
    noun: 'stocks',
    priceWord: 'Price',
  },
  [ASSET.FUNDS]: {
    title: 'Mutual Fund Portfolio Analysis',
    subtitle: 'Kuvera and NJ India funds: returns vs the Nifty 50, movers, allocation, categories and capital gains',
    noun: 'mutual funds',
    priceWord: 'NAV',
  },
}

export const ANALYSIS_LABELS = {
  REFRESH: 'Refresh market data',
  REFRESHING: 'Fetching prices, NAVs and Nifty history...',
  LOADING: 'Loading analysis...',
  LOAD_FAILED: 'Could not load the analysis.',
  REFRESH_FAILED: 'Market data refresh failed.',
  DISCLAIMER: 'Informational only, not financial or tax advice.',
  PERIOD: 'Time period',
  COMPARE: 'Compare with',
  COMPARE_NONE: '(none)',
  BENCHMARK: 'Benchmark',
  TOP_N: 'Movers to show (each side)',
  SUMMARY: 'Summary',
  MOVERS: 'Biggest movers',
  ALLOCATION: 'Allocation',
  HOLDING_PERIOD: 'Holding period vs annualized return',
  CATEGORY_GAP: 'Mutual funds: which trail the Nifty 50, by category',
  PRICE_VS_COST: 'vs the average price you paid',
  GAINS: 'Capital gains (India)',
  OBSERVATIONS: 'Observations (informational, not financial advice)',
  DETAIL: 'All holdings (detail)',
  DATA_CHECKS: 'Data checks',
  NO_HISTORY: 'No price history cached for these holdings. Click Refresh market data.',
}

export const HOLDING_PERIOD_NOTE =
  'Blue bars (left axis): amount-weighted years held in the first chart; % of value in the second, largest first. ' +
  'Green / red bars (right axis): your annualized return on the units you still hold (XIRR on the open FIFO lots), ' +
  'darker for bigger moves. Outlined = held under 1 year, simple % shown. Diamonds: the same rupees put into the ' +
  'Nifty 50 on the same dates.'

export const CATEGORY_GAP_NOTE =
  "Each bar is the category's rupee-weighted average of (your annualized return minus the Nifty 50's on the same dates). " +
  'Mid, small cap and sectoral funds are better judged against their own indices; the Nifty 50 is used here as one common yardstick.'

export const GAINS_NOTE =
  'FIFO matching per stock and per folio. Long term = held more than 12 months. Rates for listed equity shares and equity funds: ' +
  'from 23 Jul 2024 STCG 20%, LTCG 12.5% above ₹1.25 L a year; before that 15% / 10% above ₹1 L (from FY 2018-19). ' +
  'Estimate excludes surcharge, cess, STT / brokerage and the 31 Jan 2018 grandfathering, so LTCG on units bought before ' +
  'Feb 2018 is overstated. Non-equity holdings (debt, FoF, international, gold) are shown but not taxed here. Check with your CA before acting.'
