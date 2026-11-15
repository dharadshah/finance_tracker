import { useEffect, useRef } from 'react'
import Plotly from 'plotly.js-dist-min'

const BASE_LAYOUT = {
  font: { family: 'Inter, system-ui, sans-serif', size: 12, color: '#374151' },
  paper_bgcolor: 'rgba(0,0,0,0)',
  plot_bgcolor: 'rgba(0,0,0,0)',
  hoverlabel: { bgcolor: '#ffffff', bordercolor: '#d1d5db', font: { color: '#111827' } },
}

const CONFIG = { responsive: true, displaylogo: false, modeBarButtonsToRemove: ['lasso2d', 'select2d'] }

export default function PlotlyChart({ data, layout }) {
  const ref = useRef(null)

  useEffect(() => {
    const el = ref.current
    if (!el) return
    Plotly.react(el, data, { ...BASE_LAYOUT, ...layout, autosize: true }, CONFIG)
  }, [data, layout])

  useEffect(() => {
    const el = ref.current
    return () => { if (el) Plotly.purge(el) }
  }, [])

  return <div ref={ref} style={{ width: '100%', height: layout?.height || 420 }} />
}
