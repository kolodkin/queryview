import { describe, expect, it } from 'vitest'

import { decodeOrder, encodeOrder, withConnection } from './urlState'

describe('withConnection', () => {
  it('sets connection and db, keeping other params', () => {
    expect(
      withConnection('?table=orders', {
        name: 'sales',
        database: 'reporting',
        databases: ['reporting', 'archive'],
      }),
    ).toBe('?table=orders&connection=sales&db=reporting')
  })

  it('is null when the URL already matches', () => {
    expect(
      withConnection('?connection=sales&db=reporting', {
        name: 'sales',
        database: 'reporting',
        databases: ['reporting', 'archive'],
      }),
    ).toBeNull()
    expect(withConnection('?table=t', null)).toBeNull()
  })

  it('leaves db out for a single-database connection', () => {
    expect(
      withConnection('', { name: 'sales', database: 'reporting', databases: ['reporting'] }),
    ).toBe('?connection=sales')
  })

  it('keeps a DuckDB folder however few folders are listed', () => {
    expect(
      withConnection('', { name: 'files', database: 'logs', databases: ['logs'], root: '/data' }),
    ).toBe('?connection=files&db=logs')
  })

  it('drops db for a connection without one, and both when disconnected', () => {
    expect(withConnection('?connection=a&db=x', { name: 'b', database: null, databases: [] })).toBe(
      '?connection=b',
    )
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
