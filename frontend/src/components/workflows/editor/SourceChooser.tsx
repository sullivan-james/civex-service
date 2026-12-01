import { useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  workflowsApi,
  type SourceEntry,
  type SourceGroup,
} from '../../../api/workflows'
import { typedValues, useSample } from '../Sample'
import { useDebouncedValue } from '../../../hooks/useDebouncedValue'
import { Input, TriggerPopover } from '../../ui'
import { chipStyle } from '../../../utils/stepColors'
import { stepName } from '../../../utils/workflowFlow'

const KIND = { table: 'table', files: 'files', value: 'value' } as const

/** What step `step` could refer to, by where it comes from (the last Try's
 * previews), for the one chooser and the source cards. */
export function useSources(
  content: string,
  scripts: Record<string, string>,
  step: number,
  want?: string | null,
) {
  const asked = useDebouncedValue(content, 500)
  const { id: sample, values: asks, given } = useSample()
  const values = JSON.parse(
    useDebouncedValue(JSON.stringify(typedValues(asks, given)), 500),
  ) as Record<string, unknown>
  return useQuery({
    queryKey: [
      'workflow-sources',
      asked,
      step,
      want ?? null,
      scripts,
      sample,
      values,
    ],
    queryFn: () =>
      workflowsApi.sources({
        content: asked,
        step,
        want,
        scripts,
        record_id: sample,
        values,
      }),
    enabled: !!asked,
    retry: false,
    staleTime: 10_000,
  })
}

const kindWord = (e: SourceEntry) => (e.kind ? KIND[e.kind] : '')

/** The entry `ref` names, with the group it is in. */
export function findSource(
  groups: SourceGroup[] | undefined,
  ref: string,
): { group: SourceGroup; entry: SourceEntry } | null {
  for (const g of groups ?? [])
    for (const e of g.entries) if (e.ref === ref) return { group: g, entry: e }
  return null
}

/** The number a group's colour comes from: its step, or none (the record). */
const numberOf = (g: SourceGroup) =>
  g.origin === 'step' ? (g.step ?? null) : null

/** A group's heading in plain words: "From Read CSV", "From the record",
 * "Given at start". */
export const groupName = (g: SourceGroup) =>
  g.label && g.origin !== 'record'
    ? g.label
    : g.origin === 'step'
      ? `From ${g.name || stepName(g.id ?? '')}`
      : 'From the record'

/** A reference in words when no Try or listing has told more: never `a.b`. */
export function plainRef(ref: string): string {
  const [from, output = ''] = ref.split('.')
  return from === '__record__'
    ? `this record’s ${output}`
    : from === '__item__'
      ? `the current ${output}`
      : from === '__input__'
        ? `${output} given at start`
        : from === '__children__'
          ? `this record’s ${output} records`
          : `${output} from ${stepName(from)}`
}

/** What a slot says it holds: "table from Read CSV · 139 rows", or "waits for
 * Read CSV" while that step has not run on the sample. */
export function slotText(
  groups: SourceGroup[] | undefined,
  ref: string,
): { text: string; waits: boolean } {
  const found = findSource(groups, ref)
  if (!found) return { text: plainRef(ref), waits: false }
  const { group: g, entry: e } = found
  const short = e.preview ? e.preview.split(' · ')[0] : null
  if (g.origin === 'step' && !g.label && g.state !== 'ran' && !e.preview)
    return { text: `waits for ${g.name || stepName(g.id ?? '')}`, waits: true }
  const what =
    g.origin === 'record'
      ? `this record’s ${e.name}`
      : g.origin === 'loop'
        ? `${e.name} of the current row`
        : g.origin === 'start' || g.label
          ? `${e.name} given at start`
          : `${e.kind ? kindWord(e) : e.name} from ${g.name || stepName(g.id ?? '')}`
  return { text: short ? `${what} · ${short}` : what, waits: false }
}

/** Everything available at this point, grouped by where it comes from, each
 * with its kind and a short preview. What comes later, or is the wrong kind,
 * is listed greyed with the reason. */
