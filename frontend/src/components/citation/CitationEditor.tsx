import { useState } from 'react'
import type {
  Affiliation,
  Citation,
  Funding,
  Licence,
  Party,
} from '../../api/citation'
import {
  Button,
  Card,
  FormError,
  IconButton,
  Page,
  useToast,
  Options,
  TextField,
  AreaField,
  SelectField,
} from '../ui'
import { Plus, Trash2 } from '../ui/icons'
import { useCitationLists } from '../../hooks/useCitation'
import { usePermissions } from '../../hooks/useMe'
import { errorMessage } from '../../lib/errors'
import { useLeaveGuard } from '../../hooks/useLeaveGuard'

const NEW_PERSON: Party = { type: 'person', given: '', family: '' }

/** A citation in one box per part: the project's (`about`: with its title
 * and description) or a release's frozen copy. The page around it says
 * which. `save` sends the whole citation and resolves to what was saved. */
export function CitationEditor({
  initial,
  about,
  breadcrumbs,
  title,
  info,
  note,
  save: send,
  saving,
  error,
}: {
  initial: Citation
  about: boolean
  breadcrumbs: { label: string; to?: string }[]
  title: string
  info: string
  note?: React.ReactNode
  save: (c: Citation) => Promise<Citation>
  saving: boolean
  error: unknown
}) {
  const lists = useCitationLists().data
  const toast = useToast()
  const { can, why } = usePermissions()
  const allowed = can('release')
  const [draft, setDraft] = useState<Citation>(initial)
  const [keywords, setKeywords] = useState(initial.keywords.join(', '))
  // What was last saved (or first shown): leaving with anything else typed
  // asks first, so a long list of authors is not lost to a stray click.
  const [clean, setClean] = useState(() =>
    JSON.stringify([initial, initial.keywords.join(', ')]),
  )
  const leaveQuestion = useLeaveGuard(
    JSON.stringify([draft, keywords]) !== clean,
  )

  const set = (patch: Partial<Citation>) =>
    setDraft((d) => ({ ...d, ...patch }))

  function save() {
    const { title: t, description: d, ...frozen } = draft
    const body = {
      ...(about ? { ...frozen, title: t, description: d } : frozen),
      funding: draft.funding.map(
        ({ funder_id_type: _derived, ...f }) => f as Funding,
      ),
      keywords: keywords
        .split(',')
        .map((k) => k.trim())
        .filter(Boolean),
    } as Citation
    send(body).then(
      (saved) => {
        setDraft(saved)
        setKeywords(saved.keywords.join(', '))
        setClean(JSON.stringify([saved, saved.keywords.join(', ')]))
        toast.success('Citation saved')
      },
      () => undefined,
    )
  }

  return (
    <Page
      breadcrumbs={breadcrumbs}
      title={title}
      info={info}
      action={
        <Button
          variant="primary"
          disabled={!allowed || saving}
          title={allowed ? undefined : why('release')}
          onClick={save}
        >
          Save
        </Button>
      }
    >
      <div className="space-y-4">
        {note && <p className="text-sm text-fg-muted">{note}</p>}
        {error != null && <FormError message={errorMessage(error)} />}
        <Card title="About">
          <div className="space-y-3 text-sm">
            {about && (
              <>
                <TextField
                  label="Title"
                  value={draft.title}
                  onValue={(v) => set({ title: v })}
                />
                <AreaField
                  label="Description"
                  rows={3}
                  value={draft.description ?? ''}
                  onValue={(v) => set({ description: v })}
                />
              </>
            )}
            <div className="grid gap-3 sm:grid-cols-3">
              <TextField
                label="Keywords"
                info="Separated by commas."
                value={keywords}
                onValue={setKeywords}
              />
              <TextField
                label="Language"
                info="A tag such as en, fr or pt-BR."
                value={draft.language ?? ''}
                onValue={(v) => set({ language: v })}
              />
              <TextField
                label="Publisher"
                info="Who publishes it. Left blank, a deposit at Zenodo says Zenodo."
                value={draft.publisher ?? ''}
                onValue={(v) => set({ publisher: v })}
              />
            </div>
          </div>
        </Card>

        <PeopleCard
          title="Authors"
          people={draft.creators}
          onChange={(creators) => set({ creators })}
        />
        <PeopleCard
          title="Contributors"
          people={draft.contributors}
          roles={lists?.roles ?? []}
          onChange={(contributors) => set({ contributors })}
        />

        <LicenceCard
          licence={draft.licence}
          known={lists?.licences ?? {}}
          onChange={(licence) => set({ licence })}
        />

        <EntriesCard
          title="Funding"
          entries={draft.funding}
          added={{ funder_name: '' }}
          removes="funding"
          onChange={(funding) => set({ funding })}
          row={(f, change, hideLabel, remove) => (
            <>
              {FUNDING.map(({ key, label, info }) => (
                <TextField
                  key={key}
                  label={label}
                  info={info}
                  hideLabel={hideLabel}
                  value={f[key] ?? ''}
                  onValue={(v) => change({ [key]: v })}
                />
              ))}
              {remove}
            </>
          )}
        />
        <EntriesCard
          title="Related works"
          info="Papers, data or software this data relates to."
          entries={draft.related_identifiers}
          added={{ relation: 'IsSupplementTo', identifier: '', scheme: 'DOI' }}
          removes="related work"
          onChange={(related_identifiers) => set({ related_identifiers })}
          row={(r, change, hideLabel, remove) => (
            <>
              <SelectField
                label="This data"
                hideLabel={hideLabel}
                value={r.relation}
                onValue={(relation) => change({ relation })}
              >
                <Options of={lists?.relations} />
              </SelectField>
              <SelectField
                label="Kind of id"
                hideLabel={hideLabel}
                value={r.scheme}
                onValue={(scheme) => change({ scheme })}
              >
                <Options of={lists?.schemes} />
              </SelectField>
              <TextField
                label="Identifier"
                hideLabel={hideLabel}
                value={r.identifier}
                onValue={(identifier) => change({ identifier })}
              />
              {remove}
            </>
          )}
        />
      </div>
      {leaveQuestion}
    </Page>
  )
}

