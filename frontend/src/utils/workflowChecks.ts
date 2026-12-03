import { cronProblem } from './cron'
import { imageProblem } from './workflowEnvironments'
import type { WorkflowDraft } from './workflowModel'
import type { WorkflowValidationIssue } from './workflowValidationErrors'
import { groupWorkflowValidationErrors } from './workflowValidationErrors'

/**
 * What is wrong with a workflow, by the field to show it beside. Keys:
 * `name`, `schema`, `cron`, `after`, `network`, `image` (the hub setup's),
 * and `<step id>/command`, `<step id>/files`, `<step id>` (the step as a
 * whole). The checks are the
 * ones civex makes when it saves, so the answer comes before the save.
 */
export type Problems = Record<string, string>

export function checkDraft(
  draft: WorkflowDraft,
  fileFields: string[] | null,
): Problems {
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
  const hub = draft.setup.hub
  if (hub) {
    const imageBad = hub.image.trim()
      ? imageProblem(hub.image)
      : 'Choose what it starts from.'
    if (imageBad) out.image = imageBad
  }
  for (const step of draft.steps) {
    const run = step.run
    if (!run) continue
    if (!run.command.trim()) out[`${step.id}/command`] = 'Write the command.'
    else if (run.command.includes('\n'))
      out[`${step.id}/command`] = 'One line: put longer code in a script.'
    if (fileFields) {
      const gone = run.files.filter((f) => !fileFields.includes(f))
      if (gone.length > 0)
        out[`${step.id}/files`] =
          `${gone.join(', ')} ${gone.length === 1 ? 'is' : 'are'} not a file field of this kind of record.`
    }
  }
  return out
}

/** The field a server message is about, from the words it names. */
function fieldOf(message: string): 'command' | 'files' | null {
  const m = message.toLowerCase()
  if (m.includes('commands') || m.includes('`run`')) return 'command'
  if (m.includes('files')) return 'files'
  return null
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
        const f = fieldOf(message)
        if (f) key = `${step}/${f}`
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
