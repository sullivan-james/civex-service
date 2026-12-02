import { useState, type MutableRefObject } from 'react'
import { Button, Disclosure } from '../../ui'
import { useWorkflowFiles } from '../WorkflowFiles'
import { StepCode } from './StepCode'
import type { StarterIo } from '../../../utils/starterCode'
import type { DraftRun } from '../../../utils/workflowModel'
import type { Problems } from '../../../utils/workflowChecks'
import { fileOfRunLine, languageOfFile } from '../../../utils/stepLanguage'

/** What a step's command finds in its environment. */
export const SCRIPT_GETS: { name: string; about: string }[] = [
  { name: 'CIVEX_RECORDS', about: 'the records, as JSON' },
  { name: 'CIVEX_IN', about: 'folder of what it is given' },
  { name: 'CIVEX_OUT', about: 'folder for what it gives' },
  { name: 'CIVEX_ARTIFACTS', about: 'folder for files to keep with the run' },
  { name: 'CIVEX_PRIOR_OUT', about: 'folders the steps before it left' },
]

/** How to read the variable `name` in a script of `lang`. */
export function readLine(lang: string, name: string): string {
  if (lang === 'r') return `Sys.getenv("${name}")`
  if (lang === 'python') return `os.environ["${name}"]`
  if (lang === 'node') return `process.env.${name}`
  if (lang === 'julia') return `ENV["${name}"]`
  return `"$${name}"`
}

function CopyLine({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <span className="flex min-w-0 items-center gap-1">
      <code className="min-w-0 truncate">{text}</code>
      <Button
        size="sm"
        variant="ghost"
        aria-label={`Copy ${text}`}
        onClick={() => {
          void navigator.clipboard?.writeText(text)
          setCopied(true)
        }}
      >
        {copied ? 'Copied' : 'Copy'}
      </Button>
    </span>
  )
}

/** The variables a command step gets, each with the line that reads it in
 * the script's language. */
export function ScriptGets({
  lang,
  secrets,
  given,
}: {
  lang: string
  secrets: string[]
  /** The values in the last test (never a secret's). */
  given?: Record<string, string>
}) {
  const rows = [
    ...SCRIPT_GETS,
    ...secrets.map((s) => ({ name: s, about: 'secret' })),
  ]
  return (
    <Disclosure summary="What your script gets">
      <ul className="space-y-1 p-3 text-xs">
        {rows.map((r) => (
          <li
            key={r.name}
            className="flex flex-wrap items-center gap-x-2 [overflow-wrap:anywhere]"
          >
            <span className="font-mono">{r.name}</span>
            <span className="text-fg-muted">{r.about}</span>
            <CopyLine text={readLine(lang, r.name)} />
            {given?.[r.name] !== undefined && r.about !== 'secret' && (
              <span className="w-full font-mono text-fg-muted">
                Last test: {given[r.name]}
              </span>
            )}
          </li>
        ))}
      </ul>
    </Disclosure>
  )
}

/** The body of a step that runs a command: the Run line (and its script),
 * which of the record's files it is given, and what the script gets. */
export function RunStepFields({
  id,
  run,
  fileFields,
  problems,
  failedLine,
  given,
  insertRef,
  io,
  secrets = [],
  scripts,
  onScripts,
  onChange,
}: {
  id: string
  run: DraftRun
  /** The file fields of the record, to give the step only some of. */
  fileFields: { value: string; label: string }[]
  problems: Problems
  /** The line of the script a run failed on. */
  failedLine?: number | null
  /** What the script was given in the last test, by variable. */
  given?: Record<string, string>
  insertRef?: MutableRefObject<((text: string) => void) | null>
  io?: StarterIo
  /** The workflow's secrets, by name. */
  secrets?: string[]
  /** The workflow's files edited and not saved yet, and how to change them. */
  scripts: Record<string, string>
  onScripts: (scripts: Record<string, string>) => void
  onChange: (run: DraftRun) => void
}) {
  const { files, folder } = useWorkflowFiles()
  const taken = [
    ...files,
    ...Object.keys(scripts)
      .filter((p) => folder && p.startsWith(folder))
      .map((p) => p.slice(folder?.length ?? 0)),
  ]
  const file = fileOfRunLine(run.command, taken)
  const lang = file ? languageOfFile(file).id : 'shell'
  const all = run.files.length === 0
  return (
    <div className="space-y-3">
      <StepCode
        id={id}
        run={run}
        scripts={scripts}
        onScripts={onScripts}
        error={problems[`${id}/command`]}
        failedLine={failedLine}
        insertRef={insertRef}
        io={io}
        onChange={onChange}
      />
      {fileFields.length > 0 && (
        <fieldset className="space-y-1">
          <legend className="text-sm">
            Files{' '}
            <span className="text-fg-muted">
              {all ? '· all of the record’s' : ''}
            </span>
          </legend>
          <p className="flex flex-wrap gap-3 text-sm">
            {fileFields.map((f) => (
              <label key={f.value} className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={all || run.files.includes(f.value)}
                  onChange={(e) => {
                    const now = all ? fileFields.map((x) => x.value) : run.files
                    const next = e.target.checked
                      ? [...now, f.value]
                      : now.filter((n) => n !== f.value)
                    onChange({
                      ...run,
                      files: next.length === fileFields.length ? [] : next,
                    })
                  }}
                />
                {f.label}
              </label>
            ))}
          </p>
          {problems[`${id}/files`] && (
            <p className="text-sm text-danger">{problems[`${id}/files`]}</p>
          )}
        </fieldset>
      )}
      <ScriptGets lang={lang} secrets={secrets} given={given} />
    </div>
  )
}
