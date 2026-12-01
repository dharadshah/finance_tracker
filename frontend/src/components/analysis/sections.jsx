import { useEffect, useMemo, useState } from 'react'
import PlotlyChart from '../charts/PlotlyChart'
import { Collapsible, DataTable, Metric, Section, Slider, Tabs } from './ui'
import {
  allocationFigure, categoryGapFigure, holdingPeriodFigure, moversFigure, moversScatter, priceVsCostFigure,
} from './figures'
import {
  ANALYSIS_LABELS as L, CATEGORY_GAP_NOTE, DEFAULT_PRICE_WINDOW, GAINS_NOTE, HOLDINGS_RANGE,
  HOLDING_PERIOD_NOTE, LOOK_AHEAD_RANGE, PRICE_WINDOWS,
} from '../../constants/portfolioAnalysis'
import { fmtDate, gainClass, inr, inrShort, num, pct } from '../../utils/format'
import { getPriceHistory } from '../../api/portfolioAnalysis'

const money = (v) => inr(v)
const pctFmt = (v) => pct(v)
const gainCls = (v) => gainClass(v)

// ── Summary ─────────────────────────────────────────────────────────────────

export function SummarySection({ summary, benchLabel, noun }) {
  const gap = summary.xirr !== null && summary.bench_xirr !== null ? summary.xirr - summary.bench_xirr : null
  return (
    <Section
      title={L.SUMMARY}
      note={`XIRR uses every buy and sell plus today's value. The Nifty figure invests the same rupees on the same dates in the Nifty 50 (${benchLabel}).${noun === 'stocks' ? ' Stock returns exclude dividends (not in the tradebook).' : ''}`}
    >
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        <Metric label="Current value" value={inrShort(summary.value)}
          delta={`${inrShort(summary.gain, true)} (${pct(summary.gain_pct)})`} deltaClass={gainClass(summary.gain)} />
        <Metric label="Invested (open holdings)" value={inrShort(summary.invested)} />
        <Metric label="Realized gain to date" value={inrShort(summary.realized, true)} />
        <Metric label="XIRR (all cash flows)" value={pct(summary.xirr, 1, false)}
          delta={gap !== null ? `${gap >= 0 ? '+' : ''}${gap.toFixed(1)} pts vs Nifty` : null} deltaClass={gainClass(gap)} />
        <Metric label="Nifty 50, same cash flows" value={pct(summary.bench_xirr, 1, false)} />
      </div>
    </Section>
  )
}

// ── Biggest movers ──────────────────────────────────────────────────────────

export function MoversSection({ holdings, period, compare, topN }) {
  const [tab, setTab] = useState('pct')
  const rows = useMemo(() => holdings.map((h) => {
    const p = h.changes?.[period]
    const c = compare ? h.changes?.[compare] : null
    const rs = (v) => (v === null || v === undefined ? null : (h.value * v) / (100 + v))
    return { ...h, periodPct: p ?? null, comparePct: c ?? null, periodRs: rs(p), compareRs: rs(c) }
  }).filter((r) => r.periodPct !== null), [holdings, period, compare])

  const fig = useMemo(() => {
    if (!rows.length) return null
    const sRs = (v) => inrShort(v, true)
    const sPct = (v) => `${v >= 0 ? '+' : ''}${v.toFixed(1)}%`
    if (tab === 'pct') {
      return moversFigure(rows, { rankKey: 'periodPct', compareKey: 'comparePct', pairKey: 'periodRs', comparePairKey: 'compareRs',
        fmt: sPct, pairFmt: sRs, axisLabel: '% change', period, compare, topN })
    }
    if (tab === 'rs') {
      return moversFigure(rows, { rankKey: 'periodRs', compareKey: 'compareRs', pairKey: 'periodPct', comparePairKey: 'comparePct',
        fmt: sRs, pairFmt: sPct, axisLabel: '₹ gain / loss', period, compare, topN })
    }
    return moversScatter(rows, { period, compare })
  }, [rows, tab, period, compare, topN])

  return (
    <Section title={`${L.MOVERS}: ${period}${compare ? ` vs ${compare}` : ''}`}>
      {!rows.length ? <p className="text-sm text-gray-500">{L.NO_HISTORY}</p> : (
        <>
          <Tabs active={tab} onChange={setTab} tabs={[
            { key: 'pct', label: 'By % change' }, { key: 'rs', label: 'By ₹ impact on portfolio' }, { key: 'xy', label: 'All positions (XY plot)' },
          ]} />
          {tab === 'xy' && (
            <p className="text-xs text-gray-500 mb-2">
              Every holding with price history. Bubble size = position value.
              {compare && ' Top-right = up in both periods; bottom-left = down in both; top-left = recent dip in a longer-term winner; bottom-right = recent pop in a longer-term loser.'}
            </p>
          )}
          <PlotlyChart data={fig.data} layout={fig.layout} />
        </>
      )}
    </Section>
  )
}

