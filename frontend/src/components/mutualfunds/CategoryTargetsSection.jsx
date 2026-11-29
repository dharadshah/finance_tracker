// Target tab: targets per bucket inside Indian equity (Small, Mid, Large Cap,
// Flexi/ELSS/Focused, Sectoral) against the current share, with editable targets.
import { useEffect, useState } from 'react'
import { getCategoryTargets, saveCategoryTargets } from '../../api/profile'
import { CATEGORY_TARGET_TEXT as T, CATEGORY_TARGET_TOLERANCE } from '../../constants/mutualFunds'
import { fmt } from '../../utils/mfFormat'
import { Section } from './MFSnapshotSections'

const gapClass = (g) => (g > 0 ? 'text-orange-600' : g < 0 ? 'text-blue-600' : 'text-gray-500')

export default function CategoryTargetsSection({ owner }) {
  const [data, setData]           = useState(null)
  const [edits, setEdits]         = useState({})      // bucket -> typed value, only changed ones
  const [error, setError]         = useState(null)
  const [notice, setNotice]       = useState(null)
  const [saving, setSaving]       = useState(false)

  useEffect(() => {
    let live = true
    getCategoryTargets(owner)
      .then((d) => { if (live) { setData(d); setEdits({}); setError(null) } })
      .catch((e) => live && setError(e.response?.status === 404 || !e.response?.data?.detail
        ? T.LOAD_FAILED : e.response.data.detail))
    return () => { live = false }
  }, [owner])

  if (error && !data) {
    return (
      <Section title={T.TITLE}>
        <div className="p-3 bg-red-50 text-red-700 rounded-lg text-sm">{error}</div>
      </Section>
    )
  }
  if (!data) return <Section title={T.TITLE}><div className="text-sm text-gray-500">{T.LOADING}</div></Section>

  const valueOf = (b) => (b.bucket in edits ? edits[b.bucket] : (b.target_pct ?? ''))
  const total = data.buckets.reduce((s, b) => s + (Number(valueOf(b)) || 0), 0)
  const addsUp = Math.abs(total - 100) <= CATEGORY_TARGET_TOLERANCE

  async function save() {
    setSaving(true)
    setError(null)
    setNotice(null)
    try {
      const targets = Object.fromEntries(data.buckets.map((b) => [b.bucket, Number(valueOf(b)) || 0]))
      setData(await saveCategoryTargets(owner, targets))
      setEdits({})
      setNotice(T.SAVED)
    } catch (e) {
      setError(e.response?.data?.detail || T.SAVE_FAILED)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Section title={T.TITLE}>
      <p className="text-xs text-gray-500 mb-3">
        {T.EQUITY_VALUE} {fmt(data.indian_equity_value)} ({data.indian_equity_pct_of_portfolio.toFixed(1)}% {T.OF_PORTFOLIO}). {data.explanation}
      </p>
      {!data.targets_set && <p className="text-xs text-orange-600 mb-3">{T.NONE_SET}</p>}
      <table className="w-full text-sm">
        <thead>
          <tr className="text-xs text-gray-500 border-b border-gray-100">
            <th className="text-left py-2 font-medium">{T.BUCKET}</th>
            <th className="text-right py-2 font-medium">{T.TARGET}</th>
            <th className="text-right py-2 font-medium">{T.CURRENT}</th>
            <th className="text-right py-2 font-medium">{T.GAP}</th>
            <th className="text-right py-2 font-medium">{T.GAP_VALUE}</th>
          </tr>
        </thead>
        <tbody>
          {data.buckets.map((b) => (
            <tr key={b.bucket} className="border-b border-gray-50 align-top">
              <td className="py-2 text-gray-800">
                <div>{b.bucket}</div>
                <div className="text-xs text-gray-400">{b.funds.length} funds</div>
              </td>
              <td className="py-2 text-right">
                <input
                  type="number" min="0" max="100" step="0.5"
                  value={valueOf(b)}
                  onChange={(e) => setEdits((x) => ({ ...x, [b.bucket]: e.target.value }))}
                  className="w-20 text-right border border-gray-300 rounded px-2 py-1 text-sm"
                />
                <span className="text-gray-400 ml-1">%</span>
              </td>
              <td className="py-2 text-right">{b.current_pct.toFixed(1)}%</td>
              <td className={`py-2 text-right font-medium ${gapClass(b.gap_pct)}`}>
                {b.gap_pct == null ? '-' : `${b.gap_pct > 0 ? '+' : ''}${b.gap_pct.toFixed(1)}%`}
              </td>
              <td className="py-2 text-right text-gray-600">{b.gap_value == null ? '-' : fmt(b.gap_value)}</td>
            </tr>
          ))}
          <tr>
            <td className="py-2 text-gray-500 text-xs">{T.TOTAL}</td>
            <td className={`py-2 text-right text-xs ${addsUp ? 'text-gray-500' : 'text-red-600'}`}>{total.toFixed(1)}%</td>
            <td colSpan={3} />
          </tr>
        </tbody>
      </table>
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
    </Section>
  )
}
