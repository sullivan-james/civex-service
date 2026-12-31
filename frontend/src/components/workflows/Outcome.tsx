import { pluralise } from '../../lib/utils'
import { useState } from 'react'
import type { Field as SchemaField } from '../../api/schemas'
import type { TrialRecordChange, TrialResult } from '../../api/workflows'
import type { StepInfo } from '../../api/steps'
import {
  Badge,
  Button,
  Card,
  DataTable,
  Disclosure,
  type DataTableColumn,
} from '../ui'
import { RecordLink } from '../records/RecordLink'
import { FieldValue } from '../records/FieldValue'
import { explainFailure, stepProblems } from '../../utils/runNarrative'
import { fileChanges, stepNotes, trialSteps } from '../../utils/trialFiles'
import { TrialFiles } from './TrialFiles'
import RunSteps from '../jobs/RunSteps'
import { saveOf } from '../../api/saveStage'
import RunWarnings from '../jobs/RunWarnings'

function asField(f: { field: string; label: string; dtype: string | null }) {
  return {
    id: f.field,
    name: f.field,
    label: f.label,
    type: f.dtype ?? 'string',
    required: false,
    restrictions: {},
    default: null,
    position: null,
  } satisfies SchemaField
}

const ACTION_WORDS: Record<TrialRecordChange['action'], string> = {
  created: 'Would be added',
  updated: 'Would change',
  deleted: 'Would be deleted',
}

/** How many changed values a card lists before "Show all". */
const FIELDS_SHOWN = 10

function ChangeCard({ change }: { change: TrialRecordChange }) {
  const [all, setAll] = useState(false)
  const { files, rest } = fileChanges(change)
  const shown = all ? rest : rest.slice(0, FIELDS_SHOWN)
  const left = (change.more_fields ?? 0) + rest.length - shown.length
  const columns: DataTableColumn<TrialRecordChange['fields'][number]>[] = [
    { key: 'label', header: 'Field', render: (f) => f.label },
  ]
  if (change.action !== 'created')
    columns.push({
      key: 'before',
      header: 'Now',
      render: (f) => <FieldValue value={f.before} field={asField(f)} />,
    })
  columns.push({
    key: 'after',
    header: change.action === 'created' ? 'Value' : 'After the run',
    render: (f) => (
      <>
        <FieldValue value={f.after} field={asField(f)} />
        {f.clipped && <span className="text-fg-muted"> … cut short</span>}
      </>
    ),
  })
  return (
    <Card
      title={
        <span className="flex items-center gap-2">
          <Badge
            variant={
              change.action === 'created'
                ? 'success'
                : change.action === 'deleted'
                  ? 'danger'
                  : 'accent'
            }
          >
            {ACTION_WORDS[change.action]}
          </Badge>
          {change.action === 'created' ? (
            <span>
              a new {change.schema_name}
              {change.name ? `: ${change.name}` : ''}
            </span>
          ) : (
            <span>
              {change.schema_name}{' '}
              <RecordLink id={change.record_id} fallback={change.name} />
            </span>
          )}
        </span>
      }
      flush={shown.length > 0}
    >
      {shown.length > 0 && (
        <DataTable
          dense
          columns={columns}
          rows={shown}
          getRowId={(f) => f.field}
        />
      )}
      {left > 0 && (
        <p className="px-3 py-2 text-xs text-fg-muted">
          {all ? (
            `${change.more_fields} more aren’t shown.`
          ) : (
            <>
              <Button size="sm" variant="ghost" onClick={() => setAll(true)}>
                Show all {rest.length + (change.more_fields ?? 0)}
              </Button>
              {(change.more_fields ?? 0) > 0 &&
                ` (only the first ${rest.length} can be shown)`}
            </>
          )}
        </p>
      )}
      {files.length > 0 && (
        <div className="px-3">
          <TrialFiles files={files} />
        </div>
      )}
    </Card>
  )
}

