import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import { workflowsApi } from '../../api/workflows'

/** Where a run stopped in one of the workflow's files. */
export interface FailedPlace {
  file: string
  line: number
}

interface Value {
  /** The workflow's own files, as the commands name them (relative to its folder). */
  files: string[]
  /** Where they are kept (`steps/<workflow>/`), null while there is no name. */
  folder: string | null
  /** Files that are not editable text, relative to the folder: downloaded, replaced
   * or deleted, never edited. */
  binaries: { path: string; size: number }[]
  /** The file a click asked to open (a new object for each ask). */
  wanted: { file: string } | null
  open: (file: string) => void
  failure: FailedPlace | null
  setFailure: (f: FailedPlace | null) => void
  /** Forget a file the panel removed or renamed. */
  refresh: () => void
}

const Ctx = createContext<Value>({
  files: [],
  folder: null,
  binaries: [],
  wanted: null,
  open: () => {},
  failure: null,
  setFailure: () => {},
  refresh: () => {},
})

export const useWorkflowFiles = () => useContext(Ctx)

/** The workflow's own files, shared by the commands (names that open a file),
 * the Files panel and a run's error (the file and line it names). */
export function WorkflowFilesProvider({
  workflow,
  scripts,
  children,
}: {
  /** The saved workflow's name; none while it is new. */
  workflow?: string
  /** Files edited and not saved yet, by path under `_civex/`. */
  scripts: Record<string, string>
  children: ReactNode
}) {
  const folder = workflow ? `steps/${workflow}/` : null
  const [listed, setListed] = useState<string[]>([])
  const [bins, setBins] = useState<{ path: string; size: number }[]>([])
  const [wanted, setWanted] = useState<{ file: string } | null>(null)
  const open = (file: string) => setWanted({ file })
  const [failure, setFailure] = useState<FailedPlace | null>(null)
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (!workflow) return
    let live = true
    workflowsApi
      .files(workflow)
      .then((r) => {
        if (!live) return
        setListed(r.files ?? [])
        setBins(r.binaries ?? [])
      })
      .catch(() => {})
    return () => {
      live = false
    }
  }, [workflow, tick])
  const value = useMemo<Value>(() => {
    const all = new Set([
      ...listed,
      ...Object.keys(scripts).filter((p) => folder && p.startsWith(folder)),
    ])
    return {
      folder,
      files: folder ? [...all].map((p) => p.slice(folder.length)).sort() : [],
      binaries: folder
        ? bins.map((b) => ({ path: b.path.slice(folder.length), size: b.size }))
        : [],
      wanted,
      open,
      failure,
      setFailure,
      refresh: () => setTick((t) => t + 1),
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [listed, bins, scripts, folder, wanted, failure])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}
