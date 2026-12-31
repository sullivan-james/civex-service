import { useState } from 'react'
import { Button, TextField } from '../../ui'
import { useTestConnection } from '../../../hooks/useDb'
import type { MoveKind } from '../../../api/db'
import { errorMessage } from '../../../lib/errors'
import { destinationReady, toTarget, type Destination } from './destination'

const OPTIONS: { kind: MoveKind; title: string; blurb: string }[] = [
  {
    kind: 'docker',
    title: 'Docker PostgreSQL',
    blurb:
      'Civex starts and looks after a PostgreSQL container for this project. Best for large projects. Needs Docker.',
  },
  {
    kind: 'postgres',
    title: 'PostgreSQL server',
    blurb: 'A PostgreSQL server you already run, on this machine or elsewhere.',
  },
  {
    kind: 'sqlite',
    title: 'SQLite file',
    blurb:
      'A single file in your project folder. Simple, and fine for smaller projects.',
  },
]

export function DestinationStep({
  value,
  onChange,
}: {
  value: Destination
  onChange: (next: Destination) => void
}) {
  const check = useTestConnection()
  const [touchedPort, setTouchedPort] = useState(false)

  function set(patch: Partial<Destination>) {
    check.reset() // a result for the old details says nothing about these
    onChange({ ...value, ...patch })
  }

  return (
    <div className="space-y-4">
      <fieldset className="space-y-2">
        <legend className="text-sm font-semibold text-fg mb-2">
          Where should your data go?
        </legend>
        {OPTIONS.map((o) => (
          <label
            key={o.kind}
            className={`flex items-start gap-3 rounded-md border p-3 cursor-pointer ${
              value.kind === o.kind
                ? 'border-accent bg-accent-subtle'
                : 'border-border bg-canvas hover:bg-canvas-subtle'
            }`}
          >
            <input
              type="radio"
              name="move-destination"
              className="mt-1"
              checked={value.kind === o.kind}
              onChange={() => set({ kind: o.kind })}
            />
            <span>
              <span className="block text-sm font-medium text-fg">
                {o.title}
              </span>
              <span className="block text-xs text-fg-muted mt-0.5">
                {o.blurb}
              </span>
            </span>
          </label>
        ))}
      </fieldset>

      {value.kind === 'postgres' && (
        <div className="rounded-md border border-border bg-canvas p-3 space-y-3">
          {value.useUrl ? (
            <TextField
              label="Connection URL"
              className="w-full font-mono"
              placeholder="postgresql+psycopg2://user:password@host:5432/dbname"
              value={value.url}
              onValue={(v) => set({ url: v })}
              // It may hold a password.
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
            />
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-6 gap-3">
              <div className="sm:col-span-4">
                <TextField
                  label="Host"
                  className="w-full"
                  value={value.host}
                  autoCapitalize="none"
                  spellCheck={false}
                  onValue={(v) => set({ host: v })}
                />
              </div>
              <div className="sm:col-span-2">
                <TextField
                  label="Port"
                  className="w-full"
                  inputMode="numeric"
                  value={value.port}
                  onValue={(v) => {
                    setTouchedPort(true)
                    set({ port: v.replace(/\D/g, '') })
                  }}
                  aria-invalid={touchedPort && value.port === ''}
                />
              </div>
              <div className="sm:col-span-6">
                <TextField
                  label="Database"
                  info="It must already exist on the server, and be empty."
                  className="w-full"
                  value={value.database}
                  autoCapitalize="none"
                  spellCheck={false}
                  onValue={(v) => set({ database: v })}
                />
              </div>
              <div className="sm:col-span-3">
                <TextField
                  label="User"
                  className="w-full"
                  value={value.user}
                  autoComplete="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  onValue={(v) => set({ user: v })}
                />
              </div>
              <div className="sm:col-span-3">
                <TextField
                  label="Password"
                  className="w-full"
                  type="password"
                  value={value.password}
                  autoComplete="new-password"
                  onValue={(v) => set({ password: v })}
                />
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-3">
            <Button
              size="sm"
              disabled={!destinationReady(value) || check.isPending}
              onClick={() => check.mutate(toTarget(value))}
            >
              {check.isPending ? 'Checking…' : 'Check connection'}
            </Button>
            <Button
              size="sm"
              variant="link"
              onClick={() => set({ useUrl: !value.useUrl })}
            >
              {value.useUrl ? 'Use separate fields' : 'Paste a URL'}
            </Button>
          </div>
          {check.data && (
            <p
              role="status"
              className={`text-xs ${check.data.ok ? 'text-success' : 'text-danger'}`}
            >
              {check.data.ok ? 'Connected.' : check.data.error}
            </p>
          )}
          {check.error && (
            <p role="alert" className="text-xs text-danger">
              Couldn&rsquo;t check the connection. {errorMessage(check.error)}
            </p>
          )}
        </div>
      )}
    </div>
  )
}
