import { useEffect, useState } from 'react'
import { useParams } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  DUPLICATE_CASES,
  fileImportsApi,
  type DuplicateCase,
  type ImportJob,
} from '../api/fileImports'
import {
  Button,
  ConfirmDialog,
  DataTable,
  DetailSkeleton,
  ErrorState,
  FormError,
  Page,
  ProgressBar,
  Subheading,
} from '../components/ui'
import {
  useImportJob,
  useImportRun,
  useRunningImports,
} from '../hooks/useFileImports'
import { errorMessage } from '../lib/errors'
import { formatSize } from '../utils/storage'

const STATES: [string, string][] = [
  ['added', 'added'],
  ['filled', 'put in a record already there'],
  ['replaced', 'replaced'],
  ['skipped', 'already in'],
  ['left', 'left for you'],
  ['unfit', "didn't fit"],
  ['failed', 'could not be read or saved'],
]

/** One run of a folder import: how far it got, Stop and Carry on, and the
 * files it left for the person to decide, a case at a time. */
export default function FileImportRunPage() {
  const { id = '' } = useParams<{ id: string }>()
  const queryClient = useQueryClient()
  const run = useImportRun(id)
  const { data: jobs = [] } = useRunningImports()
  const job = jobs.find((j) => j.run_id === id)
  const [confirm, setConfirm] = useState<number | null>(null)
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: ['file-imports'] })
  // A decision is made in the background: followed here, so that one that
  // fails says why, and the counts and lists are asked again when it ends.
  const [deciding, setDeciding] = useState<string | null>(null)
  const decided = useImportJob(deciding).data
  const decidedStatus = decided?.status
  useEffect(() => {
    if (decidedStatus && decidedStatus !== 'running')
      void queryClient.invalidateQueries({ queryKey: ['file-imports'] })
  }, [decidedStatus, queryClient])
  const stop = useMutation({
    mutationFn: () => fileImportsApi.stop(job!.id),
    onSettled: refresh,
  })
  const resume = useMutation({
    mutationFn: (bytes: number | null) => fileImportsApi.resume(id, bytes),
    // What a decision before it failed with is no longer about this.
    onMutate: () => setDeciding(null),
    // Pending until the run is asked again, so it can't be carried on twice.
    onSettled: () => {
      setConfirm(null)
      return refresh()
    },
  })
  const info = run.data
  const busy =
    !!job || info?.status === 'running' || decidedStatus === 'running'

  return (
    <Page
      breadcrumbs={[
        { label: 'Import files', to: '/import-files' },
        { label: info?.spec.name ?? 'Run' },
      ]}
      loading={run.isLoading ? <DetailSkeleton /> : undefined}
      error={
        run.error ? <ErrorState message={errorMessage(run.error)} /> : undefined
      }
    >
      {info && (
        <div className="max-w-5xl space-y-6">
          <section className="space-y-2">
            <p className="text-sm text-fg-muted">
              <span className="font-mono break-all">{info.folder}</span> into{' '}
              {info.spec.collection}
            </p>
            {info.counted ? (
              <>
                <ProgressBar
                  label="Copied"
                  className="w-full max-w-xl"
                  fraction={
                    info.total_bytes ? info.done_bytes / info.total_bytes : 0
                  }
                />
                <p className="text-sm text-fg">
                  {formatSize(info.done_bytes)} of{' '}
                  {formatSize(info.total_bytes)} ·{' '}
                  {info.done_files.toLocaleString()} of{' '}
                  {info.total_files.toLocaleString()} files ·{' '}
                  {/* Said aloud when it changes, not on every count. */}
                  <span role="status">{busy ? 'running' : info.status}</span>
                </p>
              </>
            ) : (
              <p className="text-sm text-fg">
                {busy ? 'Counting' : 'Counted'}:{' '}
                {info.total_files.toLocaleString()} files,{' '}
                {formatSize(info.total_bytes)} so far
              </p>
            )}
            <p className="text-sm text-fg-muted">
              {STATES.filter(([s]) => info.counts[s])
                .map(
                  ([s, label]) => `${info.counts[s].toLocaleString()} ${label}`,
                )
                .join(' · ')}
            </p>
            <FormError
              message={
                info.error ??
                (stop.error ? errorMessage(stop.error) : null) ??
                (resume.error ? errorMessage(resume.error) : null) ??
                (decidedStatus === 'failed' ? (decided?.error ?? null) : null)
              }
            />
            {!!info.not_set?.length && (
              <div className="text-sm text-attention">
                Changes from the preview that could not be made:
                <ul className="list-disc pl-5">
                  {info.not_set.map((why, i) => (
                    <li key={i}>{why}</li>
                  ))}
                </ul>
              </div>
            )}
            <div className="flex gap-2">
              {busy && job && (
                <Button onClick={() => stop.mutate()} disabled={stop.isPending}>
                  Stop
                </Button>
              )}
              {!busy &&
                (info.status === 'stopped' || info.status === 'failed') && (
                  <Button
                    variant="primary"
                    disabled={resume.isPending}
                    onClick={() =>
                      info.needs_confirm
                        ? setConfirm(info.needs_confirm)
                        : resume.mutate(null)
                    }
                  >
                    {info.needs_confirm ? 'Copy' : 'Carry on'}
                  </Button>
                )}
              {info.saved && (
                <Button
                  to={`/import-files?saved=${encodeURIComponent(info.saved)}`}
                >
                  Run on another folder
                </Button>
              )}
            </div>
          </section>

          {!busy &&
            DUPLICATE_CASES.filter((c) => c.id !== 'same_file_same_values').map(
              (c) => (
                <LeftOut
                  key={c.id}
                  runId={id}
                  kase={c.id}
                  onDone={refresh}
                  onDecided={(j) => setDeciding(j.id)}
                />
              ),
            )}
          {!busy && <NotBrought runId={id} />}
        </div>
      )}
      {confirm !== null && (
        <ConfirmDialog
          title={`Copy up to ${formatSize(confirm)}?`}
          body="It carries on where it stopped."
          confirmLabel="Carry on"
          isPending={resume.isPending}
          onConfirm={() => resume.mutate(confirm)}
          onClose={() => setConfirm(null)}
        />
      )}
    </Page>
  )
}

