import type { RunChanges, RunRow } from '../../api/workflows'
import { saveOf } from '../../api/saveStage'
import { Problem, ProgressBar, Spinner } from '../ui'
import { NotAllowed, ReviewBar } from './RunSaving'
import { SaveRows } from './SaveRows'

/** The Save changes pane: how far a save has got, what was saved, and what
 * approving a held run left out. */
export function SavePane({
  run,
  changes,
  loading = false,
  error,
}: {
  run: RunRow
  changes: RunChanges | undefined
  /** What was saved is still being read. */
  loading?: boolean
  /** Why it could not be. */
  error?: unknown
}) {
  if (run.status === 'review') return <ReviewBar run={run} />
  if (run.status === 'pending' || run.status === 'running') {
    const stepsDone =
      run.stage === 'running' &&
      (run.steps ?? []).every((s) =>
        ['completed', 'success', 'skipped'].includes(s.status),
      )
    const { saving_progress: going } = run
    // One record's save while the steps go on (a run of many records) is not
    // shown: the step rows count those.
    if (going && (going.total > 1 || stepsDone))
      return (
        <div className="flex flex-col gap-4 text-sm">
          <p className="flex items-center gap-2 font-medium text-fg">
            <Spinner />
            {going.total > 1
              ? `Saving ${Math.min(going.done, going.total).toLocaleString()} of ${going.total.toLocaleString()} records`
              : 'Saving…'}
          </p>
          {going.total > 1 && (
            <ProgressBar
              fraction={going.done / going.total}
              label="Saving"
              className="w-full max-w-md"
            />
          )}
          {going.save && <SaveRows stage={going.save} />}
        </div>
      )
    return (
      <p className="flex items-center gap-2 text-sm text-fg-muted">
        {stepsDone ? (
          <>
            <Spinner /> Saving…
          </>
        ) : (
          'Saves once the steps are done.'
        )}
      </p>
    )
  }
  const stage = saveOf(changes) ?? saveOf(run)
  return (
    <div className="flex flex-col gap-4">
      {stage ? (
        <SaveRows stage={stage} />
      ) : loading ? (
        <Spinner />
      ) : error && !changes ? (
        <Problem of={error} />
      ) : (
        <p className="text-sm text-fg-muted">
          {run.status === 'completed' ? 'Nothing to save.' : 'Nothing saved.'}
        </p>
      )}
      <NotAllowed run={run} />
    </div>
  )
}
