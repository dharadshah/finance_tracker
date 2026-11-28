// Advisor chat panel shared by the MF Analysis page and the Stock / MF Portfolio
// Analysis pages. Chat history lives here; give the panel key={owner} so it resets
// when the owner changes.
//
// onSend(owner, messages, { signal, requestId }) must pass `signal` to axios.
// With onCancel(requestId) set, a Stop button replaces Send while the advisor is
// working: it aborts the request and asks the backend to stop the AI call.
import { useEffect, useRef, useState } from 'react'
import {
  ADVISOR_LABELS as L,
  ADVISOR_ROLES,
  MAX_HISTORY_SENT,
  MAX_MESSAGE_CHARS,
} from '../../constants/advisor'

export default function AdvisorChatPanel({
  owner,
  onSend,
  suggestions,
  title = L.CHAT_TITLE,
  subtitle = L.CHAT_SUBTITLE,
  placeholder = L.CHAT_PLACEHOLDER,
  heightClass = 'h-[calc(100vh-4rem)] sticky top-8',
  onCancel,
}) {
  const [messages, setMessages] = useState([])
  const [input, setInput]       = useState('')
  const [sending, setSending]   = useState(false)
  const [error, setError]       = useState(null)
  const [notice, setNotice]     = useState(null)
  const bottomRef = useRef(null)
  const pendingRef = useRef(null)     // { controller, requestId, content, before } of the request in flight

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, sending])

  async function send(text) {
    const content = text.trim()
    if (!content || sending) return
    const next = [...messages, { role: ADVISOR_ROLES.USER, content }]
    const controller = new AbortController()
    const requestId = newRequestId()
    const pending = { controller, requestId, content, before: messages }
    pendingRef.current = pending
    setMessages(next)
    setInput('')
    setError(null)
    setNotice(null)
    setSending(true)
    try {
      const data = await onSend(owner, next.slice(-MAX_HISTORY_SENT), { signal: controller.signal, requestId })
      if (pendingRef.current !== pending) return          // stopped meanwhile
      setMessages([...next, { role: ADVISOR_ROLES.ASSISTANT, content: data.reply }])
    } catch (e) {
      if (pendingRef.current !== pending || controller.signal.aborted) return   // Stop already handled it
      setError(e.response?.data?.detail || L.CHAT_FAILED)
      // Put the question back so it can be resent
      setMessages(messages)
      setInput(content)
    } finally {
      if (pendingRef.current === pending) {
        pendingRef.current = null
        setSending(false)
      }
    }
  }

  function stop() {
    const pending = pendingRef.current
    if (!pending) return
    pendingRef.current = null
    pending.controller.abort()                              // drop the HTTP request
    onCancel?.(pending.requestId)?.catch?.(() => {})        // and stop the AI call on the server
    setMessages(pending.before)
    setInput(pending.content)
    setSending(false)
    setNotice(L.STOPPED)
  }

  function onKeyDown(e) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      send(input)
    }
  }

  return (
    <div className={`bg-white rounded-xl border border-gray-200 flex flex-col ${heightClass}`}>
      <div className="px-5 py-4 border-b border-gray-100 flex items-start justify-between">
        <div>
          <h2 className="text-sm font-semibold text-gray-900">{title}</h2>
          <p className="text-xs text-gray-500 mt-0.5">{subtitle}</p>
        </div>
        {messages.length > 0 && (
          <button
            onClick={() => { setMessages([]); setError(null); setNotice(null) }}
            disabled={sending}
            className="text-xs text-gray-500 hover:text-gray-800 disabled:opacity-50"
          >
            {L.CHAT_CLEAR}
          </button>
        )}
      </div>

      <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4">
        {messages.length === 0 && !sending && (
          <div>
            <div className="text-xs text-gray-500 mb-2">{L.CHAT_EMPTY}</div>
            <div className="space-y-2">
              {suggestions.map((q) => (
                <button
                  key={q}
                  onClick={() => send(q)}
                  className="block w-full text-left text-sm text-gray-700 bg-gray-50 hover:bg-blue-50 hover:text-blue-700 border border-gray-200 rounded-lg px-3 py-2"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m, i) => (
          <div key={i} className={m.role === ADVISOR_ROLES.USER ? 'flex justify-end' : 'flex justify-start'}>
            <div
              className={`max-w-[90%] rounded-lg px-3 py-2 text-sm whitespace-pre-wrap leading-relaxed ${
                m.role === ADVISOR_ROLES.USER
                  ? 'bg-blue-600 text-white'
                  : 'bg-gray-50 border border-gray-200 text-gray-800'
              }`}
            >
              <div className={`text-xs mb-1 ${m.role === ADVISOR_ROLES.USER ? 'text-blue-100' : 'text-gray-400'}`}>
                {m.role === ADVISOR_ROLES.USER ? L.YOU : L.ADVISOR}
              </div>
              {m.content}
            </div>
          </div>
        ))}

        {sending && <div className="text-sm text-gray-500">{L.CHAT_THINKING}</div>}
        {error && <div className="p-3 bg-red-50 text-red-700 rounded-lg text-sm">{error}</div>}
        {notice && <div className="p-3 bg-gray-50 border border-gray-200 text-gray-600 rounded-lg text-sm">{notice}</div>}
        <div ref={bottomRef} />
      </div>

      <div className="border-t border-gray-100 p-4">
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value.slice(0, MAX_MESSAGE_CHARS))}
          onKeyDown={onKeyDown}
          rows={3}
          placeholder={placeholder}
          className="w-full text-sm border border-gray-200 rounded-lg px-3 py-2 resize-none focus:outline-none focus:ring-2 focus:ring-blue-200"
        />
        <div className="flex items-center justify-between mt-2">
          <span className="text-xs text-gray-400 pr-3">{L.DISCLAIMER}</span>
          {sending && onCancel ? (
            <button
              onClick={stop}
              className="bg-red-600 text-white px-4 py-2 rounded-lg hover:bg-red-700 text-sm font-medium shrink-0"
            >
              {L.STOP}
            </button>
          ) : (
            <button
              onClick={() => send(input)}
              disabled={sending || !input.trim()}
              className="bg-blue-600 text-white px-4 py-2 rounded-lg hover:bg-blue-700 text-sm font-medium disabled:opacity-50 shrink-0"
            >
              {L.SEND}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}

function newRequestId() {
  return typeof crypto !== 'undefined' && crypto.randomUUID
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}
