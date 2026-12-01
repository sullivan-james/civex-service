import { workflowsApi } from '../api/workflows'

/** The `run.script` paths a workflow's YAML names, each once, in order. A
 * line reading `script: steps/clean.py` (quotes optional). */
export function scriptPaths(yaml: string): string[] {
  const found: string[] = []
  const re = /(?:^|[{,\s])script:\s*["']?([^\s"',}#]+)/g
  for (const line of yaml.split('\n')) {
    if (/^\s*#/.test(line)) continue
    for (const m of line.matchAll(re))
      if (!found.includes(m[1])) found.push(m[1])
  }
  return found
}

/** Save the scripts that were edited. */
export async function saveScripts(scripts: Record<string, string>) {
  for (const [path, text] of Object.entries(scripts))
    await workflowsApi.saveScript(path, text)
}

/** Where a workflow's YAML says it runs: `runs_on: server`, else a device (the
 * default, as civex reads it). */
export function runsOn(yaml: string): 'device' | 'server' {
  const m = /(?:^|[{,])\s*runs_on:\s*["']?(\w+)/m.exec(yaml)
  return m?.[1] === 'server' ? 'server' : 'device'
}

/** The YAML with `runs_on: server` added after `name:` when it names no place:
 * a workflow made on a host runs there. */
export function defaultToServer(yaml: string): string {
  if (/^runs_on:/m.test(yaml)) return yaml
  const name = /^name:.*$/m.exec(yaml)
  if (!name) return `runs_on: server\n${yaml}`
  const end = name.index + name[0].length
  return `${yaml.slice(0, end)}\nruns_on: server${yaml.slice(end)}`
}
