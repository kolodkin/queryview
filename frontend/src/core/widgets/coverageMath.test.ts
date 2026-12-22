import { describe, expect, it } from 'vitest'

import { coverage } from './coverageMath'

const cell = (value: unknown, total: unknown) => {
  const c = coverage(value, total)
  return c && [c.percent, c.text, c.fill]
}

describe('coverage', () => {
  it('has nothing to show for a total of 0 or null', () => {
    expect(coverage(0, 0)).toBeNull()
    expect(coverage(5, null)).toBeNull()
    expect(coverage('5', '')).toBeNull()
    expect(coverage(5, 'n/a')).toBeNull()
  })

  it('shows 0.0% for none of some', () => {
    expect(cell(0, 10)).toEqual(['0.0%', '0 of 10', 0])
  })

  it('never shows 0.0% for some', () => {
    expect(cell(1, 3000)).toEqual(['<0.1%', '1 of 3,000', 1 / 3000])
  })

  it('rounds down: 100.0% only when value equals total', () => {
    expect(cell(3102, 3103)?.[0]).toBe('99.9%')
    expect(cell(311, 382)?.[0]).toBe('81.4%')
    expect(cell(10, 10)).toEqual(['100.0%', '10 of 10', 1])
  })

  it('keeps the real percentage above the total, with a full bar', () => {
    const c = coverage(12, 10)!
    expect([c.percent, c.fill, c.over]).toEqual(['120.0%', 1, true])
    expect(c.label).toBe('12 of 10 (120.0%), 0 missing')
  })

  it('counts a null value as 0', () => {
    expect(cell(null, 10)).toEqual(['0.0%', '0 of 10', 0])
    expect(cell('', '10')).toEqual(['0.0%', '0 of 10', 0])
  })

  it('reads numeric strings', () => {
    expect(coverage('311', '382')!.label).toBe('311 of 382 (81.4%), 71 missing')
    expect(coverage('3102', 3103)!.text).toBe('3,102 of 3,103')
  })
})
