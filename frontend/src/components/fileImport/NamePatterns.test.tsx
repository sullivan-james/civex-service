import { useState } from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'
import type { FieldRule } from '../../api/fileImports'
import type { Schema } from '../../api/schemas'
import { NamePatterns } from './NamePatterns'

const clip = {
  name: 'clip',
  fields: [
    { id: '1', name: 'number', type: 'integer', label: 'Number' },
    { id: '2', name: 'site', type: 'string', label: 'Site' },
  ],
} as unknown as Schema

let last: FieldRule[] = []
function Host() {
  const [rules, setRules] = useState<FieldRule[]>([])
  return (
    <NamePatterns
      schema={clip}
      rules={rules}
      read={{ number: { examples: [1, 2], reads: 40, of: 43 } }}
      onRules={(next) => {
        last = next
        setRules(next)
      }}
    />
  )
}

it('reads the parts of a pattern of one’s own into fields', async () => {
  const user = userEvent.setup()
  render(<Host />)
  await user.click(screen.getByRole('button', { name: 'Write my own pattern' }))
  await user.type(
    screen.getByLabelText('Pattern for file names'),
    'c_{{1}_{{2}_*',
  )
  await user.selectOptions(
    screen.getByLabelText('What part 1 of the name is'),
    'Number',
  )
  await user.selectOptions(
    screen.getByLabelText('What part 2 of the name is'),
    'Site',
  )
  expect(last).toMatchObject([
    { field: 'number', dtype: 'integer', shape: 'c_{1}_{2}_*', part: 0 },
    { field: 'site', dtype: 'string', shape: 'c_{1}_{2}_*', part: 1 },
  ])
  expect(screen.getByText(/3 of 43 names/)).toBeInTheDocument()
  // Unsaid again, the pattern stays to be said otherwise.
  await user.selectOptions(
    screen.getByLabelText('What part 1 of the name is'),
    'Ignore',
  )
  await user.selectOptions(
    screen.getByLabelText('What part 2 of the name is'),
    'Ignore',
  )
  expect(last).toEqual([])
  expect(screen.getByLabelText('Pattern for file names')).toHaveValue(
    'c_{1}_{2}_*',
  )
})

it('drops the field of a part the pattern no longer has', async () => {
  const user = userEvent.setup()
  render(<Host />)
  await user.click(screen.getByRole('button', { name: 'Write my own pattern' }))
  const pattern = () => screen.getByLabelText('Pattern for file names')
  fireEvent.change(pattern(), { target: { value: 'c_{1}_{2}_*' } })
  await user.selectOptions(
    screen.getByLabelText('What part 1 of the name is'),
    'Number',
  )
  await user.selectOptions(
    screen.getByLabelText('What part 2 of the name is'),
    'Site',
  )
  fireEvent.change(pattern(), { target: { value: 'c_{1}_*' } })
  expect(last).toHaveLength(1)
  expect(last).toMatchObject([{ field: 'number', shape: 'c_{1}_*', part: 0 }])
})
