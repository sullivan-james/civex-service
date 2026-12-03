import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import type { TrialStage } from '../../../api/workflows'
import type { StepInfo } from '../../../api/steps'
import { Badge, Card, IconButton, Input } from '../../ui'
import { Menu, type MenuItem } from '../../ui/Menu'
import { ArrowDown, MoreVertical, Play } from '../../ui/icons'
import type { DraftStep, WorkflowDraft } from '../../../utils/workflowModel'
import {
  APPLY_STEP,
  isCode,
  savesChangesFrom,
} from '../../../utils/workflowModel'
import {
  shortPreview,
  startSentence,
  stepTitle,
  type StepFlow as Flow,
} from '../../../utils/workflowFlow'
import { environmentOf } from '../../../utils/workflowEnvironments'
import { runKey, useSample, type LiveSeen, type StepRan } from '../Sample'
import { StepGave } from './StepGave'
import { firstLine } from '../../../utils/stepGave'
import { findSource, useSources } from '../editor/SourceChooser'
import type { Schema } from '../../../api/schemas'
import { displayLabel } from '../../../utils/naming'
import { StepFlow, type FlowFocus } from './StepFlow'
import { stepColor } from '../../../utils/stepColors'

/** The time now, ticking each second while `on`. */
function useNow(on: boolean): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!on) return
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [on])
  return now
}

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

/** Whether a step has run for the sample: ✓ ran (and how long it took),
 * ● out of date (the workflow changed since), ✗ failed, ○ not run. */
function StepState({
  ran,
  stale,
  fallback,
  running,
  waiting,
  since,
  live,
  stage,
  builds,
}: {
  ran?: StepRan
  stale: boolean
  /** What the server remembers of an earlier test, when this page has none. */
  fallback?: 'ran' | 'stale' | 'new'
  running: boolean
  /** Its turn comes after the step running now. */
  waiting?: boolean
  /** When the running step started, for its timer. */
  since?: number | null
  /** Where it is in the test running now, when the test says. */
  live?: LiveSeen
  /** Where the host's test waits, before its steps say anything. */
  stage?: TrialStage | null
  /** Getting it ready is a one-off build (a Prepare box, or any step run
   * here); otherwise it is the host starting a sandbox for it. */
  builds?: boolean
}) {
  const now = useNow(running || !!live?.since)
  const status = ran?.exec.status
  const secs = running && since ? Math.max(0, (now - since) / 1000) : 0
  if (live) {
    const s = live.since
      ? ` ${Math.max(0, (now - live.since) / 1000).toFixed(0)} s`
      : ''
    const [text, mark, danger] =
      live.state === 'waiting'
        ? ['Waiting', '', false]
        : live.state === 'queued'
          ? ['Waiting for a runner…', '', false]
          : live.state === 'preparing'
            ? [
                builds ? `Preparing…${s} (first run only)` : `Starting…${s}`,
                '',
                false,
              ]
            : live.state === 'running'
              ? [`Testing…${s}`, '', false]
              : live.state === 'failed'
                ? ['Failed', '✗', true]
                : live.state === 'skipped'
                  ? ['Skipped', '–', false]
                  : [
                      live.seconds !== null
                        ? `Tested in ${live.seconds.toFixed(1)} s`
                        : 'Tested',
                      '✓',
                      false,
                    ]
    return mark ? (
      <span
        className={`text-xs ${danger ? 'text-danger' : 'text-fg-muted'}`}
        title={text}
        aria-label={text}
        role="img"
      >
        {mark}
        {live.state === 'done' && live.seconds !== null && (
          <span aria-hidden> {live.seconds.toFixed(1)} s</span>
        )}
      </span>
    ) : (
      <span className="text-xs text-fg-muted" role="status">
        {text}
      </span>
    )
  }
  if (running || waiting)
    return (
      <span className="text-xs text-fg-muted" role="status">
        {!running
          ? 'Waiting'
          : stage === 'queued'
            ? `Waiting to start… ${secs.toFixed(0)} s`
            : stage === 'waiting_for_runner'
              ? `Waiting for a runner… ${secs.toFixed(0)} s`
              : stage === 'preparing'
                ? `Starting… ${secs.toFixed(0)} s`
                : `Testing… ${secs.toFixed(0)} s`}
      </span>
    )
  const [mark, text] =
    ran && stale
      ? ['●', 'Out of date']
      : status === 'failed'
        ? ['✗', 'Failed']
        : status === 'skipped'
          ? ['–', 'Skipped']
          : status === 'success'
            ? ['✓', `Tested in ${ran!.exec.duration_seconds.toFixed(1)} s`]
            : fallback === 'ran'
              ? ['✓', 'Tested']
              : fallback === 'stale'
                ? ['●', 'Out of date']
                : ['○', 'Not tested']
  return (
    <span
      className={`text-xs ${status === 'failed' && !stale ? 'text-danger' : 'text-fg-muted'}`}
      title={text}
      aria-label={text}
      role="img"
    >
      {mark}
      {status === 'success' && !stale && (
        <span aria-hidden> {ran!.exec.duration_seconds.toFixed(1)} s</span>
      )}
    </span>
  )
}

