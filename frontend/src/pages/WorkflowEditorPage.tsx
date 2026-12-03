import { useLeaveGuard } from '../hooks/useLeaveGuard'
import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import {
  useLocation,
  useNavigate,
  useParams,
  useSearchParams,
} from 'react-router'
import CodeMirror, {
  type EditorView,
  type ViewUpdate,
} from '@uiw/react-codemirror'
import { yaml } from '@codemirror/lang-yaml'
import {
  useSaveWorkflow,
  useSetWorkflowEnabled,
  useWorkflow,
  useWorkflows,
} from '../hooks/useWorkflows'
import { useSteps } from '../hooks/useSteps'
import { useSchemas } from '../hooks/useSchemas'
import { useCollections } from '../hooks/useCollections'
import { useCloseOrBack } from '../hooks/useCloseOrBack'
import {
  Button,
  CheckRow,
  Input,
  Page,
  SegmentedControl,
  TabNav,
  useTabParam,
  type PageMenuAction,
} from '../components/ui'
import { AutocompleteMenu } from '../components/workflows/YamlAutocomplete'
import {
  WorkflowBuilder,
  type BuilderView,
} from '../components/workflows/builder/WorkflowBuilder'
import { TemplatePicker } from '../components/workflows/builder/TemplatePicker'
import { StepScripts } from '../components/workflows/StepScripts'
import { WorkflowFilesProvider } from '../components/workflows/WorkflowFiles'
import {
  SampleBar,
  SampleChoice,
  SampleProvider,
  runKey,
} from '../components/workflows/Sample'
import { TestPane } from '../components/workflows/builder/TestPane'
import {
  WithProblems,
  WorkflowSettings,
  settingsProblemCount,
} from '../components/workflows/builder/WorkflowSettings'
import { displayLabel } from '../utils/naming'
import { saveScripts, runsOn, defaultToServer } from '../utils/stepScripts'
import { useFeatures } from '../hooks/useFeatures'
import { workflowsInLibrary } from '../utils/features'
import {
  getAutocompleteContext,
  getSuggestions,
  type ProjectNames,
  type Suggestion,
} from '../utils/workflowAutocomplete'
import {
  findStepLine,
  groupWorkflowValidationErrors,
  type WorkflowValidationIssue,
} from '../utils/workflowValidationErrors'
import {
  readDraft,
  stemFor,
  writeDraft,
  type WorkflowDraft,
} from '../utils/workflowModel'
import { checkDraft, placeIssues, type Problems } from '../utils/workflowChecks'
import { fieldsWithInherited } from '../utils/schemaFields'
import { WORKFLOW_TEMPLATES } from '../utils/workflowTemplates'
import { missingSettings } from '../utils/pluginSettings'
import type { StepInfo } from '../api/steps'
import { ApiError } from '../api/client'
import { useTheme } from '../hooks/useTheme'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { workflowsApi } from '../api/workflows'
import { errorMessage } from '../lib/errors'

type Mode = 'builder' | 'yaml'

/** What is still to choose before it can be saved, counted the way the
 * builder marks it. */
function unfinished(
  draft: WorkflowDraft,
  plugins: StepInfo[],
  problems: Problems,
): number {
  let n = draft.name.trim() ? 0 : 1
  if (!draft.schema) n++
  // Whatever else the checks find (a schedule, an image, no commands).
  n += Object.keys(problems).filter(
    (k) => k !== 'name' && k !== 'schema',
  ).length
  for (const step of draft.steps) {
    if (step.run !== undefined) continue
    const plugin = plugins.find((p) => p.id === step.plugin)
    if (!step.plugin) {
      n++
      continue
    }
    n += missingSettings(step, plugin).length
    n += (plugin?.inputs ?? []).filter(
      (i) => i.required && !step.inputs[i.name],
    ).length
  }
  return n
}

/** The YAML, with autocomplete of plugin ids, config keys, step outputs and the
 * collections, kinds, fields and parameters the workflow names. */
