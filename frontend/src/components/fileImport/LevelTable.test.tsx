import { useState } from 'react'
import { beforeEach, expect, it, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { Given } from '../../api/fileImports'
import { recordsApi } from '../../api/records'
import type { Schema } from '../../api/schemas'
import { LevelTable } from './LevelTable'

beforeEach(() => {
  vi.spyOn(recordsApi, 'list').mockResolvedValue({
    items: [],
    total: 0,
  } as unknown as Awaited<ReturnType<typeof recordsApi.list>>)
})

const SCHEMA = {
  id: 'e',
  name: 'encounter',
  label: null,
  parent_id: null,
  fields: ['name', 'location'].map((name) => ({
    id: name,
    name,
    type: 'string',
    required: true,
    label: null,
    restrictions: {},
  })),
} as unknown as Schema

function Host({ onGiven }: { onGiven: (g: Given) => void }) {
  const [given, setGiven] = useState<Given>({})
  return (
    <QueryClientProvider client={new QueryClient()}>
      <LevelTable
        level={{
          kind: 'encounter',
          new: 2,
          there: 0,
          needs: ['location'],
          records: ['s125', 's167'].map((name) => ({
            key: name,
            name,
            inside: '',
            record_id: null,
          })),
        }}
        schema={SCHEMA}
        collection="sea"
        names={new Map()}
        given={given}
        onGiven={(g) => {
          setGiven(g)
          onGiven(g)
        }}
      />
    </QueryClientProvider>
  )
}

it('sets what new records need for all of them', async () => {
  const onGiven = vi.fn()
  const user = userEvent.setup()
  render(<Host onGiven={onGiven} />)
  expect(screen.getByText('Needs Location')).toBeInTheDocument()

  const set = async (value: string) => {
    const dialog = within(screen.getByRole('dialog'))
    await user.type(dialog.getByRole('textbox'), value)
    await user.click(dialog.getByRole('button', { name: 'Set' }))
  }
  await user.click(screen.getByRole('button', { name: 'Set values for all' }))
  await set('Hawaii')
  expect(onGiven).toHaveBeenLastCalledWith({
    encounter: { '': { values: { location: 'Hawaii' } } },
  })
  expect(screen.queryByText('Needs Location')).toBeNull()
})

it('sets it for the ticked ones, and says which still need it', async () => {
  const onGiven = vi.fn()
  const user = userEvent.setup()
  render(<Host onGiven={onGiven} />)
  await user.click(screen.getAllByRole('checkbox')[1])
  await user.click(screen.getByRole('button', { name: 'Set values for 1' }))
  const dialog = within(screen.getByRole('dialog'))
  await user.type(dialog.getByRole('textbox'), 'Kauai')
  await user.click(dialog.getByRole('button', { name: 'Set' }))
  expect(onGiven).toHaveBeenLastCalledWith({
    encounter: { s125: { values: { location: 'Kauai' } } },
  })
  expect(screen.getAllByText('New, needs Location')).toHaveLength(1)
})
