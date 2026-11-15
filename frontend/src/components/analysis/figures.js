// Plotly figure builders, ported from the chart helpers in Dhara_portfolio.py
import { COLORS, GAP_CAP, SHADE_CAP } from '../../constants/portfolioAnalysis'
import { inr, inrShort } from '../../utils/format'

const GRID = 'rgba(128,128,128,0.15)'
const ZERO = 'rgba(128,128,128,0.7)'
const isNum = (v) => v !== null && v !== undefined && !Number.isNaN(Number(v))

export function shade(light, dark, t) {
  const c = Math.max(0, Math.min(1, Number(t)))
  const a = [1, 3, 5].map((i) => parseInt(light.slice(i, i + 2), 16))
  const b = [1, 3, 5].map((i) => parseInt(dark.slice(i, i + 2), 16))
  return '#' + a.map((x, i) => Math.round(x + (b[i] - x) * c).toString(16).padStart(2, '0')).join('')
}

export function returnColor(v, cap = SHADE_CAP) {
  if (!isNum(v)) return '#cccccc'
  return v >= 0 ? shade(COLORS.GAIN_LIGHT, COLORS.GAIN_DARK, v / cap) : shade(COLORS.LOSS_LIGHT, COLORS.LOSS_DARK, -v / cap)
}

function niceStep(span) {
  return [0.5, 1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000].find((s) => span / s <= 7) || 2000
}

// Ranges for a left axis (>= 0) and a right % axis with 0 at the same height on both
function alignedAxes(leftVals, rightVals) {
  const r = rightVals.filter(isNum)
  const lo = r.length ? Math.min(0, ...r) : 0
  const hi = r.length ? Math.max(0, ...r) : 10
  const rStep = niceStep(Math.max(hi - lo, 1))
  const rLo = lo < 0 ? lo - 0.3 * rStep : 0
  const rHi = hi + 0.3 * rStep
  const l = leftVals.filter(isNum)
  const lMax = l.length ? Math.max(...l) : 1
  const lStep = niceStep(Math.max(lMax, 0.5))
  const lHi = Math.ceil(lMax / lStep) * lStep
  const frac0 = -rLo / (rHi - rLo)
  const lHiP = lHi + ((rHi - hi) / (rHi - rLo)) * lHi / Math.max(1 - frac0, 1e-9)
  const lLoP = frac0 < 1 ? (-frac0 / (1 - frac0)) * lHiP : 0
  const lTicks = Array.from({ length: Math.floor(lHi / lStep) + 1 }, (_, k) => +(k * lStep).toFixed(6))
  return { lRange: [lLoP, lHiP], lTicks, rRange: [rLo, rHi], rStep }
}

function paddedRange(values) {
  const v = values.filter(isNum)
  const lo = Math.min(0, ...v)
  const hi = Math.max(0, ...v)
  const span = hi - lo || 1
  return [lo - 0.42 * span, hi + 0.42 * span]
}

// ── Allocation ──────────────────────────────────────────────────────────────

export function allocationFigure(rows) {
  const d = [...rows].sort((a, b) => a.value - b.value)
  const total = d.reduce((s, r) => s + r.value, 0)
  const text = d.map((r) => `${inrShort(r.value)}   (${total ? ((r.value / total) * 100).toFixed(1) : 0}%)`)
  return {
    data: [{
      type: 'bar', orientation: 'h', x: d.map((r) => r.value), y: d.map((r) => r.name), text,
      textposition: 'outside', cliponaxis: false, marker: { color: COLORS.PRIMARY },
      hovertemplate: '%{y}: %{text}<extra></extra>',
    }],
    layout: {
      height: Math.max(280, 30 * d.length + 80), showlegend: false,
      xaxis: { showticklabels: false, showgrid: false, zeroline: false },
      yaxis: { automargin: true }, margin: { l: 10, r: 170, t: 10, b: 10 },
    },
  }
}

// ── Biggest movers ──────────────────────────────────────────────────────────

