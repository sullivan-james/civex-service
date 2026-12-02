import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  Button,
  Card,
  Field,
  IconButton,
  Input,
  SortableList,
  Textarea,
} from '../../ui'
import { Plus, X } from '../../ui/icons'
import { runsApi, type StepBuilt } from '../../../api/workflows'
import type { DraftResources, DraftSetup } from '../../../utils/workflowModel'
import { DEFAULT_ENVIRONMENT } from '../../../utils/workflowEnvironments'
import { EnvironmentSelect } from '../editor/EnvironmentSelect'

const h = 'text-xs font-semibold uppercase text-fg-subtle'

/** What a host gives a step when the workflow says nothing. */
export const RESOURCE_DEFAULTS = {
  cpu: 1,
  memory: '512m',
  scratch: '2g',
  timeout: 600,
}

/** "512m" / "2g" in MB, for reading. */
export function megabytes(size: string): number {
  const m = /^(\d+)([kmg]?)$/.exec(size.trim().toLowerCase())
  if (!m) return NaN
  const n = Number(m[1])
  return m[2] === 'g'
    ? n * 1024
    : m[2] === 'k'
      ? Math.ceil(n / 1024)
      : m[2] === 'm'
        ? n
        : Math.ceil(n / 1024 / 1024)
}

/** "Up to 1 CPU core · 512 MB memory · 2,048 MB scratch · 10 min". */
export function resourcesLine(r: DraftResources): string {
  const cpu = r.cpu ?? RESOURCE_DEFAULTS.cpu
  const mem = megabytes(r.memory ?? RESOURCE_DEFAULTS.memory)
  const scratch = megabytes(r.scratch ?? RESOURCE_DEFAULTS.scratch)
  const secs = r.timeout ?? RESOURCE_DEFAULTS.timeout
  const time =
    secs % 60 === 0 ? `${secs / 60} min` : `${(secs / 60).toFixed(1)} min`
  return `Up to ${cpu} CPU core${cpu === 1 ? '' : 's'} · ${mem.toLocaleString('en')} MB memory · ${scratch.toLocaleString('en')} MB scratch · ${time}`
}

/** The setup lines a run of this workflow made: done (set up or kept). */
export function doneLines(built: StepBuilt | null | undefined): Set<string> {
  return new Set(
    (built?.setup ?? [])
      .filter((s) => s.reused || s.exit_code === 0)
      .map((s) => s.command.trim()),
  )
}

/** The last run's environment, as the host reports it. */
function useLastBuilt(stem: string | null): StepBuilt | null {
  const { data } = useQuery({
    queryKey: ['workflow-last-built', stem],
    enabled: !!stem,
    queryFn: async () => {
      const runs = await runsApi.list(stem!)
      const last = runs[0]
      if (!last) return null
      const run = await runsApi.get(last.id)
      return run.steps?.find((s) => s.built)?.built ?? null
    },
    staleTime: 30_000,
  })
  return data ?? null
}

/** Command rows: drag to reorder, remove, add; or all of it as text. Each row
 * shows ✓ when it was set up, a dot when it will be on the next run. */
