import { describe, expect, it } from 'vitest'

import { decodeOrder, decodeView, encodeOrder, formFromLink, withConnection } from './urlState'

describe('formFromLink', () => {
  it('reads the named driver fields, never host or password', () => {
    const link = '?new=postgres&name=sales_reporting&port=6543&host=db.example.internal&password=x'
    expect(formFromLink(link)).toEqual({
      type: 'postgres',
      values: { name: 'sales_reporting', port: '6543', host: '', password: '' },
    })
  })

  it('never reads a GraphQL endpoint or token URL either', () => {
    const link =
      '?new=graphql&name=orders_api&url=https://api.example.internal&token_url=https://x.example.internal&client_id=reporting'
    expect(formFromLink(link)?.values).toEqual({
      name: 'orders_api',
      url: '',
      password: '',
      token_url: '',
      client_id: 'reporting',
    })
  })

  it("never reads a REST API's addresses either", () => {
    const link =
      '?new=rest&name=orders&schema_url=https://a.example.internal&base_url=https://b.example.internal&endpoints=/orders'
    expect(formFromLink(link)?.values).toEqual({
      name: 'orders',
      schema_url: '',
      base_url: '',
      endpoints: '/orders',
      password: '',
      token_url: '',
    })
  })

  it('is null without a known type', () => {
    expect(formFromLink('?name=sales')).toBeNull()
    expect(formFromLink('?new=constructor')).toBeNull()
  })
})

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

describe('decodeView', () => {
  it('reads a view the page has, nothing else', () => {
    expect(['table', 'graph', 'both', 'rows', '', null].map(decodeView)).toEqual([
      'table',
      'graph',
      'both',
      null,
      null,
      null,
    ])
  })
})
