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

function renderIt(config: Record<string, unknown>) {
  const onChange = vi.fn()
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TableEditor
        config={config}
        schema={schema}
        schemas={[schema]}
        recordKind=""
        parts={{ split: false, fields: true }}
        content=""
        scripts={{}}
        index={0}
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
      field_mapping: { No: 'number', Remark: 'note' },
    })
    await user.click(
      screen.getByRole('checkbox', { name: 'Remark is optional' }),
    )
    expect(onChange).toHaveBeenLastCalledWith({
      field_mapping: { No: 'number', Remark: 'note' },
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
      field_mapping: { No: 'number', Remark: 'note' },
    })
    await user.selectOptions(screen.getByLabelText('Field for Remark'), '')
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ field_mapping: { No: 'number' } }),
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

describe('TableEditor with no sample file', () => {
  function renderSplit(config: Record<string, unknown>) {
    const onChange = vi.fn()
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TableEditor
          config={config}
          schema={schema}
          schemas={[schema]}
          recordKind=""
          parts={{ split: true, fields: true }}
          content=""
          scripts={{}}
          index={0}
          onChange={onChange}
        />
      </QueryClientProvider>,
    )
    return onChange
  }

  it('offers the separators, found from the file until one is ticked', async () => {
    const onChange = renderSplit({})
    expect(screen.getByText('Separators: found from the file')).toBeTruthy()
    await userEvent.click(screen.getByRole('checkbox', { name: 'Tab' }))
    expect(onChange).toHaveBeenLastCalledWith({ delimiters: ['\t'] })
  })

  it('goes back to finding them when the last is unticked', async () => {
    const onChange = renderSplit({ delimiters: [';'] })
    await userEvent.click(screen.getByRole('checkbox', { name: 'Semicolon' }))
    expect(onChange).toHaveBeenLastCalledWith({ delimiters: undefined })
  })

  it('takes a column by name and sends it to a field', async () => {
    const onChange = renderSplit({})
    await userEvent.type(
      screen.getByRole('textbox', { name: 'Column name' }),
      'Count{Enter}',
    )
    expect(screen.getByText('Count')).toBeTruthy()
    expect(onChange).not.toHaveBeenCalled()
  })
})
