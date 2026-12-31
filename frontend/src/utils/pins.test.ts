import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest'
import {
  MAX_RECENTS,
  pinsKey,
  recentsKey,
  parseTargets,
  recordRecent,
  targetKeys,
  togglePin,
  type NavTarget,
} from './pins'

const pinned = () => parseTargets(localStorage.getItem(pinsKey()))
const recents = () => parseTargets(localStorage.getItem(recentsKey()))

beforeEach(() => localStorage.clear())
afterEach(() => vi.restoreAllMocks())

const collection = (id: string): NavTarget => ({
  key: targetKeys.collection(id),
  kind: 'collection',
  label: id,
  to: `/collections/${id}`,
})

describe('pins', () => {
  it('pins in the order added and unpins on a second toggle', () => {
    togglePin(collection('a'))
    togglePin(collection('b'))
    expect(pinned().map((p) => p.label)).toEqual(['a', 'b'])
    togglePin(collection('a'))
    expect(pinned().map((p) => p.label)).toEqual(['b'])
  })

  it('shrugs off a corrupt or hostile store', () => {
    expect(parseTargets('not json')).toEqual([])
    expect(parseTargets('{"a":1}')).toEqual([])
    expect(
      parseTargets(JSON.stringify([{ key: 1 }, collection('ok')])),
    ).toEqual([collection('ok')])
  })

  it('survives storage that throws', () => {
    const blocked = () => {
      throw new Error('blocked')
    }
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(blocked)
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(blocked)
    expect(() => togglePin(collection('a'))).not.toThrow()
    expect(() => recordRecent(collection('a'))).not.toThrow()
  })
})

describe('recents', () => {
  it('moves a reopened item to the front without duplicating it', () => {
    recordRecent(collection('a'))
    recordRecent(collection('b'))
    recordRecent(collection('a'))
    expect(recents().map((r) => r.label)).toEqual(['a', 'b'])
  })

  it('keeps only the most recent few', () => {
    for (let i = 0; i < MAX_RECENTS + 5; i++) recordRecent(collection(`c${i}`))
    const kept = recents()
    expect(kept).toHaveLength(MAX_RECENTS)
    expect(kept[0].label).toBe(`c${MAX_RECENTS + 4}`)
  })
})
