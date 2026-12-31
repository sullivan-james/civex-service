import { useState } from 'react'
import type {
  LibraryMode,
  SyncDevice,
  SyncInvite,
  SyncLogin,
} from '../../api/remote'
import { useHasFeature } from '../../hooks/useFeatures'
import { useAuthority, useAuthorityActions } from '../../hooks/useRemote'
import {
  Button,
  Card,
  Checkbox,
  ConfirmDialog,
  DataTable,
  ErrorState,
  Field,
  SegmentedControl,
  Skeleton,
  type DataTableColumn,
  TextField,
  Problem,
} from '../ui'
import { errorMessage } from '../../lib/errors'
import { formatTimestamp } from '../../utils/dates'
import { FilesStored } from './FilesStored'

const LIBRARY_MODES: { value: LibraryMode; label: string }[] = [
  { value: 'off', label: 'Nothing' },
  { value: 'workflows', label: 'Workflows' },
  { value: 'all', label: 'Workflows and their files' },
]

function when(iso: string | null): string {
  return iso ? formatTimestamp(iso) : 'never'
}

const DEVICES: DataTableColumn<SyncDevice>[] = [
  { key: 'name', header: 'Device', render: (d) => d.name },
  {
    key: 'key',
    header: 'Key',
    render: (d) => <span className="font-mono">{d.fingerprint}</span>,
  },
  { key: 'seen', header: 'Last synced', render: (d) => when(d.last_seen_at) },
  {
    key: 'state',
    header: 'State',
    render: (d) => (d.revoked ? 'Revoked' : 'Active'),
  },
]

const INVITES: DataTableColumn<SyncInvite>[] = [
  { key: 'name', header: 'Invited', render: (i) => i.name },
  { key: 'until', header: 'Works until', render: (i) => when(i.expires_at) },
]

/** This project as an authority: whether other copies may follow it, the
 * devices that joined and the invites waiting. The same as `civex sync
 * authority` and `civex sync device`, through the same calls. */
