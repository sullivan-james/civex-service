import { describe, expect, it } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import type { RunChanges, RunRow } from '../../api/workflows'
import { SavePane, savedByField } from './RunSavePane'

const refused = (field: string | null, op = 'update') => ({
  record_id: 'r',
  name: null,
  kind: 'sample',
  collection: null,
  op,
  field,
  reason: 'not in what it may change',
  step: 'tidy',
})

const changes = {
  kinds: [{ kind: 'sample', added: 0, changed: 3, deleted: 0, restored: 0 }],
  fields: [{ kind: 'sample', field: 'name', label: 'Name', count: 3 }],
  fields_partial: false,
  records: [],
  more_records: 0,
  total: 3,
  not_allowed: [refused('Site'), refused('Site'), refused(null, 'create')],
  not_allowed_count: 3,
} as unknown as RunChanges

describe('savedByField', () => {
  it('groups saved and not allowed by kind and field', () => {
    expect(
      savedByField(changes).map((l) => [l.field, l.saved, l.refused]),
    ).toEqual([
      ['Site', 0, 2],
      ['New records', 0, 1],
      ['Name', 3, 0],
    ])
  })

  it('takes the save stage when the run has one', () => {
    const stage = {
      rows: [
        {
          kind: 'sample',
          collection: null,
          op: 'update',
          field: 'Site',
          saved: 0,
          not_allowed: 479,
          unchanged: 0,
          reason: "Site: can't edit",
        },
        {
          kind: 'sample',
          collection: null,
          op: 'add',
          field: null,
          saved: 2,
          not_allowed: 0,
          unchanged: 1,
          reason: null,
        },
      ],
      more_rows: 0,
      saved: 2,
      not_allowed: 479,
      unchanged: 1,
    }
    expect(
      savedByField({ ...changes, save: stage } as unknown as RunChanges).map(
        (l) => [l.field, l.saved, l.refused, l.unchanged, l.reasons],
      ),
    ).toEqual([
      ['Site', 0, 479, 0, ["Site: can't edit"]],
      ['New records', 2, 0, 1, []],
    ])
  })
})

describe('SavePane', () => {
  it('says what was left out and where to allow it', () => {
    render(
      <MemoryRouter>
        <SavePane
          run={
            {
              id: 'r1',
              workflow: 'Tidy',
              status: 'completed',
              not_allowed_count: 3,
            } as RunRow
          }
          changes={changes}
          unchanged={2}
          allowAt="/workflows/tidy/start"
        />
      </MemoryRouter>,
    )
    expect(
      screen.getByText('Saved 3 changes · 3 not allowed · 2 unchanged'),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Allow these' })).toHaveAttribute(
      'href',
      '/workflows/tidy/start',
    )
    const table = screen.getByRole('table', { name: 'Saved by field' })
    expect(
      within(table).getAllByText('not in what it may change'),
    ).toHaveLength(2)
  })

  it('while saving: how far, a bar, and what it has saved so far', () => {
    const save = {
      rows: [
        {
          kind: 'sample',
          collection: null,
          op: 'update',
          field: 'Name',
          saved: 1200,
          not_allowed: 0,
          unchanged: 0,
          reason: null,
        },
      ],
      more_rows: 0,
      saved: 1200,
      not_allowed: 0,
      unchanged: 0,
    }
    render(
      <MemoryRouter>
        <SavePane
          run={
            {
              id: 'r1',
              workflow: 'Tidy',
              status: 'running',
              stage: 'running',
              steps: [{ step_id: 'a', status: 'completed' }],
              saving_progress: { done: 1200, total: 5000, save },
            } as unknown as RunRow
          }
          changes={undefined}
          unchanged={null}
        />
      </MemoryRouter>,
    )
    expect(
      screen.getByText('Saving 1,200 of 5,000 records'),
    ).toBeInTheDocument()
    expect(screen.getByRole('progressbar')).toBeInTheDocument()
    const table = screen.getByRole('table', { name: 'Saved by field' })
    expect(within(table).getByText('1,200')).toBeInTheDocument()
  })
})
