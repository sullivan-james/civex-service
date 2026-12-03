/** The words the workflow screens use, in one place, so a run, a step and its
 * trigger are called the same thing everywhere. Plain words, no internals. */
export const GLOSSARY = {
  /** One go at a workflow. */
  run: 'run',
  runs: 'runs',
  /** One part of what a workflow does. */
  step: 'step',
  steps: 'steps',
  /** What made a run start. */
  why: 'Why it ran',
  /** What came of it. */
  what: 'What happened',
  stop: 'Stop',
  runAgain: 'Run again',
  runAgainOnFailed: 'Run again on failed',
  setUpAgain: 'Set up again',
  runFresh: 'Run fresh',
  /** What a step printed. */
  output: 'Output',
  /** What the host did for a step. */
  hostNotes: 'From the host',
  environment: 'Environment',
  /** An old run's step that saved what the code steps changed (civex.apply). */
  saveToRecord: 'Save to record',
  /** A run's last phase: saving what its steps changed. */
  saving: 'Saving',
} as const

/** The status of a run, as people say it. `failed` stays "Failed": a run that
 * went wrong is not "stopped", which is what you do to one. */
export function runStatusLabel(status: string): string {
  switch (status) {
    case 'pending':
      return 'Waiting'
    case 'running':
      return 'Working'
    case 'completed':
      return 'Done'
    case 'failed':
      return 'Failed'
    case 'cancelled':
      return 'Stopped'
    case 'review':
      return 'Waiting for review'
    case 'approval':
      return 'Waiting for approval'
    case 'not_started':
      return 'Not started'
    case 'rejected':
      return 'Rejected'
    case 'expired':
      return 'Expired'
    default:
      return status
  }
}

/** A step's status, in the same words. */
export function stepStatusLabel(status: string): string {
  switch (status) {
    case 'success':
    case 'completed':
      return 'Done'
    case 'skipped':
      return 'Skipped'
    default:
      return runStatusLabel(status)
  }
}

/** "1 warning", "2 warnings". */
export function warningsText(n: number): string {
  return `${n} ${n === 1 ? 'warning' : 'warnings'}`
}
