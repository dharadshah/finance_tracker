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
