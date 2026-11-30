import { useWorkflow } from '../../hooks/useWorkflows'
import { useSchemas } from '../../hooks/useSchemas'
import { useCollections } from '../../hooks/useCollections'
import type { StepInfo } from '../../api/steps'
import { readDraft } from '../../utils/workflowModel'
import { startSentence, stepName } from '../../utils/workflowFlow'
import { displayLabel } from '../../utils/naming'
import { useJobsPaged } from '../../hooks/useWorkflows'
import { WorkflowBuilder } from './builder/WorkflowBuilder'

/** The workflow as a pipeline of cards (the builder's own, read only): what it
 * is for, then its Start and steps, each opening its page in the editor. */
export function WorkflowPipeline({
  stem,
  plugins,
}: {
  stem: string
  plugins: StepInfo[]
}) {
  const { data: detail } = useWorkflow(stem)
  const { data: schemas = [] } = useSchemas()
  const { data: collections = [] } = useCollections()
  const { jobs } = useJobsPaged(0, 1, undefined, undefined, {
    workflow: detail?.name ?? '',
  })
  if (!detail) return <p className="text-sm text-fg-muted">Loading…</p>
  const read = readDraft(detail.content)
  const draft = read.ok ? read.draft : null
  const schema = schemas.find((x) => x.name === draft?.schema)
  const kind = schema ? displayLabel(schema.name, schema.label) : 'record'
  // "For each Recording: find calls, measure, save as Selections", from the steps.
  const summary =
    draft && draft.steps.length > 0
      ? `For each ${kind}: ${draft.steps
          .map((s) => {
            if (s.plugin.startsWith('civex.save_records')) {
              const t = schemas.find((x) => x.name === s.config.schema)
              return `save as ${t ? displayLabel(t.name, t.label) : 'records'}`
            }
            return stepName(s.id).toLowerCase()
          })
          .join(', ')}`
      : null
  const latest = jobs.data?.[0]
  return (
    <div className="space-y-3">
      {summary && <p className="text-sm font-medium">{summary}</p>}
      {detail.description && (
        <p className="text-sm text-fg-muted">{detail.description}</p>
      )}
      {draft && (
        <p className="text-sm text-fg-muted">
          Runs {startSentence(draft, kind)[1]}
        </p>
      )}
      {read.ok ? (
        <WorkflowBuilder
          draft={read.draft}
          onChange={() => {}}
          plugins={plugins}
          schemas={schemas}
          collections={collections}
          errors={new Map()}
          problems={{}}
          showMissing={false}
          view="pipeline"
          readOnly
          base={`/workflows/${encodeURIComponent(stem)}/edit`}
          result={(step) => {
            const run = latest?.step_executions?.find(
              (e) => e.step_id === step.id,
            )
            return run ? (
              <p className="text-xs text-fg-muted">
                {run.status === 'success' ? 'Succeeded' : run.status}
                {run.duration_seconds != null &&
                  ` in ${run.duration_seconds.toFixed(1)} s`}
                {run.error && ` · ${run.error}`}
              </p>
            ) : (
              <p className="text-xs text-fg-muted">Not run yet.</p>
            )
          }}
        />
      ) : (
        <p className="text-sm text-fg-muted">{read.problem}</p>
      )}
    </div>
  )
}
