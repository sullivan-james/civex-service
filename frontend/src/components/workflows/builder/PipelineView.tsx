import type { ReactNode } from 'react'
import { Link } from 'react-router'
import type { StepInfo } from '../../../api/steps'
import { Badge, Card } from '../../ui'
import { ArrowDown } from '../../ui/icons'
import type { DraftStep, WorkflowDraft } from '../../../utils/workflowModel'
import {
  startSentence,
  type StepFlow as Flow,
} from '../../../utils/workflowFlow'
import { environmentOf } from '../../../utils/workflowEnvironments'
import { StepFlow, type FlowFocus } from './StepFlow'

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
}: {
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
  const sentence = startSentence(draft, kind).join(' · ')
  return (
    <div className="flex flex-col gap-1">
      <Card
        title={
          <span className="flex flex-wrap items-center gap-2">
            <Badge variant="accent">Start</Badge>
            <span className="text-sm font-normal">{sentence}</span>
            {draft.image && (
              <Badge variant="default">
                {environmentOf(draft.image)?.label ?? draft.image}
              </Badge>
            )}
            {startNeeds && NEEDS}
          </span>
        }
        action={
          <Link to={`${base}/start`} className="text-sm text-accent">
            Edit
          </Link>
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
          ? 'Run commands'
          : step.uses
            ? step.uses.replace(/^\.\//, '')
            : (plugin?.name ?? (step.plugin || 'New step'))
        const first = step.run?.command.split('\n').find((l) => l.trim())
        return (
          <div key={`${i}:${step.id}`} className="flex flex-col gap-1">
            <Arrow />
            <Loop label={loopOf(step)}>
              <Card
                title={
                  <span className="flex flex-wrap items-center gap-2">
                    <Badge variant="accent">{i + 1}</Badge>
                    {title}
                    <Badge variant="default">
                      {step.run ? 'Commands' : 'Built-in'}
                    </Badge>
                    {step.run?.image && (
                      <Badge variant="default">
                        {environmentOf(step.run.image)?.label ?? step.run.image}
                      </Badge>
                    )}
                    {needs(i) && NEEDS}
                  </span>
                }
                action={
                  <Link
                    to={`${base}/steps/${i + 1}`}
                    className="text-sm text-accent"
                  >
                    Edit
                  </Link>
                }
              >
                <div className="space-y-2" data-step={step.id}>
                  <StepFlow
                    step={step.id}
                    flow={flows[i]}
                    flows={flows}
                    steps={draft.steps}
                    focus={focus}
                    onFocus={onFocus}
                  />
                  {first && (
                    <code className="block truncate rounded border border-border bg-canvas-subtle px-2 py-1 text-xs">
                      {first}
                    </code>
                  )}
                </div>
              </Card>
            </Loop>
          </div>
        )
      })}
      <Arrow />
      <div>{add}</div>
    </div>
  )
}
