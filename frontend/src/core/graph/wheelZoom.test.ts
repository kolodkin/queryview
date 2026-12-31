import { describe, expect, test } from 'vitest'
import { wheelZoom } from './wheelZoom'

const wheel = (deltaY: number, more = {}) =>
  wheelZoom({ deltaY, deltaMode: 0, ctrlKey: false, ...more })

describe('wheelZoom', () => {
  test('a mouse notch and a swipe of the same distance zoom alike', () => {
    expect(wheel(-100)).toBeCloseTo(1.149, 3)
    expect(wheel(-4) ** 25).toBeCloseTo(wheel(-100))
    expect(wheel(-300)).toBeCloseTo(wheel(-100) ** 3) // a fast spin, merged into one event
  })

  test('scrolling back undoes the zoom', () => {
    expect(wheel(-100) * wheel(100)).toBeCloseTo(1)
  })

  test('a notch counted in lines zooms like one in pixels', () => {
    expect(wheel(-3, { deltaMode: 1 })).toBeCloseTo(wheel(-100), 2)
  })

  test('a pinch follows the fingers', () => {
    // Browsers send a pinch to twice the size as -100 * ln(2) px, with ctrlKey.
    expect(wheel(-10 * Math.LN2, { ctrlKey: true }) ** 10).toBeCloseTo(2)
  })

  test('a mouse notch with Ctrl held is capped', () => {
    expect(wheel(100, { ctrlKey: true })).toBeCloseTo(1 / 1.284, 3)
  })
})
