import type { Schema } from '../../../api/schemas'
import { Badge, Card } from '../../ui'
import { fieldsWithInherited } from '../../../utils/schemaFields'
import { displayLabel } from '../../../utils/naming'
import type { WorkflowDraft } from '../../../utils/workflowModel'
import type { Problems } from '../../../utils/workflowChecks'
import { environmentOf } from '../../../utils/workflowEnvironments'
import { startSentence } from '../../../utils/workflowFlow'
import { WhenSection } from '../editor/WhenSection'
import { OnWhatSection } from '../editor/OnWhatSection'
import { EnvironmentSelect } from '../editor/EnvironmentSelect'

/** The Start card: what the workflow runs on and what starts it (one
 * sentence, edited below it), and the environment every step uses. */
export function StartCard({
  draft,
  schemas,
  problems,
  warnAllFields,
  onChange,
}: {
  draft: WorkflowDraft
  schemas: Schema[]
  problems: Problems
  warnAllFields: boolean
  onChange: (patch: Partial<WorkflowDraft>) => void
}) {
  const schema = schemas.find((s) => s.name === draft.schema)
  const kind = schema ? displayLabel(schema.name, schema.label) : 'record'
  const fieldOptions = schema
    ? fieldsWithInherited(schema, schemas, false).map((f) => ({
        value: f.name,
        label: f.label,
      }))
    : []
  const below = schema ? schemas.filter((s) => s.parent_id === schema.id) : []
  const parts = startSentence(draft, kind)
  return (
    <Card
      title={
        <span className="flex items-center gap-2">
          <Badge variant="accent">Start</Badge>
          <span className="text-sm font-normal">
            {parts.join(' · ')}
            {draft.children.length > 0 &&
              ` · with its ${draft.children
                .map(
                  (c) =>
                    below.find((s) => s.name === c.schema)?.label ?? c.schema,
                )
                .join(', ')}`}
          </span>
        </span>
      }
    >
      <div className="space-y-4">
        <OnWhatSection
          draft={draft}
          schemas={schemas}
          problems={problems}
          onChange={onChange}
        />
        <WhenSection
          draft={draft}
          kind={kind}
          fieldOptions={fieldOptions}
          warnAllFields={warnAllFields}
          problems={problems}
          onChange={onChange}
        />
        <EnvironmentSelect
          label="Environment for every step"
          value={draft.image}
          none="None: this computer"
          error={problems.image}
          onChange={(image) => onChange({ image })}
        />
        {draft.image && (
          <p className="text-xs text-fg-muted">
            Steps use {environmentOf(draft.image)?.label ?? draft.image} unless
            a step picks its own.
          </p>
        )}
      </div>
    </Card>
  )
}
