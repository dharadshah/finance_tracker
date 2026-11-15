import client from './client'
import { ADVISOR_API } from '../constants/advisor'

export async function getAdvisorSnapshot(owner) {
  const res = await client.get(ADVISOR_API.SNAPSHOT, { params: { owner } })
  return res.data
}

export async function sendAdvisorChat(owner, messages, benchmark) {
  const res = await client.post(ADVISOR_API.CHAT, { owner, messages, ...(benchmark ? { benchmark } : {}) })
  return res.data
}

export async function sendStockAdvisorChat(owner, messages, benchmark) {
  const res = await client.post(ADVISOR_API.STOCK_CHAT, { owner, messages, ...(benchmark ? { benchmark } : {}) })
  return res.data
}
