import { python } from '@codemirror/lang-python'
import { yaml } from '@codemirror/lang-yaml'
import { StreamLanguage, type StringStream } from '@codemirror/language'
import type { Extension } from '@codemirror/state'
import { Decoration, EditorView } from '@codemirror/view'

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
export const shell = StreamLanguage.define<{ quote: string | null }>({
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

/** The highlighting for a file by its name; none for a kind with no mode here. */
export function languageFor(path: string): Extension[] {
  const name = path.split('/').pop()?.toLowerCase() ?? ''
  const ext = name.includes('.') ? name.split('.').pop() : name
  if (ext === 'py') return [python()]
  if (ext === 'yaml' || ext === 'yml') return [yaml()]
  if (ext === 'sh' || name === 'makefile' || name === 'dockerfile')
    return [shell]
  return []
}

export const failedTheme = EditorView.baseTheme({
  '.cm-failed-line': { backgroundColor: 'rgba(220, 38, 38, 0.18)' },
})

/** The line (from 1) a run failed on, marked. */
export const failedAt = (line: number): Extension =>
  EditorView.decorations.of((view) =>
    Decoration.set([
      Decoration.line({ class: 'cm-failed-line' }).range(
        view.state.doc.line(Math.min(Math.max(line, 1), view.state.doc.lines))
          .from,
      ),
    ]),
  )

/** `path:line` places a message names, such as a Python traceback
 * (`File "a.py", line 7`), a compiler (`main.c:12:5: error`) or a stack
 * (`at x (a.js:3:9)`): the file names first, the line numbers after. */
export function placesIn(text: string): { file: string; line: number }[] {
  const found: { file: string; line: number }[] = []
  const add = (file: string, line: string) =>
    found.push({ file: file.replace(/^\.\//, ''), line: Number(line) })
  for (const m of text.matchAll(/File "([^"]+)", line (\d+)/g)) add(m[1], m[2])
  for (const m of text.matchAll(/([\w./-]+\.[A-Za-z0-9]+):(\d+)(?::\d+)?/g))
    add(m[1], m[2])
  return found
}

/** The place in one of `files` (by path or by its last part) the message
 * names last, i.e. where a run stopped. */
export function failedPlace(
  text: string,
  files: string[],
): { file: string; line: number } | null {
  const hits = placesIn(text).flatMap((p) => {
    const file = files.find(
      (f) =>
        f === p.file || f.endsWith(`/${p.file}`) || p.file.endsWith(`/${f}`),
    )
    return file ? [{ file, line: p.line }] : []
  })
  return hits.length ? hits[hits.length - 1] : null
}
