// The stock rebalance agent's review, in the sections of the investor's brief:
// A. Summary, B. Sector dashboard, C. Stock review, D. Market trends,
// E. Recommended actions, F. Deployment plan, G. Risks, open questions and sources.
// Figures come from the tracker (added by the backend); text comes from the agent.
import { useState } from 'react'
import { fmtDate, gainClass, inr, inrShort, num, pct } from '../../utils/format'
import {
  ACTION_GROUPS, ASSESSMENT_CLASSES, SECTOR_STATUS_CLASSES, STOCK_REBALANCE_TEXT as T, STOCK_REPORT_TABS,
} from '../../constants/stockRebalance'

const card = 'bg-white rounded-xl border border-gray-200'
const th = 'text-left px-3 py-2 text-xs text-gray-600 font-medium'
const td = 'px-3 py-2 text-sm'

function Stat({ label, value, sub, tone = 'text-gray-900' }) {
  return (
    <div className={`${card} p-4`}>
      <div className="text-xs text-gray-500 mb-1">{label}</div>
      <div className={`text-lg font-bold ${tone}`}>{value}</div>
      {sub && <div className="text-xs text-gray-400 mt-1">{sub}</div>}
    </div>
  )
}

function Link({ url, children }) {
  return url
    ? <a href={url} target="_blank" rel="noreferrer" className="text-blue-600 hover:underline break-all">{children || url}</a>
    : <span>{children}</span>
}

function Summary({ r }) {
  const s = r.summary
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <Stat label="Portfolio value" value={inrShort(s.total_value)} sub={`${s.holdings} holdings, as of ${fmtDate(r.as_of)}`} />
        <Stat label="Invested" value={inrShort(s.invested)} />
        <Stat label="Unrealised gain" value={inrShort(s.unrealised_gain, true)} tone={gainClass(s.unrealised_gain)}
              sub={`${pct(s.unrealised_gain_pct)} | XIRR ${pct(s.xirr_pct)} vs Nifty 50 ${pct(s.nifty50_xirr_pct)}`} />
        <Stat label="Cash available" value={s.cash_entered ? inrShort(s.cash_entered) : T.NONE}
              sub={`Pending reinvestment ${inrShort(s.pending_reinvestment)}`} />
      </div>
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <Stat label="Growth theme exposure" value={pct(s.growth_exposure_pct, 1, false)} sub={s.growth_sectors.join(', ')} />
        <Stat label="Baseline for targets" value={r.baseline.amount ? inrShort(r.baseline.amount) : T.NOT_SET} sub={r.baseline.source} />
        <Stat label="Stale prices" value={s.stale_prices} sub={r.prices_refreshed ? T.PRICES_REFRESHED : T.PRICES_NOT_REFRESHED} />
        <Stat label="Research" value={`${r.web_searches.length} ${T.SEARCHES}`} sub={r.model} />
      </div>
      <div className={`${card} p-5`}>
        <h3 className="font-semibold text-gray-800 mb-2">Overview</h3>
        <p className="text-sm text-gray-700 leading-relaxed whitespace-pre-wrap">{s.overview}</p>
        {s.growth_exposure_note && <p className="text-sm text-gray-600 mt-3">{s.growth_exposure_note}</p>}
      </div>
      {s.major_risks.length > 0 && (
        <div className={`${card} p-5`}>
          <h3 className="font-semibold text-gray-800 mb-2">Major risks</h3>
          <ul className="list-disc pl-5 space-y-1 text-sm text-gray-700">
            {s.major_risks.map((x, i) => <li key={i}>{x}</li>)}
          </ul>
        </div>
      )}
    </div>
  )
}

