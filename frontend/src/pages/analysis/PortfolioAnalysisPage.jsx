import { useEffect, useState } from 'react'
import { useOwner } from '../../context/owner'
import { getAnalysis, refreshMarketData } from '../../api/portfolioAnalysis'
import { sendAdvisorChat, sendStockAdvisorChat } from '../../api/advisor'
import { ANALYSIS_CHAT_LABELS as CL } from '../../constants/advisor'
import AdvisorChatPanel from '../../components/advisor/AdvisorChatPanel'
import {
  ANALYSIS_LABELS as L, ASSET, BENCHMARK_OPTIONS, DEFAULT_PERIOD, MOVERS_RANGE, PAGE_TEXT,
} from '../../constants/portfolioAnalysis'
import { Slider } from '../../components/analysis/ui'
import {
  AllocationSection, CapitalGainsSection, CategoryGapSection, DataChecks, HoldingPeriodSection, HoldingsDetail,
  MoversSection, ObservationsSection, PriceVsCostSection, SummarySection,
} from '../../components/analysis/sections'

// embedded: shown inside another page's tab (smaller heading)
export default function PortfolioAnalysisPage({ asset, embedded = false }) {
  const { owner } = useOwner()
  const text = PAGE_TEXT[asset]
  const isFunds = asset === ASSET.FUNDS
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [reloadKey, setReloadKey] = useState(0)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState(null)
  const [refreshNote, setRefreshNote] = useState(null)
  const [benchmark, setBenchmark] = useState(BENCHMARK_OPTIONS[0].value)
  const [period, setPeriod] = useState(DEFAULT_PERIOD)
  const [compare, setCompare] = useState('')
  const [topN, setTopN] = useState(MOVERS_RANGE.default)
  const [chatOpen, setChatOpen] = useState(false)
  const sendChat = (o, messages, opts) => (isFunds ? sendAdvisorChat : sendStockAdvisorChat)(o, messages, benchmark, opts)

  useEffect(() => {
    let live = true
    getAnalysis(asset, owner, benchmark)
      .then((d) => { if (live) { setData(d); setError(null) } })
      .catch((e) => live && setError(e.response?.data?.detail || L.LOAD_FAILED))
      .finally(() => live && setLoading(false))
    return () => { live = false }
  }, [asset, owner, benchmark, reloadKey])

  async function refresh() {
    setRefreshing(true)
    setError(null)
    setRefreshNote(null)
    try {
      const r = await refreshMarketData()
      const failed = [...r.stocks_failed, ...r.funds_unmatched, ...r.errors]
      setRefreshNote(
        `Updated ${r.stocks_updated} stocks and ${r.funds_verified} funds in ${r.seconds}s.` +
        (failed.length ? ` ${failed.length} item(s) need attention (see Data checks).` : ''),
      )
      setReloadKey((k) => k + 1)
    } catch (e) {
      setError(e.response?.data?.detail || L.REFRESH_FAILED)
    } finally {
      setRefreshing(false)
    }
  }

  const holdings = data?.holdings || []

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          {embedded
            ? <h2 className="text-lg font-semibold text-gray-900">{text.title}</h2>
            : <h1 className="text-2xl font-bold text-gray-900">{text.title}</h1>}
          <p className="text-sm text-gray-500 mt-1">{text.subtitle}. {L.DISCLAIMER}</p>
        </div>
        <div className="flex gap-2 shrink-0">
          <button
            onClick={() => setChatOpen(true)}
            className="border border-blue-600 text-blue-700 px-4 py-2 rounded-lg hover:bg-blue-50 text-sm font-medium"
          >
            {CL.OPEN}
          </button>
          <button
            onClick={refresh}
            disabled={refreshing}
            className="bg-blue-600 text-white px-4 py-2 rounded-lg hover:bg-blue-700 text-sm font-medium disabled:opacity-50"
          >
            {refreshing ? L.REFRESHING : L.REFRESH}
          </button>
        </div>
      </div>

      {/* Advisor side panel: kept mounted while closed so the conversation survives */}
      <div
        className={`fixed inset-y-0 right-0 z-40 w-full max-w-[520px] p-3 bg-gray-100/95 shadow-2xl border-l border-gray-200 transition-transform duration-200 ${
          chatOpen ? 'translate-x-0' : 'translate-x-full'
        }`}
        aria-hidden={!chatOpen}
      >
        <div className="flex justify-end mb-2">
          <button onClick={() => setChatOpen(false)} className="text-sm text-gray-600 hover:text-gray-900 px-2 py-1">
            {CL.CLOSE}
          </button>
        </div>
        <AdvisorChatPanel
          key={`${asset}-${owner}`}
          owner={owner}
          onSend={sendChat}
          title={isFunds ? CL.FUND_TITLE : CL.STOCK_TITLE}
          subtitle={isFunds ? CL.FUND_SUBTITLE : CL.STOCK_SUBTITLE}
          {...(isFunds ? {} : { placeholder: CL.STOCK_PLACEHOLDER })}
          heightClass="h-[calc(100vh-4.5rem)]"
        />
      </div>

      <div className="bg-white rounded-xl border border-gray-200 px-5 py-3 flex flex-wrap items-center gap-x-6 gap-y-3 text-sm">
        <label className="flex items-center gap-2 text-gray-600">{L.PERIOD}
          <select value={period} onChange={(e) => setPeriod(e.target.value)} className="border border-gray-300 rounded-lg px-2 py-1.5">
            {(data?.periods || [DEFAULT_PERIOD]).map((p) => <option key={p}>{p}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-2 text-gray-600">{L.COMPARE}
          <select value={compare} onChange={(e) => setCompare(e.target.value)} className="border border-gray-300 rounded-lg px-2 py-1.5">
            <option value="">{L.COMPARE_NONE}</option>
            {(data?.periods || []).filter((p) => p !== period).map((p) => <option key={p}>{p}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-2 text-gray-600">{L.BENCHMARK}
          <select value={benchmark} onChange={(e) => setBenchmark(e.target.value)} className="border border-gray-300 rounded-lg px-2 py-1.5">
            {BENCHMARK_OPTIONS.map((b) => <option key={b.value} value={b.value}>{b.label}</option>)}
          </select>
        </label>
        <Slider label={L.TOP_N} min={MOVERS_RANGE.min} max={MOVERS_RANGE.max} value={topN} onChange={setTopN} />
        {data && (
          <span className="text-xs text-gray-400 ml-auto">
            Nifty data to {data.benchmark.last_date || 'n/a'}
          </span>
        )}
      </div>

      {refreshNote && <div className="p-3 bg-green-50 text-green-800 rounded-lg text-sm">{refreshNote}</div>}
      {error && <div className="p-3 bg-red-50 text-red-700 rounded-lg text-sm">{error}</div>}
      {loading && !data && <div className="bg-white rounded-xl border border-gray-200 p-12 text-center text-sm text-gray-500">{L.LOADING}</div>}

      {data && (
        <>
          <DataChecks data={data} />
          {!holdings.length ? (
            <div className="bg-white rounded-xl border border-gray-200 p-8 text-sm text-gray-500">No open {text.noun} found for {owner}.</div>
          ) : (
            <>
              <SummarySection summary={data.summary} benchLabel={data.benchmark.label} noun={text.noun} />
              <MoversSection holdings={holdings} period={period} compare={compare || null} topN={topN} />
              <AllocationSection holdings={holdings} isFunds={isFunds} />
              <HoldingPeriodSection holdings={holdings} benchLabel={data.benchmark.label} noun={text.noun} />
              {isFunds && <CategoryGapSection gaps={data.category_gaps} holdings={holdings} />}
              <PriceVsCostSection asset={asset} owner={owner} holdings={holdings} priceWord={text.priceWord} />
              <CapitalGainsSection data={data} />
              <ObservationsSection observations={data.observations} />
              <HoldingsDetail holdings={holdings} period={period} priceWord={text.priceWord} />
            </>
          )}
        </>
      )}
    </div>
  )
}
