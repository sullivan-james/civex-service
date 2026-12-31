import { describe, it, expect } from 'vitest'
import {
  causedBy,
  explainFailure,
  runProblems,
  summarizeRun,
} from './runNarrative'
import type { StepExecution, WorkflowJob } from '../api/workflows'

function makeJob(overrides: Partial<WorkflowJob> = {}): WorkflowJob {
  return {
    id: 'job-1',
    workflow_name: 'wf',
    record_id: 'rec-1',
    schema_name: 'Subject',
    trigger: 'record_created',
    status: 'completed',
    error: null,
    error_details: null,
    log: null,
    step_executions: null,
    affected_records: null,
    created_at: '2026-01-01T00:00:00Z',
    started_at: '2026-01-01T00:00:00Z',
    finished_at: '2026-01-01T00:00:01Z',
    depth: 0,
    trigger_detail: null,
    ...overrides,
  }
}

function makeStep(overrides: Partial<StepExecution> = {}): StepExecution {
  return {
    step_id: 's1',
    plugin: 'civex.match_files_to_records',
    status: 'success',
    inputs: {},
    outputs: {},
    duration_seconds: 1,
    error: null,
    depends_on: [],
    ...overrides,
  }
}

describe('describeTrigger with the field that changed', () => {
  const updated = (changes: object[], caused_by = null) =>
    makeJob({
      trigger: 'record_updated',
      trigger_detail: { changes, caused_by } as WorkflowJob['trigger_detail'],
    })

  it('reports the run behind a chained one', () => {
    expect(
      causedBy(updated([], { job_id: 'j0', workflow: 'wf0' } as never)),
    ).toEqual({ job_id: 'j0', workflow: 'wf0' })
    expect(causedBy(makeJob())).toBeNull()
  })
})

describe('summarizeRun', () => {
  it('groups affected records by schema and action', () => {
    const job = makeJob({
      affected_records: [
        {
          record_id: '1',
          schema_name: 'Sample',
          natural_name: 'a',
          action: 'created',
        },
        {
          record_id: '2',
          schema_name: 'Sample',
          natural_name: 'b',
          action: 'created',
        },
        {
          record_id: '3',
          schema_name: 'File',
          natural_name: 'c',
          action: 'updated',
        },
      ],
    })

    expect(summarizeRun(job)).toEqual([
      '2 Sample records created',
      '1 File record updated',
    ])
  })

  it('adds skipped/unmatched counts from step outputs', () => {
    const job = makeJob({
      affected_records: [],
      step_executions: [
        makeStep({ outputs: { created: 3, skipped: 2 } }),
        makeStep({ outputs: { unmatched: ['a.csv', 'b.csv'] } }),
      ],
    })

    expect(summarizeRun(job)).toEqual(['2 skipped', '2 unmatched'])
  })

  it('returns an empty list when nothing happened', () => {
    expect(summarizeRun(makeJob())).toEqual([])
  })
})

describe('runProblems', () => {
  it('counts skipped rows once and names each with why', () => {
    const job = makeJob({
      step_executions: [
        makeStep({
          step_id: 'save',
          plugin: 'civex.rows_to_records',
          outputs: {
            created: 1,
            unchanged: 3,
            skipped: 2,
            skipped_rows: [
              'Row 2: no number to match it by',
              'Row 3: number 1 is also row 1, which was saved',
            ],
          },
        }),
      ],
    })

    const problems = runProblems(job)

    expect(problems.total).toBe(2)
    expect(problems.lines).toEqual(['2 rows were skipped'])
    expect(problems.items).toEqual([
      {
        step: 'save',
        kind: 'skipped_rows',
        text: 'Row 2: no number to match it by',
      },
      {
        step: 'save',
        kind: 'skipped_rows',
        text: 'Row 3: number 1 is also row 1, which was saved',
      },
    ])
  })

  it('a run whose rows all matched has no problems', () => {
    const job = makeJob({
      step_executions: [
        makeStep({
          outputs: { created: 0, unchanged: 3, skipped: 0, skipped_rows: [] },
        }),
      ],
    })
    expect(runProblems(job).total).toBe(0)
  })
})

describe('explainFailure', () => {
  it('falls back to generic guidance for an unknown error kind', () => {
    const result = explainFailure({
      kind: 'something_new',
      message: 'x',
      retryable: false,
      step: null,
    })
    expect(result.headline).toBe('This run failed.')
  })

  it('gives specific guidance for a known error kind', () => {
    const result = explainFailure({
      kind: 'validation_error',
      message: 'x',
      retryable: false,
      step: 'step-1',
    })
    expect(result.headline).toMatch(/validation/)
    expect(result.step).toBe('step-1')
  })

  it('handles a null error_details', () => {
    expect(explainFailure(null).headline).toBe('This run failed.')
  })
})
