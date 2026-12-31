import { SyncProgressCard } from '../sync/SyncProgressCard'
import { pluralise } from '../../lib/utils'
import { NotAvailable } from '../FeatureGate'
import { useState } from 'react'
import { Link } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { settingsApi } from '../../api/settings'
import type { RemoteStatus } from '../../api/remote'
import {
  useConnectRemote,
  useDisconnectRemote,
  useRemoteStatus,
  useSyncNow,
  useUpdateRemote,
} from '../../hooks/useRemote'
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  Disclosure,
  ErrorState,
  Select,
  Skeleton,
  Spinner,
  Options,
  TextField,
  Problem,
} from '../ui'
import { SyncServing } from './SyncServing'
import { AwaitingApproval, CancelConnect } from '../sync/AwaitingApproval'
import { useHasFeature } from '../../hooks/useFeatures'
import { errorMessage } from '../../lib/errors'
import { formatTimestamp } from '../../utils/dates'

const INTERVALS = [
  { seconds: 0, label: 'Never' },
  { seconds: 15, label: 'Every 15 seconds' },
  { seconds: 60, label: 'Every minute' },
  { seconds: 300, label: 'Every 5 minutes' },
  { seconds: 900, label: 'Every 15 minutes' },
]

const UPLOAD_LIMITS = [
  { value: 'auto', label: 'Automatic' },
  { value: 'off', label: 'No limit' },
  { value: '0.5', label: '0.5 MB/s' },
  { value: '1', label: '1 MB/s' },
  { value: '2', label: '2 MB/s' },
  { value: '5', label: '5 MB/s' },
  { value: '10', label: '10 MB/s' },
]

function when(iso: string | null): string {
  return iso ? formatTimestamp(iso) : 'never'
}

function ConnectForm() {
  const connect = useConnectRemote()
  const [url, setUrl] = useState('')
  const [invite, setInvite] = useState('')
  return (
    <div className="max-w-xl space-y-3">
      <TextField
        label="Authority address"
        info="https://… for a server, or ssh://you@host/~/path/to/project for a project on a machine you can SSH into. An empty project becomes a copy of the authority; a project with data fills an empty authority."
        value={url}
        onValue={setUrl}
        placeholder="https://civex.example.com"
        autoCapitalize="none"
        spellCheck={false}
        className="font-mono"
      />
      <TextField
        label="Invite"
        info="From the authority's admin. It works once. Leave it empty if this computer has joined that address before."
        type="password"
        value={invite}
        onValue={setInvite}
        autoComplete="off"
      />
      <p className="text-xs text-fg-muted">
        Connecting to a project on a server?{' '}
        <Link to="/connect" className="text-accent hover:underline">
          Use the guided page
        </Link>
        .
      </p>
      <Problem of={connect.error} className="text-xs" />
      <Button
        disabled={!url.trim() || connect.isPending}
        onClick={() =>
          connect.mutate({
            url: url.trim(),
            invite: invite.trim() || undefined,
          })
        }
      >
        {connect.isPending ? 'Connecting…' : 'Connect'}
      </Button>
    </div>
  )
}

function Conflicts({ count }: { count: number }) {
  if (count === 0) return null
  return (
    <Card
      title="Needs a look"
      info="Values that didn't go in as you made them. The authority's value was kept; yours is saved until you choose."
      count={count}
      action={
        <Button size="sm" variant="primary" to="/sync/review">
          Review
        </Button>
      }
    />
  )
}

/** A copy going on (or one that stopped), above everything else: until it is
 * done the rest of the page describes a project that isn't whole yet. */
