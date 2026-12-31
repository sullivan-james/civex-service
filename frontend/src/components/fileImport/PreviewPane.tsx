import {
  type ImportJob,
  type Preview,
  type PreviewState,
} from '../../api/fileImports'
import { type Schema } from '../../api/schemas'
import { basePath } from '../../utils/host'
import { Button, InfoTip, Spinner, Subheading } from '../ui'
import { counted, fieldLabel, labelOf } from './labels'

const list = (of: Record<string, number>, schemas: Schema[]) =>
  Object.entries(of)
    .map(([kind, n]) => counted(n, labelOf(kind, schemas)))
    .join(', ')

/** The collection as the import would leave it: its own page, over a copy.
 * What is changed there the import does too. */
export function PreviewPane({
  job,
  state,
  schemas,
}: {
  job: ImportJob<Preview> | undefined
  state: PreviewState | undefined
  schemas: Schema[]
}) {
  const made = job?.status === 'done' ? job.result : null
  if (!made)
    return job?.status === 'running' ? (
      <p className="flex items-center gap-2 text-sm text-fg-muted">
        <Spinner /> Making a preview…
      </p>
    ) : null
  const url = basePath().replace(/\/$/, '') + made.url
  const changed = Object.keys(state?.edits ?? {}).length
  const left = Object.values(made.left).reduce((a, b) => a + b, 0)
  return (
    <section className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Subheading as="h2">
          What the collection will look like
          <InfoTip>
            A copy: nothing is in your collection yet. Change values, many at
            once, or delete records here, and the import does the same.
          </InfoTip>
        </Subheading>
        <Button size="sm" href={url} target="_blank">
          Open on its own
        </Button>
      </div>
      {state && (
        <p className="text-sm text-fg">
          New: {list(state.new, schemas) || 'nothing'}.
          {Object.keys(state.there).length > 0 &&
            ` Already there, given files or values: ${list(state.there, schemas)}.`}
          {changed > 0 && ` You changed ${counted(changed, 'record')}.`}
          {state.skip.length > 0 &&
            ` ${counted(state.skip.length, 'file')} left out this time: to leave them out always, skip them in the step before.`}
        </p>
      )}
      {state && state.missing.length > 0 && (
        <p className="text-sm text-attention">
          Still needed:{' '}
          {state.missing
            .map(
              (m) =>
                `${fieldLabel(`${m.kind}.${m.field}`, schemas)} (${counted(m.records, labelOf(m.kind, schemas))})`,
            )
            .join(', ')}
          . Tick the records below and choose Edit.
        </p>
      )}
      {!!state?.kept && (
        <p className="text-sm text-attention">
          {counted(state.kept, 'record')} you deleted here{' '}
          {state.kept === 1 ? 'was' : 'were'} there before: the import leaves{' '}
          {state.kept === 1 ? 'it' : 'them'}.
        </p>
      )}
      {left > 0 && (
        <p className="text-sm text-attention">
          {counted(left, 'file')} would be left for you to decide.
        </p>
      )}
      {made.limited && (
        <p className="text-sm text-fg-muted">
          The first {counted(made.files, 'file')} of the folder. What you change
          here is set for these only.
        </p>
      )}
      <iframe
        key={made.id}
        src={url}
        title="The collection as it would be"
        className="h-[75vh] w-full rounded-md border border-border bg-canvas"
      />
    </section>
  )
}