// ── Allocation ──────────────────────────────────────────────────────────────

export function AllocationSection({ holdings, isFunds }) {
  const [tab, setTab] = useState('holding')
  const [n, setN] = useState(HOLDINGS_RANGE.default)
  const groupBy = (key) => {
    const m = new Map()
    holdings.forEach((h) => m.set(h[key], (m.get(h[key]) || 0) + (h.value || 0)))
    return [...m.entries()].map(([name, value]) => ({ name, value }))
  }
  const rows = useMemo(() => {
    if (tab === 'holding') {
      const top = [...holdings].sort((a, b) => (b.value || 0) - (a.value || 0)).slice(0, n)
      const rest = holdings.reduce((s, h) => s + (h.value || 0), 0) - top.reduce((s, h) => s + (h.value || 0), 0)
      const out = top.map((h) => ({ name: h.label, value: h.value || 0 }))
      if (rest > 0.5) out.push({ name: 'Other (rest)', value: rest })
      return out
    }
    return groupBy(tab)
  }, [holdings, tab, n])   // eslint-disable-line react-hooks/exhaustive-deps
  const fig = useMemo(() => allocationFigure(rows), [rows])
  const tabs = [{ key: 'holding', label: 'By holding' }, { key: 'category', label: isFunds ? 'By fund category' : 'By type' }]
  if (isFunds) tabs.push({ key: 'house', label: 'By fund house' })
  return (
    <Section title={L.ALLOCATION}>
      <Tabs tabs={tabs} active={tab} onChange={setTab} />
      {tab === 'holding' && <div className="mb-2"><Slider label="Holdings to show" min={HOLDINGS_RANGE.min} max={HOLDINGS_RANGE.max} value={n} onChange={setN} /></div>}
      <PlotlyChart data={fig.data} layout={fig.layout} />
    </Section>
  )
}

// ── Holding period vs annualized return ──────────────────────────────────────

export function HoldingPeriodSection({ holdings, benchLabel, noun }) {
  const rows = useMemo(() => holdings.filter((h) => h.purchase_date && h.value).map((h) => ({
    label: h.label, name: h.name, years: h.years_held, weight: h.weight_pct, annualized: h.annualized, bench: h.bench,
    value: h.value, under1yr: h.under_1yr, purchaseDate: fmtDate(h.purchase_date), category: h.category,
  })), [holdings])
  const byYears = useMemo(() => holdingPeriodFigure(rows, benchLabel, 'years'), [rows, benchLabel])
  const byWeight = useMemo(() => holdingPeriodFigure(rows, benchLabel, 'weight'), [rows, benchLabel])
  return (
    <Section title={L.HOLDING_PERIOD} note={HOLDING_PERIOD_NOTE}>
      <p className="text-xs font-medium text-gray-600 mt-2">By years held</p>
      <PlotlyChart data={byYears.data} layout={byYears.layout} />
      <p className="text-xs font-medium text-gray-600 mt-4">By % of {noun}</p>
      <PlotlyChart data={byWeight.data} layout={byWeight.layout} />
      <div className="mt-3">
        <Collapsible title="Chart data as a table">
          <DataTable
            initialSort={{ key: 'years', dir: 'desc' }}
            rows={rows.map((r) => ({ ...r, gap: r.annualized !== null && r.bench !== null ? r.annualized - r.bench : null }))}
            columns={[
              { key: 'name', label: 'Name' }, { key: 'category', label: 'Category' }, { key: 'purchaseDate', label: 'Avg purchase date' },
              { key: 'years', label: 'Years held', align: 'right', format: (v) => num(v, 2) },
              { key: 'annualized', label: 'Annualized %', align: 'right', format: pctFmt, className: gainCls },
              { key: 'bench', label: 'Nifty %', align: 'right', format: pctFmt },
              { key: 'gap', label: 'Gap vs Nifty (pts)', align: 'right', format: (v) => num(v, 1), className: gainCls },
              { key: 'value', label: 'Value', align: 'right', format: money },
              { key: 'weight', label: '% of portfolio', align: 'right', format: (v) => num(v, 1) },
            ]}
          />
        </Collapsible>
      </div>
    </Section>
  )
}

