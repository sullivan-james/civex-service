import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { Schema } from '../../../api/schemas'
import type { Setting } from '../../../utils/pluginSettings'
import { SettingControl } from './SettingControl'
import { renderIn } from '../../../test/render'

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

const ctx = (config: Record<string, unknown>) => ({
  schema: 'recording',
  config,
  settings: [MATCH_ON],
  schemas: SCHEMAS,
  collections: [],
})

describe('a setting naming several fields', () => {
  it("offers a box per field of the kind's own, and ticks add to the list", async () => {
    const onChange = vi.fn()
    renderIn(
      <SettingControl
        setting={MATCH_ON}
        value={['number']}
        onChange={onChange}
        onChangeSome={() => {}}
        ctx={ctx({ schema: 'selection' })}
      />,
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
  return renderIn(
    <SettingControl
      setting={setting}
      value={value}
      onChange={onChange}
      onChangeSome={() => {}}
      ctx={{ ...ctx({}), schema, settings: [setting] }}
    />,
  )
}

describe('fields to set', () => {
  it('chooses fields of the kind by label and sets a value', async () => {
    const onChange = vi.fn()
    renderSetting(FIELDS_TO_SET, { number: '3' }, onChange)

    expect(screen.getByLabelText('Number value')).toHaveValue('3')
    await userEvent.selectOptions(
      screen.getByRole('combobox', { name: 'Add a field to set' }),
      'Channel',
    )
    expect(onChange).toHaveBeenLastCalledWith({ number: '3', channel: '' })

    await userEvent.click(
      screen.getByRole('button', { name: 'Don’t set Number' }),
    )
    expect(onChange).toHaveBeenLastCalledWith({})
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

describe('a setting typed by hand', () => {
  const setting = (type: string): Setting => ({
    key: 'x',
    title: 'X',
    description: '',
    type,
    required: false,
    default: undefined,
    hint: {},
  })
  function Host({ type, said }: { type: string; said: (v: unknown) => void }) {
    const [value, setValue] = useState<unknown>(null)
    return (
      <SettingControl
        setting={setting(type)}
        value={value}
        onChange={(v) => {
          said(v)
          setValue(v)
        }}
        onChangeSome={() => {}}
        ctx={{ ...ctx({}), settings: [setting(type)] }}
      />
    )
  }

  it('takes a list with its commas as they are typed', async () => {
    const said = vi.fn()
    renderIn(<Host type="array" said={said} />)
    const box = screen.getByRole('textbox')
    await userEvent.type(box, 'one, two')
    expect(box).toHaveValue('one, two')
    expect(said).toHaveBeenLastCalledWith(['one', 'two'])
  })
})
