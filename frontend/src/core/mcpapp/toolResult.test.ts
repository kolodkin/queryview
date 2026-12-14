import { expect, test } from 'vitest'

import { pageLimit, parseToolResult, resultSource } from './toolResult'

const ROWS = { ok: true, columns: ['a'], types: ['Int64'], rows: [['1']], truncated: true }
const ROWS_OF_3 = { ...ROWS, ok: true as const, rows: [['1'], ['2'], ['3']] }

test('reads the structured result, else the JSON text block', () => {
  expect(parseToolResult({ structuredContent: ROWS })).toEqual(ROWS)
  expect(parseToolResult({ content: [{ type: 'text', text: JSON.stringify(ROWS) }] })).toEqual(ROWS)
})

test('a refusal keeps its message; a statement without rows is an empty grid', () => {
  expect(parseToolResult({ structuredContent: { ok: false, message: 'not connected' } })).toEqual({
    ok: false,
    message: 'not connected',
  })
  expect(
    parseToolResult({ structuredContent: { ok: true, columns: null, types: null, rows: [] } }),
  ).toEqual({ ok: true, columns: [], types: [], rows: [], truncated: false })
  expect(parseToolResult({ content: [{ type: 'text', text: 'oops' }] })).toEqual({
    ok: false,
    message: 'no result',
  })
})

// req: architecture/mcp/result-view-paging
test('page one is the result in hand; later pages re-run its SQL through run_sql_page', async () => {
  const calls: [string, Record<string, unknown>][] = []
  const args = { session_id: 's1', sql: 'select 1', connection: 'c', limit: 2 }
  const page = { ok: true, columns: ['a'], types: ['Int64'], rows: [['9']], truncated: false }
  const source = resultSource(args, ROWS_OF_3, async (name, a) => {
    calls.push([name, a])
    return { structuredContent: page }
  })

  // Sliced to the page size, so Next starts where page one ends.
  expect(source.first).toEqual({
    ok: true,
    meta: [{ name: 'a', type: 'Int64' }],
    data: [['1'], ['2']],
  })
  expect(await source.describe()).toEqual({ ok: true, fields: [{ name: 'a', type: 'Int64' }] })
  expect(await source.run({ limit: 2, offset: 2, orderBy: [{ name: 'a', dir: 'DESC' }] })).toEqual({
    ok: true,
    meta: [{ name: 'a', type: 'Int64' }],
    data: [['9']],
  })
  expect(calls).toEqual([
    [
      'run_sql_page',
      {
        session_id: 's1',
        sql: 'select 1',
        connection: 'c',
        database: undefined,
        limit: 2,
        offset: 2,
        order_by: [{ name: 'a', dir: 'DESC' }],
      },
    ],
  ])
})

test('the page size is run_sql limit, kept within what the grid pages by', () => {
  expect(pageLimit({})).toBe(1000)
  expect(pageLimit({ limit: 5 })).toBe(5)
  expect(pageLimit({ limit: 5000 })).toBe(1000)
  expect(pageLimit({ limit: 0 })).toBe(1)
})
