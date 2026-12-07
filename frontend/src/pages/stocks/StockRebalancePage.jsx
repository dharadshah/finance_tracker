// Stock Rebalance page: the stock rebalance agent's full review (streamed progress,
// then the report) and a chat with the same agent.
import { useEffect, useRef, useState } from 'react'
import { useOwner } from '../../context/owner'
import { cancelAdvisorChat } from '../../api/advisor'
import {
  getStockPlanSettings, saveStockPlanSettings, sendStockRebalanceChat, streamStockRebalance,
} from '../../api/stockRebalance'
import AdvisorChatPanel from '../../components/advisor/AdvisorChatPanel'
import AgentProgress from '../../components/rebalance/AgentProgress'
import StockRebalanceReport from '../../components/stocks/StockRebalanceReport'
import { AGENT_EVENT } from '../../constants/mutualFunds'
import { STOCK_REBALANCE_PLAN, STOCK_REBALANCE_TEXT as T } from '../../constants/stockRebalance'
import { applyAgentEvent, formatElapsed, initialProgress } from '../../utils/agentProgress'
import { inrShort } from '../../utils/format'

const toAmount = (text) => {
  const v = Number(String(text).replace(/[^0-9.]/g, ''))
  return Number.isFinite(v) && v > 0 ? v : null
}

function PlanControls({ owner, cash, setCash, reinvest, setReinvest, disabled }) {
  const [baseline, setBaseline] = useState('')
  const [pending, setPending] = useState(null)
  const [note, setNote] = useState(null)

  useEffect(() => {
    let live = true
    getStockPlanSettings(owner)
      .then((s) => {
        if (!live) return
        setBaseline(s.baseline_amount ? String(Math.round(s.baseline_amount)) : '')
        setPending(s.pending_reinvestment)
      })
      .catch(() => {})
    return () => { live = false }
  }, [owner])

  async function save() {
    setNote(null)
    try {
      await saveStockPlanSettings(owner, toAmount(baseline))
      setNote(T.BASELINE_SAVED)
    } catch (e) {
      setNote(e.response?.data?.detail || T.BASELINE_FAILED)
    }
  }

  return (
    <div className="bg-white rounded-xl border border-gray-200 p-4 mb-6 grid grid-cols-1 md:grid-cols-3 gap-4">
      <div>
        <label className="text-xs font-medium text-gray-600">{T.BASELINE}</label>
        <div className="flex gap-2 mt-1">
          <input
            value={baseline}
            onChange={(e) => setBaseline(e.target.value)}
            disabled={disabled}
            inputMode="numeric"
            className="w-full text-sm border border-gray-200 rounded-lg px-3 py-1.5"
          />
          <button onClick={save} disabled={disabled}
                  className="border border-gray-300 text-gray-700 px-3 py-1.5 rounded-lg hover:bg-gray-50 text-sm disabled:opacity-50">
            {T.BASELINE_SAVE}
          </button>
        </div>
        <div className="text-xs text-gray-400 mt-1">{note || T.BASELINE_HINT}</div>
      </div>
      <div>
        <label className="text-xs font-medium text-gray-600">{T.CASH}</label>
        <input
          value={cash}
          onChange={(e) => setCash(e.target.value)}
          disabled={disabled}
          inputMode="numeric"
          className="w-full mt-1 text-sm border border-gray-200 rounded-lg px-3 py-1.5"
        />
        <div className="text-xs text-gray-400 mt-1">{T.CASH_HINT}</div>
        <label className="flex items-center gap-2 mt-2 text-xs text-gray-700">
          <input type="checkbox" checked={reinvest} onChange={(e) => setReinvest(e.target.checked)} disabled={disabled} />
          {T.REINVEST}
        </label>
        <div className="text-xs text-gray-400">{T.REINVEST_HINT}</div>
      </div>
      <div>
        <div className="text-xs font-medium text-gray-600">{T.PENDING}</div>
        <div className="text-lg font-semibold text-gray-900 mt-1">{pending == null ? '-' : inrShort(pending)}</div>
      </div>
    </div>
  )
}

