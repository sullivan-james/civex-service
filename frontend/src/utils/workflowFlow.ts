import type { StepInfo } from '../api/steps'
import type { DraftStep, WorkflowDraft } from './workflowModel'
import { INPUT_SOURCE } from './workflowModel'

/** What one step takes and gives, as the pipeline draws it. */
export interface StepFlow {
  /** Each thing it gets, and where from (`from` is a step id, or null for the
   * record or the start). */
  gets: { name: string; from: string | null; output: string | null }[]
  /** The named outputs later steps can read. */
  gives: string[]
}

/** Names a command hands on (`civex output name=value`). */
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

/** Names a command reads from earlier steps (`civex output get name`). */
export function readsOfCommand(command: string): string[] {
  return [...command.matchAll(/civex\s+output\s+get\s+([A-Za-z_]\w*)/g)].map(
    (m) => m[1],
  )
}

/** The gets and gives of every step, in order. A step's gets from "earlier"
 * only name a step that comes before it. */
export function flowOf(
  draft: WorkflowDraft,
  plugins: StepInfo[],
  fileFields: string[],
): StepFlow[] {
  const flows: StepFlow[] = []
  draft.steps.forEach((step, i) => {
    const gets: StepFlow['gets'] = []
    const gives: string[] = []
    if (step.run) {
      const files = step.run.files.length ? step.run.files : fileFields
      for (const f of files) gets.push({ name: f, from: null, output: null })
      for (const name of readsOfCommand(step.run.command)) {
        let from: string | null = null
        for (let j = 0; j < i; j++) {
          if (draft.steps[j].run && flows[j].gives.includes(name))
            from = draft.steps[j].id
        }
        gets.push({ name, from, output: name })
      }
      gives.push(...outputsOfCommand(step.run.command))
    } else {
      for (const [name, ref] of Object.entries(step.inputs)) {
        if (!ref) continue
        const [from, output] = ref.split('.')
        gets.push(
          from === INPUT_SOURCE
            ? { name, from: null, output: output ?? null }
            : { name, from, output: output ?? null },
        )
      }
      const plugin = plugins.find((p) => p.id === step.plugin)
      for (const o of plugin?.outputs ?? []) gives.push(o.name)
    }
    flows.push({ gets, gives })
  })
  return flows
}

/** Whether a step reads output `output` of step `from`. */
export function uses(flow: StepFlow, from: string, output: string): boolean {
  return flow.gets.some((g) => g.from === from && g.output === output)
}

export function stepTitle(step: DraftStep, plugin?: StepInfo): string {
  if (step.run) return 'Run commands'
  if (step.uses) return step.uses.replace(/^\.\//, '')
  return plugin?.name ?? (step.plugin || 'New step')
}

/** The start of the workflow as one sentence: "For each Recording · when it
 * changes · by hand · on a schedule". */
export function startSentence(draft: WorkflowDraft, kind: string): string[] {
  const when: string[] = []
  if (draft.onCreated) when.push('is created')
  if (draft.onUpdated)
    when.push(
      draft.watchFields.length
        ? `${draft.watchFields.join(', ')} changes`
        : 'changes',
    )
  const parts = [`For each ${kind}`]
  if (when.length) parts.push(`when it ${when.join(' or ')}`)
  parts.push('by hand')
  if (draft.schedule) parts.push('on a schedule')
  return parts
}
