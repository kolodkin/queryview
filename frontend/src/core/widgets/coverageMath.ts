// The numbers of a `<qv-coverage>` cell: how many of the total are filled.
// The percentage rounds down, so 100.0% means every one; above zero but under
// 0.1% reads `<0.1%`. A total of 0 or null has no coverage (null). Anything
// that is not a number counts as null, and a null value as 0. See
// docs/user_guide/dashboard_authoring.md, "Widgets".

export type Coverage = {
  percent: string
  // `<value> of <total>`, with thousands separators.
  text: string
  // The tooltip and aria-label.
  label: string
  // The bar's filled share, 0 to 1.
  fill: number
  // The value is above the total.
  over: boolean
}

// 64-bit integers arrive as strings.
// shortcut: read as JS numbers, exact up to 2^53; use BigInt if counts ever get there
function num(v: unknown): number | null {
  if (v === null || v === undefined || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

const fmt = (n: number) => n.toLocaleString('en-US')

export function coverage(rawValue: unknown, rawTotal: unknown): Coverage | null {
  const total = num(rawTotal)
  if (!total) return null
  const value = num(rawValue) ?? 0
  const tenths = Math.floor((value * 1000) / total)
  const percent = value > 0 && tenths === 0 ? '<0.1%' : `${(tenths / 10).toFixed(1)}%`
  const text = `${fmt(value)} of ${fmt(total)}`
  return {
    percent,
    text,
    label: `${text} (${percent}), ${fmt(Math.max(0, total - value))} missing`,
    fill: Math.min(1, Math.max(0, value / total)),
    over: value > total,
  }
}
