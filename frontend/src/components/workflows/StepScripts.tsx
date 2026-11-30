import { useEffect, useState } from 'react'
import CodeMirror from '@uiw/react-codemirror'
import { workflowsApi } from '../../api/workflows'
import { scriptPaths } from '../../utils/stepScripts'
import { failedAt, failedTheme, languageFor } from '../../utils/editorLanguages'
import { useTheme } from '../../hooks/useTheme'
import { Button, Card, ConfirmDialog, Input } from '../ui'
import { useWorkflowFiles } from './WorkflowFiles'

/** The workflow's files: a list, and a tab for each one open, with colour by
 * kind of file. The files its steps run (`script:`) are in it too. What is
 * typed goes to the preview at once (`onChange`), and is saved with the
 * workflow (`saveScripts`). A file that isn't there yet starts empty. */
export function StepScripts({
  content,
  scripts,
  onChange,
  workflow,
}: {
  content: string
  scripts: Record<string, string>
  onChange: (scripts: Record<string, string>) => void
  /** The saved workflow's name: its files are listed and can be added to. */
  workflow?: string
}) {
  const named = scriptPaths(content)
  const folder = workflow ? `steps/${workflow}/` : null
  const { files, wanted, failure, refresh } = useWorkflowFiles()
  const { resolved } = useTheme()
  const own = folder ? files.map((f) => folder + f) : []
  const all = [...named, ...own.filter((p) => !named.includes(p))]
  const [tabs, setTabs] = useState<string[]>([])
  const [current, setCurrent] = useState<string | null>(null)
  const [adding, setAdding] = useState<string | null>(null)
  const [renaming, setRenaming] = useState<string | null>(null)
  const [removing, setRemoving] = useState(false)
  const [loaded, setLoaded] = useState<Record<string, string | null>>({})

  function show(path: string) {
    setTabs((t) => (t.includes(path) ? t : [...t, path]))
    setCurrent(path)
  }
  // A name in the commands, or a failed run, asked for a file: opened once
  // per ask (state adjusted while rendering, not in an effect).
  const [seen, setSeen] = useState<object | null>(null)
  const ask = wanted ?? failure
  if (folder && ask && ask !== seen) {
    setSeen(ask)
    show(folder + ('file' in ask ? ask.file : ''))
  }
  useEffect(() => {
    if (current && !(current in loaded) && !(current in scripts))
      workflowsApi
        .getScript(current)
        .then((r) => setLoaded((l) => ({ ...l, [current]: r.content })))
        .catch(() => setLoaded((l) => ({ ...l, [current]: null })))
  }, [current, loaded, scripts])

  if (named.length === 0 && !folder) return null
  const label = (p: string) =>
    folder && p.startsWith(folder) ? p.slice(folder.length) : p

  function create() {
    const name = (adding ?? '').trim().replace(/^\/+/, '')
    if (!folder || !name) return
    const path = folder + name
    if (!(path in scripts)) onChange({ ...scripts, [path]: '' })
    setLoaded((l) => ({ ...l, [path]: '' }))
    show(path)
    setAdding(null)
  }
  async function rename(from: string, to: string) {
    const name = to.trim().replace(/^\/+/, '')
    if (!folder || !name || folder + name === from) return setRenaming(null)
    const text = scripts[from] ?? loaded[from] ?? ''
    await workflowsApi.saveScript(folder + name, text)
    await workflowsApi.deleteScript(from).catch(() => {})
    const { [from]: _gone, ...rest } = scripts
    onChange({ ...rest, [folder + name]: text })
    setTabs((t) => t.map((x) => (x === from ? folder + name : x)))
    setCurrent(folder + name)
    setRenaming(null)
    refresh()
  }
  async function remove(path: string) {
    await workflowsApi.deleteScript(path).catch(() => {})
    const { [path]: _gone, ...rest } = scripts
    onChange(rest)
    setTabs((t) => t.filter((x) => x !== path))
    setCurrent(null)
    setRemoving(false)
    refresh()
  }

  const text = current ? (scripts[current] ?? loaded[current] ?? '') : ''
  const markedLine =
    current && folder && failure && current === folder + failure.file
      ? failure.line
      : null

  return (
    <Card
      title={
        <span className="flex items-center gap-2">
          Files
          {folder && (
            <span className="text-xs font-normal text-fg-muted">
              {workflow}/
            </span>
          )}
        </span>
      }
      action={
        folder && adding === null ? (
          <Button size="sm" onClick={() => setAdding('')}>
            New file
          </Button>
        ) : undefined
      }
    >
      <div className="space-y-2">
        {adding !== null && (
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              create()
            }}
          >
            <Input
              autoFocus
              aria-label="File name"
              placeholder="tools/clean.py"
              value={adding}
              onChange={(e) => setAdding(e.target.value)}
            />
            <Button type="submit" size="sm" disabled={!adding.trim()}>
              Add
            </Button>
            <Button size="sm" onClick={() => setAdding(null)}>
              Cancel
            </Button>
          </form>
        )}
        <div className="flex flex-wrap rounded-md border border-border">
          <ul
            aria-label="Files"
            className="w-48 flex-none border-r border-border bg-canvas-subtle p-2"
          >
            {all.map((p) => (
              <li key={p}>
                <button
                  type="button"
                  onClick={() => show(p)}
                  className={`block w-full rounded px-2 py-1 text-left font-mono text-xs ${current === p ? 'bg-accent-subtle' : ''}`}
                >
                  {label(p)}
                </button>
              </li>
            ))}
            {all.length === 0 && (
              <li className="px-2 py-1 text-xs text-fg-muted">No files yet.</li>
            )}
          </ul>
          <div className="min-w-0 flex-1 basis-96">
            <div className="flex flex-wrap items-center gap-1 border-b border-border bg-canvas-subtle px-2 pt-1">
              {tabs.map((p) => (
                <button
                  key={p}
                  type="button"
                  onClick={() => setCurrent(p)}
                  className={`rounded-t border border-b-0 px-3 py-1 font-mono text-xs ${current === p ? 'border-border bg-canvas font-semibold' : 'border-transparent text-fg-muted'}`}
                >
                  {label(p)}
                </button>
              ))}
              <span className="flex-1" />
              {current && folder && current.startsWith(folder) && (
                <>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => setRenaming(label(current))}
                  >
                    Rename
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => setRemoving(true)}
                  >
                    Delete
                  </Button>
                </>
              )}
            </div>
            {renaming !== null && current && (
              <form
                className="flex gap-2 p-2"
                onSubmit={(e) => {
                  e.preventDefault()
                  void rename(current, renaming)
                }}
              >
                <Input
                  autoFocus
                  aria-label="New file name"
                  value={renaming}
                  onChange={(e) => setRenaming(e.target.value)}
                />
                <Button type="submit" size="sm">
                  Rename
                </Button>
                <Button size="sm" onClick={() => setRenaming(null)}>
                  Cancel
                </Button>
              </form>
            )}
            {current ? (
              <CodeMirror
                key={current}
                value={text}
                theme={resolved}
                height="380px"
                aria-label={`Script ${current}`}
                extensions={[
                  ...languageFor(current),
                  failedTheme,
                  ...(markedLine ? [failedAt(markedLine)] : []),
                ]}
                onChange={(v) => onChange({ ...scripts, [current]: v })}
                basicSetup={{ foldGutter: false, highlightActiveLine: false }}
              />
            ) : (
              <p className="p-3 text-sm text-fg-muted">Choose a file.</p>
            )}
          </div>
        </div>
      </div>
      {removing && current && (
        <ConfirmDialog
          title={`Delete ${label(current)}?`}
          body="The file is removed now, not when the workflow is saved."
          confirmLabel="Delete"
          variant="danger"
          onConfirm={() => void remove(current)}
          onClose={() => setRemoving(false)}
        />
      )}
    </Card>
  )
}
