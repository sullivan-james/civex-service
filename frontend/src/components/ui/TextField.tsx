import { Field, type FieldProps } from './Field'
import { Input, type InputProps } from './Input'
import { Select, type SelectProps } from './Select'
import { Textarea, type TextareaProps } from './Textarea'

type Around = Pick<
  FieldProps,
  'label' | 'info' | 'error' | 'required' | 'span' | 'hideLabel'
>

/** What a labelled control says around itself, apart from the control's own. */
function split<P extends Around>({
  label,
  info,
  error,
  required,
  span,
  hideLabel,
  ...control
}: P) {
  return {
    around: { label, info, error, required, span, hideLabel },
    control,
  }
}

/** A labelled text box: a `Field` around an `Input`. */
export function TextField(props: Around & InputProps) {
  const { around, control } = split(props)
  return (
    <Field {...around}>
      <Input {...control} />
    </Field>
  )
}

/** A labelled box of several lines. */
export function AreaField(props: Around & TextareaProps) {
  const { around, control } = split(props)
  return (
    <Field {...around}>
      <Textarea {...control} />
    </Field>
  )
}

/** A labelled choice. */
export function SelectField(props: Around & SelectProps) {
  const { around, control } = split(props)
  return (
    <Field {...around}>
      <Select {...control} />
    </Field>
  )
}
