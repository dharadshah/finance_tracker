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

export const REBALANCE_API = {
  STREAM: (owner) => `/api/mf/rebalance/stream?owner=${encodeURIComponent(owner)}`,
}

// The agent's plan, in order; a step is done when its tools have finished
export const REBALANCE_STEPS = [
  { key: 'targets', label: 'Read your targets', tools: ['get_allocation_targets', 'get_category_targets'] },
  { key: 'holdings', label: 'Read current holdings', tools: ['get_holdings'] },
  { key: 'nav', label: 'Refresh NAVs if more than a day old', tools: ['refresh_fund_navs'] },
  { key: 'tax', label: 'Read the tax position', tools: ['get_tax_position'] },
  { key: 'performance', label: 'Read fund performance', tools: ['get_fund_performance'] },
  { key: 'report', label: 'Write the rebalancing report', tools: [] },
]

// Steps after which an untouched NAV step means no refresh was needed
export const REBALANCE_AFTER_NAV = ['tax', 'performance', 'report']

export const STEP_STATUS = {
  WAITING: 'waiting',
  RUNNING: 'running',
  DONE: 'done',
  SKIPPED: 'skipped',
  FAILED: 'failed',
}

export const STEP_STATUS_LABELS = {
  waiting: 'Waiting',
  running: 'In progress',
  done: 'Done',
  skipped: 'Skipped',
  failed: 'Failed',
}

export const STEP_STATUS_CLASSES = {
  waiting: 'bg-gray-100 text-gray-500',
  running: 'bg-blue-100 text-blue-700',
  done: 'bg-green-100 text-green-700',
  skipped: 'bg-gray-100 text-gray-500',
  failed: 'bg-red-100 text-red-700',
}

export const AGENT_EVENT = {
  ROUND: 'round',
  THINKING: 'thinking',
  TEXT: 'text',
  TOOL_STARTED: 'tool_started',
  TOOL_DONE: 'tool_done',
  REPORT: 'report',
  ERROR: 'error',
}

export const THINKING_MAX_CHARS = 6000     // older thinking text is dropped from the panel

export const REBALANCE_TEXT = {
  RUNNING: 'This takes three to six minutes. You can follow each step below; Stop ends the run.',
  NAV_REFRESHED: 'NAVs were refreshed first.',
  NAV_NOT_REFRESHED: 'NAVs were current, no refresh needed.',
  MODEL: 'Model:',
  RUN: 'Run Analysis',
  STOP: 'Stop',
  STOPPED: 'Stopped. The agent did not finish.',
  FAILED: 'Analysis failed. Please try again.',
  PROGRESS_TITLE: 'Agent progress',
  STEPS_TITLE: 'What the agent did',
  ELAPSED: 'Elapsed',
  ROUND: 'Model request',
  THINKING_TITLE: 'Thinking',
  THINKING_NONE: 'No thinking text yet. Claude shows a summary of its thinking while it works.',
  WRITING: 'Writing the report',
  CHARS: 'characters so far',
  NAV_CURRENT: 'NAVs were current, no refresh needed.',
  OTHER_LOOKUPS: 'Other lookups',
}

// The MF rebalance agent's plan for the progress panel (utils/agentProgress.js):
// optional steps are marked skipped once a later step starts; the report step
// starts when the reportAfter steps are done.
export const REBALANCE_PLAN = {
  steps: REBALANCE_STEPS,
  optional: [{ key: 'nav', after: REBALANCE_AFTER_NAV, note: REBALANCE_TEXT.NAV_CURRENT }],
  reportAfter: ['performance', 'tax'],
}
