import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'
import {
  fileImportsApi,
  type ImportCheck,
  type Preview,
  type SavedImport,
  type ScanSummary,
} from '../../api/fileImports'
import { useCollections } from '../../hooks/useCollections'
import {
  useImportJob,
  usePreviewState,
  useSavedImports,
} from '../../hooks/useFileImports'
import { useSchemas } from '../../hooks/useSchemas'
import { errorMessage } from '../../lib/errors'
import { keep, keptJson } from '../../utils/kept'
import { basePath } from '../../utils/host'
import { formatSize } from '../../utils/storage'
import { Button, ConfirmDialog, Stepper } from '../ui'
import { CheckStep } from './CheckStep'
import { FolderStep } from './FolderStep'
import { HoldsStep } from './HoldsStep'
import { EMPTY, type Plan } from './plan'
import { saysAll } from './tree'

const STEPS = [
  { label: 'Folder' },
  { label: 'What it holds' },
  { label: 'Check' },
]
type Phase = 'folder' | 'holds' | 'check'
const TRY_FILES = 20
/** What was said so far, in case the page goes before it is started. */
const draftKey = () => `civex:import-draft:${basePath()}`
interface Draft {
  plan: Plan
  saved: string | null
}

/** Bringing a folder of files in as records: look at the folder (names and
 * sizes only), say what its folders are, check, then run. A saved import asks
 * only about what it has not been told. Every step asks the server, which does
 * the work; nothing here reads a name itself. */
