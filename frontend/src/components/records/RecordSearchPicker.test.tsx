import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {
  MultiRecordSearchPicker,
  RecordSearchPicker,
} from './RecordSearchPicker'
import { json, onFetch } from '../../test/server'

const record = (id: string, name: string) => ({
  id,
  dataset_id: 'd',
  schema_name: 'patient',
  parent_record_id: null,
  data: {},
  natural_name: name,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  deleted_at: null,
  reference_labels: null,
})

const ADA = 'aaaaaaaa-0000-0000-0000-000000000000'
const BEN = 'bbbbbbbb-0000-0000-0000-000000000000'

let broken: boolean
beforeEach(() => {
  broken = false
  onFetch((url) => {
    if (url.pathname === '/api/records')
      return broken
        ? json({ detail: 'The database is busy.' }, 500)
        : json([record(ADA, 'Ada'), record(BEN, 'Ben')])
    return url.pathname.endsWith(BEN)
      ? json(record(BEN, 'Ben'))
      : json(record(ADA, 'Ada'))
  })
})

afterEach(() => vi.unstubAllGlobals())

describe('RecordSearchPicker', () => {
  it('picks with the arrow keys and Enter, and Enter alone picks nothing', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    render(
      <RecordSearchPicker
        schemaName="patient"
        value={undefined}
        onChange={onChange}
        aria-label="Patient"
      />,
    )
    const box = screen.getByRole('combobox', { name: 'Patient' })
    await user.click(box)
    await screen.findByRole('option', { name: /Ada/ })

    await user.keyboard('{Enter}')
    expect(onChange).not.toHaveBeenCalled()

    await user.keyboard('{ArrowDown}{ArrowDown}')
    const ben = screen.getByRole('option', { name: /Ben/ })
    expect(ben).toHaveAttribute('aria-selected', 'true')
    expect(box).toHaveAttribute('aria-activedescendant', ben.id)
    await user.keyboard('{Enter}')
    expect(onChange).toHaveBeenLastCalledWith(BEN)
  })

  it('closes the list on Escape and opens it again with Down', async () => {
    const user = userEvent.setup()
    render(
      <RecordSearchPicker
        schemaName="patient"
        value={undefined}
        onChange={() => {}}
        aria-label="Patient"
      />,
    )
    await user.click(screen.getByRole('combobox', { name: 'Patient' }))
    await screen.findByRole('option', { name: /Ada/ })
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('option')).toBeNull()
    await user.keyboard('{ArrowDown}')
    expect(screen.getByRole('option', { name: /Ada/ })).toBeInTheDocument()
  })

  it('says a search failed, not that no records were found', async () => {
    broken = true
    const user = userEvent.setup()
    render(
      <RecordSearchPicker
        schemaName="patient"
        value={undefined}
        onChange={() => {}}
        aria-label="Patient"
      />,
    )
    await user.click(screen.getByRole('combobox', { name: 'Patient' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "Couldn't search records.",
    )
    expect(screen.queryByText('No records found')).toBeNull()
  })

  it('clears the value from the keyboard and goes back to the box', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    render(
      <RecordSearchPicker
        schemaName="patient"
        value={ADA}
        onChange={onChange}
        aria-label="Patient"
      />,
    )
    const clear = screen.getByRole('button', { name: 'Clear selection' })
    clear.focus()
    await user.keyboard('{Enter}')
    expect(onChange).toHaveBeenLastCalledWith(undefined)
    expect(screen.getByRole('combobox', { name: 'Patient' })).toHaveFocus()
  })
})

describe('MultiRecordSearchPicker', () => {
  it('names the record each Remove button removes', async () => {
    render(
      <MultiRecordSearchPicker
        schemaName="patient"
        value={[ADA, BEN]}
        onChange={() => {}}
        aria-label="Patients"
      />,
    )
    expect(
      await screen.findByRole('button', { name: 'Remove Ada' }),
    ).toBeInTheDocument()
    expect(
      await screen.findByRole('button', { name: 'Remove Ben' }),
    ).toBeInTheDocument()
  })
})
