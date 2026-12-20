import { useState } from 'react'
import type {
  Affiliation,
  Citation,
  Funding,
  Party,
  RelatedIdentifier,
} from '../api/citation'
import {
  Button,
  Card,
  DetailSkeleton,
  ErrorState,
  Field,
  FormError,
  IconButton,
  Input,
  Page,
  Select,
  Textarea,
  useToast,
} from '../components/ui'
import { Plus, Trash2 } from '../components/ui/icons'
import {
  useCitation,
  useCitationLists,
  useUpdateCitation,
} from '../hooks/useCitation'
import { usePermissions } from '../hooks/useMe'
import { errorMessage } from '../lib/errors'

const NEW_PERSON: Party = { type: 'person', given: '', family: '' }

/** The project's citation: who made the data, its licence, who paid, and
 * related works. A full page, one box per part; each release made from now
 * on freezes a copy of it. */
export default function CitationPage() {
  const { data, isLoading, error } = useCitation()
  if (!data) {
    return (
      <Page
        breadcrumbs={TRAIL}
        title="Citation"
        loading={isLoading ? <DetailSkeleton /> : undefined}
        error={error ? <ErrorState message={errorMessage(error)} /> : undefined}
      />
    )
  }
  return <CitationForm initial={data} />
}

const TRAIL = [{ label: 'Releases', to: '/releases' }, { label: 'Citation' }]