export function SourceMenu({
  groups,
  kinds,
  current,
  onPick,
  onRemove,
}: {
  groups: SourceGroup[] | undefined
  /** Only these kinds can be chosen; the others are greyed out. */
  kinds?: string[]
  /** The ref chosen now, marked. */
  current?: string
  onPick: (ref: string) => void
  /** Offered at the bottom when the input can be taken away. */
  onRemove?: () => void
}) {
  const [q, setQ] = useState('')
  const blocked = (e: SourceEntry) =>
    !!kinds && e.kind !== null && !kinds.includes(e.kind)
  const total = (groups ?? []).reduce((n, g) => n + g.entries.length, 0)
  const keep = (e: SourceEntry) =>
    e.name.toLowerCase().includes(q.toLowerCase())
  return (
    <div className="w-80 space-y-3">
      {total > 8 && (
        <Input
          size="sm"
          aria-label="Search"
          placeholder="Search"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
      )}
      {(groups ?? [])
        .filter((g) => g.entries.some(keep))
        .map((g) => (
          <section
            key={`${g.origin}${g.step ?? ''}`}
            className="space-y-1"
            aria-label={groupName(g)}
          >
            <h4
              className="inline-block rounded px-2 py-0.5 text-xs font-semibold"
              style={chipStyle(numberOf(g))}
            >
              {groupName(g)}
            </h4>
            <ul className="space-y-0.5">
              {g.entries.filter(keep).map((e) => (
                <li key={e.ref}>
                  <button
                    type="button"
                    role="menuitemradio"
                    aria-checked={e.ref === current}
                    disabled={!e.available || blocked(e)}
                    onClick={() => onPick(e.ref)}
                    className="flex w-full flex-wrap items-center gap-2 rounded px-2 py-1 text-left text-sm hover:bg-canvas-subtle disabled:cursor-not-allowed disabled:opacity-50 aria-checked:bg-canvas-subtle"
                  >
                    <span className="font-mono text-xs [overflow-wrap:anywhere]">
                      {e.name}
                    </span>
                    {e.kind && (
                      <span className="text-xs text-fg-muted">
                        {kindWord(e)}
                      </span>
                    )}
                    {e.preview && (
                      <span className="min-w-0 flex-1 truncate text-xs text-fg-muted">
                        {e.preview}
                      </span>
                    )}
                    {(e.reason || blocked(e)) && (
                      <span className="text-xs text-fg-subtle">
                        {e.reason ??
                          (kinds?.length === 1
                            ? `needs ${kinds[0] === 'value' ? 'a value' : kinds[0] === 'table' ? 'a table' : 'files'}`
                            : 'needs a table or files')}
                      </span>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ))}
      {total === 0 && (
        <p className="text-sm text-fg-muted">Nothing to choose from yet.</p>
      )}
      {onRemove && (
        <button
          type="button"
          className="block w-full rounded px-2 py-1 text-left text-sm text-danger hover:bg-canvas-subtle"
          onClick={onRemove}
        >
          Remove this input
        </button>
      )}
    </div>
  )
}

/** One input of a step as a slot: "contour: [ table from Read CSV ▾ ]". The
 * slot opens the grouped menu of what is available; an empty slot says what
 * it wants. */
export function InputSlot({
  name,
  refValue,
  groups,
  kinds,
  empty,
  onPick,
  onRemove,
}: {
  /** The input's name, said before the slot; none for a lone input. */
  name?: ReactNode
  refValue: string | undefined
  groups: SourceGroup[] | undefined
  kinds?: string[]
  /** What an empty slot says ("Choose a table"). */
  empty: string
  onPick: (ref: string) => void
  onRemove?: () => void
}) {
  const found = refValue ? findSource(groups, refValue) : null
  const shown = refValue ? slotText(groups, refValue) : null
  const style = chipStyle(found ? numberOf(found.group) : null)
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      {name !== undefined && (
        <span className="font-mono text-xs [overflow-wrap:anywhere]">
          {name}:
        </span>
      )}
      <TriggerPopover
        label="Choose input"
        trigger={({ toggle, open }) => (
          <button
            type="button"
            aria-haspopup="menu"
            aria-expanded={open}
            onClick={toggle}
            className="flex min-w-0 max-w-full items-center gap-2 rounded-md border border-l-4 bg-canvas px-2 py-1 text-left hover:bg-canvas-subtle"
            style={{ borderLeftColor: style.borderColor }}
          >
            <span
              className={`min-w-0 truncate ${shown?.waits || !shown ? 'text-fg-muted' : ''}`}
            >
              {shown ? shown.text : empty}
            </span>
            <span aria-hidden className="text-fg-subtle">
              ▾
            </span>
          </button>
        )}
      >
        {(close) => (
          <SourceMenu
            groups={groups}
            kinds={kinds}
            current={refValue}
            onPick={(ref) => {
              onPick(ref)
              close()
            }}
            onRemove={
              onRemove &&
              (() => {
                onRemove()
                close()
              })
            }
          />
        )}
      </TriggerPopover>
    </div>
  )
}
