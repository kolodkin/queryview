import { describe, expect, it } from 'vitest'

import { cursorLabel } from './cursorLabel'

describe('cursorLabel', () => {
  it('is bare on the first page', () => {
    expect(cursorLabel(null)).toBe('cursor')
    expect(cursorLabel('')).toBe('cursor')
  })
  it('shows the last 5 characters, the part that changes from page to page', () => {
    expect(cursorLabel('eyJpZCI6IjkwNDYyMjczIn0')).toBe('cursor …czIn0')
    expect(cursorLabel('abc')).toBe('cursor …abc')
  })
})
