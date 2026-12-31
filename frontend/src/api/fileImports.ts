import { api } from './client'

/** How one field is read from a file's path (relative to the folder, parts
 * joined by /): patterns tried in order, read as `dtype`. */
export interface FieldRule {
  field: string
  dtype: string
  patterns: string[]
  label?: string | null
  /** Make the field when the import first runs. */
  create?: boolean
  /** Where in the path the value is, said to a person. */
  where?: string
  /** The person's own pattern for the name, and which part of it this reads:
   * the server makes `patterns` from them. */
  shape?: string
  part?: number
}

export type DuplicateCase =
  'same_file_same_values' | 'same_file_other_values' | 'same_values_other_file'

export interface FileImportSpec {
  name: string
  collection: string
  kind: string
  file_field: string
  rules: FieldRule[]
  extensions: string[]
  folders: string[]
  duplicates: Record<DuplicateCase, string>
  /** copy: into Civex storage. track: left where they are, fingerprinted
   * and used from their drive, read only. */
  keep: 'copy' | 'track'
  kind_label?: string | null
  create_file_field?: boolean
  new_collection?: boolean
  last_folder?: string | null
  /** The other sorts of file it takes, each into its own kind and field. */
  also?: ImportSort[]
  /** Only paths this matches. */
  pattern?: string | null
  given?: Given
  tree?: Tree
  /** What the names of files that are records hold, by kind. */
  names?: Record<string, FieldRule[]>
  links?: Record<string, Record<string, Link>>
  /** By text field, names that are another name written differently. */
  same?: Record<string, Record<string, string>>
  /** What was changed in the preview, and the files left out there. */
  edits?: Record<string, Record<string, unknown>>
  skip?: string[]
}

/** What a folder's name, or a part of it, is. */
export interface Choice {
  goes: 'field' | 'file' | 'folder' | 'skip'
  kind?: string
  field?: string
  dtype?: string
  /** It names the record: each folder is one. */
  names?: boolean
  create?: boolean
  label?: string | null
  kind_label?: string | null
  /** The file field holds a list. */
  many?: boolean
  /** The kind a reference field refers to. */
  ref?: string | null
  /** The types of file its field takes; none: any. */
  only?: string[]
}

/** What the folders of a name, those a pattern takes, or all the others in a
 * group are; with `file`, its loose files of the type `match`, or, by pattern,
 * every file so called however deep (`inside`: under a folder so called). */
export interface TreeRow {
  how: 'name' | 'pattern' | 'all'
  match: string
  file: boolean
  inside?: string
  parts: (Choice | null)[]
}

/** Rows by group: '' for the folder chosen, else what the group is inside. */
export type Tree = Record<string, TreeRow[]>

/** The record a name stands for: one there, a new one, or (`{}`) none. */
export interface Link {
  id?: string
  /** What the record is called (the server's answer). */
  name?: string
  new?: boolean
}

export type ImportSort = Pick<
  FileImportSpec,
  | 'kind'
  | 'file_field'
  | 'rules'
  | 'extensions'
  | 'kind_label'
  | 'create_file_field'
  | 'pattern'
>

/** What the paths don't say of the records above, by kind, then for all of
 * them ('') or one (its key in a check): values for a new one, or the record
 * already there that it is. */
export type Given = Record<
  string,
  Record<string, { id?: string; values?: Record<string, unknown> }>
>

export interface Group {
  name: string
  files: number
  bytes: number
}

export interface ScanSummary {
  root: string
  files: number
  bytes: number
  folders: number
  unreadable: number
  extensions: Group[]
  top_folders: Group[]
  loose: Group
  samples: string[]
  seconds: number
  stopped: boolean
}

export interface ProposedField {
  rule: FieldRule
  examples: unknown[]
}

/** One place in the paths a value can be read from, and each way to read it. */
export interface PathPart {
  name: string
  /** Sample files that have it. */
  files: number
  readings: ProposedField[]
}

/** What the folders said so far make of a scanned folder (`domain/folder_tree`). */
export interface Tally {
  folders: number
  files: number
  /** Folders that are records, those alike once. */
  records: number
  /** Files past the one their record's field holds. */
  over: number
  /** Files of a type the field doesn't take. */
  other: number
  /** Folders so called that can't be what the row says. */
  unread?: number
}

