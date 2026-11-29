import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useOwner } from '../../context/owner'
import axios from 'axios'
import { getAccounts } from '../../api/accounts'
import { useAdvisorSnapshot } from '../../hooks/useAdvisorSnapshot'
import MFInvestmentTracker from '../../components/mutualfunds/MFInvestmentTracker'
import CategoryTargetsSection from '../../components/mutualfunds/CategoryTargetsSection'
import { fmtDate } from '../../utils/mfFormat'
import {
  AllocationSection, CapitalGainsSection, TaxPositionSection,
} from '../../components/mutualfunds/MFSnapshotSections'
import {
  MF_DEFAULT_TAB, MF_SEARCH_TABS, MF_SNAPSHOT_TABS, MF_TAB_TEXT as T, MF_TABS,
} from '../../constants/mutualFunds'

const CATEGORY_COLORS = {
  'Small Cap': '#dc2626',
  'Mid Cap': '#f59e0b',
  'Large Cap': '#2563eb',
  'Flexi Cap': '#16a34a',
  'Multi Cap': '#0891b2',
  'Large & Mid Cap': '#7c3aed',
  'Sectoral / Thematic': '#db2777',
  'ELSS': '#65a30d',
  'Focused': '#0d9488',
  'Value / Contra': '#b45309',
  'International': '#0ea5e9',
  'Index': '#64748b',
  'Debt': '#a16207',
  'Gold': '#eab308',
  'Other': '#9ca3af',
}
const categoryColor = (c) => CATEGORY_COLORS[c] || CATEGORY_COLORS.Other

// Optional: merge categories into a single pie slice,
// for example { 'Multi Cap': 'Flexi Cap', 'Large Cap': 'Large / Flexi Cap' }
const PIE_GROUPS = {}

const fmtInr = (n) => `Rs.${Math.round(n).toLocaleString('en-IN')}`

function SortHeader({ label, sortKey, sort, onSort, align = 'right' }) {
  const active = sort.key === sortKey
  return (
    <th
      onClick={() => onSort(sortKey)}
      className={`px-4 py-3 font-medium cursor-pointer select-none hover:text-gray-900 ${
        align === 'left' ? 'text-left' : 'text-right'
      } ${active ? 'text-blue-600' : 'text-gray-600'}`}
    >
      {label}
      {active && <span className="ml-1 text-xs">{sort.dir === 'asc' ? '^' : 'v'}</span>}
    </th>
  )
}

function CategoryBadge({ category }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-gray-700 whitespace-nowrap">
      <span
        className="inline-block w-2 h-2 rounded-full"
        style={{ backgroundColor: categoryColor(category) }}
      />
      {category || 'Other'}
    </span>
  )
}

function AllocationPie({ slices }) {
  const total = slices.reduce((s, x) => s + x.value, 0)
  if (total <= 0) return null

  const cx = 100
  const cy = 100
  const r = 90
  const sweeps = slices.map((s) => (s.value / total) * 2 * Math.PI)
  const starts = sweeps.map((_, i) => -Math.PI / 2 + sweeps.slice(0, i).reduce((a, b) => a + b, 0))

  const shapes = slices.map((s, i) => {
    const sweep = sweeps[i]
    const start = starts[i]
    if (slices.length === 1 || sweep >= 2 * Math.PI - 1e-6) {
      return (
        <circle key={s.label} cx={cx} cy={cy} r={r} fill={s.color}>
          <title>{s.label}</title>
        </circle>
      )
    }
    const end = start + sweep
    const x1 = cx + r * Math.cos(start)
    const y1 = cy + r * Math.sin(start)
    const x2 = cx + r * Math.cos(end)
    const y2 = cy + r * Math.sin(end)
    const large = sweep > Math.PI ? 1 : 0
    const d = `M ${cx} ${cy} L ${x1} ${y1} A ${r} ${r} 0 ${large} 1 ${x2} ${y2} Z`
    return (
      <path key={s.label} d={d} fill={s.color} stroke="white" strokeWidth="1.5">
        <title>{`${s.label}: ${((s.value / total) * 100).toFixed(1)}%`}</title>
      </path>
    )
  })

  return (
    <svg viewBox="0 0 200 200" className="w-52 h-52 flex-shrink-0">
      {shapes}
    </svg>
  )
}

