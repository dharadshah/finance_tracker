export const ADVISOR_API = {
  SNAPSHOT: '/mf/advisor/snapshot',
  CHAT: '/mf/advisor/chat',
  STOCK_CHAT: '/stocks/advisor/chat',
  CANCEL: (requestId) => `/advisor/cancel/${requestId}`,
}

export const ADVISOR_ROLES = {
  USER: 'user',
  ASSISTANT: 'assistant',
}

// The backend also trims history; this keeps request size down.
export const MAX_HISTORY_SENT = 20
export const MAX_MESSAGE_CHARS = 2000

export const ANALYSIS_CHAT_LABELS = {
  OPEN: 'Ask the advisor',
  CLOSE: 'Close',
  STOCK_TITLE: 'Stock advisor',
  STOCK_SUBTITLE: 'Answers use everything on this page: holdings, returns vs the Nifty 50, moves and capital gains',
  STOCK_PLACEHOLDER: 'Ask about your stocks, tax or what to do next. Enter to send, Shift+Enter for a new line.',
  FUND_TITLE: 'Mutual fund advisor',
  FUND_SUBTITLE: 'Answers use this page plus your tax lots, allocation and risk profile (same advisor as MF Analysis)',
}

export const ADVISOR_LABELS = {
  PAGE_TITLE: 'Mutual Fund Analysis',
  PAGE_SUBTITLE: 'Holdings, allocation and capital gains tax, with an AI advisor that reads them',
  CHAT_TITLE: 'Ask the advisor',
  CHAT_SUBTITLE: 'Answers use your current holdings, FIFO tax lots and risk profile',
  CHAT_PLACEHOLDER: 'Ask about your funds, tax or what to do next. Enter to send, Shift+Enter for a new line.',
  CHAT_THINKING: 'Advisor is reviewing your portfolio...',
  CHAT_CLEAR: 'Clear chat',
  SEND: 'Send',
  STOP: 'Stop',
  STOPPED: 'Stopped. Your question is back in the box; edit it or send it again.',
  REFRESH: 'Refresh data',
  LOADING: 'Loading portfolio...',
  LOAD_FAILED: 'Could not load the portfolio analysis.',
  CHAT_FAILED: 'The advisor could not answer. Please try again.',
  DISCLAIMER: 'AI-generated guidance based on your tracker data. Verify tax figures with a chartered accountant before large redemptions.',
  YOU: 'You',
  ADVISOR: 'Advisor',
  TOOLS_USED: 'Data used:',
}

// Shown under an answer for each tool the advisor called (names from the backend)
export const ADVISOR_TOOL_LABELS = {
  get_holdings: 'read all holdings',
  find_fund_holdings: 'looked up fund holdings',
  list_fund_categories: 'read fund categories',
  get_allocation_targets: 'read allocation targets',
  get_category_targets: 'read category targets',
  get_tax_position: 'read the tax position',
  get_fund_performance: 'read fund performance',
  set_fund_category: 'changed a fund category',
  refresh_fund_navs: 'refreshed mutual fund NAVs',
  get_stock_portfolio: 'read stock holdings',
  get_sector_allocation: 'read sector targets and allocation',
  get_stock_performance: 'read stock performance',
  get_stock_tax_position: 'read the stock tax position',
  get_investable_cash: 'read cash available to invest',
  refresh_stock_prices: 'refreshed stock prices',
  set_stock_sector: 'changed a stock sector',
  web_search: 'searched the web',
}