/** A list of entries changed one at a time: `row` draws one, given how to
 * change it. */
function EntriesCard<T>({
  title,
  info,
  entries,
  added,
  removes,
  // Wraps on a narrow screen, so no field or Remove button is pushed off it.
  rowClass = 'flex flex-wrap items-end gap-2',
  onChange,
  row,
}: {
  title: string
  info?: string
  entries: T[]
  /** What Add adds. */
  added: T
  /** What a row is, for its Remove button. */
  removes: string
  rowClass?: string
  onChange: (next: T[]) => void
  row: (
    entry: T,
    set: (patch: Partial<T>) => void,
    /** The labels stand over the first row only. */
    hideLabel: boolean,
    remove: React.ReactNode,
  ) => React.ReactNode
}) {
  return (
    <Card
      title={title}
      count={entries.length}
      info={info}
      action={
        <Button size="sm" onClick={() => onChange([...entries, added])}>
          <Plus className="h-4 w-4" aria-hidden="true" /> Add
        </Button>
      }
    >
      {entries.length === 0 ? (
        <p className="text-sm text-fg-muted">None yet.</p>
      ) : (
        <ul className="divide-y divide-border text-sm">
          {entries.map((entry, i) => (
            <li key={i} className={`${rowClass} py-3 first:pt-0 last:pb-0`}>
              {row(
                entry,
                (patch) => onChange(replace(entries, i, patch)),
                i > 0,
                <Remove
                  what={removes}
                  list={entries}
                  i={i}
                  onChange={onChange}
                />,
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function Remove<T>({
  what,
  list,
  i,
  onChange,
}: {
  what: string
  list: T[]
  i: number
  onChange: (next: T[]) => void
}) {
  return (
    <IconButton
      icon={Trash2}
      variant="subtle"
      aria-label={`Remove ${what} ${i + 1}`}
      onClick={() => onChange(list.filter((_, j) => j !== i))}
    />
  )
}

function replace<T>(list: T[], i: number, patch: Partial<T>): T[] {
  return list.map((x, j) => (j === i ? { ...x, ...patch } : x))
}

/** Authors or contributors, in order: a person (given and family names,
 * ORCID) or an organisation, where each works, and (contributors) what they
 * did. */
function PeopleCard({
  title,
  people,
  roles,
  onChange,
}: {
  title: string
  people: Party[]
  roles?: string[]
  onChange: (next: Party[]) => void
}) {
  return (
    <EntriesCard
      title={title}
      entries={people}
      added={roles ? { ...NEW_PERSON, role: roles[0] ?? '' } : NEW_PERSON}
      removes={title.toLowerCase()}
      rowClass="space-y-2"
      onChange={onChange}
      row={(p, set, hideLabel, remove) => (
        <>
          <div className="flex flex-wrap items-end gap-2">
            <SelectField
              label="Kind"
              hideLabel={hideLabel}
              value={p.type}
              onValue={(v) => set({ type: v as Party['type'] })}
            >
              <option value="person">Person</option>
              <option value="organisation">Organisation</option>
            </SelectField>
            {p.type === 'person' ? (
              <>
                <TextField
                  label="Given names"
                  hideLabel={hideLabel}
                  value={p.given ?? ''}
                  onValue={(given) => set({ given })}
                />
                <TextField
                  label="Family name"
                  hideLabel={hideLabel}
                  value={p.family ?? ''}
                  onValue={(family) => set({ family })}
                />
                <TextField
                  label="ORCID"
                  hideLabel={hideLabel}
                  info="e.g. 0000-0002-1825-0097"
                  value={p.orcid ?? ''}
                  onValue={(orcid) => set({ orcid })}
                />
              </>
            ) : (
              <TextField
                label="Name"
                hideLabel={hideLabel}
                value={p.name ?? ''}
                onValue={(name) => set({ name })}
              />
            )}
            {roles && (
              <SelectField
                label="Role"
                hideLabel={hideLabel}
                value={p.role ?? ''}
                onValue={(role) => set({ role })}
              >
                <Options of={roles} />
              </SelectField>
            )}
            {remove}
          </div>
          <Affiliations
            list={p.affiliations ?? []}
            onChange={(affiliations) => set({ affiliations })}
          />
        </>
      )}
    />
  )
}

function Affiliations({
  list,
  onChange,
}: {
  list: Affiliation[]
  onChange: (next: Affiliation[]) => void
}) {
  return (
    <div className="space-y-2 pl-4">
      {list.map((a, i) => (
        <div key={i} className="flex flex-wrap items-end gap-2">
          <TextField
            label="Works at"
            value={a.name}
            onValue={(name) => onChange(replace(list, i, { name }))}
          />
          <TextField
            label="ROR id"
            info="e.g. https://ror.org/02mhbdp94"
            value={a.ror ?? ''}
            onValue={(ror) => onChange(replace(list, i, { ror }))}
          />
          <Remove what="affiliation" list={list} i={i} onChange={onChange} />
        </div>
      ))}
      <Button
        size="sm"
        variant="ghost"
        onClick={() => onChange([...list, { name: '' }])}
      >
        <Plus className="h-4 w-4" aria-hidden="true" /> Add where they work
      </Button>
    </div>
  )
}

const FUNDING: { key: keyof Funding; label: string; info?: string }[] = [
  { key: 'funder_name', label: 'Funder' },
  {
    key: 'funder_id',
    label: 'Funder id',
    info: 'A ROR id or a Crossref Funder ID (10.13039/...).',
  },
  { key: 'award_number', label: 'Grant number' },
  { key: 'award_title', label: 'Grant title' },
  { key: 'award_uri', label: 'Grant address' },
]

const OTHER = ''

/** A licence civex knows by id brings its own name and address (shown, not
 * typed); another is given by its name and address. Changing the choice
 * clears what the last one said. */
function LicenceCard({
  licence,
  known,
  onChange,
}: {
  licence: Licence | null
  known: Record<string, string>
  onChange: (next: Licence | null) => void
}) {
  const id = licence?.spdx_id ?? OTHER
  return (
    <Card title="Licence">
      <div className="grid gap-3 text-sm sm:grid-cols-3">
        <SelectField
          label="Licence"
          value={id}
          onValue={(v) =>
            onChange(v === OTHER ? { name: '', url: '' } : { spdx_id: v })
          }
        >
          <option value={OTHER}>Another licence</option>
          <Options
            of={Object.entries(known)}
            by={([k, name]) => [k, `${name} (${k})`]}
          />
        </SelectField>
        {id === OTHER ? (
          <>
            <TextField
              label="Name"
              value={licence?.name ?? ''}
              onValue={(v) => onChange({ ...licence, name: v })}
            />
            <TextField
              label="Address"
              value={licence?.url ?? ''}
              onValue={(v) => onChange({ ...licence, url: v })}
            />
          </>
        ) : (
          licence?.url && (
            <p className="min-w-0 self-end break-words text-fg-muted sm:col-span-2">
              <a className="text-accent underline" href={licence.url}>
                {licence.url}
              </a>
            </p>
          )
        )}
      </div>
    </Card>
  )
}
