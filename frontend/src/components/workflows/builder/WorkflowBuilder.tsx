import type { StepInfo } from '../../../api/steps'
import type { Schema } from '../../../api/schemas'
import type { Collection } from '../../../api/collections'
import {
  Button,
  Card,
  CheckRow,
  Disclosure,
  Field,
  FormGrid,
  Input,
  Textarea,
} from '../../ui'
import { ArrowDown, Plus } from '../../ui/icons'
import {
  autoWire,
  missingSettings,
  settingsOf,
} from '../../../utils/pluginSettings'
import { fieldsWithInherited } from '../../../utils/schemaFields'
import { displayLabel } from '../../../utils/naming'
import {
  newStepId,
  type DraftStep,
  type WorkflowDraft,
} from '../../../utils/workflowModel'
import { type ReactNode, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { workflowsApi } from '../../../api/workflows'
import { StepCard } from './StepCard'
import { Arrow, Loop, PipelineView } from './PipelineView'
import { StepScripts } from '../StepScripts'
import { Link } from 'react-router'
import { StartCard } from './StartCard'
import { NetworkField } from '../editor/NetworkField'
import { flowOf } from '../../../utils/workflowFlow'
import type { FlowFocus } from './StepFlow'
import { Menu } from '../../ui/Menu'
import { DEFAULT_ENVIRONMENT } from '../../../utils/workflowEnvironments'
import type { Problems } from '../../../utils/workflowChecks'

interface Props {
  draft: WorkflowDraft
  onChange: (draft: WorkflowDraft) => void
  plugins: StepInfo[]
  schemas: Schema[]
  collections: Collection[]
  /** What the server said is wrong, by step id ('' for the workflow), that
   * is not beside a field. */
  errors: Map<string, string[]>
  /** What is wrong with a field, by key (`utils/workflowChecks.ts`). */
  problems: Problems
  showMissing: boolean
  /** The YAML on screen and the step scripts being edited ("Run this step"). */
  content?: string
  scripts?: Record<string, string>
  /** The saved workflow, whose step folders (`step.yaml`) steps can use. */
  stem?: string
  /** What to show: the pipeline (default), the Start page or one step's page
   * (`step`, from 0). `'all'` is the whole form on one page. */
  view?: BuilderView
  /** The editor's own path, which the pages hang from. */
  base?: string
  onScripts?: (scripts: Record<string, string>) => void
  /** Called with the new step's id after Add a step: the editor opens it. */
  onAdded?: (id: string) => void
  /** The step to mark on the pipeline for a moment (the one just added). */
  highlight?: string | null
  /** Called after the step on show is removed. */
  onLeave?: () => void
  /** The pipeline to look at, not to change: no Add step. */
  readOnly?: boolean
  /** With `readOnly`: what the latest run did at a step. */
  result?: (step: DraftStep) => React.ReactNode
}

export type BuilderView = 'pipeline' | 'start' | 'all' | { step: number }

/** `steps` with every reference to step `from` pointing at `to` instead. */
function renameStep(steps: DraftStep[], from: string, to: string): DraftStep[] {
  if (from === to) return steps
  const re = new RegExp(`(^|[^\\w-])${from.replace(/[-]/g, '\\-')}\\.`, 'g')
  return steps.map((s) => ({
    ...s,
    id: s.id === from ? to : s.id,
    inputs: Object.fromEntries(
      Object.entries(s.inputs).map(([k, ref]) => [
        k,
        ref.startsWith(`${from}.`) ? `${to}${ref.slice(from.length)}` : ref,
      ]),
    ),
    condition: s.condition.replace(re, `$1${to}.`),
  }))
}

/** Each step from `start` on, with inputs that have one obvious source
 * filled in. */
function wireFrom(
  steps: DraftStep[],
  start: number,
  draft: WorkflowDraft,
  plugins: StepInfo[],
): DraftStep[] {
  const out = [...steps]
  for (let i = start; i < out.length; i++) {
    out[i] = autoWire(out[i], i, out, draft.inputs, plugins)
  }
  return out
}

/** A step id made by the builder (as opposed to one somebody chose). */
function madeUp(id: string): boolean {
  return /^step(_\d+)?$/.test(id)
}

export function WorkflowBuilder({
  draft,
  onChange,
  plugins,
  schemas,
  collections,
  errors,
  problems,
  showMissing,
  stem,
  content,
  scripts,
  view = 'pipeline',
  base = '',
  onScripts,
  onLeave,
  onAdded,
  highlight = null,
  readOnly = false,
  result,
}: Props) {
  const { data: folders = [] } = useQuery({
    queryKey: ['workflows', stem, 'step-folders'],
    queryFn: () => workflowsApi.stepFolders(stem ?? ''),
    enabled: !!stem,
  })
  const set = (patch: Partial<WorkflowDraft>) =>
    onChange({ ...draft, ...patch })
  const schema = schemas.find((s) => s.name === draft.schema)
  const kind = schema ? displayLabel(schema.name, schema.label) : 'record'
  const [focus, setFocus] = useState<FlowFocus | null>(null)
  const writes =
    draft.steps.some((s) => s.run !== undefined) ||
    draft.steps.some((s) =>
      plugins
        .find((p) => p.id === s.plugin)
        ?.capabilities.some(
          (c) => c === 'update_record' || c === 'create_record',
        ),
    )
  // A Files step set to "chosen when the workflow is run" asks for files.
  const takesFiles = draft.steps.some(
    (s) =>
      s.plugin.startsWith('civex.files') &&
      (s.config.source ?? 'run') === 'run',
  )

  function setSteps(steps: DraftStep[]) {
    set({ steps })
  }

  function changePlugin(index: number, pluginId: string) {
    if (pluginId.startsWith('uses:')) {
      // A step folder: the step runs it, its options in `with`.
      const uses = pluginId.slice(5)
      const steps = draft.steps.map((s, i) =>
        i === index
          ? { ...s, plugin: '', config: {}, inputs: {}, uses, with: {} }
          : s,
      )
      const folder = folders.find((f) => `./${f.path}` === uses)
      const old = draft.steps[index]
      setSteps(
        folder && madeUp(old.id)
          ? renameStep(
              steps,
              old.id,
              newStepId(
                folder.name || folder.path,
                steps.filter((_, i) => i !== index).map((s) => s.id),
              ),
            )
          : steps,
      )
      return
    }
    const plugin = plugins.find((p) => p.id === pluginId)
    const old = draft.steps[index]
    const keys = new Set(settingsOf(plugin).map((s) => s.key))
    const ins = new Set((plugin?.inputs ?? []).map((i) => i.name))
    let steps = draft.steps.map((s, i) =>
      i === index
        ? {
            ...s,
            plugin: pluginId,
            uses: undefined,
            with: undefined,
            config: Object.fromEntries(
              Object.entries(s.config).filter(([k]) => keys.has(k)),
            ),
            inputs: Object.fromEntries(
              Object.entries(s.inputs).filter(([k]) => ins.has(k)),
            ),
          }
        : s,
    )
    if (plugin && madeUp(old.id)) {
      steps = renameStep(
        steps,
        old.id,
        newStepId(
          plugin.name,
          steps.filter((_, i) => i !== index).map((s) => s.id),
        ),
      )
    }
    setSteps(wireFrom(steps, index, draft, plugins))
  }

  function move(index: number, by: -1 | 1) {
    const steps = [...draft.steps]
    const [step] = steps.splice(index, 1)
    steps.splice(index + by, 0, step)
    setSteps(steps)
  }

  function addRunStep() {
    const id = newStepId(
      'run',
      draft.steps.map((s) => s.id),
    )
    // A commands step runs in Python unless the workflow says otherwise: nobody
    // has to choose an environment to get started.
    onChange({
      ...draft,
      image: draft.image || DEFAULT_ENVIRONMENT,
      steps: [
        ...draft.steps,
        {
          id,
          plugin: '',
          config: {},
          inputs: {},
          condition: '',
          run: { command: '', image: '', setup: [], files: [], outputs: [] },
        },
      ],
    })
    onAdded?.(id)
  }

  function addStep() {
    const id = newStepId(
      'step',
      draft.steps.map((s) => s.id),
    )
    setSteps([
      ...draft.steps,
      { id, plugin: '', config: {}, inputs: {}, condition: '' },
    ])
    onAdded?.(id)
  }

  const general = errors.get('') ?? []
  const fileFields = schema
    ? fieldsWithInherited(schema, schemas, false)
        .filter((f) => f.dtype === 'file' || f.dtype === 'file_list')
        .map((f) => ({ value: f.name, label: f.label }))
    : []
  const childLabel = (name: string) => {
    const c = schemas.find((x) => x.name === name)
    return c ? displayLabel(c.name, c.label) : name
  }
  const flows = flowOf(
    draft,
    plugins,
    fileFields.map((f) => f.value),
    draft.children.map((c) => `${childLabel(c.schema)} of this ${kind}`),
  )
  // A step that repeats: over an earlier step's output (`for_each`), or, for
  // commands, over each child record the workflow brings (`children:`).
  const loopOf = (step: DraftStep): string | null => {
    if (step.forEach) {
      const [from, output] = step.forEach.split('.')
      const n = draft.steps.findIndex((s) => s.id === from) + 1
      return `For each row of ${output} · step ${n}`
    }
    return step.run !== undefined && draft.children.length > 0
      ? `For each ${draft.children.map((c) => childLabel(c.schema)).join(' and ')} of this ${kind}`
      : null
  }
  // What the form says of a field only once it is touched or saved.
  const need = (key: string) => (showMissing ? problems[key] : undefined)

  const needsStep = (i: number) => {
    const st = draft.steps[i]
    if (st.run) return !st.run.command.trim()
    if (st.uses !== undefined) return false
    const pl = plugins.find((p) => p.id === st.plugin)
    return !st.plugin || missingSettings(st, pl).length > 0
  }
  const addMenu = (
    <Menu
      align="left"
      items={[
        { label: 'Run commands', onClick: addRunStep },
        { label: 'Another step', onClick: addStep },
      ]}
      trigger={({ toggle }) => (
        <Button onClick={toggle}>
          <Plus size={14} aria-hidden /> Add a step
        </Button>
      )}
    />
  )
  const generalErrors = general.length > 0 && (
    <ul className="list-disc rounded-md border border-danger-subtle-border bg-danger-subtle p-3 pl-7 text-xs text-danger">
      {general.map((e, i) => (
        <li key={i}>{e}</li>
      ))}
    </ul>
  )
  const about = (
    <Card title="About">
      <FormGrid>
        <Field label="Name" span={6} required error={need('name')}>
          <Input
            value={draft.name}
            onChange={(e) => set({ name: e.target.value })}
            placeholder="Fill the date from the recording’s name"
          />
        </Field>
        <Field label="What it’s for" span={12}>
          <Textarea
            rows={2}
            value={draft.description}
            onChange={(e) => set({ description: e.target.value })}
          />
        </Field>
      </FormGrid>
    </Card>
  )
  const startCard = (
    <StartCard
      draft={draft}
      schemas={schemas}
      problems={{ ...problems, schema: need('schema') ?? '' }}
      warnAllFields={writes}
      onChange={set}
    />
  )
  const moreOptions = (
    <Disclosure summary="More options">
      <div className="space-y-2 p-3">
        <CheckRow
          compact
          checked={draft.runsOn === 'server'}
          onChange={(on) => set({ runsOn: on ? 'server' : 'device' })}
          title="Keep running when my computer is off"
          description="A host runs it, not this computer."
        />
        <CheckRow
          compact
          checked={draft.network !== null}
          onChange={(on) => set({ network: on ? [] : null })}
          title="Allow internet access"
        >
          <NetworkField
            hosts={draft.network ?? []}
            error={problems.network}
            onChange={(network) => set({ network })}
          />
        </CheckRow>
      </div>
    </Disclosure>
  )
  const stepCard = (i: number) => {
    const step = draft.steps[i]
    return (
      <StepCard
        step={step}
        content={content}
        scripts={scripts}
        onScripts={onScripts}
        index={i}
        steps={draft.steps}
        inputs={draft.inputs}
        plugins={plugins}
        ctx={{ schema: draft.schema, schemas, collections, takesFiles }}
        folders={folders}
        runCtx={{
          workflowImage: draft.image,
          fileFields,
          kind,
          problems: Object.fromEntries(
            Object.entries(problems).filter(
              ([k]) => !k.endsWith('/command') || showMissing,
            ),
          ),
        }}
        errors={errors.get(step.id) ?? []}
        showMissing={showMissing}
        onChange={(next) =>
          setSteps(draft.steps.map((s, j) => (j === i ? next : s)))
        }
        onChangePlugin={(pid) => changePlugin(i, pid)}
        children={draft.children}
        onUseForAll={(image) =>
          onChange({
            ...draft,
            image,
            steps: draft.steps.map((s) =>
              s.run ? { ...s, run: { ...s.run, image: '' } } : s,
            ),
          })
        }
        onChildren={(next) => set({ children: next })}
        onMove={(by) => move(i, by)}
        onRemove={() => {
          setSteps(draft.steps.filter((_, j) => j !== i))
          onLeave?.()
        }}
      />
    )
  }

  const selected =
    view === 'start' ? 'start' : typeof view === 'object' ? view.step : null
  const pipeline = (
    <div className="flex flex-col gap-4">
      <PipelineView
        draft={draft}
        kind={kind}
        plugins={plugins}
        flows={flows}
        loopOf={loopOf}
        needs={needsStep}
        startNeeds={!draft.name.trim() || !draft.schema}
        focus={focus}
        onFocus={setFocus}
        base={base}
        add={readOnly ? null : addMenu}
        content={content ?? ''}
        scripts={scripts ?? {}}
        schemas={schemas}
        readOnly={readOnly}
        onMove={readOnly ? undefined : move}
        highlight={highlight}
        result={result}
        selected={selected}
      />
      {generalErrors}
    </div>
  )
  if (view === 'pipeline') return pipeline
  // What is being edited opens beside the pipeline (under it on a narrow
  // screen), so the steps and what passes between them stay in sight.
  const beside = (title: string, body: ReactNode) => (
    <div className="grid items-start gap-4 xl:grid-cols-[minmax(20rem,2fr)_3fr]">
      {pipeline}
      <section
        aria-label={title}
        className="flex min-w-0 flex-col gap-4 xl:sticky xl:top-2 xl:max-h-[calc(100vh-1rem)] xl:overflow-y-auto"
      >
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-semibold">{title}</h2>
          <Link to={base} className="text-sm text-accent">
            Close
          </Link>
        </div>
        {body}
      </section>
    </div>
  )
  if (view === 'start')
    return beside(
      'Start',
      <>
        {about}
        {startCard}
        {moreOptions}
      </>,
    )
  if (typeof view === 'object') {
    const i = view.step
    const step = draft.steps[i]
    if (!step) return pipeline
    return beside(
      `Step ${i + 1}`,
      <>
        {stepCard(i)}
        {step.run && onScripts && (
          <StepScripts
            content={content ?? ''}
            scripts={scripts ?? {}}
            onChange={onScripts}
            workflow={stem}
          />
        )}
      </>,
    )
  }
  return (
    <div className="flex flex-col gap-4">
      {about}
      {startCard}
      <section className="flex flex-col gap-1" aria-label="Steps">
        {draft.steps.length === 0 && (
          <p className="text-sm text-fg-muted">
            No steps yet. A step runs commands, reads a file, sets a field or
            makes records.
          </p>
        )}
        {draft.steps.map((step, i) => (
          <div key={`${i}:${step.id}`} className="flex flex-col gap-1">
            <Arrow />
            <Loop label={loopOf(step)}>{stepCard(i)}</Loop>
          </div>
        ))}
        <Arrow />
        <div>{addMenu}</div>
      </section>
      {moreOptions}
      {generalErrors}
    </div>
  )
}
