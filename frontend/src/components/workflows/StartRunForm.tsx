import { useState } from 'react'
import {
  useRunWorkflow,
  useRunWorkflowWithFiles,
} from '../../hooks/useWorkflows'
import type { FileRef } from '../../api/files'
import { useFeatures, useHasFeature } from '../../hooks/useFeatures'
import { triesOnHost } from '../../utils/features'
import { FolderBrowser } from '../settings/FolderBrowser'
import { Button, CheckRow, Field, FileDropZone, Input } from '../ui'
import {
  storeForTest,
  type FolderChoice,
  type Workflow,
} from '../../api/workflows'
import { typedValues } from './Sample'
import {
  askedValues,
  prefilled as prefilledValues,
  StartValueFields,
} from './StartValues'

interface Props {
  workflow: Workflow
  /** The record to run it on: the person came from its page, so it is not
   * asked for or shown. */
  recordId: string
  /** Called once the run has been queued, with what the start answered. */
  onStarted: (result: unknown) => void
  onCancel: () => void
}

/** What a workflow asks before it starts on a record: files (or a folder
 * here), and the values it says may be given, filled in with their defaults. */
export function StartRunForm({
  workflow,
  recordId,
  onStarted,
  onCancel,
}: Props) {
  const [fileInputs, setFileInputs] = useState<Record<string, File[]>>({})
  // A folder on this computer instead of files dropped in: read by the server
  // itself, so nothing is uploaded.
  const [folders, setFolders] = useState<Record<string, FolderChoice>>({})
  const [browsing, setBrowsing] = useState<string | null>(null)
  const canReadFolders = useHasFeature()('server_path_import')
  const [error, setError] = useState<string | null>(null)

  const asked = askedValues(workflow)
  const [given, setGiven] = useState(() => prefilledValues(asked))
  const runPlain = useRunWorkflow()
  const runFiles = useRunWorkflowWithFiles()

  const filesInputs = Object.entries(workflow.inputs ?? {}).filter(
    ([, v]) => v.type === 'files',
  )
  const hasFileInputs = filesInputs.length > 0
  // A host makes the run later, elsewhere: it takes the files stored first,
  // then named (as a Try on the host does).
  const onHost = triesOnHost(useFeatures())
  const [storing, setStoring] = useState(false)
  const isPending = storing || runPlain.isPending || runFiles.isPending

  function handleFiles(inputName: string, files: File[]) {
    setFileInputs((prev) => ({ ...prev, [inputName]: files }))
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    let result: unknown
    try {
      if (hasFileInputs && onHost) {
        setStoring(true)
        const inputs: Record<string, FileRef[]> = {}
        try {
          for (const [input, files] of Object.entries(fileInputs))
            if (files.length > 0) inputs[input] = await storeForTest(files)
        } finally {
          setStoring(false)
        }
        result = await runPlain.mutateAsync({
          name: workflow.name,
          recordId: recordId,
          values: typedValues(asked, given),
          inputs,
        })
      } else if (hasFileInputs) {
        result = await runFiles.mutateAsync({
          name: workflow.name,
          recordId: recordId,
          fileInputs,
          folders,
          values: typedValues(asked, given),
        })
      } else {
        result = await runPlain.mutateAsync({
          name: workflow.name,
          recordId: recordId,
          values: typedValues(asked, given),
        })
      }
      onStarted(result)
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Failed to enqueue workflow',
      )
    }
  }

  return (
    <div className="max-w-2xl">
      <form id="wf-run-form" onSubmit={handleSubmit} className="space-y-4">
        {asked.length > 0 && (
          <div className="flex flex-col gap-2">
            <StartValueFields asked={asked} given={given} onChange={setGiven} />
          </div>
        )}

        {filesInputs.map(([inputName, decl]) => {
          const chosen = fileInputs[inputName] ?? []
          const dropzoneLabel = decl.label ?? inputName
          const folder = folders[inputName]
          if (browsing === inputName) {
            return (
              <div key={inputName} className="flex flex-col gap-1">
                <span className="text-xs font-medium text-fg-muted">
                  {dropzoneLabel}
                </span>
                <FolderBrowser
                  initialPath={folder?.folder}
                  onSelect={(path) => {
                    setFolders((prev) => ({
                      ...prev,
                      [inputName]: { folder: path, glob: '*' },
                    }))
                    setBrowsing(null)
                  }}
                  onCancel={() => setBrowsing(null)}
                />
              </div>
            )
          }
          if (folder) {
            return (
              <div key={inputName} className="flex flex-col gap-2">
                <span className="text-xs font-medium text-fg-muted">
                  {dropzoneLabel}
                </span>
                <p className="font-mono text-xs text-fg break-all">
                  {folder.folder}
                </p>
                <Field label="Only files named like">
                  <Input
                    size="sm"
                    value={folder.glob ?? '*'}
                    onChange={(e) =>
                      setFolders((prev) => ({
                        ...prev,
                        [inputName]: { ...folder, glob: e.target.value },
                      }))
                    }
                  />
                </Field>
                <CheckRow
                  compact
                  title="Include subfolders"
                  checked={!!folder.subfolders}
                  onChange={(on) =>
                    setFolders((prev) => ({
                      ...prev,
                      [inputName]: { ...folder, subfolders: on },
                    }))
                  }
                />
                <p className="text-xs text-fg-muted">
                  The files are read from this folder on this computer: nothing
                  is uploaded.
                </p>
                <div>
                  <Button
                    size="sm"
                    type="button"
                    onClick={() =>
                      setFolders((prev) => {
                        const next = { ...prev }
                        delete next[inputName]
                        return next
                      })
                    }
                  >
                    Use files instead
                  </Button>
                </div>
              </div>
            )
          }
          return (
            <div key={inputName} className="flex flex-col gap-1">
              <span className="text-xs font-medium text-fg-muted">
                {dropzoneLabel}
              </span>
              <FileDropZone
                multiple
                inputLabel={`${dropzoneLabel}: choose files`}
                onFiles={(files) => handleFiles(inputName, files)}
              >
                {chosen.length === 0 ? undefined : (
                  <span className="block text-left">
                    <span className="mb-1 block max-h-32 space-y-1 overflow-y-auto">
                      {chosen.map((f, i) => (
                        <span
                          key={i}
                          className="block truncate font-mono text-xs text-fg"
                        >
                          {f.name}
                        </span>
                      ))}
                    </span>
                    <span className="block text-xs text-fg-muted">
                      {chosen.length} file{chosen.length !== 1 ? 's' : ''}{' '}
                      selected · click or drop to replace
                    </span>
                  </span>
                )}
              </FileDropZone>
              {canReadFolders && (
                <p className="text-xs text-fg-muted">
                  Drop files here, or{' '}
                  <Button
                    size="sm"
                    type="button"
                    onClick={() => setBrowsing(inputName)}
                  >
                    choose a folder on this computer
                  </Button>{' '}
                  (faster for many files: nothing is uploaded).
                </p>
              )}
            </div>
          )
        })}

        {error && (
          <p role="alert" className="text-sm text-danger">
            {error}
          </p>
        )}
      </form>
      <div className="mt-4 flex justify-end gap-2">
        <Button variant="default" onClick={onCancel} type="button">
          Cancel
        </Button>
        <Button
          variant="primary"
          type="submit"
          form="wf-run-form"
          disabled={isPending}
        >
          {storing ? 'Uploading…' : isPending ? 'Queuing…' : 'Run'}
        </Button>
      </div>
    </div>
  )
}
