import { useState, type MutableRefObject } from 'react'
import { Button, Field, Textarea } from '../../ui'
import { useWorkflowFiles } from '../WorkflowFiles'
import { StepCode } from './StepCode'
import type { StarterIo } from '../../../utils/starterCode'
import type { DraftRun } from '../../../utils/workflowModel'
import { environmentOf } from '../../../utils/workflowEnvironments'
import type { Problems } from '../../../utils/workflowChecks'
import { defaultImageOf } from '../../../utils/stepLanguage'
import { EnvironmentSelect } from './EnvironmentSelect'

/** What runs once before the commands, then is reused for every record: one
 * shell script, kept as typed. Folded away while there is none. */
function PrepareBox({
  setup,
  error,
  onChange,
}: {
  setup: string[]
  error?: string
  onChange: (setup: string[]) => void
}) {
  const { files } = useWorkflowFiles()
  const [open, setOpen] = useState(setup.length > 0)
  const [text, setText] = useState(setup.join('\n'))
  const requirements = files.includes('requirements.txt')
  if (!open)
    return (
      <p className="flex flex-wrap items-center gap-2 text-sm">
        <Button size="sm" variant="link" onClick={() => setOpen(true)}>
          + Prepare the environment
        </Button>
        {requirements && (
          <span className="text-fg-muted">Installs requirements.txt</span>
        )}
      </p>
    )
  return (
    <Field
      label={
        <>
          Prepare{' '}
          <span className="font-normal text-fg-muted">
            · runs once, then reused for every record
            {requirements && ' · installs requirements.txt'}
          </span>
        </>
      }
      error={error}
    >
      <Textarea
        rows={3}
        className="font-mono text-xs"
        value={text}
        placeholder="pip install numpy"
        onChange={(e) => {
          setText(e.target.value)
          onChange(e.target.value.trim() ? [e.target.value] : [])
        }}
      />
    </Field>
  )
}

/** The body of a step that runs commands: what to run, where, what to set up
 * first, and which files it is given. */
export function RunStepFields({
  id,
  run,
  workflowImage,
  fileFields,
  kind,
  problems,
  failedLine,
  insertRef,
  io,
  onUseForAll,
  scripts,
  onScripts,
  onChange,
}: {
  /** Make this step's environment the workflow's, for every step. */
  onUseForAll?: (image: string) => void
  id: string
  run: DraftRun
  workflowImage: string
  fileFields: { value: string; label: string }[]
  kind: string
  problems: Problems
  /** The line of the commands a run failed on. */
  failedLine?: number | null
  insertRef?: MutableRefObject<((text: string) => void) | null>
  io?: StarterIo
  /** The workflow's files edited and not saved yet, and how to change them. */
  scripts: Record<string, string>
  onScripts: (scripts: Record<string, string>) => void
  onChange: (run: DraftRun) => void
}) {
  const [picking, setPicking] = useState(false)
  // A code file runs in its language's image unless the step or the
  // workflow names one.
  const fileImage = run.file ? defaultImageOf(run.file) : ''
  const inherits = workflowImage || fileImage
  const effective = run.image || inherits
  const label = (image: string) => environmentOf(image)?.label ?? image
  const inherited = workflowImage
    ? `Same as workflow (${label(workflowImage)})`
    : fileImage
      ? `For this file (${label(fileImage)})`
      : 'Same as workflow (this computer)'
  // Nothing to say while a file runs where its language does.
  const plain = !!fileImage && effective === fileImage && !picking
  return (
    <div className="space-y-3">
      {effective && (
        <PrepareBox
          setup={run.setup}
          error={problems[`${id}/setup`]}
          onChange={(setup) => onChange({ ...run, setup })}
        />
      )}
      <StepCode
        id={id}
        run={run}
        workflowImage={workflowImage}
        scripts={scripts}
        onScripts={onScripts}
        error={problems[`${id}/command`]}
        failedLine={failedLine}
        insertRef={insertRef}
        io={io}
        onChange={onChange}
      />
      <div className="space-y-2">
        {plain ? (
          <button
            type="button"
            className="text-sm text-accent"
            onClick={() => setPicking(true)}
          >
            Environment…
          </button>
        ) : (
          <p className="flex flex-wrap items-center gap-2 text-sm">
            Runs in{' '}
            {effective ? label(effective) : 'this computer (no container)'}
            <button
              type="button"
              className="text-accent"
              onClick={() => setPicking((p) => !p)}
            >
              Change
            </button>
            {run.image && run.image !== workflowImage && onUseForAll && (
              <button
                type="button"
                className="text-accent"
                onClick={() => onUseForAll(run.image)}
              >
                Use for all steps
              </button>
            )}
          </p>
        )}
        {picking && (
          <EnvironmentSelect
            value={run.image}
            none={inherited}
            error={problems[`${id}/image`]}
            onChange={(image) => onChange({ ...run, image })}
          />
        )}
      </div>
    </div>
  )
}
