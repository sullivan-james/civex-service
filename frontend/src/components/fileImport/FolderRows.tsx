import { useState } from 'react'
import { type Schema } from '../../api/schemas'
import { type Plan } from './plan'
import {
  type Choice,
  type FolderGroup,
  type FolderItem,
  type Tally,
  type TreeRow,
} from '../../api/fileImports'
import { Button, Subheading } from '../ui'
import { MakeDialog } from './MakeDialog'
import { Row, Rows } from './Row'
import { What } from './What'
import { Links } from './FolderLinks'
import { PatternRow } from './PatternRow'
import { NEW_KIND, fieldLabel, labelOf, type Looked, counted } from './labels'
import {
  idOf,
  optionsFor,
  rowFor,
  say,
  choiceOf,
  kindsIn,
  readsItself,
} from './tree'

/** More folders than this in a group are first said all together. */
const MANY = 5

/** What a group's folders are in, said plainly. */
function titleOf(group: FolderGroup, look: Looked, schemas: Schema[]) {
  if (!group.key) return 'In the folder you chose'
  if (group.key.endsWith('/in')) return 'In each of those folders'
  const [kind, field] = group.key.split('.')
  return look.naming[kind] === field
    ? `In each ${labelOf(kind, schemas)}`
    : `In each ${fieldLabel(group.key, schemas)} folder`
}

export function GroupRows({
  group,
  look,
  plan,
  schemas,
  onPlan,
}: {
  group: FolderGroup
  look: Looked
  plan: Plan
  schemas: Schema[]
  onPlan: (next: Plan) => void
}) {
  const [apart, setApart] = useState<boolean | null>(null)
  const [making, setMaking] = useState<{
    items: FolderItem[]
    kind: boolean
    then: (choice: Choice) => void
  } | null>(null)
  const tree = plan.tree ?? {}
  const rows = tree[group.key] ?? []
  const folders = group.items.filter((i) => !i.file)
  const every = { how: 'all', match: '', file: false } as const
  const rest = rowFor(tree, group.key, every)
  const together = folders.length > 1 && !(apart ?? folders.length <= MANY)
  const put = (row: TreeRow, at?: number) =>
    onPlan({ ...plan, tree: say(tree, group.key, row, at) })
  const asName = (i: FolderItem) => ({
    how: 'name' as const,
    match: i.name,
    file: i.file,
  })
  /** The row that says what an item is, as far as the answer here knows. */
  const saying = (i: FolderItem) => {
    const own = rowFor(tree, group.key, asName(i))
    const was = i.row === null ? undefined : look.tree[group.key]?.[i.row]
    if (own) return i.row === null && look.tree === plan.tree ? undefined : own
    return was && rows.find((r) => r.how === was.how && r.match === was.match)
  }
  const tally = (row: TreeRow): Tally | undefined =>
    group.rows[
      (look.tree[group.key] ?? []).findIndex(
        (r) =>
          r.how === row.how && r.match === row.match && r.file === row.file,
      )
    ]
  const options = (items: FolderItem[]) =>
    optionsFor(group, items, schemas, look.naming, tree)
  const make = (
    items: FolderItem[],
    value: string,
    then: (choice: Choice) => void,
  ) => setMaking({ items, kind: value === NEW_KIND, then })
  const says = (choice: Choice | undefined, t: Tally | undefined) => (
    <Says
      choice={choice}
      tally={t}
      group={group}
      plan={plan}
      schemas={schemas}
    />
  )
  const links = (choice: Choice | undefined, items: FolderItem[]) =>
    choice?.ref && (
      <Links
        field={idOf(choice)}
        label={fieldLabel(idOf(choice), schemas)}
        kind={choice.ref}
        names={items
          .map((i) => i.name)
          .filter((n) => look.links[idOf(choice)]?.[n] !== undefined)}
        found={look.links[idOf(choice)] ?? {}}
        plan={plan}
        onPlan={onPlan}
      />
    )

  // All together: what isn't that, or can't be, still has its own row.
  const listed = together
    ? group.items.filter(
        (i) =>
          i.file ||
          rowFor(tree, group.key, asName(i)) ||
          (rest && i.row === null),
      )
    : group.items
  return (
    <section className="space-y-2">
      <div className="flex min-h-8 flex-wrap items-center justify-between gap-2">
        <Subheading>{titleOf(group, look, schemas)}</Subheading>
        {folders.length > 1 && (
          <div className="flex gap-1">
            <Button
              size="sm"
              variant="ghost"
              onClick={() =>
                put(
                  { how: 'pattern', match: '', file: false, parts: [] },
                  rows.length,
                )
              }
            >
              Match by pattern
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => setApart(together)}
            >
              {together ? 'Set one by one' : 'Set all together'}
            </Button>
          </div>
        )}
      </div>
      <Rows>
        {rows.map(
          (row, at) =>
            row.how === 'pattern' && (
              <PatternRow
                key={at}
                row={row}
                reads={group.read[at] ?? []}
                tally={tally(row)}
                says={says(choiceOf(row), tally(row))}
                options={options(folders)}
                onRow={(next) => put(next, at)}
                onRemove={() =>
                  onPlan({
                    ...plan,
                    tree: {
                      ...tree,
                      [group.key]: rows.filter((_, i) => i !== at),
                    },
                  })
                }
                onMake={(value, then) => make(folders, value, then)}
              />
            ),
        )}
        {together && (
          <Row
            name={`All ${(folders.length + group.more).toLocaleString()} folders`}
            title={folders
              .slice(0, 20)
              .map((i) => i.name)
              .join(', ')}
            about={`${folders
              .slice(0, 2)
              .map((i) => i.name)
              .join(', ')}…`}
            says={says(choiceOf(rest), rest && tally(rest))}
            below={links(
              choiceOf(rest),
              folders.filter((i) => saying(i) === rest),
            )}
          >
            <What
              label="What all the folders are"
              choice={choiceOf(rest)}
              different={!rest && folders.some(saying)}
              options={options(folders)}
              kinds={!group.named.length}
              onMake={(value) =>
                make(folders, value, (c) => put({ ...every, parts: [c] }))
              }
              onChoice={(c) => put({ ...every, parts: c ? [c] : [] })}
            />
          </Row>
        )}
        {listed.map((i) => {
          const row = saying(i)
          const choice = choiceOf(row)
          const byPattern = row?.how === 'pattern'
          const own = asName(i)
          return (
            <Row
              key={`${i.file} ${i.name}`}
              name={i.file ? `${i.name || 'Other'} files` : i.name}
              about={counted(i.files, 'file')}
              says={says(choice, i)}
              below={!byPattern && links(choice, [i])}
            >
              <What
                label={`What ${i.name} is`}
                choice={byPattern ? undefined : choice}
                none={byPattern ? 'As the pattern says' : undefined}
                options={options([i])}
                kinds={!group.named.length}
                onMake={(value) =>
                  make([i], value, (c) => put({ ...own, parts: [c] }))
                }
                onChoice={(c) => put({ ...own, parts: c ? [c] : [] })}
              />
            </Row>
          )
        })}
        {!together && group.more > 0 && (
          <p className="px-3 py-2 text-sm text-fg-muted">
            And {group.more.toLocaleString()} more: set them all together, or
            match them by a pattern.
          </p>
        )}
      </Rows>
      {making && (
        <MakeDialog
          kinds={
            making.kind
              ? null
              : [
                  ...schemas.filter((s) => group.named.includes(s.name)),
                  ...kindsIn(group, schemas),
                ]
          }
          named={group.named}
          items={making.items}
          onClose={() => setMaking(null)}
          onMake={(c) => {
            making.then(c)
            setMaking(null)
          }}
        />
      )}
    </section>
  )
}