export function moversFigure(rows, { rankKey, compareKey, pairKey, comparePairKey, fmt, pairFmt, axisLabel, period, compare, topN }) {
  const ranked = rows.filter((r) => isNum(r[rankKey])).sort((a, b) => b[rankKey] - a[rankKey])
  const picked = [...ranked.slice(0, topN), ...ranked.slice(-topN)]
  const seen = new Set()
  const movers = picked.filter((r) => (seen.has(r.name) ? false : seen.add(r.name))).sort((a, b) => a[rankKey] - b[rankKey])
  const label = (m, p) => (!isNum(m) ? '' : !isNum(p) ? fmt(m) : `${fmt(m)} (${pairFmt(p)})`)
  const hover = '<b>%{customdata[0]}</b><br>%{text}<br>Position: %{customdata[1]}<extra></extra>'
  const y = movers.map((r) => r.label)
  const custom = movers.map((r) => [r.name, inrShort(r.value)])
  let data, all
  if (!compare) {
    data = [{
      type: 'bar', orientation: 'h', x: movers.map((r) => r[rankKey]), y, customdata: custom,
      text: movers.map((r) => label(r[rankKey], r[pairKey])), textposition: 'outside', cliponaxis: false,
      marker: { color: movers.map((r) => (r[rankKey] > 0 ? COLORS.UP : COLORS.DOWN)) }, hovertemplate: hover,
    }]
    all = movers.map((r) => r[rankKey])
  } else {
    data = [
      { key: compareKey, pair: comparePairKey, name: compare, color: COLORS.COMPARE },
      { key: rankKey, pair: pairKey, name: period, color: COLORS.PRIMARY },
    ].map((s) => ({
      type: 'bar', orientation: 'h', name: s.name, x: movers.map((r) => r[s.key]), y, customdata: custom,
      text: movers.map((r) => label(r[s.key], r[s.pair])), textposition: 'outside', cliponaxis: false,
      marker: { color: s.color }, hovertemplate: hover,
    }))
    all = movers.flatMap((r) => [r[rankKey], r[compareKey]])
  }
  return {
    data,
    layout: {
      height: Math.max(420, 30 * movers.length * (compare ? 2 : 1)), barmode: 'group', showlegend: !!compare,
      legend: { orientation: 'h', y: 1.05 }, xaxis: { title: { text: axisLabel }, range: paddedRange(all), gridcolor: GRID, zerolinecolor: ZERO },
      yaxis: { automargin: true }, margin: { l: 10, r: 40, t: 10, b: 40 },
    },
  }
}

export function moversScatter(rows, { period, compare }) {
  const pts = rows.filter((r) => isNum(r.periodPct))
  const maxV = Math.max(...pts.map((r) => r.value || 0), 1)
  const trace = {
    type: 'scatter', mode: 'markers+text', text: pts.map((r) => r.label), textposition: 'top center',
    x: pts.map((r) => r.periodPct),
    y: pts.map((r) => (compare ? r.comparePct : r.value)),
    customdata: pts.map((r) => [r.name, inrShort(r.value), inrShort(r.periodRs, true), r.periodPct]),
    marker: {
      size: pts.map((r) => r.value || 0), sizemode: 'area', sizeref: (2 * maxV) / 45 ** 2, sizemin: 4,
      color: pts.map((r) => (r.periodPct > 0 ? COLORS.UP : COLORS.DOWN)), opacity: 0.75, line: { width: 1, color: 'white' },
    },
    hovertemplate: '<b>%{customdata[0]}</b><br>%{customdata[3]:+.2f}% (%{customdata[2]})<br>Position: %{customdata[1]}<extra></extra>',
  }
  const shapes = [{ type: 'line', xref: 'x', yref: 'paper', x0: 0, x1: 0, y0: 0, y1: 1, line: { dash: 'dot', color: '#999' } }]
  if (compare) shapes.push({ type: 'line', xref: 'paper', yref: 'y', x0: 0, x1: 1, y0: 0, y1: 0, line: { dash: 'dot', color: '#999' } })
  return {
    data: [trace],
    layout: {
      height: 680, showlegend: false, shapes, margin: { l: 10, r: 10, t: 10, b: 40 },
      xaxis: { title: { text: `% change: ${period}` }, gridcolor: GRID, zeroline: false },
      yaxis: compare
        ? { title: { text: `% change: ${compare}` }, gridcolor: GRID, zeroline: false, automargin: true }
        : { title: { text: 'Position value (₹, log scale)' }, type: 'log', gridcolor: GRID, automargin: true },
    },
  }
}

// ── Holding period vs annualized return ──────────────────────────────────────

