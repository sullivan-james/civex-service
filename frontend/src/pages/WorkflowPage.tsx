import { useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { useSteps } from '../hooks/useSteps'
import { useLibrary, useLibraryItem, useRemoteStatus } from '../hooks/useRemote'
import {
  useDeleteWorkflow,
  useSetWorkflowEnabled,
  useWorkflow,
  useWorkflows,
} from '../hooks/useWorkflows'
import { errorMessage } from '../lib/errors'
import {
  sharingLabel,
  sharingState,
  workflowRows,
} from '../utils/workflowSharing'
import {
  Badge,
  Button,
  CheckRow,
  ConfirmDialog,
  ErrorState,
  Page,
  TabNav,
  TabPanel,
  useTabParam,
  type PageMenuAction,
} from '../components/ui'
import { LibraryInstallDialog } from '../components/workflows/LibraryInstallDialog'
import { PublishDialog } from '../components/workflows/PublishDialog'
import { RecentRuns } from '../components/workflows/RecentRuns'
import { WorkflowHealth } from '../components/workflows/WorkflowHealth'
import { WorkflowSharing } from '../components/workflows/WorkflowSharing'
import { WorkflowPipeline } from '../components/workflows/WorkflowPipeline'
import { StoppedNotice } from '../components/workflows/StoppedNotice'
import { TrialPanel } from '../components/workflows/TrialPanel'
import { Slot } from '../components/host/Slot'
import { useFeatures } from '../hooks/useFeatures'
import { workflowsInLibrary } from '../utils/features'
import { runOnHref } from '../utils/runOn'

const TABS = [
  { id: 'overview', label: 'Overview' },
  { id: 'try', label: 'Try it' },
  { id: 'sharing', label: 'Sharing' },
  { id: 'settings', label: 'Settings' },
] as const
type TabId = (typeof TABS)[number]['id']

/** One workflow: what it does, and how it stands with the library (its
 * versions, publishing, installing). A workflow only in the library has a page
 * too, from which it is installed. */
export default function WorkflowPage() {
  const { stem = '' } = useParams()
  const navigate = useNavigate()
  const [tab, setTab] = useTabParam<TabId>(TABS, 'overview')
  const { data: local, isLoading, error } = useWorkflows()
  const { data: status } = useRemoteStatus()
  const inLibrary = workflowsInLibrary(useFeatures())
  const sharing = !inLibrary && !!status && (status.serving || !!status.remote)
  const { data: library = [] } = useLibrary()
  const { data: plugins = [] } = useSteps()
  const deleteWf = useDeleteWorkflow()
  const setEnabled = useSetWorkflowEnabled()
  const { data: detail } = useWorkflow(tab === 'try' ? stem : '')
  const [installing, setInstalling] = useState(false)
  const [publishing, setPublishing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [deleteWarning, setDeleteWarning] = useState<string | null>(null)

  const row = workflowRows(local ?? [], sharing ? library : []).find(
    (r) => r.stem === stem,
  )
  const breadcrumbs = [{ label: 'Workflows', to: '/workflows' }]
  if (isLoading || !local) {
    return <Page breadcrumbs={breadcrumbs} loading="Loading…" />
  }
  if (error || !row) {
    return (
      <Page
        breadcrumbs={breadcrumbs}
        error={
          <ErrorState
            message={
              error
                ? errorMessage(error)
                : `There is no workflow '${stem}' here or in the library.`
            }
          />
        }
      />
    )
  }

  const state = sharingState(row)
  const badge = sharingLabel(row)
  const secondary: PageMenuAction[] = []
  const off = !!row.local && !row.local.enabled && row.triggers.length > 0
  const toggle = (enabled: boolean) => setEnabled.mutate({ stem, enabled })
  if (row.local) {
    secondary.push({
      label: 'See its runs',
      onClick: () =>
        navigate(`/runs?workflow=${encodeURIComponent(row.local!.name)}`),
    })
    if (sharing && (state === 'not-shared' || state === 'changed')) {
      secondary.push({
        label: state === 'changed' ? 'Publish changes…' : 'Publish…',
        onClick: () => setPublishing(true),
      })
    }
    secondary.push({
      label: 'Delete…',
      variant: 'danger',
      onClick: () => {
        setDeleteWarning(null)
        setDeleting(true)
      },
    })
  }

  return (
    <Page
      breadcrumbs={[...breadcrumbs, { label: row.name }]}
      title={row.name}
      meta={
        (off || sharing || row.local?.stopped) && (
          <span className="flex flex-wrap items-center gap-2 text-sm">
            {off && <Badge variant="attention">Off</Badge>}
            {row.local?.stopped && (
              <StoppedNotice stem={stem} reason={row.local.stopped} />
            )}
            {sharing && <Badge variant={badge.variant}>{badge.label}</Badge>}
          </span>
        )
      }
      action={
        <>
          <Slot name="workflow.actions" props={{ workflow: stem }} />
          {row.local ? (
            <>
              <Button to={`/workflows/${encodeURIComponent(stem)}/edit`}>
                Edit
              </Button>
              <Button variant="primary" to={runOnHref(stem)}>
                Run on…
              </Button>
            </>
          ) : (
            <Button variant="primary" onClick={() => setInstalling(true)}>
              Install…
            </Button>
          )}
        </>
      }
      secondaryActions={secondary}
    >
      <TabNav
        label="Workflow"
        tabs={TABS.filter(
          (t) =>
            (!inLibrary || t.id !== 'sharing') &&
            (t.id !== 'settings' || (!!row.local && row.triggers.length > 0)),
        )}
        value={tab}
        onChange={setTab}
      />
      <TabPanel id="overview" value={tab}>
        {row.local ? (
          <div className="flex max-w-3xl flex-col gap-6">
            <WorkflowPipeline stem={stem} plugins={plugins} />
            <WorkflowHealth workflow={row.local.name} />
            <RecentRuns workflow={row.local.name} />
          </div>
        ) : (
          <LibraryOverview stem={stem} />
        )}
      </TabPanel>
      <TabPanel id="try" value={tab}>
        {row.local && detail ? (
          <div className="max-w-3xl">
            <TrialPanel
              content={detail.content}
              schema={detail.record_schema ?? ''}
              inputs={detail.inputs ?? {}}
              plugins={plugins}
            />
          </div>
        ) : row.local ? (
          <p className="text-sm text-fg-muted">Loading…</p>
        ) : (
          <p className="text-sm text-fg-muted">
            Install it first to try it on a record here.
          </p>
        )}
      </TabPanel>
      <TabPanel id="settings" value={tab}>
        {row.local && (
          <div className="max-w-xl">
            <CheckRow
              title="Starts by itself"
              description={row.triggers.join('; ')}
              checked={!off}
              disabled={setEnabled.isPending}
              onChange={toggle}
            />
          </div>
        )}
      </TabPanel>
      <TabPanel id="sharing" value={tab}>
        <WorkflowSharing row={row} sharing={sharing} />
      </TabPanel>

      {installing && (
        <LibraryInstallDialog
          kind="workflow"
          name={stem}
          onClose={() => setInstalling(false)}
        />
      )}
      {publishing && (
        <PublishDialog
          stem={stem}
          name={row.name}
          sharedVersion={row.shared?.version ?? null}
          onClose={() => setPublishing(false)}
        />
      )}
      {deleting && row.local && (
        <ConfirmDialog
          title="Delete workflow"
          body={`Delete workflow '${row.name}'? This cannot be undone. A copy in the library stays there.`}
          confirmLabel={deleteWarning ? 'Delete anyway' : 'Delete'}
          variant="danger"
          warning={deleteWarning}
          isPending={deleteWf.isPending}
          onClose={() => setDeleting(false)}
          onConfirm={async () => {
            try {
              await deleteWf.mutateAsync({
                stem,
                force: deleteWarning !== null,
              })
              navigate('/workflows', { replace: true })
            } catch (err) {
              setDeleteWarning(errorMessage(err))
            }
          }}
        />
      )}
    </Page>
  )
}

/** A workflow only in the library: what its newest version says. */
function LibraryOverview({ stem }: { stem: string }) {
  const { data, error } = useLibraryItem('workflow', stem)
  if (error) return <p className="text-danger">{errorMessage(error)}</p>
  if (!data) return <p className="text-fg-muted">Loading…</p>
  return (
    <div className="space-y-3 text-sm">
      {data.description && <p className="text-fg-muted">{data.description}</p>}
      <p>
        Not installed here. This is the newest version in the library (v
        {data.version}).
      </p>
      <pre className="max-h-[60vh] overflow-auto rounded bg-canvas-inset p-3 font-mono text-xs">
        {data.content}
      </pre>
    </div>
  )
}
