import { expect, test } from 'vitest'

import { hostTheme } from './hostContext'

// req: architecture/mcp/run-sql-view
test('the theme comes from the initialize result and from each context change', () => {
  expect(hostTheme({ id: 1, result: { hostContext: { theme: 'light' } } })).toBe('light')
  expect(
    hostTheme({ method: 'ui/notifications/host-context-changed', params: { theme: 'dark' } }),
  ).toBe('dark')
  // A change that leaves the theme alone, or an unknown one, names none.
  expect(
    hostTheme({ method: 'ui/notifications/host-context-changed', params: { displayMode: 'pip' } }),
  ).toBeNull()
  expect(hostTheme({ id: 1, result: { hostContext: { theme: 'sepia' } } })).toBeNull()
  expect(
    hostTheme({ method: 'ui/notifications/tool-result', params: { theme: 'light' } }),
  ).toBeNull()
})
