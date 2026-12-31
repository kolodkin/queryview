import { describe, expect, it } from 'vitest'

import {
  parseFieldsAttr,
  parseOrderByAttr,
  parseWidgetRequest,
  rejectedWidgetReply,
  suggestions,
  widgetQueryNames,
} from './widgetChannel'

const good = {
  type: 'widget-query',
  id: 'a',
  query: 'sales',
  limit: 100,
  offset: 0,
  order_by: [{ name: 'day', dir: 'DESC' }],
}

describe('parseWidgetRequest', () => {
  it('accepts a well-formed widget-query', () => {
    expect(parseWidgetRequest(good)).toEqual({
      type: 'widget-query',
      id: 'a',
      query: 'sales',
      limit: 100,
      offset: 0,
      orderBy: [{ name: 'day', dir: 'DESC' }],
    })
  })

  it('accepts describe and csv', () => {
    expect(parseWidgetRequest({ type: 'widget-describe', id: 'b', query: 'sales' })).toEqual({
      type: 'widget-describe',
      id: 'b',
      query: 'sales',
    })
    expect(parseWidgetRequest({ ...good, type: 'widget-csv', id: undefined })).toEqual({
      type: 'widget-csv',
      query: 'sales',
      limit: 100,
      offset: 0,
      orderBy: [{ name: 'day', dir: 'DESC' }],
    })
  })

  it.each([
    { limit: 'x' },
    { limit: 99999 },
    { limit: 0 },
    { offset: -1 },
    { offset: 1.5 },
    { order_by: [{ name: 'day', dir: '; DROP' }] },
    { order_by: 'day' },
    { query: 7 },
    { id: undefined },
    { sql: 'select 1', query: undefined },
  ])('rejects %o', (bad) => {
    expect(parseWidgetRequest({ ...good, ...bad })).toBeNull()
  })

  it('ignores other messages', () => {
    expect(parseWidgetRequest({ type: 'set-params', values: {} })).toBeNull()
    expect(parseWidgetRequest(null)).toBeNull()
  })
})

describe('widgetQueryNames', () => {
  it('finds the queries widgets own', () => {
    const html = `<qv-select-view query="sales"></qv-select-view><p>x</p>
      <qv-select-view limit="5" query='top'></qv-select-view><qv-select-view query="sales">`
    expect(widgetQueryNames(html)).toEqual(['sales', 'top'])
    expect(widgetQueryNames('<canvas id="c"></canvas>')).toEqual([])
  })

  it('reads the attribute however it is written, and only that attribute', () => {
    expect(widgetQueryNames('<qv-select-view query=sales>')).toEqual(['sales'])
    expect(widgetQueryNames('<QV-SELECT-VIEW Query = "sales">')).toEqual(['sales'])
    expect(widgetQueryNames('<qv-select-view data-query="totals" query="main">')).toEqual(['main'])
  })
})

describe('presentation attributes', () => {
  it('parses order-by and fields', () => {
    expect(parseOrderByAttr('day desc, name')).toEqual([
      { name: 'day', dir: 'DESC' },
      { name: 'name', dir: 'ASC' },
    ])
    expect(parseOrderByAttr(null)).toEqual([])
    expect(parseFieldsAttr(' day, revenue ')).toEqual(['day', 'revenue'])
    expect(parseFieldsAttr('')).toEqual([])
  })
})

// req: dashboard, search, typing, channel
describe('a search', () => {
  const ask = { type: 'widget-options', id: 'a', param: 'record', text: "o'k", limit: 10 }

  it('carries the param name, the text and the limit only', () => {
    expect(parseWidgetRequest({ ...ask, sql: 'select 1' })).toEqual(ask)
  })

  it.each([
    { param: 7 },
    { text: null },
    { text: 'x'.repeat(10_001) },
    { limit: 0 },
    { limit: 101 },
    { limit: undefined },
  ])('rejects %o', (bad) => {
    expect(parseWidgetRequest({ ...ask, ...bad })).toBeNull()
    expect(rejectedWidgetReply({ ...ask, ...bad })).toMatchObject({
      type: 'widget-result',
      message: 'Bad request',
    })
  })
})

describe('suggestions', () => {
  it('reads value and label, and marks a repeated label', () => {
    expect(
      suggestions(
        [
          [1, 'Ann'],
          [2, 'Ann'],
          [3, ''],
          ['', 'unpickable'],
          [null, 'gone'],
        ],
        10,
      ),
    ).toEqual({
      options: [
        { value: '1', label: 'Ann', repeated: true },
        { value: '2', label: 'Ann', repeated: true },
        { value: '3', label: '3', repeated: false },
      ],
      more: false,
    })
    expect(suggestions([['eu']], 10).options[0]).toMatchObject({ value: 'eu', label: 'eu' })
  })

  it('keeps the limit and says when there are more', () => {
    const rows = Array.from({ length: 4 }, (_, i) => [i])
    expect(suggestions(rows, 3).options).toHaveLength(3)
    expect(suggestions(rows, 3).more).toBe(true)
    expect(suggestions(rows.slice(1), 3).more).toBe(false)
  })
})

describe('rejectedWidgetReply', () => {
  it('answers a malformed widget request so the widget is not left waiting', () => {
    expect(rejectedWidgetReply({ ...good, limit: 2.5 })).toEqual({
      type: 'widget-result',
      id: 'a',
      ok: false,
      message: 'Bad request',
    })
    expect(rejectedWidgetReply({ type: 'widget-describe', id: 'b' })).toEqual({
      type: 'widget-fields',
      id: 'b',
      ok: false,
      message: 'Bad request',
    })
  })

  it('has no answer for other messages', () => {
    expect(rejectedWidgetReply({ type: 'set-params', id: 'a' })).toBeNull()
    expect(rejectedWidgetReply({ type: 'widget-query' })).toBeNull()
    expect(rejectedWidgetReply(null)).toBeNull()
  })
})
