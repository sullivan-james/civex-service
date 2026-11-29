import { configType, type PluginInfo } from '../api/plugins'

export interface Suggestion {
  /** Text inserted in place of the matched prefix. */
  insertText: string
  /** What's shown in the dropdown. */
  label: string
  detail?: string
}

/** What the project holds, for completing the names a workflow refers to. */
export interface ProjectNames {
  /** Collections (`lookup.from`). */
  collections: { name: string }[]
  /** Kinds of record, with their fields (`schema`, `schema.field`). */
  schemas: { name: string; fields: { name: string; type: string }[] }[]
}

export interface AutocompleteContext {
  kind:
    | 'plugin'
    | 'config-key'
    | 'input-value'
    | 'collection'
    | 'schema'
    | 'context-schema'
    | 'context-field'
    | 'lookup-field'
    | 'lookup-file'
    | 'context-ref'
    | 'param-ref'
    | 'out-ref'
    | 'in-ref'
  /** Absolute offsets into the full text the suggestion replaces. */
  replaceFrom: number
  replaceTo: number
}

interface StepBlock {
  id: string
  plugin: string | null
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

/** Finds `- id: <step_id>` list items and the plugin id declared inside each. */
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
    let plugin: string | null = null
    for (let j = startLine; j <= endLine; j++) {
      const pm = /^\s*plugin:\s*(.+?)\s*$/.exec(lines[j])
      if (pm) {
        plugin = stripQuotes(pm[1])
        break
      }
    }
    return { id, plugin, startLine, endLine, itemIndent: indent }
  })
}

/** Finds a `<key>:` block (e.g. `config:`, `inputs:`) within [startLine, endLine]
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

/** `name: <prefix>` where the value is a schema name (the trigger's, the
 * workflow's `record_schema`, a lookup's) or a collection (`from`). */
