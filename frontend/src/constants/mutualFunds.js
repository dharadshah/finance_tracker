// Tabs of the Mutual Funds page, in display order. ?tab=<key> opens one directly.
export const MF_TABS = [
  { key: 'holdings', label: 'Holdings' },
  { key: 'transactions', label: 'Transactions' },
  { key: 'investment', label: 'Investment Tracker' },
  { key: 'tax', label: 'Tax' },
  { key: 'target', label: 'Target' },
]

export const MF_DEFAULT_TAB = 'holdings'

// Tabs that show the snapshot (FIFO tax, allocation vs target)
export const MF_SNAPSHOT_TABS = ['tax', 'target']

// Tabs the fund search box applies to
export const MF_SEARCH_TABS = ['holdings', 'transactions']

export const MF_TAB_TEXT = {
  SNAPSHOT_LOADING: 'Loading tax and allocation...',
  TAX_NOTE: 'Kuvera holdings, FIFO tax lots. The same figures the MF Analysis advisor uses.',
  TARGET_NOTE: 'Targets come from your risk profile. Gap positive = overweight.',
  NAV_REFRESHED: 'NAV Refreshed',
  NAV_FUNDS: 'Funds refreshed',
  NAV_NOT_MATCHED: 'Not matched',
  NAV_SECONDS: 'Seconds',
  NAV_SHOW_UNMATCHED: 'Show funds not matched',
  NAV_AS_OF: 'NAVs as of',
  NAV_STALE: 'use an older NAV (not matched to an AMFI scheme)',
  NAV_AT_COST: 'have no NAV and are shown at cost',
}

export const CATEGORY_TARGET_TEXT = {
  TITLE: 'Category targets inside Indian equity',
  LOADING: 'Loading category targets...',
  BUCKET: 'Bucket',
  TARGET: 'Target',
  CURRENT: 'Current',
  GAP: 'Gap',
  GAP_VALUE: 'Gap value',
  TOTAL: 'Total',
  SAVE: 'Save targets',
  SAVING: 'Saving...',
  SAVED: 'Targets saved.',
  NONE_SET: 'No category targets saved yet. Enter them below and save.',
  LOAD_FAILED: 'Could not load category targets. Restart the backend (poetry run python main.py) so it creates the category targets table, then reload this tab.',
  SAVE_FAILED: 'Could not save the targets.',
  MUST_ADD_UP: 'Targets must add up to 100%.',
  EQUITY_VALUE: 'Indian equity',
  OF_PORTFOLIO: 'of the portfolio',
}

// The saved total may differ from 100 by this much
export const CATEGORY_TARGET_TOLERANCE = 0.5

export const REBALANCE_TEXT = {
  RUNNING: 'This takes three to six minutes. The rebalance agent reads your targets and holdings, refreshes NAVs if they are more than a day old, then reviews the tax position and fund performance.',
  STEPS: 'Agent steps:',
  NAV_REFRESHED: 'NAVs were refreshed first.',
  NAV_NOT_REFRESHED: 'NAVs were current, no refresh needed.',
  MODEL: 'Model:',
}