const NEEDS = (
  <Badge variant="attention" className="ml-1">
    Needs you
  </Badge>
)

/** The workflow as a pipeline: a line saying what it runs on and when, and a
 * card for each step. The one open (`selected`) shows its editor (`open`)
 * inside the card, at the column's width. Test on a card tests up to that
 * step on the sample; between two cards is what the upper one gave in the
 * last test. */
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
  addAt,
  content,
  scripts,
  schemas,
  result,
  highlight = null,
  selected = null,
  open = null,
  onTest,
  readOnly = false,
  onMove,
  onRename,
  onRemove,
}: {
  /** The editor of what is selected, shown in its card. */
  open?: ReactNode
  /** Test up to a step (or every step); the sample's own run when not given. */
  onTest?: (step: string) => void
  /** Move step `i` up (-1) or down (1); steps are named by id, so what refers
   * to a step follows it. */
  onMove?: (i: number, by: -1 | 1) => void
  /** Give step `i` a name of its own ('' = back to what it runs); its id,
   * which other steps refer to it by, stays. */
  onRename?: (i: number, name: string) => void
  /** Remove step `i`. */
  onRemove?: (i: number) => void
  /** What is open beside the pipeline: `start`, or a step's place from 0. */
  selected?: 'start' | number | null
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
  /** What goes at place `at` (from 0) to add a step there: before each step
   * and after the last. None when not given. */
  addAt?: (at: number) => ReactNode
}) {
  const [shown, setShown] = useState<string | null>(null)
  // The step whose name is being typed, by place, and what is typed.
  const [renaming, setRenaming] = useState<number | null>(null)
  const [typed, setTyped] = useState('')
  const title = (i: number) => stepTitle(draft.steps[i], plugins)
  const startRename = (i: number) => {
    setTyped(title(i))
    setRenaming(i)
  }
  const finishRename = (i: number) => {
    if (renaming !== i) return
    setRenaming(null)
    const name = typed.trim()
    // Left as it shows: nothing to save (a step keeps no name it was not given).
    if (name !== title(i)) onRename?.(i, name)
  }
  // A step can't move past one whose result it uses, or that uses its result.
  const blockedBy = (upper: number, lower: number): string | null => {
    const hit = flows[lower]?.gets.find(
      (g) => g.from === draft.steps[upper]?.id,
    )
    return hit ? `uses Step ${upper + 1}’s ${hit.output ?? hit.name}` : null
  }
  const sample = useSample()
  const key = runKey(content, scripts)
  // The Prepare text of each step at its last good test: built then, and
  // reused until that text changes.
  const [prepared, setPrepared] = useState<Record<string, string>>({})
  const [stepsSeen, setStepsSeen] = useState(sample.steps)
  if (stepsSeen !== sample.steps) {
    // A test ended: what it built is the Prepare text as it is now (a later
    // edit must not count as prepared).
    setStepsSeen(sample.steps)
    const now: Record<string, string> = {}
    for (const st of draft.steps) {
      const ran = sample.steps[st.id]
      if (ran?.exec.status === 'success' && (st.run?.setup.length ?? 0) > 0)
        now[st.id] = st.run!.setup.join('\n')
    }
    if (Object.keys(now).length > 0)
      setPrepared((prev) => ({ ...prev, ...now }))
  }
  const fieldLabel = (f: string) => {
    const own = schemas.find((x) => x.name === draft.schema)
    return displayLabel(f, own?.fields.find((x) => x.name === f)?.label)
  }
  const moveItems = (i: number): MenuItem[] => {
    const up = i > 0 ? blockedBy(i - 1, i) : 'it is first'
    const down = i < draft.steps.length - 1 ? blockedBy(i, i + 1) : 'it is last'
    return [
      ...(onRename ? [{ label: 'Rename', onClick: () => startRename(i) }] : []),
      ...(onMove
        ? [
            {
              label: 'Move up',
              disabled: up !== null,
              hint: up ?? undefined,
              onClick: () => onMove(i, -1),
            },
            {
              label: 'Move down',
              disabled: down !== null,
              hint: down ?? undefined,
              onClick: () => onMove(i, 1),
            },
          ]
        : []),
      ...(onRemove
        ? [
            {
              label: 'Remove step',
              variant: 'danger' as const,
              onClick: () => onRemove(i),
            },
          ]
        : []),
    ]
  }
  const { data: groups } = useSources(content, scripts, draft.steps.length)
  const preview = (ref: string) =>
    shortPreview(findSource(groups, ref)?.entry.preview)
  const sentence = startSentence(draft, kind, fieldLabel)
  // The card opened is brought into sight (it may be far down the column).
  const openRef = useRef<HTMLDivElement | null>(null)
  useEffect(() => {
    if (selected !== null)
      openRef.current?.scrollIntoView?.({ block: 'nearest' })
  }, [selected])
  return (
    <div className="flex flex-col gap-1">
      <div
        ref={selected === 'start' ? openRef : undefined}
        className={selected === 'start' ? 'rounded-md ring-2 ring-accent' : ''}
      >
        <Card
          title={
            <span className="flex min-w-0 flex-wrap items-center gap-2">
              <span className="min-w-0 text-sm font-normal [overflow-wrap:anywhere]">
                {sentence}
              </span>
              {startNeeds && NEEDS}
            </span>
          }
          action={
            readOnly ? undefined : (
              <Link
                to={selected === 'start' ? base : `${base}/start`}
                className="text-sm text-accent"
                aria-current={selected === 'start' ? 'true' : undefined}
              >
                {selected === 'start' ? 'Close' : 'Change'}
              </Link>
            )
          }
        >
          {selected === 'start' && open && (
            <div className="flex flex-col gap-4">{open}</div>
          )}
        </Card>
      </div>
      {draft.steps.length === 0 && (
        <p className="text-sm text-fg-muted">
          No steps yet. A step runs commands, reads a file, sets a field or
          makes records.
        </p>
      )}
      {draft.steps.map((step, i) => {
        const name = title(i)
        // Loaded without a plugin, code or folder: nothing in the builder
        // makes one, so it is shown as broken until it is given a kind.
        const kindless = !step.run && step.uses === undefined && !step.plugin
        const savesOf = (st: DraftStep) => {
          if (!st.plugin.startsWith('civex.save_records')) return undefined
          const t = schemas.find((x) => x.name === st.config.schema)
          return t ? displayLabel(t.name, t.label) : 'record'
        }
        const ran = sample.steps[step.id]
        const stale = !!ran && ran.key !== key
        const group = groups?.find((g) => g.id === step.id)
        const before = i > 0 ? draft.steps[i - 1] : null
        const runningThis =
          sample.running === step.id || sample.running === 'all'
        const waiting = sample.queued.includes(step.id)
        const last = i === draft.steps.length - 1
        return (
          <div key={`${i}:${step.id}`} className="flex flex-col gap-1">
            {before && !readOnly ? (
              <StepGave
                ran={sample.steps[before.id]}
                stale={
                  !!sample.steps[before.id] &&
                  sample.steps[before.id].key !== key
                }
                saves={savesOf(before)}
                writes={groups?.find((g) => g.id === before.id)?.writes}
                kind={kind}
                to={flows[i]?.gets
                  .filter((g) => g.from === before.id && g.output)
                  .map((g) => g.output as string)}
              />
            ) : (
              <Arrow />
            )}
            {addAt?.(i)}
            <Loop
              label={(() => {
                const l = loopOf(step)
                const n = step.forEach
                  ? preview(step.forEach)?.split(' ')[0]
                  : null
                return l && n ? `${l} — ${n} in the last test` : l
              })()}
            >
              <div
                ref={selected === i ? openRef : undefined}
                className={`rounded-md border-l-4 transition-shadow ${highlight === step.id || selected === i ? 'ring-2 ring-accent' : kindless ? 'ring-1 ring-danger' : ''}`}
                style={{ borderLeftColor: stepColor(i + 1).edge }}
              >
                <Card
                  title={
                    <span className="flex flex-wrap items-center gap-2">
                      <StepNumber n={i + 1} />
                      {!readOnly && (
                        <StepState
                          ran={ran}
                          stale={stale}
                          fallback={group?.state}
                          running={runningThis}
                          waiting={waiting}
                          since={sample.since}
                          live={sample.live[step.id]}
                          stage={sample.stage}
                          builds={
                            !sample.onHost || (step.run?.setup.length ?? 0) > 0
                          }
                        />
                      )}
                      {!readOnly &&
                        (step.run?.setup.length ?? 0) > 0 &&
                        prepared[step.id] === step.run?.setup.join('\n') && (
                          <Badge>prepared</Badge>
                        )}
                      {renaming === i ? (
                        <Input
                          size="sm"
                          aria-label={`Name of step ${i + 1}`}
                          className="min-w-0 max-w-xs"
                          autoFocus
                          value={typed}
                          onChange={(e) => setTyped(e.target.value)}
                          onFocus={(e) => e.target.select()}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                              e.preventDefault()
                              finishRename(i)
                            } else if (e.key === 'Escape') {
                              e.preventDefault()
                              e.stopPropagation()
                              setRenaming(null)
                            }
                          }}
                          onBlur={() => finishRename(i)}
                        />
                      ) : onRename && !readOnly ? (
                        <button
                          type="button"
                          className="min-w-0 text-left [overflow-wrap:anywhere] hover:underline"
                          title="Rename"
                          aria-label={`Rename step ${i + 1}: ${name}`}
                          onClick={() => startRename(i)}
                        >
                          {name}
                        </button>
                      ) : (
                        name
                      )}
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
                      <span className="flex flex-wrap items-center gap-2">
                        <IconButton
                          icon={Play}
                          aria-label={`Test up to step ${i + 1}`}
                          disabled={
                            !sample.canTest ||
                            !content ||
                            sample.running !== null
                          }
                          onClick={() =>
                            onTest
                              ? onTest(step.id)
                              : void sample.run(content, scripts, step.id)
                          }
                        />
                        <Link
                          to={selected === i ? base : `${base}/steps/${i + 1}`}
                          className="text-sm text-accent"
                          aria-current={selected === i ? 'true' : undefined}
                        >
                          {selected === i ? 'Close' : 'Edit'}
                        </Link>
                        {(onMove || onRename || onRemove) && (
                          <Menu
                            items={moveItems(i)}
                            trigger={({ open, toggle }) => (
                              <IconButton
                                icon={MoreVertical}
                                aria-label={`More for step ${i + 1}`}
                                aria-expanded={open}
                                aria-haspopup="menu"
                                onClick={toggle}
                              />
                            )}
                          />
                        )}
                      </span>
                    )
                  }
                >
                  <div className="space-y-2" data-step={step.id}>
                    {kindless && (
                      <p className="text-xs text-danger">
                        It doesn’t say what it does.{' '}
                        {!readOnly && (
                          <Link
                            to={`${base}/steps/${i + 1}`}
                            className="underline"
                          >
                            Choose it or remove the step
                          </Link>
                        )}
                      </p>
                    )}
                    {!readOnly && sample.toFix[step.id] && (
                      <p className="whitespace-pre-wrap text-xs text-danger">
                        {sample.toFix[step.id]}{' '}
                        <Link
                          to={`${base}/steps/${i + 1}`}
                          className="underline"
                        >
                          Fix this step
                        </Link>
                      </p>
                    )}
                    {!readOnly && ran?.exec.status === 'failed' && (
                      <p
                        className={`text-xs ${stale ? 'text-fg-muted' : 'text-danger'}`}
                      >
                        {firstLine(ran.exec.error) || 'It failed.'}
                      </p>
                    )}
                    {readOnly && shown === step.id && result?.(step)}
                    {selected === i && open ? (
                      <div className="flex flex-col gap-4">{open}</div>
                    ) : (
                      <StepFlow
                        step={step.id}
                        flow={flows[i]}
                        flows={flows}
                        steps={draft.steps}
                        preview={readOnly ? preview : undefined}
                        saves={
                          savesOf(step) ? `Saves ${savesOf(step)}s` : undefined
                        }
                        updates={isCode(step) ? 'Changes' : undefined}
                        takes={
                          step.plugin === APPLY_STEP
                            ? savesChangesFrom(
                                draft.steps,
                                i,
                                (id) =>
                                  groups?.find((g) => g.id === id)?.writes,
                              )
                            : undefined
                        }
                        focus={focus}
                        onFocus={onFocus}
                      />
                    )}
                  </div>
                </Card>
              </div>
            </Loop>
            {last && !readOnly && ran && (
              <StepGave
                ran={ran}
                stale={stale}
                saves={savesOf(step)}
                writes={group?.writes}
                kind={kind}
              />
            )}
          </div>
        )
      })}
      {addAt && (
        <>
          <Arrow />
          {addAt(draft.steps.length)}
        </>
      )}
    </div>
  )
}
