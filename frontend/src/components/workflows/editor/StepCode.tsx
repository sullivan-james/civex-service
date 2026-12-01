import { useEffect, useState, type MutableRefObject } from 'react'
import { workflowsApi } from '../../../api/workflows'
import { Button, Disclosure, Field, Input } from '../../ui'
import { languageFor } from '../../../utils/editorLanguages'
import { starterCode, type StarterIo } from '../../../utils/starterCode'
import {
  FILE_LANGUAGES,
  defaultImageOf,
  fileFor,
  fileLine,
  fileNameProblem,
  fileOfRunLine,
  inlineWarning,
  languageOfFile,
  languageOfImage,
  type StepLanguage,
} from '../../../utils/stepLanguage'
import type { DraftRun } from '../../../utils/workflowModel'
import { useWorkflowFiles } from '../WorkflowFiles'
import { CommandEditor } from './CommandEditor'

/** A free name for a step's file: `clean.py`, else `clean-2.py`. */
function freeName(id: string, lang: StepLanguage, taken: string[]) {
  const base = fileFor(id, lang)
  if (!taken.includes(base)) return base
  const dot = base.lastIndexOf('.')
  for (let n = 2; ; n++) {
    const name = `${base.slice(0, dot)}-${n}${base.slice(dot)}`
    if (!taken.includes(name)) return name
  }
}

/** A code step with no code yet: pick a language (the file is named after the
 * step) or name the file. Either way it starts with working code. */
function NewCode({
  id,
  suggested,
  taken,
  error,
  onFile,
}: {
  id: string
  suggested: StepLanguage
  taken: string[]
  error?: string
  onFile: (name: string, lang: StepLanguage) => void
}) {
  const [name, setName] = useState('')
  const problem = name.trim() ? fileNameProblem(name.trim()) : null
  const first = FILE_LANGUAGES.find((l) => l.id === suggested.id)
  const ordered = first
    ? [first, ...FILE_LANGUAGES.filter((l) => l !== first)]
    : FILE_LANGUAGES
  return (
    <Field label="Code" error={error}>
      <div className="space-y-2">
        <p className="flex flex-wrap items-center gap-2 text-sm">
          <span>Write it in</span>
          {ordered.map((l, i) => (
            <Button
              key={l.id}
              size="sm"
              variant={i === 0 ? 'primary' : 'default'}
              onClick={() => onFile(freeName(id, l, taken), l)}
            >
              {l.label}
            </Button>
          ))}
        </p>
        <form
          className="flex flex-wrap items-center gap-2 text-sm"
          onSubmit={(e) => {
            e.preventDefault()
            const n = name.trim()
            if (n && !fileNameProblem(n)) onFile(n, languageOfFile(n))
          }}
        >
          <span className="text-fg-muted">or a file</span>
          <Input
            size="sm"
            className="w-48 font-mono"
            aria-label="File name"
            placeholder={fileFor(id, ordered[0])}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <Button size="sm" type="submit" disabled={!name.trim() || !!problem}>
            Use
          </Button>
          {problem && <span className="text-xs text-danger">{problem}</span>}
        </form>
      </div>
    </Field>
  )
}

/** A commands step's code: a file of the workflow's folder (`file: clean.py`),
 * run by what its extension says. A new step asks for the language or the
 * file's name and starts with working code. A step written by hand as a run
 * line (`run: python clean.py`) shows its file the same way and becomes
 * `file:` once its code is edited; code written inline is shown as it is. */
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
  const file = run.file ?? fileOfRunLine(run.command, files)
  const path = file && folder ? folder + file : null
  const [loaded, setLoaded] = useState<Record<string, string>>({})
  useEffect(() => {
    if (path && !(path in scripts) && !(path in loaded))
      workflowsApi
        .getScript(path)
        .then((r) => setLoaded((l) => ({ ...l, [path]: r.content ?? '' })))
        .catch(() => setLoaded((l) => ({ ...l, [path]: '' })))
  }, [path, scripts, loaded])

  const inline = !file && run.command.trim() !== ''
  const commands = (
    <CommandEditor
      value={run.command}
      invalid={!!error}
      failedLine={failedLine}
      insertRef={insertRef}
      onChange={(command) => onChange({ ...run, command })}
    />
  )
  // Without a folder (a workflow with no name yet) there is nowhere to put a file.
  if (!folder)
    return (
      <Field label="Commands" error={error}>
        {commands}
      </Field>
    )

  if (!file && !inline)
    return (
      <NewCode
        id={id}
        suggested={languageOfImage(run.image || workflowImage)}
        taken={files}
        error={error}
        onFile={(name, lang) => {
          // A file already in the folder is used as it is.
          if (!files.includes(name) && !(folder + name in scripts))
            onScripts({
              ...scripts,
              [folder + name]: (io && starterCode(lang.id, io)) || '',
            })
          // A workflow environment for another language would win over the
          // file's own: the step names its language's instead.
          const own = defaultImageOf(name)
          const image =
            !run.image &&
            own &&
            workflowImage &&
            languageOfImage(workflowImage).id !== lang.id
              ? own
              : run.image
          onChange({ ...run, image, file: name, command: fileLine(name) })
        }}
      />
    )

  const lang = file ? languageOfFile(file) : null
  const text = path ? (scripts[path] ?? loaded[path] ?? '') : ''

  function typed(code: string) {
    if (!path || !file) return
    onScripts({ ...scripts, [path]: code })
    // A run line that is just what `file:` would run becomes `file:`.
    if (run.file === undefined && run.command.trim() === fileLine(file))
      onChange({ ...run, file, command: fileLine(file) })
  }

  // Code that reads what the step gets and writes what it gives, for the
  // language on screen: offered, never put over what is already written.
  const starter = io && lang ? starterCode(lang.id, io) : null
  function useStarter() {
    if (!starter) return
    if (!text.trim()) return typed(starter)
    insertRef?.current?.(starter)
  }

  const warning = inline ? inlineWarning(run.command) : null
  return (
    <div className="space-y-2">
      <Field
        label={file ? <code className="text-sm">{file}</code> : 'Code'}
        error={error}
      >
        <div className="space-y-2">
          {!file || !lang ? (
            commands
          ) : (
            <CommandEditor
              label={`${lang.label} code`}
              value={text}
              invalid={!!error}
              failedLine={failure?.file === file ? failure.line : failedLine}
              insertRef={insertRef}
              language={languageFor(file)}
              placeholder={`Write ${lang.label} here`}
              onChange={typed}
            />
          )}
          {(inline || starter) && (
            <div className="flex flex-wrap items-center gap-2 text-sm">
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
          )}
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
      {file && run.file === undefined && (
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
