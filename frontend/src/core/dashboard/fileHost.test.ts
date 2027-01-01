import { describe, expect, test } from 'vitest'
import type { Cell, QueryRows } from '../results/rows'
import { filePost, sortRows, toCsv } from './fileHost'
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
