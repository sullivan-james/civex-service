import { useEffect, useState, type MutableRefObject } from 'react'
import { workflowsApi } from '../../../api/workflows'
import { Button, Disclosure, Field, Input, Select } from '../../ui'
import { languageFor } from '../../../utils/editorLanguages'
import { starterCode, type StarterIo } from '../../../utils/starterCode'
import {
  STEP_LANGUAGES,
  fileFor,
  fileOfRunLine,
  inlineWarning,
  languageById,
  languageOfFile,
  languageOfImage,
  looksLike,
  runLine,
} from '../../../utils/stepLanguage'
import type { DraftRun } from '../../../utils/workflowModel'
import { useWorkflowFiles } from '../WorkflowFiles'
import { CommandEditor } from './CommandEditor'

/** A free name for a step's file: `clean.py`, else `clean-2.py`. */
function freeName(
  id: string,
  lang: (typeof STEP_LANGUAGES)[number],
  taken: string[],
) {
  const base = fileFor(id, lang)
  if (!taken.includes(base)) return base
  const dot = base.lastIndexOf('.')
  for (let n = 2; ; n++) {
    const name = `${base.slice(0, dot)}-${n}${base.slice(dot)}`
    if (!taken.includes(name)) return name
  }
}

/** A commands step's code. The code lives in a file of the workflow's folder
 * named after the step, and the step runs it with `python <file>` (or the
 * language's own runner): picking the language and typing makes the file. The
 * run line shows under the code and can be edited under More. Code written
 * inline (YAML by hand) is shown as it is, with one click to move it to a file. */
export function StepCode({
  id,
  run,
  workflowImage,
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
  workflowImage: string
  scripts: Record<string, string>
  onScripts: (scripts: Record<string, string>) => void
  error?: string
  failedLine?: number | null
  insertRef?: MutableRefObject<((text: string) => void) | null>
  /** What the step gets and gives, for the code it can start from. */
  io?: StarterIo
  onChange: (run: DraftRun) => void
}) {
  const { files, folder, failure } = useWorkflowFiles()
  const [picked, setPicked] = useState<string | null>(null)
  const file = fileOfRunLine(run.command, files)
  const path = file && folder ? folder + file : null
  const [loaded, setLoaded] = useState<Record<string, string>>({})
  useEffect(() => {
    if (path && !(path in scripts) && !(path in loaded))
      workflowsApi
        .getScript(path)
        .then((r) => setLoaded((l) => ({ ...l, [path]: r.content ?? '' })))
        .catch(() => setLoaded((l) => ({ ...l, [path]: '' })))
  }, [path, scripts, loaded])

  // Without a folder (a workflow with no name yet) there is nowhere to put a file.
  if (!folder)
    return (
      <Field label="Commands" error={error}>
        <CommandEditor
          value={run.command}
          invalid={!!error}
          failedLine={failedLine}
          insertRef={insertRef}
          onChange={(command) => onChange({ ...run, command })}
        />
      </Field>
    )

  const envLang = languageOfImage(run.image || workflowImage)
  const lang = file ? languageOfFile(file) : languageById(picked ?? envLang.id)
  const text = path ? (scripts[path] ?? loaded[path] ?? '') : ''

  // Code typed in a step with no code yet starts its file.
  function typed(code: string) {
    if (path) return onScripts({ ...scripts, [path]: code })
    if (!code) return
    const name = freeName(id, lang, files)
    onScripts({ ...scripts, [folder + name]: code })
    onChange({ ...run, command: runLine(lang, name) })
  }

  function changeLanguage(next: string) {
    const to = languageById(next)
    setPicked(next)
    if (!file || !path) return
    const name = freeName(id, to, files)
    const { [path]: _old, ...rest } = scripts
    onScripts({ ...rest, [folder + name]: text })
    void workflowsApi.deleteScript(path).catch(() => {})
    onChange({ ...run, command: runLine(to, name) })
  }

  // Code that reads what the step gets and writes what it gives, for the
  // language on screen: offered, never put over what is already written.
  const starter = io ? starterCode(lang.id, io) : null
  function useStarter() {
    if (!starter) return
    if (!text.trim() && !inline) return typed(starter)
    insertRef?.current?.(starter)
  }

  const warning = !file ? inlineWarning(run.command) : null
  const inline = !file && run.command.trim() !== ''
  return (
    <div className="space-y-2">
      <Field label="Code" error={error}>
        <div className="space-y-2">
          {inline ? (
            <CommandEditor
              value={run.command}
              invalid={!!error}
              failedLine={failedLine}
              insertRef={insertRef}
              onChange={(command) => onChange({ ...run, command })}
            />
          ) : (
            <CommandEditor
              label={`${lang.label} code`}
              value={text}
              invalid={!!error}
              failedLine={
                file && failure?.file === file ? failure.line : failedLine
              }
              insertRef={insertRef}
              language={languageFor(file ?? `x.${lang.ext}`)}
              placeholder={`Write ${lang.label} here`}
              onChange={typed}
            />
          )}
          <div className="flex flex-wrap items-center gap-2 text-sm">
            {!inline && (
              <Select
                size="sm"
                aria-label="Language"
                value={lang.id}
                onChange={(e) => changeLanguage(e.target.value)}
              >
                {STEP_LANGUAGES.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.label}
                  </option>
                ))}
              </Select>
            )}
            {file && (
              <span className="text-fg-muted">
                in <code className="text-xs">{file}</code>, run with{' '}
                <code className="text-xs">{run.command}</code>
              </span>
            )}
            {inline && (
              <span className="text-fg-muted">
                Put this code in a file in the step’s folder.
              </span>
            )}
            {starter && !inline && (
              <Button size="sm" variant="ghost" onClick={useStarter}>
                {text.trim()
                  ? 'Insert reading/writing code'
                  : 'Start from working code'}
              </Button>
            )}
          </div>
          <Disclosure summary="How your code reads them">
            <div className="space-y-1 p-3 text-xs text-fg-muted">
              <p>
                Everything under Gets is in the folder named by{' '}
                <code>CIVEX_IN</code>: a table as <code>name.csv</code>, files
                in a folder <code>name/</code>, a value as a file{' '}
                <code>name</code>.
              </p>
              <p>
                Write results the same way into the folder named by{' '}
                <code>CIVEX_OUT</code>; each is kept under its name.
              </p>
            </div>
          </Disclosure>
          {warning && (
            <p role="alert" className="text-sm text-attention">
              {warning}
            </p>
          )}
        </div>
      </Field>
      {!inline && (
        <Disclosure summary="More">
          <div className="p-3">
            <Field label="Run line">
              <Input
                size="sm"
                className="font-mono"
                value={run.command}
                onChange={(e) => onChange({ ...run, command: e.target.value })}
              />
            </Field>
          </div>
        </Disclosure>
      )}
    </div>
  )
}
