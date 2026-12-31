import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { Schema } from '../../../api/schemas'
import { TableEditor } from './TableEditor'

const schema = {
  id: 's',
  name: 'selection',
  label: 'Selection',
  fields: [
    { name: 'number', label: 'Number', dtype: 'integer' },
    { name: 'note', label: 'Note', dtype: 'string' },
  ],
} as unknown as Schema

function renderIt(config: Record<string, unknown>, tested?: string[]) {
  const onChange = vi.fn()
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TableEditor
        config={config}
        schema={schema}
        schemas={[schema]}
        tested={tested}
        onChange={onChange}
      />
    </QueryClientProvider>,
  )
  return onChange
}

describe('TableEditor', () => {
  it('marks a column optional and a field as the key, in the settings', async () => {
    const user = userEvent.setup()
    const onChange = renderIt({
      columns: { No: 'number', Remark: 'note' },
    })
    await user.click(
      screen.getByRole('checkbox', { name: 'Remark is optional' }),
    )
    expect(onChange).toHaveBeenLastCalledWith({
      columns: { No: 'number', Remark: 'note' },
      match_on: [],
      optional_columns: ['Remark'],
    })
    await user.click(screen.getByRole('checkbox', { name: 'No is the key' }))
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ match_on: ['number'] }),
    )
  })

  it('sends a column nowhere by choosing Not saved', async () => {
    const user = userEvent.setup()
    const onChange = renderIt({
      columns: { No: 'number', Remark: 'note' },
    })
    await user.selectOptions(screen.getByLabelText('Field for Remark'), '')
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ columns: { No: 'number' } }),
    )
  })
})

describe('suggest', () => {
  it('pre-fills the obvious matches', async () => {
    const { suggest } = await import('./TableEditor')
    const choices = ['Y', 'M', 'N']
    expect(suggest('yes', choices)).toBe('Y')
    expect(suggest(' y ', choices)).toBe('Y')
    expect(suggest('maybe', choices)).toBe('M')
    expect(suggest('N ', choices)).toBe('N')
    expect(suggest('banana', choices)).toBeNull()
  })
})

describe('the columns listed', () => {
  it('are those of the last test, each to the field of its name', async () => {
    const onChange = renderIt({}, ['number', 'spare'])
    expect(screen.queryByLabelText('Sample file')).toBeNull()
    expect(screen.getByLabelText('Field for number')).toHaveValue('number')
    await userEvent.selectOptions(
      screen.getByLabelText('Field for spare'),
      'note',
    )
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ columns: { number: 'number', spare: 'note' } }),
    )
  })

  it('takes one by name before any test', async () => {
    const onChange = renderIt({})
    await userEvent.type(
      screen.getByRole('textbox', { name: 'Column name' }),
      'Count{Enter}',
    )
    expect(screen.getByText('Count')).toBeTruthy()
    expect(onChange).not.toHaveBeenCalled()
  })
})