// ── Funds vs the Nifty, by category ──────────────────────────────────────────

export function CategoryGapSection({ gaps, holdings }) {
  const fig = useMemo(() => categoryGapFigure(gaps), [gaps])
  const withGap = holdings.filter((h) => h.annualized !== null && h.bench !== null)
  if (!withGap.length) return <Section title={L.CATEGORY_GAP}><p className="text-sm text-gray-500">Needs the Nifty 50 history. Refresh market data.</p></Section>
  const behind = withGap.filter((h) => h.annualized - h.bench < -0.05)
  const behindValue = behind.reduce((s, h) => s + (h.value || 0), 0)
  const total = withGap.reduce((s, h) => s + (h.value || 0), 0)
  return (
    <Section title={L.CATEGORY_GAP} note={CATEGORY_GAP_NOTE}>
      <p className="text-sm text-gray-700 mb-2">
        <b>{behind.length} of {withGap.length}</b> funds have returned less than the Nifty 50 on the same dates, holding{' '}
        <b>{inrShort(behindValue)}</b> (<b>{total ? ((behindValue / total) * 100).toFixed(0) : 0}%</b> of fund value).
      </p>
      <PlotlyChart data={fig.data} layout={fig.layout} />
      <DataTable
        rows={gaps.map((g) => ({ ...g, list: g.funds_behind.map((f) => `${f.label} (${f.gap >= 0 ? '+' : ''}${f.gap.toFixed(1)})`).join(', ') || '-' }))}
        columns={[
          { key: 'category', label: 'Category' }, { key: 'funds', label: 'Funds', align: 'right' },
          { key: 'behind', label: 'Behind Nifty', align: 'right' },
          { key: 'value_pct', label: "% of funds' value", align: 'right', format: (v) => num(v, 1) },
          { key: 'weighted_gap', label: 'Rupee-weighted gap (pts/yr)', align: 'right', format: pctFmt, className: gainCls },
          { key: 'list', label: 'Funds behind (gap)' },
        ]}
      />
    </Section>
  )
}

// ── Price / NAV vs your average cost ────────────────────────────────────────

