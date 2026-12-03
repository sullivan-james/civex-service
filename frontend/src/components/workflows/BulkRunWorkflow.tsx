import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import type { RecordSelection } from '../../api/records'
import type { Workflow } from '../../api/workflows'
import { useRunWorkflowOnMany } from '../../hooks/useWorkflows'
import { errorMessage } from '../../lib/errors'
import { Button, Menu, useToast } from '../ui'
import { ChevronDown, Play } from '../ui/icons'
import { noteRunsStarted } from './RunsBar'
import { typedValues } from './Sample'
import { askedValues, prefilled, StartValueFields } from './StartValues'

const needsFiles = (wf: Workflow) =>
  Object.values(wf.inputs ?? {}).some((i) => i.type === 'files')

/** From this many records on, the menu says how many it will run on. */
const LARGE = 500

/** The workflows that can be run on records of this schema without being given
 * anything per run: the ones for this schema (or for any), and not those that
 * ask for files. */
export function bulkRunnable(
  workflows: Workflow[] | undefined,
  schemaName: string,
): Workflow[] {
  return (workflows ?? []).filter(
    (wf) =>
      !wf.cant_read &&
      (!wf.record_schema || wf.record_schema === schemaName) &&
      !needsFiles(wf),
  )
}

/** "Run workflow" for a selection of records: picking a workflow starts it on
 * them at once (one that asks for values asks for them first, filled in with
 * its defaults), and the bar above the records shows how it goes. */
export function BulkRunWorkflow({
  workflows,
  selection,
  count,
}: {
  workflows: Workflow[]
  selection: RecordSelection
  /** How many records the selection is. */
  count: number
}) {
  const run = useRunWorkflowOnMany()
  const toast = useToast()
  const qc = useQueryClient()
  const [asking, setAsking] = useState<Workflow | null>(null)
  const [given, setGiven] = useState<Record<string, string>>({})
  if (workflows.length === 0) return null

  const start = (wf: Workflow, values?: Record<string, unknown>) =>
    run.mutate(
      { name: wf.name, selection, values },
      {
        onSuccess: (r) => {
          setAsking(null)
          const started = r.started ?? []
          const skipped = r.skipped ?? []
          noteRunsStarted([
            ...started.map((j) => j.id),
            ...(r.hosted?.id ? [r.hosted.id] : []),
          ])
          void qc.invalidateQueries({ queryKey: ['hosted-runs'] })
          const n = r.records ?? started.length
          if (skipped.length > 0 || n === 0)
            toast.info(
              n === 0
                ? `Nothing started: ${skipped[0]?.reason ?? 'no record it can run on'}`
                : `Skipped ${skipped.length.toLocaleString()}: ${skipped[0].reason}`,
            )
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    )

  if (asking) {
    const asked = askedValues(asking)
    return (
      <form
        className="flex flex-wrap items-center gap-2"
        aria-label={`Run ${asking.name}`}
        onSubmit={(e) => {
          e.preventDefault()
          start(asking, typedValues(asked, given))
        }}
      >
        <span className="text-sm font-medium">{asking.name}</span>
        <StartValueFields asked={asked} given={given} onChange={setGiven} />
        <Button
          size="sm"
          variant="primary"
          type="submit"
          disabled={run.isPending}
        >
          <Play size={14} aria-hidden="true" />
          {`Run on ${count.toLocaleString()}`}
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setAsking(null)}>
          Cancel
        </Button>
      </form>
    )
  }

  return (
    <Menu
      items={workflows.map((wf) => ({
        label: wf.name,
        icon: Play,
        disabled: run.isPending,
        hint:
          count >= LARGE
            ? `Runs on ${count.toLocaleString()} records`
            : undefined,
        onClick: () => {
          const asked = askedValues(wf)
          if (asked.length === 0) return start(wf)
          setGiven(prefilled(asked))
          setAsking(wf)
        },
      }))}
      trigger={({ toggle, open }) => (
        <Button
          size="sm"
          aria-haspopup="menu"
          aria-expanded={open}
          onClick={toggle}
        >
          <Play size={14} aria-hidden="true" />
          {`Run workflow on ${count.toLocaleString()}`}
          <ChevronDown size={14} aria-hidden="true" />
        </Button>
      )}
    />
  )
}
