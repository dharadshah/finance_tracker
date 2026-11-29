// Turns the rebalance agent's progress events into step statuses for the page.
// Pure functions: applyAgentEvent(progress, event) returns a new progress object.
import {
  AGENT_EVENT, REBALANCE_AFTER_NAV, REBALANCE_STEPS, REBALANCE_TEXT, STEP_STATUS, THINKING_MAX_CHARS,
} from '../constants/mutualFunds'

export function initialProgress() {
  return {
    steps: Object.fromEntries(REBALANCE_STEPS.map((s) => [s.key, { status: STEP_STATUS.WAITING, notes: [] }])),
    running: {},          // tool -> calls in flight
    other: [],            // lookups outside the plan: { tool, summary, ok }
    thinking: '',
    reportChars: 0,
    round: 0,
  }
}

const stepOf = (tool) => REBALANCE_STEPS.find((s) => s.tools.includes(tool))?.key

function setStep(steps, key, patch) {
  return { ...steps, [key]: { ...steps[key], ...patch } }
}

function markNavSkippedIfPassed(steps, key) {
  if (REBALANCE_AFTER_NAV.includes(key) && steps.nav.status === STEP_STATUS.WAITING) {
    return setStep(steps, 'nav', { status: STEP_STATUS.SKIPPED, notes: [REBALANCE_TEXT.NAV_CURRENT] })
  }
  return steps
}

function planDone(steps) {
  return steps.performance.status === STEP_STATUS.DONE && steps.tax.status === STEP_STATUS.DONE
}

export function applyAgentEvent(p, e) {
  switch (e.type) {
    case AGENT_EVENT.ROUND:
      return { ...p, round: e.round }
    case AGENT_EVENT.THINKING:
      return { ...p, thinking: (p.thinking + (e.text || '')).slice(-THINKING_MAX_CHARS) }
    case AGENT_EVENT.TEXT: {
      if (!planDone(p.steps)) return p
      const steps = markNavSkippedIfPassed(setStep(p.steps, 'report', { status: STEP_STATUS.RUNNING }), 'report')
      return { ...p, steps, reportChars: p.reportChars + (e.text || '').length }
    }
    case AGENT_EVENT.TOOL_STARTED: {
      const key = stepOf(e.tool)
      const running = { ...p.running, [e.tool]: (p.running[e.tool] || 0) + 1 }
      if (!key) return { ...p, running }
      const steps = markNavSkippedIfPassed(setStep(p.steps, key, { status: STEP_STATUS.RUNNING }), key)
      return { ...p, running, steps }
    }
    case AGENT_EVENT.TOOL_DONE: {
      const key = stepOf(e.tool)
      const running = { ...p.running, [e.tool]: Math.max(0, (p.running[e.tool] || 1) - 1) }
      if (!key) return { ...p, running, other: [...p.other, { tool: e.tool, summary: e.summary, ok: e.ok }] }
      const step = REBALANCE_STEPS.find((s) => s.key === key)
      const busy = step.tools.some((t) => running[t] > 0)
      const notes = e.summary ? [...p.steps[key].notes, e.summary] : p.steps[key].notes
      const status = !e.ok ? STEP_STATUS.FAILED : busy ? STEP_STATUS.RUNNING : STEP_STATUS.DONE
      return { ...p, running, steps: setStep(p.steps, key, { status, notes }) }
    }
    case AGENT_EVENT.REPORT: {
      const steps = Object.fromEntries(Object.entries(p.steps).map(([k, s]) => [
        k, k === 'report' ? { ...s, status: STEP_STATUS.DONE }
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
