import { describe, expect, test } from 'vitest'
import {
  parseParamsRequest,
  valuesOf,
  withKeptText,
  queriesToRun,
  withoutUnchangedWorkspace,
  type ResolvedParam,
} from './params'

// Substitution and option resolution live in the backend
// (backend/queryview/dashboard_params.py); this side only shapes what it posts.

describe('parseParamsRequest', () => {
  test('takes values only, booleans as checkbox state', () => {
    expect(
      parseParamsRequest({ type: 'set-params', values: { a: 'x', d: true, e: false } }),
    ).toEqual({
      a: 'x',
      d: 'on',
      e: '',
    })
    expect(
      parseParamsRequest({ type: 'set-params', values: { n: null, u: undefined, z: 0 } }),
    ).toEqual({ n: '', u: '', z: '0' })
    expect(parseParamsRequest({ type: 'run-queries', queries: {} })).toBeNull()
    expect(parseParamsRequest({ type: 'set-params', values: ['x'] })).toBeNull()
  })
})

describe('the values posted with a run', () => {
  const resolved: ResolvedParam[] = [
    { name: 'note', kind: 'text', options: [], value: 'hi' },
    { name: 'r', kind: 'value', options: ['eu', 'us'], value: 'eu' },
  ]

  test('valuesOf maps names to chosen values', () => {
    expect(valuesOf(resolved)).toEqual({ note: 'hi', r: 'eu' })
  })

  test('a message that leaves a text out keeps what was typed', () => {
    expect(withKeptText({ r: 'us' }, resolved)).toEqual({ r: 'us', note: 'hi' })
  })

  test('a searched pick the message leaves out is kept', () => {
    const pick: ResolvedParam = {
      name: 'record',
      kind: 'value',
      options: [],
      value: '7',
      search: true,
    }
    expect(withKeptText({ r: 'us' }, [...resolved, pick])).toMatchObject({ record: '7' })
  })

  test('a text the message sends, empty included, wins', () => {
    expect(withKeptText({ note: '' }, resolved)).toEqual({ note: '' })
  })

  test('a selector the message leaves out is not kept: it falls back to its default', () => {
    expect(withKeptText({}, resolved)).toEqual({ note: 'hi' })
  })
})

describe('a workspace value posted with a run', () => {
  const given: ResolvedParam[] = [
    { name: 'workspace.watchlist', kind: 'text', options: [], value: 'a,b' },
    { name: 'note', kind: 'text', options: [], value: 'hi' },
  ]

  // req: dashboard, workspace value, behind, host
  test('one the page was merely given is left out, so a page that is behind reads', () => {
    expect(withoutUnchangedWorkspace(valuesOf(given), given)).toEqual({ note: 'hi' })
  })

  // req: dashboard, workspace value, behind, whole run
  test('a run limited to some queries runs them all, so no block keeps an older value', () => {
    expect(queriesToRun(['q1'], given, false)).toBeNull()
    expect(queriesToRun(['q1'], given.slice(1), false)).toEqual(['q1'])
    expect(queriesToRun(['q1'], given.slice(1), true)).toBeNull()
    expect(queriesToRun(null, given, false)).toBeNull()
  })

  test('an edit is sent, a cleared box included', () => {
    const sent = (value: string) =>
      withoutUnchangedWorkspace(withKeptText({ 'workspace.watchlist': value }, given), given)
    expect(sent('c')).toEqual({ 'workspace.watchlist': 'c', note: 'hi' })
    expect(sent('')).toEqual({ 'workspace.watchlist': '', note: 'hi' })
  })
})
