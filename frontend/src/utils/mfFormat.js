// Formatting helpers for the mutual fund snapshot sections.

export const fmt = (n) =>
  `Rs.${Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`

export const fmtDate = (d) =>
  d ? new Date(d).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }) : '-'

export const gainColor = (n) => (n > 0 ? 'text-green-600' : n < 0 ? 'text-red-600' : 'text-gray-500')
