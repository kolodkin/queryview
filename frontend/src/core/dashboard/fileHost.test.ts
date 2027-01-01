import { afterEach, describe, expect, test, vi } from 'vitest'
import type { Cell, QueryRows } from '../results/rows'
import { filePost, hostFile, sortRows, toCsv } from './fileHost'
import { answerWidget } from './frameHost'

const column = (...values: Cell[]): QueryRows => ({
  meta: [{ name: 'n', type: '' }],
  data: values.map((v) => [v]),
})
const sorted = (dir: 'ASC' | 'DESC', ...values: Cell[]) =>
  sortRows(column(...values), [{ name: 'n', dir }]).map((row) => row[0])

// req: render, script, sort, numbers
describe('sortRows', () => {
  test('numbers in number order, null last either way', () => {
    const values = [10, null, '9007199254740993', 'nan', 9, '-inf', '9007199254740992', 'inf']
    const asc = ['-inf', 9, 10, '9007199254740992', '9007199254740993', 'inf', 'nan']
    expect(sorted('ASC', ...values)).toEqual([...asc, null])
    expect(sorted('DESC', ...values)).toEqual([...asc.reverse(), null])
  })

  test('decimals that are equal as JavaScript numbers go by their digits', () => {
    const asc = ['-0.30000000000000000002', '-0.3', '12345678901234567.1', '12345678901234567.12']
    expect(sorted('ASC', ...asc.toReversed())).toEqual(asc)
    expect(sorted('DESC', ...asc)).toEqual(asc.toReversed())
  })

  test('one value that is no number makes the column text', () => {
    expect(sorted('ASC', '9', '10', 'x')).toEqual(['10', '9', 'x'])
  })

  test('an unknown column keeps the order', () => {
    expect(sortRows(column(2, 1), [{ name: 'gone', dir: 'ASC' }])).toEqual([[2], [1]])
  })
})

test('toCsv quotes only where needed', () => {
  expect(
    toCsv(
      ['a', 'b'],
      [
        ['x,"y"', null],
        [{ k: 1 }, 2],
      ],
    ),
  ).toBe('a,b\n"x,""y""",\n"{""k"":1}",2')
})

// req: render, script, last page, reply
test('a reply says when its page is the last', async () => {
  const post = filePost({ q0: column(1, 2, 3) })
  const ask = (offset: number, query = 'q0') =>
    answerWidget(
      { type: 'widget-query', id: 'w', query, limit: 2, offset, orderBy: [] },
      post,
      () => {},
    )
  expect(await ask(0)).not.toHaveProperty('last')
  expect(await ask(2)).toMatchObject({ ok: true, data: [[3]], last: true })
  expect(await ask(0, 'gone')).toMatchObject({ ok: false })
})

describe('hostFile', () => {
  afterEach(() => vi.unstubAllGlobals())

  test('a request it cannot read, as a sort by an unnamed column, gets an error', () => {
    const win = Object.assign(new EventTarget(), { postMessage: vi.fn() })
    vi.stubGlobal('window', win)
    vi.stubGlobal('document', { querySelector: () => ({ textContent: '{}' }) })
    hostFile()
    const widget = vi.fn()
    win.addEventListener('message', widget)
    const order_by = [{ name: '', dir: 'ASC' }]
    const data = { type: 'widget-query', id: 'w', query: 'q0', limit: 1, offset: 0, order_by }
    win.dispatchEvent(Object.assign(new Event('message'), { source: win, data }))
    expect(widget).not.toHaveBeenCalled()
    const reply = { type: 'widget-result', id: 'w', ok: false, message: 'Bad request' }
    expect(win.postMessage).toHaveBeenCalledWith(reply, '*')
  })
})
