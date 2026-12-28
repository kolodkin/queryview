import { describe, expect, it } from 'vitest'
import { appendRevisions, conflictNotice, type GitRevision } from './gitsync'

const rev = (sha: string): GitRevision => ({ sha, date: 0, message: sha })

describe('appendRevisions', () => {
  it('appends new pages in order', () => {
    const merged = appendRevisions([rev('a'), rev('b')], [rev('c'), rev('d')])
    expect(merged.map((r) => r.sha)).toEqual(['a', 'b', 'c', 'd'])
  })

  it('drops duplicates already loaded (overlapping page)', () => {
    const merged = appendRevisions([rev('a'), rev('b')], [rev('b'), rev('c')])
    expect(merged.map((r) => r.sha)).toEqual(['a', 'b', 'c'])
  })

  it('handles an empty first page', () => {
    expect(appendRevisions([], [rev('a')]).map((r) => r.sha)).toEqual(['a'])
  })
})

const state = {
  repo: true,
  remote: true,
  path: '/data/gitsync/1',
  ahead: 0,
  merging: false,
  conflicts: [],
  changed: [],
}

// req: gitsync, sync, conflict, notice
describe('conflictNotice', () => {
  it('is null without an open merge', () => {
    expect(conflictNotice(null)).toBeNull()
    expect(conflictNotice(state)).toBeNull()
  })

  it('names the items and the folder of an open merge', () => {
    const merging = {
      ...state,
      merging: true,
      conflicts: [{ kind: 'script' as const, name: 'top' }],
    }
    expect(conflictNotice(merging)).toEqual({ items: ['script top'], path: '/data/gitsync/1' })
  })

  it('still shows when git names no item', () => {
    expect(conflictNotice({ ...state, merging: true })).toEqual({
      items: [],
      path: '/data/gitsync/1',
    })
  })
})
