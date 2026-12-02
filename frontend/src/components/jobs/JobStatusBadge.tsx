import { type WorkflowJob } from '../../api/workflows'
import { Badge } from '../ui'
import { AlertTriangle, Check, XCircle, RefreshCw, Clock } from '../ui/icons'
import { runStatusLabel } from '../../utils/glossary'
import { runProblems } from '../../utils/runNarrative'

export default function JobStatusBadge({
  status,
  problems = 0,
  warnings = 0,
  notAllowed = 0,
}: {
  status: WorkflowJob['status']
  /** Things a completed run still got wrong (see `runProblems`). */
  problems?: number
  /** Warnings the run's steps left (`civex warn`). */
  warnings?: number
  /** Changes the workflow may not make, left out. */
  notAllowed?: number
}) {
  switch (status) {
    case 'completed':
      if (notAllowed > 0)
        return (
          <Badge variant="attention" className="gap-1">
            <AlertTriangle size={12} /> {notAllowed.toLocaleString()} not
            allowed
          </Badge>
        )
      // Rows or files left unsaved, or nothing saved at all, leave warnings:
      // the run finished, but not as asked.
      if (problems > 0 || warnings > 0) {
        const parts = [
          problems > 0 &&
            `${problems} ${problems === 1 ? 'problem' : 'problems'}`,
          warnings > 0 &&
            `${warnings} ${warnings === 1 ? 'warning' : 'warnings'}`,
        ].filter(Boolean)
        return (
          <span title={parts.join(' and ')}>
            <Badge variant="attention" className="gap-1">
              <XCircle size={12} /> Finished with problems
            </Badge>
          </span>
        )
      }
      return (
        <Badge variant="success" className="gap-1">
          <Check size={12} /> {runStatusLabel('completed')}
        </Badge>
      )
    case 'failed':
      return (
        <Badge variant="danger" className="gap-1">
          <XCircle size={12} /> {runStatusLabel('failed')}
        </Badge>
      )
    case 'cancelled':
      return (
        <Badge variant="default" className="gap-1">
          <XCircle size={12} /> {runStatusLabel('cancelled')}
        </Badge>
      )
    case 'running':
      return (
        <span className="inline-flex items-center gap-1 text-xs font-medium text-accent">
          <RefreshCw size={12} className="animate-spin" />{' '}
          {runStatusLabel('running')}
        </span>
      )
    default:
      return (
        <Badge variant="default" className="gap-1">
          <Clock size={12} /> {runStatusLabel('pending')}
        </Badge>
      )
  }
}
