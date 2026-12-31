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
import { Button, Checkbox, InfoTip, Subheading } from '../ui'
import { MakeDialog } from './MakeDialog'
import { Row, Rows } from './Row'
import { What } from './What'
import { Links } from './FolderLinks'
import { FileRuleRow } from './FileRuleRow'
import { PatternRow } from './PatternRow'
import { NEW_KIND, fieldLabel, labelOf, type Looked, counted } from './labels'
import {
  idOf,
  optionsFor,
  rowFor,
  say,
  choiceOf,
  filesOf,
  kindsIn,
  patternFor,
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
  types,
  onPlan,
  onShow,
}: {
  group: FolderGroup
  look: Looked
  plan: Plan
  schemas: Schema[]
  /** The types of file the whole folder has. */
  types: string[]
  onPlan: (next: Plan) => void
  /** Show in the folder what one row places. */
  onShow: (show: string) => void
}) {
  const [ticked, setTicked] = useState<string[]>([])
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
  const chosen = folders.filter((i) => ticked.includes(i.name))
  const put = (row: TreeRow, at?: number) =>
    onPlan({ ...plan, tree: say(tree, group.key, row, at) })
  const drop = (at: number) =>
    onPlan({
      ...plan,
      tree: { ...tree, [group.key]: rows.filter((_, i) => i !== at) },
    })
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
          r.how === row.how &&
          r.match === row.match &&
          r.file === row.file &&
          (r.inside ?? '') === (row.inside ?? ''),
      )
    ]
  const options = (items: FolderItem[], parts = false) =>
    optionsFor(group, items, schemas, look.naming, tree, parts)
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
  /** Moves a rule before the one above it of its sort. */
  const up = (at: number) => {
    const before = rows
      .slice(0, at)
      .map((r) => r.how === 'pattern' && r.file === rows[at].file)
      .lastIndexOf(true)
    if (before < 0) return undefined
    return () => {
      const next = [...rows]
      ;[next[before], next[at]] = [next[at], next[before]]
      onPlan({ ...plan, tree: { ...tree, [group.key]: next } })
    }
  }
  /** `items`: whose names are asked about; none: every name read for it. */
  const links = (choice: Choice | null | undefined, items?: FolderItem[]) =>
    choice?.ref && (
      <Links
        field={idOf(choice)}
        label={fieldLabel(idOf(choice), schemas)}
        kind={choice.ref}
        names={
          items
            ? items
                .map((i) => i.name)
                .filter((n) => look.links[idOf(choice)]?.[n] !== undefined)
            : Object.keys(look.links[idOf(choice)] ?? {})
        }
        found={look.links[idOf(choice)] ?? {}}
        plan={plan}
        onPlan={onPlan}
      />
    )

  /** The ticked names said at once: each its own row. */
  const sayChosen = (c: Choice | null) => {
    onPlan({
      ...plan,
      tree: chosen.reduce(
        (t, i) => say(t, group.key, { ...asName(i), parts: c ? [c] : [] }),
        tree,
      ),
    })
    setTicked([])
  }
  /** One rule in place of the ticked names: it holds for others like them. */
  const ruleOfChosen = () => {
    const names = chosen.map((i) => i.name)
    const said = chosen.map((i) => choiceOf(saying(i)))
    onPlan({
      ...plan,
      tree: {
        ...tree,
        [group.key]: [
          ...rows.filter(
            (r) => r.how !== 'name' || r.file || !names.includes(r.match),
          ),
          {
            how: 'pattern',
            match: patternFor(names),
            file: false,
            parts: said[0] && said.every((c) => c === said[0]) ? [said[0]] : [],
          },
        ],
      },
    })
    setTicked([])
  }

  // All together: what isn't that, or can't be, still has its own row. A name
  // a rule takes is said there.
  const listed = group.items.filter(
    (i) =>
      i.file ||
      rowFor(tree, group.key, asName(i)) ||
      (together
        ? rest && i.row === null
        : apart || saying(i)?.how !== 'pattern'),
  )
  const hidden = listed.length < group.items.length
  return (
    <section className="space-y-2">
      <div className="flex min-h-8 flex-wrap items-center justify-between gap-2">
        <Subheading>{titleOf(group, look, schemas)}</Subheading>
        <div className="flex items-center gap-1">
          <Button
            size="sm"
            variant="ghost"
            onClick={() =>
              put(
                {
                  how: 'pattern',
                  match: '',
                  file: true,
                  inside: '',
                  parts: [],
                },
                rows.length,
              )
            }
          >
            Rule for files
          </Button>
          {folders.length > 1 && (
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
              Rule for folders
            </Button>
          )}
          <InfoTip>
            Rules go by how names are written, so they also hold for folders and
            drives you have not brought in yet. A rule for files takes them
            however deep they are, before anything below is asked.
          </InfoTip>
        </div>
      </div>
      <Rows>
        {rows.map(
          (row, at) =>
            row.how === 'pattern' &&
            row.file && (
              <FileRuleRow
                key={at}
                row={row}
                group={group}
                tally={tally(row)}
                says={says(choiceOf(row), tally(row))}
                options={options([filesOf(row, types)])}
                onUp={up(at)}
                onRow={(next) => put(next, at)}
                onRemove={() => drop(at)}
                onMake={(value, then) =>
                  make([filesOf(row, types)], value, then)
                }
                onShow={() => onShow(`row:${at}:${group.key}`)}
              />
            ),
        )}
        {group.taken > 0 && (
          <p className="px-3 py-2 text-sm text-fg-muted">
            {counted(group.taken, 'folder')} need nothing more: rules take all
            their files.
          </p>
        )}
        {rows.map(
          (row, at) =>
            row.how === 'pattern' &&
            !row.file && (
              <PatternRow
                key={at}
                row={row}
                reads={group.read[at] ?? []}
                tally={tally(row)}
                says={says(choiceOf(row), tally(row))}
                below={(row.parts ?? []).map(
                  (p, i) => p?.ref && <div key={i}>{links(p)}</div>,
                )}
                options={options(folders, true)}
                onUp={up(at)}
                onRow={(next) => put(next, at)}
                onRemove={() => drop(at)}
                onMake={(value, then) => make(folders, value, then)}
              />
            ),
        )}
        {folders.length > 1 && (
          <Row
            name={
              folders.some((i) => rowFor(tree, group.key, asName(i)))
                ? 'Every other folder'
                : `Every folder (${(folders.length + group.more).toLocaleString()})`
            }
            title={folders
              .slice(0, 20)
              .map((i) => i.name)
              .join(', ')}
            about="and any met later"
            says={says(choiceOf(rest), rest && tally(rest))}
            below={links(
              choiceOf(rest),
              folders.filter((i) => saying(i) === rest),
            )}
          >
            <What
              label="What every other folder is"
              choice={choiceOf(rest)}
              none={folders.every(saying) ? 'Ask about each' : undefined}
              options={options(folders)}
              kinds={!group.named.length}
              onMake={(value) =>
                make(folders, value, (c) => put({ ...every, parts: [c] }))
              }
              onChoice={(c) => put({ ...every, parts: c ? [c] : [] })}
            />
          </Row>
        )}
        {folders.length > 1 && (
          <div className="flex min-h-10 flex-wrap items-center gap-2 px-3 py-1 text-sm">
            {chosen.length ? (
              <>
                <span className="font-medium">
                  {chosen.length.toLocaleString()} chosen
                </span>
                <div className="w-64">
                  <What
                    label="What the chosen folders are"
                    choice={undefined}
                    none="Set them to…"
                    options={options(chosen)}
                    kinds={false}
                    onChoice={sayChosen}
                    onMake={(value) => make(chosen, value, sayChosen)}
                  />
                </div>
                <Button size="sm" onClick={ruleOfChosen}>
                  Make a rule of them
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setTicked([])}>
                  Clear
                </Button>
              </>
            ) : (
              <>
                {!together && listed.length > 1 && (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() =>
                      setTicked(
                        listed.filter((i) => !i.file).map((i) => i.name),
                      )
                    }
                  >
                    Tick all
                  </Button>
                )}
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setApart(hidden)}
                >
                  {hidden
                    ? `Show all ${folders.length.toLocaleString()} names`
                    : 'Hide the names'}
                </Button>
              </>
            )}
          </div>
        )}
        {listed.map((i) => {
          const row = saying(i)
          const choice = choiceOf(row)
          const byPattern = row?.how === 'pattern'
          const own = asName(i)
          return (
            <Row
              key={`${i.file} ${i.name}`}
              tick={
                !i.file &&
                folders.length > 1 && (
                  <Checkbox
                    aria-label={`Choose ${i.name}`}
                    checked={ticked.includes(i.name)}
                    onChange={() =>
                      setTicked(
                        ticked.includes(i.name)
                          ? ticked.filter((n) => n !== i.name)
                          : [...ticked, i.name],
                      )
                    }
                  />
                )
              }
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
            And {group.more.toLocaleString()} more: say what every other folder
            is, or make a rule.
          </p>
        )}
      </Rows>
      {making && (
        <MakeDialog
          schemas={schemas}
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
        {tally.over === 1 ? "doesn't" : "don't"} fit: choose where each file is
        a record, or skip some.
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
