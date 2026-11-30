import { useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import type { StepInfo } from '../../../api/steps'
import { Badge, Card } from '../../ui'
import { ArrowDown } from '../../ui/icons'
import type { DraftStep, WorkflowDraft } from '../../../utils/workflowModel'
import {
  shortPreview,
  startSentence,
  stepName,
  type StepFlow as Flow,
} from '../../../utils/workflowFlow'
import { useMatchingCount } from '../../../hooks/useWorkflows'
import { findSource, useSources } from '../editor/SourceChooser'
import type { Schema } from '../../../api/schemas'
import { displayLabel } from '../../../utils/naming'
import { environmentOf } from '../../../utils/workflowEnvironments'
import { StepFlow, type FlowFocus } from './StepFlow'
import { stepColor } from '../../../utils/stepColors'

export function Arrow() {
  return (
    <div className="flex justify-center text-fg-subtle" aria-hidden>
      <ArrowDown size={16} />
    </div>
  )
}

/** A step that runs once per item is drawn inside a bracket saying so. */
export function Loop({
  label,
  children,
}: {
  label: string | null
  children: ReactNode
}) {
  if (!label) return <>{children}</>
  return (
    <div className="rounded-md border-l-4 border-accent bg-accent-subtle/30 pl-3">
      <p className="py-1 text-xs font-medium text-accent">
        {'↻'} {label}
      </p>
      {children}
    </div>
  )
}

/** A step's number in its own colour (the number is the cue; the colour is the
 * link between everything that step gives). */
export function StepNumber({ n }: { n: number }) {
  const c = stepColor(n)
  return (
    <span
      className="inline-flex h-6 w-6 items-center justify-center rounded-full text-xs font-semibold"
      style={{
        backgroundColor: c.bg,
        color: c.fg,
        border: `2px solid ${c.edge}`,
      }}
    >
      {n}
    </span>
  )
}

/** Whether a step has run for the sample: ✓ ran, ● out of date (it or a step
 * before it changed since), ○ not run. */
function StepState({
  state,
  at,
}: {
  state?: 'ran' | 'stale' | 'new'
  at?: number | null
}) {
  const text =
    state === 'ran'
      ? `Ran${at ? ` ${new Date(at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}` : ''}`
      : state === 'stale'
        ? 'Out of date'
        : 'Not run'
  return (
    <span
      className="text-xs text-fg-muted"
      title={text}
      aria-label={text}
      role="img"
    >
      {state === 'ran' ? '✓' : state === 'stale' ? '●' : '○'}
    </span>
  )
}

const NEEDS = (
  <Badge variant="attention" className="ml-1">
    Needs you
  </Badge>
)

/** The workflow as a pipeline: a Start card and a compact card for each step
 * (what it does, what it gets and gives, the line it runs), each opening its
 * own page. Nothing here is edited inline. */
export function PipelineView({
  draft,
  kind,
  plugins,
  flows,
  loopOf,
  needs,
  startNeeds,
  focus,
  onFocus,
  base,
  add,
  content,
  scripts,
  schemas,
  result,
  highlight = null,
  readOnly = false,
}: {
  /** The step to mark for a moment (the one just added). */
  highlight?: string | null
  /** What the latest run did at a step, shown when its card is clicked. */
  result?: (step: DraftStep) => ReactNode
  /** To look at, not to edit: no Edit links; a card opens its latest result. */
  readOnly?: boolean
  /** The YAML on screen and the scripts being edited: previews come from the
   * last Try for these. */
  content: string
  scripts: Record<string, string>
  schemas: Schema[]
  draft: WorkflowDraft
  kind: string
  plugins: StepInfo[]
  flows: Flow[]
  loopOf: (step: DraftStep) => string | null
  /** Whether step `i` still needs something chosen. */
  needs: (i: number) => boolean
  startNeeds: boolean
  focus: FlowFocus | null
  onFocus: (f: FlowFocus | null) => void
  /** The editor's own path; each card links to `<base>/start` or `<base>/steps/<n>`. */
  base: string
  add: ReactNode
}) {
  const [shown, setShown] = useState<string | null>(null)
  const where = draft.schedule?.records ? draft.schedule.where : null
  const matching = useMatchingCount(draft.schema, where)
  const { data: groups } = useSources(content, scripts, draft.steps.length)
  const updatesOf = (id: string) => {
    const w = groups?.find((g) => g.id === id)?.writes
    return w && w.records > 0
      ? `Updates ${w.records} ${kind}${w.records === 1 ? '' : 's'}`
      : undefined
  }
  const preview = (ref: string) =>
    shortPreview(findSource(groups, ref)?.entry.preview)
  const sentence = startSentence(draft, kind).join(' · ')
  return (
    <div className="flex flex-col gap-1">
      <Card
        title={
          <span className="flex flex-wrap items-center gap-2">
            <Badge variant="accent">Start</Badge>
            <span className="min-w-0 truncate whitespace-nowrap text-sm font-normal">
              {sentence}
            </span>
            {matching.data !== undefined && (
              <span className="text-xs font-normal text-fg-muted">
                {matching.data.toLocaleString()} match now
              </span>
            )}
            {startNeeds && NEEDS}
          </span>
        }
        action={
          readOnly ? undefined : (
            <Link to={`${base}/start`} className="text-sm text-accent">
              Edit
            </Link>
          )
        }
      />
      {draft.steps.length === 0 && (
        <p className="text-sm text-fg-muted">
          No steps yet. A step runs commands, reads a file, sets a field or
          makes records.
        </p>
      )}
      {draft.steps.map((step, i) => {
        const plugin = plugins.find((p) => p.id === step.plugin)
        const title = step.run
          ? stepName(step.id)
          : step.uses
            ? step.uses.replace(/^\.\//, '')
            : (plugin?.name ?? (step.plugin || 'New step'))
        const save = step.plugin.startsWith('civex.save_records')
        const target = schemas.find((x) => x.name === step.config.schema)
        return (
          <div key={`${i}:${step.id}`} className="flex flex-col gap-1">
            <Arrow />
            <Loop
              label={(() => {
                const l = loopOf(step)
                const n = step.forEach
                  ? preview(step.forEach)?.split(' ')[0]
                  : null
                return l && n ? `${l} — ${n} in the last Try` : l
              })()}
            >
              <div
                className={`rounded-md border-l-4 transition-shadow ${highlight === step.id ? 'ring-2 ring-accent' : ''}`}
                style={{ borderLeftColor: stepColor(i + 1).edge }}
              >
                <Card
                  title={
                    <span className="flex flex-wrap items-center gap-2">
                      <StepNumber n={i + 1} />
                      <StepState
                        state={groups?.find((g) => g.id === step.id)?.state}
                        at={groups?.find((g) => g.id === step.id)?.at}
                      />
                      {title}
                      <Badge variant="default">
                        {step.run ? 'Commands' : 'Built-in'}
                      </Badge>
                      {step.run?.image && (
                        <Badge variant="default">
                          {environmentOf(step.run.image)?.label ??
                            step.run.image}
                        </Badge>
                      )}
                      {needs(i) && NEEDS}
                    </span>
                  }
                  action={
                    readOnly ? (
                      <button
                        type="button"
                        className="text-sm text-accent"
                        aria-expanded={shown === step.id}
                        onClick={() =>
                          setShown(shown === step.id ? null : step.id)
                        }
                      >
                        {shown === step.id ? 'Hide' : 'Latest result'}
                      </button>
                    ) : (
                      <Link
                        to={`${base}/steps/${i + 1}`}
                        className="text-sm text-accent"
                      >
                        Edit
                      </Link>
                    )
                  }
                >
                  <div className="space-y-2" data-step={step.id}>
                    {readOnly && shown === step.id && result?.(step)}
                    <StepFlow
                      step={step.id}
                      flow={flows[i]}
                      flows={flows}
                      steps={draft.steps}
                      preview={preview}
                      updates={updatesOf(step.id)}
                      saves={
                        save && target
                          ? `Saves ${displayLabel(target.name, target.label)}`
                          : undefined
                      }
                      focus={focus}
                      onFocus={onFocus}
                    />
                  </div>
                </Card>
              </div>
            </Loop>
          </div>
        )
      })}
      {add && (
        <>
          <Arrow />
          <div>{add}</div>
        </>
      )}
    </div>
  )
}
