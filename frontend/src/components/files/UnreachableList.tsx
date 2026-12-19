import type { UnavailableGroup } from '../../api/fileAccess'
import { useHostedFiles } from '../../hooks/useFeatures'
import { missingOnHub, TEMPORARILY_UNAVAILABLE } from '../../utils/hostedFiles'
import { useVolumeLabel } from '../../hooks/useStore'

const plural = (n: number, word: string) =>
  `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`

/** What can't be reached, by drive, in the drive's own words, with what to do. */
export function UnreachableList({ groups }: { groups: UnavailableGroup[] }) {
  const hosted = useHostedFiles()
  const name = useVolumeLabel()
  return (
    <ul className="space-y-3 text-sm">
      {groups.map((g) => (
        <li key={`${g.volume}-${g.reason}`}>
          {hosted ? (
            // On a host there are no drives to name: not there yet, or out of
            // reach for now.
            <>
              <p className="font-medium text-fg">{plural(g.files, 'file')}</p>
              <p className="text-fg-muted">
                {g.volume ? TEMPORARILY_UNAVAILABLE : missingOnHub(g.reason)}
              </p>
            </>
          ) : (
            <>
              <p className="font-medium text-fg">
                {plural(g.files, 'file')}{' '}
                {g.volume
                  ? `on “${name(g.volume)}”`
                  : 'not stored on any known drive'}
              </p>
              {g.reason && <p className="text-fg-muted">{g.reason}</p>}
              {g.fix && <p className="text-fg">{g.fix}</p>}
            </>
          )}
          {g.records.length > 0 && (
            <p className="text-xs text-fg-muted">
              {g.records.join(', ')}
              {g.files > g.records.length ? ', …' : ''}
            </p>
          )}
        </li>
      ))}
    </ul>
  )
}
