import { countOf } from '../../lib/utils'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'
import type {
  Field as SchemaField,
  FieldCheck,
  FieldKind,
  Schema,
} from '../../api/schemas'
import { errorMessage } from '../../lib/errors'
import {
  useAddField,
  useFieldCheck,
  useUpdateField,
} from '../../hooks/useSchemas'
import { useFieldTypes } from '../../hooks/useFieldTypes'
import {
  Button,
  CheckRow,
  Disclosure,
  FormGrid,
  NameLabelFields,
  Skeleton,
  AreaField,
  TextField,
} from '../ui'
import { nameError } from '../../utils/naming'
import { boundsProblem } from '../../utils/restrictions'
import type { TemplateField } from '../templates/TemplateBuilder'
import { CONTROLS } from './controlRegistry'
import { FieldIndexRow } from './FieldIndexRow'
import type { ControlContext, Rules } from './RestrictionControls'

type FieldFormProps = {
  schemaName: string
  schemas: Schema[] | undefined
  /** The schema's fields, offered when building a file name. */
  fields: TemplateField[]
  /** Called after a save (with the new field's name when created), or when
   * the person backs out. */
  onDone: (savedName?: string) => void
  /** Told whenever the form differs from what was loaded, so the page can
   * ask before throwing edits away. */
  onDirtyChange?: (dirty: boolean) => void
  /** Offered on an existing field: remove it (the caller confirms). */
  onRemove?: () => void
} & (
  | { mode: 'create'; kind: FieldKind; onChangeKind?: () => void }
  | { mode: 'edit'; field: SchemaField }
)

/** Whether a rule says something. */
const isSaid = (v: unknown) =>
  v !== undefined &&
  v !== null &&
  v !== '' &&
  !(Array.isArray(v) && v.length === 0)

/** Keep only the rules that say something. */
function tidy(rules: Rules): Rules | undefined {
  const said = Object.entries(rules).filter(([, v]) => isSaid(v))
  return said.length ? Object.fromEntries(said) : undefined
}

/** One field's identity and rules. What can be set comes from the server's
 * field-type descriptors, so a new rule shows up here without a UI change;
 * `CONTROLS` maps each descriptor's `control` to its editor. */