const SCHEMA_KEY = /^\s*(?:record_schema|schema):\s*([\w-]*)$/
const COLLECTION_KEY = /^\s*from:\s*([\w-]*)$/
/** `{context.`, `{param.`, `{out.`, `{in.` being typed. */
const REF = /\{(context|param|out|in)\.([\w-]*)$/
const REF_KIND = {
  context: 'context-ref',
  param: 'param-ref',
  out: 'out-ref',
  in: 'in-ref',
} as const

/** The lines that belong to the `key:` entry a line sits in: from its header to
 * the line before the next at the same depth or less. */
function entryAround(
  lines: string[],
  lineIdx: number,
  depthsUp: number,
): { start: number; end: number; indent: number } | null {
  let idx = lineIdx
  let indent = indentOf(lines[idx])
  for (let up = 0; up < depthsUp; up++) {
    let j = idx - 1
    while (j >= 0 && (lines[j].trim() === '' || indentOf(lines[j]) >= indent))
      j--
    if (j < 0) return null
    idx = j
    indent = indentOf(lines[j])
  }
  let end = lines.length - 1
  for (let k = idx + 1; k < lines.length; k++) {
    if (lines[k].trim() === '') continue
    if (indentOf(lines[k]) <= indent) {
      end = k - 1
      break
    }
  }
  return { start: idx, end, indent }
}

/** Names the project holds, and the step's own names (`context`, `params`,
 * `outputs`): where one is being typed. Null when nothing here is one. */
function namesContext(
  lines: string[],
  lineIdx: number,
  upToCursor: string,
  cursor: number,
): AutocompleteContext | null {
  const at = (kind: AutocompleteContext['kind'], prefix: string) => ({
    kind,
    replaceFrom: cursor - prefix.length,
    replaceTo: cursor,
  })
  const ref = REF.exec(upToCursor)
  if (ref) return at(REF_KIND[ref[1] as keyof typeof REF_KIND], ref[2])
  const group = /^\s*group_by:\s*context\.([\w-]*)$/.exec(upToCursor)
  if (group) return at('context-ref', group[1])
  const collection = COLLECTION_KEY.exec(upToCursor)
  if (collection) return at('collection', collection[1])
  const schema = SCHEMA_KEY.exec(upToCursor)
  if (schema) return at('schema', schema[1])

  // `context:` values are `schema.field`.
  const blocks = parseStepBlocks(lines)
  const block = blocks.find(
    (b) => b.startLine <= lineIdx && lineIdx <= b.endLine,
  )
  if (!block) return null
  const contextBlock = findSubBlock(
    lines,
    'context',
    block.startLine,
    block.endLine,
  )
  if (
    contextBlock &&
    lineIdx > contextBlock.headerLine &&
    lineIdx <= contextBlock.lastChildLine
  ) {
    const m = /^(\s*)[\w-]+:\s*([\w]*)(?:\.([\w]*))?$/.exec(upToCursor)
    if (m && m[1].length > contextBlock.headerIndent) {
      return m[3] !== undefined
        ? at('context-field', m[3])
        : at('context-schema', m[2])
    }
  }

  // Inside one `lookup:` entry: the keys of `where` are fields, and `file` is
  // a file field, of the entry's schema.
  const lookupBlock = findSubBlock(
    lines,
    'lookup',
    block.startLine,
    block.endLine,
  )
  if (
    lookupBlock &&
    lineIdx > lookupBlock.headerLine &&
    lineIdx <= lookupBlock.lastChildLine
  ) {
    const file = /^\s*file:\s*([\w-]*)$/.exec(upToCursor)
    if (file) return at('lookup-file', file[1])
    const key = /^(\s*)([\w-]*)$/.exec(upToCursor)
    if (key) {
      const where = entryAround(lines, lineIdx, 1)
      if (where && /^\s*where:\s*$/.test(lines[where.start])) {
        return at('lookup-field', key[2])
      }
    }
  }
  return null
}

/** The `schema:` the lookup entry around this line names, if it has one. */
function lookupSchemaAt(lines: string[], lineIdx: number): string | null {
  const indent = indentOf(lines[lineIdx])
  const inWhere = /^\s*where:\s*$/.test(
    lines[
      (() => {
        let j = lineIdx - 1
        while (
          j >= 0 &&
          (lines[j].trim() === '' || indentOf(lines[j]) >= indent)
        )
          j--
        return Math.max(j, 0)
      })()
    ],
  )
  const entry = entryAround(lines, lineIdx, inWhere ? 2 : 1)
  if (!entry) return null
  for (let j = entry.start + 1; j <= entry.end; j++) {
    const m = /^\s*schema:\s*([\w-]+)\s*$/.exec(lines[j])
    if (m) return m[1]
  }
  return null
}

/** The keys directly under a step's `key:` block (`context`, `params`,
 * `outputs`), or the `- item`s of `files`. */
function stepKeys(
  lines: string[],
  lineIdx: number,
  key: string,
  list = false,
): string[] {
  const block = parseStepBlocks(lines).find(
    (b) => b.startLine <= lineIdx && lineIdx <= b.endLine,
  )
  if (!block) return []
  const sub = findSubBlock(lines, key, block.startLine, block.endLine)
  if (!sub) return []
  const names: string[] = []
  for (let j = sub.headerLine + 1; j <= sub.lastChildLine; j++) {
    const m = list
      ? /^\s*-\s+([\w-]+)\s*$/.exec(lines[j])
      : /^\s*([\w-]+):/.exec(lines[j])
    if (
      m &&
      (list || indentOf(lines[j]) === indentOf(lines[sub.headerLine + 1]))
    )
      names.push(m[1])
  }
  return names
}

function matching(
  names: { name: string; detail?: string }[],
  prefix: string,
  insertSuffix = '',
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
      insertText: n.name + insertSuffix,
      label: n.name,
      detail: n.detail,
    }))
}

const FILE_TYPES = new Set(['file', 'file_list'])

