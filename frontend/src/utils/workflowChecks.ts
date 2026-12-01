import { cronProblem } from './cron'
import { imageProblem } from './workflowEnvironments'
import type { WorkflowDraft } from './workflowModel'
import type { WorkflowValidationIssue } from './workflowValidationErrors'
import { groupWorkflowValidationErrors } from './workflowValidationErrors'

/**
 * What is wrong with a workflow, by the field to show it beside. Keys:
 * `name`, `schema`, `cron`, `host` (where it runs), `network`, `image`,
 * `children`, and `<step id>/command`, `<step id>/image`, `<step id>/setup`,
 * `<step id>/files`, `<step id>` (the step as a whole). The checks are the
 * ones civex makes when it saves, so the answer comes before the save.
 */
export type Problems = Record<string, string>

export function checkDraft(
  draft: WorkflowDraft,
  fileFields: string[] | null,
): Problems {
  const out: Problems = {}
  if (!draft.name.trim()) out.name = 'Give it a name.'
  const triggered = draft.onCreated || draft.onUpdated
  if (!draft.schema && (triggered || draft.children.length > 0)) {
    out.schema = triggered
      ? 'Choose the kind of record it runs on.'
      : 'Children are the children of one kind of record: choose it.'
  }
  if (draft.schedule) {
    const bad = cronProblem(draft.schedule.cron)
    if (bad) out.cron = bad
    if (draft.runsOn !== 'server')
      out.host =
        'A schedule needs a host to start it: turn on “keep running when my computer is off”.'
  }
  if (draft.after && !draft.after.workflow)
    out.after = 'Choose the workflow it follows.'
  if (draft.network !== null && draft.network.length === 0)
    out.network = 'Name the addresses it may reach.'
  const imageBad = imageProblem(draft.image)
  if (imageBad) out.image = imageBad
  for (const step of draft.steps) {
    const run = step.run
    if (!run) continue
    if (!run.command.trim())
      out[`${step.id}/command`] = 'Write the commands to run.'
    const bad = imageProblem(run.image)
    if (bad) out[`${step.id}/image`] = bad
    if (run.setup.length > 0 && !run.image && !draft.image)
      out[`${step.id}/setup`] = 'Setup needs an environment: choose one above.'
    if (fileFields) {
      const gone = run.files.filter((f) => !fileFields.includes(f))
      if (gone.length > 0)
        out[`${step.id}/files`] =
          `${gone.join(', ')} ${gone.length === 1 ? 'is' : 'are'} not a file field of this kind of record.`
    }
  }
  return out
}

/** When it follows a workflow that runs somewhere else: the other one's end
 * doesn't start it there. */
export function afterPlaceProblem(
  draft: WorkflowDraft,
  other: 'device' | 'server' | null,
): string | null {
  if (!draft.after || other === null || other === draft.runsOn) return null
  return other === 'server'
    ? 'That one runs on a host and this one on this computer: it won’t start this one.'
    : 'That one runs on this computer and this one on a host: it won’t start this one.'
}

/** The field a server message is about, from the words it names. */
function fieldOf(
  message: string,
): 'command' | 'image' | 'setup' | 'files' | null {
  const m = message.toLowerCase()
  if (m.includes('setup')) return 'setup'
  if (m.includes('image')) return 'image'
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
        key =
          lower.includes('needs `runs_on') || lower.includes('needs runs_on')
            ? 'host'
            : 'cron'
      } else if (lower.includes('network') || lower.includes('secrets')) {
        key = 'network'
      } else if (lower.includes('children')) {
        key = 'children'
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
