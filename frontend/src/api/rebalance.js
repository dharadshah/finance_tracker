// Rebalance agents (MF and stocks): stream progress events (one JSON object per
// line) until a "report" or "error" line. Aborting `signal` closes the connection,
// which stops the agent on the server.
import { REBALANCE_API } from '../constants/mutualFunds'

export function streamRebalance(owner, onEvent, signal) {
  return streamAgent(REBALANCE_API.STREAM(owner), onEvent, signal)
}

export async function streamAgent(url, onEvent, signal) {
  const res = await fetch(url, { method: 'POST', signal })
  if (!res.ok || !res.body) {
    const detail = await res.text().catch(() => '')
    throw new Error(detail || `HTTP ${res.status}`)
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    buffer = lines.pop()
    for (const line of lines) {
      if (line.trim()) onEvent(JSON.parse(line))
    }
  }
  if (buffer.trim()) onEvent(JSON.parse(buffer))
}