export function holdingPeriodFigure(rows, benchLabel, bars = 'years') {
  const sorted = bars === 'weight'
    ? [...rows].sort((a, b) => (b.weight || 0) - (a.weight || 0))
    : [...rows].sort((a, b) => (b.years || 0) - (a.years || 0))
  const leftKey = bars === 'weight' ? 'weight' : 'years'
  const leftName = bars === 'weight' ? '% of group' : 'Years held'
  const x = sorted.map((_, i) => i)
  const off = 0.18
  const w = 0.34
  const ret = sorted.map((r) => r.annualized)
  const shades = ret.map((v) => returnColor(v))
  const short = sorted.map((r) => r.under1yr)
  const axes = alignedAxes(sorted.map((r) => r[leftKey]), [...ret, ...sorted.map((r) => r.bench)])
  const data = [
    {
      type: 'bar', x: x.map((i) => i - off), y: sorted.map((r) => r[leftKey]), width: w, name: `${leftName} (left axis)`,
      marker: { color: COLORS.BAR_BLUE }, yaxis: 'y',
      customdata: sorted.map((r) => [r.label, r.purchaseDate, r.weight, inrShort(r.value), r.years]),
      hovertemplate: bars === 'weight'
        ? '<b>%{customdata[0]}</b>: %{y:.1f}% of group (%{customdata[3]})<br>held %{customdata[4]:.1f} yrs<extra></extra>'
        : '<b>%{customdata[0]}</b>: held %{y:.1f} yrs (avg. since %{customdata[1]})<br>%{customdata[2]:.1f}% of group<extra></extra>',
    },
    {
      type: 'bar', x: x.map((i) => i + off), y: ret, width: w, showlegend: false, name: 'Your return', yaxis: 'y2',
      marker: {
        color: shades.map((c, i) => (short[i] ? 'rgba(0,0,0,0)' : c)),
        line: { color: shades, width: short.map((s) => (s ? 2 : 0)) },
      },
      customdata: sorted.map((r) => [
        r.label, isNum(r.bench) ? r.bench.toFixed(1) : '-',
        isNum(r.annualized) && isNum(r.bench) ? (r.annualized - r.bench).toFixed(1) : '-',
        r.under1yr ? 'simple %, held < 1 yr' : 'XIRR', isNum(r.weight) ? r.weight.toFixed(1) : '-',
      ]),
      hovertemplate: '<b>%{customdata[0]}</b> (%{customdata[4]}% of group)<br>You: %{y:+.1f}%/yr (%{customdata[3]})' +
        '<br>Nifty 50: %{customdata[1]}%<br>Difference: %{customdata[2]} pts<extra></extra>',
    },
    { type: 'bar', x: [null], y: [null], name: 'Your return: gain (darker = larger)', marker: { color: shade(COLORS.GAIN_LIGHT, COLORS.GAIN_DARK, 0.6) }, yaxis: 'y2', hoverinfo: 'skip' },
    { type: 'bar', x: [null], y: [null], name: 'Your return: loss (darker = larger)', marker: { color: shade(COLORS.LOSS_LIGHT, COLORS.LOSS_DARK, 0.6) }, yaxis: 'y2', hoverinfo: 'skip' },
    {
      type: 'scatter', mode: 'markers', x: x.map((i) => i + off), y: sorted.map((r) => r.bench), yaxis: 'y2',
      name: `${benchLabel}, same dates (right axis)`,
      marker: { symbol: 'diamond', size: 10, color: COLORS.BENCH_FILL, line: { width: 1.5, color: COLORS.BENCH_EDGE } },
      customdata: sorted.map((r) => [r.label]),
      hovertemplate: '<b>%{customdata[0]}</b><br>Nifty 50, same dates: %{y:+.1f}%/yr<extra></extra>',
    },
  ]
  return {
    data,
    layout: {
      height: 560, barmode: 'overlay', hovermode: 'closest', legend: { orientation: 'h', y: 1.12, x: 0 },
      margin: { l: 60, r: 70, t: 50, b: 10 },
      xaxis: { tickmode: 'array', tickvals: x, ticktext: sorted.map((r) => r.label), tickangle: sorted.length > 12 ? -45 : 0, showgrid: false, automargin: true },
      yaxis: {
        title: { text: leftName }, range: axes.lRange, tickmode: 'array', tickvals: axes.lTicks,
        ticktext: axes.lTicks.map((v) => (bars === 'weight' ? `${v}%` : `${v}`)), gridcolor: GRID, zeroline: false, automargin: true,
      },
      yaxis2: {
        title: { text: 'Annualized return (%)' }, overlaying: 'y', side: 'right', ticksuffix: '%', showgrid: false,
        zeroline: true, zerolinecolor: ZERO, zerolinewidth: 1.5, tickmode: 'linear', tick0: 0, dtick: axes.rStep, range: axes.rRange,
        automargin: true,
      },
    },
  }
}

