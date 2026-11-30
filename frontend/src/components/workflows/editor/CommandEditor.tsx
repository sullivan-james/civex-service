import type { MutableRefObject } from 'react'
import CodeMirror, { EditorView } from '@uiw/react-codemirror'
import { failedAt, failedTheme, shell } from '../../../utils/editorLanguages'
import type { Extension } from '@codemirror/state'
import { useWorkflowFiles } from '../WorkflowFiles'
import { Decoration, ViewPlugin, type DecorationSet } from '@codemirror/view'
import { RangeSetBuilder } from '@codemirror/state'
import { useTheme } from '../../../hooks/useTheme'

/** Names of the workflow's files in the commands, underlined, that open the
 * file when clicked. */
function fileLinks(files: string[], open: (file: string) => void) {
  if (files.length === 0) return []
  const names = [...files].sort((a, b) => b.length - a.length)
  const re = new RegExp(
    `(?<![\\w./-])(${names.map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})(?![\\w-])`,
    'g',
  )
  const mark = Decoration.mark({ class: 'cm-file-link' })
  return [
    ViewPlugin.fromClass(
      class {
        decorations: DecorationSet
        constructor(view: EditorView) {
          this.decorations = this.build(view)
        }
        update(u: { view: EditorView; docChanged: boolean }) {
          if (u.docChanged) this.decorations = this.build(u.view)
        }
        build(view: EditorView) {
          const b = new RangeSetBuilder<Decoration>()
          for (const m of view.state.doc.toString().matchAll(re))
            b.add(m.index!, m.index! + m[0].length, mark)
          return b.finish()
        }
      },
      { decorations: (v) => v.decorations },
    ),
    EditorView.domEventHandlers({
      click(e) {
        const el = e.target as HTMLElement
        if (el.classList?.contains('cm-file-link')) {
          open(el.textContent ?? '')
          return true
        }
        return false
      },
    }),
    EditorView.baseTheme({
      '.cm-file-link': {
        color: '#17569e',
        textDecoration: 'underline',
        cursor: 'pointer',
      },
    }),
  ]
}

/** Where commands are written: monospace, with line numbers and colour for
 * shell. `error` is a 1-based line to mark. */
export function CommandEditor({
  value,
  onChange,
  invalid,
  failedLine,
  insertRef,
  label = 'Commands',
  language = [shell],
  placeholder = 'python script.py',
}: {
  value: string
  onChange: (value: string) => void
  invalid?: boolean
  /** A line (from 1) the last run failed on. */
  failedLine?: number | null
  /** Filled with a function that puts text on a line of its own at the cursor. */
  insertRef?: MutableRefObject<((text: string) => void) | null>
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