export default function MutualFundsPage() {
  const { owner } = useOwner()

  const [holdings, setHoldings] = useState([])
  const [holdingsReloads, setHoldingsReloads] = useState(0)
  const [holdingsLoadedKey, setHoldingsLoadedKey] = useState(null)
  const [importing, setImporting] = useState(false)
  const [summary, setSummary] = useState(null)
  const [error, setError] = useState(null)
  const [searchParams, setSearchParams] = useSearchParams()
  const [activeTab, setActiveTabState] = useState(() => {
    const t = searchParams.get('tab')
    return MF_TABS.some((x) => x.key === t) ? t : MF_DEFAULT_TAB
  })
  const setActiveTab = (tab) => {
    setActiveTabState(tab)
    setSearchParams(tab === MF_DEFAULT_TAB ? {} : { tab }, { replace: true })
  }
  const snapshot = useAdvisorSnapshot(owner, MF_SNAPSHOT_TABS.includes(activeTab))
  const [transactions, setTransactions] = useState([])
  const [txnLoading, setTxnLoading] = useState(false)
  const [search, setSearch] = useState('')
  const [refreshing, setRefreshing] = useState(false)
  const [navSummary, setNavSummary] = useState(null)
  const [accounts, setAccounts] = useState([])
  const [accountsFor, setAccountsFor] = useState(null)      // owner whose accounts are loaded
  const [selectedAccountId, setSelectedAccountId] = useState('')
  const [njImporting, setNjImporting] = useState(false)
  const [njSummary, setNjSummary] = useState(null)
  const [sort, setSort] = useState({ key: 'scheme_name', dir: 'asc' })
  const [pieBasis, setPieBasis] = useState('invested')
  const [fromDate, setFromDate] = useState('')
  const [toDate, setToDate] = useState('')

  const accountsReady = accountsFor === owner
  const holdingsKey = `${owner}:${selectedAccountId}:${holdingsReloads}`

  // How current the NAVs in the holdings table are (same NAVs as MF Analysis)
  const navStatus = useMemo(() => {
    const dated = holdings.filter((h) => h.nav_date)
    if (dated.length === 0) return null
    const amfi = dated.filter((h) => h.nav_source?.startsWith('AMFI'))
    const latest = (amfi.length ? amfi : dated).map((h) => h.nav_date).sort().at(-1)
    return { latest: fmtDate(latest), stale: dated.length - amfi.length, atCost: holdings.length - dated.length }
  }, [holdings])
  const loading = !accountsReady || holdingsLoadedKey !== holdingsKey

  useEffect(() => {
    let live = true
    getAccounts()
      .then((r) => {
        if (!live) return
        const mfAccounts = r.data.filter(
          (a) => a.account_type === 'mf_folio' && a.owner === owner
        )
        setAccounts(mfAccounts)
        const preferred = mfAccounts.find((a) => a.institution === 'Kuvera') || mfAccounts[0]
        setSelectedAccountId(preferred ? String(preferred.id) : '')
      })
      .catch(() => live && setError('Failed to load accounts'))
      .finally(() => live && setAccountsFor(owner))
    return () => { live = false }
  }, [owner])

  useEffect(() => {
    if (!accountsReady) return
    let live = true
    const params = { owner }
    if (selectedAccountId) params.account_id = selectedAccountId
    axios.get('/api/mf/holdings', { params })
      .then((res) => live && setHoldings(res.data))
      .catch(() => live && setError('Failed to load holdings'))
      .finally(() => live && setHoldingsLoadedKey(holdingsKey))
    return () => { live = false }
  }, [owner, selectedAccountId, accountsReady, holdingsKey])

  // Reload the holdings table (after an import or a NAV refresh)
  const fetchHoldings = () => setHoldingsReloads((n) => n + 1)

  async function fetchTransactions() {
    setTxnLoading(true)
    try {
      const res = await axios.get('/api/mf/transactions')
      setTransactions(res.data)
    } catch {
      setError('Failed to load transactions')
    } finally {
      setTxnLoading(false)
    }
  }

  async function handleRefreshNAV() {
    setRefreshing(true)
    setError(null)
    try {
      const res = await axios.post('/api/mf/nav/refresh')
      setNavSummary(res.data)
      fetchHoldings()
      snapshot.reload()
    } catch {
      setError('Failed to refresh NAV')
    } finally {
      setRefreshing(false)
    }
  }

  async function handleImport(e) {
    const file = e.target.files[0]
    if (!file) return
    if (!selectedAccountId) {
      setError('Please select a portfolio account first')
      e.target.value = ''
      return
    }
    setImporting(true)
    setError(null)
    setSummary(null)
    try {
      const formData = new FormData()
      formData.append('file', file)
      formData.append('account_id', selectedAccountId)
      const res = await axios.post('/api/mf/import', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      setSummary(res.data)
      fetchHoldings()
    } catch (err) {
      setError(err.response?.data?.detail || 'Import failed')
    } finally {
      setImporting(false)
      e.target.value = ''
    }
  }

  async function handleImportNJIndia(e) {
    const file = e.target.files[0]
    if (!file) return
    setNjImporting(true)
    setError(null)
    setNjSummary(null)
    try {
      const formData = new FormData()
      formData.append('file', file)
      if (selectedAccountId) formData.append('account_id', selectedAccountId)
      const res = await axios.post('/api/mf/import/nj-india', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      setNjSummary(res.data)
      fetchTransactions()
    } catch (err) {
      setError(err.response?.data?.detail || 'NJ India import failed')
    } finally {
      setNjImporting(false)
      e.target.value = ''
    }
  }

  function toggleSort(key) {
    setSort((prev) => {
      if (prev.key === key) return { key, dir: prev.dir === 'asc' ? 'desc' : 'asc' }
      const textColumn = key === 'scheme_name' || key === 'sub_category'
      return { key, dir: textColumn ? 'asc' : 'desc' }
    })
  }

  // Totals
  const totalInvested = holdings.reduce((s, h) => s + h.invested_amount, 0)
  const totalCurrent = holdings.reduce((s, h) => s + h.current_value, 0)
  const totalPnl = totalCurrent - totalInvested
  const totalPnlPct = totalInvested > 0 ? (totalPnl / totalInvested) * 100 : 0

  // Holdings: search, then sort
  const sortedHoldings = useMemo(() => {
    const q = search.toLowerCase()
    const list = holdings.filter((h) => h.scheme_name.toLowerCase().includes(q))
    const { key, dir } = sort
    list.sort((a, b) => {
      const av = a[key]
      const bv = b[key]
      if (av == null && bv == null) return 0
      if (av == null) return 1
      if (bv == null) return -1
      const cmp = typeof av === 'string' ? av.localeCompare(bv) : av - bv
      return dir === 'asc' ? cmp : -cmp
    })
    return list
  }, [holdings, search, sort])

  // Pie chart slices by category
  const pieSlices = useMemo(() => {
    const totals = {}
    holdings.forEach((h) => {
      const base = h.sub_category || 'Other'
      const label = PIE_GROUPS[base] || base
      const value = pieBasis === 'invested' ? h.invested_amount : h.current_value
      if (value > 0) totals[label] = (totals[label] || 0) + value
    })
    return Object.entries(totals)
      .map(([label, value]) => ({ label, value, color: categoryColor(label) }))
      .sort((a, b) => b.value - a.value)
  }, [holdings, pieBasis])
  const pieTotal = pieSlices.reduce((s, x) => s + x.value, 0)

  // Transactions: search and date range
  const filteredTxns = useMemo(() => {
    const q = search.toLowerCase()
    return transactions.filter((t) => {
      if (!t.scheme_name.toLowerCase().includes(q)) return false
      const d = String(t.txn_date).slice(0, 10)
      if (fromDate && d < fromDate) return false
      if (toDate && d > toDate) return false
      return true
    })
  }, [transactions, search, fromDate, toDate])

  return (
    <div>
      {/* Top bar */}
      <div className="flex items-center gap-3 mb-4">
        <select
          className="border border-gray-300 rounded-lg px-3 py-2 text-sm"
          value={selectedAccountId}
          onChange={(e) => setSelectedAccountId(e.target.value)}
        >
          <option value="">All portfolios</option>
          {accounts.map((a) => (
            <option key={a.id} value={String(a.id)}>{a.name}</option>
          ))}
        </select>

        <button
          onClick={handleRefreshNAV}
          disabled={refreshing}
          className="bg-green-600 text-white px-4 py-2 rounded-lg hover:bg-green-700 text-sm font-medium disabled:opacity-50"
        >
          {refreshing ? 'Refreshing...' : 'Refresh NAV'}
        </button>

        <label className={`cursor-pointer bg-blue-600 text-white px-4 py-2 rounded-lg hover:bg-blue-700 text-sm font-medium ${importing ? 'opacity-50' : ''}`}>
          {importing ? 'Importing...' : 'Import Kuvera CSV'}
          <input type="file" accept=".csv" onChange={handleImport} className="hidden" disabled={importing} />
        </label>

        <label className={`cursor-pointer bg-purple-600 text-white px-4 py-2 rounded-lg hover:bg-purple-700 text-sm font-medium ${njImporting ? 'opacity-50' : ''}`}>
          {njImporting ? 'Importing...' : 'Import NJ India XLS'}
          <input type="file" accept=".xls" onChange={handleImportNJIndia} className="hidden" disabled={njImporting} />
        </label>
      </div>

      {error && (
        <div className="mb-4 p-3 bg-red-50 text-red-700 rounded-lg text-sm">{error}</div>
      )}

      {/* Kuvera import summary */}
      {summary && (
        <div className={`mb-6 bg-white rounded-xl border p-4 ${summary.success ? 'border-green-200' : 'border-red-200'}`}>
          <h3 className="font-medium mb-3">{summary.success ? 'Import Complete' : 'Import Failed'}</h3>
          <div className="grid grid-cols-4 gap-4 text-sm">
            <div><div className="text-gray-500">Imported</div><div className="font-bold">{summary.transactions_inserted}</div></div>
            <div><div className="text-gray-500">Skipped</div><div className="font-bold">{summary.transactions_skipped}</div></div>
            <div><div className="text-gray-500">Funds</div><div className="font-bold">{summary.funds_count}</div></div>
            <div><div className="text-gray-500">Period</div><div className="font-bold text-xs">{summary.period_start} - {summary.period_end}</div></div>
          </div>
          {summary.errors && summary.errors.length > 0 && (
            <div className="mt-2 text-xs text-red-500">{summary.errors.join(', ')}</div>
          )}
        </div>
      )}

      {/* NJ India import summary */}
      {njSummary && (
        <div className={`mb-6 bg-white rounded-xl border p-4 ${njSummary.success ? 'border-green-200' : 'border-red-200'}`}>
          <h3 className="font-medium mb-3">{njSummary.success ? 'NJ India Import Complete' : 'NJ India Import Failed'}</h3>
          <div className="grid grid-cols-3 gap-4 text-sm">
            <div><div className="text-gray-500">Imported</div><div className="font-bold">{njSummary.transactions_inserted}</div></div>
            <div><div className="text-gray-500">Skipped</div><div className="font-bold">{njSummary.transactions_skipped}</div></div>
            <div><div className="text-gray-500">Period</div><div className="font-bold text-xs">{njSummary.statement_period}</div></div>
          </div>
          {njSummary.errors && njSummary.errors.length > 0 && (
            <div className="mt-2 text-xs text-red-500">{njSummary.errors.join(', ')}</div>
          )}
        </div>
      )}

      {/* NAV refresh summary */}
      {navSummary && (
        <div className="mb-6 bg-white rounded-xl border border-green-200 p-4">
          <h3 className="font-medium mb-3">{T.NAV_REFRESHED}</h3>
          <div className="grid grid-cols-3 gap-4 text-sm">
            <div><div className="text-gray-500">{T.NAV_FUNDS}</div><div className="font-bold">{navSummary.funds_refreshed}</div></div>
            <div><div className="text-gray-500">{T.NAV_NOT_MATCHED}</div><div className="font-bold text-red-500">{navSummary.funds_not_matched.length}</div></div>
            <div><div className="text-gray-500">{T.NAV_SECONDS}</div><div className="font-bold">{navSummary.seconds}</div></div>
          </div>
          {navSummary.funds_not_matched.length > 0 && (
            <details className="mt-3">
              <summary className="text-xs text-gray-500 cursor-pointer">{T.NAV_SHOW_UNMATCHED}</summary>
              <div className="mt-2 space-y-1">
                {navSummary.funds_not_matched.map((e, i) => <div key={i} className="text-xs text-red-500">{e}</div>)}
              </div>
            </details>
          )}
        </div>
      )}

      {/* Portfolio summary cards */}
      {holdings.length > 0 && (
        <div className="grid grid-cols-4 gap-4 mb-6">
          <div className="bg-white rounded-xl border border-gray-200 p-4">
            <div className="text-xs text-gray-500 mb-1">Total Invested</div>
            <div className="text-xl font-bold text-gray-900">{fmtInr(totalInvested)}</div>
          </div>
          <div className="bg-white rounded-xl border border-gray-200 p-4">
            <div className="text-xs text-gray-500 mb-1">Current Value</div>
            <div className="text-xl font-bold text-gray-900">{fmtInr(totalCurrent)}</div>
          </div>
          <div className="bg-white rounded-xl border border-gray-200 p-4">
            <div className="text-xs text-gray-500 mb-1">Total P&L</div>
            <div className={`text-xl font-bold ${totalPnl >= 0 ? 'text-green-600' : 'text-red-600'}`}>
              {totalPnl >= 0 ? '+' : '-'}{fmtInr(Math.abs(totalPnl))}
            </div>
          </div>
          <div className="bg-white rounded-xl border border-gray-200 p-4">
            <div className="text-xs text-gray-500 mb-1">Return</div>
            <div className={`text-xl font-bold ${totalPnlPct >= 0 ? 'text-green-600' : 'text-red-600'}`}>
              {totalPnlPct >= 0 ? '+' : ''}{totalPnlPct.toFixed(2)}%
            </div>
          </div>
        </div>
      )}

      {/* Tabs */}
      <div className="flex gap-4 border-b border-gray-200 mb-4">
        {MF_TABS.map(({ key: tab, label }) => (
          <button
            key={tab}
            onClick={() => {
              setActiveTab(tab)
              if (tab === 'transactions' && transactions.length === 0) fetchTransactions()
            }}
            className={`pb-2 text-sm font-medium border-b-2 transition-colors ${
              activeTab === tab
                ? 'border-blue-600 text-blue-600'
                : 'border-transparent text-gray-500 hover:text-gray-900'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {/* Investment Tracker tab */}
      {activeTab === 'investment' && <MFInvestmentTracker />}

      {/* Tax and Target tabs: the same snapshot as the MF Analysis page */}
      {MF_SNAPSHOT_TABS.includes(activeTab) && (
        <div className="space-y-6">
          {snapshot.error && <div className="p-3 bg-red-50 text-red-700 rounded-lg text-sm">{snapshot.error}</div>}
          {snapshot.loading && !snapshot.snap && <div className="text-gray-500">{T.SNAPSHOT_LOADING}</div>}
          {snapshot.snap && activeTab === 'tax' && (
            <>
              <p className="text-xs text-gray-500">{T.TAX_NOTE}</p>
              <CapitalGainsSection snap={snapshot.snap} />
              <TaxPositionSection snap={snapshot.snap} />
            </>
          )}
          {activeTab === 'target' && (
            <>
              <p className="text-xs text-gray-500">{T.TARGET_NOTE}</p>
              {snapshot.snap && <AllocationSection snap={snapshot.snap} />}
              <CategoryTargetsSection key={owner} owner={owner} />
            </>
          )}
        </div>
      )}

      {/* Search */}
      {MF_SEARCH_TABS.includes(activeTab) && (
      <div className="mb-4">
        <input
          type="text"
          placeholder="Search funds..."
          className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>
      )}

      {/* Holdings tab */}
      {activeTab === 'holdings' && (
        loading ? (
          <div className="text-gray-500">Loading...</div>
        ) : holdings.length === 0 ? (
          <div className="text-gray-500">No holdings for this selection. Import a Kuvera CSV to get started.</div>
        ) : (
          <div className="space-y-4">
            {navStatus && (
              <div className="text-xs text-gray-500">
                {T.NAV_AS_OF} {navStatus.latest}
                {navStatus.stale > 0 && <span>. {navStatus.stale} funds {T.NAV_STALE}</span>}
                {navStatus.atCost > 0 && <span>. {navStatus.atCost} funds {T.NAV_AT_COST}</span>}
              </div>
            )}
            {/* Allocation pie */}
            <div className="bg-white rounded-xl border border-gray-200 p-5">
              <div className="flex items-center justify-between mb-4">
                <h2 className="font-semibold text-gray-800">Allocation by Category</h2>
                <div className="flex gap-2">
                  {[
                    { key: 'invested', label: 'Invested' },
                    { key: 'current', label: 'Current Value' },
                  ].map((opt) => (
                    <button
                      key={opt.key}
                      onClick={() => setPieBasis(opt.key)}
                      className={`px-3 py-1.5 rounded-lg text-xs font-medium ${
                        pieBasis === opt.key
                          ? 'bg-blue-600 text-white'
                          : 'bg-white border border-gray-200 text-gray-600 hover:bg-gray-50'
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>
              <div className="flex items-center gap-10">
                <AllocationPie slices={pieSlices} />
                <table className="text-sm">
                  <tbody>
                    {pieSlices.map((s) => (
                      <tr key={s.label}>
                        <td className="py-1 pr-6">
                          <CategoryBadge category={s.label} />
                        </td>
                        <td className="py-1 pr-6 text-right font-medium text-gray-800">
                          {((s.value / pieTotal) * 100).toFixed(1)}%
                        </td>
                        <td className="py-1 text-right text-gray-500">{fmtInr(s.value)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Holdings table */}
            {sortedHoldings.length === 0 ? (
              <div className="text-gray-500">No funds match your search.</div>
            ) : (
              <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
                <table className="w-full text-sm">
                  <thead className="bg-gray-50 border-b border-gray-200">
                    <tr>
                      <SortHeader label="Fund" sortKey="scheme_name" sort={sort} onSort={toggleSort} align="left" />
                      <SortHeader label="Category" sortKey="sub_category" sort={sort} onSort={toggleSort} align="left" />
                      <th className="text-left px-4 py-3 text-gray-600 font-medium">Folio</th>
                      <th className="text-right px-4 py-3 text-gray-600 font-medium">Units</th>
                      <th className="text-right px-4 py-3 text-gray-600 font-medium">Avg NAV</th>
                      <SortHeader label="Invested" sortKey="invested_amount" sort={sort} onSort={toggleSort} />
                      <SortHeader label="Current Value" sortKey="current_value" sort={sort} onSort={toggleSort} />
                      <SortHeader label="P&L" sortKey="pnl" sort={sort} onSort={toggleSort} />
                      <SortHeader label="XIRR" sortKey="xirr" sort={sort} onSort={toggleSort} />
                      <SortHeader label="Return" sortKey="pnl_pct" sort={sort} onSort={toggleSort} />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100">
                    {sortedHoldings.map((h) => (
                      <tr key={h.id} className="hover:bg-gray-50">
                        <td className="px-4 py-3 text-gray-900 max-w-xs">
                          <div className="font-medium text-sm">{h.scheme_name}</div>
                        </td>
                        <td className="px-4 py-3">
                          <CategoryBadge category={h.sub_category} />
                        </td>
                        <td className="px-4 py-3 text-gray-500 text-xs">{h.folio_number}</td>
                        <td className="px-4 py-3 text-right text-gray-700">{h.units.toFixed(3)}</td>
                        <td className="px-4 py-3 text-right text-gray-700">Rs.{h.avg_nav.toFixed(4)}</td>
                        <td className="px-4 py-3 text-right text-gray-700">{fmtInr(h.invested_amount)}</td>
                        <td className="px-4 py-3 text-right text-gray-700">{fmtInr(h.current_value)}</td>
                        <td className={`px-4 py-3 text-right font-medium ${h.pnl >= 0 ? 'text-green-600' : 'text-red-600'}`}>
                          {h.pnl >= 0 ? '+' : '-'}{fmtInr(Math.abs(h.pnl))}
                        </td>
                        <td className={`px-4 py-3 text-right font-medium ${(h.xirr || 0) >= 0 ? 'text-green-600' : 'text-red-600'}`}>
                          {h.xirr != null ? `${h.xirr >= 0 ? '+' : ''}${h.xirr.toFixed(2)}%` : '-'}
                        </td>
                        <td className={`px-4 py-3 text-right font-medium ${h.pnl_pct >= 0 ? 'text-green-600' : 'text-red-600'}`}>
                          {h.pnl_pct >= 0 ? '+' : ''}{h.pnl_pct.toFixed(2)}%
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )
      )}

      {/* Transactions tab */}
      {activeTab === 'transactions' && (
        <div>
          <div className="flex flex-wrap items-end gap-3 mb-4">
            <div>
              <label className="block text-xs text-gray-500 mb-1">From date</label>
              <input
                type="date"
                value={fromDate}
                max={toDate || undefined}
                onChange={(e) => setFromDate(e.target.value)}
                className="border border-gray-300 rounded-lg px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs text-gray-500 mb-1">To date</label>
              <input
                type="date"
                value={toDate}
                min={fromDate || undefined}
                onChange={(e) => setToDate(e.target.value)}
                className="border border-gray-300 rounded-lg px-3 py-2 text-sm"
              />
            </div>
            {(fromDate || toDate) && (
              <button
                onClick={() => { setFromDate(''); setToDate('') }}
                className="px-3 py-2 text-sm text-gray-600 border border-gray-200 rounded-lg hover:bg-gray-50"
              >
                Clear dates
              </button>
            )}
            <div className="ml-auto text-xs text-gray-500">
              Showing {filteredTxns.length} of {transactions.length} transactions
            </div>
          </div>

          {txnLoading ? (
            <div className="text-gray-500">Loading...</div>
          ) : filteredTxns.length === 0 ? (
            <div className="text-gray-500">No transactions found.</div>
          ) : (
            <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
              <table className="w-full text-sm">
                <thead className="bg-gray-50 border-b border-gray-200">
                  <tr>
                    <th className="text-left px-4 py-3 text-gray-600 font-medium">Date</th>
                    <th className="text-left px-4 py-3 text-gray-600 font-medium">Fund</th>
                    <th className="text-left px-4 py-3 text-gray-600 font-medium">Type</th>
                    <th className="text-right px-4 py-3 text-gray-600 font-medium">Units</th>
                    <th className="text-right px-4 py-3 text-gray-600 font-medium">NAV</th>
                    <th className="text-right px-4 py-3 text-gray-600 font-medium">Amount</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {filteredTxns.map((t) => {
                    const typeLabel = t.order_type
                      ? t.order_type.toUpperCase()
                      : t.txn_type || (t.direction ? t.direction.toUpperCase() : 'UNKNOWN')
                    const isBuy = t.order_type === 'buy' || t.direction === 'inflow'
                    const navDisplay = t.nav != null ? `Rs.${t.nav.toFixed(4)}` : '-'
                    return (
                      <tr key={t.id} className="hover:bg-gray-50">
                        <td className="px-4 py-3 text-gray-500 whitespace-nowrap">
                          {new Date(t.txn_date).toLocaleDateString('en-GB').replace(/\//g, '-')}
                        </td>
                        <td className="px-4 py-3 text-gray-900 max-w-xs">
                          <div className="text-sm">{t.scheme_name}</div>
                          <div className="text-xs text-gray-400">{t.folio_number}</div>
                        </td>
                        <td className="px-4 py-3">
                          <span className={`px-2 py-1 rounded-full text-xs font-medium ${
                            isBuy ? 'bg-green-100 text-green-700' : 'bg-red-100 text-red-700'
                          }`}>
                            {typeLabel}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right text-gray-700">{t.units.toFixed(3)}</td>
                        <td className="px-4 py-3 text-right text-gray-700">{navDisplay}</td>
                        <td className="px-4 py-3 text-right font-medium text-gray-900">
                          {fmtInr(t.amount)}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  )
}