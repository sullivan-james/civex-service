import { describe, it, expect, vi } from 'vitest'
import { act, render, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { schemasApi } from '../../api/schemas'
import type { Field } from '../../api/schemas'
import { FromFilenameFill } from './FromFilenameFill'

const start = {
  id: 'start',
  name: 'start',
  type: 'datetime',
  restrictions: {
    from_filename: { field: 'audio', pattern: 'YYYYMMDD-HHmmSS' },
  },
} as unknown as Field

type Set = (f: (p: Record<string, unknown>) => Record<string, unknown>) => void
const control: { set?: Set } = {}

function Form({ initial }: { initial: Record<string, unknown> }) {
  const [values, setValues] = useState(initial)
  useEffect(() => {
    control.set = setValues
  }, [])
  return (
    <>
      <output data-testid="start">{String(values.start ?? '')}</output>
      <FromFilenameFill
        field={start}
        values={values}
        onFill={(v) => setValues((p) => ({ ...p, start: v }))}
      />
    </>
  )
}

describe('a field filled from the attached file name', () => {
  it('is filled in the field, follows a new file, and stops once typed over', async () => {
    vi.spyOn(schemasApi, 'previewFromFilename').mockImplementation(
      async ({ filename }) =>
        ({ value: filename.slice(0, 8), error: null, problems: [] }) as never,
    )
    const { getByTestId } = render(
      <QueryClientProvider client={new QueryClient()}>
        <Form initial={{ audio: { filename: '20210218-080000.wav' } }} />
      </QueryClientProvider>,
    )
    await waitFor(() =>
      expect(getByTestId('start').textContent).toBe('20210218'),
    )
    const set = control.set!
    act(() =>
      set((p) => ({ ...p, audio: { filename: '20220101-000000.wav' } })),
    )
    await waitFor(() =>
      expect(getByTestId('start').textContent).toBe('20220101'),
    )
    act(() => set((p) => ({ ...p, start: 'typed' })))
    act(() =>
      set((p) => ({ ...p, audio: { filename: '20230101-000000.wav' } })),
    )
    await new Promise((r) => setTimeout(r, 500))
    expect(getByTestId('start').textContent).toBe('typed')
  })
})
