import { useState } from 'react'
import { ACCEPT_PRESETS, buildAccept, parseAccept } from '../../utils/accept'
import { Chip, Field, Input, Tooltip } from '../ui'

/** "Files this repo stores": the kinds of file the authority keeps, chosen as
 * a file field's accepted types are. None chosen keeps every file. Devices
 * keep files of other kinds; their records still sync. */
export function FilesStored({
  value,
  busy,
  onChange,
}: {
  value: string
  /** A choice is being saved. */
  busy?: boolean
  onChange: (accept: string) => void
}) {
  // Until a choice is saved the next one starts from it, not from what was
  // saved before: two quick clicks are both kept.
  const [asked, setAsked] = useState(value)
  const current = busy ? asked : value
  const parsed = parseAccept(current)
  const [custom, setCustom] = useState(parsed.custom)
  const save = (presets: string[], extra: string) => {
    const next = buildAccept(presets, extra)
    if (next === current) return
    setAsked(next)
    onChange(next)
  }
  return (
    <Field
      label="Files this repo stores"
      info="Other kinds stay on the device that has them; their records still sync. None chosen: every file."
    >
      <div className="space-y-2">
        <div className="flex flex-wrap gap-1.5">
          <Chip
            selected={!current}
            onClick={() => {
              setCustom('')
              save([], '')
            }}
          >
            Every file
          </Chip>
          {ACCEPT_PRESETS.map((p) => {
            const on = parsed.presets.includes(p.key)
            return (
              <Tooltip key={p.key} content={p.tokens.join(', ')}>
                <Chip
                  selected={on}
                  onClick={() =>
                    save(
                      on
                        ? parsed.presets.filter((k) => k !== p.key)
                        : [...parsed.presets, p.key],
                      custom,
                    )
                  }
                >
                  {p.label}
                </Chip>
              </Tooltip>
            )
          })}
        </div>
        <Input
          size="sm"
          value={custom}
          placeholder="Other extensions, e.g. .nc, .h5"
          aria-label="Other file extensions this repo stores"
          onValue={setCustom}
          onBlur={() => save(parsed.presets, custom)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') save(parsed.presets, custom)
          }}
          className="max-w-xs"
        />
        <p className="text-xs text-fg-muted">
          Applies to new uploads only. Nothing already stored is removed.
        </p>
      </div>
    </Field>
  )
}
