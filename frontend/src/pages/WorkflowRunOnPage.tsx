import { useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { recordsApi, type RecordSelection } from '../api/records'
import type { RerunResult, Workflow } from '../api/workflows'
import { RecordLink } from '../components/records/RecordLink'
import {
  Button,
  ErrorState,
  Field,
  Page,
  Select,
  Textarea,
} from '../components/ui'
import { Play } from '../components/ui/icons'
import { useCollections } from '../hooks/useCollections'
import { useRunWorkflowOnMany, useWorkflows } from '../hooks/useWorkflows'
import { errorMessage } from '../lib/errors'
import { GLOSSARY } from '../utils/glossary'
import { parseIds, recordsText, type RunOnState } from '../utils/runOn'

const SHOWN_SKIPPED = 20

/** Run a workflow on many records, on a page of its own: the records come
 * from what was chosen in the explorer (ticked rows, or everything its query
 * shows), or are chosen here. The count is said before anything starts, and
 * afterwards what was skipped and why, with a way to try those again. */
export default function WorkflowRunOnPage() {
  const { stem = '' } = useParams()
  const navigate = useNavigate()
  const chosen = (useLocation().state as RunOnState | null) ?? null
  const { data: workflows, isLoading, error } = useWorkflows()
  const workflow = workflows?.find((w) => w.stem === stem)
  const breadcrumbs = [{ label: 'Workflows', to: '/workflows' }]

  if (isLoading) return <Page breadcrumbs={breadcrumbs} loading="Loading…" />
  if (error || !workflow)
    return (
      <Page
        breadcrumbs={breadcrumbs}
        error={
          <ErrorState
            message={
              error ? errorMessage(error) : `There is no workflow '${stem}'.`
            }
          />
        }
      />
    )
  return (
    <RunOn
      workflow={workflow}
      chosen={chosen}
      back={() => navigate(`/workflows/${encodeURIComponent(stem)}`)}
    />
  )
}

function RunOn({
  workflow,
  chosen,
  back,
}: {
  workflow: Workflow
  chosen: RunOnState | null
  back: () => void
}) {
  const run = useRunWorkflowOnMany()
  const { data: collections = [] } = useCollections()
  const [fromExplorer, setFromExplorer] = useState(chosen)
  const [collection, setCollection] = useState('')
  const [idsText, setIdsText] = useState('')
  const [result, setResult] = useState<RerunResult | null>(null)
  const [error, setError] = useState<string | null>(null)

  const needsFiles = Object.values(workflow.inputs ?? {}).some(
    (i) => i.type === 'files',
  )
  const where = collection || collections[0]?.name || ''
  const ids = parseIds(idsText)
  // Without ids, every record of the workflow's kind in the collection.
  const { data: counts } = useQuery({
    queryKey: ['record-counts', where, workflow.record_schema],
    queryFn: () =>
      recordsApi.counts(where, { schema: workflow.record_schema ?? undefined }),
    enabled: !fromExplorer && !!where && ids.length === 0,
  })
  // The counts come by kind: only the workflow's own kind is run on.
  const matching = workflow.record_schema
    ? (counts?.[workflow.record_schema] ?? 0)
    : Object.values(counts ?? {}).reduce((a, b) => a + b, 0)

  const selection: RecordSelection | null = fromExplorer
    ? fromExplorer.selection
    : ids.length > 0
      ? { ids }
      : where
        ? {
            collection: where,
            query: { schema: workflow.record_schema ?? undefined },
          }
        : null
  const count = fromExplorer
    ? fromExplorer.count
    : ids.length > 0
      ? ids.length
      : matching

  function start(which: RecordSelection) {
    setError(null)
    run.mutate(
      { name: workflow.name, selection: which },
      {
        onSuccess: setResult,
        onError: (err) => setError(errorMessage(err)),
      },
    )
  }

  const breadcrumbs = [
    { label: 'Workflows', to: '/workflows' },
    {
      label: workflow.name,
      to: `/workflows/${encodeURIComponent(workflow.stem)}`,
    },
    { label: 'Run on…' },
  ]

  if (result) {
    const n = result.records ?? result.started.length
    const skipped = result.skipped
    return (
      <Page
        breadcrumbs={breadcrumbs}
        title={n > 0 ? `Started on ${recordsText(n)}` : 'Nothing started'}
        action={
          <Button
            variant="primary"
            to={`/runs?workflow=${encodeURIComponent(workflow.name)}`}
          >
            See the runs
          </Button>
        }
      >
        <div className="flex max-w-3xl flex-col gap-4 text-sm">
          {result.hosted?.url && (
            <a
              className="text-accent hover:underline"
              href={result.hosted.url}
              target="_blank"
              rel="noopener noreferrer"
            >
              See the run
            </a>
          )}
          {skipped.length > 0 && (
            <section aria-label="Skipped" className="space-y-2">
              <h2 className="font-semibold">
                Skipped {skipped.length.toLocaleString()}
              </h2>
              <ul className="divide-y divide-border rounded border border-border">
                {skipped.slice(0, SHOWN_SKIPPED).map((s) => (
                  <li key={s.id} className="flex flex-wrap gap-x-3 p-2">
                    <RecordLink id={s.id} />
                    <span className="text-fg-muted">{s.reason}</span>
                  </li>
                ))}
              </ul>
              {skipped.length > SHOWN_SKIPPED && (
                <p className="text-fg-muted">
                  and {(skipped.length - SHOWN_SKIPPED).toLocaleString()} more
                </p>
              )}
              <Button
                disabled={run.isPending}
                onClick={() => {
                  setResult(null)
                  start({ ids: skipped.map((s) => s.id) })
                }}
              >
                {run.isPending ? 'Starting…' : 'Run again on skipped'}
              </Button>
            </section>
          )}
          <div>
            <Button onClick={back}>Back to {workflow.name}</Button>
          </div>
        </div>
      </Page>
    )
  }

  return (
    <Page
      breadcrumbs={breadcrumbs}
      title={`Run ${workflow.name} on…`}
      action={
        <Button
          variant="primary"
          disabled={run.isPending || needsFiles || !selection || count === 0}
          onClick={() => selection && start(selection)}
        >
          <Play size={14} aria-hidden="true" />
          {run.isPending ? 'Starting…' : `Run on ${recordsText(count)}`}
        </Button>
      }
    >
      <div className="flex max-w-xl flex-col gap-4 text-sm">
        {needsFiles ? (
          <p>
            It asks for files each time, so it starts from one record: open a
            record and choose it there.
          </p>
        ) : fromExplorer ? (
          <>
            <p>
              {recordsText(fromExplorer.count)} chosen in the explorer.{' '}
              <Button size="sm" onClick={() => setFromExplorer(null)}>
                Choose others
              </Button>
            </p>
          </>
        ) : (
          <>
            <Field label="Collection">
              <Select
                value={where}
                onChange={(e) => setCollection(e.target.value)}
              >
                {collections.map((c) => (
                  <option key={c.id} value={c.name}>
                    {c.name}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Only these records">
              <Textarea
                rows={4}
                value={idsText}
                onChange={(e) => setIdsText(e.target.value)}
                placeholder="IDs, one per line. Leave empty for all of them."
                className="font-mono"
              />
            </Field>
            <p className="text-fg-muted">
              {ids.length > 0
                ? recordsText(ids.length)
                : workflow.record_schema
                  ? `All ${recordsText(matching)} of its kind in ${where}`
                  : `All ${recordsText(matching)} in ${where}`}
              .{' '}
              <Link to="/collections" className="text-accent hover:underline">
                Choose in a collection
              </Link>
            </p>
          </>
        )}
        {error && (
          <p role="alert" className="text-danger">
            {error}
          </p>
        )}
        <p className="text-xs text-fg-muted">
          Each record gets its own {GLOSSARY.run}.
        </p>
      </div>
    </Page>
  )
}
