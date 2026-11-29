import { workflowsApi } from '../api/workflows'

/** The `run.script` paths a workflow's YAML names, each once, in order. A
 * line reading `script: steps/clean.py` (quotes optional). */
export function scriptPaths(yaml: string): string[] {
  const found: string[] = []
  for (const line of yaml.split('\n')) {
    const m = /^\s*(?:-\s+)?script:\s*["']?([^\s"'#]+)["']?\s*(?:#.*)?$/.exec(
      line,
    )
    if (m && !found.includes(m[1])) found.push(m[1])
  }
  return found
}

/** Save the scripts that were edited. */
export async function saveScripts(scripts: Record<string, string>) {
  for (const [path, text] of Object.entries(scripts))
    await workflowsApi.saveScript(path, text)
}