function CitationForm({ initial }: { initial: Citation }) {
  const lists = useCitationLists().data
  const update = useUpdateCitation()
  const toast = useToast()
  const { can, why } = usePermissions()
  const allowed = can('release')
  const [draft, setDraft] = useState<Citation>(initial)
  const [keywords, setKeywords] = useState(initial.keywords.join(', '))

  const set = (patch: Partial<Citation>) =>
    setDraft((d) => ({ ...d, ...patch }))

  function save() {
    update.mutate(
      {
        ...draft,
        funding: draft.funding.map(
          ({ funder_id_type: _derived, ...f }) => f as Funding,
        ),
        keywords: keywords
          .split(',')
          .map((k) => k.trim())
          .filter(Boolean),
      },
      {
        onSuccess: (saved) => {
          setDraft(saved)
          setKeywords(saved.keywords.join(', '))
          toast.success('Citation saved')
        },
      },
    )
  }

  return (
    <Page
      breadcrumbs={TRAIL}
      title="Citation"
      info="What a citation of this project's data says. Each release made from now on keeps a copy of it, frozen when it is made."
      action={
        <Button
          variant="primary"
          disabled={!allowed || update.isPending}
          title={allowed ? undefined : why('release')}
          onClick={save}
        >
          Save
        </Button>
      }
    >
      <div className="space-y-4">
        {update.error && <FormError message={errorMessage(update.error)} />}
        <Card title="About">
          <div className="space-y-3 text-sm">
            <Field label="Title">
              <Input
                value={draft.title}
                onChange={(e) => set({ title: e.target.value })}
              />
            </Field>
            <Field label="Description">
              <Textarea
                rows={3}
                value={draft.description ?? ''}
                onChange={(e) => set({ description: e.target.value })}
              />
            </Field>
            <div className="grid grid-cols-3 gap-3">
              <Field label="Keywords" info="Separated by commas.">
                <Input
                  value={keywords}
                  onChange={(e) => setKeywords(e.target.value)}
                />
              </Field>
              <Field label="Language" info="A tag such as en, fr or pt-BR.">
                <Input
                  value={draft.language ?? ''}
                  onChange={(e) => set({ language: e.target.value })}
                />
              </Field>
              <Field
                label="Publisher"
                info="Who publishes it. Left blank, a deposit at Zenodo says Zenodo."
              >
                <Input
                  value={draft.publisher ?? ''}
                  onChange={(e) => set({ publisher: e.target.value })}
                />
              </Field>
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

        <Card
          title="Licence"
          info="An SPDX id such as CC-BY-4.0, or the licence's name and address."
        >
          <div className="grid grid-cols-3 gap-3 text-sm">
            <Field label="SPDX id">
              <Input
                list="citation-licences"
                value={draft.licence?.spdx_id ?? ''}
                onChange={(e) =>
                  set({
                    licence: { ...draft.licence, spdx_id: e.target.value },
                  })
                }
              />
            </Field>
            <Field label="Name">
              <Input
                value={draft.licence?.name ?? ''}
                onChange={(e) =>
                  set({ licence: { ...draft.licence, name: e.target.value } })
                }
              />
            </Field>
            <Field label="Address">
              <Input
                value={draft.licence?.url ?? ''}
                onChange={(e) =>
                  set({ licence: { ...draft.licence, url: e.target.value } })
                }
              />
            </Field>
            <datalist id="citation-licences">
              {Object.entries(lists?.licences ?? {}).map(([id, name]) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
            </datalist>
          </div>
        </Card>

        <FundingCard
          funding={draft.funding}
          onChange={(funding) => set({ funding })}
        />
        <RelatedCard
          related={draft.related_identifiers}
          relations={lists?.relations ?? []}
          schemes={lists?.schemes ?? []}
          onChange={(related_identifiers) => set({ related_identifiers })}
        />
      </div>
    </Page>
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
  const contributor = roles !== undefined
  return (
    <Card
      title={title}
      count={people.length}
      action={
        <Button
          size="sm"
          onClick={() =>
            onChange([
              ...people,
              contributor
                ? { ...NEW_PERSON, roles: [roles[0] ?? ''] }
                : NEW_PERSON,
            ])
          }
        >
          <Plus className="h-4 w-4" aria-hidden="true" /> Add
        </Button>
      }
    >
      {people.length === 0 ? (
        <p className="text-sm text-fg-muted">None yet.</p>
      ) : (
        <ul className="divide-y divide-border text-sm">
          {people.map((p, i) => (
            <li key={i} className="space-y-2 py-3 first:pt-0 last:pb-0">
              <div className="flex items-end gap-2">
                <Field label="Kind" hideLabel={i > 0}>
                  <Select
                    value={p.type}
                    onChange={(e) =>
                      onChange(
                        replace(people, i, {
                          type: e.target.value as Party['type'],
                        }),
                      )
                    }
                  >
                    <option value="person">Person</option>
                    <option value="organisation">Organisation</option>
                  </Select>
                </Field>
                {p.type === 'person' ? (
                  <>
                    <Field label="Given names" hideLabel={i > 0}>
                      <Input
                        value={p.given ?? ''}
                        onChange={(e) =>
                          onChange(
                            replace(people, i, { given: e.target.value }),
                          )
                        }
                      />
                    </Field>
                    <Field label="Family name" hideLabel={i > 0}>
                      <Input
                        value={p.family ?? ''}
                        onChange={(e) =>
                          onChange(
                            replace(people, i, { family: e.target.value }),
                          )
                        }
                      />
                    </Field>
                    <Field
                      label="ORCID"
                      hideLabel={i > 0}
                      info="e.g. 0000-0002-1825-0097"
                    >
                      <Input
                        value={p.orcid ?? ''}
                        onChange={(e) =>
                          onChange(
                            replace(people, i, { orcid: e.target.value }),
                          )
                        }
                      />
                    </Field>
                  </>
                ) : (
                  <Field label="Name" hideLabel={i > 0}>
                    <Input
                      value={p.name ?? ''}
                      onChange={(e) =>
                        onChange(replace(people, i, { name: e.target.value }))
                      }
                    />
                  </Field>
                )}
                {roles !== undefined && (
                  <Field label="Role" hideLabel={i > 0}>
                    <Select
                      value={p.roles?.[0] ?? ''}
                      onChange={(e) =>
                        onChange(
                          replace(people, i, { roles: [e.target.value] }),
                        )
                      }
                    >
                      {roles.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </Select>
                  </Field>
                )}
                <IconButton
                  icon={Trash2}
                  variant="subtle"
                  aria-label={`Remove ${title.toLowerCase()} ${i + 1}`}
                  onClick={() => onChange(people.filter((_, j) => j !== i))}
                />
              </div>
              <Affiliations
                list={p.affiliations ?? []}
                onChange={(affiliations) =>
                  onChange(replace(people, i, { affiliations }))
                }
              />
            </li>
          ))}
        </ul>
      )}
    </Card>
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
        <div key={i} className="flex items-end gap-2">
          <Field label="Works at">
            <Input
              value={a.name}
              onChange={(e) =>
                onChange(replace(list, i, { name: e.target.value }))
              }
            />
          </Field>
          <Field label="ROR id" info="e.g. https://ror.org/02mhbdp94">
            <Input
              value={a.ror ?? ''}
              onChange={(e) =>
                onChange(replace(list, i, { ror: e.target.value }))
              }
            />
          </Field>
          <IconButton
            icon={Trash2}
            variant="subtle"
            aria-label={`Remove affiliation ${i + 1}`}
            onClick={() => onChange(list.filter((_, j) => j !== i))}
          />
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

function FundingCard({
  funding,
  onChange,
}: {
  funding: Funding[]
  onChange: (next: Funding[]) => void
}) {
  return (
    <Card
      title="Funding"
      count={funding.length}
      action={
        <Button
          size="sm"
          onClick={() => onChange([...funding, { funder_name: '' }])}
        >
          <Plus className="h-4 w-4" aria-hidden="true" /> Add
        </Button>
      }
    >
      {funding.length === 0 ? (
        <p className="text-sm text-fg-muted">None yet.</p>
      ) : (
        <ul className="divide-y divide-border text-sm">
          {funding.map((f, i) => (
            <li
              key={i}
              className="flex items-end gap-2 py-3 first:pt-0 last:pb-0"
            >
              <Field label="Funder" hideLabel={i > 0}>
                <Input
                  value={f.funder_name}
                  onChange={(e) =>
                    onChange(
                      replace(funding, i, { funder_name: e.target.value }),
                    )
                  }
                />
              </Field>
              <Field
                label="Funder id"
                hideLabel={i > 0}
                info="A ROR id or a Crossref Funder ID (10.13039/...)."
              >
                <Input
                  value={f.funder_id ?? ''}
                  onChange={(e) =>
                    onChange(replace(funding, i, { funder_id: e.target.value }))
                  }
                />
              </Field>
              <Field label="Grant number" hideLabel={i > 0}>
                <Input
                  value={f.award_number ?? ''}
                  onChange={(e) =>
                    onChange(
                      replace(funding, i, { award_number: e.target.value }),
                    )
                  }
                />
              </Field>
              <Field label="Grant title" hideLabel={i > 0}>
                <Input
                  value={f.award_title ?? ''}
                  onChange={(e) =>
                    onChange(
                      replace(funding, i, { award_title: e.target.value }),
                    )
                  }
                />
              </Field>
              <Field label="Grant address" hideLabel={i > 0}>
                <Input
                  value={f.award_uri ?? ''}
                  onChange={(e) =>
                    onChange(replace(funding, i, { award_uri: e.target.value }))
                  }
                />
              </Field>
              <IconButton
                icon={Trash2}
                variant="subtle"
                aria-label={`Remove funding ${i + 1}`}
                onClick={() => onChange(funding.filter((_, j) => j !== i))}
              />
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function RelatedCard({
  related,
  relations,
  schemes,
  onChange,
}: {
  related: RelatedIdentifier[]
  relations: string[]
  schemes: string[]
  onChange: (next: RelatedIdentifier[]) => void
}) {
  return (
    <Card
      title="Related works"
      count={related.length}
      info="Papers, data or software this data relates to."
      action={
        <Button
          size="sm"
          onClick={() =>
            onChange([
              ...related,
              { relation: 'IsSupplementTo', identifier: '', scheme: 'DOI' },
            ])
          }
        >
          <Plus className="h-4 w-4" aria-hidden="true" /> Add
        </Button>
      }
    >
      {related.length === 0 ? (
        <p className="text-sm text-fg-muted">None yet.</p>
      ) : (
        <ul className="divide-y divide-border text-sm">
          {related.map((r, i) => (
            <li
              key={i}
              className="flex items-end gap-2 py-3 first:pt-0 last:pb-0"
            >
              <Field label="This data" hideLabel={i > 0}>
                <Select
                  value={r.relation}
                  onChange={(e) =>
                    onChange(replace(related, i, { relation: e.target.value }))
                  }
                >
                  {relations.map((x) => (
                    <option key={x} value={x}>
                      {x}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Kind of id" hideLabel={i > 0}>
                <Select
                  value={r.scheme}
                  onChange={(e) =>
                    onChange(replace(related, i, { scheme: e.target.value }))
                  }
                >
                  {schemes.map((x) => (
                    <option key={x} value={x}>
                      {x}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Identifier" hideLabel={i > 0}>
                <Input
                  value={r.identifier}
                  onChange={(e) =>
                    onChange(
                      replace(related, i, { identifier: e.target.value }),
                    )
                  }
                />
              </Field>
              <IconButton
                icon={Trash2}
                variant="subtle"
                aria-label={`Remove related work ${i + 1}`}
                onClick={() => onChange(related.filter((_, j) => j !== i))}
              />
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}
