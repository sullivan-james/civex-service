import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { expect, it } from 'vitest'
import type { ImportJob, Preview } from '../../api/fileImports'
import type { Schema } from '../../api/schemas'
import { PreviewPane } from './PreviewPane'

const site = {
  name: 'site',
  label: 'Site',
  fields: [{ id: '1', name: 'place', type: 'string', label: 'Place' }],
} as unknown as Schema

it('shows the collection as it would be, and what it still needs', () => {
  const job = {
    status: 'done',
    result: {
      id: 'p1',
      url: '/previews/p1/collections/c1',
      files: 5000,
      limited: true,
      left: { two: 2 },
    },
  } as unknown as ImportJob<Preview>
  render(
    <MemoryRouter>
      <PreviewPane
        job={job}
        schemas={[site]}
        state={{
          new: { site: 3 },
          there: {},
          missing: [{ kind: 'site', field: 'place', records: 3 }],
          edits: { a: { place: 'x' } },
          skip: ['b'],
          kept: 0,
        }}
      />
    </MemoryRouter>,
  )
  expect(screen.getByTitle('The collection as it would be')).toHaveAttribute(
    'src',
    '/previews/p1/collections/c1',
  )
  expect(
    screen.getByText(/Still needed: Place \(3 sites\)/),
  ).toBeInTheDocument()
  expect(screen.getByText(/You changed 1 record/)).toBeInTheDocument()
  expect(screen.getByText(/The first 5,000 files/)).toBeInTheDocument()
})
