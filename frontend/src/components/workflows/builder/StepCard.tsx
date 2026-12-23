import { useLocation } from 'react-router'
import type { StepInfo } from '../../../api/steps'
import { CheckRow, Input, Select } from '../../ui'
import {
  missingSettings,
  settingsOf,
  type Setting,
} from '../../../utils/pluginSettings'
import {
  CONDITION_OPS,
  readCondition,
  writeCondition,
  type ConditionOp,
} from '../../../utils/stepCondition'
import {
  givesOf,
  missingGets,
  portNames,
  portsAbove,
  SAVE,
  type Port,
} from '../../../utils/stepPorts'
import {
  isCode,
  renamePort,
  type DraftInput,
  type DraftStep,
} from '../../../utils/workflowModel'
import { SettingControl, type SettingContext } from './SettingControl'
import { SaveSentence, SENTENCE_KEYS } from './SaveSentence'
import { TABLE_KEYS, TableEditor } from './TableEditor'
import { RunStepFields } from '../editor/RunStepFields'
import { Gets, Gives } from '../editor/StepPorts'
import { useSample } from '../Sample'
import { gaveOf } from '../../../utils/stepGave'
import type { Problems } from '../../../utils/workflowChecks'

/** The Save settings that say something only when it gets what they are
 * about. */
const SAVE_NEEDS: Record<string, 'rows' | 'files' | 'value'> = {
  columns: 'rows',
  optional_columns: 'rows',
  value_maps: 'rows',
  file_field: 'files',
  filename_pattern: 'files',
  value_field: 'value',
}

/** Whether a Save step that gets these needs a setting shown. A table's rows
 * name their own files, so only files without one need a field. */
function saveShows(key: string, gets: Record<string, string>): boolean {
  const need = SAVE_NEEDS[key]
  return !need || (!!gets[need] && (need !== 'files' || !gets.rows))
}

interface Props {
  step: DraftStep
  index: number
  steps: DraftStep[]
  inputs: DraftInput[]
  plugins: StepInfo[]
  ctx: Omit<SettingContext, 'config' | 'settings'>
  errors: string[]
  onChange: (step: DraftStep) => void
  /** Several steps changed at once (a port renamed where it is taken too). */
  onChangeSteps: (steps: DraftStep[]) => void
  /** Whether the settings left blank are shown as missing yet. */
  showMissing: boolean
  /** The line of the commands the last test failed on, and its setter. */
  failedLine?: number | null
  onFailedLine?: (line: number | null) => void
  /** The scripts being edited. */
  scripts?: Record<string, string>
  onScripts?: (scripts: Record<string, string>) => void
  /** What a step that runs commands needs to know of its workflow. */
  runCtx?: {
    problems: Problems
    /** The workflow's secrets, by name. */
    secrets: string[]
  }
}

