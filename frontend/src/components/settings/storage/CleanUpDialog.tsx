import { countOf } from '../../../lib/utils'
import { useEffect, useRef, useState } from 'react'
import type { GCReport } from '../../../api/store'
import { useRunGC, useVolumeLabel } from '../../../hooks/useStore'
import { formatSize } from '../../../utils/storage'
import {
  FormDialog,
  Button,
  Disclosure,
  InfoTip,
  Spinner,
  TextField,
  Problem,
} from '../../ui'

const DEFAULT_GRACE_DAYS = 14

/** Free the space taken by stored files nothing uses, on one volume or all of
 * them. It looks first, on its own, and says what it found in plain words; one
 * button then deletes exactly that. Used from a volume's page (`volume` set)
 * and from Tasks (every volume), so the two can't disagree. */
export function CleanUpDialog({
  volume,
  onClose,
}: {
  volume?: string
  onClose: () => void
}) {
  const gc = useRunGC()
  const [graceDays, setGraceDays] = useState(String(DEFAULT_GRACE_DAYS))
  const [report, setReport] = useState<GCReport | null>(null)
  const [freed, setFreed] = useState<GCReport | null>(null)
  const started = useRef(false)

  // An empty box is not "0 days", which would keep nothing.
  const valid = /^\d+$/.test(graceDays.trim())
  const days = Number(graceDays)
  const name = useVolumeLabel()
  const where = volume ? `on '${name(volume)}'` : 'on any drive'

  function look() {
    if (!valid) return
    setReport(null)
    setFreed(null)
    gc.mutate(
      { apply: false, grace_days: days, volume },
      { onSuccess: setReport },
    )
  }

  function deleteThem() {
    gc.mutate(
      { apply: true, grace_days: days, volume },
      {
        onSuccess: (r) => {
          setFreed(r)
          setReport(null)
        },
      },
    )
  }

  // Look as soon as it opens: there's nothing to decide before that.
  useEffect(() => {
    if (started.current) return
    started.current = true
    look()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const checking = gc.isPending && !gc.variables?.apply
  const deleting = gc.isPending && !!gc.variables?.apply
  const found =
    report !== null &&
    (report.deleted_count > 0 || report.stale_scratch_removed > 0)
  const byVolume = report ? sizeByVolume(report) : []

  return (
    <FormDialog
      title={<>Clean up unused files{volume ? ` on ${name(volume)}` : ''}</>}
      size="md"
      onClose={onClose}
      busy={deleting}
      cancel={freed ? 'Done' : 'Close'}
      action={
        found &&
        report && {
          label: deleting
            ? 'Deleting…'
            : `Delete ${countOf(report.deleted_count, 'file', 'files')} (${formatSize(report.deleted_bytes)})`,
          variant: 'danger',
          disabled: gc.isPending,
          onClick: deleteThem,
        }
      }
    >
      <div className="space-y-4 text-sm" aria-live="polite">
        {checking && (
          <p className="flex items-center gap-2 text-fg-muted">
            <Spinner /> Looking for files nothing uses…
          </p>
        )}

        <Problem of={gc.error} className="" />

        {freed && (
          <p className="text-success" role="status">
            {freed.deleted_count > 0
              ? `Freed ${formatSize(freed.deleted_bytes)}: deleted ${countOf(
                  freed.deleted_count,
                  'file',
                  'files',
                )}.`
              : 'Nothing was left to delete.'}
          </p>
        )}

        {report && !found && (
          <p className="text-fg">
            Nothing to clean up {where}. Every file is used by a record or a
            workflow run
            {report.protected_by_grace > 0 &&
              `, or was added in the last ${days} ${days === 1 ? 'day' : 'days'} (${countOf(report.protected_by_grace, 'file', 'files')})`}
            .
          </p>
        )}

        {report && found && (
          <div className="space-y-2">
            <p className="text-fg">
              <strong>
                {countOf(report.deleted_count, 'file', 'files')} (
                {formatSize(report.deleted_bytes)})
              </strong>{' '}
              {where} {report.deleted_count === 1 ? 'is' : 'are'} not used by
              any record or workflow run.
              {report.stale_scratch_removed > 0 &&
                ` Plus ${countOf(report.stale_scratch_removed, 'abandoned upload', 'abandoned uploads')}.`}
            </p>
            {!volume && byVolume.length > 1 && (
              <ul className="text-fg-muted">
                {byVolume.map((v) => (
                  <li key={v.volume}>
                    {name(v.volume)}: {countOf(v.files, 'file', 'files')} (
                    {formatSize(v.bytes)})
                  </li>
                ))}
              </ul>
            )}
            <p className="text-fg-muted">
              Deleting them can&apos;t be undone. Files added in the last {days}{' '}
              {days === 1 ? 'day' : 'days'} are kept
              {report.protected_by_grace > 0 &&
                ` (${countOf(report.protected_by_grace, 'file', 'files')} so far)`}
              .
            </p>
          </div>
        )}

        <Disclosure summary={<span className="text-fg-muted">Options</span>}>
          <div className="flex items-end gap-3 p-3">
            <TextField
              label="Keep files added in the last (days)"
              info="A file just uploaded may not be attached to its record yet, so recent files are left alone."
              type="number"
              min="0"
              step="1"
              value={graceDays}
              invalid={!valid}
              disabled={gc.isPending}
              // What was found was for the days before: look again before
              // anything can be deleted.
              onValue={(v) => {
                setGraceDays(v)
                setReport(null)
              }}
              className="w-32"
            />
            <Button size="sm" onClick={look} disabled={!valid || gc.isPending}>
              Check again
            </Button>
          </div>
        </Disclosure>
        <p className="flex items-center gap-1 text-xs text-fg-subtle">
          Files that only old history refers to are not kept.
          <InfoTip>
            A file used only by an old audit entry or an old workflow log is
            treated as unused. That entry may then point at a file that is no
            longer there.
          </InfoTip>
        </p>
      </div>
    </FormDialog>
  )
}

function sizeByVolume(report: GCReport) {
  const totals = new Map<string, { files: number; bytes: number }>()
  for (const o of report.deleted) {
    const t = totals.get(o.volume) ?? { files: 0, bytes: 0 }
    t.files += 1
    t.bytes += o.size
    totals.set(o.volume, t)
  }
  return [...totals].map(([volume, t]) => ({ volume, ...t }))
}
