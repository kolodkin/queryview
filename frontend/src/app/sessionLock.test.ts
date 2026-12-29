import { describe, it, expect, vi, afterEach } from 'vitest'
import { postLock, useEditLock } from './sessionLock'

// The hook's effect, run without a component; its cleanup is not under test.
vi.mock('react', () => ({ useEffect: (effect: () => void) => void effect() }))

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('postLock', () => {
  // req: query, edit lock, taken
  it('posts acquire with the session id', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ ok: true }) })
    vi.stubGlobal('fetch', fetchMock)
    await postLock('abc', 'acquire')
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/remote/lock',
      expect.objectContaining({ method: 'POST' }),
    )
    const body = JSON.parse(fetchMock.mock.calls[0][1].body)
    expect(body).toEqual({ session_id: 'abc', action: 'acquire' })
  })

  // req: query, edit lock, lost post
  it('never throws on network error', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('down')))
    await expect(postLock('abc', 'release')).resolves.toBeUndefined()
  })

  // req: query, edit lock, lost post
  it('no-ops without a session id', async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    await postLock('', 'acquire')
    expect(fetchMock).not.toHaveBeenCalled()
  })
})

describe('useEditLock', () => {
  // req: query, edit lock, refreshed
  it('refreshes the lock every 10 s while the editor has the focus', () => {
    vi.useFakeTimers()
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ ok: true }) })
    vi.stubGlobal('fetch', fetchMock)
    vi.stubGlobal('window', globalThis)
    vi.stubGlobal('document', { activeElement: 'input' })
    let focused = true
    const el = Object.assign(new EventTarget(), { contains: () => focused })
    useEditLock({ current: el as unknown as HTMLElement }, 'abc')

    vi.advanceTimersByTime(9_999)
    expect(fetchMock).not.toHaveBeenCalled()
    vi.advanceTimersByTime(20_001)
    const actions = fetchMock.mock.calls.map(([, init]) => JSON.parse(init.body).action)
    expect(actions).toEqual(['acquire', 'acquire', 'acquire'])
    focused = false
    vi.advanceTimersByTime(30_000)
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })
})
