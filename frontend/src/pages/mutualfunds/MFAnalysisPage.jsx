import { useCallback, useEffect, useRef, useState } from 'react'
import { useOwner } from '../../context/OwnerContext'
import { getAdvisorSnapshot, sendAdvisorChat } from '../../api/advisor'
import {
  ADVISOR_LABELS as L,
  ADVISOR_ROLES,
  MAX_HISTORY_SENT,
  MAX_MESSAGE_CHARS,
  SUGGESTED_QUESTIONS,
} from '../../constants/advisor'

const fmt = (n) =>
  `Rs.${Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`

const fmtDate = (d) =>
  d ? new Date(d).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }) : '-'

const gainColor = (n) => (n > 0 ? 'text-green-600' : n < 0 ? 'text-red-600' : 'text-gray-500')

function StatCard({ label, value, sub, tone }) {
  return (
    <div className="bg-white rounded-xl border border-gray-200 p-4">
      <div className="text-xs text-gray-500 mb-1">{label}</div>
      <div className={`text-lg font-bold ${tone || 'text-gray-900'}`}>{value}</div>
      {sub && <div className="text-xs text-gray-400 mt-1">{sub}</div>}
    </div>
  )
}

function Section({ title, children, right }) {
  return (
    <div className="bg-white rounded-xl border border-gray-200 p-5">
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-sm font-semibold text-gray-900">{title}</h2>
        {right}
      </div>
      {children}
    </div>
  )
}

function AllocationTable({ rows }) {
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="text-xs text-gray-500 border-b border-gray-100">
          <th className="text-left py-2 font-medium">Asset class</th>
          <th className="text-right py-2 font-medium">Current</th>
          <th className="text-right py-2 font-medium">Target</th>
          <th className="text-right py-2 font-medium">Gap</th>
          <th className="text-right py-2 font-medium">Gap value</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.asset_class} className="border-b border-gray-50">
            <td className="py-2 text-gray-800">{r.asset_class}</td>
            <td className="py-2 text-right">{r.current_pct.toFixed(1)}%</td>
            <td className="py-2 text-right text-gray-500">{r.target_pct.toFixed(1)}%</td>
            <td className={`py-2 text-right font-medium ${r.gap_pct > 0 ? 'text-orange-600' : r.gap_pct < 0 ? 'text-blue-600' : 'text-gray-500'}`}>
              {r.gap_pct > 0 ? '+' : ''}{r.gap_pct.toFixed(1)}%
            </td>
            <td className="py-2 text-right text-gray-600">{fmt(r.gap_value)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function TaxRow({ label, value, strong }) {
  return (
    <div className="flex justify-between py-1 text-sm">
      <span className={strong ? 'text-gray-900 font-medium' : 'text-gray-600'}>{label}</span>
      <span className={strong ? 'text-gray-900 font-semibold' : 'text-gray-800'}>{value}</span>
    </div>
  )
}

function TaxSummary({ snap }) {
  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
      <div>
        <div className="text-xs font-semibold text-gray-500 uppercase tracking-wider mb-2">
          Realised in {snap.financial_year}
        </div>
        <TaxRow label="Equity LTCG" value={fmt(snap.realised.equity_ltcg)} />
        <TaxRow label="Equity STCG" value={fmt(snap.realised.equity_stcg)} />
        <TaxRow label="Non-equity LTCG" value={fmt(snap.realised.non_equity_ltcg)} />
        <TaxRow label="Slab-rate gains" value={fmt(snap.realised.slab)} />
        <TaxRow label="Exemption used" value={fmt(snap.realised_tax.exemption_used)} />
        <TaxRow label="Estimated tax" value={fmt(snap.realised_tax.total)} strong />
      </div>
      <div>
        <div className="text-xs font-semibold text-gray-500 uppercase tracking-wider mb-2">
          If everything were sold today
        </div>
        <TaxRow label="Equity LTCG" value={fmt(snap.unrealised.equity_ltcg)} />
        <TaxRow label="Equity STCG" value={fmt(snap.unrealised.equity_stcg)} />
        <TaxRow label="Non-equity LTCG" value={fmt(snap.unrealised.non_equity_ltcg)} />
        <TaxRow label="Slab-rate gains" value={fmt(snap.unrealised.slab)} />
        <TaxRow label="Exemption available" value={fmt(snap.exemption_remaining)} />
        <TaxRow label="Estimated extra tax" value={fmt(snap.tax_if_all_sold.total)} strong />
      </div>
    </div>
  )
}

