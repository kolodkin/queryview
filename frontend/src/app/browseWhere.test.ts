import { describe, expect, it } from 'vitest'

import { withWhere } from './browseWhere'

describe('withWhere', () => {
  it('leaves the query alone without a condition', () => {
    expect(withWhere('SELECT * FROM "t"', '', false)).toBe('SELECT * FROM "t"')
  })

  it('ends a SQL query with the condition, a trailing comment closed', () => {
    expect(withWhere('SELECT * FROM "t"', 'a = 1 -- note', false)).toBe(
      'SELECT * FROM "t" WHERE (a = 1 -- note\n)',
    )
  })

  it('puts a Cypher condition before the final RETURN, whatever the label holds', () => {
    expect(withWhere('MATCH (n:`A RETURN n`) RETURN n', 'n.a = 1', true)).toBe(
      'MATCH (n:`A RETURN n`) WHERE (n.a = 1\n) RETURN n',
    )
  })
})
