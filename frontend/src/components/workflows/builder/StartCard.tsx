import { useState } from 'react'
import type { StepInfo } from '../../../api/steps'
import type { Schema } from '../../../api/schemas'
import { CheckRow, Card } from '../../ui'
import { fieldsWithInherited } from '../../../utils/schemaFields'
import { displayLabel } from '../../../utils/naming'
import type { WorkflowDraft } from '../../../utils/workflowModel'
import type { Problems } from '../../../utils/workflowChecks'
import { useHasFeature } from '../../../hooks/useFeatures'
import { WhenSection } from '../editor/WhenSection'
import { KindSelect } from '../editor/RunsForSection'
import { WhereFilter } from '../editor/WhereFilter'
import { AsksSection } from '../editor/AsksSection'

/** Triggers: what the workflow runs on, what starts it and what it asks
 * for when started. */
export function StartCard({
  draft,
  infos,
  schemas,
  problems,
  warnAllFields,
  onChange,
}: {
  draft: WorkflowDraft
  infos: StepInfo[]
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
  const hasFeature = useHasFeature()
  // Ticked with no condition chosen yet writes nothing, so the tick is kept
  // here until one is.
  const [whereOpen, setWhereOpen] = useState(draft.onlyWhere !== null)
  const filtering = whereOpen || draft.onlyWhere !== null
  return (
    <Card title="Triggers">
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
          <AsksSection draft={draft} infos={infos} onChange={onChange} />
        </section>
      </div>
    </Card>
  )
}
