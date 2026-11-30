import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  workflowsApi,
  type SourceEntry,
  type SourceGroup,
} from '../../../api/workflows'
import { useSample } from '../Sample'
import { useDebouncedValue } from '../../../hooks/useDebouncedValue'
import { Button, Input } from '../../ui'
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
  const { id: sample } = useSample()
  return useQuery({
    queryKey: ['workflow-sources', asked, step, want ?? null, scripts, sample],
    queryFn: () =>
      workflowsApi.sources({
        content: asked,
        step,
        want,
        scripts,
        record_id: sample,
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

const where = (g: SourceGroup) =>
  g.origin === 'step'
    ? `Step ${g.step} · ${stepName(g.id ?? '')}`
    : g.origin === 'loop'
      ? (g.label ?? 'The loop')
      : 'This record'

/** A reference in words when no Try or listing has told more: never `a.b`. */
export function plainRef(ref: string): string {
  const [from, output = ''] = ref.split('.')
  return from === '__record__'
    ? `this record’s ${output}`
    : from === '__item__'
      ? `the current ${output}`
      : `${output} from ${stepName(from)}`
}

/** An input, a setting's source or what a loop repeats over, read in full:
 * "calls: a table from Step 1 · find · 18 rows". Clicking Change opens the
 * chooser. */
export function SourceCard({
  name,
  refValue,
  groups,
  onChange,
}: {
  name?: string
  refValue: string
  groups: SourceGroup[] | undefined
  onChange?: () => void
}) {
  const found = findSource(groups, refValue)
  const style = chipStyle(found ? numberOf(found.group) : null)
  return (
    <div
      className="flex flex-wrap items-center gap-2 rounded-md border-l-4 border bg-canvas px-3 py-2 text-sm"
      style={{ borderLeftColor: style.borderColor }}
    >
      <span className="font-mono text-xs">
        {name ?? found?.entry.name ?? refValue.split('.')[1] ?? refValue}
      </span>
      {found ? (
        <span className="text-fg-muted">
          {found.entry.kind ? `a ${kindWord(found.entry)} from ` : 'from '}
          <b className="font-semibold text-fg">{where(found.group)}</b>
          {found.entry.preview && ` · ${found.entry.preview}`}
        </span>
      ) : (
        <span className="text-fg-muted">{plainRef(refValue)}</span>
      )}
      {onChange && (
        <Button size="sm" variant="ghost" onClick={onChange}>
          Change
        </Button>
      )}
    </div>
  )
}

/** Everything available at this point, grouped by where it comes from. What
 * comes later, or is the wrong kind, is listed greyed with the reason. */
export function SourceChooser({
  groups,
  kinds,
  onPick,
  onClose,
}: {
  /** Only these kinds can be chosen; the others are greyed out. */
  kinds?: string[]
  groups: SourceGroup[] | undefined
  onPick: (ref: string) => void
  onClose: () => void
}) {
  const [q, setQ] = useState('')
  const blocked = (e: SourceEntry) =>
    !!kinds && e.kind !== null && !kinds.includes(e.kind)
  const total = (groups ?? []).reduce((n, g) => n + g.entries.length, 0)
  const keep = (e: SourceEntry) =>
    e.name.toLowerCase().includes(q.toLowerCase())
  return (
    <div
      role="dialog"
      aria-label="Choose input"
      className="space-y-3 rounded-md border border-border bg-canvas p-3 shadow-lg lg:fixed lg:right-6 lg:top-24 lg:z-30 lg:max-h-[70vh] lg:w-96 lg:overflow-auto"
    >
      <div className="flex items-center gap-2">
        <h3 className="flex-1 text-sm font-semibold">Choose input</h3>
        {total > 8 && (
          <Input
            size="sm"
            aria-label="Search"
            placeholder="Search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            className="w-40"
          />
        )}
        <Button size="sm" variant="ghost" onClick={onClose}>
          Close
        </Button>
      </div>
      {(groups ?? [])
        .filter((g) => g.entries.some(keep))
        .map((g) => (
          <section key={`${g.origin}${g.step ?? ''}`} className="space-y-1">
            <h4
              className="inline-block rounded px-2 py-0.5 text-xs font-semibold"
              style={chipStyle(numberOf(g))}
            >
              {where(g)}
            </h4>
            <ul className="space-y-0.5">
              {g.entries.filter(keep).map((e) => (
                <li key={e.ref}>
                  <button
                    type="button"
                    disabled={!e.available || blocked(e)}
                    onClick={() => onPick(e.ref)}
                    className="flex w-full flex-wrap items-center gap-2 rounded px-2 py-1 text-left text-sm hover:bg-canvas-subtle disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <span className="font-mono text-xs">{e.name}</span>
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
                    {e.used_by > 0 && (
                      <span className="text-xs text-fg-subtle">
                        used by {e.used_by}
                      </span>
                    )}
                    {e.reason || blocked(e) ? (
                      <span className="text-xs text-fg-subtle">
                        {e.reason ?? 'needs a table or files'}
                      </span>
                    ) : (
                      <code className="text-xs text-fg-subtle">{e.sees}</code>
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
    </div>
  )
}
