import { Link } from 'react-router'
import { Card } from '../../ui'
import type { DraftPermissions } from '../../../utils/workflowModel'
import { SETTINGS_PAGE_PARAM } from './WorkflowSettings'

/** What the workflow may do, at a glance under the steps, each line linking
 * to the Settings page where it is changed. */
export function PermissionsGlance({
  permissions,
  base,
}: {
  permissions: DraftPermissions
  /** The editor's own address; without it the lines are plain text. */
  base: string
}) {
  const net = permissions.network
  const internet =
    net.steps === 'any'
      ? 'Any site'
      : Array.isArray(net.steps)
        ? `Package sites and ${net.steps.length} other site${net.steps.length === 1 ? '' : 's'}`
        : 'Package sites only'
  const rules = permissions.data.length
  const rows: [string, string, string][] = [
    [
      'Saving',
      permissions.review
        ? 'Changes wait for approval'
        : 'Changes are saved straight away',
      'permissions',
    ],
    [
      'Records',
      rules === 0
        ? 'Can’t change any'
        : `${rules} rule${rules === 1 ? '' : 's'} for what it may change`,
      'permissions',
    ],
    ['Internet', internet, 'internet'],
    [
      'Secrets',
      permissions.secrets.length === 0
        ? 'None'
        : `${permissions.secrets.length} given to its steps`,
      'secrets',
    ],
  ]
  return (
    <Card title="Permissions">
      <dl className="flex flex-col gap-1 text-sm">
        {rows.map(([name, value, page]) => (
          <div key={name} className="flex flex-wrap items-baseline gap-x-2">
            <dt className="w-20 shrink-0 text-fg-muted">{name}</dt>
            <dd className="min-w-0 flex-1 [overflow-wrap:anywhere]">
              {base ? (
                <Link
                  className="text-accent hover:underline"
                  to={`${base}?tab=settings&${SETTINGS_PAGE_PARAM}=${page}`}
                >
                  {value}
                </Link>
              ) : (
                value
              )}
            </dd>
          </div>
        ))}
      </dl>
    </Card>
  )
}
