import { useState, type MutableRefObject } from 'react'
import { Field, Textarea, type TextareaProps } from '../../ui'
import { StepCode } from './StepCode'
import type { StarterIo } from '../../../utils/starterCode'
import type { DraftRun } from '../../../utils/workflowModel'
import { environmentOf } from '../../../utils/workflowEnvironments'
import type { Problems } from '../../../utils/workflowChecks'
import { EnvironmentSelect } from './EnvironmentSelect'

/** The setup lines as typed: the text is kept here, so a new line can be
 * started; the step gets the lines that have something on them. */
function SetupText({
  lines,
  onChange,
  ...rest
}: {
  lines: string[]
  onChange: (lines: string[]) => void
} & Omit<TextareaProps, 'value' | 'onChange'>) {
  const [text, setText] = useState(lines.join('\n'))
  return (
    <Textarea
      {...rest}
      rows={2}
      className="font-mono text-xs"
      value={text}
      placeholder="pip install numpy"
      onChange={(e) => {
        setText(e.target.value)
        onChange(e.target.value.split('\n').filter((l) => l.trim() !== ''))
      }}
    />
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
  const inherited = workflowImage
    ? `Same as workflow (${environmentOf(workflowImage)?.label ?? workflowImage})`
    : 'Same as workflow (this computer)'
  return (
    <div className="space-y-3">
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
        <p className="flex flex-wrap items-center gap-2 text-sm">
          Runs in{' '}
          {environmentOf(run.image || workflowImage)?.label ??
            (run.image || workflowImage || 'this computer (no container)')}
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
        {picking && (
          <EnvironmentSelect
            value={run.image}
            none={inherited}
            error={problems[`${id}/image`]}
            onChange={(image) => onChange({ ...run, image })}
          />
        )}
      </div>
      {(run.image || workflowImage) && (
        <Field
          label="Setup (one line each, run once)"
          error={problems[`${id}/setup`]}
        >
          <SetupText
            lines={run.setup}
            onChange={(setup) => onChange({ ...run, setup })}
          />
        </Field>
      )}
    </div>
  )
}
