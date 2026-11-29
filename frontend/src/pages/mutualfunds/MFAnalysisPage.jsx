import { useOwner } from '../../context/owner'
import { cancelAdvisorChat, sendAdvisorChat } from '../../api/advisor'
import { useAdvisorSnapshot } from '../../hooks/useAdvisorSnapshot'
import {
  CapitalGainsSection, StatCard, TaxPositionSection,
} from '../../components/mutualfunds/MFSnapshotSections'
import { fmt, gainColor } from '../../utils/mfFormat'
import { ADVISOR_LABELS as L } from '../../constants/advisor'
import AdvisorChatPanel from '../../components/advisor/AdvisorChatPanel'

export default function MFAnalysisPage() {
  const { owner } = useOwner()
  const { snap, error, loading, reload: load } = useAdvisorSnapshot(owner)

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

              <CapitalGainsSection snap={snap} />
              <TaxPositionSection snap={snap} />
            </>
          )}
        </div>

        <div className="xl:col-span-2">
          <AdvisorChatPanel
            key={owner}
            owner={owner}
            onSend={(o, messages, opts) => sendAdvisorChat(o, messages, undefined, opts)}
            onCancel={cancelAdvisorChat}
          />
        </div>
      </div>
    </div>
  )
}