function CommandRows({
  label,
  commands,
  done,
  readOnly,
  onChange,
}: {
  label: string
  commands: string[]
  /** null: nothing to say per row (computers). */
  done: Set<string> | null
  readOnly: boolean
  onChange: (commands: string[]) => void
}) {
  const [asText, setAsText] = useState(false)
  const [text, setText] = useState('')
  const rows = commands.map((c, i) => ({ c, i }))
  if (asText)
    return (
      <div className="space-y-1">
        <Textarea
          rows={Math.max(3, commands.length + 1)}
          className="font-mono text-xs"
          aria-label={label}
          value={text}
          onChange={(e) => {
            setText(e.target.value)
            onChange(
              e.target.value
                .split('\n')
                .map((l) => l.trim())
                .filter(Boolean),
            )
          }}
        />
        <Button size="sm" variant="link" onClick={() => setAsText(false)}>
          Edit as rows
        </Button>
      </div>
    )
  return (
    <div className="space-y-1">
      {commands.length > 0 && (
        <SortableList
          label={label}
          items={rows}
          getKey={(r) => String(r.i)}
          getLabel={(r) => r.c || `Command ${r.i + 1}`}
          disabled={readOnly}
          onReorder={(next) => onChange(next.map((r) => r.c))}
          renderItem={(r) => (
            <div className="flex min-w-0 flex-1 items-center gap-2">
              {done && (
                <span
                  className={`w-3 shrink-0 text-center text-xs ${done.has(r.c.trim()) ? 'text-success' : 'text-fg-subtle'}`}
                  title={
                    done.has(r.c.trim())
                      ? 'Set up'
                      : 'Will set up on the next run'
                  }
                  aria-label={
                    done.has(r.c.trim())
                      ? 'Set up'
                      : 'Will set up on the next run'
                  }
                >
                  {done.has(r.c.trim()) ? '✓' : '•'}
                </span>
              )}
              <Input
                size="sm"
                className="min-w-0 flex-1 font-mono"
                aria-label={`Command ${r.i + 1}`}
                value={r.c}
                disabled={readOnly}
                onChange={(e) =>
                  onChange(
                    commands.map((c, j) => (j === r.i ? e.target.value : c)),
                  )
                }
              />
              {!readOnly && (
                <IconButton
                  icon={X}
                  size="sm"
                  aria-label={`Remove command ${r.i + 1}`}
                  onClick={() => onChange(commands.filter((_, j) => j !== r.i))}
                />
              )}
            </div>
          )}
        />
      )}
      {!readOnly && (
        <p className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="default"
            onClick={() => onChange([...commands, ''])}
          >
            <Plus size={14} /> Add command
          </Button>
          <Button
            size="sm"
            variant="link"
            onClick={() => {
              setText(commands.join('\n'))
              setAsText(true)
            }}
          >
            Edit as text
          </Button>
        </p>
      )}
    </div>
  )
}

/** Resources, as one line; Change opens the four numbers. */
function ResourcesRow({
  resources,
  readOnly,
  onChange,
}: {
  resources: DraftResources
  readOnly: boolean
  onChange: (r: DraftResources) => void
}) {
  const [open, setOpen] = useState(false)
  const set = (patch: Partial<DraftResources>) => {
    const next = { ...resources, ...patch }
    for (const k of Object.keys(next) as (keyof DraftResources)[])
      if (next[k] === undefined || next[k] === '') delete next[k]
    onChange(next)
  }
  const num = (v: string) => (v.trim() === '' ? undefined : Number(v))
  return (
    <div className="space-y-2">
      <p className="flex flex-wrap items-center gap-x-2 text-sm">
        <span>{resourcesLine(resources)}</span>
        {!readOnly && (
          <Button size="sm" variant="link" onClick={() => setOpen((o) => !o)}>
            {open ? 'Done' : 'Change'}
          </Button>
        )}
      </p>
      {open && (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          <Field label="CPU cores">
            <Input
              size="sm"
              type="number"
              min={0.25}
              step={0.25}
              placeholder={String(RESOURCE_DEFAULTS.cpu)}
              value={resources.cpu ?? ''}
              onChange={(e) => set({ cpu: num(e.target.value) })}
            />
          </Field>
          <Field label="Memory (MB)">
            <Input
              size="sm"
              type="number"
              min={1}
              placeholder={String(megabytes(RESOURCE_DEFAULTS.memory))}
              value={resources.memory ? megabytes(resources.memory) : ''}
              onChange={(e) =>
                set({
                  memory: e.target.value ? `${e.target.value}m` : undefined,
                })
              }
            />
          </Field>
          <Field label="Scratch (MB)">
            <Input
              size="sm"
              type="number"
              min={1}
              placeholder={String(megabytes(RESOURCE_DEFAULTS.scratch))}
              value={resources.scratch ? megabytes(resources.scratch) : ''}
              onChange={(e) =>
                set({
                  scratch: e.target.value ? `${e.target.value}m` : undefined,
                })
              }
            />
          </Field>
          <Field label="Minutes">
            <Input
              size="sm"
              type="number"
              min={1}
              placeholder={String(RESOURCE_DEFAULTS.timeout / 60)}
              value={resources.timeout ? resources.timeout / 60 : ''}
              onChange={(e) => {
                const m = num(e.target.value)
                set({ timeout: m ? Math.round(m * 60) : undefined })
              }}
            />
          </Field>
        </div>
      )}
    </div>
  )
}

