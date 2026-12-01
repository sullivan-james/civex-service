// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

const state = vi.hoisted(() => ({ canWrite: true }))

vi.mock('../../hooks/useFeatures', () => ({ useHasFeature: () => () => true }))
vi.mock('../../hooks/useMe', () => ({
  useAccount: () => ({
    name: 'ann',
    kind: 'user',
    manage_url: '/alice/study/people',
  }),
  usePermissions: () => ({
    can: () => state.canWrite,
    why: () => 'You can only read this collection.',
  }),
}))

import { WhoCanEdit } from './WhoCanEdit'

afterEach(cleanup)

describe('WhoCanEdit', () => {
  it("links to the host's people page, narrowed to the collection", () => {
    render(<WhoCanEdit collectionId="c1" />)
    const link = screen.getByRole('link', { name: /Who can edit/ })
    const url = new URL(link.getAttribute('href')!)
    expect(url.pathname + url.search).toBe('/alice/study/people?collection=c1')
  })

  it('says view only to someone who cannot change it', () => {
    state.canWrite = false
    render(<WhoCanEdit collectionId="c1" />)
    expect(screen.getByRole('link', { name: /View only/ })).toBeTruthy()
  })
})
