import { useRef, useState } from 'react'
import { useLocation } from 'react-router'
import type { StepInfo, IOSpec } from '../../../api/steps'
import {
  Badge,
  Card,
  CheckRow,
  Disclosure,
  Field,
  IconButton,
  Input,
  SegmentedControl,
  Select,
} from '../../ui'
import { ArrowDown, ArrowUp, Trash2 } from '../../ui/icons'
import {
  brokenInputs,
  inputLabel,
  missingSettings,
  settingsOf,
  sourcesFor,
} from '../../../utils/pluginSettings'
import {
  CONDITION_OPS,
  readCondition,
  writeCondition,
  type ConditionOp,
} from '../../../utils/stepCondition'
import {
  INPUT_SOURCE,
  type DraftInput,
  type DraftChild,
  type DraftStep,
  APPLY_STEP,
  applyHint,
  savesChangesFrom,
} from '../../../utils/workflowModel'
import type { StepFolder } from '../../../api/workflows'
import { SettingControl, type SettingContext } from './SettingControl'
import { SaveSentence } from './SaveSentence'
import { TABLE_KEYS, TableEditor } from './TableEditor'
import { StepFolderFields } from './StepFolderFields'
import { StepSays } from './StepSays'
import { RunStepFields } from '../editor/RunStepFields'
import { RunStepWiring } from '../editor/RunStepWiring'
import { ComesFrom, HowOften } from '../editor/ComesFrom'
import { findSource, useSources } from '../editor/SourceChooser'
import { useSample } from '../Sample'
import { gaveOf } from '../../../utils/stepGave'
import type { IoKind, StarterIo } from '../../../utils/starterCode'
import type { Problems } from '../../../utils/workflowChecks'
import { environmentOf } from '../../../utils/workflowEnvironments'
import { StepNumber } from './PipelineView'

import { CATEGORY_LABELS, GROUP_ORDER } from './StepChooser'

/** What a step loaded without a kind says (nothing in the builder makes one). */
export const KINDLESS =
  "This step doesn't say what it does: choose it here or remove the step."

