import { useEffect, useState, type MutableRefObject } from 'react'
import { workflowsApi } from '../../../api/workflows'
import { Button, Field, Input } from '../../ui'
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
import type { DraftRun } from '../../../utils/workflowModel'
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
  insertRef,
  io,
  onChange,
}: {
  id: string
  run: DraftRun
  scripts: Record<string, string>
  onScripts: (scripts: Record<string, string>) => void
  error?: string
  failedLine?: number | null
  insertRef?: MutableRefObject<((text: string) => void) | null>
  /** What the step gets and gives, for the code a new script starts with. */
  io?: StarterIo
  onChange: (run: DraftRun) => void
}) {
  const { files, folder, failure } = useWorkflowFiles()
  const taken = [
    ...files,
    ...Object.keys(scripts)
      .filter((p) => folder && p.startsWith(folder))
      .map((p) => p.slice(folder?.length ?? 0)),
  ]
  const file = fileOfRunLine(run.command, taken)
  const path = file && folder ? folder + file : null
  const [loaded, setLoaded] = useState<Record<string, string>>({})
  useEffect(() => {
    if (path && !(path in scripts) && !(path in loaded))
      workflowsApi
        .getScript(path)
        .then((r) => setLoaded((l) => ({ ...l, [path]: r.content ?? '' })))
        .catch(() => setLoaded((l) => ({ ...l, [path]: '' })))
  }, [path, scripts, loaded])

  function newScript(lang: StepLanguage) {
    if (!folder) return
    const name = freeName(id, lang, taken)
    onScripts({
      ...scripts,
      [folder + name]: (io && starterCode(lang.id, io)) || '',
    })
    onChange({ ...run, command: fileLine(name) })
  }

  const lang = file ? languageOfFile(file) : null
  const text = path ? (scripts[path] ?? loaded[path] ?? '') : ''
  return (
    <div className="space-y-2">
      <Field label="Run" error={error}>
        <Input
          className="font-mono"
          placeholder="Rscript analyse.R"
          value={run.command}
          invalid={!!error}
          onChange={(e) => onChange({ ...run, command: e.target.value })}
        />
      </Field>
      {!run.command.trim() && folder && (
        <p className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-fg-muted">New script</span>
          {NEW_SCRIPT_LANGUAGES.map((l) => (
            <Button key={l.id} size="sm" onClick={() => newScript(l)}>
              {l.label}
            </Button>
          ))}
        </p>
      )}
      {file && path && lang && (
        <Field label={<code className="text-sm">{file}</code>}>
          <CommandEditor
            label={`${lang.label} code`}
            value={text}
            failedLine={failure?.file === file ? failure.line : failedLine}
            insertRef={insertRef}
            language={languageFor(file)}
            placeholder={`Write ${lang.label} here`}
            onChange={(code) => onScripts({ ...scripts, [path]: code })}
          />
        </Field>
      )}
    </div>
  )
}
