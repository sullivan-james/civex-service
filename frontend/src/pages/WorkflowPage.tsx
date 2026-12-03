import { useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { useLibrary, useLibraryItem, useRemoteStatus } from '../hooks/useRemote'
import {
  useDeleteWorkflow,
  useSetWorkflowEnabled,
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
  ConfirmDialog,
  ErrorState,
  Page,
  type PageMenuAction,
} from '../components/ui'
import { LibraryInstallDialog } from '../components/workflows/LibraryInstallDialog'
import { PublishDialog } from '../components/workflows/PublishDialog'
import { RecentRuns } from '../components/workflows/RecentRuns'
import { WorkflowHealth } from '../components/workflows/WorkflowHealth'
import { WorkflowSharing } from '../components/workflows/WorkflowSharing'
import WorkflowEditorPage from './WorkflowEditorPage'
import { startsText } from '../utils/startsText'
import { useSchemas } from '../hooks/useSchemas'
import { StoppedNotice } from '../components/workflows/StoppedNotice'
import { Slot } from '../components/host/Slot'
import { useFeatures } from '../hooks/useFeatures'
import { workflowsInLibrary } from '../utils/features'
import { WorkflowHistory } from '../components/workflows/WorkflowHistory'
import {
  useWorkflowRules,
  WorkflowRules,
} from '../components/workflows/WorkflowRules'

/** One workflow: what it does, and how it stands with the library (its
 * versions, publishing, installing). A workflow only in the library has a page
 * too, from which it is installed. */
export default function WorkflowPage() {
  const { stem = '' } = useParams()
  const navigate = useNavigate()
  const { data: local, isLoading, error } = useWorkflows()
  const { data: status } = useRemoteStatus()
  const inLibrary = workflowsInLibrary(useFeatures())
  const sharing = !inLibrary && !!status && (status.serving || !!status.remote)
  const { data: library = [] } = useLibrary()
  const { data: schemas = [] } = useSchemas()
  const deleteWf = useDeleteWorkflow()
  const setEnabled = useSetWorkflowEnabled()
  const rules = useWorkflowRules(stem)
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

  const dialogs = (
    <>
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
    </>
  )
  if (!row.local) {
    return (
      <Page
        breadcrumbs={[...breadcrumbs, { label: row.name }]}
        title={row.name}
        meta={sharing && <Badge variant={badge.variant}>{badge.label}</Badge>}
        action={
          <Button variant="primary" onClick={() => setInstalling(true)}>
            Install…
          </Button>
        }
      >
        <LibraryOverview stem={stem} />
        {dialogs}
      </Page>
    )
  }
  const starts = row.triggers.length > 0
  return (
    <>
      <WorkflowEditorPage
        shell={{
          meta: (sharing || row.local.stopped || row.local.cant_read) && (
            <span className="flex flex-wrap items-center gap-2 text-sm">
              {row.local.cant_read && (
                <Badge variant="danger">Can't be read</Badge>
              )}
              {row.local.stopped && (
                <StoppedNotice stem={stem} reason={row.local.stopped} />
              )}
              {sharing && <Badge variant={badge.variant}>{badge.label}</Badge>}
            </span>
          ),
          toggle: (
            <>
              <Slot name="workflow.actions" props={{ workflow: stem }} />
              {starts && (
                <Button
                  aria-pressed={!off}
                  title={startsText(row.triggers, schemas).join(' · ')}
                  disabled={setEnabled.isPending}
                  onClick={() => toggle(off)}
                >
                  {off ? 'Off · Turn on' : 'On · Turn off'}
                </Button>
              )}
            </>
          ),
          secondary,
          runs: (
            <div className="flex max-w-3xl flex-col gap-6">
              <WorkflowHealth workflow={row.local.name} />
              <RecentRuns workflow={row.local.name} />
            </div>
          ),
          history: inLibrary && <WorkflowHistory stem={stem} />,
          settings: (!starts || !inLibrary || rules) && (
            <div className="flex max-w-xl flex-col gap-6">
              {rules && <WorkflowRules stem={stem} rules={rules} />}
              {!starts && (
                <p className="text-sm text-fg-muted">
                  It starts only when you start it. Choose what else starts it
                  under Steps.
                </p>
              )}
              {!inLibrary && <WorkflowSharing row={row} sharing={sharing} />}
            </div>
          ),
        }}
      />
      {dialogs}
    </>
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
