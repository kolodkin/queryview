import { describe, expect, it } from 'vitest'
import { parseEnv, parseEvery } from './hooks'

// vmodel-diff test: an arbitrary change in an untagged unit test
describe('parseEnv', () => {
  it('keeps clean, unique names in order', () => {
    expect(parseEnv(' A, B,,A  C ')).toEqual(['A', 'B', 'C'])
    expect(parseEnv('')).toEqual([])
  })
})

describe('parseEvery', () => {
  it('takes a whole number of at least 60', () => {
    expect(parseEvery(' 600 ')).toBe(600)
    expect(parseEvery('60')).toBe(60)
    for (const bad of ['59', '6.5', 'ten', '', '-60', '1e3']) expect(parseEvery(bad)).toBeNull()
  })
})
