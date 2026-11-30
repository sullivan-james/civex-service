import { useWorkflow } from '../../hooks/useWorkflows'
import { useSchemas } from '../../hooks/useSchemas'
import { useCollections } from '../../hooks/useCollections'
import type { StepInfo } from '../../api/steps'
import { readDraft } from '../../utils/workflowModel'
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
  if (!detail) return <p className="text-sm text-fg-muted">Loading…</p>
  const read = readDraft(detail.content)
  return (
    <div className="space-y-3">
      {detail.description && (
        <p className="text-sm text-fg-muted">{detail.description}</p>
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
        />
      ) : (
        <p className="text-sm text-fg-muted">{read.problem}</p>
      )}
    </div>
  )
}
