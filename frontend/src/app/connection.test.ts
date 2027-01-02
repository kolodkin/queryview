import { describe, expect, it } from 'vitest'

import { explorerUrl } from './connection'

describe('explorerUrl', () => {
  it('opens the last visited table when there is one', () => {
    expect(explorerUrl({ table: 'sales orders' })).toBe('/explorer?table=sales%20orders')
    expect(explorerUrl({})).toBe('/explorer')
  })
  it('carries the view, the row and the switch an agent opens with', () => {
    expect(explorerUrl({ table: 'chefs', view: null, row: null, aggregate: false })).toBe(
      '/explorer?table=chefs',
    )
    const url = explorerUrl({
      table: 'chefs',
      view: 'graph',
      row: '["chefs","a&b"]',
      aggregate: true,
    })
    expect(Object.fromEntries(new URLSearchParams(url.split('?')[1]))).toEqual({
      table: 'chefs',
      view: 'graph',
      row: '["chefs","a&b"]',
      aggregate: 'true',
    })
  })
})
