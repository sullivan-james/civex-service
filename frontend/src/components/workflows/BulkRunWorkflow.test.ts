import { describe, it, expect } from 'vitest'
import type { Workflow } from '../../api/workflows'
import { bulkRunnable } from './BulkRunWorkflow'

const wf = (stem: string, over: Partial<Workflow> = {}): Workflow =>
  ({
    name: stem,
    description: null,
    steps: 1,
    filename: `${stem}.yaml`,
    stem,
    record_schema: null,
    enabled: true,
    ...over,
  }) as Workflow

describe('bulkRunnable', () => {
  it("never offers a workflow civex can't read", () => {
    const got = bulkRunnable(
      [
        wf('any'),
        wf('old', { cant_read: "'image' isn't a workflow setting any more" }),
      ],
      'sample',
    )
    expect(got.map((w) => w.stem)).toEqual(['any'])
  })
})
