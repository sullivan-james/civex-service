import { cronProblem } from './cron'
import { imageProblem } from './workflowEnvironments'
import type { WorkflowDraft } from './workflowModel'
import type { WorkflowValidationIssue } from './workflowValidationErrors'
import { groupWorkflowValidationErrors } from './workflowValidationErrors'

/**
 * What is wrong with a workflow, by the field to show it beside. Keys:
 * `name`, `schema`, `cron`, `after`, `network`, `image` (the environment's),
 * and `<step id>/command`. The checks are the ones civex makes when it saves, so the answer comes before the save.
 */
export type Problems = Record<string, string>

export function checkDraft(draft: WorkflowDraft): Problems {
  const out: Problems = {}
  if (!draft.name.trim()) out.name = 'Give it a name.'
  if (!draft.schema && (draft.onCreated || draft.onUpdated))
    out.schema = 'Choose the kind of record it runs on.'
  if (draft.schedule) {
    const bad = cronProblem(draft.schedule.cron)
    if (bad) out.cron = bad
  }
  if (draft.after && !draft.after.workflow)
    out.after = 'Choose the workflow it follows.'
  const env = draft.environment
  if (env) {
    const imageBad = env.image.trim()
      ? imageProblem(env.image)
      : 'Choose what it starts from.'
    if (imageBad) out.image = imageBad
  }
  for (const step of draft.steps) {
    const run = step.run
    if (run === undefined) continue
    if (!run.trim()) out[`${step.id}/command`] = 'Write the command.'
    else if (run.includes('\n'))
      out[`${step.id}/command`] = 'One line: put longer code in a script.'
  }
  return out
}

/** What civex said on a save, placed beside the field it is about; the rest
 * stays with its step (or the workflow) as a plain message. */
export function placeIssues(issues: WorkflowValidationIssue[] | null): {
  fields: Problems
  rest: Map<string, string[]>
} {
  const fields: Problems = {}
  const rest = new Map<string, string[]>()
  for (const g of groupWorkflowValidationErrors(issues ?? [])) {
    const step = g.step ?? ''
    for (const message of g.messages) {
      const lower = message.toLowerCase()
      let key: string | null = null
      if (step) {
        if (lower.includes('`run`')) key = `${step}/command`
      } else if (lower.includes('cron') || lower.includes('schedule')) {
        key = 'cron'
      } else if (lower.includes('network') || lower.includes('secrets')) {
        key = 'network'
      } else if (lower.includes('workflow_finished')) {
        key = 'after'
      } else if (lower.includes('triggers.where')) {
        key = 'onlyWhere'
      } else if (lower.includes('batch')) {
        key = 'when'
      } else if (lower.includes('image')) {
        key = 'image'
      }
      if (key && !(key in fields)) fields[key] = message
      else rest.set(step, [...(rest.get(step) ?? []), message])
    }
  }
  return { fields, rest }
}
