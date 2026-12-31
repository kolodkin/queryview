import { describe, expect, test } from 'vitest'
import { zoomText } from './zoomText'

describe('zoomText', () => {
  test('captions keep their size on screen at any zoom', () => {
    for (const zoom of [0.2, 0.5, 1, 2, 4]) {
      const s = zoomText(zoom)
      expect(s.node['font-size'] * zoom).toBeCloseTo(11)
      expect(s.node['text-margin-y'] * zoom).toBeCloseTo(4)
      expect(s.edge['font-size'] * zoom).toBeCloseTo(9)
      expect(parseFloat(s.edge['text-background-padding']) * zoom).toBeCloseTo(2)
    }
  })

  test('relationship labels hide below 60% zoom', () => {
    expect(zoomText(0.59).edge['text-opacity']).toBe(0)
    expect(zoomText(0.6).edge['text-opacity']).toBe(1)
    expect(zoomText(0.59).edge['text-background-opacity']).toBe(0)
  })
})
