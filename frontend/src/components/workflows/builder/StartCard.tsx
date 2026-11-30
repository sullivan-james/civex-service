import type { Schema } from '../../../api/schemas'
import { Badge, Card } from '../../ui'
import { fieldsWithInherited } from '../../../utils/schemaFields'
import { displayLabel } from '../../../utils/naming'
import type { WorkflowDraft } from '../../../utils/workflowModel'
import type { Problems } from '../../../utils/workflowChecks'
import { environmentOf } from '../../../utils/workflowEnvironments'
import { startSentence } from '../../../utils/workflowFlow'
import { useMatchingCount } from '../../../hooks/useWorkflows'
import { useHasFeature } from '../../../hooks/useFeatures'
import { WhenSection } from '../editor/WhenSection'
import { KindSelect, RunsForSection } from '../editor/RunsForSection'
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
  const hasFeature = useHasFeature()
  const where = draft.schedule?.records ? draft.schedule.where : null
  const matching = useMatchingCount(draft.schema, where)
  return (
    <Card
      title={
        <span className="flex items-center gap-2">
          <Badge variant="accent">Start</Badge>
          <span className="text-sm font-normal">
            {parts.join(' · ')}
            {draft.children.length > 0 &&
              ` · including its ${draft.children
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
        <section aria-label="Works on" className="space-y-2">
          <h3 className="text-xs font-semibold uppercase text-fg-subtle">
            Works on
          </h3>
          <KindSelect
            draft={draft}
            schemas={schemas}
            error={problems.schema}
            onChange={onChange}
          />
        </section>
        <section aria-label="Starts when" className="space-y-2">
          <h3 className="text-xs font-semibold uppercase text-fg-subtle">
            Starts when
          </h3>
          <WhenSection
            draft={draft}
            kind={kind}
            fieldOptions={fieldOptions}
            warnAllFields={warnAllFields}
            problems={problems}
            onChange={onChange}
          />
        </section>
        <section aria-label="Which ones" className="space-y-2">
          <h3 className="text-xs font-semibold uppercase text-fg-subtle">
            Which ones
          </h3>
          <RunsForSection
            draft={draft}
            schemas={schemas}
            problems={problems}
            withKind={false}
            onChange={onChange}
          />
          {/* One line each of what it comes to: a count now, the clock, rights. */}
          {matching.data !== undefined && (
            <p className="text-xs text-fg-muted">
              {matching.data} {kind} record{matching.data === 1 ? '' : 's'}{' '}
              {where ? 'match' : 'now'}.
            </p>
          )}
          {draft.schedule && (
            <p className="text-xs text-fg-muted">Schedule times are UTC.</p>
          )}
          {hasFeature('host_rights') && (
            <p className="text-xs text-fg-muted">
              Runs within the repository owner’s rights.
            </p>
          )}
        </section>
        <section aria-label="Where it runs" className="space-y-2">
          <EnvironmentSelect
            label="Environment for every step"
            value={draft.image}
            none="None: this computer"
            error={problems.image}
            onChange={(image) => onChange({ image })}
          />
          {draft.image && (
            <p className="text-xs text-fg-muted">
              Steps use {environmentOf(draft.image)?.label ?? draft.image}{' '}
              unless a step picks its own.
            </p>
          )}
        </section>
      </div>
    </Card>
  )
}