export function PriceVsCostSection({ asset, owner, holdings, priceWord }) {
  const priced = useMemo(() => holdings.filter((h) => h.has_history), [holdings])
  const [chosen, setPick] = useState('')
  const [years, setYears] = useState(DEFAULT_PRICE_WINDOW)
  const [history, setHistory] = useState(null)
  const [error, setError] = useState(null)
  // Fall back to the largest holding when nothing (or a sold holding) is chosen
  const pick = priced.some((h) => h.name === chosen) ? chosen : priced[0]?.name || ''

  useEffect(() => {
    if (!pick) return undefined
    let live = true
    getPriceHistory(asset, owner, pick, years)
      .then((d) => { if (live) { setHistory(d); setError(null) } })
      .catch((e) => live && setError(e.response?.data?.detail || 'Could not load the price history.'))
    return () => { live = false }
  }, [asset, owner, pick, years])

  const fig = useMemo(() => (history ? priceVsCostFigure(history) : null), [history])
  const row = holdings.find((h) => h.name === pick)
  const vsCost = holdings.map((h) => ({ ...h, vs: h.price && h.avg_cost ? (h.price / h.avg_cost - 1) * 100 : null }))

  return (
    <Section title={`${priceWord} ${L.PRICE_VS_COST}`}>
      {!priced.length ? <p className="text-sm text-gray-500">{L.NO_HISTORY}</p> : (
        <>
          <div className="flex flex-wrap items-center gap-4 mb-2">
            <select value={pick} onChange={(e) => setPick(e.target.value)} className="border border-gray-300 rounded-lg px-3 py-2 text-sm min-w-[320px]">
              {priced.map((h) => <option key={h.name} value={h.name}>{h.name}</option>)}
            </select>
            <div className="flex gap-1">
              {PRICE_WINDOWS.map((y) => (
                <button key={y} onClick={() => setYears(y)}
                  className={`px-3 py-1.5 rounded-lg text-xs border ${years === y ? 'bg-blue-600 text-white border-blue-600' : 'border-gray-300 text-gray-600 hover:bg-gray-50'}`}>
                  {y} {y === 1 ? 'year' : 'years'}
                </button>
              ))}
            </div>
          </div>
          {error && <div className="p-3 bg-red-50 text-red-700 rounded-lg text-sm">{error}</div>}
          {fig && <PlotlyChart data={fig.data} layout={fig.layout} />}
          {row && (
            <p className="text-xs text-gray-500 mt-1">
              {pick}: {pct(row.price && row.avg_cost ? (row.price / row.avg_cost - 1) * 100 : null)} vs your average cost, position {inr(row.value)},
              price source: {row.price_source}. Average cost is FIFO on the units you still hold, adjusted for splits, bonuses and demergers.
            </p>
          )}
        </>
      )}
      <div className="mt-3">
        <Collapsible title="All holdings: % above / below your average cost">
          <DataTable
            initialSort={{ key: 'vs', dir: 'asc' }}
            rows={vsCost}
            columns={[
              { key: 'name', label: 'Name' }, { key: 'units', label: 'Units', align: 'right', format: (v) => num(v, 3) },
              { key: 'avg_cost', label: 'Avg cost', align: 'right', format: (v) => num(v, 2) },
              { key: 'price', label: priceWord, align: 'right', format: (v) => num(v, 2) },
              { key: 'vs', label: '% vs my cost', align: 'right', format: pctFmt, className: gainCls },
              { key: 'value', label: 'Value', align: 'right', format: money },
            ]}
          />
        </Collapsible>
      </div>
    </Section>
  )
}

// ── Capital gains ───────────────────────────────────────────────────────────

