import type { StepInfo } from '../api/steps'
import type { WorkflowDraft } from './workflowModel'
import { INPUT_SOURCE } from './workflowModel'

/** What one step takes and gives, as the pipeline draws it. */
export interface StepFlow {
  /** Each thing it gets, and where from (`from` is a step id, or null for the
   * record or the start). */
  gets: { name: string; from: string | null; output: string | null }[]
  /** The named outputs later steps can read. */
  gives: string[]
}

/** Names a command hands on (`civex output name=value`): what a step's
 * `outputs:` is filled from, so it is rarely typed. */
export function outputsOfCommand(command: string): string[] {
  const names: string[] = []
  const re = /civex\s+output\s+((?:[A-Za-z_]\w*=\S*\s*)+)/g
  for (const m of command.matchAll(re)) {
    for (const part of m[1].trim().split(/\s+/)) {
      const name = part.split('=')[0]
      if (name && !names.includes(name)) names.push(name)
    }
  }
  return names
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
      const files = step.run.files.length ? step.run.files : fileFields
      for (const f of files) gets.push({ name: f, from: null, output: null })
      for (const c of childGets)
        gets.push({ name: c, from: null, output: null })
      gives.push(...step.run.outputs)
    } else {
      const plugin = plugins.find((p) => p.id === step.plugin)
      for (const o of plugin?.outputs ?? []) gives.push(o.name)
    }
    // What a step is given (`inputs:`), from an earlier step or the start.
    for (const [name, ref] of Object.entries(step.inputs)) {
      if (!ref) continue
      const [from, output] = ref.split('.')
      gets.push(
        from === INPUT_SOURCE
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

/** The start of the workflow as one sentence: "When a Recording changes · on
 * a schedule · by hand · for each Recording". */
export function startSentence(draft: WorkflowDraft, kind: string): string[] {
  const when: string[] = []
  if (draft.onCreated) when.push('is added')
  if (draft.onUpdated)
    when.push(
      draft.watchFields.length
        ? `its ${draft.watchFields.join(', ')} changes`
        : 'changes',
    )
  const parts: string[] = []
  if (when.length) parts.push(`When a ${kind} ${when.join(' or ')}`)
  if (draft.schedule) parts.push('on a schedule')
  parts.push('by hand')
  parts.push(`for each ${draft.schedule?.where ? 'matching ' : ''}${kind}`)
  return parts
}
