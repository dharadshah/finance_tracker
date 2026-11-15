export const ADVISOR_API = {
  SNAPSHOT: '/mf/advisor/snapshot',
  CHAT: '/mf/advisor/chat',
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
  REFRESH: 'Refresh data',
  LOADING: 'Loading portfolio...',
  LOAD_FAILED: 'Could not load the portfolio analysis.',
  CHAT_FAILED: 'The advisor could not answer. Please try again.',
  DISCLAIMER: 'AI-generated guidance based on your tracker data. Verify tax figures with a chartered accountant before large redemptions.',
  YOU: 'You',
  ADVISOR: 'Advisor',
}