export function Outcome({
  result,
  plugins,
  summary: said,
}: {
  result: TrialResult
  plugins: StepInfo[]
  /** What it would do, said instead of the counts. */
  summary?: string
}) {
  const problems = stepProblems(result.steps)
  const failure = result.error ? explainFailure(result.error) : null
  const failedStep = result.steps.find((s) => s.status === 'failed')
  const stepName = (id: string) => {
    const at = result.steps.findIndex((s) => s.step_id === id)
    const plugin = plugins.find((p) => p.id === result.steps[at]?.plugin)
    return `Step ${at + 1}${plugin ? `, ${plugin.name}` : ''}`
  }
  const created = result.changes.filter((c) => c.action === 'created').length
  const changed = result.changes.length - created
  const fileCount = result.changes.reduce(
    (n, c) => n + fileChanges(c).files.length,
    0,
  )
  const summary = [
    created > 0 && `add ${pluralise(created, 'record')}`,
    changed > 0 && `change ${pluralise(changed, 'record')}`,
    fileCount > 0 && `store ${pluralise(fileCount, 'file')}`,
  ].filter(Boolean)
  const { notes, notOnHost } = stepNotes(result.steps)
  const flowOf = (id: string) => {
    const st = result.steps.find((s) => s.step_id === id)
    return st ? { ...st, job_id: '', record_id: null, clipped: false } : null
  }

  return (
    <div className="space-y-3">
      {/* Only how it went is read out by itself, not every change and log. */}
      {failure ? (
        <div
          role="status"
          className="rounded-md border border-danger-subtle-border bg-danger-subtle p-3 text-sm"
        >
          <p className="font-medium text-danger">
            {failedStep ? `${stepName(failedStep.step_id)} failed: ` : ''}
            {result.error?.message}
          </p>
          <p className="mt-1 text-fg-muted">{failure.whatToDo}</p>
        </div>
      ) : (
        <p role="status" className="text-sm text-fg">
          {said ??
            (summary.length
              ? `It would ${summary.join(' and ')}.`
              : 'It would change nothing.')}
        </p>
      )}
      {notOnHost.length > 0 && (
        <div className="rounded-md border border-attention-muted bg-attention-subtle p-3 text-sm">
          <p className="font-medium">Not on the host yet</p>
          <ul className="mt-1 list-disc pl-5 text-xs">
            {notOnHost.map((m, i) => (
              <li key={i}>
                {m.file}
                {m.record && (
                  <>
                    {' '}
                    (<RecordLink id={m.record} fallback={null} />)
                  </>
                )}{' '}
                was left out: its bytes are kept on a device that hasn’t sent
                them.
              </li>
            ))}
          </ul>
        </div>
      )}
      <RunWarnings notes={notes} />
      {problems.total > 0 && (
        <div className="rounded-md border border-attention-muted bg-attention-subtle p-3 text-sm">
          <p className="font-medium">{problems.lines.join('; ')}.</p>
          <ul className="mt-1 max-h-32 list-disc overflow-auto pl-5 text-xs">
            {problems.items.slice(0, 50).map((p, i) => (
              <li key={i}>{p.text}</li>
            ))}
          </ul>
        </div>
      )}
      {Object.entries(result.would_start).map(([wf, n]) => (
        <p key={wf} className="text-sm text-fg-muted">
          Its saves would also start “{wf}” on {pluralise(n, 'record')}.
        </p>
      ))}
      {result.changes.map((c) => (
        <ChangeCard key={c.record_id} change={c} />
      ))}
      {(result.more_changes ?? 0) > 0 && (
        <p className="text-xs text-fg-muted">
          It touched {result.more_changes} more record
          {result.more_changes === 1 ? '' : 's'}; the first{' '}
          {result.changes.length} are shown.
        </p>
      )}
      {result.steps.length > 0 && (
        <RunSteps
          steps={trialSteps(result.steps)}
          flowOf={flowOf}
          save={saveOf(result)}
          trial
        />
      )}
      {result.log && (
        <Disclosure summary="Log" defaultOpen={!!failure}>
          <pre
            aria-label="Log"
            className="max-h-64 overflow-auto whitespace-pre-wrap p-3 font-mono text-xs"
          >
            {result.log}
          </pre>
        </Disclosure>
      )}
    </div>
  )
}