// ── Funds vs the Nifty, by category ──────────────────────────────────────────

export function categoryGapFigure(rows) {
  const s = rows.filter((r) => isNum(r.weighted_gap)).reverse()
  const gaps = s.map((r) => r.weighted_gap)
  const lo = Math.min(0, ...gaps)
  const hi = Math.max(0, ...gaps)
  const pad = Math.max(hi - lo, 2) * 0.14
  return {
    data: [{
      type: 'bar', orientation: 'h', x: gaps, y: s.map((r) => `${r.category}  (${(r.value_pct || 0).toFixed(0)}% of money)`),
      text: gaps.map((v) => `${v >= 0 ? '+' : ''}${v.toFixed(1)}`), textposition: 'outside', cliponaxis: false,
      marker: { color: gaps.map((v) => returnColor(v, GAP_CAP)) },
      customdata: s.map((r) => [r.funds, r.behind, r.funds_behind.map((f) => `${f.label} (${f.gap >= 0 ? '+' : ''}${f.gap.toFixed(1)})`).join(', ') || '-']),
      hovertemplate: '<b>%{y}</b><br>Rupee-weighted gap: %{x:+.1f} pts/yr<br>%{customdata[1]} of %{customdata[0]} funds behind<br>%{customdata[2]}<extra></extra>',
    }],
    layout: {
      height: Math.max(320, 34 * s.length + 90), showlegend: false, margin: { l: 10, r: 40, t: 10, b: 40 },
      shapes: [{ type: 'line', xref: 'x', yref: 'paper', x0: 0, x1: 0, y0: 0, y1: 1, line: { color: ZERO, width: 1.5 } }],
      xaxis: { range: [lo - pad, hi + pad], zeroline: false, gridcolor: GRID, title: { text: 'Annualized return minus Nifty 50 on the same dates (pts/yr)' } },
      yaxis: { automargin: true },
    },
  }
}

// ── Price / NAV vs your average cost ────────────────────────────────────────

export function priceVsCostFigure(history) {
  // Keep the average-cost line inside the plot even when it is far from recent prices
  const ys = [...history.points.map((p) => p.value), ...history.lots.map((l) => l.unit_cost)]
  if (isNum(history.avg_cost)) ys.push(history.avg_cost)
  const yLo = ys.length ? Math.min(...ys) : 0
  const yHi = ys.length ? Math.max(...ys) : 1
  const yPad = (yHi - yLo || yHi || 1) * 0.08
  const data = [{
    type: 'scatter', mode: 'lines', name: 'Price / NAV', x: history.points.map((p) => p.date), y: history.points.map((p) => p.value),
    line: { color: COLORS.PRIMARY, width: 2 }, hovertemplate: '%{x|%d %b %Y}: ₹%{y:,.2f}<extra></extra>',
  }]
  if (history.lots.length) {
    data.push({
      type: 'scatter', mode: 'markers', name: 'Your open purchases', x: history.lots.map((l) => l.buy_date), y: history.lots.map((l) => l.unit_cost),
      marker: { size: history.lots.map((l) => Math.min(22, Math.max(6, Math.sqrt(l.cost) / 8))), color: COLORS.COMPARE, line: { width: 1, color: 'white' } },
      customdata: history.lots.map((l) => inr(l.cost)),
      hovertemplate: '%{x|%d %b %Y}: bought at ₹%{y:,.2f} (%{customdata})<extra></extra>',
    })
  }
  return {
    data,
    layout: {
      height: 420, margin: { l: 10, r: 10, t: 30, b: 10 }, legend: { orientation: 'h', y: 1.1 },
      yaxis: { title: { text: '₹' }, gridcolor: GRID, automargin: true, range: [Math.max(0, yLo - yPad), yHi + yPad] },
      xaxis: { gridcolor: GRID },
      shapes: isNum(history.avg_cost) ? [{ type: 'line', xref: 'paper', yref: 'y', x0: 0, x1: 1, y0: history.avg_cost, y1: history.avg_cost, line: { dash: 'dash', color: COLORS.DOWN } }] : [],
      annotations: isNum(history.avg_cost) ? [{
        xref: 'paper', yref: 'y', x: 0.01, y: history.avg_cost, xanchor: 'left', yanchor: 'bottom', showarrow: false,
        bgcolor: 'rgba(255,255,255,0.85)',
        text: `Your average cost ₹${Number(history.avg_cost).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`, font: { color: COLORS.DOWN },
      }] : [],
    },
  }
}
