import { useEffect, useState } from 'react'
import { workflowsApi } from '../../../api/workflows'
import { Button, Field, Problem, TextField } from '../../ui'
import { languageFor } from '../../../utils/editorLanguages'
import { starterCode, type StarterIo } from '../../../utils/starterCode'
import {
  STEP_LANGUAGES,
  fileFor,
  fileLine,
  fileOfRunLine,
  languageOfFile,
  type StepLanguage,
} from '../../../utils/stepLanguage'
import { useWorkflowFiles } from '../WorkflowFiles'
import { CommandEditor } from './CommandEditor'

/** The languages "New script" offers, in order. */
export const NEW_SCRIPT_LANGUAGES: StepLanguage[] = ['r', 'python', 'shell']
  .map((id) => STEP_LANGUAGES.find((l) => l.id === id))
  .filter((l): l is StepLanguage => !!l)

/** A free name for a step's script: `clean.py`, else `clean-2.py`. */
export function freeName(id: string, lang: StepLanguage, taken: string[]) {
  const base = fileFor(id, lang)
  if (!taken.includes(base)) return base
  const dot = base.lastIndexOf('.')
  for (let n = 2; ; n++) {
    const name = `${base.slice(0, dot)}-${n}${base.slice(dot)}`
    if (!taken.includes(name)) return name
  }
}

/** The files of the workflow's folder, with those edited and not saved yet. */
export function useTakenFiles(scripts: Record<string, string>): string[] {
  const { files, folder } = useWorkflowFiles()
  return [
    ...files,
    ...Object.keys(scripts)
      .filter((p) => folder && p.startsWith(folder))
      .map((p) => p.slice(folder?.length ?? 0)),
  ]
}

/** A command step's code: one Run line. "New script" makes a file in the
 * workflow's folder (`steps/<workflow>/`) with code that works and fills the
 * line; a line that runs one of the workflow's files opens that file here. */
export function StepCode({
  id,
  run,
  scripts,
  onScripts,
  error,
  failedLine,
  io,
  onChange,
}: {
  id: string
  /** The command. */
  run: string
  scripts: Record<string, string>
  onScripts: (scripts: Record<string, string>) => void
  error?: string
  failedLine?: number | null
  /** What the step gets and gives, for the code a new script starts with. */
  io?: StarterIo
  onChange: (run: string) => void
}) {
  const { folder, failure, error: listError, refresh } = useWorkflowFiles()
  const taken = useTakenFiles(scripts)
  const file = fileOfRunLine(run, taken)
  const path = file && folder ? folder + file : null
  const [loaded, setLoaded] = useState<Record<string, string>>({})
  // Files that could not be read: said, never shown as empty, since typing in
  // an empty box and saving would replace what the file holds.
  const [unread, setUnread] = useState<Record<string, unknown>>({})
  useEffect(() => {
    if (path && !(path in scripts) && !(path in loaded) && !(path in unread))
      workflowsApi
        .getScript(path)
        .then((r) => setLoaded((l) => ({ ...l, [path]: r.content ?? '' })))
        .catch((e: unknown) => setUnread((u) => ({ ...u, [path]: e })))
  }, [path, scripts, loaded, unread])

  function newScript(lang: StepLanguage) {
    if (!folder) return
    const name = freeName(id, lang, taken)
    onScripts({
      ...scripts,
      [folder + name]: (io && starterCode(lang.id, io)) || '',
    })
    onChange(fileLine(name))
  }

  const lang = file ? languageOfFile(file) : null
  const text = path ? (scripts[path] ?? loaded[path] ?? '') : ''
  return (
    <div className="space-y-2">
      <TextField
        label="Run"
        error={error}
        className="font-mono"
        placeholder="Rscript analyse.R"
        value={run}
        invalid={!!error}
        onValue={onChange}
      />
      {!run.trim() && folder && (
        <p className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-fg-muted">New script</span>
          {NEW_SCRIPT_LANGUAGES.map((l) => (
            <Button
              key={l.id}
              size="sm"
              // Unlisted, the name it takes could be another file's.
              disabled={!!listError}
              onClick={() => newScript(l)}
            >
              {l.label}
            </Button>
          ))}
        </p>
      )}
      {!run.trim() && folder && !!listError && (
        <div className="flex flex-col items-start gap-2 text-sm">
          <Problem of={listError} />
          <Button type="button" size="sm" onClick={refresh}>
            Try again
          </Button>
        </div>
      )}
      {file && path && lang && (
        <Field label={<code className="text-sm">{file}</code>}>
          {path in scripts || path in loaded ? (
            <CommandEditor
              label={`${lang.label} code`}
              value={text}
              failedLine={failure?.file === file ? failure.line : failedLine}
              language={languageFor(file)}
              placeholder={`Write ${lang.label} here`}
              onChange={(code) => onScripts({ ...scripts, [path]: code })}
            />
          ) : path in unread ? (
            <div className="flex flex-col items-start gap-2">
              <Problem of={unread[path]} />
              <Button
                size="sm"
                onClick={() => setUnread(({ [path]: _gone, ...rest }) => rest)}
              >
                Try again
              </Button>
            </div>
          ) : (
            <p className="text-sm text-fg-muted">Loading…</p>
          )}
        </Field>
      )}
    </div>
  )
}