function Copying({ s }: { s: RemoteStatus }) {
  const again = useConnectRemote()
  if (s.progress) {
    return (
      <SyncProgressCard progress={s.progress}>
        {s.progress.phase === 'files' && (
          <p className="mt-2 text-xs text-fg-muted">
            Everything else works meanwhile; a file opened now is downloaded
            first.
          </p>
        )}
      </SyncProgressCard>
    )
  }
  if (s.connecting && s.awaiting_approval)
    return (
      <AwaitingApproval
        title="Waiting to be let in"
        waiting={s.awaiting_approval}
      >
        <p className="text-sm">
          This computer has asked to join. On the server, approve the code{' '}
          <span className="font-mono text-base">
            {s.awaiting_approval.code}
          </span>{' '}
          (Settings → Sync, or <code>civex sync device approve</code>).
        </p>
      </AwaitingApproval>
    )
  if (s.connecting)
    return (
      <Card title="Connecting to the server">
        <div className="flex items-center gap-3">
          <Spinner />
          <CancelConnect />
        </div>
      </Card>
    )
  if (!s.connect_error) return null
  return (
    <Card title="Connecting did not finish">
      <p role="alert" className="text-sm text-attention">
        {s.connect_error}
      </p>
      {s.connect_error_detail && (
        <Disclosure summary="Technical details" className="mt-2 text-xs">
          <pre className="whitespace-pre-wrap break-all text-fg-muted">
            {s.connect_error_detail}
          </pre>
        </Disclosure>
      )}
      <Problem of={again.error} className="mt-1 text-xs" />
      <Button
        size="sm"
        className="mt-3"
        disabled={again.isPending || !s.remote}
        onClick={() => s.remote && again.mutate({ url: s.remote })}
      >
        Try again
      </Button>
    </Card>
  )
}

function Following({ s }: { s: RemoteStatus }) {
  const syncNow = useSyncNow()
  const update = useUpdateRemote()
  const disconnect = useDisconnectRemote()
  const [confirm, setConfirm] = useState(false)
  const limit = s.upload_limit ?? 'auto'
  const limits = UPLOAD_LIMITS.some((l) => l.value === limit)
    ? UPLOAD_LIMITS
    : [...UPLOAD_LIMITS, { value: limit, label: `${limit} MB/s` }]
  const intervals = INTERVALS.some((i) => i.seconds === s.interval_seconds)
    ? INTERVALS
    : [
        ...INTERVALS,
        {
          seconds: s.interval_seconds,
          label: `Every ${s.interval_seconds} seconds`,
        },
      ]
  return (
    <div className="max-w-2xl space-y-5">
      <Copying s={s} />
      <Card title="Authority">
        <dl className="grid grid-cols-[8rem_1fr] gap-y-1 text-sm">
          <dt className="text-fg-muted">Address</dt>
          <dd className="font-mono break-all">{s.remote}</dd>
          <dt className="text-fg-muted">Last synced</dt>
          <dd>{when(s.last_synced_at)}</dd>
          <dt className="text-fg-muted">civex</dt>
          <dd>
            {s.version ?? '?'} here
            {s.last_result?.server_version
              ? `, ${s.last_result.server_version} on the server`
              : ''}
          </dd>
          <dt className="text-fg-muted">Not yet sent</dt>
          <dd>{s.pending}</dd>
          <dt className="text-fg-muted">State</dt>
          <dd>
            {s.running ? (
              <Badge variant="accent">Syncing</Badge>
            ) : s.paused ? (
              <Badge>Paused</Badge>
            ) : s.last_error ? (
              <Badge variant="attention">Could not sync</Badge>
            ) : s.pending > 0 ? (
              <Badge variant="attention">
                {pluralise(s.pending, 'change')} waiting to send
              </Badge>
            ) : (
              <Badge variant="success">Up to date</Badge>
            )}
          </dd>
        </dl>
        {s.last_error && (
          <p role="alert" className="mt-2 text-xs text-attention">
            {s.last_error} ({when(s.last_error_at)}). It tries again by itself.
          </p>
        )}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="primary"
            disabled={syncNow.isPending || s.running}
            onClick={() => syncNow.mutate()}
          >
            Sync now
          </Button>
          <Button
            size="sm"
            disabled={update.isPending}
            onClick={() => update.mutate({ paused: !s.paused })}
          >
            {s.paused ? 'Resume' : 'Pause'}
          </Button>
          <Select
            size="sm"
            aria-label="How often to look for changes"
            value={s.interval_seconds}
            onValue={(v) => update.mutate({ interval_seconds: Number(v) })}
          >
            <Options of={intervals} by={(i) => [i.seconds, i.label]} />
          </Select>
          <Button size="sm" variant="danger" onClick={() => setConfirm(true)}>
            Disconnect
          </Button>
        </div>
        <Problem of={syncNow.error ?? update.error} className="mt-2 text-xs" />
      </Card>
      <Card title="Files">
        <Button size="sm" to="/settings/storage?tab=collections">
          Files on this computer
        </Button>
        <label className="mt-3 flex items-center gap-3 text-sm">
          <span className="text-fg-muted">Limit upload speed</span>
          <Select
            size="sm"
            aria-label="Limit upload speed"
            value={limit}
            onValue={(v) => update.mutate({ upload_limit: v })}
          >
            <Options of={limits} />
          </Select>
        </label>
        <p className="mt-1 text-xs text-fg-muted">
          Automatic leaves room for pages and changes while files go up.
        </p>
      </Card>
      <Conflicts count={s.open_conflicts} />
      {confirm && (
        <ConfirmDialog
          title="Stop following this authority?"
          body="The data stays here as it is. Changes made from now on are no longer sent anywhere."
          confirmLabel="Disconnect"
          variant="danger"
          isPending={disconnect.isPending}
          error={disconnect.error}
          onConfirm={() =>
            disconnect.mutate(undefined, { onSuccess: () => setConfirm(false) })
          }
          onClose={() => {
            disconnect.reset()
            setConfirm(false)
          }}
        />
      )}
    </div>
  )
}

