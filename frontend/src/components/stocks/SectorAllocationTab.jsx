// Stocks page, Sector Allocation tab: planned allocation per sector (on the invested
// amount) against the current one, editable targets, and the sector of each stock.
import { useEffect, useState } from 'react'
import { getSectorAllocation, saveSectorTargets, setStockSector } from '../../api/stockSectors'
import { SECTOR_TARGET_TOLERANCE, SECTOR_TEXT as T } from '../../constants/stocks'
import { fmt } from '../../utils/mfFormat'

const gapClass = (g) => (g > 0 ? 'text-orange-600' : g < 0 ? 'text-blue-600' : 'text-gray-500')
const pct = (v) => (v == null ? '-' : `${v.toFixed(1)}%`)
const signed = (v) => (v == null ? '-' : `${v > 0 ? '+' : ''}${v.toFixed(1)}%`)

export default function SectorAllocationTab({ owner }) {
  const [data, setData]     = useState(null)
  const [edits, setEdits]   = useState({})        // sector -> typed target, only changed ones
  const [error, setError]   = useState(null)
  const [notice, setNotice] = useState(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    let live = true
    getSectorAllocation(owner)
      .then((d) => { if (live) { setData(d); setEdits({}); setError(null) } })
      .catch((e) => live && setError(e.response?.status === 404 || !e.response?.data?.detail
        ? T.LOAD_FAILED : e.response.data.detail))
    return () => { live = false }
  }, [owner])

  if (error && !data) return <div className="p-3 bg-red-50 text-red-700 rounded-lg text-sm">{error}</div>
  if (!data) return <div className="text-gray-500 text-sm">{T.LOADING}</div>

  const planned = data.sectors.filter((s) => s.target_pct != null || data.sector_options.includes(s.sector))
  const valueOf = (s) => (s.sector in edits ? edits[s.sector] : (s.target_pct ?? ''))
  const total = planned.reduce((sum, s) => sum + (Number(valueOf(s)) || 0), 0)
  const addsUp = Math.abs(total - 100) <= SECTOR_TARGET_TOLERANCE

  async function save() {
    setSaving(true)
    setError(null)
    setNotice(null)
    try {
      const targets = Object.fromEntries(planned.map((s) => [s.sector, Number(valueOf(s)) || 0]))
      setData(await saveSectorTargets(owner, targets))
      setEdits({})
      setNotice(T.SAVED)
    } catch (e) {
      setError(e.response?.data?.detail || T.SAVE_FAILED)
    } finally {
      setSaving(false)
    }
  }

  async function move(symbol, sector) {
    setError(null)
    setNotice(null)
    try {
      setData(await setStockSector(owner, symbol, sector || null))
      setNotice(T.MOVED)
    } catch (e) {
      setError(e.response?.data?.detail || T.SAVE_FAILED)
    }
  }

  return (
    <div className="space-y-6">
      <div className="bg-white rounded-xl border border-gray-200 p-5">
        <div className="flex items-center justify-between mb-1">
          <h2 className="text-sm font-semibold text-gray-900">{T.TITLE}</h2>
          <div className="text-xs text-gray-500">
            {T.INVESTED} {fmt(data.total_invested)} | {T.CURRENT} {fmt(data.total_current_value)}
          </div>
        </div>
        <p className="text-xs text-gray-500 mb-3">{T.BASIS}</p>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-xs text-gray-500 border-b border-gray-100">
                <th className="text-left py-2 font-medium">{T.SECTOR}</th>
                <th className="text-right py-2 font-medium">{T.TARGET}</th>
                <th className="text-right py-2 font-medium">{T.INVESTED}</th>
                <th className="text-right py-2 font-medium">{T.INVESTED_PCT}</th>
                <th className="text-right py-2 font-medium">{T.GAP}</th>
                <th className="text-right py-2 font-medium">{T.GAP_VALUE}</th>
                <th className="text-right py-2 font-medium">{T.CURRENT}</th>
                <th className="text-right py-2 font-medium">{T.CURRENT_PCT}</th>
                <th className="text-right py-2 font-medium">{T.STOCKS}</th>
              </tr>
            </thead>
            <tbody>
              {data.sectors.map((s) => {
                const editable = data.sector_options.includes(s.sector)
                return (
                  <tr key={s.sector} className="border-b border-gray-50">
                    <td className="py-2 text-gray-800">{s.sector}</td>
                    <td className="py-2 text-right">
                      {editable ? (
                        <>
                          <input
                            type="number" min="0" max="100" step="0.5"
                            value={valueOf(s)}
                            onChange={(e) => setEdits((x) => ({ ...x, [s.sector]: e.target.value }))}
                            className="w-16 text-right border border-gray-300 rounded px-2 py-1 text-sm"
                          />
                          <span className="text-gray-400 ml-1">%</span>
                        </>
                      ) : <span className="text-xs text-gray-400">{T.NO_TARGET}</span>}
                    </td>
                    <td className="py-2 text-right">{fmt(s.invested)}</td>
                    <td className="py-2 text-right">{pct(s.invested_pct)}</td>
                    <td className={`py-2 text-right font-medium ${gapClass(s.gap_pct)}`}>{signed(s.gap_pct)}</td>
                    <td className="py-2 text-right text-gray-600">{s.gap_value == null ? '-' : fmt(s.gap_value)}</td>
                    <td className="py-2 text-right">{fmt(s.current_value)}</td>
                    <td className="py-2 text-right text-gray-600">{pct(s.current_pct)}</td>
                    <td className="py-2 text-right text-gray-500">{s.stocks}</td>
                  </tr>
                )
              })}
              <tr>
                <td className="py-2 text-xs text-gray-500">{T.TOTAL}</td>
                <td className={`py-2 text-right text-xs ${addsUp ? 'text-gray-500' : 'text-red-600'}`}>{total.toFixed(1)}%</td>
                <td className="py-2 text-right text-xs text-gray-500">{fmt(data.total_invested)}</td>
                <td colSpan={3} />
                <td className="py-2 text-right text-xs text-gray-500">{fmt(data.total_current_value)}</td>
                <td colSpan={2} />
              </tr>
            </tbody>
          </table>
        </div>
        <div className="flex items-center justify-end gap-3 mt-3">
          {!addsUp && <span className="text-xs text-red-600">{T.MUST_ADD_UP}</span>}
          {error && <span className="text-xs text-red-600">{error}</span>}
          {notice && <span className="text-xs text-green-600">{notice}</span>}
          <button
            onClick={save}
            disabled={saving || !addsUp}
            className="bg-blue-600 text-white px-4 py-2 rounded-lg hover:bg-blue-700 text-sm font-medium disabled:opacity-50"
          >
            {saving ? T.SAVING : T.SAVE}
          </button>
        </div>
      </div>

      <div className="bg-white rounded-xl border border-gray-200 p-5">
        <h2 className="text-sm font-semibold text-gray-900 mb-1">{T.STOCKS_TITLE}</h2>
        <p className="text-xs text-gray-500 mb-3">{T.STOCKS_NOTE}</p>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-xs text-gray-500 border-b border-gray-100">
                <th className="text-left py-2 font-medium">{T.SYMBOL}</th>
                <th className="text-left py-2 font-medium">{T.SECTOR}</th>
                <th className="text-left py-2 font-medium">{T.SOURCE}</th>
                <th className="text-right py-2 font-medium">{T.INVESTED}</th>
                <th className="text-right py-2 font-medium">{T.CURRENT}</th>
              </tr>
            </thead>
            <tbody>
              {data.stocks.map((s) => (
                <tr key={s.symbol} className="border-b border-gray-50">
                  <td className="py-1.5 font-medium text-gray-800">{s.symbol}</td>
                  <td className="py-1.5">
                    <select
                      value={data.sector_options.includes(s.sector) ? s.sector : ''}
                      onChange={(e) => move(s.symbol, e.target.value)}
                      className="text-sm border border-gray-300 rounded px-2 py-1"
                    >
                      <option value="">{T.UNASSIGNED}</option>
                      {data.sector_options.map((o) => <option key={o} value={o}>{o}</option>)}
                    </select>
                  </td>
                  <td className="py-1.5 text-xs text-gray-500">{s.sector_source}</td>
                  <td className="py-1.5 text-right">{fmt(s.invested)}</td>
                  <td className="py-1.5 text-right text-gray-600">{fmt(s.current_value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
