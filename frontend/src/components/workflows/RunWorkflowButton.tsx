import { useLocation, useNavigate } from 'react-router'
import { isHostedRun, type Workflow } from '../../api/workflows'
import { useRunWorkflow } from '../../hooks/useWorkflows'
import { Button, Menu, useToast } from '../ui'
import { ChevronDown, Play } from '../ui/icons'
import { askedValues } from './StartValues'

/** Files to give, or values to say: asked on a page before it starts. */
const asks = (wf: Workflow) =>
  Object.values(wf.inputs ?? {}).some((i) => i.type === 'files') ||
  askedValues(wf).length > 0

/** Run a workflow on this record, from the page itself. One workflow is one
 * button; several are one button that lists them. A workflow that needs no
 * files or values just starts, and says so with a way to see the run; one
 * that wants them asks on a page of its own (values filled in with their
 * defaults). */
export function RunWorkflowButton({
  workflows,
  recordId,
  onStarted,
}: {
  workflows: Workflow[]
  recordId: string
  /** The person asked to see the run that was just started. */
  onStarted: () => void
}) {
  const toast = useToast()
  const run = useRunWorkflow()
  const navigate = useNavigate()
  const location = useLocation()

  if (workflows.length === 0) return null

  function started(wf: Workflow, result?: unknown) {
    // A run the host makes is seen at the host's own address, if it has one.
    if (isHostedRun(result)) {
      const url = result.url
      toast.success(
        'Run started.',
        url
          ? {
              action: {
                label: 'View run',
                onClick: () => window.open(url, '_blank', 'noopener'),
              },
            }
          : undefined,
      )
      return
    }
    toast.success(`Started ${wf.name}.`, {
      action: { label: 'View run', onClick: onStarted },
    })
  }

  function choose(wf: Workflow) {
    if (asks(wf)) {
      navigate(
        `/records/${encodeURIComponent(recordId)}/run/${encodeURIComponent(wf.stem)}`,
        // the form returns here once the run starts
        { state: { from: location.pathname + location.search } },
      )
      return
    }
    run.mutate(
      { name: wf.name, recordId },
      {
        onSuccess: (result) => started(wf, result),
        onError: (err) =>
          toast.error(
            `Couldn't start ${wf.name}: ${err instanceof Error ? err.message : 'something went wrong'}`,
          ),
      },
    )
  }

  const busy = run.isPending
  const single = workflows.length === 1 ? workflows[0] : null

  return (
    <>
      {single ? (
        <Button disabled={busy} onClick={() => choose(single)}>
          <Play size={14} aria-hidden="true" />
          {busy ? 'Starting…' : `Run ${single.name}`}
        </Button>
      ) : (
        <Menu
          items={workflows.map((wf) => ({
            label: wf.name,
            icon: Play,
            onClick: () => choose(wf),
          }))}
          trigger={({ toggle, open }) => (
            <Button
              disabled={busy}
              aria-haspopup="menu"
              aria-expanded={open}
              onClick={toggle}
            >
              <Play size={14} aria-hidden="true" />
              {busy ? 'Starting…' : 'Run workflow'}
              <ChevronDown size={14} aria-hidden="true" />
            </Button>
          )}
        />
      )}
    </>
  )
}
