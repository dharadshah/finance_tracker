import { useMemo, useState } from 'react'

export function Section({ title, note, right, children }) {
  return (
    <section className="bg-white rounded-xl border border-gray-200 p-5">
      <div className="flex items-start justify-between gap-4 mb-3">
        <div>
          <h2 className="text-base font-semibold text-gray-900">{title}</h2>
          {note && <p className="text-xs text-gray-500 mt-1 max-w-5xl">{note}</p>}
        </div>
        {right}
      </div>
      {children}
    </section>
  )
}

export function Tabs({ tabs, active, onChange }) {
  return (
    <div className="flex gap-1 border-b border-gray-200 mb-4">
      {tabs.map((t) => (
        <button
          key={t.key}
          onClick={() => onChange(t.key)}
          className={`px-3 py-2 text-sm -mb-px border-b-2 ${
            active === t.key ? 'border-blue-600 text-blue-700 font-medium' : 'border-transparent text-gray-500 hover:text-gray-800'
          }`}
        >
          {t.label}
        </button>
      ))}
    </div>
  )
}

export function Metric({ label, value, delta, deltaClass }) {
  return (
    <div className="rounded-lg border border-gray-100 bg-gray-50 p-3">
      <div className="text-xs text-gray-500">{label}</div>
      <div className="text-lg font-bold text-gray-900 mt-0.5">{value}</div>
      {delta && <div className={`text-xs mt-0.5 ${deltaClass || 'text-gray-500'}`}>{delta}</div>}
    </div>
  )
}

export function Collapsible({ title, children, defaultOpen = false }) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <div className="border border-gray-200 rounded-lg">
      <button onClick={() => setOpen(!open)} className="w-full flex justify-between items-center px-4 py-2.5 text-sm text-gray-700 hover:bg-gray-50">
        <span>{title}</span>
        <span className="text-gray-400 text-xs">{open ? 'Hide' : 'Show'}</span>
      </button>
      {open && <div className="px-4 pb-4 pt-1">{children}</div>}
    </div>
  )
}

export function Slider({ label, min, max, value, onChange }) {
  return (
    <label className="flex items-center gap-3 text-sm text-gray-600">
      <span>{label}</span>
      <input type="range" min={min} max={max} value={value} onChange={(e) => onChange(Number(e.target.value))} className="w-40" />
      <span className="font-medium text-gray-900 w-8">{value}</span>
    </label>
  )
}

// columns: [{ key, label, format?(value,row), align?, className?(value,row) }]
export function DataTable({ columns, rows, maxHeight = 420, initialSort }) {
  const [sort, setSort] = useState(initialSort || null)
  const sorted = useMemo(() => {
    if (!sort) return rows
    const { key, dir } = sort
    return [...rows].sort((a, b) => {
      const x = a[key]
      const y = b[key]
      if (x === y) return 0
      if (x === null || x === undefined) return 1
      if (y === null || y === undefined) return -1
      return (x > y ? 1 : -1) * (dir === 'asc' ? 1 : -1)
    })
  }, [rows, sort])

  const toggle = (key) =>
    setSort((s) => (s && s.key === key ? { key, dir: s.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: 'desc' }))

  return (
    <div className="overflow-auto border border-gray-100 rounded-lg" style={{ maxHeight }}>
      <table className="w-full text-xs">
        <thead className="bg-gray-50 sticky top-0">
          <tr>
            {columns.map((c) => (
              <th
                key={c.key}
                onClick={() => toggle(c.key)}
                className={`px-3 py-2 font-medium text-gray-600 cursor-pointer select-none whitespace-nowrap ${c.align === 'right' ? 'text-right' : 'text-left'}`}
              >
                {c.label}
                {sort?.key === c.key ? (sort.dir === 'asc' ? ' (asc)' : ' (desc)') : ''}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {sorted.map((r, i) => (
            <tr key={i} className="border-t border-gray-50 hover:bg-gray-50">
              {columns.map((c) => (
                <td
                  key={c.key}
                  className={`px-3 py-1.5 whitespace-nowrap ${c.align === 'right' ? 'text-right' : ''} ${c.className ? c.className(r[c.key], r) : 'text-gray-800'}`}
                >
                  {c.format ? c.format(r[c.key], r) : r[c.key] ?? '-'}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