function YamlEditor({
  content,
  onChange,
  plugins,
  names,
  viewRef,
}: {
  content: string
  onChange: (value: string) => void
  plugins: StepInfo[]
  names: ProjectNames
  viewRef: React.RefObject<EditorView | null>
}) {
  const { resolved: theme } = useTheme()
  const [suggestions, setSuggestions] = useState<Suggestion[]>([])
  const [activeIndex, setActiveIndex] = useState(0)
  const [menuPos, setMenuPos] = useState({ top: 0, left: 0 })
  const acContextRef = useRef<{
    replaceFrom: number
    replaceTo: number
  } | null>(null)
  const editorWrapRef = useRef<HTMLDivElement>(null)
  // Suppresses the onUpdate-driven refresh for the dispatch applySuggestion
  // itself issues, so accepting a suggestion doesn't immediately reopen the menu.
  const applyingSuggestionRef = useRef(false)

  const refreshSuggestions = useCallback(
    (text: string, cursor: number) => {
      const ctx = getAutocompleteContext(text, cursor)
      const matches = ctx ? getSuggestions(ctx, plugins, text, names) : []
      if (!ctx || matches.length === 0) {
        acContextRef.current = null
        setSuggestions([])
        return
      }
      acContextRef.current = ctx
      setSuggestions(matches)
      setActiveIndex(0)
      const view = viewRef.current
      const wrap = editorWrapRef.current
      const coords = view?.coordsAtPos(cursor)
      if (coords && wrap) {
        const wrapRect = wrap.getBoundingClientRect()
        setMenuPos({
          top: coords.bottom - wrapRect.top,
          left: coords.left - wrapRect.left,
        })
      }
    },
    [plugins, names, viewRef],
  )

  const applySuggestion = useCallback(
    (index: number) => {
      const ctx = acContextRef.current
      const chosen = suggestions[index]
      const view = viewRef.current
      if (!ctx || !chosen || !view) return
      const newCursor = ctx.replaceFrom + chosen.insertText.length
      applyingSuggestionRef.current = true
      view.dispatch({
        changes: {
          from: ctx.replaceFrom,
          to: ctx.replaceTo,
          insert: chosen.insertText,
        },
        selection: { anchor: newCursor },
      })
      acContextRef.current = null
      setSuggestions([])
      view.focus()
    },
    [suggestions, viewRef],
  )

  const handleUpdate = useCallback(
    (update: ViewUpdate) => {
      viewRef.current = update.view
      if (applyingSuggestionRef.current) {
        applyingSuggestionRef.current = false
        return
      }
      if (!update.docChanged && !update.selectionSet) return
      refreshSuggestions(
        update.state.doc.toString(),
        update.state.selection.main.head,
      )
    },
    [refreshSuggestions, viewRef],
  )

  // Intercepted in the capture phase so the keys never reach CodeMirror's
  // own keymap (e.g. Tab-to-indent) while the suggestion menu is open.
  const handleKeyDownCapture = useCallback(
    (e: React.KeyboardEvent) => {
      if (suggestions.length === 0) return
      const stop = () => {
        e.preventDefault()
        e.stopPropagation()
      }
      if (e.key === 'ArrowDown') {
        stop()
        setActiveIndex((i) => (i + 1) % suggestions.length)
      } else if (e.key === 'ArrowUp') {
        stop()
        setActiveIndex((i) => (i - 1 + suggestions.length) % suggestions.length)
      } else if (e.key === 'Enter' || e.key === 'Tab') {
        stop()
        applySuggestion(activeIndex)
      } else if (e.key === 'Escape') {
        stop()
        setSuggestions([])
      }
    },
    [suggestions, activeIndex, applySuggestion],
  )

  return (
    <div
      ref={editorWrapRef}
      onKeyDownCapture={handleKeyDownCapture}
      className="relative h-[65vh] min-h-0 overflow-auto rounded-md border border-border bg-canvas-subtle focus-within:border-accent focus-within:ring-1 focus-within:ring-accent"
    >
      <CodeMirror
        value={content}
        theme={theme}
        onChange={onChange}
        onUpdate={handleUpdate}
        onCreateEditor={(view) => {
          viewRef.current = view
        }}
        onBlur={() => setSuggestions([])}
        extensions={[yaml()]}
        basicSetup={{ tabSize: 2 }}
        indentWithTab
        height="100%"
        className="h-full text-xs"
        style={{ height: '100%' }}
      />
      <AutocompleteMenu
        suggestions={suggestions}
        activeIndex={activeIndex}
        position={menuPos}
        onSelect={applySuggestion}
      />
    </div>
  )
}

