import { useMemo, useState } from 'react'
import type { StepInfo } from '../../../api/steps'
import type { StepFolder } from '../../../api/workflows'
import { APPLY_STEP } from '../../../utils/workflowModel'
import { Button, Input } from '../../ui'

/** What a new step is, chosen before it exists. */
export type StepKind =
  | { kind: 'code' }
  | { kind: 'plugin'; id: string }
  | { kind: 'folder'; path: string }

/** The groups of built-in steps, in the order they are offered. */
export const CATEGORY_LABELS: Record<string, string> = {
  'bring-in': 'Bring in',
  'work-out': 'Work out',
  save: 'Save',
}
export const GROUP_ORDER = [
  ...Object.values(CATEGORY_LABELS),
  'Other',
  'Your plugins',
]

interface Option {
  key: string
  group: string
  name: string
  about: string
  pick: StepKind
}

/** A description's first sentence, for one line under a name. */
function firstSentence(text: string | null | undefined): string {
  const t = (text ?? '').trim().split('\n')[0]
  const end = t.search(/\.(\s|$)/)
  return end >= 0 ? t.slice(0, end + 1) : t
}

/** Every kind of step that can be added, grouped and in order. */
export function stepOptions(
  plugins: StepInfo[],
  folders: StepFolder[],
): Option[] {
  const apply = plugins.find((p) => p.id === APPLY_STEP)
  const out: Option[] = [
    {
      key: 'code',
      group: 'Code',
      name: 'Code file',
      about: 'Runs a script you write, in Python, R or another language.',
      pick: { kind: 'code' },
    },
  ]
  if (apply)
    out.push({
      key: apply.id,
      group: 'Code',
      name: apply.name,
      about:
        firstSentence(apply.description) ||
        'Writes what the code steps above asked to change.',
      pick: { kind: 'plugin', id: apply.id },
    })
  for (const f of folders.filter((f) => !f.error))
    out.push({
      key: `uses:${f.path}`,
      group: 'Your steps',
      name: f.name || f.path,
      about: firstSentence(f.description),
      pick: { kind: 'folder', path: f.path },
    })
  const builtins = plugins
    .filter((p) => p.id !== APPLY_STEP)
    .sort((a, b) => a.name.localeCompare(b.name))
    .map((p) => ({
      key: p.id,
      group: CATEGORY_LABELS[p.category] ?? 'Other',
      name: p.name,
      about: firstSentence(p.description),
      pick: { kind: 'plugin', id: p.id } as StepKind,
    }))
    .sort((a, b) => GROUP_ORDER.indexOf(a.group) - GROUP_ORDER.indexOf(b.group))
  return [...out, ...builtins]
}

/** Choose what a new step does, in place: picking makes the step, Cancel
 * makes nothing. */
export function StepChooser({
  plugins,
  folders = [],
  onPick,
  onCancel,
}: {
  plugins: StepInfo[]
  folders?: StepFolder[]
  onPick: (kind: StepKind) => void
  onCancel: () => void
}) {
  const [q, setQ] = useState('')
  const all = useMemo(() => stepOptions(plugins, folders), [plugins, folders])
  const words = q.toLowerCase().split(/\s+/).filter(Boolean)
  const shown = all.filter((o) =>
    words.every((w) => `${o.name} ${o.about}`.toLowerCase().includes(w)),
  )
  const groups: [string, Option[]][] = []
  for (const o of shown) {
    const g = groups.find(([name]) => name === o.group)
    if (g) g[1].push(o)
    else groups.push([o.group, [o]])
  }
  return (
    <section
      aria-label="Choose a step"
      className="flex flex-col gap-2 rounded-md border border-accent bg-canvas p-3"
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.stopPropagation()
          onCancel()
        }
      }}
    >
      <div className="flex items-center gap-2">
        <Input
          autoFocus
          aria-label="Search steps"
          placeholder="Search steps"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && shown.length > 0) {
              e.preventDefault()
              onPick(shown[0].pick)
            }
          }}
        />
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
      {shown.length === 0 && (
        <p className="text-sm text-fg-muted">No step matches.</p>
      )}
      <div className="flex max-h-96 flex-col gap-3 overflow-y-auto">
        {groups.map(([group, items]) => (
          <div key={group} role="group" aria-label={group}>
            <h4 className="px-2 text-xs font-semibold text-fg-subtle">
              {group}
            </h4>
            <ul>
              {items.map((o) => (
                <li key={o.key}>
                  <button
                    type="button"
                    className="flex w-full flex-col rounded px-2 py-1 text-left hover:bg-canvas-subtle focus:bg-canvas-subtle focus:outline-none"
                    onClick={() => onPick(o.pick)}
                  >
                    <span className="text-sm">{o.name}</span>
                    {o.about && (
                      <span className="text-xs text-fg-muted">{o.about}</span>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </section>
  )
}