export function FieldForm(props: FieldFormProps) {
  const { mode, schemaName, onDone, onDirtyChange, onRemove } = props
  const editing = props.mode === 'edit' ? props.field : undefined
  const type = props.mode === 'edit' ? props.field.type : props.kind.type
  const focus = props.mode === 'create' ? props.kind.focus : null

  const descriptors = useFieldTypes()
  const descriptor = descriptors?.types.find((t) => t.type === type)

  const [name, setName] = useState(editing?.name ?? '')
  const [label, setLabel] = useState(editing?.label ?? '')
  const [description, setDescription] = useState(editing?.description ?? '')
  const [term, setTerm] = useState(editing?.term ?? '')
  const [required, setRequired] = useState(editing?.required ?? false)
  const [defaultVal, setDefaultVal] = useState('')
  const [rules, setRules] = useState<Rules>({
    ...(editing?.restrictions ?? {}),
  })
  const [problems, setProblems] = useState<Record<string, string | null>>({})

  const addField = useAddField(schemaName)
  const updateField = useUpdateField(schemaName)
  const mutation = mode === 'create' ? addField : updateField

  const setRule = useCallback((key: string, value: unknown) => {
    setRules((prev) => {
      const next = { ...prev }
      if (value === undefined) delete next[key]
      else next[key] = value
      return next
    })
  }, [])
  const setProblem = useCallback((key: string, message: string | null) => {
    setProblems((prev) =>
      prev[key] === message ? prev : { ...prev, [key]: message },
    )
  }, [])

  const dirty = useMemo(
    () =>
      mode === 'create'
        ? name !== '' ||
          label !== '' ||
          description !== '' ||
          term !== '' ||
          required ||
          defaultVal !== '' ||
          !!tidy(rules)
        : name !== editing!.name ||
          label !== (editing!.label ?? '') ||
          description !== (editing!.description ?? '') ||
          term !== (editing!.term ?? '') ||
          required !== editing!.required ||
          JSON.stringify(tidy(rules) ?? {}) !==
            JSON.stringify(tidy(editing!.restrictions ?? {}) ?? {}),
    [
      mode,
      name,
      label,
      description,
      term,
      required,
      defaultVal,
      rules,
      editing,
    ],
  )
  useEffect(() => {
    onDirtyChange?.(dirty)
  }, [dirty, onDirtyChange])
  // A form that goes (its field removed, the kind changed) has no edits left.
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange])

  // Changing a rule never re-checks what is stored, so before saving: what
  // the rules as they would be make of the values already there.
  const rulesChanged =
    mode === 'edit' &&
    JSON.stringify(tidy(rules) ?? {}) !==
      JSON.stringify(tidy(editing!.restrictions ?? {}) ?? {})
  const nowRequired = mode === 'edit' && required && !editing!.required
  const check = useFieldCheck(
    schemaName,
    editing?.name ?? '',
    rulesChanged || nowRequired
      ? { restrictions: tidy(rules) ?? {}, required }
      : null,
  )
  const leftBehind =
    (rulesChanged || nowRequired) && check.data && !check.isFetching
      ? check.data
      : null

  const problemList = [
    ...Object.values(problems),
    // The server takes limits the wrong way round, and then no value passes.
    boundsProblem(rules, type),
    // A name in another script gives no key, and Add would be off unexplained.
    mode === 'create' && label.trim() && !name.trim()
      ? "A key can't be made from this name. Press change beside Key and type one."
      : null,
  ].filter((p): p is string => !!p)
  const canSubmit =
    !!name.trim() && !nameError(name.trim()) && problemList.length === 0

  const ctx: ControlContext = {
    schemaName,
    type,
    fields: props.fields,
    schemas: props.schemas ?? [],
    existing: editing,
  }

  function submit() {
    // Enter in the name box gets here too, with the button's own guards.
    if (!canSubmit || mutation.isPending || (mode === 'edit' && !dirty)) return
    const built = tidy(rules)
    if (props.mode === 'create') {
      const body: Parameters<typeof addField.mutate>[0] = {
        name: name.trim(),
        type,
        required,
        restrictions: built,
      }
      if (label.trim()) body.label = label.trim()
      if (description.trim()) body.description = description.trim()
      if (term.trim()) body.term = term.trim()
      if (descriptor?.supports_default !== false && defaultVal !== '')
        body.default = defaultVal
      addField.mutate(body, { onSuccess: (f) => onDone(f.name) })
    } else {
      const trimmedName = name.trim()
      // '' clears one; undefined leaves it untouched.
      const changed = (now: string, was: string | null | undefined) =>
        now.trim() !== (was ?? '') ? now.trim() : undefined
      updateField.mutate(
        {
          fieldName: props.field.name,
          rename: trimmedName !== props.field.name ? trimmedName : undefined,
          label: changed(label, props.field.label),
          description: changed(description, props.field.description),
          term: changed(term, props.field.term),
          required,
          restrictions: built ?? {},
        },
        { onSuccess: () => onDone() },
      )
    }
  }

  // Most fields need no rules. The one the chosen kind leads with (a
  // choice's values, a quantity's unit, a link's target) is part of the kind
  // and shows inline; on an existing field, so does any rule already set.
  // Everything else waits behind "More rules".
  const leads = (key: string) =>
    key === focus || (mode === 'edit' && isSaid(rules[key]))
  const all = descriptor?.restrictions ?? []
  const lead = all.filter((d) => leads(d.key))
  const more = all.filter((d) => !leads(d.key))
  const renderRule = (desc: (typeof all)[number]) => {
    const Control = CONTROLS[desc.control]
    return Control ? (
      <Control
        key={desc.key}
        desc={desc}
        rules={rules}
        set={setRule}
        problem={setProblem}
        ctx={ctx}
      />
    ) : (
      <p key={desc.key} className="text-xs text-fg-subtle">
        {desc.label} can't be edited here yet.
      </p>
    )
  }

  return (
    <div className="space-y-7">
      <section aria-label="Identity" className="space-y-4">
        {mode === 'create' && (
          <p className="flex items-baseline gap-3 text-sm text-fg-muted">
            <span>
              Kind:{' '}
              <span className="font-medium text-fg">
                {descriptor?.label ?? type}
              </span>
            </span>
            {props.mode === 'create' && props.onChangeKind && (
              <Button size="sm" variant="link" onClick={props.onChangeKind}>
                Change
              </Button>
            )}
          </p>
        )}
        <FormGrid>
          <NameLabelFields
            kind="Field"
            value={{ label, name }}
            onChange={(next) => {
              setLabel(next.label)
              setName(next.name)
            }}
            // An existing name is what workflows reference: never re-derive it.
            deriveName={mode === 'create'}
            onEnter={submit}
            autoFocus
          />
          <AreaField
            label="Description"
            span={12}
            size="sm"
            rows={2}
            value={description}
            onValue={setDescription}
            placeholder="What it holds"
          />
        </FormGrid>
        {!descriptor?.computed && (
          <CheckRow
            compact
            title="Required"
            description="Every record must have a value here."
            checked={required}
            onChange={setRequired}
          />
        )}
        {editing && (
          <FieldIndexRow schemaName={schemaName} fieldName={editing.name} />
        )}
        {mode === 'create' && descriptor?.supports_default !== false && (
          <TextField
            label="Default value"
            span={6}
            value={defaultVal}
            onValue={setDefaultVal}
            placeholder="None"
            className="max-w-sm"
          />
        )}
      </section>

      {!descriptor && <Skeleton className="h-16 w-full" />}
      {lead.length > 0 && (
        <section aria-label="Rules" className="space-y-5">
          {lead.map(renderRule)}
        </section>
      )}
      {descriptor && (
        <Disclosure
          summary={more.length > 0 ? 'More rules' : 'More'}
          defaultOpen={false}
          className="rounded-md border border-border"
        >
          <div className="space-y-5 px-4 pb-4 pt-2">
            {more.map(renderRule)}
            <TextField
              label="Term"
              info="The concept this field stands for in a shared vocabulary, as a web address."
              size="sm"
              value={term}
              onValue={setTerm}
              placeholder="https://…"
              className="max-w-xl"
            />
          </div>
        </Disclosure>
      )}

      {(problemList.length > 0 || mutation.error) && (
        <ul role="alert" className="space-y-0.5 text-sm text-danger">
          {problemList.map((p) => (
            <li key={p}>{p}</li>
          ))}
          {mutation.error && <li>{errorMessage(mutation.error)}</li>}
        </ul>
      )}

      {leftBehind && (leftBehind.breaks_rule > 0 || leftBehind.blank > 0) && (
        <FieldCheckWarning
          check={leftBehind}
          schemaName={schemaName}
          fieldName={editing!.name}
        />
      )}

      <div className="flex flex-wrap items-center gap-3 border-t border-border pt-5">
        <Button
          variant="primary"
          onClick={submit}
          disabled={
            mutation.isPending || !canSubmit || (mode === 'edit' && !dirty)
          }
        >
          {mode === 'create'
            ? mutation.isPending
              ? 'Adding…'
              : 'Add field'
            : mutation.isPending
              ? 'Saving…'
              : 'Save changes'}
        </Button>
        <Button onClick={() => onDone()}>
          {mode === 'edit' && dirty ? 'Discard changes' : 'Cancel'}
        </Button>
        {mode === 'edit' && onRemove && (
          <Button
            variant="ghost"
            className="ml-auto text-danger"
            onClick={onRemove}
          >
            Remove field…
          </Button>
        )}
      </div>
    </div>
  )
}

