import { useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'
import type { PathPart } from '../../api/fileImports'
import type { Schema } from '../../api/schemas'
import { NameRows } from './NameRows'
import { EMPTY, type Plan } from './plan'

const clip = { name: 'clip', label: null, fields: [] } as unknown as Schema
const part = {
  name: 'the number after dive',
  files: 2,
  readings: [
    { rule: { field: 'dive', dtype: 'integer', patterns: [] }, examples: [1] },
  ],
} as unknown as PathPart

let last: Plan
function Host() {
  const [plan, setPlan] = useState<Plan>({
    ...EMPTY,
    names: {
      clip: [
        {
          field: 'dive',
          dtype: 'integer',
          patterns: [],
          create: true,
          where: part.name,
        },
      ],
    },
  })
  return (
    <NameRows
      kind="clip"
      parts={[part]}
      read={undefined}
      plan={plan}
      schemas={[clip]}
      onPlan={(next) => {
        last = next
        setPlan(next)
      }}
    />
  )
}

it('lets a new field’s name be typed with spaces in it', async () => {
  const user = userEvent.setup()
  render(<Host />)
  const name = screen.getByLabelText('Name of the new field')
  await user.clear(name)
  await user.type(name, 'dive number')
  expect(name).toHaveValue('dive number')
  expect(last.names?.clip[0].field).toBe('dive_number')
  await user.tab()
  expect(name).toHaveValue('dive_number')
})
