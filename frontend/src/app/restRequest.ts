// An endpoint's parameter form as the request line QueryView runs, and as URL
// parameters (docs/specs/explorer.md, "REST requests").

export type RestParam = {
  name: string
  in: 'path' | 'query'
  type: string
  required: boolean
  // The values allowed, when the schema lists them.
  options: string[] | null
  // A list: its values sent as repeated parameters, or joined by commas.
  many: 'repeat' | 'comma' | null
}

export type RestValues = [name: string, value: string][]

const URL_PREFIX = 'p.'

// A name keeps the characters APIs use bare (`$top`, `filter[region]`).
const encodeName = (name: string) => name.replace(/[^\w.$[\]-]/gu, encodeURIComponent)

// `query` is the endpoint's own line, its `{name}`s and paging variables in place.
export function buildRequest(query: string, params: RestParam[], values: RestValues): string {
  const cut = query.indexOf('?')
  let path = cut < 0 ? query : query.slice(0, cut)
  let fixed = cut < 0 ? '' : query.slice(cut + 1)
  const added: string[] = []
  for (const [name, value] of values) {
    if (!name.trim() || !value.trim()) continue
    const param = params.find((p) => p.name === name)
    if (param?.in === 'path') {
      const fill = (text: string) => text.replaceAll(`{${name}}`, () => encodeURIComponent(value))
      path = fill(path)
      fixed = fill(fixed)
      continue
    }
    const items = param?.many ? value.split(',').map((v) => v.trim()) : [value]
    const sent = items.filter(Boolean).map(encodeURIComponent)
    // The commas between values stay bare: an encoded one is part of a value.
    for (const v of param?.many === 'comma' ? [sent.join(',')] : sent)
      added.push(`${encodeName(name.trim())}=${v}`)
  }
  const all = [...added, ...(fixed ? [fixed] : [])].join('&')
  return all ? `${path}?${all}` : path
}

// The required parameters still without a value.
export function missing(params: RestParam[], values: RestValues): string[] {
  const filled = new Set(values.filter(([, v]) => v.trim()).map(([name]) => name))
  return params.filter((p) => p.required && !filled.has(p.name)).map((p) => p.name)
}

export function valuesToUrl(values: RestValues): [string, string][] {
  return values.filter(([n, v]) => n.trim() && v.trim()).map(([n, v]) => [URL_PREFIX + n, v])
}

export function valuesFromUrl(search: string): RestValues {
  return [...new URLSearchParams(search)]
    .filter(([key]) => key.startsWith(URL_PREFIX))
    .map(([key, v]) => [key.slice(URL_PREFIX.length), v])
}
