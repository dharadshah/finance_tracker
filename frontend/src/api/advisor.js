import client from './client'
import { ADVISOR_API } from '../constants/advisor'

export async function getAdvisorSnapshot(owner) {
  const res = await client.get(ADVISOR_API.SNAPSHOT, { params: { owner } })
  return res.data
}

// opts: { signal, requestId } so the chat panel's Stop button can abort the request
function chatBody(owner, messages, benchmark, opts) {
  return {
    owner,
    messages: messages.map(({ role, content }) => ({ role, content })),
    ...(benchmark ? { benchmark } : {}),
    ...(opts?.requestId ? { request_id: opts.requestId } : {}),
  }
}

export async function sendAdvisorChat(owner, messages, benchmark, opts) {
  const res = await client.post(ADVISOR_API.CHAT, chatBody(owner, messages, benchmark, opts), { signal: opts?.signal })
  return res.data
}

export async function sendStockAdvisorChat(owner, messages, benchmark, opts) {
  const res = await client.post(ADVISOR_API.STOCK_CHAT, chatBody(owner, messages, benchmark, opts), { signal: opts?.signal })
  return res.data
}

// Tells the backend to stop working on a chat request (closes the AI call)
export async function cancelAdvisorChat(requestId) {
  const res = await client.post(ADVISOR_API.CANCEL(requestId))
  return res.data
}
