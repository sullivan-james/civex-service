import type { MutableRefObject } from 'react'
import CodeMirror, { EditorView } from '@uiw/react-codemirror'
import { Decoration } from '@codemirror/view'
import { StreamLanguage, type StringStream } from '@codemirror/language'
import { useTheme } from '../../../hooks/useTheme'

const KEYWORDS = new Set([
  'if',
  'then',
  'else',
  'elif',
  'fi',
  'for',
  'while',
  'do',
  'done',
  'in',
  'case',
  'esac',
  'function',
  'export',
  'set',
  'cd',
  'echo',
  'exit',
])

/** Just enough shell to colour: comments, strings, $variables, keywords. */
const shell = StreamLanguage.define<{ quote: string | null }>({
  startState: () => ({ quote: null }),
  token(stream: StringStream, state) {
    if (state.quote) {
      while (!stream.eol()) {
        const ch = stream.next()
        if (ch === '\\') stream.next()
        else if (ch === state.quote) {
          state.quote = null
          break
        }
      }
      return 'string'
    }
    if (stream.eatSpace()) return null
    if (stream.match(/^#.*/)) return 'comment'
    const ch = stream.peek()
    if (ch === '"' || ch === "'") {
      state.quote = ch
      stream.next()
      return 'string'
    }
    if (stream.match(/^\$(\{[^}]*\}|\w+)/)) return 'variableName'
    if (stream.match(/^-{1,2}[\w-]+/)) return 'attributeName'
    if (stream.match(/^\w+/))
      return KEYWORDS.has(stream.current()) ? 'keyword' : null
    stream.next()
    return null
  },
})

const failedTheme = EditorView.baseTheme({
  '.cm-failed-line': { backgroundColor: 'rgba(220, 38, 38, 0.18)' },
})

/** The line a run failed on, marked. */
const failedAt = (line: number) =>
  EditorView.decorations.of((view) =>
    Decoration.set([
      Decoration.line({ class: 'cm-failed-line' }).range(
        view.state.doc.line(Math.min(line, view.state.doc.lines)).from,
      ),
    ]),
  )

/** Where commands are written: monospace, with line numbers and colour for
 * shell. `error` is a 1-based line to mark. */
export function CommandEditor({
  value,
  onChange,
  invalid,
  failedLine,
  insertRef,
  label = 'Commands',
}: {
  value: string
  onChange: (value: string) => void
  invalid?: boolean
  /** A line (from 1) the last run failed on. */
  failedLine?: number | null
  /** Filled with a function that puts text on a line of its own at the cursor. */
  insertRef?: MutableRefObject<((text: string) => void) | null>
  label?: string
}) {
  const { resolved } = useTheme()
  return (
    <div
      aria-label={label}
      className={`overflow-hidden rounded-md border bg-canvas-subtle text-xs focus-within:border-accent focus-within:ring-1 focus-within:ring-accent ${invalid ? 'border-danger' : 'border-border'}`}
    >
      <CodeMirror
        value={value}
        theme={resolved}
        onChange={onChange}
        onCreateEditor={(view) => {
          if (insertRef)
            insertRef.current = (text) => {
              const at = view.hasFocus
                ? view.state.selection.main.head
                : view.state.doc.length
              const lead = at > 0 && view.state.sliceDoc(at - 1, at) !== '\n'
              const line = `${lead ? '\n' : ''}${text}\n`
              view.dispatch({
                changes: { from: at, insert: line },
                selection: { anchor: at + line.length },
              })
            }
        }}
        extensions={[
          shell,
          failedTheme,
          ...(failedLine ? [failedAt(failedLine)] : []),
        ]}
        placeholder="python script.py"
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
