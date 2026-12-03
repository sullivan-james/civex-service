import type { StepInfo } from '../../../api/steps'
import type { Schema } from '../../../api/schemas'
import type { Collection } from '../../../api/collections'
import {
  Button,
  Card,
  Field,
  FormGrid,
  IconButton,
  Input,
  SegmentedControl,
  Textarea,
} from '../../ui'
import { Plus, X } from '../../ui/icons'
import { SplitPane } from '../../ui'
import { stepTitle } from '../../../utils/workflowFlow'
import {
  autoWire,
  missingSettings,
  settingsOf,
} from '../../../utils/pluginSettings'
import { fieldsWithInherited } from '../../../utils/schemaFields'
import { displayLabel } from '../../../utils/naming'
import {
  allowRule,
  isCode,
  newStepId,
  placesOf,
  type DraftStep,
  type WorkflowDraft,
} from '../../../utils/workflowModel'
import { useEffect, useRef, useState } from 'react'
import { StepCard } from './StepCard'
import { Arrow, PipelineView } from './PipelineView'
import { StepScripts } from '../StepScripts'
import { SampleBar, useSample } from '../Sample'
import { useWorkflowFiles } from '../WorkflowFiles'
import { failedPlace } from '../../../utils/editorLanguages'
import { RunThisStep, failedLine } from '../editor/RunThisStep'
import { DEFAULT_ENVIRONMENT } from '../../../utils/workflowEnvironments'
import { LiveLog, TestOutcome, TestPane } from './TestPane'
import { Link, useNavigate } from 'react-router'
import { StartCard } from './StartCard'
import { PermissionsGlance } from './PermissionsGlance'
import { PermissionsSection } from './PermissionsSection'
import { EnvironmentSection, ResourcesFields } from './EnvironmentSection'
import { SETTINGS_PAGE_PARAM } from './WorkflowSettings'
import { permissionGaps } from '../../../utils/permissionGaps'
import { flowOf } from '../../../utils/workflowFlow'
import type { FlowFocus } from './StepFlow'
import { StepChooser, type StepKind } from './StepChooser'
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
  /** What to show: the flow (default), with what starts it, its set up or
   * one step (`step`, from 0) open beside it. `'all'` is the whole form on
   * one page. */
  view?: BuilderView
  /** The editor's own path, which the pages hang from. */
  base?: string
  onScripts?: (scripts: Record<string, string>) => void
  /** Called with the new step's id and place (from 0) once it is added: the
   * editor opens it. */
  onAdded?: (id: string, at: number) => void
  /** The step to mark on the pipeline for a moment (the one just added). */
  highlight?: string | null
  /** Called after the step on show is removed. */
  onLeave?: () => void
  /** The pipeline to look at, not to change: no Add step. */
  readOnly?: boolean
  /** With `readOnly`: what the latest run did at a step. */
  result?: (step: DraftStep) => React.ReactNode
  /** Given: the Test pane is shown beside Build, testing on the sample. */
  test?: {
    /** Whether the workflow is whole enough to test. */
    canRun: boolean
    labelOf?: (field: string) => string
  }
}

/** The problem keys (`utils/workflowChecks.ts`) shown on Starts. */
const START_KEYS = ['schema', 'cron', 'after', 'onlyWhere', 'when']