export interface FolderItem extends Tally {
  name: string
  /** Loose files of a type (`name`), not a folder. */
  file: boolean
  /** Which of the group's rows it is for; null: nothing says what it is. */
  row: number | null
  types: string[]
  /** What it reads as besides text: date, datetime, integer, float. */
  reads: string[]
}

export interface FolderGroup {
  key: string
  /** The fields said above it (`kind.field`), and the kinds named. */
  within: string[]
  named: string[]
  items: FolderItem[]
  more: number
  /** Folders the file rules leave nothing in. */
  taken: number
  /** The types of file in it that they leave. */
  types: string[]
  rows: Tally[]
  /** By row, what each part of its pattern reads: a few of them. */
  read: string[][][]
}

export interface Look {
  found: {
    groups: FolderGroup[]
    placed: number
    skipped: number
    open: number
    records: {
      kind: string
      name: string
      values: Record<string, string>
      files: number
      inside: Record<string, number>
    }[]
    counts: Record<string, number>
  }
  names: Record<string, PathPart[]>
  /** By kind and field: what is read from a sample of the files' names. */
  read: Record<
    string,
    Record<string, { examples: unknown[]; reads: number; of: number }>
  >
  /** By reference field, each name read and the record it is; null: to be said. */
  links: Record<string, Record<string, Link | null>>
  /** By text field: the names read, those of records there, and those that
   * differ only in capitals, spaces, - or _ (the one to keep first). */
  spelt: Record<string, { names: string[]; there: string[]; alike: string[][] }>
  unplaced: string[]
  /** By kind, the field that names its records. */
  naming: Record<string, string>
  whole: boolean
}

/** The scanned folder itself: where each file goes. */
export interface FolderView {
  lines: {
    path: string
    folder: boolean
    files: number
    is_: string
    /** `kind.field`, `skip` or `open` -> how many files. */
    goes: Record<string, number>
    open: boolean
    more: number
  }[]
  files: number
  goes: Record<string, number>
}

/** The collection as the import would leave it, in a copy. */
export interface Preview {
  id: string
  url: string
  files: number
  limited: boolean
  left: Record<string, number>
}

export interface PreviewState {
  new: Record<string, number>
  there: Record<string, number>
  missing: { kind: string; field: string; records: number }[]
  edits: Record<string, Record<string, unknown>>
  skip: string[]
  kept: number
}

export interface LevelCheck {
  kind: string
  new: number
  there: number
  records: {
    key: string
    name: string
    inside: string
    record_id: string | null
    /** Required fields its path doesn't give. */
    needs: string[]
  }[]
  /** Required fields no path gives. */
  needs: string[]
}

export interface RoomSummary {
  connected_bytes: number
  offline_bytes: number
  offline: string[]
  offline_unknown: string[]
}

export interface ImportCheck {
  files: number
  bytes: number
  unfit: number
  unfit_groups: { reason: string; files: number; examples: string[] }[]
  left_out: number
  room: RoomSummary | null
  sends_to_host_bytes: number
  read_rate: number | null
  estimate_seconds: number | null
  confirm_above: number
  problems: string[]
  warnings: string[]
  stopped: boolean
  /** The files are read where they are, not copied. */
  track: boolean
  /** The records above the files' own, the top kind first. */
  levels: LevelCheck[]
}

export interface ImportRun {
  id: string
  folder: string
  spec: FileImportSpec
  saved: string | null
  status: 'running' | 'stopped' | 'done' | 'failed'
  started: number
  finished: number | null
  checkpoint: string | null
  limit: number | null
  total_files: number
  total_bytes: number
  done_files: number
  done_bytes: number
  /** Files by what became of them: added, replaced, skipped, left, unfit, failed. */
  counts: Record<string, number>
  error: string | null
  /** False while the run is still counting what it will copy. */
  counted: boolean
  /** Changes made in the preview that could not be made. */
  not_set?: string[]
  confirmed_bytes: number | null
  /** Stopped to have this size confirmed before copying. */
  needs_confirm: number | null
}