export function CapitalGainsSection({ data }) {
  const [tab, setTab] = useState('realized')
  const [days, setDays] = useState(LOOK_AHEAD_RANGE.default)
  const cur = data.current_fy
  const soon = useMemo(() => {
    const limit = new Date()
    limit.setDate(limit.getDate() + days)
    const m = new Map()
    data.lots_turning_long_term.filter((l) => new Date(l.long_term_from) <= limit).forEach((l) => {
      const e = m.get(l.name) || { name: l.name, units: 0, gain: 0, from: l.long_term_from }
      e.units += l.units
      e.gain += l.gain
      if (l.long_term_from < e.from) e.from = l.long_term_from
      m.set(l.name, e)
    })
    return [...m.values()].sort((a, b) => (a.from > b.from ? 1 : -1))
  }, [data.lots_turning_long_term, days])
  const totals = data.holdings.reduce((t, h) => ({ st: t.st + (h.unreal_st || 0), lt: t.lt + (h.unreal_lt || 0) }), { st: 0, lt: 0 })

  return (
    <Section title={L.GAINS} note={GAINS_NOTE}>
      <Tabs active={tab} onChange={setTab} tabs={[
        { key: 'realized', label: 'Realized by financial year' }, { key: 'unrealized', label: 'Unrealized: short vs long term' },
        { key: 'soon', label: 'Turning long-term soon' },
      ]} />
      {tab === 'realized' && (
        <div className="space-y-3">
          <div className="grid grid-cols-3 gap-3">
            <Metric label={`${cur.fy}: STCG so far`} value={inrShort(cur.stcg, true)} />
            <Metric label={`${cur.fy}: LTCG so far`} value={inrShort(cur.ltcg, true)} />
            <Metric label="Tax-free LTCG still available this FY" value={inrShort(cur.exemption_left)} />
          </div>
          {!data.gains_by_fy.length ? <p className="text-sm text-gray-500">No sales yet.</p> : (
            <DataTable rows={data.gains_by_fy} columns={[
              { key: 'fy', label: 'FY' },
              { key: 'stcg', label: 'STCG', align: 'right', format: money, className: gainCls },
              { key: 'ltcg', label: 'LTCG', align: 'right', format: money, className: gainCls },
              { key: 'non_equity', label: 'Non-equity gains', align: 'right', format: money },
              { key: 'unmatched_proceeds', label: 'Sold, cost unknown (₹ proceeds)', align: 'right', format: money },
              ...(data.gains_by_fy.some((r) => r.buyback_exempt_gain || r.buyback_dividend) ? [
                { key: 'buyback_exempt_gain', label: 'Buyback gain (exempt, to Sep 2024)', align: 'right', format: money },
                { key: 'buyback_dividend', label: 'Buyback proceeds (dividend, from Oct 2024)', align: 'right', format: money },
              ] : []),
              { key: 'exemption', label: 'LTCG exemption', align: 'right', format: money },
              { key: 'taxable_ltcg', label: 'Taxable LTCG', align: 'right', format: money },
              { key: 'est_tax', label: 'Est. tax', align: 'right', format: money },
            ]} />
          )}
          <Collapsible title={`Every sale (FIFO-matched lots, ${data.sales.length})`}>
            <DataTable rows={data.sales} columns={[
              { key: 'fy', label: 'FY' }, { key: 'name', label: 'Name' },
              { key: 'buy_date', label: 'Bought', format: fmtDate }, { key: 'sell_date', label: 'Sold', format: fmtDate },
              { key: 'qty', label: 'Units', align: 'right', format: (v) => num(v, 3) },
              { key: 'cost', label: 'Cost', align: 'right', format: money }, { key: 'proceeds', label: 'Proceeds', align: 'right', format: money },
              { key: 'gain', label: 'Gain', align: 'right', format: money, className: gainCls },
              { key: 'term', label: 'Term' }, { key: 'equity', label: 'Equity', format: (v) => (v ? 'Yes' : 'No') },
            ]} />
          </Collapsible>
        </div>
      )}
      {tab === 'unrealized' && (
        <div className="space-y-3">
          <div className="grid grid-cols-3 gap-3">
            <Metric label="Short-term gain" value={inrShort(totals.st, true)} deltaClass={gainClass(totals.st)} />
            <Metric label="Long-term gain" value={inrShort(totals.lt, true)} />
            <Metric label="Total" value={inrShort(totals.st + totals.lt, true)} />
          </div>
          <p className="text-xs text-gray-500">Gains on units you still hold, at today's price. Short term = bought within the last 12 months.</p>
          <DataTable initialSort={{ key: 'unreal_lt', dir: 'desc' }} rows={data.holdings} columns={[
            { key: 'name', label: 'Name' },
            { key: 'unreal_st', label: 'Short-term gain', align: 'right', format: money, className: gainCls },
            { key: 'unreal_lt', label: 'Long-term gain', align: 'right', format: money, className: gainCls },
          ]} />
        </div>
      )}
      {tab === 'soon' && (
        <div className="space-y-3">
          <Slider label="Look ahead (days)" min={LOOK_AHEAD_RANGE.min} max={LOOK_AHEAD_RANGE.max} value={days} onChange={setDays} />
          {!soon.length ? <p className="text-sm text-gray-500">No profitable lots turn long term in the next {days} days.</p> : (
            <>
              <p className="text-sm text-gray-700">
                <b>{inr(soon.reduce((s, r) => s + r.gain, 0))}</b> of short-term gains become long term within {days} days. Selling after the
                date shown cuts the rate from 20% to 12.5% (and may fall within the ₹1.25 L exemption).
              </p>
              <DataTable rows={soon} columns={[
                { key: 'name', label: 'Name' }, { key: 'units', label: 'Units', align: 'right', format: (v) => num(v, 3) },
                { key: 'gain', label: 'Gain', align: 'right', format: money, className: gainCls },
                { key: 'from', label: 'Long term from', format: fmtDate },
              ]} />
            </>
          )}
        </div>
      )}
    </Section>
  )
}