function Sectors({ r }) {
  return (
    <div className={`${card} overflow-x-auto`}>
      <table className="w-full">
        <thead className="bg-gray-50 border-b border-gray-200">
          <tr>
            <th className={th}>Sector</th><th className={th}>Target %</th><th className={th}>Current %</th>
            <th className={th}>Target amount</th><th className={th}>Current amount</th><th className={th}>Gap</th>
            <th className={th}>Status</th><th className={th}>Note</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100">
          {r.sector_dashboard.map((s) => (
            <tr key={s.sector} className="align-top">
              <td className={td}>
                <div className="font-medium text-gray-900">{s.sector}{s.growth_theme && <span className="ml-1 text-xs text-purple-600">growth</span>}</div>
                <div className="text-xs text-gray-400">{s.stocks.join(', ')}</div>
              </td>
              <td className={td}>{s.target_pct == null ? T.NO_TARGET : pct(s.target_pct, 1, false)}</td>
              <td className={td}>{pct(s.current_pct, 1, false)}</td>
              <td className={td}>{inr(s.target_amount)}</td>
              <td className={td}>{inr(s.current_amount)}</td>
              <td className={`${td} ${gainClass(s.gap)}`}>{inr(s.gap, 0, true)}</td>
              <td className={td}>
                <span className={`px-2 py-0.5 rounded-full text-xs ${SECTOR_STATUS_CLASSES[s.status] || ''}`}>{s.status}</span>
              </td>
              <td className={`${td} text-xs text-gray-600 max-w-xs`}>{s.note}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-xs text-gray-500 p-3">Gap = target amount minus current market value; positive means underfunded.</p>
    </div>
  )
}

function Stocks({ r }) {
  return (
    <div className={`${card} overflow-x-auto`}>
      <table className="w-full">
        <thead className="bg-gray-50 border-b border-gray-200">
          <tr>
            <th className={th}>Stock</th><th className={th}>Current value</th><th className={th}>1Y</th>
            <th className={th}>Fundamentals</th><th className={th}>Valuation</th><th className={th}>Assessment</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100">
          {r.stock_reviews.map((s) => (
            <tr key={s.symbol} className="align-top">
              <td className={td}>
                <div className="font-medium text-gray-900">{s.symbol}</div>
                <div className="text-xs text-gray-400">{s.sector}</div>
              </td>
              <td className={td}>
                {inr(s.current_value)}
                <div className="text-xs text-gray-400">{pct(s.weight_pct, 1, false)} of portfolio</div>
              </td>
              <td className={`${td} ${gainClass(s.one_year_pct)}`}>{pct(s.one_year_pct)}</td>
              <td className={`${td} text-xs text-gray-600 max-w-xs`}>{s.fundamentals || '-'}</td>
              <td className={`${td} text-xs text-gray-600 max-w-xs`}>{s.valuation || '-'}</td>
              <td className={td}>
                {s.assessment && (
                  <span className={`px-2 py-0.5 rounded-full text-xs whitespace-nowrap ${ASSESSMENT_CLASSES[s.assessment] || ''}`}>{s.assessment}</span>
                )}
                {s.reason && <div className="text-xs text-gray-600 mt-1 max-w-xs">{s.reason}</div>}
                {!s.verified_online && s.assessment && <div className="text-xs text-gray-400 mt-1">not verified online</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Market({ r }) {
  if (!r.market_trends.length) return <div className={`${card} p-5 text-sm text-gray-500`}>{T.NO_RESEARCH}</div>
  return (
    <div className="space-y-3">
      {r.market_trends.map((m, i) => (
        <div key={i} className={`${card} p-4`}>
          <p className="text-sm text-gray-800">{m.point}</p>
          <div className="text-xs text-gray-500 mt-1">
            {m.source} {m.date && `| ${m.date}`} {m.url && <> | <Link url={m.url}>{m.url}</Link></>}
          </div>
        </div>
      ))}
    </div>
  )
}

function Actions({ r }) {
  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
      {ACTION_GROUPS.map((g) => (
        <div key={g.key} className={`rounded-xl border p-4 ${g.classes}`}>
          <h3 className="font-semibold mb-2">{g.label}</h3>
          {r.actions[g.key]?.length ? (
            <ul className="space-y-2">
              {r.actions[g.key].map((a, i) => (
                <li key={i} className="text-sm">
                  <span className="font-medium">{a.symbol}</span>
                  {a.quantity != null && (
                    <span className="font-medium"> ({a.quantity} {T.SELL_SHARES} {inr(a.est_proceeds)})</span>
                  )}
                  : {a.reason}
                </li>
              ))}
            </ul>
          ) : <div className="text-sm opacity-70">{T.NONE}</div>}
        </div>
      ))}
    </div>
  )
}

function Deployment({ r }) {
  const d = r.deployment_plan
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
        <Stat label={T.CASH_ENTERED} value={d.cash_entered ? inr(d.cash_entered) : T.NONE} />
        <Stat label={T.SALE_PROCEEDS} value={inr(d.sale_proceeds || 0)}
              sub={!r.reinvest_sales && r.sale_proceeds ? `${T.PROCEEDS_KEPT}: ${inr(r.sale_proceeds)}` : null} />
        <Stat label={T.TO_DEPLOY} value={d.cash_available ? inr(d.cash_available) : T.NONE} />
        <Stat label="Planned" value={inr(d.total)} />
        <Stat label="Remaining cash" value={d.remaining_cash == null ? '-' : inr(d.remaining_cash)} />
      </div>
      {d.lines.length > 0 && (
        <div className={`${card} overflow-x-auto`}>
          <table className="w-full">
            <thead className="bg-gray-50 border-b border-gray-200">
              <tr>
                <th className={th}>Sector</th><th className={th}>Stock</th><th className={th}>Shares</th>
                <th className={th}>Price (date)</th><th className={th}>Limit</th><th className={th}>Amount</th><th className={th}>Why</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {d.lines.map((l, i) => (
                <tr key={i} className="align-top">
                  <td className={td}>{l.sector}</td>
                  <td className={td}>{l.symbol}{l.new_stock && <span className="ml-1 text-xs text-blue-600">new</span>}</td>
                  <td className={td}>{l.quantity}</td>
                  <td className={td}>{inr(l.price, 2)}<div className="text-xs text-gray-400">{l.price_date}</div></td>
                  <td className={td}>{l.limit_price ? inr(l.limit_price, 2) : '-'}</td>
                  <td className={td}>{inr(l.amount)}</td>
                  <td className={`${td} text-xs text-gray-600 max-w-sm`}>{l.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {d.note && <div className={`${card} p-4 text-sm text-gray-700`}>{d.note}</div>}
    </div>
  )
}

function Risks({ r }) {
  return (
    <div className="space-y-4">
      <div className={`${card} p-5`}>
        <h3 className="font-semibold text-gray-800 mb-2">Risks and open questions</h3>
        <ul className="list-disc pl-5 space-y-1 text-sm text-gray-700">
          {r.risks_and_questions.map((x, i) => <li key={i}>{x}</li>)}
        </ul>
      </div>
      {r.sources.length > 0 && (
        <div className={`${card} p-5`}>
          <h3 className="font-semibold text-gray-800 mb-2">Sources cited</h3>
          <ul className="space-y-1 text-xs">
            {r.sources.map((s, i) => <li key={i}><Link url={s.url}>{s.title || s.url}</Link> {s.date && <span className="text-gray-400">({s.date})</span>}</li>)}
          </ul>
        </div>
      )}
      {r.web_searches.length > 0 && (
        <details className={`${card} p-5`}>
          <summary className="text-sm font-semibold text-gray-800 cursor-pointer">Searches run ({r.web_searches.length})</summary>
          <ul className="mt-2 text-xs text-gray-600 space-y-1">{r.web_searches.map((q, i) => <li key={i}>{q}</li>)}</ul>
        </details>
      )}
    </div>
  )
}

const SECTIONS = { summary: Summary, sectors: Sectors, stocks: Stocks, market: Market, actions: Actions, deploy: Deployment, risks: Risks }

export default function StockRebalanceReport({ report }) {
  const [tab, setTab] = useState('summary')
  const Section = SECTIONS[tab]
  return (
    <div>
      {report.warnings.length > 0 && (
        <div className="mb-4 p-3 bg-yellow-50 border border-yellow-200 text-yellow-800 rounded-lg text-xs space-y-1">
          {report.warnings.map((w, i) => <div key={i}>{w}</div>)}
        </div>
      )}
      <div className="flex flex-wrap gap-4 border-b border-gray-200 mb-4">
        {STOCK_REPORT_TABS.map((t) => (
          <button
            key={t.key}
            onClick={() => setTab(t.key)}
            className={`pb-2 text-sm font-medium border-b-2 transition-colors ${
              tab === t.key ? 'border-blue-600 text-blue-600' : 'border-transparent text-gray-500 hover:text-gray-900'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>
      <Section r={report} />
      <div className="text-xs text-gray-400 mt-4">
        Report {fmtDate(report.report_date)} | steps: {report.agent_steps.length} tool calls, {num(report.web_searches.length, 0)} web searches
        {report.usage?.requests > 0 && (
          <> | {T.USAGE}: {num(report.usage.requests, 0)} {T.REQUESTS}, {T.INPUT} {num(report.usage.input_tokens || 0, 0)},
            {' '}{T.CACHED} {num(report.usage.cache_read_input_tokens || 0, 0)}, {T.CACHE_WRITE} {num(report.usage.cache_creation_input_tokens || 0, 0)},
            {' '}{T.OUTPUT} {num(report.usage.output_tokens || 0, 0)}</>
        )}
      </div>
    </div>
  )
}
