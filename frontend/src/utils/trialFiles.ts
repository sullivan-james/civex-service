import type {
  StepExecution,
  TrialFieldChange,
  TrialFilePreview,
  TrialRecordChange,
} from '../api/workflows'
import type { RunNote, RunStepDetail, StepBuilt } from '../api/workflows'

/** One file a trial would store or drop, read from the file values of the
 * field it sits in (name, size and hash), so a host needs to send nothing
 * extra for it. */
export interface TrialFile {
  field: string
  label: string
  action: 'added' | 'replaced' | 'removed'
  filename: string
  size: number | null
  sha256: string
  kind: string
  /** For a replaced file: the name it had. */
  was?: string
  preview?: TrialFilePreview
}

interface Ref {
  sha256: string
  filename: string
  size: number | null
}

function refsOf(value: unknown): Ref[] {
  if (Array.isArray(value)) return value.flatMap(refsOf)
  if (value && typeof value === 'object') {
    const v = value as Record<string, unknown>
    if (typeof v.sha256 === 'string' && typeof v.filename === 'string')
      return [
        {
          sha256: v.sha256,
          filename: v.filename,
          size: typeof v.size === 'number' ? v.size : null,
        },
      ]
  }
  return []
}

const KINDS: [string, string[]][] = [
  ['Image', ['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'tif', 'tiff', 'bmp']],
  ['Table', ['csv', 'tsv', 'xlsx', 'xls', 'parquet']],
  ['Text', ['txt', 'md', 'log', 'json', 'yaml', 'yml', 'py', 'xml']],
  ['PDF', ['pdf']],
  ['Audio', ['wav', 'mp3', 'flac', 'ogg', 'm4a']],
  ['Video', ['mp4', 'mov', 'avi', 'mkv', 'webm']],
  ['Archive', ['zip', 'tar', 'gz', 'tgz', '7z']],
]

/** What sort of file a name is, in a word, from its extension. */
export function fileKind(filename: string): string {
  const ext = filename.split('.').pop()?.toLowerCase() ?? ''
  return filename.includes('.')
    ? (KINDS.find(([, exts]) => exts.includes(ext))?.[0] ?? 'File')
    : 'File'
}

/** The files one change would add, replace or drop, and the values that are
 * not files. A file field that only kept the same files is in neither. */
export function fileChanges(change: TrialRecordChange): {
  files: TrialFile[]
  rest: TrialFieldChange[]
} {
  const files: TrialFile[] = []
  const rest: TrialFieldChange[] = []
  for (const f of change.fields) {
    const before = refsOf(f.before)
    const after = refsOf(f.after)
    if (before.length === 0 && after.length === 0) {
      rest.push(f)
      continue
    }
    const had = new Set(before.map((r) => r.sha256))
    const has = new Set(after.map((r) => r.sha256))
    const single = !Array.isArray(f.after) && !Array.isArray(f.before)
    const make = (
      r: Ref,
      action: TrialFile['action'],
      was?: string,
    ): TrialFile => ({
      field: f.field,
      label: f.label,
      action,
      filename: r.filename,
      size: r.size,
      sha256: r.sha256,
      kind: fileKind(r.filename),
      was,
      preview: action === 'removed' ? undefined : change.previews?.[r.sha256],
    })
    for (const r of after)
      if (!had.has(r.sha256))
        files.push(
          make(
            r,
            single && before.length > 0 ? 'replaced' : 'added',
            single ? before[0]?.filename : undefined,
          ),
        )
    for (const r of before)
      if (!has.has(r.sha256) && !(single && after.length > 0))
        files.push(make(r, 'removed'))
  }
  return { files, rest }
}

/** The file a skipped record is missing, from the note a step leaves
 * (`<file> is not on the host yet`). */
const NOT_ON_HOST = /^skipped: (.+) is not on the host yet$/

/** What each step flagged (`civex warn` / `civex fail`), as a run lists them,
 * with the records a step left out because a file it needed is not on the host
 * yet kept apart. */
export function stepNotes(steps: StepExecution[]): {
  notes: RunNote[]
  notOnHost: { record: string | null; file: string }[]
} {
  const notes: RunNote[] = []
  const notOnHost: { record: string | null; file: string }[] = []
  for (const st of steps) {
    const raw = st.outputs?.warnings
    if (!Array.isArray(raw)) continue
    for (const w of raw as Record<string, unknown>[]) {
      const message = String(w?.message ?? '')
      const record = typeof w?.record === 'string' ? w.record : null
      const missing = NOT_ON_HOST.exec(message)
      if (missing) notOnHost.push({ record, file: missing[1] })
      else
        notes.push({
          level: w?.level === 'fail' ? 'fail' : 'warn',
          step: st.step_id,
          message,
          record,
        })
    }
  }
  return { notes, notOnHost }
}

/** A preview image is shown only if it is a data URL of a raster type. */
export const SAFE_IMAGE =
  /^data:image\/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=]+$/

/** A trial's steps as a run's steps, for the same step blocks: its log, the
 * runner's notes and its setup output apart, and what a host says of how its
 * environment was made (`built`) and the wait before it. */
export function trialSteps(steps: StepExecution[]): RunStepDetail[] {
  const strings = (v: unknown) =>
    Array.isArray(v) ? v.map((x) => String(x)) : undefined
  return steps.map((st) => {
    const host = st as StepExecution & {
      built?: StepBuilt | null
      waited_seconds?: number | null
      prepared_seconds?: number | null
    }
    const env: Record<string, string> = {}
    const raw = st.outputs?.environment
    if (raw && typeof raw === 'object')
      for (const [k, v] of Object.entries(raw))
        if (typeof v === 'string' && v) env[k] = v
    return {
      step_id: st.step_id,
      plugin: st.plugin,
      status: st.status,
      duration_seconds: st.duration_seconds ?? 0,
      error: st.error,
      depends_on: st.depends_on,
      log: strings(st.outputs?.log),
      notes: strings(st.outputs?.notes),
      setup_log: strings(st.outputs?.setup_log),
      environment: env,
      built: host.built ?? null,
      waited_seconds: host.waited_seconds ?? null,
      prepared_seconds: host.prepared_seconds ?? null,
    }
  })
}