// ── Observations, detail, data checks ────────────────────────────────────────

export function ObservationsSection({ observations }) {
  return (
    <Section title={L.OBSERVATIONS}>
      <ul className="list-disc pl-5 space-y-1.5 text-sm text-gray-700">
        {observations.map((o) => <li key={o}>{o}</li>)}
      </ul>
    </Section>
  )
}

export function HoldingsDetail({ holdings, period, priceWord }) {
  return (
    <Collapsible title={`${L.DETAIL} (${holdings.length})`}>
      <DataTable maxHeight={600} initialSort={{ key: 'value', dir: 'desc' }}
        rows={holdings.map((h) => ({ ...h, period_pct: h.changes?.[period] ?? null }))}
        columns={[
          { key: 'name', label: 'Name' }, { key: 'category', label: 'Category' },
          { key: 'units', label: 'Units', align: 'right', format: (v) => num(v, 3) },
          { key: 'avg_cost', label: 'Avg cost', align: 'right', format: (v) => num(v, 2) },
          { key: 'price', label: priceWord, align: 'right', format: (v) => num(v, 2) },
          { key: 'price_source', label: 'Source', className: (_, r) => (r.stale ? 'text-orange-600' : 'text-gray-500') },
          { key: 'invested', label: 'Invested', align: 'right', format: money },
          { key: 'value', label: 'Value', align: 'right', format: money },
          { key: 'gain', label: 'Gain', align: 'right', format: money, className: gainCls },
          { key: 'gain_pct', label: 'Gain %', align: 'right', format: pctFmt, className: gainCls },
          { key: 'period_pct', label: period, align: 'right', format: pctFmt, className: gainCls },
          { key: 'annualized', label: 'Annualized', align: 'right', format: pctFmt, className: gainCls },
          { key: 'bench', label: 'Nifty', align: 'right', format: pctFmt },
          { key: 'years_held', label: 'Years', align: 'right', format: (v) => num(v, 1) },
          { key: 'first_buy', label: 'First buy', format: fmtDate },
        ]}
      />
    </Collapsible>
  )
}

export function DataChecks({ data }) {
  const count = data.data_checks.length
  return (
    <Collapsible title={`${L.DATA_CHECKS} (${count} note${count === 1 ? '' : 's'})`}>
      <ul className="list-disc pl-5 space-y-1 text-sm text-gray-700 mb-3">
        {count ? data.data_checks.map((c) => <li key={c}>{c}</li>) : <li>No issues found.</li>}
      </ul>
      {data.applied_actions.length > 0 && (
        <>
          <p className="text-xs font-medium text-gray-600 mb-1">Corporate actions applied</p>
          <DataTable rows={data.applied_actions} maxHeight={260} columns={[
            { key: 'date', label: 'Date', format: fmtDate }, { key: 'action', label: 'Action' }, { key: 'from', label: 'From' },
            { key: 'to', label: 'To' }, { key: 'qty_before', label: 'Shares before', align: 'right', format: (v) => num(v, 3) },
            { key: 'note', label: 'Note' },
          ]} />
        </>
      )}
      {data.fund_matches.length > 0 && (
        <div className="mt-3">
          <p className="text-xs font-medium text-gray-600 mb-1">Fund to AMFI scheme matches</p>
          <DataTable rows={data.fund_matches} maxHeight={300} columns={[
            { key: 'scheme', label: 'Scheme (Kuvera)' }, { key: 'amfi_code', label: 'AMFI code' },
            { key: 'amfi_name', label: 'AMFI name' }, { key: 'status', label: 'Status' },
          ]} />
        </div>
      )}
    </Collapsible>
  )
}
