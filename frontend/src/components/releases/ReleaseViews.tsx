import type { Release } from '../../api/releases'
import { useCorrectRelease } from '../../hooks/useReleases'
import { usePermissions } from '../../hooks/useMe'
import { errorMessage } from '../../lib/errors'
import { Card, CheckRow, useToast } from '../ui'

/** Which formats (views) a release comes in: one row each, saved on the
 * release as it is ticked, so every download and deposit of it gives the
 * same set. `release.json` and `CITATION.cff` always come too. Below them,
 * one switch for the whole release: whether descriptions go with them. */
export function ReleaseViews({ release }: { release: Release }) {
  const correct = useCorrectRelease(release.name)
  const { can, why } = usePermissions()
  const toast = useToast()
  const allowed = can('release') && !release.yanked_at
  const chosen = new Set(release.views)

  const save = (body: { views?: string[]; descriptions?: boolean }) =>
    correct.mutate(body, { onError: (e) => toast.error(errorMessage(e)) })
  const toggle = (key: string, on: boolean) =>
    save({
      views: release.view_options
        .map((v) => v.key)
        .filter((k) => (k === key ? on : chosen.has(k))),
    })

  return (
    <Card title="Formats">
      <div
        className="space-y-2"
        title={allowed ? undefined : why('release') || undefined}
      >
        {release.view_options.map((v) => {
          const problems = release.view_problems[v.key] ?? []
          return (
            <CheckRow
              key={v.key}
              checked={chosen.has(v.key)}
              onChange={(on) => toggle(v.key, on)}
              disabled={!allowed || correct.isPending}
              title={v.label}
              description={
                problems.length && chosen.has(v.key)
                  ? `${v.line}. Left out for now: ${problems.join('; ')}.`
                  : v.line
              }
            />
          )
        })}
        <CheckRow
          checked={release.descriptions}
          onChange={(on) => save({ descriptions: on })}
          disabled={!allowed || correct.isPending}
          title="Include field descriptions"
          description="What each kind and field means, in every format"
        />
      </div>
    </Card>
  )
}
