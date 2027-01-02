import { useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import { useSchemas, useCreateSchema } from '../hooks/useSchemas'
import {
  Badge,
  Button,
  CreateResourceModal,
  MonoId,
  Page,
  Problem,
  DataTable,
  Options,
  SelectField,
} from '../components/ui'
import { displayLabel } from '../utils/naming'
import { pluralise } from '../lib/utils'
import { errorMessage } from '../lib/errors'

function CreateSchemaModal({
  onClose,
  initialParent = '',
}: {
  onClose: () => void
  /** The schema the new one goes inside, when New schema… was pressed in a record. */
  initialParent?: string
}) {
  const [parent, setParent] = useState(initialParent)
  const create = useCreateSchema()
  const { data: schemas } = useSchemas()
  const navigate = useNavigate()
  const made = useRef<string | null>(null)

  return (
    <CreateResourceModal
      resourceLabel="schema"
      slugKind="Schema"
      onClose={() => {
        onClose()
        // Next come its fields: the schema's own page. Last, since closing may
        // clear the address, which would lead back to the list.
        if (made.current) navigate(`/schemas/${made.current}`)
      }}
      isPending={create.isPending}
      error={create.error}
      onSubmit={async ({ name, label, description }) => {
        const created = await create.mutateAsync({
          name,
          label: label || undefined,
          description: description || undefined,
          parent: parent || undefined,
        })
        made.current = created.id
      }}
      extraFields={
        <SelectField
          label="Goes inside (optional)"
          info="Records of this type sit inside a record of the type you pick here (a Sample inside a Visit), and can use its fields."
          value={parent}
          onValue={setParent}
          className="w-full"
        >
          <option value="">None</option>
          <Options
            of={schemas}
            by={(s) => [s.name, displayLabel(s.name, s.label)]}
          />
        </SelectField>
      }
    />
  )
}

export default function SchemasPage() {
  const { data, isLoading, error } = useSchemas()
  const [params, setParams] = useSearchParams()
  // `?new=1&parent=` is New schema… from a list of records:
  // the dialog opens with that context, and closing it clears the address.
  const fromList = params.get('new') === '1'
  const [showCreate, setShowCreate] = useState(false)
  const creating = showCreate || fromList
  const closeCreate = () => {
    setShowCreate(false)
    if (fromList) setParams({}, { replace: true })
  }

  const labelById = Object.fromEntries(
    (data ?? []).map((s) => [s.id, displayLabel(s.name, s.label)]),
  )

  return (
    <Page
      title="Schemas"
      info="A schema is a blank form: the fields a kind of thing has. You design it once, then add a record every time you have another one."
      action={
        <Button variant="primary" onClick={() => setShowCreate(true)}>
          New schema
        </Button>
      }
    >
      {creating && (
        <CreateSchemaModal
          onClose={closeCreate}
          initialParent={params.get('parent') ?? ''}
        />
      )}

      <Problem of={data && error} />
      <DataTable
        layout="auto"
        columns={[
          {
            key: 'name',
            header: 'Name',
            render: (s) => (
              <>
                <span className="font-medium">
                  {displayLabel(s.name, s.label)}
                </span>
                <span className="block font-mono text-xs text-fg-subtle">
                  {s.name}
                </span>
              </>
            ),
          },
          {
            key: 'parent',
            header: 'Goes inside',
            render: (s) =>
              s.parent_id ? (
                <Badge variant="accent">{labelById[s.parent_id] ?? '—'}</Badge>
              ) : (
                <span className="text-fg-subtle">—</span>
              ),
          },
          {
            key: 'fields',
            header: 'Fields',
            render: (s) => <Badge>{pluralise(s.fields.length, 'field')}</Badge>,
          },
          {
            key: 'description',
            header: 'Description',
            className: 'text-fg-muted',
            render: (s) => s.description ?? '',
          },
          {
            key: 'id',
            header: 'ID',
            width: '7rem',
            render: (s) => <MonoId id={s.id} />,
          },
        ]}
        rows={data ?? []}
        getRowId={(s) => s.id}
        rowHref={(s) => `/schemas/${s.id}`}
        isLoading={isLoading}
        error={error && !data ? errorMessage(error) : undefined}
        emptyTitle="No schemas yet"
        emptyMessage="Make one here, or from a collection's page."
        emptyAction={
          <Button variant="primary" onClick={() => setShowCreate(true)}>
            New schema
          </Button>
        }
      />
    </Page>
  )
}
