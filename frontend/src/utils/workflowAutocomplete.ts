import { configType, type StepInfo } from '../api/steps'
import { portsAbove } from './stepPorts'
import { readDraft } from './workflowModel'

export interface Suggestion {
  /** Text inserted in place of the matched prefix. */
  insertText: string
  /** What's shown in the dropdown. */
  label: string
  detail?: string
}

/** What the project holds, for completing the names a workflow refers to. */
export interface ProjectNames {
  /** Collections. */
  collections: { name: string }[]
  /** Kinds of record, with their fields (`schema`). */
  schemas: { name: string; fields: { name: string; type: string }[] }[]
}

export interface AutocompleteContext {
  kind: 'step' | 'config-key' | 'port' | 'collection' | 'schema'
  /** Absolute offsets into the full text the suggestion replaces. */
  replaceFrom: number
  replaceTo: number
}

interface StepBlock {
  id: string
  uses: string | null
  startLine: number
  endLine: number
  itemIndent: number
}

function stripQuotes(s: string): string {
  const trimmed = s.trim()
  if (
    trimmed.length >= 2 &&
    ((trimmed[0] === '"' && trimmed[trimmed.length - 1] === '"') ||
      (trimmed[0] === "'" && trimmed[trimmed.length - 1] === "'"))
  ) {
    return trimmed.slice(1, -1)
  }
  return trimmed
}

function indentOf(line: string): number {
  return line.length - line.trimStart().length
}

/** Finds `- id: <step_id>` list items and what each one uses. */
function parseStepBlocks(lines: string[]): StepBlock[] {
  const stepStartRe = /^(\s*)-\s+id:\s*(.+?)\s*$/
  const starts: { line: number; indent: number; id: string }[] = []
  lines.forEach((line, i) => {
    const m = stepStartRe.exec(line)
    if (m) starts.push({ line: i, indent: m[1].length, id: stripQuotes(m[2]) })
  })

  return starts.map(({ line: startLine, indent, id }) => {
    let endLine = lines.length - 1
    for (let j = startLine + 1; j < lines.length; j++) {
      if (lines[j].trim() === '') continue
      if (indentOf(lines[j]) <= indent) {
        endLine = j - 1
        break
      }
    }
    let uses: string | null = null
    for (let j = startLine; j <= endLine; j++) {
      const pm = /^\s*uses:\s*(.+?)\s*$/.exec(lines[j])
      if (pm) {
        uses = stripQuotes(pm[1])
        break
      }
    }
    return { id, uses, startLine, endLine, itemIndent: indent }
  })
}

/** Finds a `<key>:` block (e.g. `config:`, `gets:`) within [startLine, endLine]
 * and returns the line range of its (still-nested) children, or null if absent. */
function findSubBlock(
  lines: string[],
  key: string,
  startLine: number,
  endLine: number,
): { headerLine: number; headerIndent: number; lastChildLine: number } | null {
  const headerRe = new RegExp(`^(\\s*)${key}:\\s*$`)
  for (let j = startLine; j <= endLine; j++) {
    const m = headerRe.exec(lines[j])
    if (!m) continue
    const headerIndent = m[1].length
    let lastChildLine = j
    for (let k = j + 1; k <= endLine; k++) {
      if (lines[k].trim() === '') continue
      if (indentOf(lines[k]) <= headerIndent) break
      lastChildLine = k
    }
    return { headerLine: j, headerIndent, lastChildLine }
  }
  return null
}

function lineStartOffsets(lines: string[]): number[] {
  const offsets: number[] = [0]
  for (const line of lines) {
    offsets.push(offsets[offsets.length - 1] + line.length + 1)
  }
  return offsets
}

function lineIndexAtOffset(offsets: number[], cursor: number): number {
  for (let i = offsets.length - 1; i >= 0; i--) {
    if (offsets[i] <= cursor) return i
  }
  return -1
}

