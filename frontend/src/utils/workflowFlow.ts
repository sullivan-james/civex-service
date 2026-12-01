import type { StepInfo } from '../api/steps'
import type { DraftStep, WorkflowDraft } from './workflowModel'
import { INPUT_SOURCE, RECORD_SOURCE } from './workflowModel'

/** What one step takes and gives, as the pipeline draws it. */
export interface StepFlow {
  /** Each thing it gets, and where from (`from` is a step id, or null for the
   * record or the start). */
  gets: { name: string; from: string | null; output: string | null }[]
  /** The named outputs later steps can read. */
  gives: string[]
}

/** The gets and gives of every step, in order. A step's gets from "earlier"
 * only name a step that comes before it. */
export function flowOf(
  draft: WorkflowDraft,
  plugins: StepInfo[],
  fileFields: string[],
  /** What the steps are given of the records under each record
   * (`children:`), as "Selections of this Recording". */
  childGets: string[] = [],
): StepFlow[] {
  const flows: StepFlow[] = []
  draft.steps.forEach((step, i) => {
    const gets: StepFlow['gets'] = []
    const gives: string[] = []
    if (step.run) {
      // (what it uses is in `inputs:`; here only files it is told to stage)
      for (const f of step.run.files)
        gets.push({ name: f, from: null, output: null })
      for (const c of childGets)
        gets.push({ name: c, from: null, output: null })
      gives.push(...step.run.outputs)
    } else {
      const plugin = plugins.find((p) => p.id === step.plugin)
      for (const o of plugin?.outputs ?? []) if (!o.detail) gives.push(o.name)
    }
    // What a step is given (`inputs:`), from an earlier step or the start.
    for (const [name, ref] of Object.entries(step.inputs)) {
      if (!ref) continue
      const [from, output] = ref.split('.')
      gets.push(
        from === INPUT_SOURCE || from === RECORD_SOURCE
          ? { name, from: null, output: output ?? null }
          : { name, from, output: output ?? null },
      )
    }
    // The item a looping step runs for.
    if (step.forEach) {
      const [from, output] = step.forEach.split('.')
      gets.push({ name: 'item', from, output: output ?? null })
    }
    flows.push({ gets, gives })
  })
  return flows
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
  if (step.run) return step.run.file ?? stepName(step.id)
  if (step.uses !== undefined) return step.uses.replace(/^\.\//, '')
  return (
    plugins.find((p) => p.id === step.plugin)?.name ??
    (step.plugin || 'Step without a kind')
  )
}

/** The first part of a Try preview: "18 rows · columns a, b" -> "18 rows". */
export const shortPreview = (p: string | null | undefined) =>
  p ? p.split(' · ')[0] : null
