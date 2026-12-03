import { useEffect, useRef } from 'react'
import type { Field } from '../../api/schemas'
import { useFromFilenamePreview } from '../../hooks/useFromFilenamePreview'
import { firstFilename, fromFilenameRule } from '../../utils/filenameExtract'

/** For a field with a from-filename rule on the new-record form: puts what the
 * attached file's name gives into the field itself, and again when another
 * file is chosen, until the person types a value of their own. Says only when
 * the name doesn't give one. */
export function FromFilenameFill({
  field,
  values,
  onFill,
}: {
  field: Field
  values: Record<string, unknown>
  onFill: (value: unknown) => void
}) {
  const rule = fromFilenameRule(field.restrictions)
  const current = values[field.name]
  // What was last put in the field from a file name: while the field still
  // holds it, the field follows the file; once typed over, it is theirs.
  const filled = useRef<unknown>(undefined)
  const blank = current === undefined || current === null || current === ''
  const filename = rule ? firstFilename(values[rule.field]) : null
  const preview = useFromFilenamePreview(
    filename ?? '',
    rule?.patterns ?? [],
    field.type,
    !!filename,
  )
  const answer =
    filename && preview.answered === filename ? preview.data : undefined
  const value = answer && !answer.error ? answer.value : null

  useEffect(() => {
    const ours =
      blank || (filled.current !== undefined && current === filled.current)
    if (!ours) return
    if (!filename) {
      // The file went: so does what it gave.
      if (!blank) onFill(undefined)
      filled.current = undefined
      return
    }
    if (value !== null && value !== undefined && value !== current) {
      filled.current = value
      onFill(value)
    }
  }, [filename, value, current, blank, onFill])

  if (!rule || !filename || !answer || !blank || value !== null) return null
  return (
    <p
      role="status"
      className="mt-1 text-xs text-fg-subtle"
      data-testid={`from-filename-${field.name}`}
    >
      {answer.error
        ? `${filename} fits the pattern but ${answer.error}: type a value instead.`
        : `${filename} doesn't fit the pattern: type a value, or leave it blank.`}
    </p>
  )
}
