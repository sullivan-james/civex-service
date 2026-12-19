import { useEffect, useState } from 'react'
import { useParams } from 'react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  trackedDrivesApi,
  type AcceptReport,
  type CheckReport,
  type TrackedDrive,
  type TrackedFile,
  type TrackedFolder,
  type UntrackPlan,
} from '../../../api/trackedDrives'
import { useImportJob } from '../../../hooks/useFileImports'
import { errorMessage } from '../../../lib/errors'
import { formatSize } from '../../../utils/storage'
import {
  Button,
  Card,
  CheckRow,
  ConfirmDialog,
  DataTable,
  EmptyState,
  ErrorState,
  FormError,
  Page,
  Skeleton,
  Status,
  type Tone,
} from '../../ui'

const STORAGE = '/settings/storage'

const STATE: Record<TrackedDrive['state'], [string, Tone]> = {
  readonly: ['Connected', 'ok'],
  offline: ['Not connected', 'attention'],
  wrong_drive: ['Drive not found', 'danger'],
}

const LIST = 200

/** One tracked drive: files Civex uses where they are and never changes.
 * Its folders (each can stop being tracked), the files found changed or
 * missing, and, when its marker is gone, the drives to pick it from. */
export default function TrackedDrivePage() {
  const { key = '' } = useParams()
  const qc = useQueryClient()
  const drive = useQuery({
    queryKey: ['tracked-drives', key],
    queryFn: () => trackedDrivesApi.get(key),
    retry: false,
  })
  const [job, setJob] = useState<string | null>(null)
  const jobQ = useImportJob<unknown>(job)
  const running = jobQ.data?.status === 'running'
  const [error, setError] = useState<string | null>(null)
  const [stopping, setStopping] = useState<TrackedFolder | null>(null)
  const [accepting, setAccepting] = useState<string[] | null>(null)

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['tracked-drives'] })
    void qc.invalidateQueries({ queryKey: ['store'] })
  }
  const finished = jobQ.data && jobQ.data.status !== 'running'
  useEffect(() => {
    // A job ended: the drive as it is now.
    if (finished) refresh()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [finished, job])

  async function begin(start: () => Promise<{ id: string }>) {
    setError(null)
    try {
      setJob((await start()).id)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  if (drive.isLoading)
    return (
      <div className="space-y-3" aria-hidden="true">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-40 w-full" />
      </div>
    )
  if (drive.error && !drive.data)
    return (
      <Page breadcrumbs={crumbs(key)}>
        {(drive.error as { status?: number }).status === 404 ? (
          <EmptyState
            title="No such tracked drive"
            message="Its folders may have stopped being tracked."
          />
        ) : (
          <ErrorState message={errorMessage(drive.error)} />
        )}
      </Page>
    )
  const d = drive.data!
  const [word, tone] = STATE[d.state]
  const result = jobQ.data?.status === 'done' ? jobQ.data : null

  return (
    <Page
      breadcrumbs={crumbs(d.label)}
      title={
        <span className="flex flex-wrap items-center gap-3">
          {d.label}
          <span className="text-sm font-normal">
            <Status
              tone={tone}
              why={[d.reason, d.fix].filter(Boolean).join(' ')}
            >
              {word}
            </Status>
          </span>
        </span>
      }
      info="Civex reads these files where they are and never changes, moves or deletes them."
      action={
        d.state === 'readonly' ? (
          <Button
            disabled={running}
            onClick={() => void begin(() => trackedDrivesApi.check(key))}
          >
            {running && jobQ.data?.kind === 'check_drive'
              ? 'Checking…'
              : 'Check now'}
          </Button>
        ) : undefined
      }
    >
      <div className="space-y-6">
        <p className="font-mono text-sm text-fg-muted">{d.path}</p>
        {!d.marker && (
          <p className="text-sm text-fg-muted">
            Known by where it is: Civex could not mark this drive.
          </p>
        )}
        <FormError
          message={
            error ?? (jobQ.data?.status === 'failed' ? jobQ.data.error : null)
          }
        />
        {result?.kind === 'check_drive' && (
          <CheckSaid report={result.result as CheckReport} />
        )}
        {result?.kind === 'accept_changes' && (
          <AcceptSaid report={result.result as AcceptReport} />
        )}

        {d.state === 'wrong_drive' && (
          <PickDrive
            driveKey={key}
            busy={running}
            onPick={(path) =>
              void begin(() => trackedDrivesApi.pick(key, path))
            }
          />
        )}

        <Card title="Folders" flush>
          <DataTable
            layout="auto"
            rows={d.folders}
            getRowId={(f) => f.path}
            columns={[
              {
                key: 'path',
                header: 'Folder',
                render: (f) => (
                  <span className="font-mono text-sm">
                    {f.path || 'The whole drive'}
                  </span>
                ),
              },
              {
                key: 'files',
                header: 'Files',
                render: (f) =>
                  `${f.files.toLocaleString()} · ${formatSize(f.bytes)}`,
              },
              {
                key: 'flags',
                header: 'Not as fingerprinted',
                render: (f) =>
                  f.changed || f.missing
                    ? [
                        f.changed && `${f.changed.toLocaleString()} changed`,
                        f.missing && `${f.missing.toLocaleString()} missing`,
                      ]
                        .filter(Boolean)
                        .join(' · ')
                    : '—',
              },
            ]}
            actionsWidth="9rem"
            actions={(f) => (
              <Button
                size="sm"
                disabled={running}
                onClick={() => setStopping(f)}
              >
                Stop tracking…
              </Button>
            )}
          />
        </Card>

        {d.changed > 0 && (
          <FileList
            driveKey={key}
            state="changed"
            title={`Changed (${d.changed.toLocaleString()})`}
            note="These files are not as Civex fingerprinted them. Their records still point at the old content, which is not here."
            busy={running}
            onAccept={setAccepting}
          />
        )}
        {d.missing > 0 && (
          <FileList
            driveKey={key}
            state="missing"
            title={`Missing (${d.missing.toLocaleString()})`}
            note="Not on the drive when last checked. Their records stay; check again once they are back."
          />
        )}
      </div>

      {accepting && (
        <ConfirmDialog
          title={
            accepting.length === 1
              ? 'Use this file as it is now?'
              : `Use ${accepting.length.toLocaleString()} files as they are now?`
          }
          body="Civex reads each again. Records that used the old content switch to the new one, unless the old content is still kept somewhere else."
          confirmLabel="Use as they are now"
          onConfirm={() => {
            const paths = accepting
            setAccepting(null)
            void begin(() => trackedDrivesApi.accept(key, paths))
          }}
          onClose={() => setAccepting(null)}
        />
      )}
      {stopping && (
        <StopTracking
          driveKey={key}
          folder={stopping}
          onClose={() => setStopping(null)}
          onStarted={(id) => {
            setStopping(null)
            setJob(id)
          }}
        />
      )}
    </Page>
  )
}

function crumbs(name: string) {
  return [
    { label: 'Settings', to: '/settings' },
    { label: 'Storage', to: STORAGE },
    { label: name },
  ]
}

function CheckSaid({ report }: { report: CheckReport }) {
  return (
    <p className="text-sm text-fg-muted" role="status">
      {report.stopped ? 'Stopped after' : 'Checked'}{' '}
      {report.looked.toLocaleString()} files: {report.ok.toLocaleString()} as
      they were, {report.changed.toLocaleString()} changed,{' '}
      {report.missing.toLocaleString()} missing
      {report.back > 0 && ` · ${report.back.toLocaleString()} back`}
    </p>
  )
}

function AcceptSaid({ report }: { report: AcceptReport }) {
  return (
    <p className="text-sm text-fg-muted" role="status">
      {report.accepted.toLocaleString()} files used as they are now ·{' '}
      {report.records_moved.toLocaleString()} records follow them
      {report.records_kept > 0 &&
        ` · ${report.records_kept.toLocaleString()} kept the old content, which is kept elsewhere`}
    </p>
  )
}

/** The drives connected now, to say which one this is (its marker is gone). */
function PickDrive({
  driveKey,
  busy,
  onPick,
}: {
  driveKey: string
  busy: boolean
  onPick: (path: string) => void
}) {
  const q = useQuery({
    queryKey: ['tracked-drives', driveKey, 'candidates'],
    queryFn: () => trackedDrivesApi.candidates(driveKey),
  })
  return (
    <Card title="Which drive is it?" flush>
      <p className="px-4 pt-3 text-sm text-fg-muted">
        Civex can’t find this drive by its mark. Pick it from the drives
        connected now; Civex checks some of its files first.
      </p>
      {q.error ? (
        <div className="p-4">
          <ErrorState message={errorMessage(q.error)} />
        </div>
      ) : (
        <DataTable
          layout="auto"
          rows={q.data ?? []}
          getRowId={(c) => c.path}
          emptyTitle={
            q.isLoading
              ? 'Looking…'
              : 'None of the connected drives has its folders'
          }
          columns={[
            {
              key: 'label',
              header: 'Drive',
              render: (c) => (
                <>
                  <span className="font-medium">{c.label}</span>
                  <span className="block font-mono text-xs text-fg-muted">
                    {c.path}
                  </span>
                </>
              ),
            },
            {
              key: 'found',
              header: 'Its folders there',
              render: (c) => c.folders_found.toLocaleString(),
            },
          ]}
          actionsWidth="9rem"
          actions={(c) => (
            <Button size="sm" disabled={busy} onClick={() => onPick(c.path)}>
              This is the drive
            </Button>
          )}
        />
      )}
    </Card>
  )
}

/** Files of one state, the first `LIST` of them. Changed ones can be used as
 * they are now. */
function FileList({
  driveKey,
  state,
  title,
  note,
  busy = false,
  onAccept,
}: {
  driveKey: string
  state: TrackedFile['state']
  title: string
  note: string
  busy?: boolean
  onAccept?: (paths: string[]) => void
}) {
  const q = useQuery({
    queryKey: ['tracked-drives', driveKey, 'files', state],
    queryFn: () =>
      trackedDrivesApi.files(driveKey, { state: [state], limit: LIST }),
  })
  const rows = q.data ?? []
  return (
    <Card
      title={title}
      flush
      action={
        onAccept && rows.length > 0 ? (
          <Button
            size="sm"
            disabled={busy}
            onClick={() => onAccept(rows.map((r) => r.path))}
          >
            Use all as they are now
          </Button>
        ) : undefined
      }
    >
      <p className="px-4 pt-3 text-sm text-fg-muted">{note}</p>
      {q.error && <FormError message={errorMessage(q.error)} />}
      <DataTable
        layout="auto"
        rows={rows}
        getRowId={(r) => r.path}
        emptyTitle={q.isLoading ? 'Loading…' : 'None'}
        columns={[
          {
            key: 'path',
            header: 'File',
            render: (r) => <span className="font-mono text-sm">{r.path}</span>,
          },
          { key: 'size', header: 'Size', render: (r) => formatSize(r.size) },
        ]}
        {...(onAccept
          ? {
              actionsWidth: '10rem',
              actions: (r: TrackedFile) => (
                <Button
                  size="sm"
                  disabled={busy}
                  onClick={() => onAccept([r.path])}
                >
                  Use as it is now
                </Button>
              ),
            }
          : {})}
      />
      {rows.length === LIST && (
        <p className="px-4 py-2 text-xs text-fg-muted">
          The first {LIST} are shown.
        </p>
      )}
    </Card>
  )
}

/** Stop tracking a folder: Civex forgets its files; they stay on the drive. */
function StopTracking({
  driveKey,
  folder,
  onClose,
  onStarted,
}: {
  driveKey: string
  folder: TrackedFolder
  onClose: () => void
  onStarted: (job: string) => void
}) {
  const plan = useQuery({
    queryKey: ['tracked-drives', driveKey, 'untrack', folder.path],
    queryFn: () => trackedDrivesApi.untrackPreview(driveKey, folder.path),
  })
  const [remove, setRemove] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const p: UntrackPlan | undefined = plan.data

  async function go() {
    setPending(true)
    setError(null)
    try {
      onStarted(
        (await trackedDrivesApi.untrack(driveKey, folder.path, remove)).id,
      )
    } catch (e) {
      setError(errorMessage(e))
      setPending(false)
    }
  }

  return (
    <ConfirmDialog
      title={`Stop tracking ${folder.path || 'the whole drive'}?`}
      confirmLabel="Stop tracking"
      isPending={pending}
      confirmDisabled={!p}
      onConfirm={() => void go()}
      onClose={onClose}
      body={
        <div className="space-y-3">
          <p>
            Civex forgets {folder.files.toLocaleString()} files (
            {formatSize(folder.bytes)}). The files stay on the drive, untouched.
          </p>
          {p && p.records_only_here > 0 && (
            <CheckRow
              checked={remove}
              onChange={setRemove}
              title={`Also remove ${p.records_only_here.toLocaleString()} records`}
              description="Their files are only here. They go to Recently deleted."
            />
          )}
          <FormError
            message={error ?? (plan.error ? errorMessage(plan.error) : null)}
          />
        </div>
      }
    />
  )
}
