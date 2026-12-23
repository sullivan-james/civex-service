import type { StepInfo } from '../api/steps'
import type { DraftStep, WorkflowDraft } from './workflowModel'
import { isCode, placesOf } from './workflowModel'
import { pluralize } from './exportLevels'
import { givesOf, portsAbove, SAVE, type Port } from './stepPorts'

/** What one step takes and gives, as the pipeline draws it. */
export interface StepFlow {
  /** Each port it gets, under its own name for it (`port`: undefined when no
   * step above gives it). */
  gets: { name: string; port: Port | undefined }[]
  gives: Omit<Port, 'from'>[]
}

/** The gets and gives of every step, in order. */
export function flowOf(draft: WorkflowDraft, infos: StepInfo[]): StepFlow[] {
  return draft.steps.map((step, i) => {
    const above = portsAbove(i, draft.steps, draft.inputs, infos)
    return {
      gets: Object.entries(step.gets).map(([slot, name]) => ({
        name: isCode(step) ? slot : name,
        port: above.find((p) => p.name === name),
      })),
      gives: givesOf(step, infos),
    }
  })
}

/** The start of the workflow as one line: "Runs on Recordings · when you start
 * it, or when Selection Table File changes". */
export function startSentence(
  draft: WorkflowDraft,
  kind: string,
  labelOf: (field: string) => string = (f) => f,
): string {
  const how = ['when you start it']
  if (draft.onCreated) how.push('when one is added')
  if (draft.onUpdated) {
    const f = draft.watchFields
    how.push(
      f.length === 0
        ? 'when one changes'
        : f.length <= 3
          ? `when ${f.map(labelOf).join(' or ')} changes`
          : `when any of ${f.length} fields changes`,
    )
  }
  if (draft.schedule) how.push('on a schedule')
  if (draft.after)
    how.push(
      `after ${draft.after.workflow || 'another workflow'} ${draft.after.when === 'finished' ? 'finishes' : 'succeeds'}`,
    )
  const last = how.pop() as string
  const when = how.length ? `${how.join(', ')}, or ${last}` : last
  const matching = draft.schedule?.where || draft.onlyWhere
  return `Runs on ${matching ? 'matching ' : ''}${kind}s · ${when}`
}

/** What it may change: only a Save step changes records. */
export function savesPhrase(
  draft: WorkflowDraft,
  kindOf: (schema: string) => string = (s) => s,
): string {
  const saves = draft.steps.filter((s) => s.uses === SAVE)
  const kinds = new Set(
    saves.map((s) => String(s.config.schema || draft.schema)),
  )
  kinds.delete('')
  const named = [...kinds].map((k) => pluralize(kindOf(k)))
  return saves.length === 0
    ? 'saves no records'
    : `saves ${named.join(', ') || 'records'}`
}

/** The line over the workflow: what starts it, where it can run and what it
 * may change. */
export function summaryLine(
  draft: WorkflowDraft,
  kind: string,
  labelOf?: (field: string) => string,
  kindOf?: (schema: string) => string,
): string {
  const places = placesOf(draft)
  const where = places.length === 2 ? 'host and computers' : 'computers only'
  return `${startSentence(draft, kind, labelOf)} · ${savesPhrase(draft, kindOf)} · ${where}`
}

/** A step id as a name: find_calls -> Find calls. */
export function stepName(id: string): string {
  const t = id.replace(/[_-]+/g, ' ').trim()
  return t.charAt(0).toUpperCase() + t.slice(1)
}

/** A step's title on its card: the name it was given, else what it runs (its
 * file or folder) or its action's name. */
export function stepTitle(
  step: DraftStep,
  plugins: Pick<StepInfo, 'id' | 'name'>[],
): string {
  if (step.name?.trim()) return step.name.trim()
  if (isCode(step)) return stepName(step.id)
  return (
    plugins.find((p) => p.id === step.uses)?.name ??
    (step.uses || 'Step without a kind')
  )
}
