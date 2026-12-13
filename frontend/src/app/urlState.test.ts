import { describe, expect, it } from 'vitest'

import { decodeOrder, encodeOrder, withConnection } from './urlState'

describe('withConnection', () => {
  const picked = { name: 'sales', database: 'reporting', picksDatabase: true }

  it('sets connection and db, keeping other params', () => {
    expect(withConnection('?table=orders', picked)).toBe(
      '?table=orders&connection=sales&db=reporting',
    )
  })

  it('is null when the URL already matches', () => {
    expect(withConnection('?connection=sales&db=reporting', picked)).toBeNull()
    expect(withConnection('?table=t', null)).toBeNull()
  })

  it('leaves db out where the database is not picked: a set Database, or a file', () => {
    expect(withConnection('', { name: 'sales', database: 'reporting', picksDatabase: false })).toBe(
      '?connection=sales',
    )
    expect(withConnection('?connection=a&db=x', { name: 'b', database: null })).toBe(
      '?connection=b',
    )
  })

  it('drops both when disconnected', () => {
    expect(withConnection('?connection=a&db=x', null)).toBe('')
  })
})

describe('order encoding', () => {
  it('round-trips, names with colons included', () => {
    const order = [
      { name: 'ts', dir: 'DESC' as const },
      { name: 'a:b', dir: 'ASC' as const },
    ]
    expect(encodeOrder(order)).toEqual(['ts:desc', 'a:b:asc'])
    expect(decodeOrder(encodeOrder(order))).toEqual(order)
  })

  it('skips entries without a valid direction', () => {
    expect(decodeOrder(['ts', 'ts:up', ':asc'])).toEqual([])
  })
})
