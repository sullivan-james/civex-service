import { errorMessage } from '../../lib/errors'

/** What went wrong, read out as it appears; nothing while nothing has. */
export function Problem({
  of,
  className = 'text-sm',
}: {
  /** The error, or the words themselves. */
  of: unknown
  className?: string
}) {
  if (!of) return null
  return (
    <p role="alert" className={`${className} text-danger`}>
      {typeof of === 'string' ? of : errorMessage(of)}
    </p>
  )
}