export function FileImportWizard({
  initialSaved,
  initialCollection,
}: {
  initialSaved?: string | null
  initialCollection?: string | null
}) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { data: schemas = [] } = useSchemas()
  const { data: collections = [] } = useCollections()
  const { data: saved = [] } = useSavedImports()
  const names = useMemo(() => collections.map((c) => c.name), [collections])
  const [phase, setPhase] = useState<Phase>('folder')
  const [plan, setPlan] = useState<Plan>({
    ...EMPTY,
    collection: initialCollection ?? '',
  })
  const [savedKey, setSavedKey] = useState<string | null>(null)
  const [scanJob, setScanJob] = useState<string | null>(null)
  const [checkJob, setCheckJob] = useState<string | null>(null)
  const [previewJob, setPreviewJob] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<{
    bytes: number
    limit?: number
  } | null>(null)
  const [starting, setStarting] = useState(false)

  const scanQ = useImportJob<ScanSummary>(scanJob)
  const scan =
    scanQ.data?.result ?? (scanQ.data?.progress as ScanSummary | null) ?? null
  const scanning = scanQ.data?.status === 'running'
  const checkQ = useImportJob<ImportCheck>(checkJob)
  const check =
    checkQ.data?.status === 'done' ? (checkQ.data.result ?? null) : null
  const checking = checkQ.data?.status === 'running'
  const previewQ = useImportJob<Preview>(previewJob)
  const preview = previewQ.data?.result?.id ?? null
  const stateQ = usePreviewState(phase === 'check' ? preview : null)
  const folder = plan.last_folder ?? ''
  // One saved before folders were said this way runs by its own rules.
  const byRules = !!plan.kind && !Object.keys(plan.tree ?? {}).length

  // A job that can't be asked about (the server restarted, the connection
  // went) is said too: else the step stays empty, or looking, for ever.
  const jobError =
    (scanQ.data?.status === 'failed' ? scanQ.data.error : null) ??
    (checkQ.data?.status === 'failed' ? checkQ.data.error : null) ??
    (scanQ.error ? errorMessage(scanQ.error) : null) ??
    (checkQ.error ? errorMessage(checkQ.error) : null)
  /** The check last asked for: an earlier one answering late is not shown. */
  const checkAsked = useRef(0)

  // A saved import chosen from the list, or named in the address.
  useEffect(() => {
    if (!initialSaved || savedKey) return
    const s = saved.find((x) => x.key === initialSaved)
    if (s) applySaved(s)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialSaved, saved])

  const [draft, setDraft] = useState(() =>
    keptJson<Draft | null>(draftKey(), null),
  )
  // Kept while it is being said; what was changed in a preview goes with it.
  useEffect(() => {
    if (phase !== 'folder' && Object.keys(plan.tree ?? {}).length)
      keep(
        draftKey(),
        JSON.stringify({
          plan: { ...plan, edits: {}, skip: [] },
          saved: savedKey,
        }),
      )
  }, [phase, plan, savedKey])

  function applySaved(s: SavedImport) {
    setSavedKey(s.key)
    setPlan({
      ...EMPTY,
      ...s.spec,
      duplicates: { ...EMPTY.duplicates, ...s.spec.duplicates },
    })
  }

  /** The plan with what was changed in the preview so far. */
  async function withChanges(of: Plan): Promise<Plan> {
    if (!preview) return of
    try {
      const { edits, skip } = await fileImportsApi.previewState(preview)
      return { ...of, edits, skip }
    } catch {
      return of // The preview is gone: what was read of it before stands.
    }
  }

  async function startScan(folder: string) {
    setError(null)
    setPreviewJob(null)
    // What was changed in a preview is of the folder it was of.
    setPlan((p) => ({ ...p, last_folder: folder, edits: {}, skip: [] }))
    try {
      setScanJob((await fileImportsApi.scan(folder)).id)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  async function toHolds() {
    if (byRules) return toCheck()
    const next = {
      ...plan,
      collection: plan.collection || (names.length === 1 ? names[0] : ''),
    }
    setPlan(next)
    setError(null)
    try {
      if (savedKey && saysAll(next, await fileImportsApi.look(scanJob!, next)))
        return toCheck(next)
      setPhase('holds')
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  async function toCheck(next: Plan = plan) {
    const asked = ++checkAsked.current
    setError(null)
    // Start goes by the check: the last one's answer is not this one's.
    setCheckJob(null)
    setPhase('check')
    const named = {
      ...(await withChanges(next)),
      name: next.name || folder.split(/[\\/]/).pop()!,
    }
    if (asked !== checkAsked.current) return
    setPlan(named)
    try {
      const [checking, previewing] = await Promise.all([
        fileImportsApi.check(named, folder),
        fileImportsApi.preview(named, folder),
      ])
      if (asked !== checkAsked.current) return
      setCheckJob(checking.id)
      setPreviewJob(previewing.id)
    } catch (e) {
      if (asked === checkAsked.current) setError(errorMessage(e))
    }
  }

  async function start(confirmBytes?: number, limit?: number) {
    setStarting(true)
    setError(null)
    try {
      const spec = await withChanges(plan)
      const key = savedKey
        ? (await fileImportsApi.updateSaved(savedKey, spec)).key
        : (await fileImportsApi.createSaved(spec)).key
      setSavedKey(key)
      const job = await fileImportsApi.start({
        spec,
        folder,
        confirm_bytes: confirmBytes ?? null,
        limit: limit ?? null,
        saved: key,
      })
      keep(draftKey(), null)
      await queryClient.invalidateQueries({ queryKey: ['file-imports'] })
      navigate(`/import-files/runs/${job.run_id}`)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setStarting(false)
      setConfirm(null)
    }
  }

  const askFirst = (limit?: number) => {
    if (!check) return
    if (!limit && check.bytes > check.confirm_above)
      setConfirm({ bytes: check.bytes })
    else void start(undefined, limit)
  }

  const active = phase === 'folder' ? 0 : phase === 'holds' ? 1 : 2
  return (
    <div className={`space-y-6 ${phase === 'folder' ? 'max-w-5xl' : ''}`}>
      <Stepper steps={STEPS} activeIndex={active} />
      {phase === 'folder' && draft?.plan && !scanJob && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span>
            You were setting up {draft.plan.last_folder?.split(/[\\/]/).pop()}.
          </span>
          <Button
            size="sm"
            onClick={() => {
              setPlan({ ...EMPTY, ...draft.plan })
              setSavedKey(draft.saved)
              setDraft(null)
              if (draft.plan.last_folder) void startScan(draft.plan.last_folder)
            }}
          >
            Go on with it
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              keep(draftKey(), null)
              setDraft(null)
            }}
          >
            Discard
          </Button>
        </div>
      )}
      {phase === 'folder' && (
        <FolderStep
          folder={folder}
          onFolder={(f) => void startScan(f)}
          scan={scan}
          scanning={scanning}
          onStop={() => {
            if (scanJob)
              fileImportsApi
                .stop(scanJob)
                .catch((e) => setError(errorMessage(e)))
          }}
          extensions={plan.extensions}
          onExtensions={(extensions) => setPlan({ ...plan, extensions })}
          folders={plan.folders}
          onFolders={(folders) => setPlan({ ...plan, folders })}
          keep={plan.keep}
          onKeep={(keep) => setPlan({ ...plan, keep })}
          saved={saved}
          chosenSaved={savedKey}
          onSaved={(s) => {
            applySaved(s)
            if (s.spec.last_folder) void startScan(s.spec.last_folder)
          }}
          error={error ?? jobError}
          onNext={() => void toHolds()}
        />
      )}
      {phase === 'holds' && scanJob && (
        <HoldsStep
          scan={scanJob}
          types={(scan?.extensions ?? []).map((e) => e.name)}
          plan={plan}
          onPlan={setPlan}
          collections={names}
          schemas={schemas}
          error={error}
          onBack={() => setPhase('folder')}
          onNext={() => void toCheck()}
        />
      )}
      {phase === 'check' && (
        <CheckStep
          plan={plan}
          onPlan={setPlan}
          onAgain={(next) => void toCheck(next)}
          schemas={schemas}
          check={check}
          // From the click on: the job itself takes a moment to be there.
          checking={checking || (!check && !error && !jobError)}
          preview={previewQ.data}
          state={stateQ.data}
          error={error ?? jobError}
          starting={starting}
          onBack={() => {
            void withChanges(plan).then(setPlan)
            setPhase(byRules ? 'folder' : 'holds')
          }}
          onTry={() => askFirst(TRY_FILES)}
          onStart={() => askFirst()}
        />
      )}
      {confirm && (
        <ConfirmDialog
          title={
            plan.keep === 'track'
              ? `Read ${formatSize(confirm.bytes)}?`
              : `Copy ${formatSize(confirm.bytes)}?`
          }
          body={
            plan.keep === 'track'
              ? 'Each file is read once to fingerprint it, and never changed. You can stop at any time and carry on later.'
              : 'Files already in Civex are not copied again. You can stop at any time and carry on later.'
          }
          confirmLabel="Start"
          isPending={starting}
          onConfirm={() => void start(confirm.bytes)}
          onClose={() => setConfirm(null)}
        />
      )}
    </div>
  )
}