export function SyncServing() {
  const { data, error } = useAuthority()
  // On a host where people approve their own devices on its sign-in page,
  // there is nothing for anyone to approve here.
  const hostedSignin = useHasFeature()('hosted_signin')
  const {
    setServing,
    invite,
    cancelInvite,
    revokeDevice,
    setLibrary,
    setStoresFiles,
    allowPublish,
    approveLogin,
    denyLogin,
  } = useAuthorityActions()
  const [name, setName] = useState('')
  // The name typed for each device asking to join, by its code.
  const [naming, setNaming] = useState<Record<string, string>>({})
  const [issued, setIssued] = useState<{ name: string; invite: string } | null>(
    null,
  )
  const [copied, setCopied] = useState<boolean | null>(null)
  const [revoking, setRevoking] = useState<string | null>(null)
  if (!data)
    return error ? (
      <ErrorState message={errorMessage(error)} />
    ) : (
      <Skeleton className="h-24 w-full" />
    )
  // How the last thing asked for went: an older failure is over.
  const failure = [
    setServing,
    invite,
    cancelInvite,
    revokeDevice,
    setLibrary,
    setStoresFiles,
    allowPublish,
    approveLogin,
    denyLogin,
  ].reduce((last, m) => (m.submittedAt > last.submittedAt ? m : last)).error

  async function copyInvite(text: string) {
    // There is no clipboard on a page not served securely, and it may refuse.
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }
  const logins = hostedSignin ? [] : (data.logins ?? [])
  const devices: DataTableColumn<SyncDevice>[] = [
    ...DEVICES,
    {
      key: 'publish',
      header: 'May publish',
      render: (d) =>
        d.revoked ? null : (
          <Checkbox
            checked={d.may_publish}
            disabled={allowPublish.isPending || data.library === 'off'}
            aria-label={`${d.name} may publish to the library`}
            onChange={(e) =>
              allowPublish.mutate({ name: d.name, allowed: e.target.checked })
            }
          />
        ),
    },
  ]

  return (
    <Card
      title="Other devices following this project"
      info={
        hostedSignin
          ? 'A device joins with an invite that works once, or by its person signing in; from then on it signs in with a key that never leaves it.'
          : 'A device joins with an invite that works once, or asks to join and shows a code for you to approve here; from then on it signs in with a key that never leaves it.'
      }
      action={
        <Button
          size="sm"
          variant={data.serving ? 'default' : 'primary'}
          disabled={setServing.isPending}
          onClick={() => setServing.mutate(!data.serving)}
        >
          {data.serving ? 'Stop accepting devices' : 'Accept devices'}
        </Button>
      }
    >
      <div className="space-y-4 text-sm">
        {!data.serving && (
          <p className="text-fg-muted">No device can follow this project.</p>
        )}
        {data.fingerprint && (
          <p className="text-fg-muted">
            This authority's key:{' '}
            <span className="font-mono text-fg">{data.fingerprint}</span>
          </p>
        )}
        {data.devices.length > 0 && (
          <DataTable
            columns={devices}
            rows={data.devices}
            getRowId={(d) => `${d.name}-${d.created_at}`}
            dense
            actions={(d) =>
              d.revoked ? null : (
                <Button
                  size="sm"
                  variant="danger"
                  onClick={() => setRevoking(d.name)}
                >
                  Revoke
                </Button>
              )
            }
          />
        )}
        {data.serving && (
          <Field
            label="Devices may share"
            info="Ticked devices may publish to the library, for others to install. A workflow's own files are code: whoever installs them runs them."
          >
            <SegmentedControl
              label="What devices may share"
              size="sm"
              options={LIBRARY_MODES}
              value={data.library}
              onChange={(mode) => setLibrary.mutate(mode)}
            />
          </Field>
        )}
        {data.serving && (
          <FilesStored
            value={data.stores_files ?? ''}
            busy={setStoresFiles.isPending}
            onChange={(accept) => setStoresFiles.mutate(accept)}
          />
        )}
        {logins.length > 0 && (
          <div className="space-y-2">
            <p className="font-medium">Asking to join</p>
            <p className="text-fg-muted">
              A device connected without an invite and shows a code. Check the
              code and key match what it shows, give it a name, and let it in.
            </p>
            <ul className="space-y-2">
              {logins.map((r: SyncLogin) => (
                <li
                  key={r.code}
                  className="flex flex-wrap items-end gap-2 rounded border border-border p-3"
                >
                  <div className="min-w-0 flex-1">
                    <span className="font-mono text-base">{r.code}</span>
                    <span className="ml-3 text-xs text-fg-muted">
                      key <span className="font-mono">{r.fingerprint}</span>,
                      asked {when(r.requested_at)}
                    </span>
                  </div>
                  <TextField
                    label="Name it"
                    value={naming[r.code] ?? ''}
                    placeholder="e.g. field laptop"
                    onValue={(v) => setNaming({ ...naming, [r.code]: v })}
                  />
                  <Button
                    size="sm"
                    variant="primary"
                    disabled={!naming[r.code]?.trim() || approveLogin.isPending}
                    onClick={() =>
                      approveLogin.mutate({
                        code: r.code,
                        name: naming[r.code].trim(),
                      })
                    }
                  >
                    Let in
                  </Button>
                  <Button
                    size="sm"
                    disabled={denyLogin.isPending}
                    onClick={() => denyLogin.mutate(r.code)}
                  >
                    Deny
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {data.invites.length > 0 && (
          <DataTable
            columns={INVITES}
            rows={data.invites}
            getRowId={(i) => i.name}
            dense
            actions={(i) => (
              <Button
                size="sm"
                disabled={cancelInvite.isPending}
                onClick={() => cancelInvite.mutate(i.name)}
              >
                Cancel
              </Button>
            )}
          />
        )}
        {data.serving && (
          <div className="flex items-end gap-2">
            <TextField
              label="New device"
              value={name}
              placeholder="e.g. field laptop"
              onValue={setName}
            />
            <Button
              size="sm"
              disabled={!name.trim() || invite.isPending}
              onClick={() =>
                invite.mutate(name.trim(), {
                  onSuccess: (r) => {
                    setIssued({ name: name.trim(), invite: r.invite })
                    setCopied(null)
                    setName('')
                  },
                })
              }
            >
              Invite
            </Button>
          </div>
        )}
        {issued && (
          <div
            role="status"
            className="space-y-1 rounded border border-border p-3"
          >
            <p>
              Invite for <strong>{issued.name}</strong>. Copy it now: it is not
              shown again, and it works once.
            </p>
            <code className="block break-all font-mono text-xs">
              {issued.invite}
            </code>
            <Button size="sm" onClick={() => void copyInvite(issued.invite)}>
              {copied ? 'Copied' : 'Copy'}
            </Button>
            {copied === false && (
              <p role="alert" className="text-danger">
                Couldn’t copy it. Select the invite above and copy it yourself.
              </p>
            )}
          </div>
        )}
        <Problem of={failure} className="text-xs" />
      </div>
      {revoking && (
        <ConfirmDialog
          title={`Revoke ${revoking}?`}
          body="It can't sync from now on. Changes it has not sent stay on that device."
          confirmLabel="Revoke"
          variant="danger"
          isPending={revokeDevice.isPending}
          onConfirm={() =>
            revokeDevice.mutate(revoking, {
              onSettled: () => setRevoking(null),
            })
          }
          onClose={() => setRevoking(null)}
        />
      )}
    </Card>
  )
}