/** The files that didn't come in: their paths didn't fit, or they (or a
 * whole folder) couldn't be read, each with why. */
function NotBrought({ runId }: { runId: string }) {
  const files = useQuery({
    queryKey: ['file-imports', 'run-files', runId, 'not-brought'],
    queryFn: () => fileImportsApi.files(runId),
  })
  const rows = (files.data ?? []).filter((r) => r.state !== 'left')
  // Not "nothing was left out" when the list could not be asked for.
  if (files.error)
    return (
      <section className="space-y-2">
        <Subheading>Not brought in</Subheading>
        <FormError message={errorMessage(files.error)} />
      </section>
    )
  if (!rows.length) return null
  return (
    <section className="space-y-2">
      <Subheading>Not brought in</Subheading>
      <DataTable
        layout="auto"
        rows={rows}
        getRowId={(r) => r.path}
        columns={[
          {
            key: 'path',
            header: 'File or folder',
            render: (r) => <span className="font-mono text-xs">{r.path}</span>,
          },
          { key: 'reason', header: 'Why', render: (r) => r.reason ?? '' },
        ]}
      />
    </section>
  )
}

/** The files of one case the run left for the person, with what can be done
 * with all of them. */
function LeftOut({
  runId,
  kase,
  onDone,
  onDecided,
}: {
  runId: string
  kase: DuplicateCase
  onDone: () => void
  /** The job that does what was chosen has started. */
  onDecided: (job: ImportJob) => void
}) {
  const meta = DUPLICATE_CASES.find((c) => c.id === kase)!
  const files = useQuery({
    queryKey: ['file-imports', 'run-files', runId, kase],
    queryFn: () => fileImportsApi.files(runId, kase),
  })
  const decide = useMutation({
    mutationFn: (choice: string) => fileImportsApi.decide(runId, kase, choice),
    onSuccess: onDecided,
    onSettled: onDone,
  })
  const rows = files.data ?? []
  if (files.error)
    return (
      <section className="space-y-2">
        <Subheading>{meta.label}</Subheading>
        <FormError message={errorMessage(files.error)} />
      </section>
    )
  if (!rows.length) return null
  return (
    <section className="space-y-2">
      <Subheading>
        {meta.label}: {rows.length >= 100 ? '100+' : rows.length} files
      </Subheading>
      <DataTable
        layout="auto"
        rows={rows}
        getRowId={(r) => r.path}
        columns={[
          {
            key: 'path',
            header: 'File',
            render: (r) => <span className="font-mono text-xs">{r.path}</span>,
          },
          { key: 'size', header: 'Size', render: (r) => formatSize(r.size) },
          { key: 'reason', header: '', render: (r) => r.reason ?? '' },
        ]}
      />
      <FormError message={decide.error ? errorMessage(decide.error) : null} />
      <div className="flex flex-wrap gap-2">
        {meta.choices.map((o) => (
          <Button
            key={o.value}
            disabled={decide.isPending}
            onClick={() => decide.mutate(o.value)}
          >
            {o.value === 'leave' ? 'Leave them out' : o.label}
          </Button>
        ))}
      </div>
    </section>
  )
}