/** What saving these rules would leave behind: records whose values they
 * refuse (kept as they are, but not savable until put right) and records
 * that leave a now-required field empty, with a few named and a way to the
 * data check that lists them all. */
function FieldCheckWarning({
  check,
  schemaName,
  fieldName,
}: {
  check: FieldCheck
  schemaName: string
  fieldName: string
}) {
  const parts = [
    check.breaks_rule > 0 &&
      `${countOf(check.breaks_rule, 'record')} no longer pass${check.breaks_rule === 1 ? 'es' : ''} these rules`,
    check.blank > 0 &&
      `${check.blank.toLocaleString()} leave${check.blank === 1 ? 's' : ''} this field empty`,
  ].filter(Boolean)
  const issue = check.breaks_rule > 0 ? 'breaks_rule' : 'blank'
  const seeAll = `/collections?${new URLSearchParams({
    tab: 'records',
    schema: schemaName,
    show: 'checks',
    'chk.issue': issue,
    'chk.field': fieldName,
  })}`
  return (
    <div
      role="status"
      className="space-y-2 rounded-md border border-attention-muted bg-attention-subtle p-3 text-sm"
    >
      <p>
        <span className="font-medium">{parts.join(', and ')}.</span> They are
        kept as they are; an edit that changes one must put it right.
      </p>
      {check.examples.length > 0 && (
        <ul className="space-y-0.5">
          {check.examples.map((e) => (
            <li key={e.record_id}>
              <Link
                className="text-accent hover:underline"
                to={`/records/${e.record_id}`}
              >
                {e.record_name ?? e.record_id.slice(0, 8)}
              </Link>{' '}
              <span className="text-fg-muted">{e.message}</span>
            </li>
          ))}
        </ul>
      )}
      {check.partial && (
        <p className="text-fg-muted">
          This copy holds only some of the records; the server may find more.
        </p>
      )}
      <p className="text-fg-muted">
        Once saved,{' '}
        <Link className="text-accent hover:underline" to={seeAll}>
          see them all
        </Link>{' '}
        to put them right.
      </p>
    </div>
  )
}
