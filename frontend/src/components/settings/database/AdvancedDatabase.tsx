import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Button, ConfirmDialog, InfoTip, TextField, Problem } from '../../ui'
import {
  useDbStatus,
  useMigrateDb,
  useSetDbUrl,
  useSetupDockerDb,
  useTeardownDockerDb,
} from '../../../hooks/useDb'

/** The rarely-needed controls, kept out of the way: the raw connection, the
 * Docker container's lifecycle, and pointing at a database without moving
 * data. None of these copy anything. */
export function AdvancedDatabase() {
  const qc = useQueryClient()
  const { data: status } = useDbStatus()
  const migrate = useMigrateDb()
  const setUrl = useSetDbUrl()
  const setupDocker = useSetupDockerDb()
  const teardown = useTeardownDockerDb()
  const [urlInput, setUrlInput] = useState('')
  const [confirmTeardown, setConfirmTeardown] = useState(false)

  // What the app has cached came from the database as it was before.
  const askAgain = () => void qc.invalidateQueries()

  if (!status) return null
  const docker = status.docker
  const dockerState = docker
    ? docker.running
      ? 'running'
      : docker.exists
        ? 'stopped'
        : docker.volume_exists
          ? 'missing (its data volume is still there)'
          : 'missing (its data volume is gone)'
    : null

  return (
    <>
      <div className="space-y-5 text-sm">
        <div className="space-y-1">
          <p className="font-medium text-fg">Connection</p>
          <p className="text-xs font-mono text-fg-muted break-all">
            {status.url}
          </p>
          <div className="flex items-center gap-2 pt-1">
            <Button
              size="sm"
              onClick={() => migrate.mutate(undefined, { onSuccess: askAgain })}
              disabled={migrate.isPending || status.migration.up_to_date}
            >
              {migrate.isPending ? 'Updating…' : 'Update database structure'}
            </Button>
            <span className="text-xs text-fg-muted">
              {status.migration.up_to_date
                ? 'Already up to date.'
                : `At ${status.migration.current_revision ?? 'no revision yet'}; latest is ${status.migration.head_revision}.`}
            </span>
          </div>
          <Problem of={migrate.error} className="text-xs" />
        </div>

        {status.docker_managed && docker && (
          <div className="space-y-2">
            <p className="font-medium text-fg">Docker container</p>
            <p className="text-xs text-fg-muted">
              <span className="font-mono">{docker.name}</span> — {dockerState}
            </p>
            <div className="flex gap-2">
              <Button
                size="sm"
                onClick={() =>
                  setupDocker.mutate(undefined, { onSuccess: askAgain })
                }
                disabled={setupDocker.isPending}
              >
                {setupDocker.isPending
                  ? 'Starting…'
                  : 'Start / recreate container'}
              </Button>
              <Button
                size="sm"
                variant="danger"
                onClick={() => setConfirmTeardown(true)}
              >
                Remove container and its data…
              </Button>
            </div>
            <Problem of={setupDocker.error} className="text-xs" />
          </div>
        )}

        <div className="space-y-2">
          <p className="flex items-center gap-1 font-medium text-fg">
            Use an existing database
            <InfoTip>
              Switches to a database that already holds your data, without
              copying anything. To carry this project&rsquo;s data into a
              different database, use Move to another database instead.
            </InfoTip>
          </p>
          <TextField
            label="Connection URL"
            hideLabel
            className="w-full font-mono"
            placeholder="postgresql+psycopg2://user:password@host:5432/dbname"
            value={urlInput}
            onValue={setUrlInput}
            // It may hold a password.
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
          />
          <Problem of={setUrl.error} className="text-xs" />
          <Button
            size="sm"
            disabled={!urlInput.trim() || setUrl.isPending}
            onClick={() =>
              setUrl.mutate(urlInput.trim(), {
                onSuccess: () => setUrlInput(''),
              })
            }
          >
            {setUrl.isPending ? 'Testing…' : 'Test and switch'}
          </Button>
          {setUrl.isSuccess && !urlInput && (
            <p role="status" className="text-xs text-success">
              Switched. This project now uses the database above.
            </p>
          )}
        </div>
      </div>

      {confirmTeardown && docker && (
        <ConfirmDialog
          title="Remove the Docker container?"
          variant="danger"
          body={
            <>
              This permanently deletes the container{' '}
              <span className="font-mono">{docker.name}</span> and the data
              inside it. If it holds your only copy of the project&rsquo;s data,
              that data is gone.
            </>
          }
          typedConfirmationValue={docker.name}
          confirmLabel="Delete container and data"
          isPending={teardown.isPending}
          error={teardown.error}
          onConfirm={() =>
            teardown.mutate(undefined, {
              onSuccess: () => {
                setConfirmTeardown(false)
                askAgain()
              },
            })
          }
          onClose={() => {
            teardown.reset()
            setConfirmTeardown(false)
          }}
        />
      )}
    </>
  )
}