/** Names the project holds: collections, kinds and their fields. */
function nameSuggestions(
  context: AutocompleteContext,
  names: ProjectNames,
  text: string,
  prefix: string,
): Suggestion[] {
  const lines = text.split('\n')
  const offsets = lineStartOffsets(lines)
  const lineIdx = lineIndexAtOffset(offsets, context.replaceFrom)
  const fieldsOf = (schema: string | null) =>
    names.schemas
      .filter((s) => schema === null || s.name === schema)
      .flatMap((s) => s.fields)
  switch (context.kind) {
    case 'collection':
      return matching(names.collections, prefix)
    case 'schema':
      return matching(names.schemas, prefix)
    case 'context-schema':
      return matching(names.schemas, prefix, '.')
    case 'context-field': {
      const line = lines[lineIdx].slice(
        0,
        context.replaceFrom - offsets[lineIdx],
      )
      const schema = /([\w]+)\.$/.exec(line)?.[1] ?? null
      if (!schema) return []
      return matching(
        fieldsOf(schema).map((f) => ({ name: f.name, detail: f.type })),
        prefix,
      )
    }
    case 'lookup-field': {
      const schema = lookupSchemaAt(lines, lineIdx)
      return matching(
        fieldsOf(schema).map((f) => ({ name: f.name, detail: f.type })),
        prefix,
        ': ',
      )
    }
    case 'lookup-file': {
      const schema = lookupSchemaAt(lines, lineIdx)
      return matching(
        fieldsOf(schema)
          .filter((f) => FILE_TYPES.has(f.type))
          .map((f) => ({ name: f.name, detail: f.type })),
        prefix,
      )
    }
    case 'context-ref':
      return matching(
        stepKeys(lines, lineIdx, 'context').map((name) => ({ name })),
        prefix,
        '}',
      )
    case 'param-ref':
      return matching(
        stepKeys(lines, lineIdx, 'params').map((name) => ({ name })),
        prefix,
        '}',
      )
    case 'out-ref':
      return matching(
        stepKeys(lines, lineIdx, 'outputs').map((name) => ({ name })),
        prefix,
        '}',
      )
    case 'in-ref':
      return matching(
        stepKeys(lines, lineIdx, 'files', true).map((name) => ({ name })),
        prefix,
        '}',
      )
    default:
      return []
  }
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

  // `plugin: <prefix>`
  const pluginMatch = /^\s*plugin:\s*([^\s#]*)$/.exec(upToCursor)
  if (pluginMatch) {
    const prefix = pluginMatch[1]
    return {
      kind: 'plugin',
      replaceFrom: cursor - prefix.length,
      replaceTo: cursor,
    }
  }

  const named = namesContext(lines, lineIdx, upToCursor, cursor)
  if (named) return named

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
      const prefix = keyMatch[2]
      return {
        kind: 'config-key',
        replaceFrom: cursor - prefix.length,
        replaceTo: cursor,
      }
    }
  }

  // value position (`<input name>: <prefix>`) inside an `inputs:` sub-block
  const inputsBlock = findSubBlock(
    lines,
    'inputs',
    block.startLine,
    block.endLine,
  )
  if (
    inputsBlock &&
    lineIdx > inputsBlock.headerLine &&
    lineIdx <= inputsBlock.lastChildLine
  ) {
    const valueMatch = /^(\s*)[\w-]+:\s*(\S*)$/.exec(upToCursor)
    if (valueMatch && valueMatch[1].length > inputsBlock.headerIndent) {
      const prefix = valueMatch[2]
      return {
        kind: 'input-value',
        replaceFrom: cursor - prefix.length,
        replaceTo: cursor,
      }
    }
  }

  return null
}

/** Plugin ids matching whatever's already typed after `plugin:`. */
function pluginIdSuggestions(
  plugins: PluginInfo[],
  prefix: string,
): Suggestion[] {
  return plugins
    .filter((p) => p.id.toLowerCase().startsWith(prefix.toLowerCase()))
    .sort(
      (a, b) =>
        Number(b.builtin) - Number(a.builtin) || a.id.localeCompare(b.id),
    )
    .map((p) => ({ insertText: p.id, label: p.id, detail: p.description }))
}

/** Config keys declared by the step's own plugin, minus ones already set. */
function configKeySuggestions(
  plugins: PluginInfo[],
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
  if (!block?.plugin) return []
  const plugin = plugins.find((p) => p.id === block.plugin)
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

/** `step_id.output_name` references to steps declared earlier in the file. */
function stepOutputSuggestions(
  plugins: PluginInfo[],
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
  if (!block) return []

  const suggestions: Suggestion[] = []
  for (const earlier of blocks) {
    if (earlier.startLine >= block.startLine || !earlier.plugin) continue
    const plugin = plugins.find((p) => p.id === earlier.plugin)
    if (!plugin?.outputs) continue
    for (const output of plugin.outputs) {
      const value = `${earlier.id}.${output.name}`
      if (value.toLowerCase().startsWith(prefix.toLowerCase())) {
        suggestions.push({
          insertText: value,
          label: value,
          detail: output.type,
        })
      }
    }
  }
  return suggestions
}

export function getSuggestions(
  context: AutocompleteContext,
  plugins: PluginInfo[],
  text: string,
  names: ProjectNames = { collections: [], schemas: [] },
): Suggestion[] {
  const prefix = text.slice(context.replaceFrom, context.replaceTo)
  switch (context.kind) {
    case 'plugin':
      return pluginIdSuggestions(plugins, prefix)
    case 'config-key':
      return configKeySuggestions(plugins, text, context.replaceFrom, prefix)
    case 'input-value':
      return stepOutputSuggestions(plugins, text, context.replaceFrom, prefix)
    default:
      return nameSuggestions(context, names, text, prefix)
  }
}
