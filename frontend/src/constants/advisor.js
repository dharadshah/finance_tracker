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

export const SUGGESTED_QUESTIONS = [
  'What should I do first to bring my portfolio closer to my target allocation?',
  'I need Rs 3 lakh this month. Which units should I sell to keep tax lowest?',
  'How much capital gains tax have I already incurred this financial year?',
  'Which funds overlap and which ones should I consolidate?',
  'Should I wait for any units to turn long term before selling?',
  'Where should I put new monthly SIP money given my gaps?',
]

export const STOCK_SUGGESTED_QUESTIONS = [
  'Which of my stocks have trailed the Nifty 50 for years, and what should I do with them?',
  'I have too many small positions. Which ones should I consolidate or exit?',
  'I need Rs 1 lakh. Which shares should I sell to keep tax lowest?',
  'Which lots turn long term soon, and should I wait before selling them?',
  'Is my stock portfolio too concentrated in any holding or sector ETF?',
  'Would a Nifty 50 index fund serve me better than some of these stocks?',
]

export const ANALYSIS_PAGE_SUGGESTED_QUESTIONS = [
  'Summarise what this analysis page says about my funds in five points.',
  'Which fund categories trail the Nifty 50 the most, and what should I do about them?',
  'Which funds should I consolidate, keeping tax in mind?',
  'How much LTCG exemption is left this year, and how should I use it?',
  'Which units turn long term in the next 90 days?',
  'Are my Regular plan funds worth switching to Direct now?',
]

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
  CHAT_EMPTY: 'Try one of these:',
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
}