/** What a choice comes to, in a few words. */
function Says({
  choice,
  tally,
  group,
  plan,
  schemas,
}: {
  choice: Choice | undefined
  tally: Tally | undefined
  group: FolderGroup
  plan: Plan
  schemas: Schema[]
}) {
  if (!choice?.kind || !tally) return null
  const kind = labelOf(choice.kind, schemas)
  const field = fieldLabel(idOf(choice), schemas)
  if (tally.over)
    return (
      <div className="text-attention">
        {field} holds one file. {tally.over.toLocaleString()}{' '}
        {tally.over === 1 ? "doesn't" : "don't"} fit.
      </div>
    )
  if (tally.other)
    return (
      <div className="text-attention">
        {counted(tally.other, 'file')} not {choice.only?.join(' or ')}: choose
        “Just a folder” to set each type.
      </div>
    )
  if (choice.goes === 'field' && !choice.names)
    return (
      <div className="text-fg-muted">
        {field} of every {kind.toLowerCase()} inside
      </div>
    )
  const each = choice.goes === 'file' && !group.named.includes(choice.kind)
  if (choice.goes === 'file' && !each) return null
  const schema = schemas.find((s) => s.name === choice.kind)
  const by = [
    ...readsItself(schema, plan.tree ?? {}).map((f) => f.name),
    ...(plan.names?.[choice.kind] ?? []).map((r) => r.field),
  ].map((f) => fieldLabel(`${choice.kind}.${f}`, schemas).toLowerCase())
  return (
    <div className="font-medium text-accent">
      {counted(each ? tally.files : tally.records, kind)}
      {each && by.length > 0 && `, by the ${by.join(' and ')} in the file name`}
    </div>
  )
}
