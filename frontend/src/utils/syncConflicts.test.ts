import { describe, expect, it } from 'vitest'
import type { SyncConflict } from '../api/remote'
import {
  describeAttempt,
  inReviewOrder,
  kindLabel,
  layoutConflicts,
  settledLabel,
  takeLabel,
  withRecordPage,
} from './syncConflicts'

function c(id: string, extra: Partial<SyncConflict> = {}): SyncConflict {
  return {
    id,
    kind: 'conflict',
    entity_type: 'record',
    entity_id: 'r1',
    field: 'data.f1',
    record_name: 'Dive',
    created_at: `2026-10-05T10:00:0${id}Z`,
    changes: [],
    ...extra,
  } as SyncConflict
}

const FIELDS = [
  { id: 'f1', name: 'site' },
  { id: 'f2', name: 'depth' },
]

describe('withRecordPage', () => {
  it('leaves out what has no record page: a schema, a field, a deleted record', () => {
    const list = [
      c('1'),
      c('2', { entity_type: 'schema', entity_id: 's1' }),
      c('3', { entity_id: 'r2', record_deleted: true }),
    ]
    expect(withRecordPage(list).map((x) => x.id)).toEqual(['1'])
  })
})

describe('layoutConflicts', () => {
  it('puts a clash under its field and marks it', () => {
    const layout = layoutConflicts([c('1')], FIELDS)
    expect(layout.clashes.get('site')?.map((x) => x.id)).toEqual(['1'])
    expect([...layout.marked]).toEqual(['site'])
    expect(layout.count).toBe(1)
  })

  it('keeps a clash whose field has gone where it can still be seen', () => {
    const layout = layoutConflicts([c('1', { field: 'data.gone' })], FIELDS)
    expect(layout.loose).toHaveLength(1)
    expect(layout.marked.size).toBe(0)
  })

  it('shows a refused change beside each field it set, and the reason on the record', () => {
    const change = (field_id: string, field_name: string) => ({
      field_id,
      field_name,
      field_label: field_name,
      dtype: 'string',
      before: null,
      after: 'x',
      current: 'x',
    })
    const refused = c('1', {
      kind: 'rejected',
      field: null,
      attempted: 'create',
      changes: [change('f1', 'site'), change('f9', 'gone')],
    })
    const layout = layoutConflicts([refused], FIELDS)
    expect(layout.recordLevel).toEqual([refused])
    expect([...layout.attempts.keys()]).toEqual(['site'])
    expect([...layout.marked]).toEqual(['site'])
  })
})

describe('inReviewOrder', () => {
  it('keeps a record together, then oldest first', () => {
    const list = [
      c('2', { record_name: 'B', entity_id: 'b' }),
      c('3', { record_name: 'A', entity_id: 'a' }),
      c('1', { record_name: 'B', entity_id: 'b' }),
    ]
    expect(inReviewOrder(list).map((x) => x.id)).toEqual(['3', '1', '2'])
  })
})

describe('a change that is parked, and one that waits', () => {
  it('says this stays as the server has it, and why', () => {
    const row = c('1', {
      kind: 'rejected',
      entity_type: 'schema',
      field: null,
      message: "The record name of 'site' would use 'code'",
    })
    const said = describeAttempt(row, (iso) => iso)
    expect(said).toContain('stays as the server has it')
    expect(said).toContain("would use 'code'.")
  })
  it('says a waiting one goes in by itself', () => {
    const row = c('1', { kind: 'waiting', message: 'Its schema is not here.' })
    expect(describeAttempt(row, (iso) => iso)).toBe(
      'Its schema is not here. It goes in by itself.',
    )
    expect(kindLabel('waiting')).toBe('Waiting')
  })
})

describe('a refused schema or field', () => {
  it('is labelled by what it is, to retry or discard', () => {
    expect(kindLabel('rejected', 'field')).toBe('Field refused')
    expect(kindLabel('rejected', 'schema')).toBe('Schema refused')
    expect(kindLabel('rejected', 'record')).toBe('Refused')
    expect(takeLabel('rejected', 'retry', 'field')).toBe('Retry')
    expect(takeLabel('rejected', 'theirs', 'schema')).toBe('Discard')
    expect(takeLabel('rejected', 'theirs', 'record')).toBe('Let it go')
  })
})

describe('a refused record', () => {
  it('says it is not on the server yet, why, and that saving a fix sends it', () => {
    const said = describeAttempt(
      c('1', {
        kind: 'rejected',
        attempted: 'create',
        field: null,
        theirs: null,
        message:
          "Field 'annotation': 'M (the stepped one)' must be one of: Y, M, N",
      }),
      (iso) => iso,
    )
    expect(said).toBe(
      "This record isn't on the server yet. Field 'annotation': 'M (the stepped one)' must be one of: Y, M, N. Fix it on the Resolve tab: saving sends it again.",
    )
  })

  it('names how it ended by itself', () => {
    expect(settledLabel('sent')).toBe('Went in')
    expect(settledLabel('replaced')).toBe('Replaced by a later attempt')
  })
})

describe('a record that went in but breaks a rule', () => {
  it('is labelled, can only be dismissed, and says fixing the value clears it', () => {
    const said = describeAttempt(
      c('1', { kind: 'unfit', message: "Required field 'site' is empty" }),
      (iso) => iso,
    )
    expect(said).toContain('went in')
    expect(said).toContain("'site' is empty")
    expect(kindLabel('unfit')).toBe('Breaks a rule')
    expect(takeLabel('unfit', 'theirs')).toBe('Dismiss')
  })
})
