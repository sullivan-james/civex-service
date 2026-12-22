import { useState } from 'react'
import type { Release } from '../../api/releases'
import { useConfirmReleaseCode } from '../../hooks/useReleases'
import { usePermissions } from '../../hooks/useMe'
import { errorMessage } from '../../lib/errors'
import { Button, Card, CheckRow, useToast } from '../ui'

/** The workflow code a release holds: it is published only once someone
 * making it has looked at the files and confirmed there is no password, key
 * or token in them. Files the check flagged come first; they are left out
 * of every copy. */
export function ReleaseCode({ release }: { release: Release }) {
  const code = release.code
  const confirm = useConfirmReleaseCode(release.name)
  const { can } = usePermissions()
  const toast = useToast()
  const [looked, setLooked] = useState(false)
  if (!code) return null
  return (
    <Card title="Code in this release">
      <ul className="mb-3 space-y-1 text-sm">
        {code.files.map((f) => (
          <li key={f.name}>
            <code>{f.name}</code>
            {f.flag && (
              <span className="text-danger"> left out: it holds {f.flag}</span>
            )}
          </li>
        ))}
      </ul>
      {code.needed ? (
        <div className="space-y-2">
          <CheckRow
            checked={looked}
            onChange={setLooked}
            disabled={!can('release')}
            title="I have looked at these files"
            description="No password, key or token is written in them"
          />
          <Button
            disabled={!looked || confirm.isPending || !can('release')}
            onClick={() =>
              confirm.mutate(code.hash, {
                onError: (e) => toast.error(errorMessage(e)),
              })
            }
          >
            Confirm
          </Button>
        </div>
      ) : (
        <p className="text-sm text-fg-muted">
          Looked at by {code.confirmed_by ?? 'someone'}
          {code.confirmed_at &&
            ` on ${new Date(code.confirmed_at).toLocaleDateString()}`}
          .
        </p>
      )}
    </Card>
  )
}
