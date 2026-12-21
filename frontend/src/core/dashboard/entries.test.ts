import { expect, it } from 'vitest'
import {
  connectionNames,
  entryConnection,
  entryQuery,
  upgradeEntry,
  federate,
  federatedRows,
  isFederated,
  unfederate,
  withConnection,
  withQuery,
} from './entries'

const orders = { connection: 'warehouse', query: 'SELECT 1', database: 'reporting' }
it('reads either shape', () => {
  expect(entryQuery('SELECT 1')).toBe('SELECT 1')
  expect(entryQuery(orders)).toBe('SELECT 1')
  expect(entryConnection('SELECT 1')).toBeNull()
  expect(entryConnection(orders)).toBe('warehouse')
})
it('editing the text keeps the connection and database', () => {
  expect(withQuery(orders, 'SELECT 2')).toEqual({ ...orders, query: 'SELECT 2' })
  expect(withQuery('SELECT 1', 'SELECT 2')).toBe('SELECT 2')
})
it('picking a connection keeps the database only for the same one', () => {
  expect(withConnection(orders, 'warehouse')).toEqual(orders)
  expect(withConnection(orders, 'other')).toEqual({ connection: 'other', query: 'SELECT 1' })
})
it('switches a whole dashboard between the two kinds', () => {
  const params = [
    { name: 'r', options_query: 'SELECT r' },
    { name: 'k', options: ['a'] },
  ]
  const fed = federate({ a: 'SELECT 1', b: 'SELECT 2' }, params, 'analytics')
  expect(fed.queries).toEqual({
    a: { connection: 'analytics', query: 'SELECT 1' },
    b: { connection: 'analytics', query: 'SELECT 2' },
  })
  expect(fed.params).toEqual([{ ...params[0], connection: 'analytics' }, params[1]])
  expect(isFederated(fed.queries)).toBe(true)
  expect(unfederate({ ...fed.queries, b: orders }, fed.params)).toEqual({
    queries: { a: 'SELECT 1', b: 'SELECT 1' },
    params,
  })
})
it('lists the connections in first-use order', () => {
  expect(
    connectionNames({ a: orders, b: { connection: 'analytics', query: 'x' }, c: orders }),
  ).toEqual(['warehouse', 'analytics'])
})
it('rows are every connection the dashboard names, with the reply where it has one', () => {
  const queries = { a: orders, w: { connection: 'widgets', query: 'x' } }
  const params = [
    { name: 'r', options_query: 'SELECT r', connection: 'lookup' },
    { name: 'k', options: ['a'] },
  ]
  expect(federatedRows(queries, params)).toEqual(['warehouse', 'widgets', 'lookup'])
  const ok = { name: 'warehouse', database: 'reporting', status: 'ok' as const, queries: ['a'] }
  expect(federatedRows(queries, params, [ok])).toEqual([ok, 'widgets', 'lookup'])
})
it('a dashboard whose only named connections are options_query params is federated', () => {
  const params = [{ name: 'r', options_query: 'SELECT r', connection: 'lookup' }]
  expect(isFederated({}, params)).toBe(true)
  expect(isFederated({}, [{ name: 'r', options_query: 'SELECT r' }])).toBe(false)
  expect(isFederated({ a: 'SELECT 1' })).toBe(false)
})

it('an entry kept with the old sql key reads under query', () => {
  const old = { connection: 'warehouse', sql: 'SELECT 1', database: 'reporting' }
  expect(upgradeEntry(old as unknown as typeof orders)).toEqual(orders)
  expect(upgradeEntry(orders)).toBe(orders)
  expect(upgradeEntry('SELECT 1')).toBe('SELECT 1')
})
