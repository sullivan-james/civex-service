import CodeMirror from '@uiw/react-codemirror'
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

/** Where commands are written: monospace, with line numbers and colour for
 * shell. `error` is a 1-based line to mark. */
export function CommandEditor({
  value,
  onChange,
  invalid,
  label = 'Commands',
}: {
  value: string
  onChange: (value: string) => void
  invalid?: boolean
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
        extensions={[shell]}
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
