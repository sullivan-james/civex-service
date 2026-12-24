import { expect, it } from 'vitest'
import { query, url } from './client'

it('writes what is asked and leaves out what is not', () => {
  expect(query({})).toBe('')
  expect(query({ a: undefined, b: null, c: false, d: '', e: [] })).toBe('')
  expect(query({ a: 0, b: true, c: ['x', 'y'], d: { f: 1 } })).toBe(
    '?a=0&b=true&c=x&c=y&d=%7B%22f%22%3A1%7D',
  )
})

it('escapes what is put in an address, keeping folders', () => {
  expect(url`/records/${'a/b'}/files`).toBe('/records/a%2Fb/files')
  expect(url`/scripts/${['a b', 'c.py']}`).toBe('/scripts/a%20b/c.py')
  expect(url`/plain`).toBe('/plain')
})