export default function StockRebalancePage() {
  const { owner } = useOwner()
  const [cash, setCash] = useState('')
  const [reinvest, setReinvest] = useState(true)
  const [report, setReport] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [progress, setProgress] = useState(null)
  const [startedAt, setStartedAt] = useState(null)
  const [finishedAt, setFinishedAt] = useState(null)
  const [now, setNow] = useState(0)
  const controllerRef = useRef(null)

  useEffect(() => {
    if (!loading) return
    const id = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [loading])

  // Stop the agent if the page is left while it runs
  useEffect(() => () => controllerRef.current?.abort(), [])

  async function run() {
    const controller = new AbortController()
    controllerRef.current = controller
    const start = Date.now()
    setLoading(true)
    setError(null)
    setReport(null)
    setProgress(initialProgress(STOCK_REBALANCE_PLAN))
    setStartedAt(start)
    setNow(start)
    setFinishedAt(null)
    try {
      await streamStockRebalance(owner, toAmount(cash), reinvest, (event) => {
        setProgress((p) => applyAgentEvent(p, event))
        if (event.type === AGENT_EVENT.REPORT) setReport(event.report)
        else if (event.type === AGENT_EVENT.ERROR) setError(event.detail || T.FAILED)
      }, controller.signal)
    } catch (e) {
      setError(controller.signal.aborted ? T.STOPPED : (e.message || T.FAILED))
      if (controller.signal.aborted) setProgress((p) => applyAgentEvent(p, { type: AGENT_EVENT.ERROR }))
    } finally {
      controllerRef.current = null
      setLoading(false)
      setFinishedAt(Date.now())
    }
  }

  const elapsed = startedAt ? formatElapsed((finishedAt || now) - startedAt) : ''

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">{T.TITLE}</h1>
          <p className="text-sm text-gray-500 mt-1">{T.SUBTITLE}</p>
        </div>
        {loading ? (
          <button onClick={() => controllerRef.current?.abort()}
                  className="bg-red-600 text-white px-6 py-2.5 rounded-lg hover:bg-red-700 text-sm font-medium">
            {T.STOP}
          </button>
        ) : (
          <button onClick={run}
                  className="bg-blue-600 text-white px-6 py-2.5 rounded-lg hover:bg-blue-700 text-sm font-medium">
            {T.RUN}
          </button>
        )}
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-5 gap-6 items-start">
        <div className="xl:col-span-3 min-w-0">
          <PlanControls key={owner} owner={owner} cash={cash} setCash={setCash}
                        reinvest={reinvest} setReinvest={setReinvest} disabled={loading} />

          {error && <div className="mb-4 p-3 bg-red-50 text-red-700 rounded-lg text-sm">{error}</div>}
          {loading && <p className="text-xs text-gray-500 mb-3">{T.RUNNING}</p>}

          {progress && (
            <AgentProgress progress={progress} running={loading} elapsed={elapsed} text={T}
                           title={loading ? T.PROGRESS_TITLE : T.STEPS_TITLE} />
          )}

          {report && <StockRebalanceReport report={report} />}

          {!report && !loading && (
            <div className="bg-white rounded-xl border border-gray-200 p-12 text-center">
              <div className="text-gray-400 text-sm mb-2">{T.EMPTY_TITLE}</div>
              <div className="text-gray-300 text-xs">{T.EMPTY_HINT}</div>
            </div>
          )}
        </div>

        <div className="xl:col-span-2">
          <AdvisorChatPanel
            key={owner}
            owner={owner}
            title={T.CHAT_TITLE}
            subtitle={T.CHAT_SUBTITLE}
            placeholder={T.CHAT_PLACEHOLDER}
            onSend={(o, messages, opts) => sendStockRebalanceChat(o, messages, opts)}
            onCancel={cancelAdvisorChat}
          />
        </div>
      </div>
    </div>
  )
}
