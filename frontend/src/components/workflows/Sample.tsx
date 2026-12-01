import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import { useNavigate } from 'react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { recordsApi } from '../../api/records'
import type {
  StepExecution,
  TrialMany,
  TrialRecordChange,
} from '../../api/workflows'
import { RecordSearchPicker } from '../records/RecordSearchPicker'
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
  /** The record every Run uses: the one chosen, else the newest that has what
   * the workflow starts on. Null while none is known. */
  id: string | null
  /** The record chosen by the person (null: the newest one is used). */
  chosen: string | null
  set: (id: string | null, name?: string | null) => void
  recent: Recent[]
  schema: string
  kind: string
  /** The fields the workflow starts on, which the sample should hold. */
  needs: string[]
  /** Each step's last result for this sample, by step id. */
  steps: Record<string, StepRan>
  /** What the last whole run would change. */
  changes: { key: string; list: TrialRecordChange[] } | null
  /** The step being run up to, `all`, or null. */
  running: string | null
  /** Why the last run could not happen. */
  problem: string | null
  /** When anything last ran. */
  at: number | null
  run: (
    content: string,
    scripts: Record<string, string>,
    step?: string,
  ) => Promise<TrialMany | null>
}

const Ctx = createContext<Value>({
  id: null,
  chosen: null,
  set: () => {},
  recent: [],
  schema: '',
  kind: 'record',
  needs: [],
  steps: {},
  changes: null,
  running: null,
  problem: null,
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
      const page = await recordsApi.listAll({
        schema,
        filter: needs.length
          ? {
              and: needs.map((f) => ({
                field: f,
                op: 'is_null' as const,
                value: false,
              })),
            }
          : null,
        sort: [{ field: 'updated_at', direction: 'desc' }],
        limit: 1,
      })
      return page.items[0] ?? null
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
  children,
}: {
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
  const [running, setRunning] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [at, setAt] = useState<number | null>(null)
  const { mutateAsync } = useStepTrial(triesOnHost(useFeatures()))
  const qc = useQueryClient()
  const id = kept.id ?? newest.data?.id ?? null

  const set = useCallback(
    (next: string | null, name?: string | null) => {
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
      // Another record: nothing has run for it.
      setSteps({})
      setChanges(null)
      setProblem(null)
      setAt(null)
    },
    [stem],
  )

  const run = useCallback<Value['run']>(
    async (content, scripts, step) => {
      if (!id) return null
      setRunning(step ?? 'all')
      setProblem(null)
      const key = runKey(content, scripts)
      try {
        const data = await mutateAsync({
          content,
          scripts,
          step,
          recordIds: [id],
        })
        const one = data.trials[0]
        const now = Date.now()
        setAt(now)
        if (one?.problem) setProblem(one.problem)
        const result = one?.result
        if (result) {
          setSteps((prev) => ({
            ...prev,
            ...Object.fromEntries(
              result.steps.map((s) => [s.step_id, { exec: s, key, at: now }]),
            ),
          }))
          if (!step) setChanges({ key, list: result.changes })
          if (!result.ok && !result.steps.some((s) => s.status === 'failed'))
            setProblem(result.error?.message ?? 'It stopped.')
        }
        void qc.invalidateQueries({ queryKey: ['workflow-sources'] })
        void qc.invalidateQueries({ queryKey: ['workflow-input-columns'] })
        return data
      } catch (e) {
        setProblem(e instanceof Error ? e.message : 'It could not run.')
        return null
      } finally {
        setRunning(null)
      }
    },
    [id, mutateAsync, qc],
  )

  const needsKey = needs.join(',')
  const value = useMemo<Value>(
    () => ({
      id,
      chosen: kept.id,
      set,
      recent: kept.recent,
      schema,
      kind,
      needs: needsKey ? needsKey.split(',') : [],
      steps,
      changes,
      running,
      problem,
      at,
      run,
    }),
    [
      id,
      kept,
      set,
      schema,
      kind,
      needsKey,
      steps,
      changes,
      running,
      problem,
      at,
      run,
    ],
  )
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

const empty = (v: unknown) =>
  v === null || v === undefined || v === '' || (Array.isArray(v) && !v.length)

const agoText = (at: number) => {
  const min = Math.round((Date.now() - at) / 60_000)
  return min < 1 ? 'Ran just now' : `Ran ${min} min ago`
}

/** "Testing on *2021-02-18_0810* ▾ … Run all": which record every Run uses,
 * always by name, and the one button that runs every step on it. */
export function SampleBar({
  base,
  content,
  scripts,
  canRun = true,
  labelOf = (f) => f,
}: {
  /** The workflow's own path; "Choose…" opens `<base>/sample`. */
  base: string
  /** Given on the pipeline: Run all runs every step as it is on screen. */
  content?: string
  scripts?: Record<string, string>
  canRun?: boolean
  labelOf?: (field: string) => string
}) {
  const s = useSample()
  const { data } = useRecord(s.id)
  const navigate = useNavigate()
  if (!s.schema) return null
  const name = data?.natural_name ?? (s.id ? '…' : null)
  const missing = data ? s.needs.filter((f) => empty(data.data[f])) : []
  const items: MenuItem[] = [
    {
      label: `The newest ${s.kind}`,
      onClick: () => s.set(null),
    },
    ...s.recent
      .filter((r) => r.id !== s.id)
      .map((r) => ({ label: r.name, onClick: () => s.set(r.id, r.name) })),
    { label: 'Choose…', onClick: () => navigate(`${base}/sample`) },
  ]
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-fg-muted">Testing on</span>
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
        {content !== undefined && (
          <span className="ml-auto flex items-center gap-2">
            {s.at && !s.running && (
              <span className="text-xs text-fg-muted">{agoText(s.at)}</span>
            )}
            <Button
              size="sm"
              variant="primary"
              disabled={!s.id || !canRun || s.running !== null}
              onClick={() => void s.run(content, scripts ?? {})}
            >
              <Play size={14} aria-hidden />
              {s.running === 'all' ? 'Running…' : 'Run all'}
            </Button>
          </span>
        )}
      </div>
      {missing.length > 0 && (
        <p className="text-sm text-attention">
          {name} has no {missing.map(labelOf).join(' or ')}. Choose another.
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

/** The page where the sample is searched for. */
export function SampleChoice({ onDone }: { onDone: () => void }) {
  const s = useSample()
  const qc = useQueryClient()
  return (
    <div className="max-w-lg space-y-2">
      <p className="text-sm text-fg-muted">
        Every Run uses this {s.kind}. A Run changes nothing.
      </p>
      <RecordSearchPicker
        schemaName={s.schema}
        value={s.chosen ?? undefined}
        onChange={(next) => {
          if (!next) return
          void qc
            .fetchQuery({
              queryKey: ['workflow-sample-name', next],
              queryFn: () => recordsApi.get(next),
            })
            .then(
              (r) => r.natural_name,
              () => null,
            )
            .then((name) => {
              s.set(next, name)
              onDone()
            })
        }}
        aria-label="Sample record"
        placeholder={`Search ${s.kind} records`}
      />
    </div>
  )
}
