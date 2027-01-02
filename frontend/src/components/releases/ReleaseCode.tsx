import { useState } from 'react'
import { Link } from 'react-router'
import type { Release } from '../../api/releases'
import { useConfirmReleaseCode } from '../../hooks/useReleases'
import { usePermissions } from '../../hooks/useMe'
import { errorMessage } from '../../lib/errors'
import { formatInstantDate } from '../../utils/dates'
import { Button, Card, CheckRow, Select, useToast } from '../ui'
import { codeFileNote } from './codeFiles'

/** Where one file of a release's code is read. */
function codeFileLink(release: string, file: string): string {
  return `/releases/${encodeURIComponent(release)}/code/${file
    .split('/')
    .map(encodeURIComponent)
    .join('/')}`
}

/** The workflow code a release holds: it is published only once someone
 * making it has read the files and confirmed there is no password, key or
 * token in them. Each file the check flagged stays out of every copy
 * unless they say it holds no secret. */
export function ReleaseCode({ release }: { release: Release }) {
  const code = release.code
  const confirm = useConfirmReleaseCode(release.name)
  const { can } = usePermissions()
  const toast = useToast()
  const [looked, setLooked] = useState(false)
  const [include, setInclude] = useState<string[]>([])
  if (!code) return null
  const allowed = can('release')
  return (
    <Card title="Code in this release">
      <ul className="mb-3 space-y-2 text-sm">
        {code.files.map((f) => (
          <li key={f.name} className="flex flex-wrap items-center gap-x-3">
            <Link
              to={codeFileLink(release.name, f.name)}
              // A long path wraps on a narrow screen and never runs off it.
              className="min-w-0 break-all"
            >
              <code>{f.name}</code>
            </Link>
            {codeFileNote(f) && (
              <span className={f.flag ? 'text-danger' : 'text-fg-muted'}>
                {codeFileNote(f)}
              </span>
            )}
            {f.flag &&
              (code.needed ? (
                <Select
                  size="sm"
                  aria-label={`What to do with ${f.name}`}
                  disabled={!allowed}
                  value={include.includes(f.name) ? 'include' : 'leave'}
                  onValue={(v) =>
                    setInclude((now) =>
                      v === 'include'
                        ? [...now, f.name]
                        : now.filter((n) => n !== f.name),
                    )
                  }
                >
                  <option value="leave">Leave out</option>
                  <option value="include">Include, not a secret</option>
                </Select>
              ) : (
                <span className="text-fg-muted">
                  {f.included ? 'Included' : 'Left out'}
                </span>
              ))}
          </li>
        ))}
      </ul>
      {code.needed ? (
        <div className="space-y-2">
          <CheckRow
            checked={looked}
            onChange={setLooked}
            disabled={!allowed}
            title="I have looked at these files"
            description="No password, key or token is written in them"
          />
          <Button
            disabled={!looked || confirm.isPending || !allowed}
            onClick={() =>
              confirm.mutate(
                { hash: code.hash, include },
                { onError: (e) => toast.error(errorMessage(e)) },
              )
            }
          >
            Confirm
          </Button>
        </div>
      ) : (
        <p className="text-sm text-fg-muted">
          Looked at by {code.confirmed_by ?? 'someone'}
          {code.confirmed_at && ` on ${formatInstantDate(code.confirmed_at)}`}.
        </p>
      )}
    </Card>
  )
}
