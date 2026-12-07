import client from './client'
import { STOCK_REBALANCE_API } from '../constants/stockRebalance'
import { streamAgent } from './rebalance'

export async function getStockPlanSettings(owner) {
  const res = await client.get(STOCK_REBALANCE_API.SETTINGS, { params: { owner } })
  return res.data
}

export async function saveStockPlanSettings(owner, baselineAmount) {
  const res = await client.put(STOCK_REBALANCE_API.SETTINGS, { baseline_amount: baselineAmount }, { params: { owner } })
  return res.data
}

export function streamStockRebalance(owner, cash, reinvestSales, onEvent, signal) {
  return streamAgent(STOCK_REBALANCE_API.STREAM(owner, cash, reinvestSales), onEvent, signal)
}

// opts: { signal, requestId } so the chat panel's Stop button can abort the request
export async function sendStockRebalanceChat(owner, messages, opts) {
  const body = {
    owner,
    messages: messages.map(({ role, content }) => ({ role, content })),
    ...(opts?.requestId ? { request_id: opts.requestId } : {}),
  }
  const res = await client.post(STOCK_REBALANCE_API.CHAT, body, { signal: opts?.signal })
  return res.data
}
