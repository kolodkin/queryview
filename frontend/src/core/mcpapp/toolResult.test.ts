import { expect, test } from 'vitest'

import { parseToolResult } from './toolResult'

const ROWS = { ok: true, columns: ['a'], types: ['Int64'], rows: [['1']], truncated: true }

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
