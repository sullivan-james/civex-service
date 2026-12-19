import { useState } from 'react'
import { DTYPES, type PreviewRow, type Proposal } from '../../api/fileImports'
import type { Schema } from '../../api/schemas'
import {
  Button,
  Checkbox,
  DataTable,
  Field,
  FormError,
  IconButton,
  Input,
  Select,
  Subheading,
} from '../ui'
import { Pencil } from '../ui/icons'
import { fileFields, shown, toKey, type Plan, type RuleRow } from './plan'

const NEW_KIND = '__new__'

/** Step 2: confirm what was found. Each place in the paths that varies is a
 * field, typed and named from what it holds; the person keeps, renames or
 * retypes it. Editing the pattern itself is there, but only as a fallback. */
export function FieldsStep({
  plan,
  onPlan,
  collections,
  kinds,
  schema,
  preview,
  otherShapes,
  onTeach,
  teaching,
  problem,
  error,
  onBack,
  onNext,
}: {
  plan: Plan
  onPlan: (next: Plan) => void
  collections: string[]
  kinds: Schema[]
  schema: Schema | undefined
  preview: PreviewRow[]
  /** Shapes of sample paths the rules don't read yet. */
  otherShapes: Proposal[]
  onTeach: () => void
  teaching: boolean
  problem: string | null
  error: string | null
  onBack: () => void
  onNext: () => void
}) {
  const [editing, setEditing] = useState<number | null>(null)
  const files = fileFields(schema)
  const setRow = (i: number, row: Partial<RuleRow>) =>
    onPlan({
      ...plan,
      rows: plan.rows.map((r, n) => (n === i ? { ...r, ...row } : r)),
    })
  const setRule = (i: number, rule: Partial<RuleRow['rule']>) =>
    setRow(i, { rule: { ...plan.rows[i].rule, ...rule } })
  const isNewKind = plan.kindLabel !== null
  const fieldNames = (schema?.fields ?? []).map((f) => f.name)
  const fitting = preview.filter((p) => !p.problem).length
  const kept = plan.rows.filter((r) => r.keep)

  return (
    <div className="space-y-6">
      <section className="grid gap-4 sm:grid-cols-3">
        <Field label="Collection">
          <Select
            value={plan.collection}
            onChange={(e) => onPlan({ ...plan, collection: e.target.value })}
          >
            <option value="">Choose…</option>
            {collections.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </Select>
        </Field>
        <Field label="Each file becomes a">
          <Select
            value={isNewKind ? NEW_KIND : plan.kind}
            onChange={(e) => {
              const v = e.target.value
              if (v === NEW_KIND)
                onPlan({
                  ...plan,
                  kind: '',
                  kindLabel: '',
                  newFileField: true,
                  fileField: 'file',
                })
              else {
                const s = kinds.find((k) => k.name === v)
                const fields = fileFields(s)
                onPlan({
                  ...plan,
                  kind: v,
                  kindLabel: null,
                  fileField: fields[0] ?? 'file',
                  newFileField: fields.length === 0,
                })
              }
            }}
          >
            <option value="">Choose…</option>
            {kinds.map((k) => (
              <option key={k.name} value={k.name}>
                {k.label || k.name}
              </option>
            ))}
            <option value={NEW_KIND}>New kind…</option>
          </Select>
        </Field>
        {isNewKind && (
          <Field label="Name of the new kind">
            <Input
              value={plan.kindLabel ?? ''}
              onChange={(e) =>
                onPlan({
                  ...plan,
                  kindLabel: e.target.value,
                  kind: toKey(e.target.value),
                })
              }
            />
          </Field>
        )}
        <Field label="The file goes in">
          {files.length > 0 ? (
            <Select
              value={plan.newFileField ? '' : plan.fileField}
              onChange={(e) =>
                onPlan({
                  ...plan,
                  fileField: e.target.value || 'file',
                  newFileField: !e.target.value,
                })
              }
            >
              {files.map((f) => (
                <option key={f}>{f}</option>
              ))}
              <option value="">A new field</option>
            </Select>
          ) : (
            <Input
              value={plan.fileField}
              onChange={(e) =>
                onPlan({
                  ...plan,
                  fileField: toKey(e.target.value),
                  newFileField: true,
                })
              }
            />
          )}
        </Field>
      </section>

      <section className="space-y-2">
        <Subheading>What we found</Subheading>
        <DataTable
          rows={plan.rows.map((r, i) => ({ ...r, i }))}
          getRowId={(r) => String(r.i)}
          emptyTitle="Nothing in the names varies"
          emptyMessage="Each file still comes in, with its file."
          columns={[
            {
              key: 'keep',
              header: 'Keep',
              width: '4rem',
              render: (r) => (
                <Checkbox
                  checked={r.keep}
                  aria-label={`Keep ${r.rule.field}`}
                  onChange={(e) => setRow(r.i, { keep: e.target.checked })}
                />
              ),
            },
            {
              key: 'field',
              header: 'Field',
              render: (r) => (
                <Input
                  size="sm"
                  list="file-import-fields"
                  aria-label="Field"
                  value={r.rule.field}
                  disabled={!r.keep}
                  onChange={(e) =>
                    setRule(r.i, { field: toKey(e.target.value) })
                  }
                />
              ),
            },
            {
              key: 'type',
              header: 'Read as',
              render: (r) => (
                <Select
                  size="sm"
                  aria-label="Read as"
                  value={r.rule.dtype}
                  disabled={!r.keep}
                  onChange={(e) => setRule(r.i, { dtype: e.target.value })}
                >
                  {DTYPES.map((d) => (
                    <option key={d.value} value={d.value}>
                      {d.label}
                    </option>
                  ))}
                </Select>
              ),
            },
            {
              key: 'from',
              header: 'From',
              render: (r) =>
                editing === r.i ? (
                  <Input
                    size="sm"
                    className="font-mono"
                    aria-label="Pattern"
                    value={r.rule.patterns[0] ?? ''}
                    onChange={(e) =>
                      setRule(r.i, {
                        patterns: [e.target.value, ...r.rule.patterns.slice(1)],
                      })
                    }
                    onBlur={() => setEditing(null)}
                    autoFocus
                  />
                ) : (
                  <span className="inline-flex items-center gap-1">
                    {r.rule.where || 'Pattern'}
                    <IconButton
                      icon={Pencil}
                      aria-label="Edit the pattern"
                      size="sm"
                      onClick={() => setEditing(r.i)}
                    />
                  </span>
                ),
            },
            {
              key: 'examples',
              header: 'Examples',
              render: (r) => r.examples.map(shown).join(', '),
            },
          ]}
        />
        <datalist id="file-import-fields">
          {fieldNames.map((f) => (
            <option key={f} value={f} />
          ))}
        </datalist>
      </section>

      {otherShapes.length > 0 && (
        <section className="space-y-2">
          <Subheading>Other shapes of path</Subheading>
          {otherShapes.map((s) => (
            <p key={s.shape} className="text-sm text-fg">
              <span className="font-mono">{s.example}</span>{' '}
              <span className="text-fg-muted">
                ({s.samples} of the samples)
              </span>
            </p>
          ))}
          <Button onClick={onTeach} disabled={teaching}>
            Read the most common one too
          </Button>
        </section>
      )}

      {preview.length > 0 && (
        <section className="space-y-2">
          <Subheading>
            Preview · {fitting} of {preview.length} sample files fit
          </Subheading>
          <DataTable
            rows={preview.slice(0, 20)}
            getRowId={(p) => p.path}
            columns={[
              {
                key: 'path',
                header: 'File',
                render: (p) => (
                  <span className="font-mono text-xs">{p.path}</span>
                ),
              },
              ...kept.map((r) => ({
                key: r.rule.field,
                header: r.rule.field,
                render: (p: PreviewRow) =>
                  p.problem ? '' : shown(p.values[r.rule.field]),
              })),
              {
                key: 'problem',
                header: '',
                render: (p) =>
                  p.problem ? (
                    <span className="text-fg-muted">{p.problem}</span>
                  ) : null,
              },
            ]}
          />
        </section>
      )}

      <FormError message={error} />
      <div className="flex gap-2">
        <Button onClick={onBack}>Back</Button>
        <Button
          variant="primary"
          disabled={!!problem}
          title={problem ?? undefined}
          onClick={onNext}
        >
          Next: check
        </Button>
      </div>
    </div>
  )
}
