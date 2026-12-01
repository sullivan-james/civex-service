import { Disclosure } from '../ui'
import { GLOSSARY } from '../../utils/glossary'

const LABELS: Record<string, string> = {
  where: 'Ran on',
  shell_version: 'shell version',
}

/** What a step ran in, folded: an image and its digest, or this machine's own
 * tools. Nothing when there are no facts. */
export default function StepEnvironment({
  environment,
}: {
  environment?: Record<string, unknown> | null
}) {
  const rows = Object.entries(environment ?? {}).filter(
    ([, v]) => typeof v === 'string' && v !== '',
  ) as [string, string][]
  if (rows.length === 0) return null
  return (
    <Disclosure summary={<span>{GLOSSARY.environment}</span>}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 px-4 py-3 text-xs">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-fg-muted">
              {LABELS[k] ?? k.replace('_', ' ')}
            </dt>
            <dd className="break-all font-mono">{v}</dd>
          </div>
        ))}
      </dl>
    </Disclosure>
  )
}
