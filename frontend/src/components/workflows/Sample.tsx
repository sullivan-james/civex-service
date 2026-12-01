import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError, stepProblems } from '../../api/client'
import { recordsApi } from '../../api/records'
import { fileAccessApi } from '../../api/fileAccess'
import { downloadReport, refreshPlaces } from '../files/fileFlows'
import {
  storeForTest,
  type LiveStep,
  type MadeUpRecord,
  type StepExecution,
  type TrialLive,
  type TrialStage,
  type TrialMany,
  type TrialRecordChange,
  type TrialResult,
  type FileNotHere,
} from '../../api/workflows'
import type { FileRef } from '../../api/files'
import { isPendingFile, splitPendingFiles } from '../records/pendingFiles'
import { MADE_UP_PARENT, MadeUpForm, type MadeUpDraft } from './MadeUpForm'
import { RecordsExplorer } from '../explorer/RecordsExplorer'
import { useRecord } from '../../hooks/useRecords'
import { useFeatures } from '../../hooks/useFeatures'
import { useStepTrial } from '../../hooks/useWorkflows'
import { triesOnHost } from '../../utils/features'
import { Button } from '../ui'
import { Menu, type MenuItem } from '../ui/Menu'
import { ChevronDown, Play } from '../ui/icons'

/** What one step did the last time it ran on the sample. */
export interface StepRan {
  exec: StepExecution
  /** The workflow text it ran as: a different one now means out of date. */
  key: string
  at: number
}

interface Recent {
  id: string
  name: string
}

interface Value {
  /** The real record every Run uses: the one chosen, else the newest that has
   * what the workflow starts on. Null while none is known, and while a
   * made-up record is used instead (it is no record anywhere else). */
  id: string | null
  /** Whether there is something to test on: a real record or a made-up one. */
  canTest: boolean
  /** The record chosen by the person (null: the newest one is used). */
  chosen: string | null
  set: (id: string | null, name?: string | null) => void
  /** A record made up to test on instead of a real one; kept while the page
   * is open, never saved. */
  madeUp: MadeUpDraft | null
  setMadeUp: (draft: MadeUpDraft) => void
  recent: Recent[]
  schema: string
  kind: string
  /** The fields the workflow starts on, which the sample should hold. */
  needs: string[]
  /** The files the workflow is started with, by input name and its label. */
  asks: { name: string; label: string }[]
  /** The files chosen for each, kept while the page is open. */
  files: Record<string, File[]>
  setFiles: (name: string, files: File[]) => void
  /** The values the workflow asks for when it is started, with their
   * defaults. */
  values: AskedValue[]
  /** What is typed for each value (blank: its default). */
  given: Record<string, string>
  setGiven: (name: string, value: string) => void
  /** Whether Run goes to a host, which takes files stored first. */
  onHost: boolean
  /** Each step's last result for this sample, by step id. */
  steps: Record<string, StepRan>
  /** What the last whole run would change. */
  changes: { key: string; list: TrialRecordChange[] } | null
  /** The last test's whole answer: of one step (`step`), or of every step
   * (`step` null). */
  last: { key: string; step: string | null; result: TrialResult } | null
  /** The step being run now (`all` when every step runs in one go), or null. */
  running: string | null
  /** The steps waiting for the one running, in order. */
  queued: string[]
  /** When the step running now started. */
  since: number | null
  /** While a test runs: where each of its steps is, by step id. */
  live: Record<string, LiveSeen>
  /** Where the host's test waits before its steps say anything. */
  stage: TrialStage | null
  /** Why the last run could not happen. */
  problem: string | null
  /** Files the last test needs that are only on the server: it didn't run. */
  away: FileNotHere[]
  /** Whether those are being downloaded now. */
  fetching: boolean
  /** Download them (the person chose to), then test again as before. */
  fetchAndRun: () => Promise<void>
  /** What has to be fixed in a step before anything can run, by step id. */
  toFix: Record<string, string>
  /** When anything last ran. */
  at: number | null
  run: (
    content: string,
    scripts: Record<string, string>,
    step?: string,
    /** For a run of every step: their ids, in order. */
    order?: string[],
  ) => Promise<TrialMany | null>
}

