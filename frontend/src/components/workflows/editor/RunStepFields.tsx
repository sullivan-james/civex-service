import { useState } from 'react'
import { Button, Disclosure } from '../../ui'
import { StepCode, useTakenFiles } from './StepCode'
import { portPath, type StarterIo } from '../../../utils/starterCode'
import type { Problems } from '../../../utils/workflowChecks'
import { fileOfRunLine, languageOfFile } from '../../../utils/stepLanguage'

/** How to read the variable `name` in a script of `lang`. */
export function readLine(lang: string, name: string): string {
  if (lang === 'r') return `Sys.getenv("${name}")`
  if (lang === 'python') return `os.environ["${name}"]`
  if (lang === 'node') return `process.env.${name}`
  if (lang === 'julia') return `ENV["${name}"]`
  return `"$${name}"`
}

function CopyLine({ text }: { text: string }) {
  const [copied, setCopied] = useState<'yes' | 'no' | null>(null)
  // The clipboard is not there on a page served without https, and may refuse.
  async function copy() {
    let done: 'yes' | 'no' = 'no'
    try {
      await navigator.clipboard.writeText(text)
      done = 'yes'
    } catch {
      // Said on the button.
    }
    setCopied(done)
  }
  return (
    <span className="flex min-w-0 items-center gap-1">
      <code className="min-w-0 truncate">{text}</code>
      <Button
        size="sm"
        variant="ghost"
        aria-label={`Copy ${text}`}
        onClick={() => void copy()}
      >
        {copied === 'yes'
          ? 'Copied'
          : copied === 'no'
            ? 'Could not copy'
            : 'Copy'}
      </Button>
    </span>
  )
}

/** Where a script finds what it gets and leaves what it gives, and its
 * secrets, each to copy. */
export function ScriptFiles({
  lang,
  io,
  secrets,
}: {
  lang: string
  io: StarterIo
  secrets: string[]
}) {
  const rows = [
    ...io.gets.map((g) => ({
      about: `${g.name} (${g.kind})`,
      text: portPath('in', g),
    })),
    ...io.gives.map((g) => ({
      about: `gives ${g.name}`,
      text: portPath('out', g),
    })),
    ...secrets.map((s) => ({ about: `secret ${s}`, text: readLine(lang, s) })),
  ]
  if (rows.length === 0) return null
  return (
    <Disclosure summary="Where your script finds things">
      <ul className="space-y-1 p-3 text-xs">
        {rows.map((r) => (
          <li
            key={r.about}
            className="flex flex-wrap items-center gap-x-2 [overflow-wrap:anywhere]"
          >
            <span className="text-fg-muted">{r.about}</span>
            <CopyLine text={r.text} />
          </li>
        ))}
      </ul>
    </Disclosure>
  )
}

/** The body of a step that runs a command: the Run line and its script, and
 * where the script finds things. */
export function RunStepFields({
  id,
  run,
  problems,
  failedLine,
  io,
  secrets = [],
  scripts,
  onScripts,
  onChange,
}: {
  id: string
  /** The command. */
  run: string
  problems: Problems
  /** The line of the script a run failed on. */
  failedLine?: number | null
  io: StarterIo
  /** The workflow's secrets, by name. */
  secrets?: string[]
  /** The workflow's files edited and not saved yet, and how to change them. */
  scripts: Record<string, string>
  onScripts: (scripts: Record<string, string>) => void
  onChange: (run: string) => void
}) {
  const file = fileOfRunLine(run, useTakenFiles(scripts))
  return (
    <div className="space-y-3">
      <StepCode
        id={id}
        run={run}
        scripts={scripts}
        onScripts={onScripts}
        error={problems[`${id}/command`]}
        failedLine={failedLine}
        io={io}
        onChange={onChange}
      />
      <ScriptFiles
        lang={file ? languageOfFile(file).id : 'shell'}
        io={io}
        secrets={secrets}
      />
    </div>
  )
}