/** What the page of a workflow that is here adds around its steps. */
export interface WorkflowShell {
  /** Facts under the title (stopped, how it stands with the library). */
  meta?: ReactNode
  /** What the host adds beside Save. */
  actions?: ReactNode
  /** How the saved workflow stands, for the on/off switch while the text on
   * screen can't be read as steps. */
  saved?: { enabled: boolean; starts: boolean; title?: string }
  secondary: PageMenuAction[]
  runs: ReactNode
  /** What the page adds to the Settings pages (sharing, who may run it). */
  settings?: { general?: ReactNode; access?: ReactNode }
  /** Its versions, on a host. Nothing: no History tab. */
  history?: ReactNode
}

const TABS = [
  { id: 'steps', label: 'Steps' },
  { id: 'runs', label: 'Runs' },
  { id: 'history', label: 'History' },
  { id: 'settings', label: 'Settings' },
] as const

interface WorkflowEditorPageProps {
  isNew?: boolean
  shell?: WorkflowShell
}

export default function WorkflowEditorPage({
  isNew = false,
  shell,
}: WorkflowEditorPageProps) {
  const [tab, setTab, tabHref] = useTabParam<(typeof TABS)[number]['id']>(
    TABS,
    'steps',
  )
  const { stem: routeStem } = useParams<{ stem: string }>()
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const initialStem = isNew ? '' : (routeStem ?? '')
  const stemId = useId()
  const [stemEdited, setStemEdited] = useState<string | null>(null)
  const [content, setContent] = useState<string | null>(null)
  const [mode, setMode] = useState<Mode>('builder')
  const [issues, setIssues] = useState<WorkflowValidationIssue[] | null>(null)
  const [showMissing, setShowMissing] = useState(false)
  // The step just added is marked on the pipeline for a moment.
  const [added, setAdded] = useState<string | null>(null)
  const viewRef = useRef<EditorView | null>(null)
  const closeOrBack = useCloseOrBack('/workflows')
  // The flow is the page; what starts it, its set up and each step open
  // beside it (`<base>/start`, `<base>/setup`, `<base>/steps/<n>`), and the
  // draft is held here so edits survive moving between them.
  const { pathname } = useLocation()
  const stepAt = /\/steps\/(\d+)$/.exec(pathname)
  const choosing = pathname.endsWith('/sample')
  const view: BuilderView = pathname.endsWith('/start')
    ? 'start'
    : pathname.endsWith('/setup')
      ? 'setup'
      : stepAt
        ? { step: Number(stepAt[1]) - 1 }
        : 'pipeline'

  const { data: plugins = [] } = useSteps()
  const { data: schemas = [] } = useSchemas()
  const { data: collections = [] } = useCollections()
  const names = useMemo<ProjectNames>(
    () => ({
      collections: collections.filter((c) => !c.deleted_at),
      schemas: schemas
        .filter((s) => !s.deleted_at)
        .map((s) => ({
          name: s.name,
          fields: s.fields.map((f) => ({ name: f.name, type: f.type })),
        })),
    }),
    [collections, schemas],
  )
  const { data: existing = [] } = useWorkflows()
  const { data: detail, isLoading } = useWorkflow(isNew ? '' : initialStem)
  const save = useSaveWorkflow()
  const setEnabled = useSetWorkflowEnabled()
  // The version the switch's own save made: Save builds on it, even before
  // the workflow is asked for again.
  const [switchedVersion, setSwitchedVersion] = useState<number | null>(null)
  const inLibrary = workflowsInLibrary(useFeatures())
  const [scripts, setScripts] = useState<Record<string, string>>({})

  const template = WORKFLOW_TEMPLATES.find(
    (t) => t.id === params.get('template'),
  )
  // What is saved, to tell whether anything has changed since.
  const [saved, setSaved] = useState<{
    content: string
    scripts: Record<string, string>
  } | null>(null)
  const savedKey = saved ? runKey(saved.content, saved.scripts) : null
  // Leaving asks first while something is unsaved (a made-up record is not).
  const leaveQuestion = useLeaveGuard(
    content !== null && runKey(content, scripts) !== savedKey,
    isNew ? '/workflows/new' : `/workflows/${encodeURIComponent(initialStem)}`,
  )
  if (!isNew && detail && content === null) {
    setContent(detail.content)
    setSaved({ content: detail.content, scripts: {} })
  }
  if (isNew && template && content === null) {
    setContent(template.build(params.get('schema') ?? ''))
  }

  const read = useMemo(() => readDraft(content ?? ''), [content])
  // One civex can't read (an older format): fixed as text, never run, until saved.
  const cantRead = isNew ? null : (detail?.cant_read ?? null)
  const draft = read.ok && !cantRead ? read.draft : null
  // The builder shows only what it can read; otherwise the YAML is the way.
  const effectiveMode: Mode = draft ? mode : 'yaml'

  // A new workflow is saved under a name made from its own, never over another.
  const stem = useMemo(() => {
    if (!isNew) return initialStem
    if (stemEdited !== null) return stemEdited
    const base = stemFor(draft?.name ?? '')
    const taken = new Set(existing.map((w) => w.stem))
    if (!taken.has(base)) return base
    for (let n = 2; ; n++) if (!taken.has(`${base}-${n}`)) return `${base}-${n}`
  }, [isNew, initialStem, stemEdited, draft?.name, existing])

  // Files typed for a new workflow follow its name as it is made: they are
  // kept under `steps/<stem>/` and saved when the workflow is.
  const [scriptStem, setScriptStem] = useState('')
  if (isNew && stem && scriptStem !== stem) {
    setScriptStem(stem)
    const folder = `steps/${stem}/`
    setScripts((prev) =>
      Object.fromEntries(
        Object.entries(prev).map(([p, t]) => [
          p.startsWith(folder) ? p : folder + p.split('/').slice(2).join('/'),
          t,
        ]),
      ),
    )
  }

  function setDraft(next: WorkflowDraft) {
    setIssues(null)
    setContent((prev) => writeDraft(prev ?? '', next))
  }

  const fileFields = useMemo(() => {
    const schema = schemas.find((s) => s.name === draft?.schema)
    return schema
      ? fieldsWithInherited(schema, schemas, false)
          .filter((f) => f.dtype === 'file' || f.dtype === 'file_list')
          .map((f) => f.name)
      : null
  }, [schemas, draft?.schema])
  const checked = useMemo(
    () => (draft ? checkDraft(draft, fileFields) : {}),
    [draft, fileFields],
  )
  const placed = useMemo(() => placeIssues(issues), [issues])
  // What civex said on a save comes beside its field too, until it is edited.
  const problems: Problems = { ...checked, ...placed.fields }
  const errors = placed.rest
  const toFinish = draft ? unfinished(draft, plugins, checked) : 0

  async function handleSave() {
    if (!stem.trim() || content === null) return
    if (draft && toFinish > 0) {
      setShowMissing(true)
      return
    }
    setIssues(null)
    try {
      await saveScripts(scripts)
      // A workflow made on a host runs there, unless it says otherwise.
      const toSave = isNew && inLibrary ? defaultToServer(content) : content
      const saved = await save.mutateAsync({
        stem: stem.trim(),
        content: toSave,
        baseVersion: isNew
          ? undefined
          : Math.max(detail?.version ?? 0, switchedVersion ?? 0) ||
            detail?.version,
      })
      if (isNew)
        navigate(`/workflows/${encodeURIComponent(saved.stem)}`, {
          replace: true,
        })
      else setSaved({ content, scripts })
    } catch (err) {
      // Contract violations (CIVEX-109) arrive as structured per-step
      // issues; anything else (bad stem, unparseable YAML) is a plain
      // string -- shown as a single general issue.
      if (err instanceof ApiError && Array.isArray(err.detail)) {
        setIssues(err.detail as WorkflowValidationIssue[])
      } else {
        setIssues([
          {
            step: null,
            message: err instanceof Error ? err.message : 'Save failed',
          },
        ])
      }
    }
  }

  // In YAML, a step's problem can be clicked to select its `id:` line.
  function jumpToStep(stepId: string) {
    const view = viewRef.current
    if (!view || content === null) return
    const lineNumber = findStepLine(content, stepId)
    if (lineNumber === null) return
    const line = view.state.doc.line(lineNumber)
    view.dispatch({
      selection: { anchor: line.from, head: line.to },
      scrollIntoView: true,
    })
    view.focus()
  }

  const name = detail?.name ?? initialStem
  const base = isNew
    ? '/workflows/new'
    : `/workflows/${encodeURIComponent(initialStem)}`
  const sub = choosing ? 'Sample' : null
  const breadcrumbs = [
    { label: 'Workflows', to: '/workflows' },
    ...(isNew
      ? [{ label: 'New workflow', ...(sub ? { to: base } : {}) }]
      : [{ label: name, ...(sub ? { to: base } : {}) }]),
    ...(sub ? [{ label: sub }] : []),
  ]
  // The pipeline stays on screen while its start or a step is edited beside it.
  const pipeline = !choosing
  useEffect(() => {
    if (!pipeline || added === null) return
    const t = setTimeout(() => setAdded(null), 2500)
    return () => clearTimeout(t)
  }, [pipeline, added])

  // Only before anything is chosen: the builder's own links (a step, Add
  // step, the sample) leave the query, and must not bring the picker back.
  if (isNew && !template && content === null) {
    return (
      <Page
        breadcrumbs={breadcrumbs}
        title="New workflow"
        info="Pick a starting point. Every choice opens the same builder, where anything can be changed."
      >
        <TemplatePicker
          onPick={(t) =>
            setParams(
              (p) => {
                const next = new URLSearchParams(p)
                next.set('template', t.id)
                return next
              },
              { replace: true },
            )
          }
        />
      </Page>
    )
  }

  const own = schemas.find((x) => x.name === draft?.schema)
  const kind = own ? displayLabel(own.name, own.label) : 'record'
  const labelOf = (f: string) =>
    displayLabel(f, own?.fields.find((x) => x.name === f)?.label)
  // Save and Discard appear once something has changed.
  const dirty =
    isNew || (content !== null && runKey(content, scripts) !== savedKey)
  const discard = () => {
    if (isNew) return closeOrBack()
    setIssues(null)
    setShowMissing(false)
    setScripts({})
    setContent(detail?.content ?? null)
    setSaved({ content: detail?.content ?? '', scripts: {} })
  }
  // On or off: whether it starts by itself. The server's switch rewrites
  // only the saved file's `enabled:` line, so it is used at once, even with
  // changes open (turning a workflow off must never wait on finishing an
  // edit); the same answer is carried into the text on screen, so the next
  // Save keeps it instead of putting the old one back.
  const starts = draft
    ? draft.onCreated || draft.onUpdated || !!draft.schedule || !!draft.after
    : (shell?.saved?.starts ?? false)
  const on = draft ? draft.enabled : (shell?.saved?.enabled ?? true)
  // Unreadable text can't carry the answer: it waits for Save or Discard.
  const switchBlocked = dirty && !draft && !isNew
  function turn(next: boolean) {
    if (isNew || !shell) {
      if (draft) setDraft({ ...draft, enabled: next })
      return
    }
    const before = saved?.content ?? null
    setEnabled.mutate(
      { stem: initialStem, enabled: next },
      {
        onSuccess: (fresh) => {
          if (fresh.version != null) setSwitchedVersion(fresh.version)
          setContent((prev) => {
            if (prev === null || prev === before) return fresh.content
            const r = readDraft(prev)
            return r.ok ? writeDraft(prev, { ...r.draft, enabled: next }) : prev
          })
          setSaved((prev) => ({
            content: fresh.content,
            scripts: prev?.scripts ?? {},
          }))
        },
      },
    )
  }
  const switchTitle = switchBlocked
    ? 'Save or discard your changes first'
    : shell?.saved?.title
  const onOffButton = starts && !isNew && shell && (
    <Button
      aria-pressed={on}
      title={switchTitle}
      disabled={setEnabled.isPending || switchBlocked}
      onClick={() => turn(!on)}
    >
      {on ? 'On · Turn off' : 'Off · Turn on'}
    </Button>
  )
  const onOffRow = starts ? (
    <CheckRow
      checked={on}
      disabled={setEnabled.isPending || switchBlocked}
      onChange={turn}
      title="Starts by itself"
      description={
        switchBlocked
          ? switchTitle
          : on
            ? undefined
            : 'Off: it runs only when started by hand.'
      }
    />
  ) : (
    <p className="text-sm text-fg-muted">
      It starts only when you start it. Choose what else starts it under Steps.
    </p>
  )
  const settingsProblems = draft ? settingsProblemCount(problems) : 0
  const hasSettings = !!draft || !!shell?.settings || starts
  const onSteps = tab === 'steps' || !pipeline
  const secondary: PageMenuAction[] = [
    ...(shell && draft
      ? [
          {
            label: effectiveMode === 'yaml' ? 'See as steps' : 'See as text',
            onClick: () => {
              setTab('steps')
              setMode(effectiveMode === 'yaml' ? 'builder' : 'yaml')
            },
          },
        ]
      : []),
    ...(shell?.secondary ?? []),
  ]

  return (
    <SampleProvider
      stem={isNew ? '' : initialStem}
      schema={draft?.schema ?? ''}
      kind={kind}
      needs={draft?.onUpdated ? draft.watchFields : []}
      asks={(draft?.steps ?? [])
        .filter(
          (x) =>
            x.plugin.startsWith('civex.files') &&
            (x.config.source ?? 'run') === 'run',
        )
        .map((x) => ({
          name: x.id,
          label: typeof x.config.label === 'string' ? x.config.label : x.id,
        }))
        .concat(
          (draft?.inputs ?? [])
            .filter((i) => i.type === 'files')
            .map((i) => ({ name: i.key, label: i.label || i.key })),
        )}
      values={(draft?.inputs ?? [])
        .filter((i) => i.type === 'value')
        .map((i) => ({
          name: i.key,
          label: i.label || i.key,
          default: i.default ?? null,
        }))}
    >
      <WorkflowFilesProvider workflow={stem || undefined} scripts={scripts}>
        <Page
          breadcrumbs={breadcrumbs}
          title={isNew ? 'New workflow' : name}
          meta={shell?.meta}
          secondaryActions={secondary}
          tabs={
            pipeline && (shell || hasSettings) ? (
              <TabNav
                label="Workflow"
                tabs={TABS.filter(
                  (t) =>
                    (t.id !== 'runs' || shell) &&
                    (t.id !== 'settings' || hasSettings) &&
                    (t.id !== 'history' || shell?.history),
                ).map((t) =>
                  t.id === 'settings' && settingsProblems > 0
                    ? {
                        ...t,
                        label: (
                          <WithProblems count={settingsProblems}>
                            {t.label}
                          </WithProblems>
                        ),
                      }
                    : t,
                )}
                value={tab}
                onChange={setTab}
                hrefFor={tabHref}
              />
            ) : undefined
          }
          action={
            <div className="flex items-center gap-2">
              {showMissing && toFinish > 0 && (
                <span className="text-sm text-danger">
                  {toFinish} thing{toFinish === 1 ? '' : 's'} to choose
                </span>
              )}
              {pipeline && shell?.actions}
              {onOffButton}
              {dirty && (
                <>
                  <Button onClick={discard}>
                    {isNew ? 'Cancel' : 'Discard'}
                  </Button>
                  <Button
                    variant="primary"
                    onClick={handleSave}
                    disabled={save.isPending || !stem.trim()}
                  >
                    {save.isPending ? 'Saving…' : 'Save'}
                  </Button>
                </>
              )}
            </div>
          }
        >
          {shell && pipeline && tab === 'runs' && shell.runs}
          {pipeline && tab === 'settings' && hasSettings && (
            <WorkflowSettings
              draft={draft}
              onChange={setDraft}
              schemas={schemas}
              collections={collections}
              problems={problems}
              onOff={onOffRow}
              extras={shell?.settings}
            />
          )}
          {shell && pipeline && tab === 'history' && shell.history}
          {shell && detail && (
            <NewerVersion
              stem={initialStem}
              detail={detail}
              onSee={() => setTab('history')}
            />
          )}
          {!onSteps ? null : isLoading ? (
            <p className="text-sm text-fg-muted">Loading…</p>
          ) : (
            <div className="grid items-start gap-4">
              {!choosing && !(effectiveMode === 'builder' && draft) && (
                <TestPane>
                  <SampleBar base={base} labelOf={labelOf} />
                </TestPane>
              )}
              {choosing && (
                <TestPane>
                  <SampleChoice onDone={() => navigate(base)} />
                </TestPane>
              )}
              <div
                className={`flex min-w-0 flex-col gap-3 ${choosing ? 'hidden' : ''}`}
              >
                <div
                  className={`flex flex-wrap items-center justify-between gap-2 ${pipeline && isNew ? '' : 'hidden'}`}
                >
                  <SegmentedControl
                    label="Edit as"
                    value={effectiveMode}
                    onChange={(m) => setMode(m)}
                    options={[
                      { value: 'builder', label: 'Builder' },
                      { value: 'yaml', label: 'YAML' },
                    ]}
                  />
                </div>
                {cantRead && (
                  <p
                    role="alert"
                    className="rounded-md border border-danger-subtle-border bg-danger-subtle p-3 text-sm"
                  >
                    Can't be read: {cantRead}. Fix it here and save; it doesn't
                    run until then.
                  </p>
                )}
                {!read.ok && !cantRead && (
                  <p className="rounded-md border border-attention-muted bg-attention-subtle p-3 text-sm">
                    The builder can’t show this workflow ({read.problem}). Fix
                    it in the YAML and the builder comes back.
                  </p>
                )}
                {effectiveMode === 'builder' && draft ? (
                  <WorkflowBuilder
                    draft={draft}
                    onChange={setDraft}
                    plugins={plugins}
                    schemas={schemas}
                    collections={collections}
                    errors={errors}
                    problems={problems}
                    showMissing={showMissing}
                    stem={isNew ? undefined : stem}
                    content={content ?? ''}
                    scripts={scripts}
                    view={view}
                    base={base}
                    highlight={added}
                    onAdded={(id, at) => {
                      setAdded(id)
                      navigate(`${base}/steps/${at + 1}`, {
                        state: { focus: true },
                      })
                    }}
                    onScripts={setScripts}
                    onLeave={() => navigate(base)}
                    {...(pipeline
                      ? { test: { canRun: toFinish === 0, labelOf } }
                      : {})}
                  />
                ) : (
                  <>
                    {isNew && (
                      <div className="flex max-w-sm items-center gap-1">
                        <label
                          htmlFor={stemId}
                          className="text-xs font-medium text-fg-muted"
                        >
                          File name
                        </label>
                        <Input
                          id={stemId}
                          size="sm"
                          value={stem}
                          onChange={(e) =>
                            setStemEdited(
                              e.target.value.replace(/[^a-zA-Z0-9_-]/g, ''),
                            )
                          }
                          className="flex-1 font-mono"
                        />
                        <span className="text-sm text-fg-muted">.yaml</span>
                      </div>
                    )}
                    <YamlEditor
                      content={content ?? ''}
                      onChange={(text) => {
                        setIssues(null)
                        setContent(text)
                      }}
                      plugins={plugins}
                      names={names}
                      viewRef={viewRef}
                    />
                    {inLibrary &&
                      runsOn(content ?? '') === 'device' &&
                      !isNew && (
                        <p className="text-sm text-attention">
                          This workflow runs on a device, so it won’t run here.
                          Add runs_on: server to the YAML.
                        </p>
                      )}
                    <StepScripts
                      content={content ?? ''}
                      scripts={scripts}
                      onChange={setScripts}
                      workflow={isNew ? undefined : stem}
                    />
                    {issues && (
                      <div className="max-h-40 space-y-2 overflow-auto rounded-md border border-danger-subtle-border bg-danger-subtle p-2 text-xs">
                        {groupWorkflowValidationErrors(issues).map(
                          ({ step, messages }) => (
                            <div key={step ?? '__general__'}>
                              {step ? (
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  className="font-mono font-semibold text-danger"
                                  onClick={() => jumpToStep(step)}
                                >
                                  Step '{step}'
                                </Button>
                              ) : (
                                <span className="font-semibold text-danger">
                                  General
                                </span>
                              )}
                              <ul className="list-inside list-disc text-danger">
                                {messages.map((m, i) => (
                                  <li key={i} className="whitespace-pre-wrap">
                                    {m}
                                  </li>
                                ))}
                              </ul>
                            </div>
                          ),
                        )}
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          )}
        </Page>
      </WorkflowFilesProvider>
      {leaveQuestion}
    </SampleProvider>
  )
}

/** A newer version waits (published from a computer): use it, or see what
 * changed first. */
function NewerVersion({
  stem,
  detail,
  onSee,
}: {
  stem: string
  detail: { version?: number | null; newest_version?: number | null }
  onSee: () => void
}) {
  const qc = useQueryClient()
  const use = useMutation({
    mutationFn: (v: number) => workflowsApi.use(stem, v),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['workflows'] }),
  })
  const newest = detail.newest_version
  if (!newest || newest === detail.version) return null
  return (
    <p className="mb-3 flex flex-wrap items-center gap-x-2 rounded-md border border-border bg-canvas-subtle px-3 py-2 text-sm">
      <span>Version {newest} available</span>
      <Button
        size="sm"
        variant="link"
        disabled={use.isPending}
        onClick={() => use.mutate(newest)}
      >
        Update
      </Button>
      <Button size="sm" variant="link" onClick={onSee}>
        See changes
      </Button>
      {use.error && (
        <span className="text-danger">{errorMessage(use.error)}</span>
      )}
    </p>
  )
}
