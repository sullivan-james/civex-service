import CodeMirror from '@uiw/react-codemirror'
import { failedAt, failedTheme, shell } from '../../../utils/editorLanguages'
import type { Extension } from '@codemirror/state'
import { useWorkflowFiles } from '../WorkflowFiles'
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
  const { files, open } = useWorkflowFiles()
  return (
    <div
      aria-label={label}
      className="overflow-hidden rounded-md border border-border bg-canvas-subtle text-xs focus-within:border-accent focus-within:ring-1 focus-within:ring-accent"
    >
      <CodeMirror
        value={value}
        theme={resolved}
        onChange={onChange}
        extensions={[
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
    </div>
  )
}