function NameCard() {
  const qc = useQueryClient()
  const { data, error } = useQuery({
    queryKey: ['settings', 'identity'],
    queryFn: settingsApi.getIdentity,
  })
  const save = useMutation({
    mutationFn: (name: string | null) => settingsApi.updateIdentity(name),
    onSuccess: (saved) => qc.setQueryData(['settings', 'identity'], saved),
  })
  const [draft, setDraft] = useState<string | null>(null)
  if (!data)
    return error ? (
      <Card title="Author">
        <Problem of={error} />
      </Card>
    ) : null
  const value = draft ?? data.chosen ?? ''
  return (
    <Card title="Author">
      <div className="flex items-end gap-2">
        <TextField
          label="Author name"
          info={`Recorded with each change you make in this project. Left empty, it is your computer's user name (${data.default ?? 'unknown'}).`}
          value={value}
          placeholder={data.default ?? ''}
          onValue={setDraft}
          className="max-w-xs"
        />
        <Button
          size="sm"
          disabled={save.isPending || value === (data.chosen ?? '')}
          onClick={() =>
            save.mutate(value.trim() || null, {
              onSuccess: () => setDraft(null),
            })
          }
        >
          Save
        </Button>
      </div>
      <Problem of={save.error} className="mt-2 text-xs" />
    </Card>
  )
}

export default function SyncSection() {
  const { data, error } = useRemoteStatus()
  const has = useHasFeature()
  // A hosted project is the authority its devices follow, and people sign in
  // by name: only the devices are left to manage here.
  if (has('accounts')) {
    if (!has('settings_devices')) return <NotAvailable />
    return (
      <div className="max-w-2xl">
        <SyncServing />
      </div>
    )
  }
  if (!data && error) return <ErrorState message={errorMessage(error)} />
  if (!data) return <Skeleton className="h-9 w-80" />
  return (
    <div className="space-y-5">
      {data.configured || data.connecting ? (
        <Following s={data} />
      ) : (
        <ConnectForm />
      )}
      <div className="max-w-2xl space-y-5">
        <SyncServing />
        <NameCard />
      </div>
    </div>
  )
}
