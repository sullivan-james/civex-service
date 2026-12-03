import type { ReactNode } from 'react'
import type { Schema } from '../../../api/schemas'
import type { Collection } from '../../../api/collections'
import {
  Badge,
  Field,
  Input,
  Subheading,
  TabNav,
  TabPanel,
  Textarea,
  useTabParam,
} from '../../ui'
import {
  allowRule,
  isCode,
  placesOf,
  type DraftPermissions,
  type WorkflowDraft,
} from '../../../utils/workflowModel'
import { permissionGaps } from '../../../utils/permissionGaps'
import type { Problems } from '../../../utils/workflowChecks'
import { useSample } from '../Sample'
import {
  ComputerChoice,
  DataAccess,
  InternetChoice,
} from './PermissionsSection'
import { SecretsPage } from './SecretsPage'
import { ResourcesFields } from './EnvironmentSection'

export type SettingsPage =
  | 'general'
  | 'access'
  | 'permissions'
  | 'internet'
  | 'secrets'
  | 'resources'
  | 'computer'

const TITLES: Record<SettingsPage, string> = {
  general: 'General',
  access: 'Access',
  permissions: 'Permissions',
  internet: 'Internet',
  secrets: 'Secrets',
  resources: 'Resources',
  computer: 'Files on this computer',
}

/** The problem keys (`utils/workflowChecks.ts`) each page shows. */
const KEYS: Partial<Record<SettingsPage, string[]>> = {
  general: ['name'],
  internet: ['network'],
}

/** The query parameter that names the page, beside the editor's `tab`. */
export const SETTINGS_PAGE_PARAM = 'page'

/** How many problems the Settings pages show, for the tab's label. */
export function settingsProblemCount(problems: Problems): number {
  return Object.values(KEYS)
    .flat()
    .filter((k) => problems[k]).length
}

/** A tab's name with how many problems wait on it, read as "General: 1 to
 * fix". */
export function WithProblems({
  count,
  children,
}: {
  count: number
  children: ReactNode
}) {
  return (
    <span className="flex items-center gap-2">
      {children}
      {count > 0 && (
        <Badge variant="danger" className="px-1.5 py-0">
          <span aria-hidden>{count}</span>
          <span className="sr-only">{`: ${count} to fix`}</span>
        </Badge>
      )}
    </span>
  )
}

/** A workflow's settings, a page each: what is rarely changed, out of the
 * way of its steps. Changes go into the same draft as the steps, so the
 * editor's one Save keeps both. Without a readable draft only what the
 * host adds (`extras`) is shown. */
export function WorkflowSettings({
  draft,
  onChange,
  schemas,
  collections,
  problems,
  onOff,
  extras = {},
}: {
  draft: WorkflowDraft | null
  onChange: (draft: WorkflowDraft) => void
  schemas: Schema[]
  collections: Collection[]
  problems: Problems
  /** Whether it starts by itself: the editor's own switch. */
  onOff?: ReactNode
  /** What the page around adds to General and Access. */
  extras?: { general?: ReactNode; access?: ReactNode }
}) {
  const sample = useSample()
  const gaps = permissionGaps(sample.last?.result)
  const places = draft ? placesOf(draft) : []
  // A page is listed only when it has something on it.
  const shown: SettingsPage[] = [
    ...(draft || onOff || extras.general ? (['general'] as const) : []),
    ...(extras.access ? (['access'] as const) : []),
    ...(draft ? (['permissions', 'internet', 'secrets'] as const) : []),
    ...(draft?.setup.hub ? (['resources'] as const) : []),
    ...(draft && places.includes('computers') ? (['computer'] as const) : []),
  ]
  const tabs = shown.map((id) => ({ id }))
  const [page, setPage, pageHref] = useTabParam<SettingsPage>(
    tabs,
    shown[0] ?? 'general',
    SETTINGS_PAGE_PARAM,
  )
  if (shown.length === 0) return null
  const count = (id: SettingsPage) =>
    (KEYS[id] ?? []).filter((k) => problems[k]).length
  const label = (id: SettingsPage) => (
    <WithProblems count={count(id)}>{TITLES[id]}</WithProblems>
  )
  const perms = (p: Partial<DraftPermissions>) =>
    draft && onChange({ ...draft, permissions: { ...draft.permissions, ...p } })

  return (
    <div className="grid grid-cols-1 items-start gap-4 md:grid-cols-[minmax(9rem,12rem)_minmax(0,1fr)]">
      <TabNav
        label="Settings"
        orientation="vertical"
        tabs={shown.map((id) => ({ id, label: label(id) }))}
        value={page}
        onChange={setPage}
        hrefFor={pageHref}
      />
      <TabPanel id={page} value={page}>
        <div className="flex min-w-0 max-w-2xl flex-col gap-4">
          <Subheading as="h2">{TITLES[page]}</Subheading>
          {page === 'general' && (
            <>
              {draft && (
                <>
                  <Field label="Name" required error={problems.name}>
                    <Input
                      value={draft.name}
                      onChange={(e) =>
                        onChange({ ...draft, name: e.target.value })
                      }
                      placeholder="Fill the date from the recording’s name"
                    />
                  </Field>
                  <Field label="What it’s for">
                    <Textarea
                      rows={2}
                      value={draft.description}
                      onChange={(e) =>
                        onChange({ ...draft, description: e.target.value })
                      }
                    />
                  </Field>
                </>
              )}
              {onOff}
              {extras.general}
            </>
          )}
          {page === 'access' && extras.access}
          {page === 'permissions' && draft && (
            <>
              <p className="text-sm text-fg-muted">
                What this workflow is allowed to do when it runs. Who may edit,
                run or approve it is set under Access.
              </p>
              <DataAccess
                permissions={draft.permissions}
                schemas={schemas}
                collections={collections}
                builtinsOnly={!draft.steps.some(isCode)}
                scheduled={draft.schedule !== null}
                gaps={gaps}
                onAllow={(g) =>
                  onChange(
                    allowRule(
                      draft,
                      { kind: g.kind, collection: g.collection },
                      g.fields,
                      g.ops,
                    ),
                  )
                }
                onChange={perms}
              />
            </>
          )}
          {page === 'internet' && draft && (
            <>
              <InternetChoice
                permissions={draft.permissions}
                onChange={perms}
                onComputers={places.includes('computers')}
              />
              {problems.network && (
                <p className="text-sm text-danger">{problems.network}</p>
              )}
            </>
          )}
          {page === 'secrets' && draft && (
            <SecretsPage
              names={draft.permissions.secrets}
              steps={draft.steps}
              onChange={(secrets) => perms({ secrets })}
            />
          )}
          {page === 'resources' && draft && (
            <ResourcesFields
              resources={draft.resources}
              onChange={(resources) => onChange({ ...draft, resources })}
            />
          )}
          {page === 'computer' && draft && (
            <ComputerChoice permissions={draft.permissions} onChange={perms} />
          )}
        </div>
      </TabPanel>
    </div>
  )
}
