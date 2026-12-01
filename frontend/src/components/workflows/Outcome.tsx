import { useState } from 'react'
import type { Field as SchemaField } from '../../api/schemas'
import type {
  TrialRecordChange,
  StepExecution,
  TrialResult,
} from '../../api/workflows'
import type { StepInfo } from '../../api/steps'
import {
  RESOLVED_SHOWN,
  resolvedRecords,
  type ResolvedRecord,
} from '../../utils/resolvedStep'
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
import {
  explainFailure,
  stepProblems,
  stepStory,
} from '../../utils/runNarrative'
import {
  fileChanges,
  hasStepLogs,
  stepLogs,
  stepNotes,
} from '../../utils/trialFiles'
import { TrialFiles } from './TrialFiles'
import RunStepLog from '../jobs/RunStepLog'
import RunWarnings from '../jobs/RunWarnings'
import { GLOSSARY } from '../../utils/glossary'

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

/** What a program step is given per record: the `context:` values found above
 * it and the `lookup:` files fetched for it. Nothing for a step with neither. */
function ResolvedInputs({ step }: { step: StepExecution }) {
  const rows = resolvedRecords(step)
  if (rows.length === 0) return null
  return (
    <div className="mt-1 space-y-1">
      <DataTable
        dense
        columns={[
          {
            key: 'record',
            header: 'Record',
            render: (r: ResolvedRecord) => <RecordLink id={r.recordId} />,
          },
          {
            key: 'context',
            header: 'Context',
            render: (r: ResolvedRecord) =>
              r.context.length === 0 ? (
                ''
              ) : (
                <span>
                  {r.context.map((c) => (
                    <span key={c.name} className="mr-3 whitespace-nowrap">
                      {c.name}:{' '}
                      {c.value ?? <span className="text-fg-muted">none</span>}
                    </span>
                  ))}
                </span>
              ),
          },
          {
            key: 'lookup',
            header: 'Files',
            render: (r: ResolvedRecord) =>
              r.skipped ? (
                <span className="text-attention">Left out: {r.skipped}</span>
              ) : (
                r.lookups.map((l) => (
                  <span key={l.name} className="mr-3 whitespace-nowrap">
                    {l.name}: {l.file}
                  </span>
                ))
              ),
          },
        ]}
        rows={rows}
        getRowId={(r) => r.recordId}
      />
      {rows.length >= RESOLVED_SHOWN && (
        <p className="text-fg-muted">
          The first {RESOLVED_SHOWN} records are shown.
        </p>
      )}
    </div>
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
    created > 0 && `add ${created} record${created === 1 ? '' : 's'}`,
    changed > 0 && `change ${changed} record${changed === 1 ? '' : 's'}`,
    fileCount > 0 && `store ${fileCount} file${fileCount === 1 ? '' : 's'}`,
  ].filter(Boolean)
  const { notes, notOnHost } = stepNotes(result.steps)
  const logs = stepLogs(result.steps)

  return (
    <div className="space-y-3" role="status">
      {failure ? (
        <div className="rounded-md border border-danger-subtle-border bg-danger-subtle p-3 text-sm">
          <p className="font-medium text-danger">
            {failedStep ? `${stepName(failedStep.step_id)} failed: ` : ''}
            {result.error?.message}
          </p>
          <p className="mt-1 text-fg-muted">{failure.whatToDo}</p>
        </div>
      ) : (
        <p className="text-sm text-fg">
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
          Its saves would also start “{wf}” on {n} record{n === 1 ? '' : 's'}.
        </p>
      ))}
      {result.unapplied && result.changes.length > 0 && (
        <p className="text-xs text-fg-muted">
          Not written until Save to record.
        </p>
      )}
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
        <Disclosure
          summary="Step by step"
          defaultOpen={result.steps.some((s) => resolvedRecords(s).length > 0)}
        >
          <ol className="space-y-1 p-3 text-xs">
            {result.steps.map((s) => (
              <li key={s.step_id}>
                <span className="font-medium">{stepName(s.step_id)}</span>:{' '}
                {s.status === 'failed' ? s.error : stepStory(s)}
                <ResolvedInputs step={s} />
              </li>
            ))}
          </ol>
        </Disclosure>
      )}
      {hasStepLogs(logs) && (
        <Disclosure summary={GLOSSARY.output}>
          <div className="p-3">
            <RunStepLog steps={logs} />
          </div>
        </Disclosure>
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
