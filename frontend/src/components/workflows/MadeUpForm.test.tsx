import { describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ThemeProvider } from '../../hooks/useTheme'
import { SampleBar, SampleProvider } from './Sample'

const tryMany = vi.hoisted(() => vi.fn())
vi.mock('../../api/workflows', async (original) => ({
  ...(await original<typeof import('../../api/workflows')>()),
  workflowsApi: { sources: vi.fn().mockResolvedValue([]), tryMany },
}))
vi.mock('../../api/records', async (original) => ({
  ...(await original<typeof import('../../api/records')>()),
  recordsApi: {
    listAll: vi.fn(async () => ({ items: [], total: 0 })),
    get: vi.fn(async () => {
      throw new Error('not asked for a made-up record')
    }),
  },
}))
vi.mock('../../hooks/useFeatures', () => ({
  useFeatures: () => new Set(['local_workflows']),
  useHasFeature: () => () => true,
}))
const study = {
  id: 'c1',
  name: 'study',
  description: null,
  timezone: null,
  record_count: 3,
  deleted_at: null,
  scope: 'local',
}
vi.mock('../../hooks/useCollections', () => ({
  useCollections: () => ({ data: [study] }),
  useCollection: () => ({ data: study }),
}))
vi.mock('../../hooks/useSchemas', () => ({
  useSchemas: () => ({
    data: [
      {
        id: 's1',
        name: 'sel',
        label: 'Selection',
        parent_id: null,
        fields: [
          {
            id: 'f1',
            name: 'title',
            label: 'Title',
            type: 'string',
            required: false,
            restrictions: null,
            default: null,
            position: 0,
          },
        ],
      },
    ],
  }),
}))

describe('testing on a made-up record', () => {
  it('makes one up in the record form and tests on it, keeping nothing', async () => {
    window.matchMedia ??= ((q: string) => ({
      matches: false,
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    })) as unknown as typeof window.matchMedia
    localStorage.clear()
    tryMany.mockReset()
    tryMany.mockImplementation(
      async (_c, _ids, _f, _n, _s, _step, made: { id: string }) => ({
        sampled: false,
        trials: [
          {
            record_id: made.id,
            name: null,
            problem: null,
            made_up: true,
            result: {
              ok: true,
              would_start: {},
              error: null,
              log: null,
              steps: [],
              changes: [
                {
                  record_id: made.id,
                  schema_name: 'sel',
                  name: null,
                  action: 'updated',
                  fields: [{ field: 'title', before: 'a', after: 'b' }],
                },
              ],
            },
          },
        ],
      }),
    )
    const user = userEvent.setup()
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ThemeProvider>
          <MemoryRouter>
            <SampleProvider stem="w" schema="sel" kind="Selection">
              <SampleBar base="/w" content="v1" scripts={{}} />
            </SampleProvider>
          </MemoryRouter>
        </ThemeProvider>
      </QueryClientProvider>,
    )
    await user.click(
      await screen.findByRole('button', { name: 'Sample record' }),
    )
    await user.click(screen.getByRole('menuitem', { name: 'Make one up…' }))
    expect(
      screen.getByText('A made-up Selection · not saved'),
    ).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Test on it' }))
    expect(
      screen.getByRole('button', { name: 'Sample record' }),
    ).toHaveTextContent('A made-up Selection · not saved')
    await user.click(screen.getByRole('button', { name: /^Test$/ }))
    await waitFor(() => expect(tryMany).toHaveBeenCalled())
    const [, ids, , , , , made] = tryMany.mock.calls[0]
    expect(ids).toEqual([])
    expect(made).toMatchObject({
      collection: 'study',
      schema_name: 'sel',
      data: {},
      files: [],
    })
  })
})
