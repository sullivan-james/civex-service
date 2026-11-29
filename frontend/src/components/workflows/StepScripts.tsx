import { useEffect, useState } from 'react'
import { workflowsApi } from '../../api/workflows'
import { scriptPaths } from '../../utils/stepScripts'
import { Textarea } from '../ui'

/** The files the workflow's steps run (`script:`), edited beside its YAML.
 * What is typed goes to the preview at once (`onChange`), and is saved with
 * the workflow (`saveScripts`). A file that isn't there yet starts empty. */
export function StepScripts({
  content,
  scripts,
  onChange,
}: {
  content: string
  scripts: Record<string, string>
  onChange: (scripts: Record<string, string>) => void
}) {
  const paths = scriptPaths(content)
  const [loaded, setLoaded] = useState<Record<string, string | null>>({})
  const missing = paths.filter((p) => !(p in loaded))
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
  if (paths.length === 0) return null
  return (
    <div className="space-y-3">
      {paths.map((path) => (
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
      ))}
    </div>
  )
}
