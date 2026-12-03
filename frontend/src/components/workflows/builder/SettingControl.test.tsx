import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { Schema } from '../../../api/schemas'
import type { Setting } from '../../../utils/pluginSettings'
import { SettingControl, type SettingContext } from './SettingControl'

const field = (id: string, name: string, label: string) => ({
  id,
  name,
  label,
  type: 'integer',
  required: false,
  restrictions: {},
  default: null,
  position: 0,
})

const SCHEMAS: Schema[] = [
  {
    id: 'p',
    name: 'recording',
    label: 'Recording',
    description: null,
    parent_id: null,
    display_template: null,
    fields: [field('f0', 'site', 'Site')],
    deleted_at: null,
  },
  {
    id: 's',
    name: 'selection',
    label: 'Selection',
    description: null,
    parent_id: 'p',
    display_template: null,
    fields: [
      field('f1', 'number', 'Number'),
      field('f2', 'channel', 'Channel'),
    ],
    deleted_at: null,
  },
]

const MATCH_ON: Setting = {
  key: 'match_on',
  title: 'Match rows by',
  description: '',
  type: 'array',
  required: false,
  default: undefined,
  hint: { kind: 'field', of: 'schema', many: true },
}

const ctx = (config: Record<string, unknown>): SettingContext => ({
  schema: 'recording',
  config,
  settings: [MATCH_ON],
  schemas: SCHEMAS,
  collections: [],
  takesFiles: false,
})

describe('a setting naming several fields', () => {
  it("offers a box per field of the kind's own, and ticks add to the list", async () => {
    const onChange = vi.fn()
    render(
      <QueryClientProvider client={new QueryClient()}>
        <SettingControl
          setting={MATCH_ON}
          value={['number']}
          onChange={onChange}
          onChangeSome={() => {}}
          ctx={ctx({ schema: 'selection' })}
        />
      </QueryClientProvider>,
    )

    expect(screen.getByRole('checkbox', { name: 'Number' })).toBeChecked()
    // A field of the record above isn't on a selection's own data.
    expect(screen.queryByRole('checkbox', { name: 'Site' })).toBeNull()

    await userEvent.click(screen.getByRole('checkbox', { name: 'Channel' }))
    expect(onChange).toHaveBeenCalledWith(['number', 'channel'])
  })
})

const FIELDS_TO_SET: Setting = {
  key: 'fields',
  title: 'Fields to set',
  description: '',
  type: 'object',
  required: false,
  default: undefined,
  hint: { kind: 'field_values' },
}

function renderSetting(
  setting: Setting,
  value: unknown,
  onChange: (v: unknown) => void,
  schema = 'selection',
) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <SettingControl
        setting={setting}
        value={value}
        onChange={onChange}
        onChangeSome={() => {}}
        ctx={{ ...ctx({}), schema, settings: [setting] }}
      />
    </QueryClientProvider>,
  )
}

describe('fields to set', () => {
  it('chooses fields of the kind by label and sets a value or a copy', async () => {
    const onChange = vi.fn()
    renderSetting(FIELDS_TO_SET, { number: '3' }, onChange)

    expect(screen.getByRole('combobox', { name: 'Field' })).toHaveValue(
      'number',
    )
    await userEvent.selectOptions(
      screen.getByRole('combobox', { name: 'Add a field to set' }),
      'Channel',
    )
    expect(onChange).toHaveBeenLastCalledWith({ number: '3', channel: '' })

    await userEvent.selectOptions(
      screen.getByRole('combobox', { name: 'How Number is set' }),
      'copied from',
    )
    expect(onChange).toHaveBeenLastCalledWith({ number: { from_field: '' } })
  })

  it('offers no free text before the kind of record is chosen', () => {
    renderSetting(FIELDS_TO_SET, {}, () => {}, '')
    expect(screen.queryByRole('textbox')).toBeNull()
    expect(
      screen.getByRole('option', {
        name: 'Choose what the workflow runs on first',
      }),
    ).toBeInTheDocument()
  })
})

describe('a setting naming one field', () => {
  it('is a disabled choice, not a text box, until there is a kind', () => {
    const one: Setting = {
      ...MATCH_ON,
      type: 'string',
      hint: { kind: 'field' },
    }
    renderSetting(one, null, () => {}, '')
    expect(screen.queryByRole('textbox')).toBeNull()
    expect(screen.getByRole('combobox')).toBeDisabled()
  })
})

describe('a pattern', () => {
  it('is typed in its own box, not behind Advanced', async () => {
    const onChange = vi.fn()
    const pattern: Setting = {
      ...MATCH_ON,
      key: 'pattern',
      title: 'Pattern',
      type: 'string',
      hint: { kind: 'pattern' },
    }
    renderSetting(pattern, 'sel_', onChange)
    const box = screen.getByRole('textbox', { name: 'Pattern' })
    expect(box).toBeVisible()
    expect(screen.queryByText(/Advanced/)).toBeNull()
    await userEvent.type(box, '1')
    expect(onChange).toHaveBeenLastCalledWith('sel_1')
  })
})
