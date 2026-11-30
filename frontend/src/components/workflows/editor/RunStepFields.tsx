import { useState, type MutableRefObject } from 'react'
import { Field, MultiPick, Textarea, type TextareaProps } from '../../ui'
import { CommandEditor } from './CommandEditor'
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
  onChange,
}: {
  id: string
  run: DraftRun
  workflowImage: string
  fileFields: { value: string; label: string }[]
  kind: string
  problems: Problems
  /** The line of the commands a run failed on. */
  failedLine?: number | null
  insertRef?: MutableRefObject<((text: string) => void) | null>
  onChange: (run: DraftRun) => void
}) {
  const inherited = workflowImage
    ? `Same as workflow (${environmentOf(workflowImage)?.label ?? workflowImage})`
    : 'Same as workflow (this computer)'
  return (
    <div className="space-y-3">
      <Field label="Commands" error={problems[`${id}/command`]}>
        <CommandEditor
          value={run.command}
          invalid={!!problems[`${id}/command`]}
          failedLine={failedLine}
          insertRef={insertRef}
          onChange={(command) => onChange({ ...run, command })}
        />
      </Field>
      <EnvironmentSelect
        value={run.image}
        none={inherited}
        error={problems[`${id}/image`]}
        onChange={(image) => onChange({ ...run, image })}
      />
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
      {fileFields.length > 0 && (
        <div className="space-y-1">
          <MultiPick
            label={`Files from each ${kind}`}
            options={fileFields}
            value={run.files}
            onChange={(files) => onChange({ ...run, files })}
          />
          {problems[`${id}/files`] && (
            <p className="text-xs text-danger">{problems[`${id}/files`]}</p>
          )}
        </div>
      )}
    </div>
  )
}