function PositionsTable({ positions }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-xs text-gray-500 border-b border-gray-100">
            <th className="text-left py-2 font-medium">Fund</th>
            <th className="text-left py-2 font-medium">Tax class</th>
            <th className="text-right py-2 font-medium">Value</th>
            <th className="text-right py-2 font-medium">Long-term gain</th>
            <th className="text-right py-2 font-medium">Short-term gain</th>
            <th className="text-right py-2 font-medium">Next long-term</th>
          </tr>
        </thead>
        <tbody>
          {positions.map((p) => (
            <tr key={`${p.folio_number}-${p.scheme_name}`} className="border-b border-gray-50 align-top">
              <td className="py-2 pr-3">
                <div className="text-gray-800">{p.scheme_name}</div>
                <div className="text-xs text-gray-400">{p.folio_number}</div>
              </td>
              <td className="py-2 text-gray-600">
                {p.tax_class}
                {p.tax_class_assumed && <span className="text-xs text-gray-400"> (inferred)</span>}
              </td>
              <td className="py-2 text-right">{fmt(p.current_value)}</td>
              <td className="py-2 text-right">
                <div className={gainColor(p.lt_gain)}>{fmt(p.lt_gain)}</div>
                <div className="text-xs text-gray-400">{p.lt_units.toLocaleString('en-IN')} units</div>
              </td>
              <td className="py-2 text-right">
                <div className={gainColor(p.st_gain + p.slab_gain)}>{fmt(p.st_gain + p.slab_gain)}</div>
                <div className="text-xs text-gray-400">
                  {(p.st_units + p.slab_units).toLocaleString('en-IN')} units
                </div>
              </td>
              <td className="py-2 text-right">
                <div className="text-gray-700">{fmtDate(p.next_long_term_date)}</div>
                {p.next_long_term_date && (
                  <div className="text-xs text-gray-400">
                    {p.next_long_term_units.toLocaleString('en-IN')} units
                  </div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function ChatPanel({ owner }) {
  const [messages, setMessages] = useState([])
  const [input, setInput]       = useState('')
  const [sending, setSending]   = useState(false)
  const [error, setError]       = useState(null)
  const bottomRef = useRef(null)

  useEffect(() => {
    setMessages([])
    setError(null)
  }, [owner])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, sending])

  async function send(text) {
    const content = text.trim()
    if (!content || sending) return
    const next = [...messages, { role: ADVISOR_ROLES.USER, content }]
    setMessages(next)
    setInput('')
    setError(null)
    setSending(true)
    try {
      const data = await sendAdvisorChat(owner, next.slice(-MAX_HISTORY_SENT))
      setMessages([...next, { role: ADVISOR_ROLES.ASSISTANT, content: data.reply }])
    } catch (e) {
      setError(e.response?.data?.detail || L.CHAT_FAILED)
      // Put the question back so it can be resent
      setMessages(messages)
      setInput(content)
    } finally {
      setSending(false)
    }
  }

  function onKeyDown(e) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      send(input)
    }
  }

  return (
    <div className="bg-white rounded-xl border border-gray-200 flex flex-col h-[calc(100vh-4rem)] sticky top-8">
      <div className="px-5 py-4 border-b border-gray-100 flex items-start justify-between">
        <div>
          <h2 className="text-sm font-semibold text-gray-900">{L.CHAT_TITLE}</h2>
          <p className="text-xs text-gray-500 mt-0.5">{L.CHAT_SUBTITLE}</p>
        </div>
        {messages.length > 0 && (
          <button
            onClick={() => { setMessages([]); setError(null) }}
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
              {SUGGESTED_QUESTIONS.map((q) => (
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
        <div ref={bottomRef} />
      </div>

      <div className="border-t border-gray-100 p-4">
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value.slice(0, MAX_MESSAGE_CHARS))}
          onKeyDown={onKeyDown}
          rows={3}
          placeholder={L.CHAT_PLACEHOLDER}
          className="w-full text-sm border border-gray-200 rounded-lg px-3 py-2 resize-none focus:outline-none focus:ring-2 focus:ring-blue-200"
        />
        <div className="flex items-center justify-between mt-2">
          <span className="text-xs text-gray-400 pr-3">{L.DISCLAIMER}</span>
          <button
            onClick={() => send(input)}
            disabled={sending || !input.trim()}
            className="bg-blue-600 text-white px-4 py-2 rounded-lg hover:bg-blue-700 text-sm font-medium disabled:opacity-50 shrink-0"
          >
            {L.SEND}
          </button>
        </div>
      </div>
    </div>
  )
}

export default function MFAnalysisPage() {
  const { owner } = useOwner()
  const [snap, setSnap]       = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError]     = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setSnap(await getAdvisorSnapshot(owner))
    } catch (e) {
      setError(e.response?.data?.detail || L.LOAD_FAILED)
    } finally {
      setLoading(false)
    }
  }, [owner])

  useEffect(() => { load() }, [load])

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">{L.PAGE_TITLE}</h1>
          <p className="text-sm text-gray-500 mt-1">{L.PAGE_SUBTITLE}</p>
        </div>
        <button
          onClick={load}
          disabled={loading}
          className="border border-gray-300 text-gray-700 px-4 py-2 rounded-lg hover:bg-gray-50 text-sm font-medium disabled:opacity-50"
        >
          {L.REFRESH}
        </button>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-5 gap-6 items-start">
        <div className="xl:col-span-3 space-y-6">
          {error && <div className="p-3 bg-red-50 text-red-700 rounded-lg text-sm">{error}</div>}
          {loading && !snap && (
            <div className="bg-white rounded-xl border border-gray-200 p-12 text-center text-sm text-gray-500">
              {L.LOADING}
            </div>
          )}

          {snap && (
            <>
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                <StatCard label="Current value" value={fmt(snap.total_value)} sub={`${snap.holdings_count} holdings`} />
                <StatCard label="Invested" value={fmt(snap.total_invested)} />
                <StatCard
                  label="Unrealised gain"
                  value={fmt(snap.total_pnl)}
                  tone={gainColor(snap.total_pnl)}
                  sub={snap.total_invested ? `${((snap.total_pnl / snap.total_invested) * 100).toFixed(1)}%` : null}
                />
                <StatCard
                  label={`LTCG exemption left, ${snap.financial_year}`}
                  value={fmt(snap.exemption_remaining)}
                  sub={`Tax so far ${fmt(snap.realised_tax.total)}`}
                />
              </div>

              {snap.warnings.length > 0 && (
                <div className="p-3 bg-yellow-50 border border-yellow-200 text-yellow-800 rounded-lg text-xs space-y-1">
                  {snap.warnings.map((w) => <div key={w}>{w}</div>)}
                </div>
              )}

              <Section title="Asset allocation vs target">
                <AllocationTable rows={snap.allocation} />
              </Section>

              <Section title={`Capital gains tax, ${snap.financial_year}`}>
                <TaxSummary snap={snap} />
                <p className="text-xs text-gray-400 mt-3">
                  FIFO lots, before cess and surcharge. Slab-rate gains assume 30%.
                </p>
              </Section>

              <Section title="Tax position by fund">
                <PositionsTable positions={snap.positions} />
              </Section>
            </>
          )}
        </div>

        <div className="xl:col-span-2">
          <ChatPanel owner={owner} />
        </div>
      </div>
    </div>
  )
}