export type BuilderView =
  'pipeline' | 'start' | 'setup' | 'all' | { step: number }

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
  test,
}: Props) {
  const sample = useSample()
  const { files: openFiles, setFailure } = useWorkflowFiles()
  // The line of a commands step the last test failed on, by step.
  /** What each command step's script was given in the last test. */
  const [given, setGiven] = useState<Record<string, Record<string, string>>>({})
  const [failed, setFailed] = useState<{ step: string; line: number } | null>(
    null,
  )
  // The draft now, for what a test gave once it is back (it may have changed
  // while the test ran).
  const latest = useRef(draft)
  useEffect(() => {
    latest.current = draft
  })
  /** Test every step (no `step`) or up to one; then keep what it found: the
   * line a commands step failed on and the file an error names. */
  const runTest = (step?: string) =>
    sample.run(content ?? '', scripts ?? {}, step).then((data) => {
      const result = data?.trials[0]?.result
      if (!result) return result
      const bad = result.steps.find((x) => x.status === 'failed')
      const line = failedLine(result)
      setGiven((was) => ({
        ...was,
        ...Object.fromEntries(
          result.steps
            .filter((x) => x.outputs?.variables)
            .map((x) => [
              x.step_id,
              x.outputs?.variables as Record<string, string>,
            ]),
        ),
      }))
      setFailed(bad && line !== null ? { step: bad.step_id, line } : null)
      const logs = result.steps
        .flatMap((x) => (x.outputs?.log as string[] | undefined) ?? [])
        .join('\n')
      setFailure(
        result.error
          ? failedPlace(`${result.error.message}\n${logs}`, openFiles)
          : null,
      )
      return result
    })
  const set = (patch: Partial<WorkflowDraft>) =>
    onChange({ ...draft, ...patch })
  const schema = schemas.find((s) => s.name === draft.schema)
  const kind = schema ? displayLabel(schema.name, schema.label) : 'record'
  const [focus, setFocus] = useState<FlowFocus | null>(null)
  // Where the step chooser is open (one at a time), if anywhere.
  const [chooserAt, setChooserAt] = useState<number | null>(null)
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
    const plugin = plugins.find((p) => p.id === pluginId)
    const old = draft.steps[index]
    const keys = new Set(settingsOf(plugin).map((s) => s.key))
    const ins = new Set((plugin?.inputs ?? []).map((i) => i.name))
    let steps = draft.steps.map((s, i) =>
      i === index
        ? {
            ...s,
            plugin: pluginId,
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

  // The open step is named by its place: it follows the step when that moves.
  const navigate = useNavigate()
  // Edit or Test in the pane, for what is open; a newly
  // opened item starts on Edit.
  const [paneMode, setPaneMode] = useState<{
    of: string | null
    mode: 'edit' | 'test'
  }>({ of: null, mode: 'edit' })
  // What is opened is brought into sight: under the flow on a narrow screen.
  const paneRef = useRef<HTMLElement | null>(null)
  const openKey = typeof view === 'object' ? view.step : view
  useEffect(() => {
    if (openKey !== 'pipeline' && openKey !== 'all')
      paneRef.current?.scrollIntoView?.({ block: 'nearest' })
  }, [openKey])
  const openAt = typeof view === 'object' ? view.step : null
  const reopen = (at: number) =>
    navigate(`${base}/steps/${at + 1}`, { replace: true })

  function move(index: number, by: -1 | 1) {
    const steps = [...draft.steps]
    const [step] = steps.splice(index, 1)
    steps.splice(index + by, 0, step)
    setSteps(steps)
    if (openAt === index) reopen(index + by)
    else if (openAt === index + by) reopen(index)
  }

  function remove(index: number) {
    setSteps(draft.steps.filter((_, j) => j !== index))
    if (openAt === index) onLeave?.()
    else if (openAt !== null && openAt > index) reopen(openAt - 1)
  }

  function rename(index: number, name: string) {
    setSteps(
      draft.steps.map((s, j) =>
        j === index ? { ...s, name: name || undefined } : s,
      ),
    )
  }

  /** Make a step already of its kind at `at` and open it. Only the new
   * step is wired; every other step stays exactly as it was. */
  function insertStep(at: number, pick: StepKind) {
    const taken = draft.steps.map((s) => s.id)
    let step: DraftStep
    if (pick.kind === 'code') {
      step = {
        id: newStepId('run', taken),
        plugin: '',
        config: {},
        inputs: {},
        condition: '',
        run: { command: '', files: [] },
      }
    } else {
      const plugin = plugins.find((p) => p.id === pick.id)
      step = {
        id: newStepId(plugin?.name ?? 'step', taken),
        plugin: pick.id,
        config: {},
        inputs: {},
        condition: '',
      }
    }
    const steps = [...draft.steps]
    steps.splice(at, 0, step)
    steps[at] = autoWire(step, at, steps, draft.inputs, plugins)
    setChooserAt(null)
    // The first commands step of a workflow with no setup runs on the hub,
    // in the default environment, until someone chooses otherwise.
    const firstCode = pick.kind === 'code' && !draft.steps.some((s) => s.run)
    if (
      firstCode &&
      !draft.setup.hub &&
      draft.setup.computer.commands.length === 0
    )
      set({
        steps,
        setup: {
          ...draft.setup,
          hub: { image: DEFAULT_ENVIRONMENT, commands: [] },
        },
      })
    else setSteps(steps)
    onAdded?.(step.id, at)
  }

  const general = errors.get('') ?? []
  const fileFields = schema
    ? fieldsWithInherited(schema, schemas, false)
        .filter((f) => f.dtype === 'file' || f.dtype === 'file_list')
        .map((f) => ({ value: f.name, label: f.label }))
    : []
  const flows = flowOf(
    draft,
    plugins,
    fileFields.map((f) => f.value),
  )
  // What the form says of a field only once it is touched or saved.
  const need = (key: string) => (showMissing ? problems[key] : undefined)

  const needsStep = (i: number) => {
    const st = draft.steps[i]
    if (st.run) return !st.run.command.trim()
    const pl = plugins.find((p) => p.id === st.plugin)
    return !st.plugin || missingSettings(st, pl).length > 0
  }
  /** Where a step can be added (`at`, from 0): a "+" that opens the
   * chooser in place. The last place is the "Add a step" button. */
  const addAt = (at: number) =>
    chooserAt === at ? (
      <StepChooser
        plugins={plugins}
        onPick={(pick) => insertStep(at, pick)}
        onCancel={() => setChooserAt(null)}
      />
    ) : at === draft.steps.length ? (
      <div>
        <Button onClick={() => setChooserAt(at)}>
          <Plus size={14} aria-hidden /> Add a step
        </Button>
      </div>
    ) : (
      <div className="flex justify-center">
        <IconButton
          icon={Plus}
          size="sm"
          aria-label={`Insert a step before step ${at + 1}`}
          onClick={() => setChooserAt(at)}
        />
      </div>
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
  const places = placesOf(draft)
  const hasCommands = draft.steps.some(isCode)
  const firstCode = draft.steps.find(isCode)
  const [setUp, setSetUp] = useState<{
    running: boolean
    output: string | null
    ok: boolean | null
  }>({ running: false, output: null, ok: null })
  const runSetUp = () => {
    if (!firstCode) return
    setSetUp({ running: true, output: null, ok: null })
    void runTest(firstCode.id).then(
      (result) => {
        const ex = result?.steps.find((x) => x.step_id === firstCode.id)
        const lines =
          (ex?.outputs?.setup_log as string[] | undefined) ??
          (ex?.outputs?.log as string[] | undefined) ??
          []
        setSetUp({
          running: false,
          output: lines.join('\n') || (ex?.error ?? 'Done'),
          ok: !!result && !result.error,
        })
      },
      (e: unknown) =>
        setSetUp({
          running: false,
          output: e instanceof Error ? e.message : String(e),
          ok: false,
        }),
    )
  }
  const environment = (
    <EnvironmentSection
      stem={stem ?? null}
      setup={draft.setup}
      problems={{ image: need('image') ?? '' }}
      hasCommands={hasCommands}
      setUp={setUp}
      onSetUp={sample.onHost && test?.canRun ? runSetUp : undefined}
      readOnly={readOnly}
      onChange={set}
    />
  )
  const gaps = permissionGaps(sample.last?.result)
  /** Every gap the last test found, allowed at once; then the Access
   * settings, where they now show. */
  function allowAll() {
    let next = draft
    for (const g of gaps)
      next = allowRule(
        next,
        { kind: g.kind, collection: g.collection },
        g.fields,
        g.ops,
      )
    onChange(next)
    if (base)
      navigate(`${base}?tab=settings&${SETTINGS_PAGE_PARAM}=permissions`)
  }
  const permissions = (
    <PermissionsSection
      permissions={draft.permissions}
      schemas={schemas}
      collections={collections}
      builtinsOnly={!hasCommands}
      onComputers={places.includes('computers')}
      gaps={gaps}
      onAllow={(g) =>
        onChange(
          allowRule(
            draft,
            { kind: g.kind, collection: g.collection },
            g.fields,
            g.ops,
          ),
        )
      }
      readOnly={readOnly}
      onChange={(p) => set({ permissions: { ...draft.permissions, ...p } })}
    />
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
        runCtx={{
          fileFields,
          secrets: draft.permissions.secrets,
          kind,
          problems: Object.fromEntries(
            Object.entries(problems).filter(
              ([k]) => !k.endsWith('/command') || showMissing,
            ),
          ),
        }}
        errors={errors.get(step.id) ?? []}
        showMissing={showMissing}
        failedLine={failed?.step === step.id ? failed.line : null}
        given={given[step.id]}
        onFailedLine={(line) =>
          setFailed(line === null ? null : { step: step.id, line })
        }
        onChange={(next) =>
          setSteps(draft.steps.map((s, j) => (j === i ? next : s)))
        }
        onChangePlugin={(pid) => changePlugin(i, pid)}
      />
    )
  }

  const selected =
    view === 'start' || view === 'setup'
      ? view
      : typeof view === 'object'
        ? view.step
        : null
  const at = typeof view === 'object' ? view.step : null
  const openStep = at !== null ? draft.steps[at] : undefined
  // The editor of what is open, beside the flow.
  const open =
    view === 'start' ? (
      startCard
    ) : view === 'setup' ? (
      environment
    ) : openStep && at !== null ? (
      <>
        {stepCard(at)}
        {openStep.run && onScripts && (
          <StepScripts
            content={content ?? ''}
            scripts={scripts ?? {}}
            onChange={onScripts}
            workflow={stem}
          />
        )}
      </>
    ) : null
  const openTitle =
    view === 'start'
      ? 'Starts'
      : view === 'setup'
        ? 'Set up'
        : openStep && at !== null
          ? `${at + 1} · ${stepTitle(openStep, plugins)}`
          : null
  const pipeline = (
    <div className="flex min-w-0 flex-col gap-4">
      <PipelineView
        draft={draft}
        kind={kind}
        plugins={plugins}
        flows={flows}
        needs={needsStep}
        startNeeds={!draft.schema || START_KEYS.some((k) => !!problems[k])}
        setupNeeds={!!problems.image}
        focus={focus}
        onFocus={setFocus}
        base={base}
        addAt={readOnly ? undefined : addAt}
        content={content ?? ''}
        scripts={scripts ?? {}}
        schemas={schemas}
        readOnly={readOnly}
        onMove={readOnly ? undefined : move}
        onRename={readOnly ? undefined : rename}
        onRemove={readOnly ? undefined : remove}
        highlight={highlight}
        result={result}
        selected={selected}
        onTest={test ? (step) => runTest(step) : undefined}
      />
      <PermissionsGlance permissions={draft.permissions} base={base} />
      {generalErrors}
    </div>
  )
  if (view === 'all') return everything()
  if (readOnly) return pipeline
  const label = (name: string) => {
    const t = schemas.find((x) => x.name === name)
    return t ? displayLabel(t.name, t.label) : name
  }
  // Testing is plainly apart from editing, so it is never taken for running.
  const testing = test && (
    <TestPane>
      <SampleBar
        base={base}
        content={content ?? ''}
        scripts={scripts ?? {}}
        canRun={test.canRun}
        labelOf={test.labelOf}
        onRun={() => runTest()}
      />
      <LiveLog step={openStep?.id} index={at ?? undefined} />
      <TestOutcome
        content={content ?? ''}
        scripts={scripts ?? {}}
        plugins={plugins}
        label={label}
        onAllow={gaps.length === 0 ? undefined : allowAll}
      />
      {openStep && at !== null && (
        <div className="space-y-2 border-t border-border pt-3">
          <h3 className="text-sm font-semibold">Step {at + 1}</h3>
          <RunThisStep
            step={openStep.id}
            index={at}
            content={content ?? ''}
            scripts={scripts ?? {}}
            plugins={plugins}
            onTest={(id) => runTest(id)}
          />
        </div>
      )}
    </TestPane>
  )
  const testOpen =
    test && paneMode.of === String(openKey) && paneMode.mode === 'test'
  // The flow on the left; what is open on the right, or the test when nothing
  // is (under the flow on a narrow screen).
  return (
    <SplitPane
      storageKey="workflow.builder.width"
      label="the step panel"
      initial={520}
      min={320}
      max={1000}
      main={
        <section aria-label="Flow" className="flex min-w-0 flex-col gap-2">
          {pipeline}
        </section>
      }
      side={
        <>
          {openTitle ? (
            <section
              ref={paneRef}
              aria-label={openTitle}
              className="flex min-w-0 flex-col rounded-lg border border-border bg-canvas"
            >
              <header className="flex flex-wrap items-center gap-2 border-b border-border px-3 py-2">
                <h2 className="min-w-0 flex-1 text-sm font-semibold [overflow-wrap:anywhere]">
                  {openTitle}
                </h2>
                {test && (
                  <SegmentedControl
                    size="sm"
                    label="Edit or test"
                    options={[
                      { value: 'edit', label: 'Edit' },
                      { value: 'test', label: 'Test' },
                    ]}
                    value={testOpen ? 'test' : 'edit'}
                    onChange={(mode) =>
                      setPaneMode({ of: String(openKey), mode })
                    }
                  />
                )}
                <Link
                  to={base}
                  aria-label="Close"
                  title="Close"
                  className="flex h-8 w-8 items-center justify-center rounded-md text-fg-muted hover:bg-canvas-subtle"
                >
                  <X size={16} />
                </Link>
              </header>
              <div className="flex min-w-0 flex-col gap-4 p-3">
                {testOpen ? testing : open}
              </div>
            </section>
          ) : (
            testing
          )}
        </>
      }
    />
  )
  function everything() {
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
              {stepCard(i)}
            </div>
          ))}
          <Arrow />
          {addAt(draft.steps.length)}
        </section>
        {environment}
        <ResourcesFields
          resources={draft.resources}
          onChange={(resources) => set({ resources })}
        />
        {permissions}
        {generalErrors}
      </div>
    )
  }
}
