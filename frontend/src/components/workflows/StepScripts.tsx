import { useEffect, useState } from 'react'
import { workflowsApi } from '../../api/workflows'
import { scriptPaths } from '../../utils/stepScripts'
import { Button, Input, Textarea } from '../ui'

/** The files the workflow's steps run (`script:`), edited beside its YAML, and
 * the workflow's own files (`steps/<name>/`, checked out where each step runs).
 * What is typed goes to the preview at once (`onChange`), and is saved with
 * the workflow (`saveScripts`). A file that isn't there yet starts empty. */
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
  const [listed, setListed] = useState<string[]>([])
  const [open, setOpen] = useState<string[]>([])
  const [adding, setAdding] = useState<string | null>(null)
  const [loaded, setLoaded] = useState<Record<string, string | null>>({})

  useEffect(() => {
    if (!workflow) return
    let live = true
    workflowsApi
      .files(workflow)
      .then((r) => live && setListed(r.files))
      .catch(() => {})
    return () => {
      live = false
    }
  }, [workflow])

  const own = folder
    ? [
        ...new Set([
          ...listed,
          ...Object.keys(scripts).filter((p) => p.startsWith(folder)),
        ]),
      ]
        .filter((p) => !named.includes(p))
        .sort()
    : []
  const shown = [...named, ...open.filter((p) => !named.includes(p))]
  const missing = shown.filter((p) => !(p in loaded))
  const key = missing.join('\n')
  useEffect(() => {
    let live = true
    for (const path of key ? key.split('\n') : [])
      workflowsApi
        .getScript(path)
        .then((r) => live && setLoaded((l) => ({ ...l, [path]: r.content })))
        .catch(() => live && setLoaded((l) => ({ ...l, [path]: null })))
    return () => {
      live = false
    }
  }, [key])
  if (named.length === 0 && !folder) return null

  function create() {
    const name = (adding ?? '').trim().replace(/^\/+/, '')
    if (!folder || !name) return
    const path = folder + name
    if (!(path in scripts)) onChange({ ...scripts, [path]: '' })
    setLoaded((l) => ({ ...l, [path]: '' }))
    setOpen((o) => (o.includes(path) ? o : [...o, path]))
    setAdding(null)
  }

  const box = (path: string) => (
    <label key={path} className="block space-y-1">
      <span className="font-mono text-xs text-fg-muted">{path}</span>
      <Textarea
        size="sm"
        rows={10}
        spellCheck={false}
        className="font-mono"
        aria-label={`Script ${path}`}
        value={scripts[path] ?? loaded[path] ?? ''}
        onChange={(e) => onChange({ ...scripts, [path]: e.target.value })}
      />
    </label>
  )

  return (
    <div className="space-y-3">
      {named.map(box)}
      {folder && (
        <div className="space-y-2">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-fg-muted">Files</span>
            {adding === null && (
              <Button size="sm" onClick={() => setAdding('')}>
                New file
              </Button>
            )}
          </div>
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
          {own.map((path) =>
            open.includes(path) ? (
              box(path)
            ) : (
              <Button
                key={path}
                variant="link"
                size="sm"
                className="font-mono"
                onClick={() => setOpen((o) => [...o, path])}
              >
                {path.slice(folder.length)}
              </Button>
            ),
          )}
        </div>
      )}
    </div>
  )
}