/** The actions to choose from, grouped by what they do, each by its name. */
export function ActionSelect({
  value,
  plugins,
  onChange,
  id,
  folders = [],
}: {
  value: string
  plugins: StepInfo[]
  onChange: (pluginId: string) => void
  id?: string
  /** The workflow's step folders, offered as `uses:./<path>`. */
  folders?: StepFolder[]
}) {
  const groups = new Map<string, StepInfo[]>()
  const ordered = [...plugins].sort((a, b) => a.name.localeCompare(b.name))
  for (const p of ordered) {
    const group = CATEGORY_LABELS[p.category] ?? 'Other'
    groups.set(group, [...(groups.get(group) ?? []), p])
  }
  return (
    <Select
      size="sm"
      id={id}
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      {/* Only a step loaded without a kind has none; nothing makes one. */}
      {!value && <option value="">—</option>}
      {value &&
        !plugins.some((p) => p.id === value) &&
        !folders.some((f) => `uses:./${f.path}` === value) && (
          <option value={value}>
            {value.startsWith('uses:')
              ? value.slice(5)
              : `${value} (not installed)`}
          </option>
        )}
      {folders.length > 0 && (
        <optgroup label="Your steps">
          {folders.map((f) => (
            <option
              key={f.path}
              value={`uses:./${f.path}`}
              disabled={!!f.error}
            >
              {f.name || f.path}
            </option>
          ))}
        </optgroup>
      )}
      {[...groups]
        .sort((a, b) => GROUP_ORDER.indexOf(a[0]) - GROUP_ORDER.indexOf(b[0]))
        .map(([group, items]) => (
          <optgroup key={group} label={group}>
            {items.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </optgroup>
        ))}
    </Select>
  )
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
  onChangePlugin: (pluginId: string) => void
  /** The records beneath the run's record that the workflow gives every step. */
  children?: DraftChild[]
  /** Make a step's environment the workflow's, for every step. */
  onUseForAll?: (image: string) => void
  onChildren?: (next: DraftChild[]) => void
  onMove: (by: -1 | 1) => void
  onRemove: () => void
  /** Whether the settings left blank are shown as missing yet. */
  showMissing: boolean
  /** The step folders of the workflow (`step.yaml`), for `uses:` steps. */
  folders?: StepFolder[]
  /** The outputs of the steps before this one. */
  /** The line of the commands the last test failed on, and its setter. */
  failedLine?: number | null
  onFailedLine?: (line: number | null) => void
  /** The YAML on screen and the scripts being edited. */
  content?: string
  scripts?: Record<string, string>
  onScripts?: (scripts: Record<string, string>) => void
  /** What a step that runs commands needs to know of its workflow. */
  runCtx?: {
    workflowImage: string
    fileFields: { value: string; label: string }[]
    kind: string
    problems: Problems
  }
}

function ConditionEditor({
  step,
  index,
  steps,
  inputs,
  plugins,
  onChange,
}: Pick<
  Props,
  'step' | 'index' | 'steps' | 'inputs' | 'plugins' | 'onChange'
>) {
  const parsed = readCondition(step.condition)
  const on = step.condition.trim() !== ''
  const { fitting } = sourcesFor(
    { name: '', type: 'any', required: false, description: '' },
    index,
    steps,
    inputs,
    plugins,
  )
  // An `if:` reads `step.output`, so a step id with a dash can't be named.
  const sources = fitting.filter((s) => /^[A-Za-z_]\w*\./.test(s.ref))
  const set = (ref: string, op: ConditionOp, value: string) =>
    onChange({ ...step, condition: writeCondition({ ref, op, value }) })
  return (
    <CheckRow
      compact
      checked={on}
      title="Only run this step when…"
      onChange={(checked) => {
        if (!checked) onChange({ ...step, condition: '' })
        else if (sources[0]) set(sources[0].ref, 'set', '')
      }}
      disabled={!on && sources.length === 0}
      description={
        !on && sources.length === 0
          ? 'A step can only depend on what an earlier step gives.'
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
            {!sources.some((s) => s.ref === parsed.ref) && (
              <option value={parsed.ref}>{parsed.ref}</option>
            )}
            {sources.map((s) => (
              <option key={s.ref} value={s.ref}>
                {s.label}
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

export function StepCard(props: Props) {
  const {
    step,
    index,
    steps,
    inputs,
    plugins,
    ctx,
    errors,
    onChange,
    onChangePlugin,
    children,
    onChildren,
    onUseForAll,
    onMove,
    onRemove,
    showMissing,
    folders = [],
    runCtx,
    content = '',
    scripts = {},
    onScripts = () => {},
    failedLine = null,
    onFailedLine = () => {},
  } = props
  const usedFolder =
    step.uses !== undefined
      ? folders.find((f) => `./${f.path}` === step.uses)
      : undefined
  const plugin = plugins.find((p) => p.id === step.plugin)
  const applyNote = applyHint(steps, index, (children ?? []).length > 0)
  const insertRef = useRef<((text: string) => void) | null>(null)
  // What a commands step gets and gives, with each one's kind, for the code
  // it can start from: the kinds come from the sources and the last Run.
  const { data: sourceGroups } = useSources(content, scripts, index)
  const ranHere = useSample().steps[step.id]
  const io: StarterIo | undefined = step.run
    ? (() => {
        const gets = Object.entries(step.inputs)
          .filter(([, ref]) => ref)
          .map(([name, ref]) => {
            const found = findSource(sourceGroups, ref)
            return {
              name,
              kind: (found?.entry.kind ?? 'value') as IoKind,
              from:
                found?.group.origin === 'step'
                  ? `step ${found.group.step}`
                  : undefined,
            }
          })
        const gave = gaveOf(ranHere?.exec)
        return {
          gets,
          gives: step.run.outputs.map((name) => ({
            name,
            kind: (gave.find((g) => g.name === name)?.kind ??
              gets.find((g) => g.name === name)?.kind ??
              'value') as IoKind,
          })),
        }
      })()
    : undefined
  // A step just added opens with its first control focused.
  const focusFirst = (useLocation().state as { focus?: boolean } | null)?.focus
  const firstControl = (el: HTMLDivElement | null) => {
    if (el && focusFirst)
      el.querySelector<HTMLElement>(
        '.cm-content, select, input, textarea',
      )?.focus()
  }
  const settings = settingsOf(plugin)
  const missing = new Set(missingSettings(step, plugin).map((s) => s.key))
  const broken = new Set(brokenInputs(step, index, steps).map(([k]) => k))
  const settingCtx: SettingContext = { ...ctx, config: step.config, settings }
  // Several settings change in one update, or the last would undo the others.
  const setSome = (values: Record<string, unknown>) =>
    onChange({ ...step, config: { ...step.config, ...values } })
  const setConfig = (key: string, value: unknown) => setSome({ [key]: value })
  // A setting that depends on another (the folder, once "A folder" is chosen)
  // is shown only then.
  const parts = {
    fields: settings.some((s) => s.key === 'field_mapping'),
    split: settings.some((s) => s.key === 'delimiters'),
  }
  // A step that saves either the rows of a table or files shows only the
  // settings of the one chosen (`inputs` `rows`/`earlier` or `files`).
  const twoModes = settings.some((s) => s.key === 'file_field')
  const [filesMode, setFilesMode] = useState(
    !!(step.inputs.files || step.config.file_field),
  )
  const modeKeys = (files: boolean) =>
    files
      ? ['field_mapping', 'optional_columns', 'as_written', 'first_row']
      : ['file_field', 'filename_pattern']
  const hasTable = (parts.fields && !(twoModes && filesMode)) || parts.split
  const shown = settings.filter((s) => {
    if (hasTable && TABLE_KEYS.includes(s.key)) return false // the table editor's
    if (twoModes && modeKeys(filesMode).includes(s.key)) return false
    // (the sentence owns these on the rows side)
    if (twoModes && !filesMode && ['schema', 'match_on'].includes(s.key))
      return false
    const when = s.hint.when
    if (!when) return true
    const governing = settings.find((o) => o.key === when.setting)
    const current = step.config[when.setting] ?? governing?.default
    return when.is.includes(String(current ?? ''))
  })
  const more = (s: (typeof settings)[number]) =>
    s.hint.advanced || (twoModes && s.key === 'if_exists')
  const basic = shown.filter((s) => !more(s))
  const advanced = shown.filter(more)
  const control = (s: (typeof settings)[number]) => (
    <SettingControl
      key={s.key}
      setting={s}
      value={step.config[s.key]}
      onChange={(v) => setConfig(s.key, v)}
      onChangeSome={setSome}
      ctx={settingCtx}
      missing={showMissing && missing.has(s.key)}
    />
  )

  return (
    <Card
      variant={errors.length ? 'danger' : 'static'}
      title={
        <span className="flex min-w-0 flex-wrap items-center gap-2">
          <StepNumber n={index + 1} />
          {step.run !== undefined
            ? 'Run commands'
            : step.uses !== undefined
              ? (usedFolder?.name ?? step.uses)
              : (plugin?.name ?? (step.plugin || 'Step without a kind'))}
          {step.run?.image && (
            <Badge variant="default">
              {environmentOf(step.run.image)?.label ?? step.run.image}
            </Badge>
          )}
        </span>
      }
      action={
        <div className="flex items-center gap-1">
          <IconButton
            icon={ArrowUp}
            aria-label="Move up"
            disabled={index === 0}
            onClick={() => onMove(-1)}
          />
          <IconButton
            icon={ArrowDown}
            aria-label="Move down"
            disabled={index === steps.length - 1}
            onClick={() => onMove(1)}
          />
          <IconButton
            icon={Trash2}
            aria-label="Remove step"
            onClick={onRemove}
          />
        </div>
      }
    >
      <div className="space-y-3" data-step={step.id} ref={firstControl}>
        <ComesFrom
          step={step}
          index={index}
          content={content}
          scripts={scripts}
          kind={runCtx?.kind}
          children={children}
          schemas={ctx.schemas}
          onChildren={onChildren}
          specs={
            step.run !== undefined
              ? undefined
              : (plugin?.inputs ?? []).filter(
                  (spec) =>
                    // civex fills it with what is chosen at the run.
                    spec.name !== 'provided' &&
                    (!twoModes ||
                      (filesMode
                        ? spec.name === 'files'
                        : spec.name === 'rows' ||
                          (spec.name === 'earlier' && !!step.inputs.earlier))),
                )
          }
          given={
            step.plugin === APPLY_STEP
              ? savesChangesFrom(steps, index)
              : plugin?.inputs?.some((i) => i.name === 'provided') &&
                  (step.config.source ?? 'run') === 'run'
                ? 'The files chosen each time the workflow is run.'
                : undefined
          }
          onChange={onChange}
        />
        {step.run !== undefined && (
          <HowOften
            step={step}
            index={index}
            content={content}
            scripts={scripts}
            onChange={onChange}
          />
        )}
        {step.run !== undefined && runCtx ? (
          <>
            <RunStepFields
              id={step.id}
              run={step.run}
              workflowImage={runCtx.workflowImage}
              fileFields={runCtx.fileFields}
              kind={runCtx.kind}
              problems={runCtx.problems}
              failedLine={failedLine}
              insertRef={insertRef}
              io={io}
              scripts={scripts}
              onScripts={onScripts}
              onUseForAll={onUseForAll}
              onChange={(run) => {
                if (run.command !== step.run?.command) onFailedLine(null)
                onChange({
                  ...step,
                  run,
                })
              }}
            />
            <RunStepWiring
              step={step}
              content={content}
              scripts={scripts}
              kind={runCtx.kind}
              fileFields={runCtx.fileFields}
              insertRef={insertRef}
              onChange={onChange}
            />
          </>
        ) : (
          <>
            {step.uses === undefined && !twoModes && (
              <StepSays
                step={step}
                index={index}
                steps={steps}
                inputs={inputs}
                plugins={plugins}
                ctx={settingCtx}
              />
            )}
            {!twoModes && (
              <Field
                label="What it does"
                info={plugin?.description || undefined}
                error={
                  !step.plugin && step.uses === undefined ? KINDLESS : undefined
                }
              >
                <ActionSelect
                  value={
                    step.uses !== undefined ? `uses:${step.uses}` : step.plugin
                  }
                  plugins={plugins}
                  folders={folders}
                  onChange={onChangePlugin}
                />
              </Field>
            )}

            {step.uses !== undefined && usedFolder && (
              <>
                {usedFolder.description && (
                  <p className="text-sm text-fg-muted">
                    {usedFolder.description}
                  </p>
                )}
                <StepFolderFields
                  folder={usedFolder}
                  values={step.with ?? {}}
                  onChange={(values) => onChange({ ...step, with: values })}
                />
              </>
            )}
            {step.uses !== undefined && usedFolder?.error && (
              <p className="text-xs text-danger">{usedFolder.error}</p>
            )}

            {twoModes && (
              <SegmentedControl
                label="What to save"
                value={filesMode ? 'files' : 'rows'}
                options={[
                  { value: 'rows', label: 'Rows of a table' },
                  { value: 'files', label: 'Files, one record each' },
                ]}
                onChange={(m) => {
                  const files = m === 'files'
                  setFilesMode(files)
                  const drop = modeKeys(!files)
                  onChange({
                    ...step,
                    config: Object.fromEntries(
                      Object.entries(step.config).filter(
                        ([k]) => !drop.includes(k),
                      ),
                    ),
                    inputs: Object.fromEntries(
                      Object.entries(step.inputs).filter(([k]) =>
                        files ? k === 'files' : k !== 'files',
                      ),
                    ),
                  })
                }}
              />
            )}
            {twoModes && !filesMode && (
              <SaveSentence
                config={step.config}
                schemas={ctx.schemas}
                onChange={setSome}
              />
            )}
            {basic.map(control)}
            {hasTable && (
              <TableEditor
                config={step.config}
                schema={ctx.schemas.find((x) => x.name === step.config.schema)}
                schemas={ctx.schemas}
                recordKind={ctx.schema}
                parts={parts}
                content={content}
                scripts={scripts}
                index={index}
                onChange={setSome}
              />
            )}
          </>
        )}

        <Disclosure summary="More">
          <div className="space-y-3 p-3">
            {advanced.map(control)}
            {step.inputs.earlier && (
              <p className="flex flex-wrap items-center gap-2 text-sm">
                Also treat the rows of {step.inputs.earlier.split('.')[1]} as
                already saved
                <button
                  type="button"
                  className="text-accent"
                  onClick={() => {
                    const rest = { ...step.inputs }
                    delete rest.earlier
                    onChange({ ...step, inputs: rest })
                  }}
                >
                  Remove
                </button>
              </p>
            )}
            <ConditionEditor
              step={step}
              index={index}
              steps={steps}
              inputs={inputs}
              plugins={plugins}
              onChange={onChange}
            />
          </div>
        </Disclosure>

        {applyNote && <p className="text-xs text-warning">{applyNote}</p>}
        {errors.length > 0 && (
          <ul className="list-disc pl-5 text-xs text-danger">
            {errors.map((e, i) => (
              <li key={i}>{e}</li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  )
}
