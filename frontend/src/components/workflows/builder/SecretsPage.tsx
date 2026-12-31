import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError } from '../../../api/client'
import { workflowsApi, type WorkflowSecret } from '../../../api/workflows'
import { ago } from '../../../utils/syncState'
import { stepName } from '../../../utils/workflowFlow'
import type { DraftStep } from '../../../utils/workflowModel'
import { Badge, Button, IconButton, Input, Problem } from '../../ui'
import { X } from '../../ui/icons'

const NAME = /^[A-Z][A-Z0-9_]{0,63}$/
/** Variables a command may name that are not secrets. */
const NOT_SECRETS = new Set([
  'HOME',
  'PATH',
  'PWD',
  'USER',
  'SHELL',
  'TMPDIR',
  'LANG',
  'IFS',
  'RANDOM',
])

/** The `$NAME`s a step's command line uses. */
function namesIn(command: string): string[] {
  const found = command.matchAll(/\$\{?([A-Z][A-Z0-9_]*)\}?/g)
  return [...found]
    .map((m) => m[1])
    .filter((n) => !NOT_SECRETS.has(n) && !n.startsWith('CIVEX_'))
}

/** Which steps name each secret on their command line. */
function usedBy(steps: DraftStep[]): Map<string, string[]> {
  const out = new Map<string, string[]>()
  for (const s of steps) {
    const title = s.name?.trim() || stepName(s.id)
    for (const n of new Set(namesIn(s.run ?? ''))) {
      out.set(n, [...(out.get(n) ?? []), title])
    }
  }
  return out
}

const KEY = ['workflows', 'secrets']

/** A workflow's secrets: each with its value, set where it is declared. The
 * names go into the workflow (saved with it); a value goes to the host at
 * once and is never shown again. Where no host keeps values, only names. */
export function SecretsPage({
  names,
  steps,
  onChange,
}: {
  names: string[]
  steps: DraftStep[]
  onChange: (names: string[]) => void
}) {
  const qc = useQueryClient()
  const kept = useQuery({
    queryKey: KEY,
    queryFn: workflowsApi.secrets,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 2,
  })
  const hosted = !(kept.error instanceof ApiError && kept.error.status === 501)
  const values = new Map<string, WorkflowSecret>(
    (kept.data ?? []).map((s) => [s.name, s]),
  )
  const setValue = useMutation({
    mutationFn: ({ name, value }: { name: string; value: string }) =>
      workflowsApi.setSecret(name, value),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  })
  const uses = usedBy(steps)
  const undeclared = [...uses.keys()].filter((n) => !names.includes(n))
  const declare = (name: string) =>
    !names.includes(name) && onChange([...names, name])

  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-fg-muted">
        A step reads each one as an environment variable. Secrets are never
        given on a computer.
      </p>
      {undeclared.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded border border-attention/40 bg-attention/10 px-3 py-2 text-sm">
          {undeclared.map((n) => (
            <span key={n} className="flex items-center gap-2">
              <span>
                A step uses <code className="font-mono">${n}</code>, which isn't
                a secret.
              </span>
              <Button size="sm" onClick={() => declare(n)}>
                Add it
              </Button>
            </span>
          ))}
        </div>
      )}
      {names.length === 0 && (
        <p className="text-sm text-fg-muted">No secrets.</p>
      )}
      {/* Which have a value isn't known then, so no row says "Not set". */}
      <Problem of={hosted && kept.error} />
      {names.length > 0 && (
        <ul className="flex flex-col divide-y divide-border rounded border border-border">
          {names.map((n) => (
            <SecretRow
              key={n}
              name={n}
              kept={values.get(n)}
              hosted={hosted && !kept.isLoading}
              known={!!kept.data}
              usedBy={uses.get(n) ?? []}
              busy={setValue.isPending && setValue.variables?.name === n}
              onSet={(value) => setValue.mutateAsync({ name: n, value })}
              onRemove={() => onChange(names.filter((x) => x !== n))}
            />
          ))}
        </ul>
      )}
      <Problem of={setValue.error} />
      <AddSecret
        names={names}
        hosted={hosted}
        onAdd={async (name, value) => {
          if (value && hosted) await setValue.mutateAsync({ name, value })
          declare(name)
        }}
      />
    </div>
  )
}

function SecretRow({
  name,
  kept,
  hosted,
  known,
  usedBy,
  busy,
  onSet,
  onRemove,
}: {
  name: string
  kept: WorkflowSecret | undefined
  hosted: boolean
  /** Whether the host has said which secrets have a value. */
  known: boolean
  usedBy: string[]
  busy: boolean
  onSet: (value: string) => Promise<unknown>
  onRemove: () => void
}) {
  const [value, setValue] = useState('')
  return (
    <li
      className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2"
      aria-label={name}
    >
      <code className="min-w-0 font-mono text-sm [overflow-wrap:anywhere]">
        {name}
      </code>
      {hosted &&
        known &&
        (kept ? (
          <Badge variant="success">Set {ago(kept.updated_at)}</Badge>
        ) : (
          <Badge variant="attention">Not set</Badge>
        ))}
      {usedBy.length > 0 && (
        <span className="text-sm text-fg-muted">
          Used by {usedBy.join(', ')}
        </span>
      )}
      <span className="ml-auto flex min-w-0 items-center gap-2">
        {hosted && (
          <form
            className="flex min-w-0 flex-wrap items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              // a failure is said above the form; what was typed stays
              if (value)
                void onSet(value).then(
                  () => setValue(''),
                  () => undefined,
                )
            }}
          >
            <Input
              size="sm"
              type="password"
              autoComplete="off"
              aria-label={`Value of ${name}`}
              placeholder={kept ? 'New value' : 'Value'}
              className="w-48"
              value={value}
              onValue={setValue}
            />
            <Button size="sm" type="submit" disabled={!value || busy}>
              {kept ? 'Replace' : 'Set'}
            </Button>
          </form>
        )}
        <IconButton
          icon={X}
          size="sm"
          aria-label={`Remove ${name}`}
          onClick={onRemove}
        />
      </span>
    </li>
  )
}

function AddSecret({
  names,
  hosted,
  onAdd,
}: {
  names: string[]
  hosted: boolean
  onAdd: (name: string, value: string) => Promise<void>
}) {
  const [typed, setTyped] = useState('')
  const [value, setValue] = useState('')
  const name = typed.trim().toUpperCase()
  const bad = name !== '' && !NAME.test(name)
  const ok = name !== '' && !bad && !names.includes(name)
  return (
    <form
      className="flex flex-wrap items-center gap-2"
      onSubmit={(e) => {
        e.preventDefault()
        if (!ok) return
        void onAdd(name, value).then(
          () => {
            setTyped('')
            setValue('')
          },
          () => undefined, // said above the form; what was typed stays
        )
      }}
    >
      <Input
        size="sm"
        aria-label="Secret name"
        className="w-48 font-mono"
        placeholder="API_KEY"
        value={typed}
        onValue={setTyped}
      />
      {hosted && (
        <Input
          size="sm"
          type="password"
          autoComplete="off"
          aria-label="Secret value"
          placeholder="Value"
          className="w-48"
          value={value}
          onValue={setValue}
        />
      )}
      <Button size="sm" type="submit" disabled={!ok}>
        Add
      </Button>
      {bad && (
        <span className="text-sm text-danger">
          Capital letters, digits and _, starting with a letter
        </span>
      )}
    </form>
  )
}
