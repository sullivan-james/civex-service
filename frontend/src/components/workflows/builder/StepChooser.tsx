import { useMemo, useState } from 'react'
import type { StepInfo } from '../../../api/steps'
import { Button, Input } from '../../ui'

/** What a new step is, chosen before it exists. */
export type StepKind = { kind: 'code' } | { kind: 'uses'; id: string }

interface Option {
  key: string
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

/** Every kind of step that can be added: a command, then civex's own. */
export function stepOptions(infos: StepInfo[]): Option[] {
  return [
    {
      key: 'code',
      name: 'Command',
      about: 'Runs a command or a script you write, in Python, R or shell.',
      pick: { kind: 'code' },
    },
    ...infos.map((p) => ({
      key: p.id,
      name: p.name,
      about: firstSentence(p.description),
      pick: { kind: 'uses' as const, id: p.id },
    })),
  ]
}

/** Choose what a new step does, in place: picking makes the step, Cancel
 * makes nothing. */
export function StepChooser({
  plugins,
  onPick,
  onCancel,
}: {
  plugins: StepInfo[]
  onPick: (kind: StepKind) => void
  onCancel: () => void
}) {
  const [q, setQ] = useState('')
  const all = useMemo(() => stepOptions(plugins), [plugins])
  const words = q.toLowerCase().split(/\s+/).filter(Boolean)
  const shown = all.filter((o) =>
    words.every((w) => `${o.name} ${o.about}`.toLowerCase().includes(w)),
  )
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
      <ul className="max-h-96 overflow-y-auto">
        {shown.map((o) => (
          <li key={o.key}>
            <button
              type="button"
              className="flex w-full flex-col rounded px-2 py-1 text-left hover:bg-canvas-subtle focus:bg-canvas-subtle focus:outline-none"
              onClick={() => onPick(o.pick)}
            >
              <span className="text-sm">{o.name}</span>
              <span className="text-xs text-fg-muted">{o.about}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
