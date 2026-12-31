import { describe, it, expect, vi } from 'vitest'
import {
  parseVisits,
  recordVisit,
  topCollections,
  visitsKey,
} from './collectionVisits'

describe('collection visits', () => {
  it('counts visits and remembers when', () => {
    vi.useFakeTimers({ now: 10 })
    recordVisit('a')
    vi.setSystemTime(20)
    recordVisit('a')
    vi.useRealTimers()
    expect(parseVisits(localStorage.getItem(visitsKey()))).toEqual({
      a: { count: 2, last: 20 },
    })
  })

  it('shrugs off a corrupt or hostile store', () => {
    expect(parseVisits('not json')).toEqual({})
    expect(parseVisits('[1,2]')).toEqual({})
    expect(
      parseVisits(
        JSON.stringify({ a: { count: 'x' }, b: { count: 1, last: 2 } }),
      ),
    ).toEqual({ b: { count: 1, last: 2 } })
    expect(visitsKey()).toBe('civex.collectionVisits')
  })

  it('ranks by visits, then recency, then fills with the rest in order', () => {
    const visits = {
      a: { count: 1, last: 50 },
      b: { count: 5, last: 10 },
      c: { count: 1, last: 90 },
      gone: { count: 99, last: 99 },
    }
    expect(topCollections(visits, ['a', 'b', 'c', 'd', 'e'], 4)).toEqual([
      'b',
      'c',
      'a',
      'd',
    ])
    // a deleted collection's history is ignored
    expect(topCollections(visits, ['a'], 5)).toEqual(['a'])
  })

  it('starts from the given order when nothing has been visited', () => {
    expect(topCollections({}, ['x', 'y', 'z'], 2)).toEqual(['x', 'y'])
  })
})