/** A step of a running test as this page saw it: `since` is this page's
 * clock when it entered its state (preparing or running), for its timer. */
export interface LiveSeen extends LiveStep {
  since: number | null
}

/** Where each step is now, from what the test said: a step keeps its timer
 * while it stays in the same state. */
export function seenLive(
  prev: Record<string, LiveSeen>,
  live: TrialLive,
  now: number,
): Record<string, LiveSeen> {
  const out: Record<string, LiveSeen> = {}
  for (const step of live.steps) {
    const was = prev[step.id]
    const going = step.state === 'preparing' || step.state === 'running'
    out[step.id] = {
      ...step,
      since: !going ? null : was?.state === step.state ? was.since : now,
    }
  }
  return out
}

/** A value a workflow asks for when it is started. */
export interface AskedValue {
  name: string
  label: string
  default: unknown
}

/** What is typed for each value, as the workflow takes it: a number where its
 * default is one, yes/no where its default is; blank ones left out. */
export function typedValues(
  asked: AskedValue[],
  given: Record<string, string>,
): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const a of asked) {
    const raw = (given[a.name] ?? '').trim()
    if (!raw) continue
    if (typeof a.default === 'number' && Number.isFinite(Number(raw)))
      out[a.name] = Number(raw)
    else if (typeof a.default === 'boolean' && /^(true|false)$/i.test(raw))
      out[a.name] = raw.toLowerCase() === 'true'
    else out[a.name] = raw
  }
  return out
}

const Ctx = createContext<Value>({
  id: null,
  canTest: false,
  chosen: null,
  set: () => {},
  madeUp: null,
  setMadeUp: () => {},
  recent: [],
  schema: '',
  kind: 'record',
  needs: [],
  asks: [],
  files: {},
  setFiles: () => {},
  values: [],
  given: {},
  setGiven: () => {},
  onHost: false,
  steps: {},
  changes: null,
  last: null,
  running: null,
  queued: [],
  since: null,
  live: {},
  stage: null,
  problem: null,
  away: [],
  fetching: false,
  fetchAndRun: async () => {},
  toFix: {},
  at: null,
  run: async () => null,
})

/** The one sample the workflow is tested on, and what Run last gave for it. */
export const useSample = () => useContext(Ctx)

/** What a run is compared with to tell whether it is out of date. */
export const runKey = (content: string, scripts: Record<string, string>) =>
  JSON.stringify([content, scripts])

const store = (stem: string) => `civex.workflow.sample.${stem}`

function remembered(stem: string): { id: string | null; recent: Recent[] } {
  if (!stem) return { id: null, recent: [] }
  try {
    const v = JSON.parse(localStorage.getItem(store(stem)) ?? 'null') as {
      id?: string | null
      recent?: Recent[]
    } | null
    return { id: v?.id ?? null, recent: v?.recent ?? [] }
  } catch {
    return { id: null, recent: [] }
  }
}

/** The newest record of the kind that holds every field the workflow starts
 * on (so the sample is one it can run on). */
function useNewest(schema: string, needs: string[]) {
  return useQuery({
    queryKey: ['workflow-sample-newest', schema, needs],
    queryFn: async () => {
      // The newest record that holds what the workflow starts on; when none
      // holds all of it (or the list can't be asked that way), the newest.
      const ask = (filtered: boolean, sorted: boolean) =>
        recordsApi
          .listAll({
            schema,
            filter:
              filtered && needs.length
                ? {
                    and: needs.map((f) => ({
                      field: f,
                      op: 'is_null' as const,
                      value: false,
                    })),
                  }
                : null,
            ...(sorted
              ? { sort: [{ field: 'updated_at', direction: 'desc' as const }] }
              : {}),
            limit: 1,
          })
          .then(
            (page) => page.items[0] ?? null,
            () => null,
          )
      return (
        (needs.length ? await ask(true, true) : null) ??
        (await ask(false, true)) ??
        (await ask(false, false))
      )
    },
    enabled: !!schema,
    staleTime: 60_000,
  })
}