const SCHEMA_KEY = /^\s*schema:\s*([\w-]*)$/
const COLLECTION_KEY = /^\s*collection:\s*([\w-]*)$/
/** A port being typed in `gets: [a, <prefix>` or `gets: {rows: <prefix>`. */
const GETS_FLOW = /^\s*gets:\s*[[{](?:.*[\s,:[{])?([\w-]*)$/

function matching(
  names: { name: string; detail?: string }[],
  prefix: string,
): Suggestion[] {
  const seen = new Set<string>()
  return names
    .filter(
      (n) =>
        n.name.toLowerCase().startsWith(prefix.toLowerCase()) &&
        !seen.has(n.name) &&
        !!seen.add(n.name),
    )
    .map((n) => ({
      insertText: n.name,
      label: n.name,
      detail: n.detail,
    }))
}

/** Determines what, if anything, should be autocompleted at `cursor`. */
export function getAutocompleteContext(
  text: string,
  cursor: number,
): AutocompleteContext | null {
  const lines = text.split('\n')
  const offsets = lineStartOffsets(lines)
  const lineIdx = lineIndexAtOffset(offsets, cursor)
  if (lineIdx < 0 || lineIdx >= lines.length) return null
  const line = lines[lineIdx]
  const col = cursor - offsets[lineIdx]
  const upToCursor = line.slice(0, col)

  const at = (kind: AutocompleteContext['kind'], prefix: string) => ({
    kind,
    replaceFrom: cursor - prefix.length,
    replaceTo: cursor,
  })

  const uses = /^\s*(?:-\s+)?uses:\s*([^\s#]*)$/.exec(upToCursor)
  if (uses) return at('step', uses[1])
  const collection = COLLECTION_KEY.exec(upToCursor)
  if (collection) return at('collection', collection[1])
  const schema = SCHEMA_KEY.exec(upToCursor)
  if (schema) return at('schema', schema[1])
  const flow = GETS_FLOW.exec(upToCursor)
  if (flow) return at('port', flow[1])

  const blocks = parseStepBlocks(lines)
  const block = blocks.find(
    (b) => b.startLine <= lineIdx && lineIdx <= b.endLine,
  )
  if (!block) return null

  // bare `<prefix>` key position inside a `config:` sub-block
  const configBlock = findSubBlock(
    lines,
    'config',
    block.startLine,
    block.endLine,
  )
  if (
    configBlock &&
    lineIdx > configBlock.headerLine &&
    lineIdx <= configBlock.lastChildLine
  ) {
    const keyMatch = /^(\s*)([\w-]*)$/.exec(upToCursor)
    if (keyMatch && keyMatch[1].length > configBlock.headerIndent) {
      return at('config-key', keyMatch[2])
    }
  }

  // a port in a `gets:` block: `<slot>: <prefix>` or `- <prefix>`
  const getsBlock = findSubBlock(lines, 'gets', block.startLine, block.endLine)
  if (
    getsBlock &&
    lineIdx > getsBlock.headerLine &&
    lineIdx <= getsBlock.lastChildLine
  ) {
    const value = /^\s*(?:[\w-]+:|-)\s*([\w-]*)$/.exec(upToCursor)
    if (value) return at('port', value[1])
  }

  return null
}

/** Config keys of what the step uses, minus ones already set. */
function configKeySuggestions(
  plugins: StepInfo[],
  text: string,
  cursor: number,
  prefix: string,
): Suggestion[] {
  const lines = text.split('\n')
  const offsets = lineStartOffsets(lines)
  const lineIdx = lineIndexAtOffset(offsets, cursor)
  const blocks = parseStepBlocks(lines)
  const block = blocks.find(
    (b) => b.startLine <= lineIdx && lineIdx <= b.endLine,
  )
  if (!block?.uses) return []
  const plugin = plugins.find((p) => p.id === block.uses)
  if (!plugin) return []

  const configBlock = findSubBlock(
    lines,
    'config',
    block.startLine,
    block.endLine,
  )
  const usedKeys = new Set<string>()
  if (configBlock) {
    for (
      let j = configBlock.headerLine + 1;
      j <= configBlock.lastChildLine;
      j++
    ) {
      if (j === lineIdx) continue
      const km = /^\s*([\w-]+):/.exec(lines[j])
      if (km) usedKeys.add(km[1])
    }
  }

  return Object.entries(plugin.config_schema.properties ?? {})
    .filter(
      ([key]) =>
        !usedKeys.has(key) &&
        key.toLowerCase().startsWith(prefix.toLowerCase()),
    )
    .map(([key, prop]) => ({
      insertText: `${key}: `,
      label: key,
      detail: configType(prop),
    }))
}

/** The ports given above the step the cursor is in, read from the text before
 * it (which is whole even while the step itself is being typed). */
function portSuggestions(
  plugins: StepInfo[],
  text: string,
  cursor: number,
  prefix: string,
): Suggestion[] {
  const lines = text.split('\n')
  const lineIdx = lineIndexAtOffset(lineStartOffsets(lines), cursor)
  const block = parseStepBlocks(lines).find(
    (b) => b.startLine <= lineIdx && lineIdx <= b.endLine,
  )
  if (!block) return []
  const above = readDraft(lines.slice(0, block.startLine).join('\n'))
  if (!above.ok) return []
  const { steps, inputs } = above.draft
  return matching(
    portsAbove(steps.length, steps, inputs, plugins).map((p) => ({
      name: p.name,
      detail: p.kind ?? undefined,
    })),
    prefix,
  )
}

export function getSuggestions(
  context: AutocompleteContext,
  plugins: StepInfo[],
  text: string,
  names: ProjectNames = { collections: [], schemas: [] },
): Suggestion[] {
  const prefix = text.slice(context.replaceFrom, context.replaceTo)
  switch (context.kind) {
    case 'step':
      return matching(
        plugins.map((p) => ({ name: p.id, detail: p.description })),
        prefix,
      )
    case 'config-key':
      return configKeySuggestions(plugins, text, context.replaceFrom, prefix)
    case 'port':
      return portSuggestions(plugins, text, context.replaceFrom, prefix)
    case 'collection':
      return matching(names.collections, prefix)
    case 'schema':
      return matching(names.schemas, prefix)
  }
}
