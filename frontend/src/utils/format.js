// Indian number formatting (12,34,567), as in Dhara_portfolio.py

const isBlank = (x) => x === null || x === undefined || Number.isNaN(Number(x))

export function inr(x, dec = 0, sign = false) {
  if (isBlank(x)) return '-'
  const v = Number(x)
  const pre = v < 0 ? '-' : sign && v > 0 ? '+' : ''
  return `${pre}₹${Math.abs(v).toLocaleString('en-IN', { minimumFractionDigits: dec, maximumFractionDigits: dec })}`
}

export function inrShort(x, sign = false) {
  if (isBlank(x)) return '-'
  const v = Number(x)
  const pre = v < 0 ? '-' : sign && v > 0 ? '+' : ''
  const a = Math.abs(v)
  if (a >= 1e7) return `${pre}₹${(a / 1e7).toFixed(2)} Cr`
  if (a >= 1e5) return `${pre}₹${(a / 1e5).toFixed(2)} L`
  if (a >= 1e3) return `${pre}₹${(a / 1e3).toFixed(1)} K`
  return `${pre}₹${a.toFixed(0)}`
}

export function pct(x, dec = 1, sign = true) {
  if (isBlank(x)) return '-'
  const v = Number(x)
  return `${sign && v > 0 ? '+' : ''}${v.toFixed(dec)}%`
}

export function num(x, dec = 2) {
  if (isBlank(x)) return '-'
  return Number(x).toLocaleString('en-IN', { maximumFractionDigits: dec })
}

export function fmtDate(d) {
  if (!d) return '-'
  return new Date(d).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })
}

export const gainClass = (n) => (isBlank(n) ? 'text-gray-500' : n > 0 ? 'text-green-700' : n < 0 ? 'text-red-700' : 'text-gray-600')
