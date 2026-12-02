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
  IconButton,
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
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { workflowsApi } from '../../../api/workflows'
import { StepCard } from './StepCard'
import { Arrow, Loop, PipelineView } from './PipelineView'
import { StepScripts } from '../StepScripts'
import { SampleBar, useSample } from '../Sample'
import { useWorkflowFiles } from '../WorkflowFiles'
import { failedPlace } from '../../../utils/editorLanguages'
import { RunThisStep, failedLine } from '../editor/RunThisStep'
import { LiveLog, TestOutcome, TestPane } from './TestPane'
import { Link, useNavigate } from 'react-router'
import { StartCard } from './StartCard'
import { MayChangeSection } from './MayChangeSection'
import { NetworkField } from '../editor/NetworkField'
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
  /** What to show: the pipeline (default), the Start page or one step's page
   * (`step`, from 0). `'all'` is the whole form on one page. */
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
  test,
}: Props) {
  const sample = useSample()
  const { files: openFiles, setFailure } = useWorkflowFiles()
  // The line of a commands step the last test failed on, by step.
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
   * results a commands step left without declaring them, the line it failed
   * on, and the file an error names. */
  const runTest = (step?: string) =>
    void sample.run(content ?? '', scripts ?? {}, step).then((data) => {
      const result = data?.trials[0]?.result
      if (!result) return
      const adopt: Record<string, string[]> = {}
      for (const ex of result.steps) {
        const left = ex.outputs?.undeclared
        if (!Array.isArray(left)) continue
        adopt[ex.step_id] = (left as { name: string; adoptable?: boolean }[])
          .filter((u) => u?.adoptable)
          .map((u) => u.name)
      }
      const now = latest.current
      const grown = now.steps.map((s) => {
        const add = (adopt[s.id] ?? []).filter(
          (k) => s.run && !s.run.outputs.includes(k),
        )
        return add.length && s.run
          ? { ...s, run: { ...s.run, outputs: [...s.run.outputs, ...add] } }
          : s
      })
      if (grown.some((s, i) => s !== now.steps[i]))
        onChange({ ...now, steps: grown })
      const bad = result.steps.find((x) => x.status === 'failed')
      const line = failedLine(result)
      setFailed(bad && line !== null ? { step: bad.step_id, line } : null)
      const logs = result.steps
        .flatMap((x) => (x.outputs?.log as string[] | undefined) ?? [])
        .join('\n')
      setFailure(
        result.error
          ? failedPlace(`${result.error.message}\n${logs}`, openFiles)
          : null,
      )
    })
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

  // The open step is named by its place: it follows the step when that moves.
  const navigate = useNavigate()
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
      // Its code file runs in its language's environment: nobody has to
      // choose one to get started.
      step = {
        id: newStepId('run', taken),
        plugin: '',
        config: {},
        inputs: {},
        condition: '',
        run: { command: '', image: '', setup: [], files: [], outputs: [] },
      }
    } else if (pick.kind === 'folder') {
      const f = folders.find((x) => x.path === pick.path)
      step = {
        id: newStepId(f?.name || pick.path, taken),
        plugin: '',
        config: {},
        inputs: {},
        condition: '',
        uses: `./${pick.path}`,
        with: {},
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
    setSteps(steps)
    onAdded?.(step.id, at)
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
  /** Where a step can be added (`at`, from 0): a "+" that opens the
   * chooser in place. The last place is the "Add a step" button. */
  const addAt = (at: number) =>
    chooserAt === at ? (
      <StepChooser
        plugins={plugins}
        folders={folders}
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
  const mayChange = (
    <MayChangeSection
      rules={draft.mayChange}
      review={draft.review}
      schemas={schemas}
      collections={collections}
      wanted={sample.last?.result.wanted ?? null}
      readOnly={readOnly}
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
        failedLine={failed?.step === step.id ? failed.line : null}
        onFailedLine={(line) =>
          setFailed(line === null ? null : { step: step.id, line })
        }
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
      />
    )
  }

  const selected =
    view === 'start' ? 'start' : typeof view === 'object' ? view.step : null
  const at = typeof view === 'object' ? view.step : null
  const openStep = at !== null ? draft.steps[at] : undefined
  // What is being edited opens inside its own card, at the column's width.
  const open =
    view === 'start' ? (
      <>
        {about}
        {startCard}
        {mayChange}
        {moreOptions}
      </>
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
  const pipeline = (
    <div className="flex min-w-0 flex-col gap-4">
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
        open={open}
        onTest={test ? (step) => runTest(step) : undefined}
      />
      {generalErrors}
    </div>
  )
  if (view === 'all') return everything()
  if (!test || readOnly) return pipeline
  // Build on the left, Test on the right (under Build on a narrow screen):
  // plainly two things, so testing is never taken for running.
  const label = (name: string) => {
    const t = schemas.find((x) => x.name === name)
    return t ? displayLabel(t.name, t.label) : name
  }
  return (
    <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-[minmax(0,3fr)_minmax(20rem,2fr)]">
      <section aria-label="Build" className="flex min-w-0 flex-col gap-2">
        <h2 className="text-sm font-semibold">Build</h2>
        {pipeline}
      </section>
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
    </div>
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
              <Loop label={loopOf(step)}>{stepCard(i)}</Loop>
            </div>
          ))}
          <Arrow />
          {addAt(draft.steps.length)}
        </section>
        {mayChange}
        {moreOptions}
        {generalErrors}
      </div>
    )
  }
}
