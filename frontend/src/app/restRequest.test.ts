import { expect, it } from 'vitest'

import { buildRequest, missing, valuesFromUrl, valuesToUrl, type RestParam } from './restRequest'

const param = (name: string, more: Partial<RestParam> = {}): RestParam => ({
  name,
  in: 'query',
  type: 'string',
  required: false,
  options: null,
  many: null,
  ...more,
})
const search = param('search')
const id = param('id', { in: 'path', required: true })

// req: explorer, rest, request
it('builds the request line from the filled values', () => {
  expect(buildRequest('GET /a/?limit=$limit', [search], [['search', 'a&b;é']])).toBe(
    'GET /a/?search=a%26b%3B%C3%A9&limit=$limit',
  )
  expect(buildRequest('GET /a/{id}/', [id], [['id', 'x/y']])).toBe('GET /a/x%2Fy/')
  expect(buildRequest('GET /a/{id}?in={id}', [id], [['id', '$&']])).toBe('GET /a/%24%26?in=%24%26')
  expect(buildRequest('GET /a', [search], [['search', '$limit']])).toBe('GET /a?search=%24limit')
  expect(buildRequest('GET /a?page=$page', [search], [['search', ' ']])).toBe('GET /a?page=$page')
  expect(buildRequest('GET /a?q=x?y', [], [])).toBe('GET /a?q=x?y')
  expect(buildRequest('GET /a', [], [])).toBe('GET /a')
})

// req: explorer, rest, request
it('keeps the characters names use, and encodes what would end one', () => {
  const values: [string, string][] = [
    ['$top', '10'],
    ['f[x]', '1'],
    ['a&b;c', '2'],
  ]
  expect(buildRequest('GET /a', [], values)).toBe('GET /a?$top=10&f[x]=1&a%26b%3Bc=2')
})

// req: explorer, rest, request, list
it('sends a list repeated or joined', () => {
  const tag = (many: 'repeat' | 'comma') => [param('tag', { many })]
  expect(buildRequest('GET /a', tag('repeat'), [['tag', 'x, y']])).toBe('GET /a?tag=x&tag=y')
  expect(buildRequest('GET /a', tag('comma'), [['tag', 'x, y&z']])).toBe('GET /a?tag=x,y%26z')
})

it('names the required parameters without a value', () => {
  expect(missing([id, search], [['id', ' ']])).toEqual(['id'])
  expect(missing([id, search], [['id', '7']])).toEqual([])
})

// req: explorer, rest, link, url
it('round-trips through the URL, a repeated name included', () => {
  const values: [string, string][] = [
    ['q', 'a&b'],
    ['q', 'é'],
  ]
  const url = new URLSearchParams([['table', '/a'], ...valuesToUrl([...values, ['blank', '']])])
  expect(url.get('p.blank')).toBeNull()
  expect(valuesFromUrl(`?${url}`)).toEqual(values)
})