/** Environment: what is set up before the steps run, per place, and what
 * each step may use. */
export function EnvironmentSection({
  stem,
  setup,
  resources,
  problems = {},
  hasCommands,
  setUp,
  onSetUp,
  onChange,
  readOnly = false,
}: {
  /** The saved workflow's name, for what its last run set up. */
  stem: string | null
  setup: DraftSetup
  resources: DraftResources
  problems?: Record<string, string>
  /** Whether a step runs a command (else there is nothing to set up). */
  hasCommands: boolean
  /** What "Set up now" is doing or printed; null before it ran. */
  setUp?: { running: boolean; output: string | null; ok: boolean | null }
  onSetUp?: () => void
  onChange: (next: { setup?: DraftSetup; resources?: DraftResources }) => void
  readOnly?: boolean
}) {
  const built = useLastBuilt(stem)
  const done = doneLines(built)
  const hub = setup.hub
  return (
    <Card title="Environment">
      <div className="flex flex-col gap-4">
        <section aria-label="On the hub" className="flex flex-col gap-2">
          <h3 className={h}>On the hub</h3>
          {hub ? (
            <>
              <EnvironmentSelect
                label="Starts from"
                value={hub.image}
                none="Choose…"
                error={problems.image}
                onChange={(image) =>
                  !readOnly &&
                  onChange({ setup: { ...setup, hub: { ...hub, image } } })
                }
              />
              <CommandRows
                label="Commands on the hub"
                commands={hub.commands}
                done={done}
                readOnly={readOnly}
                onChange={(commands) =>
                  onChange({ setup: { ...setup, hub: { ...hub, commands } } })
                }
              />
              {!readOnly && onSetUp && hasCommands && (
                <div className="space-y-1">
                  <Button size="sm" disabled={setUp?.running} onClick={onSetUp}>
                    {setUp?.running ? 'Setting up…' : 'Set up now'}
                  </Button>
                  {setUp?.output && (
                    <pre
                      aria-label="Setup"
                      className={`max-h-48 overflow-auto whitespace-pre-wrap rounded border bg-canvas-subtle p-2 text-xs ${setUp.ok === false ? 'border-danger' : 'border-border'}`}
                    >
                      {setUp.output}
                    </pre>
                  )}
                </div>
              )}
              <ResourcesRow
                resources={resources}
                readOnly={readOnly}
                onChange={(r) => onChange({ resources: r })}
              />
            </>
          ) : (
            <p className="flex flex-wrap items-center gap-2 text-sm">
              <span className="text-fg-muted">
                {hasCommands ? 'Runs on computers only' : 'Nothing to set up'}
              </span>
              {!readOnly && hasCommands && (
                <Button
                  size="sm"
                  variant="default"
                  onClick={() =>
                    onChange({
                      setup: {
                        ...setup,
                        hub: { image: DEFAULT_ENVIRONMENT, commands: [] },
                      },
                    })
                  }
                >
                  Run on the hub too
                </Button>
              )}
            </p>
          )}
        </section>
        <section aria-label="On computers" className="flex flex-col gap-2">
          <h3 className={h}>On computers</h3>
          <CommandRows
            label="Commands on computers"
            commands={setup.computer.commands}
            done={null}
            readOnly={readOnly}
            onChange={(commands) =>
              onChange({ setup: { ...setup, computer: { commands } } })
            }
          />
        </section>
      </div>
    </Card>
  )
}