export function SampleProvider({
  stem = '',
  schema = '',
  kind = 'record',
  needs = [],
  asks = [],
  values = [],
  children,
}: {
  /** The values the workflow asks for when it is started. */
  values?: AskedValue[]
  /** The files inputs the workflow asks for when it is started. */
  asks?: { name: string; label: string }[]
  /** The workflow's file name: the sample is remembered under it. */
  stem?: string
  schema?: string
  kind?: string
  needs?: string[]
  children: ReactNode
}) {
  const [kept, setKept] = useState(() => remembered(stem))
  const [keptFor, setKeptFor] = useState(stem)
  if (keptFor !== stem) {
    setKeptFor(stem)
    setKept(remembered(stem))
  }
  const newest = useNewest(schema, needs)
  const [steps, setSteps] = useState<Record<string, StepRan>>({})
  const [changes, setChanges] = useState<Value['changes']>(null)
  const [last, setLast] = useState<Value['last']>(null)
  const [running, setRunning] = useState<string | null>(null)
  const [queued, setQueued] = useState<string[]>([])
  const [since, setSince] = useState<number | null>(null)
  const [live, setLive] = useState<Record<string, LiveSeen>>({})
  const [stage, setStage] = useState<TrialStage | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [away, setAway] = useState<FileNotHere[]>([])
  const [fetching, setFetching] = useState(false)
  const lastAsk = useRef<Parameters<Value['run']> | null>(null)
  const [toFix, setToFix] = useState<Record<string, string>>({})
  const [at, setAt] = useState<number | null>(null)
  const onHost = triesOnHost(useFeatures())
  const { mutateAsync } = useStepTrial(onHost)
  const [files, setAllFiles] = useState<Record<string, File[]>>({})
  const setFiles = useCallback(
    (name: string, list: File[]) =>
      setAllFiles((prev) => ({ ...prev, [name]: list })),
    [],
  )
  const asksKey = JSON.stringify(asks)
  const valuesKey = JSON.stringify(values)
  const [given, setAllGiven] = useState<Record<string, string>>({})
  const qc = useQueryClient()
  const [madeUp, setMadeUpNow] = useState<MadeUpDraft | null>(null)
  const id = madeUp ? null : (kept.id ?? newest.data?.id ?? null)

  const forget = useCallback(() => {
    // Another record: nothing has run for it.
    setSteps({})
    setChanges(null)
    setLast(null)
    setProblem(null)
    setToFix({})
    setAt(null)
  }, [])

  const setGiven = useCallback(
    (name: string, value: string) => {
      setAllGiven((prev) => ({ ...prev, [name]: value }))
      // Other values: what ran is out of date.
      forget()
    },
    [forget],
  )

  const setMadeUp = useCallback(
    (draft: MadeUpDraft) => {
      setMadeUpNow(draft)
      forget()
    },
    [forget],
  )

  const set = useCallback(
    (next: string | null, name?: string | null) => {
      setMadeUpNow(null)
      setKept((prev) => {
        const recent = next
          ? [
              { id: next, name: name ?? next.slice(0, 8) },
              ...prev.recent.filter((r) => r.id !== next),
            ].slice(0, 5)
          : prev.recent
        const value = { id: next, recent }
        if (stem) {
          try {
            localStorage.setItem(store(stem), JSON.stringify(value))
          } catch {
            // Remembering is a convenience.
          }
        }
        return value
      })
      forget()
    },
    [stem, forget],
  )

  const run = useCallback<Value['run']>(
    async (content, scripts, step, order) => {
      if (!id && !madeUp) return null
      lastAsk.current = [content, scripts, step, order]
      setAway([])
      setToFix({})
      const asked = JSON.parse(asksKey) as { name: string; label: string }[]
      if (asked.some((a) => !files[a.name]?.length)) {
        setProblem('Add the files this workflow is started with.')
        return null
      }
      let made: MadeUpRecord | undefined
      // A host takes files stored first, then named; each goes once.
      let inputs: Record<string, FileRef[]> | undefined
      let stored: Record<string, unknown> | undefined
      if (onHost) {
        setRunning(step ?? 'all')
        try {
          inputs = {}
          for (const a of asked)
            inputs[a.name] = await storeForTest(files[a.name])
          if (madeUp) stored = await withStoredFiles(madeUp.values)
        } catch (e) {
          setRunning(null)
          setProblem(
            `The files couldn’t be sent: ${e instanceof Error ? e.message : String(e)}`,
          )
          return null
        }
      }
      if (madeUp) {
        const { [MADE_UP_PARENT]: parent, ...rest } = stored ?? madeUp.values
        const { data, files: held } = splitPendingFiles(rest)
        made = {
          id: madeUp.id,
          collection: madeUp.collection,
          schema_name: schema,
          data,
          ...(typeof parent === 'string' ? { parent_record_id: parent } : {}),
          files: held,
        }
      }
      setProblem(null)
      const key = runKey(content, scripts)
      // Run all is one trial of every step, as a real run is: a later step
      // sees what an earlier one wrote to the record. (`order` runs them one
      // call each instead, which shows each card's start and end but gives a
      // later step only the earlier steps' results, not their writes.)
      const todo = step ? [step] : order?.length ? order : [undefined]
      let last: TrialMany | null = null
      try {
        for (let n = 0; n < todo.length; n++) {
          const now = todo[n]
          setRunning(now ?? 'all')
          setQueued(todo.slice(n + 1).filter((x): x is string => !!x))
          setSince(Date.now())
          const data = await mutateAsync({
            content,
            scripts,
            step: now,
            recordIds: made || !id ? [] : [id],
            files,
            inputs,
            values: typedValues(JSON.parse(valuesKey) as AskedValue[], given),
            madeUp: made,
            onLive: (l) => setLive((prev) => seenLive(prev, l, Date.now())),
            onStage: setStage,
          })
          setLive({})
          setStage(null)
          last = data
          const one = madeUpNamed(data.trials[0], kind)
          const at = Date.now()
          setAt(at)
          const result = one?.result
          // A test that stopped for files only on the server didn't run: it
          // leaves the last real result as it was.
          if (result && !result.files_not_here?.length) {
            setSteps((prev) => ({
              ...prev,
              ...Object.fromEntries(
                result.steps.map((x) => [x.step_id, { exec: x, key, at }]),
              ),
            }))
            if (n === todo.length - 1 && !step)
              setChanges({ key, list: result.changes })
            setLast({
              key,
              step: step ?? null,
              result,
            })
          }
          void qc.invalidateQueries({ queryKey: ['workflow-sources'] })
          void qc.invalidateQueries({ queryKey: ['workflow-input-columns'] })
          if (one?.problem) {
            setProblem(one.problem)
            break
          }
          if (result?.files_not_here?.length) {
            setAway(result.files_not_here)
            break
          }
          if (result && !result.ok) {
            if (!result.steps.some((x) => x.status === 'failed'))
              setProblem(result.error?.message ?? 'It stopped.')
            break
          }
        }
        return last
      } catch (e) {
        const fix = e instanceof ApiError ? stepProblems(e.detail) : {}
        const n = Object.keys(fix).length
        setToFix(fix)
        setProblem(
          n > 0
            ? `Can’t test: ${n} step${n === 1 ? ' needs' : 's need'} fixing`
            : e instanceof Error
              ? e.message
              : 'It could not be tested.',
        )
        return null
      } finally {
        setRunning(null)
        setQueued([])
        setSince(null)
        setLive({})
        setStage(null)
      }
    },
    [
      id,
      mutateAsync,
      qc,
      files,
      asksKey,
      valuesKey,
      given,
      onHost,
      madeUp,
      schema,
      kind,
    ],
  )

  const fetchAndRun = useCallback(async () => {
    const ask = lastAsk.current
    if (!away.length || !ask) return
    setFetching(true)
    setProblem(null)
    try {
      const got = await fileAccessApi.download({
        record_ids: [...new Set(away.map((f) => f.record_id))],
        shas: away.map((f) => f.sha256),
        place: 'server',
      })
      refreshPlaces({ qc })
      if (got.absent > 0) {
        setProblem(downloadReport(got))
        return
      }
      setAway([])
    } catch (e) {
      setProblem(
        `It couldn’t be downloaded: ${e instanceof Error ? e.message : String(e)}`,
      )
      return
    } finally {
      setFetching(false)
    }
    await run(...ask)
  }, [away, qc, run])

  const needsKey = needs.join(',')
  const value = useMemo<Value>(
    () => ({
      id,
      canTest: !!id || !!madeUp,
      chosen: madeUp ? null : kept.id,
      set,
      madeUp,
      setMadeUp,
      recent: kept.recent,
      schema,
      kind,
      needs: needsKey ? needsKey.split(',') : [],
      asks: JSON.parse(asksKey) as { name: string; label: string }[],
      files,
      setFiles,
      values: JSON.parse(valuesKey) as AskedValue[],
      given,
      setGiven,
      onHost,
      steps,
      changes,
      last,
      running,
      queued,
      since,
      live,
      stage,
      problem,
      away,
      fetching,
      fetchAndRun,
      toFix,
      at,
      run,
    }),
    [
      id,
      kept,
      set,
      madeUp,
      setMadeUp,
      schema,
      kind,
      needsKey,
      asksKey,
      files,
      setFiles,
      valuesKey,
      given,
      setGiven,
      onHost,
      steps,
      changes,
      last,
      running,
      queued,
      since,
      live,
      stage,
      problem,
      away,
      fetching,
      fetchAndRun,
      toFix,
      at,
      run,
    ],
  )
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

/** A made-up record's values with each file chosen for it stored and named
 * by its reference, as a host takes them. */
async function withStoredFiles(
  values: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  const out: Record<string, unknown> = {}
  for (const [field, value] of Object.entries(values)) {
    if (isPendingFile(value)) {
      out[field] = (await storeForTest([value.file]))[0]
    } else if (Array.isArray(value) && value.some(isPendingFile)) {
      const list: unknown[] = []
      for (const v of value)
        list.push(isPendingFile(v) ? (await storeForTest([v.file]))[0] : v)
      out[field] = list
    } else {
      out[field] = value
    }
  }
  return out
}

/** The made-up record is named as such wherever a change to it is told. */
function madeUpNamed<T extends TrialMany['trials'][number] | undefined>(
  one: T,
  kind: string,
): T {
  if (!one?.made_up || !one.result) return one
  const name = `the made-up ${kind}`
  return {
    ...one,
    name,
    result: {
      ...one.result,
      changes: one.result.changes.map((c) =>
        c.record_id === one.record_id ? { ...c, name } : c,
      ),
    },
  }
}

const empty = (v: unknown) =>
  v === null || v === undefined || v === '' || (Array.isArray(v) && !v.length)

const agoText = (at: number) => {
  const min = Math.round((Date.now() - at) / 60_000)
  return min < 1 ? 'Tested just now' : `Tested ${min} min ago`
}

/** "Test on: *2021-02-18_0810* ▾ … Test": which record every test uses,
 * always by name, and the one button that tests every step on it. */
export function SampleBar({
  base,
  content,
  scripts,
  canRun = true,
  stepIds,
  labelOf = (f) => f,
  onRun,
}: {
  /** What the Test button does instead of testing every step itself. */
  onRun?: () => void
  /** The steps, in order: Test runs them one after the other. */
  stepIds?: string[]
  /** The workflow's own path; "Choose…" opens `<base>/sample`. */
  base: string
  /** Given on the pipeline: Test tries every step as it is on screen. */
  content?: string
  scripts?: Record<string, string>
  canRun?: boolean
  labelOf?: (field: string) => string
}) {
  const s = useSample()
  const { data } = useRecord(s.id)
  const [making, setMaking] = useState(false)
  if (!s.schema) return null
  const name = s.madeUp
    ? `A made-up ${s.kind} · not saved`
    : (data?.natural_name ?? (s.id ? '…' : null))
  // Said only when the workflow starts on a few fields: with many, any one
  // of them starts it and a record rarely holds them all.
  const missing =
    data && s.needs.length <= 3
      ? s.needs.filter((f) => empty(data.data[f]))
      : []
  const items: MenuItem[] = [
    {
      label: `The newest ${s.kind}`,
      onClick: () => s.set(null),
    },
    ...s.recent
      .filter((r) => r.id !== s.id)
      .map((r) => ({ label: r.name, onClick: () => s.set(r.id, r.name) })),
    { label: 'Choose…', to: `${base}/sample` },
    {
      label: s.madeUp ? 'Change the made-up one…' : 'Make one up…',
      onClick: () => setMaking(true),
    },
  ]
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-fg-muted">Test on:</span>
        <Menu
          items={items}
          trigger={({ open, toggle }) => (
            <Button
              size="sm"
              variant="ghost"
              aria-expanded={open}
              aria-haspopup="menu"
              aria-label="Sample record"
              onClick={toggle}
            >
              <b className="font-semibold">{name ?? `No ${s.kind} yet`}</b>
              <ChevronDown size={14} aria-hidden />
            </Button>
          )}
        />
        {s.asks.map((a) => {
          const n = s.files[a.name]?.length ?? 0
          return (
            <label
              key={a.name}
              className="inline-flex cursor-pointer items-center gap-1 rounded border border-border px-2 py-0.5 text-xs hover:bg-canvas-subtle"
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault()
                s.setFiles(a.name, [...e.dataTransfer.files])
              }}
            >
              <input
                type="file"
                multiple
                className="sr-only"
                aria-label={`Files for ${a.label}`}
                onChange={(e) =>
                  s.setFiles(a.name, [...(e.target.files ?? [])])
                }
              />
              {n > 0
                ? `with ${n} file${n === 1 ? '' : 's'} · ${a.label}`
                : `Add files · ${a.label}`}
            </label>
          )
        })}
        {s.values.map((v) => (
          <label
            key={v.name}
            className="inline-flex items-center gap-1 text-xs text-fg-muted"
          >
            {v.label}
            <input
              className="w-24 rounded border border-border bg-canvas px-1.5 py-0.5 text-xs text-fg"
              value={s.given[v.name] ?? ''}
              placeholder={v.default == null ? '' : String(v.default)}
              onChange={(e) => s.setGiven(v.name, e.target.value)}
            />
          </label>
        ))}
        {content !== undefined && (
          <span className="ml-auto flex items-center gap-2">
            {s.at && !s.running && (
              <span className="text-xs text-fg-muted">{agoText(s.at)}</span>
            )}
            <Button
              size="sm"
              variant="primary"
              disabled={!s.canTest || !canRun || s.running !== null}
              onClick={() =>
                onRun
                  ? onRun()
                  : void s.run(content, scripts ?? {}, undefined, stepIds)
              }
            >
              <Play size={14} aria-hidden />
              {s.running !== null ? 'Testing…' : 'Test'}
            </Button>
          </span>
        )}
      </div>
      {making && (
        <MadeUpForm
          key={s.madeUp?.id ?? 'new'}
          schema={s.schema}
          draft={s.madeUp}
          onDone={(draft) => {
            s.setMadeUp(draft)
            setMaking(false)
          }}
          onCancel={() => setMaking(false)}
        />
      )}
      {missing.length > 0 && (
        <p className="text-sm text-attention">
          {name} has no {missing.map(labelOf).join(' or ')}. Choose another.
        </p>
      )}
      {s.away.length > 0 && (
        <p className="flex flex-wrap items-center gap-2 text-sm text-attention">
          {s.away.length === 1
            ? `${s.away[0].filename} isn’t on this computer. Download it to test?`
            : `${s.away.length} files aren’t on this computer. Download them to test?`}
          <Button
            size="sm"
            disabled={s.fetching || s.running !== null}
            onClick={() => void s.fetchAndRun()}
          >
            {s.fetching ? 'Downloading…' : 'Download'}
          </Button>
        </p>
      )}
      {s.problem && (
        <p className="text-sm text-danger" role="status">
          {s.problem}
        </p>
      )}
    </div>
  )
}

/** The page where the sample is chosen: the records of the workflow's kind,
 * with the same search, filters, saved filters and columns as anywhere else. */
export function SampleChoice({ onDone }: { onDone: () => void }) {
  const s = useSample()
  return (
    <div className="space-y-2">
      <p className="text-sm text-fg-muted">
        Every test uses this {s.kind}. A test changes nothing.
      </p>
      <RecordsExplorer
        lockedSchema={s.schema}
        pickLabel="Test on this"
        onPick={(r) => {
          s.set(r.id, r.natural_name)
          onDone()
        }}
      />
    </div>
  )
}
