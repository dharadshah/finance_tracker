// Turns an agent's progress events into step statuses for the page.
// Pure functions: applyAgentEvent(progress, event) returns a new progress object.
// The plan (steps, optional steps, when the report starts) is kept in the progress
// object, so one reducer serves the MF and stock rebalance agents.
import { AGENT_EVENT, REBALANCE_PLAN, STEP_STATUS, THINKING_MAX_CHARS } from '../constants/mutualFunds'

const REPORT_STEP = 'report'

export function initialProgress(plan = REBALANCE_PLAN) {
  return {
    plan,
    steps: Object.fromEntries(plan.steps.map((s) => [s.key, { status: STEP_STATUS.WAITING, notes: [] }])),
    running: {},          // tool -> calls in flight
    other: [],            // lookups outside the plan: { tool, summary, ok }
    thinking: '',
    reportChars: 0,
    round: 0,
  }
}

const stepOf = (plan, tool) => plan.steps.find((s) => s.tools.includes(tool))

function setStep(steps, key, patch) {
  return { ...steps, [key]: { ...steps[key], ...patch } }
}

// An optional step still waiting when a later step starts was not needed
function markSkippedOptional(plan, steps, startedKey) {
  return (plan.optional || []).reduce((acc, o) => (
    o.after.includes(startedKey) && acc[o.key].status === STEP_STATUS.WAITING
      ? setStep(acc, o.key, { status: STEP_STATUS.SKIPPED, notes: o.note ? [o.note] : [] })
      : acc
  ), steps)
}

function reportMayStart(p) {
  return p.plan.reportAfter.every((k) => p.steps[k].status === STEP_STATUS.DONE)
}

export function applyAgentEvent(p, e) {
  const { plan } = p
  switch (e.type) {
    case AGENT_EVENT.ROUND:
      return { ...p, round: e.round }
    case AGENT_EVENT.THINKING:
      return { ...p, thinking: (p.thinking + (e.text || '')).slice(-THINKING_MAX_CHARS) }
    case AGENT_EVENT.TEXT: {
      if (!reportMayStart(p)) return p
      const steps = markSkippedOptional(plan, setStep(p.steps, REPORT_STEP, { status: STEP_STATUS.RUNNING }), REPORT_STEP)
      return { ...p, steps, reportChars: p.reportChars + (e.text || '').length }
    }
    case AGENT_EVENT.TOOL_STARTED: {
      const step = stepOf(plan, e.tool)
      const running = { ...p.running, [e.tool]: (p.running[e.tool] || 0) + 1 }
      if (!step) return { ...p, running }
      // steps that show what was looked up (web searches) note the query when it starts
      const notes = step.noteInput && e.input?.[step.noteInput]
        ? [...p.steps[step.key].notes, e.input[step.noteInput]]
        : p.steps[step.key].notes
      const steps = markSkippedOptional(plan, setStep(p.steps, step.key, { status: STEP_STATUS.RUNNING, notes }), step.key)
      return { ...p, running, steps }
    }
    case AGENT_EVENT.TOOL_DONE: {
      const step = stepOf(plan, e.tool)
      const running = { ...p.running, [e.tool]: Math.max(0, (p.running[e.tool] || 1) - 1) }
      if (!step) return { ...p, running, other: [...p.other, { tool: e.tool, summary: e.summary, ok: e.ok }] }
      const busy = step.tools.some((t) => running[t] > 0)
      const keepSummary = e.summary && (!step.noteInput || !e.ok)
      const notes = keepSummary ? [...p.steps[step.key].notes, e.summary] : p.steps[step.key].notes
      // a failed web search does not fail the step; the agent carries on
      const failed = !e.ok && !step.noteInput
      const status = failed ? STEP_STATUS.FAILED : busy ? STEP_STATUS.RUNNING : STEP_STATUS.DONE
      return { ...p, running, steps: setStep(p.steps, step.key, { status, notes }) }
    }
    case AGENT_EVENT.REPORT: {
      const steps = Object.fromEntries(Object.entries(p.steps).map(([k, s]) => [
        k, k === REPORT_STEP ? { ...s, status: STEP_STATUS.DONE }
          : s.status === STEP_STATUS.WAITING ? { ...s, status: STEP_STATUS.SKIPPED } : s,
      ]))
      return { ...p, steps }
    }
    case AGENT_EVENT.ERROR: {
      const steps = Object.fromEntries(Object.entries(p.steps).map(([k, s]) => [
        k, s.status === STEP_STATUS.RUNNING ? { ...s, status: STEP_STATUS.FAILED } : s,
      ]))
      return { ...p, steps }
    }
    default:
      return p
  }
}

export function formatElapsed(ms) {
  const total = Math.max(0, Math.floor(ms / 1000))
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}