function ConditionEditor({
  step,
  ports,
  onChange,
}: Pick<Props, 'step' | 'onChange'> & { ports: Port[] }) {
  const parsed = readCondition(step.condition)
  const on = step.condition.trim() !== ''
  // An `if:` reads values, by a name with no dash (that is a minus there).
  const sources = ports.filter(
    (p) => p.kind === 'value' && !p.name.includes('-'),
  )
  const set = (ref: string, op: ConditionOp, value: string) =>
    onChange({ ...step, condition: writeCondition({ ref, op, value }) })
  return (
    <CheckRow
      compact
      checked={on}
      title="Only run this step when…"
      onChange={(checked) => {
        if (!checked) onChange({ ...step, condition: '' })
        else if (sources[0]) set(sources[0].name, 'set', '')
      }}
      disabled={!on && sources.length === 0}
      description={
        !on && sources.length === 0
          ? 'It can depend on a value that is asked for or that a step above gives.'
          : undefined
      }
    >
      {on && parsed ? (
        <div className="flex flex-wrap items-center gap-2">
          <Select
            size="sm"
            aria-label="Value tested"
            value={parsed.ref}
            onChange={(e) => set(e.target.value, parsed.op, parsed.value)}
          >
            {!sources.some((s) => s.name === parsed.ref) && (
              <option value={parsed.ref}>{parsed.ref}</option>
            )}
            {sources.map((s) => (
              <option key={s.name} value={s.name}>
                {s.name}
              </option>
            ))}
          </Select>
          <Select
            size="sm"
            aria-label="Test"
            value={parsed.op}
            onChange={(e) =>
              set(parsed.ref, e.target.value as ConditionOp, parsed.value)
            }
          >
            {CONDITION_OPS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </Select>
          {parsed.op !== 'set' && parsed.op !== 'unset' && (
            <Input
              size="sm"
              aria-label="Compared with"
              value={parsed.value}
              onChange={(e) => set(parsed.ref, parsed.op, e.target.value)}
            />
          )}
        </div>
      ) : on ? (
        <Input
          size="sm"
          aria-label="Condition"
          className="font-mono"
          value={step.condition}
          onChange={(e) => onChange({ ...step, condition: e.target.value })}
        />
      ) : null}
    </CheckRow>
  )
}

/** The settings of one of civex's own steps. Save's follow what it gets:
 * rows go in fields by column, files in one field, and neither sets values on
 * the records the workflow runs on. */
function Settings({
  step,
  info,
  ctx,
  tested,
  showMissing,
  onChange,
}: Pick<Props, 'step' | 'ctx' | 'showMissing' | 'onChange'> & {
  info: StepInfo
  /** The columns of the rows a Save step gets, in the last test. */
  tested?: string[]
}) {
  const settings = settingsOf(info)
  const missing = new Set(missingSettings(step, info).map((s) => s.key))
  // Several settings change in one update, or the last would undo the others.
  const setSome = (values: Record<string, unknown>) =>
    onChange({ ...step, config: { ...step.config, ...values } })
  const saves = step.uses === SAVE
  const rows = saves && !!step.gets.rows
  const unit = rows ? 'row' : saves && step.gets.files ? 'file' : null
  const kind = String(step.config.schema || ctx.schema)
  const shown = settings.filter(
    (s) =>
      !saves ||
      (saveShows(s.key, step.gets) &&
        !TABLE_KEYS.includes(s.key) &&
        !(unit && SENTENCE_KEYS.includes(s.key)) &&
        // (values alone are set on the records the workflow runs on)
        (unit || !['if_exists', 'match_on'].includes(s.key))),
  )
  // What a Save step gets a value or files for has to be said.
  const needed = (s: Setting) =>
    missing.has(s.key) ||
    (['value_field', 'file_field'].includes(s.key) && !step.config[s.key])
  const more = (s: Setting) => s.hint.advanced && s.key !== 'value_field'
  const control = (s: Setting) => (
    <SettingControl
      key={s.key}
      setting={s}
      value={step.config[s.key]}
      onChange={(v) => setSome({ [s.key]: v })}
      onChangeSome={setSome}
      ctx={{ ...ctx, config: step.config, settings }}
      missing={showMissing && needed(s)}
    />
  )
  return (
    <>
      {unit && (
        <SaveSentence
          config={step.config}
          kind={kind}
          unit={unit}
          schemas={ctx.schemas}
          onChange={setSome}
        />
      )}
      {rows && (
        <TableEditor
          config={step.config}
          schema={ctx.schemas.find((x) => x.name === kind)}
          schemas={ctx.schemas}
          tested={tested}
          onChange={setSome}
        />
      )}
      {shown.filter((s) => !more(s)).map(control)}
      {shown.filter(more).map(control)}
    </>
  )
}

/** What is inside a step's card: what it gets, what it does, what it gives
 * and when it runs. (`PipelineView` has its number, name and actions.) */
export function StepCard({
  step,
  index,
  steps,
  inputs,
  plugins,
  ctx,
  errors,
  onChange,
  onChangeSteps,
  showMissing,
  runCtx,
  scripts = {},
  onScripts = () => {},
  failedLine = null,
  onFailedLine = () => {},
}: Props) {
  const info = plugins.find((p) => p.id === step.uses)
  const sample = useSample()
  const ports = portsAbove(index, steps, inputs, plugins)
  const gives = givesOf(step, plugins)
  const rows = ports.find((p) => p.name === step.gets.rows)
  const table = gaveOf(
    rows && rows.from !== null
      ? sample.steps[steps[rows.from].id]?.exec
      : undefined,
  ).find((g) => g.name === rows?.name)
  // A step just added opens with its first control focused.
  const focusFirst = (useLocation().state as { focus?: boolean } | null)?.focus
  const firstControl = (el: HTMLDivElement | null) => {
    if (el && focusFirst)
      el.querySelector<HTMLElement>(
        '.cm-content, select, input, textarea',
      )?.focus()
  }
  const needs = showMissing ? missingGets(step, plugins) : []
  return (
    <div className="space-y-3" data-step={step.id} ref={firstControl}>
      {!isCode(step) && !info && (
        <p className="text-sm text-danger">
          {step.uses
            ? `This version of Civex has no step called ${step.uses}.`
            : 'This step doesn’t say what it does. Remove it and add another.'}
        </p>
      )}
      <Gets
        step={step}
        ports={ports}
        slots={isCode(step) ? undefined : (info?.gets ?? [])}
        onChange={onChange}
      />
      {needs.map((slot) => (
        <p key={slot.name} className="text-xs text-danger">
          Choose the {slot.name} it gets.
        </p>
      ))}
      {step.run !== undefined && runCtx ? (
        <RunStepFields
          id={step.id}
          run={step.run}
          secrets={runCtx.secrets}
          problems={runCtx.problems}
          failedLine={failedLine}
          io={{
            gets: Object.entries(step.gets).map(([name, port]) => ({
              name,
              kind: ports.find((p) => p.name === port)?.kind ?? 'files',
            })),
            gives: gives.map((g) => ({
              name: g.name,
              kind: g.kind ?? 'files',
            })),
          }}
          scripts={scripts}
          onScripts={onScripts}
          onChange={(run) => {
            onFailedLine(null)
            onChange({ ...step, run })
          }}
        />
      ) : (
        info && (
          <Settings
            step={step}
            info={info}
            ctx={ctx}
            tested={table?.kind === 'table' ? table.columns : undefined}
            showMissing={showMissing}
            onChange={onChange}
          />
        )
      )}
      <Gives
        step={step}
        shown={gives}
        taken={portNames(steps, inputs, plugins)}
        onRename={(from, to) => {
          // One that gives all of its own names none: say them, then rename.
          const named = steps.map((s) =>
            s === step && !isCode(s) && Object.keys(s.gives).length === 0
              ? {
                  ...s,
                  gives: Object.fromEntries(
                    gives.map((g) => [g.name, { slot: g.name }]),
                  ),
                }
              : s,
          )
          onChangeSteps(renamePort(named, from, to))
        }}
        onChange={onChange}
      />
      <ConditionEditor step={step} ports={ports} onChange={onChange} />
      {errors.length > 0 && (
        <ul className="list-disc pl-5 text-xs text-danger">
          {errors.map((e, i) => (
            <li key={i}>{e}</li>
          ))}
        </ul>
      )}
    </div>
  )
}
