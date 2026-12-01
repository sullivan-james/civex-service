import { useState } from 'react'
import type { Schema } from '../../../api/schemas'
import { Badge, CheckRow, Card } from '../../ui'
import { fieldsWithInherited } from '../../../utils/schemaFields'
import { displayLabel } from '../../../utils/naming'
import type { WorkflowDraft } from '../../../utils/workflowModel'
import type { Problems } from '../../../utils/workflowChecks'
import { environmentOf } from '../../../utils/workflowEnvironments'
import { startSentence } from '../../../utils/workflowFlow'
import { useHasFeature } from '../../../hooks/useFeatures'
import { WhenSection } from '../editor/WhenSection'
import { KindSelect } from '../editor/RunsForSection'
import { WhereFilter } from '../editor/WhereFilter'
import { AsksSection } from '../editor/AsksSection'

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
  // Ticked with no condition chosen yet writes nothing, so the tick is kept
  // here until one is.
  const [whereOpen, setWhereOpen] = useState(draft.onlyWhere !== null)
  const filtering = whereOpen || draft.onlyWhere !== null
  return (
    <Card
      title={
        <span className="flex min-w-0 flex-wrap items-center gap-2">
          <span className="min-w-0 text-sm font-normal [overflow-wrap:anywhere]">
            {parts}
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
          {problems.children && (
            <p className="text-xs text-danger">{problems.children}</p>
          )}
        </section>
        <section aria-label="Starts when" className="space-y-2">
          <h3 className="text-xs font-semibold uppercase text-fg-subtle">
            Starts when
          </h3>
          <WhenSection
            draft={draft}
            kind={kind}
            schemas={schemas}
            fieldOptions={fieldOptions}
            warnAllFields={warnAllFields}
            problems={problems}
            onChange={onChange}
          />
          {schema && (
            <CheckRow
              compact
              checked={filtering}
              onChange={(on) => {
                setWhereOpen(on)
                if (!on) onChange({ onlyWhere: null })
              }}
              title={`Only for ${kind}s where…`}
            >
              <div className="basis-full space-y-2">
                <p className="text-xs text-fg-muted">
                  Records that don’t match are skipped when it starts by itself.
                </p>
                <WhereFilter
                  key={schema.name}
                  schema={schema}
                  schemas={schemas}
                  value={draft.onlyWhere}
                  onChange={(onlyWhere) => onChange({ onlyWhere })}
                />
                {problems.onlyWhere && (
                  <p className="text-xs text-danger">{problems.onlyWhere}</p>
                )}
              </div>
            </CheckRow>
          )}
          {hasFeature('host_rights') && (
            <p className="text-xs text-fg-muted">
              Runs within the repository owner’s rights.
            </p>
          )}
        </section>
        <section aria-label="Asks for" className="space-y-2">
          <h3 className="text-xs font-semibold uppercase text-fg-subtle">
            Asks for
          </h3>
          <AsksSection draft={draft} onChange={onChange} />
        </section>
      </div>
    </Card>
  )
}
