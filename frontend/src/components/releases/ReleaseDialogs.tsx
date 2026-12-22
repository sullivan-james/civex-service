import { useState } from 'react'
import { Link } from 'react-router'
import type { Release } from '../../api/releases'
import {
  useCorrectRelease,
  useWithdrawRelease,
  useYankPlan,
  useYankRelease,
} from '../../hooks/useReleases'
import { errorMessage } from '../../lib/errors'
import { pluralise } from '../../lib/utils'
import { formatSize } from '../../utils/storage'
import {
  Spinner,
  Button,
  Field,
  FormError,
  Input,
  Modal,
  ModalBody,
  ModalFooter,
  ModalHeader,
  Textarea,
  useToast,
} from '../ui'

/** Correct a release's own words: its title, description and DOI. Who made
 * it, its licence and the rest were frozen from the project's citation when
 * it was made. Its content never changes; what it said before stays in its
 * history. */
export function EditReleaseDialog({
  release,
  onClose,
}: {
  release: Release
  onClose: () => void
}) {
  const toast = useToast()
  const correct = useCorrectRelease(release.name)
  const [title, setTitle] = useState(release.title)
  const [description, setDescription] = useState(release.description ?? '')
  const [doi, setDoi] = useState(release.doi ?? '')

  function save() {
    correct.mutate(
      {
        title: title.trim(),
        description: description.trim() || null,
        doi: doi.trim() || null,
      },
      {
        onSuccess: () => {
          toast.success('Details corrected')
          onClose()
        },
      },
    )
  }

  return (
    <Modal onClose={onClose} size="lg">
      <ModalHeader onClose={onClose}>
        Edit details of {release.name}
      </ModalHeader>
      <ModalBody>
        <div className="space-y-3 text-sm">
          <Field label="Title" required>
            <Input value={title} onChange={(e) => setTitle(e.target.value)} />
          </Field>
          <Field label="Description">
            <Textarea
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </Field>
          <Field label="DOI">
            <Input value={doi} onChange={(e) => setDoi(e.target.value)} />
          </Field>
          <p className="text-fg-muted">
            Authors, licence and funding were frozen from the project's citation
            when this release was made: correct them on{' '}
            <Link
              className="text-accent underline"
              to={`/releases/${encodeURIComponent(release.name)}/citation`}
            >
              its Citation page
            </Link>
            .
          </p>
          {correct.error && <FormError message={errorMessage(correct.error)} />}
        </div>
      </ModalBody>
      <ModalFooter>
        <Button onClick={onClose}>Cancel</Button>
        <Button
          variant="primary"
          disabled={!title.trim() || correct.isPending}
          onClick={save}
        >
          Save
        </Button>
      </ModalFooter>
    </Modal>
  )
}

/** Withdraw a release, saying why. It and its bundle are kept. */
export function WithdrawReleaseDialog({
  release,
  onClose,
}: {
  release: Release
  onClose: () => void
}) {
  const toast = useToast()
  const withdraw = useWithdrawRelease(release.name)
  const [reason, setReason] = useState('')
  return (
    <Modal onClose={onClose} size="sm">
      <ModalHeader onClose={onClose}>Withdraw {release.name}?</ModalHeader>
      <ModalBody>
        <div className="space-y-3 text-sm">
          <p className="text-fg-muted">
            It keeps its records and files, so work that cited it can still be
            checked; it says it was withdrawn, and why, wherever it is shown. To
            give its data up, yank it instead.
          </p>
          <Field label="Why" required>
            <Textarea
              rows={3}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </Field>
          {withdraw.error && (
            <FormError message={errorMessage(withdraw.error)} />
          )}
        </div>
      </ModalBody>
      <ModalFooter>
        <Button onClick={onClose}>Cancel</Button>
        <Button
          variant="danger"
          disabled={!reason.trim() || withdraw.isPending}
          onClick={() =>
            withdraw.mutate(reason.trim(), {
              onSuccess: () => {
                toast.success(`Release ${release.name} withdrawn`)
                onClose()
              },
            })
          }
        >
          Withdraw
        </Button>
      </ModalFooter>
    </Modal>
  )
}

/** Yank a release: give its data up for good. Says first, by the clean-up's
 * own count, how many files nothing else uses (a clean-up then removes them)
 * and how many stay for their other users, and asks for a reason and its name
 * before anything changes. Can't be undone. */
export function YankReleaseDialog({
  release,
  onClose,
}: {
  release: Release
  onClose: () => void
}) {
  const toast = useToast()
  const plan = useYankPlan(release.name)
  const yank = useYankRelease(release.name)
  const [reason, setReason] = useState('')
  const [typed, setTyped] = useState('')
  const p = plan.data
  return (
    <Modal onClose={onClose} size="sm">
      <ModalHeader onClose={onClose}>Yank {release.name}?</ModalHeader>
      <ModalBody>
        <div className="space-y-3 text-sm">
          {plan.error ? (
            <FormError message={errorMessage(plan.error)} />
          ) : !p ? (
            <p className="flex items-center gap-2 text-fg-muted">
              <Spinner /> Counting what it keeps…
            </p>
          ) : (
            <p data-testid="yank-plan">
              It stops keeping its {pluralise(p.files, 'file')} (its records
              included).{' '}
              {p.unused_files > 0
                ? `${pluralise(p.unused_files, 'file')} (${formatSize(p.unused_bytes)}) are used by nothing else, so the next clean-up removes them. `
                : 'Nothing else would be removed. '}
              {p.kept_files > 0
                ? `${pluralise(p.kept_files, 'file')} stay for the records that use them.`
                : ''}
            </p>
          )}
          <p className="text-fg-muted">
            What is left is a record of it (its name, content hash, citation,
            and who yanked it, when and why), so a citation still finds it.
          </p>
          <Field label="Why" required>
            <Textarea
              rows={3}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </Field>
          <Field label={`It can't be undone: type ${release.name} to confirm`}>
            <Input
              value={typed}
              autoComplete="off"
              onChange={(e) => setTyped(e.target.value)}
            />
          </Field>
          {yank.error && <FormError message={errorMessage(yank.error)} />}
        </div>
      </ModalBody>
      <ModalFooter>
        <Button onClick={onClose}>Cancel</Button>
        <Button
          variant="danger"
          disabled={
            !p || !reason.trim() || typed !== release.name || yank.isPending
          }
          onClick={() =>
            yank.mutate(reason.trim(), {
              onSuccess: () => {
                toast.success(`Release ${release.name} yanked`)
                onClose()
              },
            })
          }
        >
          Yank
        </Button>
      </ModalFooter>
    </Modal>
  )
}