export interface ImportJob<R = unknown> {
  id: string
  kind:
    | 'scan'
    | 'check'
    | 'preview'
    | 'run'
    | 'decide'
    | 'check_drive'
    | 'pick_drive'
    | 'untrack'
    | 'accept_changes'
  run_id: string | null
  status: 'running' | 'done' | 'failed' | 'stopped'
  progress: unknown
  result: R | null
  error: string | null
}

export interface SavedImport {
  key: string
  spec: FileImportSpec
  runs: number
  last_run: ImportRun | null
}

export interface RunFile {
  path: string
  size: number
  state: string
  case: DuplicateCase | null
  reason: string | null
  values: Record<string, unknown> | null
  record_id: string | null
}

const base = '/file-imports'

export const fileImportsApi = {
  saved: () => api.get<SavedImport[]>(base),
  createSaved: (spec: FileImportSpec) =>
    api.post<{ key: string }>(`${base}/saved`, spec),
  updateSaved: (key: string, spec: FileImportSpec) =>
    api.put<{ key: string }>(`${base}/saved/${encodeURIComponent(key)}`, spec),
  scan: (folder: string) =>
    api.post<ImportJob<ScanSummary>>(`${base}/scan`, { folder }),
  look: (scan: string, spec: FileImportSpec) =>
    api.post<Look>(`${base}/look`, { scan, spec }),
  view: (scan: string, spec: FileImportSpec, opened: string[], show: string) =>
    api.post<FolderView>(`${base}/view`, { scan, spec, opened, show }),
  preview: (spec: FileImportSpec, folder: string) =>
    api.post<ImportJob<Preview>>(`${base}/preview`, { spec, folder }),
  previewState: (id: string) => api.get<PreviewState>(`${base}/preview/${id}`),
  check: (spec: FileImportSpec, folder: string) =>
    api.post<ImportJob<ImportCheck>>(`${base}/check`, { spec, folder }),
  start: (body: {
    spec: FileImportSpec
    folder: string
    confirm_bytes?: number | null
    limit?: number | null
    saved?: string | null
  }) => api.post<ImportJob<ImportRun>>(`${base}/runs`, body),
  run: (id: string) => api.get<ImportRun>(`${base}/runs/${id}`),
  resume: (id: string, confirmBytes?: number | null) =>
    api.post<ImportJob<ImportRun>>(`${base}/runs/${id}/resume`, {
      confirm_bytes: confirmBytes ?? null,
    }),
  files: (id: string, kase?: DuplicateCase, after = '') => {
    const q = new URLSearchParams({ after })
    if (kase) q.set('case', kase)
    return api.get<RunFile[]>(`${base}/runs/${id}/files?${q}`)
  },
  decide: (id: string, kase: DuplicateCase, choice: string) =>
    api.post<ImportJob>(`${base}/runs/${id}/decide`, { case: kase, choice }),
  jobs: () => api.get<ImportJob[]>(`${base}/jobs`),
  job: <R>(id: string) => api.get<ImportJob<R>>(`${base}/jobs/${id}`),
  stop: (id: string) => api.post<ImportJob>(`${base}/jobs/${id}/stop`, {}),
}

/** The one place the wording of each duplicate case and choice lives. */
export const DUPLICATE_CASES: {
  id: DuplicateCase
  label: string
  choices: { value: string; label: string }[]
}[] = [
  {
    id: 'same_file_same_values',
    label: 'Already in, same values',
    choices: [
      { value: 'skip', label: 'Skip' },
      { value: 'add', label: 'Add again' },
    ],
  },
  {
    id: 'same_file_other_values',
    label: 'Already in, other values',
    choices: [
      { value: 'leave', label: 'Leave out, I decide' },
      { value: 'add', label: 'Add' },
    ],
  },
  {
    id: 'same_values_other_file',
    label: 'Changed file (same values)',
    choices: [
      { value: 'leave', label: 'Leave out, I decide' },
      { value: 'replace', label: 'Replace the file' },
      { value: 'add', label: 'Add as new' },
    ],
  },
]
