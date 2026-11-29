// Mutual fund snapshot sections (allocation vs target, capital gains tax, tax
// position by fund), shared by the MF Analysis page and the Mutual Funds page
// Tax and Target tabs. `snap` is the /api/mf/advisor/snapshot response.
import { fmt, fmtDate, gainColor } from '../../utils/mfFormat'

export function StatCard({ label, value, sub, tone }) {
  return (
    <div className="bg-white rounded-xl border border-gray-200 p-4">
      <div className="text-xs text-gray-500 mb-1">{label}</div>
      <div className={`text-lg font-bold ${tone || 'text-gray-900'}`}>{value}</div>
      {sub && <div className="text-xs text-gray-400 mt-1">{sub}</div>}
    </div>
  )
}

export function Section({ title, children, right }) {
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

export function AllocationSection({ snap }) {
  return (
    <Section title="Asset allocation vs target">
      <AllocationTable rows={snap.allocation} />
    </Section>
  )
}

export function CapitalGainsSection({ snap }) {
  return (
    <Section title={`Capital gains tax, ${snap.financial_year}`}>
      <TaxSummary snap={snap} />
      <p className="text-xs text-gray-400 mt-3">
        FIFO lots, before cess and surcharge. Slab-rate gains assume 30%.
      </p>
    </Section>
  )
}

export function TaxPositionSection({ snap }) {
  return (
    <Section title="Tax position by fund">
      <PositionsTable positions={snap.positions} />
    </Section>
  )
}
