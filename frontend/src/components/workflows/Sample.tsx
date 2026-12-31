import { pluralise } from '../../lib/utils'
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
import { MadeUpForm, type MadeUpDraft } from './MadeUpForm'
import { PARENT } from '../records/parentField'
import { RecordsExplorer } from '../explorer/RecordsExplorer'
import { useRecord } from '../../hooks/useRecords'
import { useFeatures } from '../../hooks/useFeatures'
import { useStepTrial } from '../../hooks/useWorkflows'
import { triesOnHost } from '../../utils/features'
import { Button, Problem } from '../ui'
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
  /** The real record every Run uses: the one chosen, else the first that has
   * what the workflow starts on. Null while none is known, and while a
   * made-up record is used instead (it is no record anywhere else). */
  id: string | null
  /** Why no first record could be found, when it could not be asked for. */
  unread: unknown
  /** Whether there is something to test on: a real record or a made-up one. */
  canTest: boolean
  /** The record chosen by the person (null: the first one is used). */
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

type Ran = Pick<
  Value,
  'steps' | 'changes' | 'last' | 'problem' | 'toFix' | 'at'
>
type Going = Pick<Value, 'running' | 'since' | 'live' | 'stage'>

/** What there is to say of a sample nothing has run for. */
const NOT_RUN: Ran = {
  steps: {},
  changes: null,
  last: null,
  problem: null,
  toFix: {},
  at: null,
}
/** While no test runs. */
const IDLE: Going = { running: null, since: null, live: {}, stage: null }

