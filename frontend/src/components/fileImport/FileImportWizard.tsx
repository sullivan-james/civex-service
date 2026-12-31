import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router'
import { useQueryClient } from '@tanstack/react-query'
import {
  fileImportsApi,
  type FileImportSpec,
  type ImportCheck,
  type Layout,
  type SavedImport,
  type ScanSummary,
} from '../../api/fileImports'
import { useCollections } from '../../hooks/useCollections'
import { useImportJob, useSavedImports } from '../../hooks/useFileImports'
import { useSchemas } from '../../hooks/useSchemas'
import { errorMessage } from '../../lib/errors'
import { formatSize } from '../../utils/storage'
import { ConfirmDialog, Stepper } from '../ui'
import { CheckStep } from './CheckStep'
import { FieldsStep } from './FieldsStep'
import { FolderStep } from './FolderStep'
import { DEFAULT_DUPLICATES, buildSpec, whyNot, type Plan } from './plan'

const STEPS = [{ label: 'Folder' }, { label: 'Fields' }, { label: 'Check' }]
type Phase = 'folder' | 'fields' | 'check'
const TRY_FILES = 20

const EMPTY: Plan = {
  name: '',
  folder: '',
  extensions: [],
  folders: [],
  collection: '',
  texts: [],
  files: {},
  names: {},
  levels: {},
  given: {},
  duplicates: DEFAULT_DUPLICATES,
  keep: 'copy',
}

const NOTHING: Layout = { folders: [], files: [] }

/** Bringing a folder of files in as records: look at the folder (names and
 * sizes only), say what its files and folders are, check, then run. A saved
 * import has said so already. Every step
 * asks the server, which does the work; nothing here reads a name itself. */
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
  const [error, setError] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<{
    bytes: number
    limit?: number
  } | null>(null)
  const [starting, setStarting] = useState(false)
  const [layout, setLayout] = useState<Layout>(NOTHING)
  const [savedSpec, setSavedSpec] = useState<FileImportSpec | null>(null)

  const scanQ = useImportJob<ScanSummary>(scanJob)
  const scan =
    scanQ.data?.result ?? (scanQ.data?.progress as ScanSummary | null) ?? null
  const scanning = scanQ.data?.status === 'running'
  const checkQ = useImportJob<ImportCheck>(checkJob)
  const check =
    checkQ.data?.status === 'done' ? (checkQ.data.result ?? null) : null
  const checking = checkQ.data?.status === 'running'
  const specOf = (p: Plan): FileImportSpec =>
    savedSpec
      ? {
          ...savedSpec,
          name: p.name.trim(),
          folders: p.folders,
          duplicates: p.duplicates,
          given: p.given,
          keep: p.keep,
          last_folder: p.folder,
        }
      : buildSpec(p, layout, schemas)
  const spec = specOf(plan)

  const jobError =
    (scanQ.data?.status === 'failed' ? scanQ.data.error : null) ??
    (checkQ.data?.status === 'failed' ? checkQ.data.error : null)

  // A saved import chosen from the list, or named in the address.
  useEffect(() => {
    if (!initialSaved || savedKey) return
    const s = saved.find((x) => x.key === initialSaved)
    if (s) applySaved(s)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialSaved, saved])

  function applySaved(s: SavedImport) {
    setSavedKey(s.key)
    setSavedSpec(s.spec)
    setPlan({
      ...EMPTY,
      name: s.spec.name,
      folder: s.spec.last_folder ?? '',
      folders: s.spec.folders,
      collection: s.spec.collection,
      given: s.spec.given ?? {},
      duplicates: { ...DEFAULT_DUPLICATES, ...s.spec.duplicates },
      keep: s.spec.keep,
    })
  }

  async function startScan(folder: string) {
    setError(null)
    setPlan((p) => ({ ...p, folder }))
    try {
      setScanJob((await fileImportsApi.scan(folder)).id)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  async function look(texts: string[]) {
    if (!scan) return false
    setError(null)
    try {
      const { extensions, folders } = plan
      setLayout(
        await fileImportsApi.layout({
          samples: scan.samples,
          extensions,
          folders,
          texts,
        }),
      )
      setPlan((p) => ({
        ...p,
        texts,
        collection: p.collection || (names.length === 1 ? names[0] : ''),
      }))
      return true
    } catch (e) {
      setError(errorMessage(e))
      return false
    }
  }

  async function toFields() {
    if (savedSpec) return toCheck()
    if (await look(plan.texts)) setPhase('fields')
  }

  async function toCheck(next: Plan = plan) {
    setError(null)
    setPhase('check')
    const named = {
      ...next,
      name: next.name || next.folder.split(/[\\/]/).pop()!,
    }
    setPlan(named)
    try {
      setCheckJob((await fileImportsApi.check(specOf(named), named.folder)).id)
    } catch (e) {
      setError(errorMessage(e))
    }
  }

  async function start(confirmBytes?: number, limit?: number) {
    setStarting(true)
    setError(null)
    try {
      const key = savedKey
        ? (await fileImportsApi.updateSaved(savedKey, spec)).key
        : (await fileImportsApi.createSaved(spec)).key
      setSavedKey(key)
      const job = await fileImportsApi.start({
        spec,
        folder: plan.folder,
        confirm_bytes: confirmBytes ?? null,
        limit: limit ?? null,
        saved: key,
      })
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

  const active = phase === 'folder' ? 0 : phase === 'fields' ? 1 : 2
  return (
    <div className="max-w-5xl space-y-6">
      <Stepper steps={STEPS} activeIndex={active} />
      {phase === 'folder' && (
        <FolderStep
          folder={plan.folder}
          onFolder={(f) => void startScan(f)}
          scan={scan}
          scanning={scanning}
          onStop={() => scanJob && void fileImportsApi.stop(scanJob)}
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
          onNext={() => void toFields()}
        />
      )}
      {phase === 'fields' && (
        <FieldsStep
          plan={plan}
          onPlan={setPlan}
          collections={names}
          schemas={schemas}
          layout={layout}
          onTexts={(texts) => void look(texts)}
          problem={whyNot(plan, layout, schemas)}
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
          checking={checking}
          error={error ?? jobError}
          starting={starting}
          onBack={() => setPhase(savedSpec ? 'folder' : 'fields')}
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
