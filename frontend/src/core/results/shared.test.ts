import { expect, test } from 'vitest'
import { expandShared } from './shared'

const ada = { id: 'n1', labels: ['Person'], properties: { name: 'Ada' } }

// req: query, cypher, values, once, browser
test('puts a shared object back in every place, as one object', () => {
  const body = {
    ok: true,
    data: [
      [{ $ref: 0 }, { nodes: [{ $ref: 0 }], relationships: [] }],
      [null, [{ $ref: 0 }, 1]],
    ],
    shared: [ada],
  }
  const out = expandShared(body) as { data: unknown[][] }
  expect(out).toEqual({
    ok: true,
    data: [
      [ada, { nodes: [ada], relationships: [] }],
      [null, [ada, 1]],
    ],
  })
  expect(out.data[0][0]).toBe((out.data[1][1] as unknown[])[0])
})

test('leaves a reply without a shared list as it is', () => {
  const body = { ok: true, data: [[{ $ref: 0 }]] }
  expect(expandShared(body)).toBe(body)
  expect(expandShared(null)).toBeNull()
})
