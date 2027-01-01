// Entry of the dashboard widget bundle (vite.widgets.config.ts → /widgets.js):
// the <qv-*> tags an agent may use in dashboard HTML. Runs inside the
// sandboxed dashboard frame, never in the app. See docs/user_guide/dashboard_authoring.md.

import { fileHost } from './core/dashboard/fileHost'
import {
  MAX_LIMIT,
  MAX_SUGGESTIONS,
  parseFieldsAttr,
  parseOrderByAttr,
} from './core/dashboard/widgetChannel'
import { Coverage } from './core/widgets/Coverage'
import { ParamSelect } from './core/widgets/ParamSelect'
import { SelectView } from './core/widgets/SelectView'
import { setLocalHost } from './core/widgets/frameChannel'
import { defineWidget } from './core/widgets/mount'

// The tag's `limit`; undefined, so the widget's default, when missing or out of range.
function limitAttr(host: HTMLElement, max: number): number | undefined {
  const limit = Number(host.getAttribute('limit'))
  return Number.isInteger(limit) && limit >= 1 && limit <= max ? limit : undefined
}

setLocalHost(fileHost())

defineWidget(
  'qv-param',
  (host) => (
    <ParamSelect
      name={host.getAttribute('name') ?? ''}
      multiline={host.hasAttribute('multiline')}
      limit={limitAttr(host, MAX_SUGGESTIONS)}
    />
  ),
  'inline-block',
)

defineWidget('qv-select-view', (host) => {
  const templates: Record<string, string> = {}
  for (const t of host.querySelectorAll<HTMLTemplateElement>(':scope > template[column]')) {
    templates[t.getAttribute('column')!] = t.innerHTML
  }
  return (
    <SelectView
      query={host.getAttribute('query') ?? ''}
      limit={limitAttr(host, MAX_LIMIT)}
      orderBy={parseOrderByAttr(host.getAttribute('order-by'))}
      fields={parseFieldsAttr(host.getAttribute('fields'))}
      templates={templates}
    />
  )
})

// shortcut: attributes are read when the tag is attached, re-attach it to change them
defineWidget('qv-coverage', (host) => (
  <Coverage
    value={host.getAttribute('value')}
    total={host.getAttribute('total')}
    query={host.getAttribute('query')}
    valueColumn={host.getAttribute('value-column')}
    totalColumn={host.getAttribute('total-column')}
    emptyText={host.getAttribute('empty-text') ?? 'no values'}
    color={host.getAttribute('color')}
  />
))
