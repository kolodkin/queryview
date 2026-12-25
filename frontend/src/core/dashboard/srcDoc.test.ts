import { describe, expect, test } from 'vitest'
import { buildSrcDoc, type QvTheme, withoutFailed } from './srcDoc'

describe('buildSrcDoc', () => {
  test('exposes results and params before the HTML', () => {
    const params = [{ name: 't', kind: 'value' as const, options: ['a'], value: 'a' }]
    const doc = buildSrcDoc('<h1>hi</h1>', { q: { n: [1, 2] } }, params)
    expect(doc.startsWith('<script>window.queries = {"q":{"n":[1,2]}};')).toBe(true)
    expect(doc).toContain(
      'window.params = [{"name":"t","kind":"value","options":["a"],"value":"a"}];',
    )
    expect(doc).toContain('window.setParams = function')
    expect(doc.endsWith('</style>\n<h1>hi</h1>')).toBe(true)
  })

  test('the prologue marks the page while a re-run is in flight', () => {
    const doc = buildSrcDoc('', {})
    expect(doc).toContain("toggleAttribute('data-qv-loading', !!d.on)")
    expect(doc).toContain('html[data-qv-loading]::before')
    // Stale blocks dim, in a layer declared first so the page's own CSS wins.
    expect(doc).toContain('@layer qv-loading{html[data-qv-loading] ')
    expect(doc).toContain('{opacity:.5;')
  })

  test('the prologue is valid JavaScript', () => {
    const doc = buildSrcDoc('', {})
    const js = doc.slice(doc.indexOf('<script>') + 8, doc.indexOf('</script>'))
    expect(() => new Function(js)).not.toThrow()
  })

  test('the prologue answers a snapshot request with its own serialized document', () => {
    const doc = buildSrcDoc('', {})
    expect(doc).toContain("d.type === 'qv-snapshot'")
    expect(doc).toContain('getHTML(')
    expect(doc).toContain('adoptedStyleSheets')
    expect(doc).toContain('data-qv-snapshotting')
    expect(doc).toContain("type: 'qv-snapshot-result'")
    // A widget mid-query has no rows yet: the snapshot is refused, not taken empty.
    expect(doc).toContain('[data-qv-busy]')
    expect(doc).toContain('The dashboard is still loading')
    expect(doc).toContain("':not(:defined)'") // a qv-* tag the bundle has not upgraded yet
    expect(doc).toContain("i.type === 'password'") // never written to the file
  })

  // req: dashboard, run, queries, escaped
  test('escapes < in result data so it cannot close the prologue script', () => {
    const doc = buildSrcDoc('', { q: { s: ['</script><img onerror=x>'] } })
    expect(doc).not.toContain('</script><img')
    expect(doc).toContain('\\u003c/script>\\u003cimg')
  })

  test('writes the theme as :root variables ahead of the prologue', () => {
    const doc = buildSrcDoc('', {}, [], { accent: '#faff69', 'accent-ink': 'black' })
    expect(
      doc.startsWith('<style>:root{--qv-accent:#faff69;--qv-accent-ink:black;}</style>\n<script>'),
    ).toBe(true)
    expect(buildSrcDoc('', {})).toMatch(/^<script>/)
  })

  test('drops theme keys and values that could leave the style block', () => {
    const bad = { accent: 'red;}</style>', 'x:0}</style>': 'red' } as QvTheme
    expect(buildSrcDoc('', {}, [], bad)).toMatch(/^<script>/)
  })

  // req: dashboard, widget, only when used
  test('loads the widget bundle only for dashboards that use a tag', () => {
    expect(buildSrcDoc('<qv-param name="r"></qv-param>', {})).toContain(
      '<script defer src="/widgets.js"></script>',
    )
    expect(buildSrcDoc('<canvas></canvas>', {})).not.toContain('widgets.js')
  })

  // req: dashboard, status, queries, prologue
  test("exposes a federated run's statuses as window.queryStatus and window.connections", () => {
    const status = {
      queryStatus: { a: { status: 'skipped' as const } },
      connections: [{ name: 'northwind', status: 'skipped' }],
    }
    const doc = buildSrcDoc('', {}, [], {}, status)
    expect(doc).toContain('window.queryStatus = {"a":{"status":"skipped"}};')
    expect(doc).toContain('window.connections = [{"name":"northwind","status":"skipped"}];')
    expect(buildSrcDoc('', {})).toContain('window.queryStatus = {};\nwindow.connections = [];')
  })

  test('a failed or skipped query keeps no earlier rows', () => {
    const rows = { v: [1] }
    const status = {
      ok: { status: 'ok' as const },
      down: { status: 'failed' as const },
      off: { status: 'skipped' as const },
    }
    // `unread`: the run stopped before it, so what the page shows stays.
    expect(withoutFailed({ ok: rows, down: rows, off: rows, unread: rows }, status)).toEqual({
      ok: rows,
      unread: rows,
    })
  })
})