const Ctx = createContext<Value>({
  ...NOT_RUN,
  ...IDLE,
  id: null,
  unread: null,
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
  away: [],
  fetching: false,
  fetchAndRun: async () => {},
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

/** A record of the kind that holds every field the workflow starts
 * on (so the sample is one it can run on). */
function useFirstRecord(schema: string, needs: string[]) {
  return useQuery({
    queryKey: ['workflow-sample-first', schema, needs],
    queryFn: async () => {
      // One that holds what the workflow starts on; when none holds all of it,
      // any.
      const ask = (filtered: boolean) =>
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
            limit: 1,
          })
          .then((page) => page.items[0] ?? null)
      // (a field that can't be filtered by refuses the first question)
      const full = needs.length ? await ask(true).catch(() => null) : null
      return full ?? (await ask(false))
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
  const first = useFirstRecord(schema, needs)
  const [ran, setRan] = useState(NOT_RUN)
  const say = useCallback(
    (what: Partial<Ran>) => setRan((prev) => ({ ...prev, ...what })),
    [],
  )
  const [going, setGoing] = useState(IDLE)
  const [away, setAway] = useState<FileNotHere[]>([])
  const [fetching, setFetching] = useState(false)
  const lastAsk = useRef<Parameters<Value['run']> | null>(null)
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
  const id = madeUp ? null : (kept.id ?? first.data?.id ?? null)
  const unread = id || madeUp ? null : first.error

  // Another record: nothing has run for it.
  const forget = useCallback(() => setRan(NOT_RUN), [])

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
    async (content, scripts, step) => {
      if (!id && !madeUp) return null
      lastAsk.current = [content, scripts, step]
      setAway([])
      say({ toFix: {} })
      const asked = JSON.parse(asksKey) as { name: string; label: string }[]
      if (asked.some((a) => !files[a.name]?.length)) {
        say({ problem: 'Add the files this workflow is started with.' })
        return null
      }
      let made: MadeUpRecord | undefined
      // A host takes files stored first, then named; each goes once.
      let inputs: Record<string, FileRef[]> | undefined
      let stored: Record<string, unknown> | undefined
      if (onHost) {
        setGoing({ ...IDLE, running: step ?? 'all' })
        try {
          inputs = {}
          for (const a of asked)
            inputs[a.name] = await storeForTest(files[a.name])
          if (madeUp) stored = await withStoredFiles(madeUp.values)
        } catch (e) {
          setGoing(IDLE)
          say({
            problem: `The files couldn’t be sent: ${e instanceof Error ? e.message : String(e)}`,
          })
          return null
        }
      }
      if (madeUp) {
        const { [PARENT]: parent, ...rest } = stored ?? madeUp.values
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
      say({ problem: null })
      const key = runKey(content, scripts)
      // Run all is one trial of every step, as a real run is: a later step
      // sees what an earlier one wrote to the record.
      try {
        setGoing({ ...IDLE, running: step ?? 'all', since: Date.now() })
        const data = await mutateAsync({
          content,
          scripts,
          step,
          recordIds: made || !id ? [] : [id],
          files,
          inputs,
          values: typedValues(JSON.parse(valuesKey) as AskedValue[], given),
          madeUp: made,
          onLive: (l) =>
            setGoing((prev) => ({
              ...prev,
              live: seenLive(prev.live, l, Date.now()),
            })),
          onStage: (stage) => setGoing((prev) => ({ ...prev, stage })),
        })
        const one = madeUpNamed(data.trials[0], kind)
        const at = Date.now()
        say({ at })
        const result = one?.result
        // A test that stopped for files only on the server didn't run: it
        // leaves the last real result as it was.
        if (result && !result.files_not_here?.length) {
          const now = Object.fromEntries(
            result.steps.map((x) => [x.step_id, { exec: x, key, at }]),
          )
          setRan((prev) => ({
            ...prev,
            steps: { ...prev.steps, ...now },
            changes: step ? prev.changes : { key, list: result.changes },
            last: { key, step: step ?? null, result },
          }))
        }
        if (one?.problem) say({ problem: one.problem })
        else if (result?.files_not_here?.length) setAway(result.files_not_here)
        else if (
          result &&
          !result.ok &&
          !result.steps.some((x) => x.status === 'failed')
        )
          say({ problem: result.error?.message ?? 'It stopped.' })
        return data
      } catch (e) {
        const fix = e instanceof ApiError ? stepProblems(e.detail) : {}
        const n = Object.keys(fix).length
        say({
          toFix: fix,
          problem:
            n > 0
              ? `Can’t test: ${n} step${n === 1 ? ' needs' : 's need'} fixing`
              : e instanceof Error
                ? e.message
                : 'It could not be tested.',
        })
        return null
      } finally {
        setGoing(IDLE)
      }
    },
    [
      id,
      mutateAsync,
      say,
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
    say({ problem: null })
    try {
      const got = await fileAccessApi.download({
        record_ids: [...new Set(away.map((f) => f.record_id))],
        shas: away.map((f) => f.sha256),
        place: 'server',
      })
      refreshPlaces({ qc })
      if (got.absent > 0) {
        say({ problem: downloadReport(got) })
        return
      }
      setAway([])
    } catch (e) {
      say({
        problem: `It couldn’t be downloaded: ${e instanceof Error ? e.message : String(e)}`,
      })
      return
    } finally {
      setFetching(false)
    }
    await run(...ask)
  }, [away, qc, run, say])

  const needsKey = needs.join(',')
  const value = useMemo<Value>(
    () => ({
      ...ran,
      ...going,
      id,
      unread,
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
      away,
      fetching,
      fetchAndRun,
      run,
    }),
    [
      ran,
      going,
      id,
      unread,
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
      away,
      fetching,
      fetchAndRun,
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
  labelOf = (f) => f,
  onRun,
}: {
  /** What the Test button does instead of testing every step itself. */
  onRun?: () => void
  /** The workflow's own path; "Choose…" opens `<base>/sample`. */
  base: string
  /** Given on the pipeline: Test tries every step as it is on screen. */
  content?: string
  scripts?: Record<string, string>
  canRun?: boolean
  labelOf?: (field: string) => string
}) {
  const s = useSample()
  const { data, error } = useRecord(s.id)
  const [making, setMaking] = useState(false)
  if (!s.schema) return null
  const name = s.madeUp
    ? `A made-up ${s.kind} · not saved`
    : (data?.natural_name ??
      (error ? 'A record that can’t be read' : s.id ? '…' : null))
  // Said only when the workflow starts on a few fields: with many, any one
  // of them starts it and a record rarely holds them all.
  const missing =
    data && s.needs.length <= 3
      ? s.needs.filter((f) => empty(data.data[f]))
      : []
  const items: MenuItem[] = [
    {
      label: `The first ${s.kind}`,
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
          button={
            <Button size="sm" variant="ghost" aria-label="Sample record">
              <b className="font-semibold">
                {name ?? (s.unread ? 'Choose…' : `No ${s.kind} yet`)}
              </b>
              <ChevronDown size={14} aria-hidden />
            </Button>
          }
        />
        {s.asks.map((a) => {
          const n = s.files[a.name]?.length ?? 0
          return (
            <label
              key={a.name}
              className="inline-flex cursor-pointer items-center gap-1 rounded border border-border px-2 py-0.5 text-xs focus-within:outline-2 focus-within:outline-accent hover:bg-canvas-subtle"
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
                ? `with ${pluralise(n, 'file')} · ${a.label}`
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
                onRun ? onRun() : void s.run(content, scripts ?? {})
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
      {/* The record remembered was deleted, say: another is chosen above. */}
      {!data && <Problem of={error ?? s.unread} />}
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
