import { useState } from 'react'
import { Button, Card, Field, Input } from '../../ui'
import type { DraftResources, DraftSetup } from '../../../utils/workflowModel'
import { DEFAULT_ENVIRONMENT } from '../../../utils/workflowEnvironments'
import { CommandEditor } from '../editor/CommandEditor'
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

/** The setup commands in a code window, one per line (blank lines and
 * unchanged text are kept as typed; the saved list drops blank lines). */
function CommandRows({
  label,
  commands,
  readOnly,
  onChange,
}: {
  label: string
  commands: string[]
  readOnly: boolean
  onChange: (commands: string[]) => void
}) {
  const key = commands.join('\n')
  const [typed, setTyped] = useState({ text: key, key })
  // A change from outside (another version, a reset) replaces what was typed;
  // our own typing keeps its blank lines.
  if (typed.key !== key) setTyped({ text: key, key })
  return (
    <CommandEditor
      label={label}
      value={typed.text}
      placeholder="pip install pandas"
      onChange={(v) => {
        if (readOnly) return
        const list = v
          .split('\n')
          .map((l) => l.trim())
          .filter(Boolean)
        setTyped({ text: v, key: list.join('\n') })
        onChange(list)
      }}
    />
  )
}

/** Resources, as one line; Change opens the four numbers. */
/** What each step may use on the hub: CPU, memory, scratch space, time.
 * Empty is the default, shown greyed. */
export function ResourcesFields({
  resources,
  readOnly = false,
  onChange,
}: {
  resources: DraftResources
  readOnly?: boolean
  onChange: (r: DraftResources) => void
}) {
  const set = (patch: Partial<DraftResources>) => {
    const next = { ...resources, ...patch }
    for (const k of Object.keys(next) as (keyof DraftResources)[])
      if (next[k] === undefined || next[k] === '') delete next[k]
    onChange(next)
  }
  const num = (v: string) => (v.trim() === '' ? undefined : Number(v))
  return (
    <fieldset
      disabled={readOnly}
      className="grid grid-cols-2 gap-2 sm:grid-cols-4"
    >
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
    </fieldset>
  )
}

/** Environment: what is set up before the steps run, per place. */
export function EnvironmentSection({
  setup,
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
  problems?: Record<string, string>
  /** Whether a step runs a command (else there is nothing to set up). */
  hasCommands: boolean
  /** What "Set up now" is doing or printed; null before it ran. */
  setUp?: { running: boolean; output: string | null; ok: boolean | null }
  onSetUp?: () => void
  onChange: (next: { setup?: DraftSetup }) => void
  readOnly?: boolean
}) {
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
