import { useId } from 'react'
import CodeMirror, { EditorView } from '@uiw/react-codemirror'
import { failedAt, failedTheme, shell } from '../../../utils/editorLanguages'
import type { Extension } from '@codemirror/state'
import { useTheme } from '../../../hooks/useTheme'

/** Where commands are written: monospace, with line numbers and colour for
 * shell. `error` is a 1-based line to mark. */
export function CommandEditor({
  value,
  onChange,
  failedLine,
  label = 'Commands',
  language = [shell],
  placeholder = 'python script.py',
}: {
  value: string
  onChange: (value: string) => void
  /** A line (from 1) the last run failed on. */
  failedLine?: number | null
  label?: string
  /** The highlighting: shell unless it is a file of another language. */
  language?: Extension[]
  placeholder?: string
}) {
  const { resolved } = useTheme()
  const hint = useId()
  return (
    <div className="overflow-hidden rounded-md border border-border bg-canvas-subtle text-xs focus-within:border-accent focus-within:ring-1 focus-within:ring-accent">
      <CodeMirror
        value={value}
        theme={resolved}
        onChange={onChange}
        extensions={[
          // Its name, and how to leave it: Tab indents in it.
          EditorView.contentAttributes.of({
            'aria-label': label,
            'aria-describedby': hint,
          }),
          ...language,
          failedTheme,
          ...(failedLine ? [failedAt(failedLine)] : []),
        ]}
        placeholder={placeholder}
        minHeight="4.5rem"
        maxHeight="20rem"
        basicSetup={{
          lineNumbers: true,
          foldGutter: false,
          highlightActiveLine: false,
          tabSize: 2,
        }}
      />
      <span id={hint} className="sr-only">
        Press Escape, then Tab, to leave the editor.
      </span>
    </div>
  )
}
