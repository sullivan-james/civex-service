import { useEffect, useRef, useState } from 'react'
import CodeMirror, { EditorView } from '@uiw/react-codemirror'
import { ApiError } from '../../api/client'
import { workflowsApi } from '../../api/workflows'
import { scriptPaths } from '../../utils/stepScripts'
import { failedAt, failedTheme, languageFor } from '../../utils/editorLanguages'
import { useTheme } from '../../hooks/useTheme'
import { errorMessage } from '../../lib/errors'
import { Button, Card, ConfirmDialog, Input, Problem } from '../ui'
import { saveBlob } from '../files/fileFlows'
import { useWorkflowFiles } from './WorkflowFiles'

/** Delete a file; one that was never saved is not there to delete. */
const deleteSaved = (path: string) =>
  workflowsApi.deleteScript(path).catch((e: unknown) => {
    if (!(e instanceof ApiError && e.status === 404)) throw e
  })

// Tab indents in the editor, so the way out by keyboard is Escape, then Tab.
const LEAVE_HINT = 'step-script-leave-hint'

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
  const {
    files,
    binaries,
    error: listError,
    failure,
    refresh,
  } = useWorkflowFiles()
  const picker = useRef<HTMLInputElement>(null)
  const [uploading, setUploading] = useState<string | null>(null)
  // Why the last thing done to a file failed.
  const [problem, setProblem] = useState<string | null>(null)
  const [replacing, setReplacing] = useState<string | null>(null)
  const { resolved } = useTheme()
  const own = folder ? files.map((f) => folder + f) : []
  const binary = new Map(
    folder ? binaries.map((b) => [folder + b.path, b.size] as const) : [],
  )
  const all = [
    ...named,
    ...own.filter((p) => !named.includes(p)),
    ...[...binary.keys()].filter((p) => !named.includes(p)),
  ]
  const [tabs, setTabs] = useState<string[]>([])
  const [current, setCurrent] = useState<string | null>(null)
  const [adding, setAdding] = useState<string | null>(null)
  const [renaming, setRenaming] = useState<string | null>(null)
  const [removing, setRemoving] = useState(false)
  const [removeError, setRemoveError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [loaded, setLoaded] = useState<Record<string, string | null>>({})
  // Files that could not be read: said, never shown as empty, since typing in
  // an empty box and saving would replace what the file holds.
  const [unread, setUnread] = useState<Record<string, unknown>>({})
  // The edits as they are when a request comes back, not when it was sent.
  const latest = useRef(scripts)
  useEffect(() => {
    latest.current = scripts
  }, [scripts])

  function show(path: string) {
    setTabs((t) => (t.includes(path) ? t : [...t, path]))
    setCurrent(path)
  }
  // A failed run names a file: opened once per failure (state adjusted while
  // rendering, not in an effect).
  const [seen, setSeen] = useState<object | null>(null)
  if (folder && failure && failure !== seen) {
    setSeen(failure)
    show(folder + failure.file)
  }
  const isBinary = current !== null && binary.has(current)
  useEffect(() => {
    if (
      current &&
      !isBinary &&
      !(current in loaded) &&
      !(current in scripts) &&
      !(current in unread)
    )
      workflowsApi
        .getScript(current)
        .then((r) => setLoaded((l) => ({ ...l, [current]: r.content })))
        .catch((e: unknown) => setUnread((u) => ({ ...u, [current]: e })))
  }, [current, isBinary, loaded, scripts, unread])

  if (named.length === 0 && !folder) return null
  const size = (n: number) =>
    n >= 1024 * 1024
      ? `${(n / 1024 / 1024).toFixed(1)} MB`
      : `${Math.max(1, Math.round(n / 1024))} KB`

  const forget = <T,>(of: Record<string, T>, path: string) => {
    const { [path]: _gone, ...rest } = of
    return rest
  }

  /** Save a chosen file as `path` (a new file, or the one being replaced). */
  async function upload(path: string, file: File) {
    setUploading(file.name)
    setProblem(null)
    try {
      const saved = await workflowsApi.uploadFile(path, file)
      // The text read or typed before is of the file it replaced: kept, the
      // next save would put it back over the upload.
      if (saved.path in latest.current)
        onChange(forget(latest.current, saved.path))
      setLoaded((l) => forget(l, saved.path))
      setUnread((u) => forget(u, saved.path))
      refresh()
      show(saved.path)
    } catch (e) {
      setProblem(errorMessage(e))
    } finally {
      setUploading(null)
    }
  }
  async function download(path: string) {
    setProblem(null)
    try {
      const blob = await workflowsApi.downloadFile(path)
      saveBlob(blob, path.split('/').pop() ?? 'file')
    } catch (e) {
      setProblem(errorMessage(e))
    }
  }
  const label = (p: string) =>
    folder && p.startsWith(folder) ? p.slice(folder.length) : p

  function create() {
    const name = (adding ?? '').trim().replace(/^\/+/, '')
    if (!folder || !name) return
    // Unlisted, a file of that name would be emptied by the next save.
    if (listError)
      return setProblem(
        'The files here could not be listed, so the name may be taken. Try again first.',
      )
    const path = folder + name
    // One of that name is opened as it is, not emptied.
    if (!all.includes(path)) onChange({ ...scripts, [path]: '' })
    show(path)
    setAdding(null)
  }
  async function rename(from: string, to: string) {
    const name = to.trim().replace(/^\/+/, '')
    if (!folder || !name || folder + name === from) return setRenaming(null)
    setProblem(null)
    if (all.includes(folder + name))
      return setProblem(`There is already a file called ${name}.`)
    const text = scripts[from] ?? loaded[from] ?? ''
    setBusy(true)
    try {
      await workflowsApi.saveScript(folder + name, text)
      await deleteSaved(from)
      onChange({ ...forget(latest.current, from), [folder + name]: text })
      setLoaded((l) => forget(l, from))
      setTabs((t) => t.map((x) => (x === from ? folder + name : x)))
      setCurrent(folder + name)
      setRenaming(null)
    } catch (e) {
      setProblem(errorMessage(e))
    } finally {
      setBusy(false)
      refresh()
    }
  }
  async function remove(path: string) {
    setRemoveError(null)
    setBusy(true)
    try {
      await deleteSaved(path)
      onChange(forget(latest.current, path))
      setLoaded((l) => forget(l, path))
      setTabs((t) => t.filter((x) => x !== path))
      setCurrent(null)
      setRemoving(false)
      refresh()
    } catch (e) {
      setRemoveError(e)
    } finally {
      setBusy(false)
    }
  }

  // Nothing is written in it, or renamed, before what it holds is known.
  const known = !!current && (current in scripts || current in loaded)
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
          <span className="flex gap-2">
            <Button
              size="sm"
              disabled={uploading !== null}
              onClick={() => picker.current?.click()}
            >
              {uploading ? 'Uploading…' : 'Upload'}
            </Button>
            <Button size="sm" onClick={() => setAdding('')}>
              New file
            </Button>
          </span>
        ) : undefined
      }
    >
      <div className="space-y-2">
        <input
          ref={picker}
          type="file"
          className="hidden"
          aria-label="Upload a file"
          onChange={(e) => {
            const file = e.target.files?.[0]
            e.target.value = ''
            if (file && folder) void upload(folder + file.name, file)
          }}
        />
        <input
          type="file"
          className="hidden"
          aria-label="Replace the file"
          id="replace-file"
          onChange={(e) => {
            const file = e.target.files?.[0]
            e.target.value = ''
            if (file && replacing) void upload(replacing, file)
          }}
        />
        <Problem of={problem} />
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
              onValue={setAdding}
            />
            <Button type="submit" size="sm" disabled={!adding.trim()}>
              Add
            </Button>
            <Button type="button" size="sm" onClick={() => setAdding(null)}>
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
                  aria-current={current === p || undefined}
                  className={`block w-full rounded px-2 py-1 text-left font-mono text-xs ${current === p ? 'bg-accent-subtle' : ''}`}
                >
                  {label(p)}
                  {binary.has(p) && (
                    <span className="ml-1 text-fg-muted">
                      {size(binary.get(p) ?? 0)}
                    </span>
                  )}
                </button>
              </li>
            ))}
            {listError ? (
              <li className="px-2 py-1 text-xs">
                <Problem of={listError} className="text-xs" />
                <Button size="sm" variant="link" onClick={refresh}>
                  Try again
                </Button>
              </li>
            ) : (
              all.length === 0 && (
                <li className="px-2 py-1 text-xs text-fg-muted">
                  No files yet.
                </li>
              )
            )}
          </ul>
          <div className="min-w-0 flex-1 basis-96">
            <div className="flex flex-wrap items-center gap-1 border-b border-border bg-canvas-subtle px-2 pt-1">
              {tabs.map((p) => (
                <button
                  key={p}
                  type="button"
                  onClick={() => setCurrent(p)}
                  aria-current={current === p || undefined}
                  className={`rounded-t border border-b-0 px-3 py-1 font-mono text-xs ${current === p ? 'border-border bg-canvas font-semibold' : 'border-transparent text-fg-muted'}`}
                >
                  {label(p)}
                </button>
              ))}
              <span className="flex-1" />
              {current && folder && current.startsWith(folder) && (
                <>
                  {!binary.has(current) && (
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={!known}
                      onClick={() => setRenaming(label(current))}
                    >
                      Rename
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      setRemoveError(null)
                      setRemoving(true)
                    }}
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
                  onValue={setRenaming}
                />
                <Button type="submit" size="sm" disabled={busy}>
                  Rename
                </Button>
                <Button
                  type="button"
                  size="sm"
                  onClick={() => setRenaming(null)}
                >
                  Cancel
                </Button>
              </form>
            )}
            {current && isBinary ? (
              <div className="space-y-3 p-3 text-sm">
                <p>
                  <span className="font-mono">{label(current)}</span> is not
                  editable text ({size(binary.get(current) ?? 0)}). Steps see it
                  at this path in the workflow's folder.
                </p>
                <div className="flex gap-2">
                  <Button size="sm" onClick={() => void download(current)}>
                    Download
                  </Button>
                  <Button
                    size="sm"
                    onClick={() => {
                      setReplacing(current)
                      document.getElementById('replace-file')?.click()
                    }}
                  >
                    Replace
                  </Button>
                </div>
              </div>
            ) : current && !known ? (
              current in unread ? (
                <div className="flex flex-col items-start gap-2 p-3">
                  <Problem of={unread[current]} />
                  <Button
                    size="sm"
                    onClick={() => setUnread((u) => forget(u, current))}
                  >
                    Try again
                  </Button>
                </div>
              ) : (
                <p className="p-3 text-sm text-fg-muted">Loading…</p>
              )
            ) : current ? (
              <CodeMirror
                key={current}
                value={text}
                theme={resolved}
                height="380px"
                extensions={[
                  EditorView.contentAttributes.of({
                    'aria-label': `Script ${current}`,
                    'aria-describedby': LEAVE_HINT,
                  }),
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
            <span id={LEAVE_HINT} className="sr-only">
              Press Escape, then Tab, to leave the editor.
            </span>
          </div>
        </div>
      </div>
      {removing && current && (
        <ConfirmDialog
          title={`Delete ${label(current)}?`}
          body="The file is removed now, not when the workflow is saved."
          confirmLabel="Delete"
          variant="danger"
          error={removeError}
          isPending={busy}
          onConfirm={() => void remove(current)}
          onClose={() => setRemoving(false)}
        />
      )}
    </Card>
  )
}
