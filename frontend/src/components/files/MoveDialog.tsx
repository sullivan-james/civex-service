import { countOf } from '../../lib/utils'
import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  fileAccessApi,
  type FilePick,
  type MovePlan,
} from '../../api/fileAccess'
import { PROJECT, useDriveChoice } from '../../hooks/useDriveChoice'
import { useFileListing } from '../../hooks/useFileListing'
import { useVolumeLabel, useVolumes } from '../../hooks/useStore'
import { placeLabel } from '../../utils/places'
import { formatSize } from '../../utils/storage'
import { FormDialog, Button, Problem, useToast } from '../ui'
import { DrivePicker } from './DrivePicker'
import { moveFiles } from './fileFlows'
import { ToDownloadNotice } from './ToDownloadNotice'

/** **Change storage drive…**: a button opening the move dialog for some files (the
 * ticked files of a list, a record and what is beneath it, ticked records).
 * The one way files are moved onto a drive from a page. */
export function MoveToDriveButton({
  what,
  pick,
  onStarted,
}: {
  what: string
  pick: FilePick
  onStarted?: () => void
}) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button size="sm" onClick={() => setOpen(true)}>
        Change storage drive…
      </Button>
      {open && (
        <MoveDialog
          what={what}
          pick={pick}
          onClose={() => setOpen(false)}
          onStarted={onStarted}
        />
      )}
    </>
  )
}

/** Move the picked files onto one drive: the drive and whether they fit
 * (the shared drive-and-free-space rule), what has to be downloaded first and
 * what can't move; the move itself then runs as a job in the status bar. */
/** What a move will do, in one sentence about the end result: how many files
 * end up on the drive, how much is written there, and any space it gives back.
 * How it gets there (copies kept for other records, records switched to a copy
 * already there) is civex's business. */
function moveSentence(plan: MovePlan, drive: string): string {
  if (nothingToDo(plan)) return `They are on ${drive} already.`
  const moving = plan.files + plan.repointed + plan.from_server
  const size = plan.bytes > 0 ? ` (${formatSize(plan.bytes)})` : ''
  const freed =
    plan.freed_bytes > 0
      ? `, and frees ${formatSize(plan.freed_bytes)} on other drives`
      : ''
  return `Moves ${countOf(moving, 'file')}${size} onto ${drive}${freed}.`
}

/** Whether a move would change nothing: nothing to copy, download or point
 * elsewhere. */
function nothingToDo(plan: MovePlan): boolean {
  return plan.files === 0 && plan.from_server === 0 && plan.repointed === 0
}

export function MoveDialog({
  what,
  pick,
  onClose,
  onStarted,
}: {
  /** What is moved, as it is said: "12 files", "Encounter 7's files". */
  what: string
  pick: FilePick
  onClose: () => void
  /** Called once the move has started (it runs as a job in the status bar). */
  onStarted?: () => void
}) {
  const toast = useToast()
  const qc = useQueryClient()
  // Where the files are now (for the drive to suggest and what can't move).
  const { data: listing, error: listingError } = useFileListing({
    ...pick,
    limit: 1,
  })
  const summary = listing?.summary ?? []
  // Suggest somewhere else: the drive the files are on (the place being
  // looked at, else the one holding most) is where they would move from.
  const from =
    pick.place ??
    [...summary]
      .filter((p) => p.kind === 'drive')
      .sort((a, b) => b.files - a.files)[0]?.place
  const { data: volumes = [], error: volumesError } = useVolumes()
  const name = useVolumeLabel()
  const elsewhere = volumes.find(
    (v) => v.available && v.state === 'online' && v.name !== from,
  )?.name
  const [chosen, setChosen] = useState<string | null>(null)
  const drive = useDriveChoice({
    holding: elsewhere,
    need: 0,
    allowProject: false,
    chosen,
  })
  // What it would do, asked of the server for the drive chosen: the same
  // rule the move itself follows.
  const {
    data: preview,
    error: planError,
    isFetching: planning,
  } = useQuery({
    queryKey: ['move-plan', pick, drive.target],
    queryFn: () => fileAccessApi.planMove(pick, drive.target),
    enabled: !!drive.target && drive.target !== PROJECT,
  })
  const plan = preview?.plan
  const tooBig = drive.free != null && (plan?.bytes ?? 0) > drive.free
  const stuck = summary.filter(
    (p) => p.kind === 'unreachable' || p.kind === 'missing',
  )
  return (
    <FormDialog
      title={<>Move {what} to a drive</>}
      onClose={onClose}
      className="space-y-3 text-sm"
      cancelVariant="ghost"
      action={{
        label: 'Move',
        disabled:
          !drive.target ||
          drive.target === PROJECT ||
          !plan ||
          tooBig ||
          nothingToDo(plan),
        onClick: () => {
          void moveFiles(
            { toast, qc, problem: () => undefined },
            pick,
            drive.target,
          )
          onStarted?.()
          onClose()
        },
      }}
    >
      <DrivePicker
        label="Move them onto"
        value={drive.target}
        targets={drive.targets}
        allowProject={false}
        need={plan?.bytes ?? 0}
        free={drive.free}
        tooBig={tooBig}
        onChange={setChosen}
      />
      {!plan && planning && (
        <p role="status" className="text-fg-muted">
          Working out what would move…
        </p>
      )}
      <Problem of={volumesError ?? (plan ? null : planError) ?? listingError} />
      {plan && <p>{moveSentence(plan, name(drive.target))}</p>}
      {plan && plan.from_server > 0 && (
        <ToDownloadNotice toFetch={{ files: plan.from_server, bytes: 0 }} />
      )}
      {stuck.length > 0 && (
        <p className="text-attention">
          Left where they are:{' '}
          {stuck
            .map((p) => `${p.files} ${placeLabel(p, name).toLowerCase()}`)
            .join(', ')}
          .
        </p>
      )}
    </FormDialog>
  )
}
