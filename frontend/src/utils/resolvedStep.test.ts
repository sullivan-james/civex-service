import { describe, it, expect } from 'vitest'
import type { StepExecution } from '../api/workflows'
import { resolvedRecords } from './resolvedStep'

const step = (outputs: Record<string, unknown> | null): StepExecution => ({
  step_id: 'a',
  plugin: 'run',
  status: 'success',
  inputs: {},
  outputs,
  duration_seconds: 0,
  error: null,
  depends_on: [],
})

describe('resolvedRecords', () => {
  it('lists each record with its context values and lookup files by name', () => {
    const rows = resolvedRecords(
      step({
        resolved: {
          r1: {
            context: { site: 'north', depth: 3, empty: null },
            lookup: { cal: 'in/lookup/cal/ab12/calibration.csv' },
          },
        },
      }),
    )
    expect(rows).toEqual([
      {
        recordId: 'r1',
        context: [
          { name: 'site', value: 'north' },
          { name: 'depth', value: '3' },
          { name: 'empty', value: null },
        ],
        lookups: [{ name: 'cal', file: 'calibration.csv' }],
        skipped: null,
      },
    ])
  })

  it('says why a record is left out', () => {
    const [row] = resolvedRecords(
      step({
        resolved: {
          r2: {
            context: { site: 'x' },
            skipped: 'no cal record where site = x',
          },
        },
      }),
    )
    expect(row.skipped).toBe('no cal record where site = x')
  })

  it('is empty for a step with nothing resolved', () => {
    expect(resolvedRecords(step(null))).toEqual([])
    expect(resolvedRecords(step({ resolved: { r: {} } }))).toEqual([])
    expect(resolvedRecords(step({ count: 3 }))).toEqual([])
  })
})
