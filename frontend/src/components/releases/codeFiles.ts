import type { ReleaseCodeFile } from '../../api/releases'

/** What the check found in a file (or that it could not read it). */
export function codeFileNote(f: ReleaseCodeFile): string | null {
  if (f.flag) return `Line ${f.line ?? '?'}: looks like ${f.flag}`
  if (!f.checked) return 'Not checked: not text, or over 1 MiB'
  return null
}
