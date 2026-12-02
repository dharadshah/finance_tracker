// Live progress of a rebalance agent (MF or stocks): the planned steps with their
// status and what each found, Claude's summarized thinking, and the report as it is
// written. The steps come from progress.plan (see utils/agentProgress.js).
// text: labels; defaults to the MF page's REBALANCE_TEXT.
import { useEffect, useRef } from 'react'
import { ADVISOR_TOOL_LABELS } from '../../constants/advisor'
import {
  REBALANCE_TEXT, STEP_STATUS, STEP_STATUS_CLASSES, STEP_STATUS_LABELS,
} from '../../constants/mutualFunds'

function StepRow({ step, state }) {
  return (
    <li className="flex items-start gap-3 py-2 border-b border-gray-50 last:border-0">
      <span className={`text-xs px-2 py-0.5 rounded-full whitespace-nowrap w-24 text-center ${STEP_STATUS_CLASSES[state.status]}`}>
        {STEP_STATUS_LABELS[state.status]}
      </span>
      <div className="min-w-0">
        <div className={`text-sm ${state.status === STEP_STATUS.RUNNING ? 'text-blue-700 font-medium' : 'text-gray-800'}`}>
          {step.label}
        </div>
        {state.notes.map((n, i) => <div key={i} className="text-xs text-gray-500 break-words">{n}</div>)}
      </div>
    </li>
  )
}

export default function AgentProgress({ progress, running, elapsed, title, text: T = REBALANCE_TEXT }) {
  const thinkingRef = useRef(null)

  useEffect(() => {
    if (running && thinkingRef.current) thinkingRef.current.scrollTop = thinkingRef.current.scrollHeight
  }, [progress.thinking, running])

  return (
    <div className="bg-white rounded-xl border border-gray-200 p-5 mb-6">
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-sm font-semibold text-gray-900">{title}</h2>
        <div className="text-xs text-gray-500">
          {T.ELAPSED} {elapsed}
          {progress.round > 0 && <span> | {T.ROUND} {progress.round}</span>}
        </div>
      </div>

      <ul>
        {progress.plan.steps.map((s) => <StepRow key={s.key} step={s} state={progress.steps[s.key]} />)}
      </ul>

      {progress.reportChars > 0 && progress.steps.report.status === STEP_STATUS.RUNNING && (
        <div className="text-xs text-gray-500 mt-2">{T.WRITING}: {progress.reportChars.toLocaleString('en-IN')} {T.CHARS}</div>
      )}

      {progress.other.length > 0 && (
        <div className="mt-3 text-xs text-gray-500">
          {T.OTHER_LOOKUPS}:{' '}
          {progress.other.map((o) => `${ADVISOR_TOOL_LABELS[o.tool] || o.tool}${o.summary ? ` (${o.summary})` : ''}`).join('; ')}
        </div>
      )}

      <details className="mt-4" open={running}>
        <summary className="text-xs font-medium text-gray-600 cursor-pointer">{T.THINKING_TITLE}</summary>
        <div
          ref={thinkingRef}
          className="mt-2 max-h-56 overflow-y-auto whitespace-pre-wrap text-xs text-gray-600 bg-gray-50 border border-gray-100 rounded-lg p-3 leading-relaxed"
        >
          {progress.thinking || T.THINKING_NONE}
        </div>
      </details>
    </div>
  )
}
