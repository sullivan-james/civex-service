/** Working code to start a commands step from: it reads each thing the step
 * gets and writes each thing it gives, by name, with nothing beyond the
 * language's own library (so it runs in a slim image). */

export type IoKind = 'table' | 'files' | 'value'

export interface StarterIo {
  gets: { name: string; kind: IoKind; from?: string }[]
  gives: { name: string; kind: IoKind }[]
}

/** A name as a variable: `Begin Time` -> `begin_time`. */
const ident = (name: string) => {
  const t = name.replace(/[^A-Za-z0-9_]+/g, '_').replace(/^_+|_+$/g, '')
  return /^[A-Za-z_]/.test(t) ? t : `v_${t || 'x'}`
}

const said = (g: StarterIo['gets'][number]) =>
  `${g.kind === 'value' ? 'value' : g.kind}: ${g.name}${g.from ? ` (from ${g.from})` : ''}`

function python({ gets, gives }: StarterIo): string {
  const csv =
    gets.some((g) => g.kind === 'table') ||
    gives.some((g) => g.kind === 'table')
  const out = [
    csv ? 'import csv' : null,
    'import os',
    '',
    gets.length ? 'IN = os.environ["CIVEX_IN"]' : null,
    'OUT = os.environ["CIVEX_OUT"]',
  ].filter((l): l is string => l !== null)
  for (const g of gets) {
    const v = ident(g.name)
    out.push('', `# ${said(g)}`)
    if (g.kind === 'table')
      out.push(
        `with open(f"{IN}/${g.name}.csv", newline="") as f:`,
        `    ${v} = list(csv.DictReader(f))  # rows, each a dict by column`,
      )
    else if (g.kind === 'files')
      out.push(
        `${v} = sorted(`,
        `    os.path.join(IN, "${g.name}", n) for n in os.listdir(f"{IN}/${g.name}")`,
        `)  # the paths of the files`,
      )
    else out.push(`${v} = open(f"{IN}/${g.name}").read().strip()`)
  }
  out.push('', '# Your code here.')
  const table = gets.find((g) => g.kind === 'table')
  for (const g of gives) {
    out.push('', `# gives ${g.kind === 'value' ? 'value' : g.kind}: ${g.name}`)
    if (g.kind === 'table') {
      const rows = table ? ident(table.name) : 'rows'
      if (!table) out.push('rows = []  # dicts, one per row')
      out.push(
        `with open(f"{OUT}/${g.name}.csv", "w", newline="") as f:`,
        `    w = csv.DictWriter(f, fieldnames=list(${rows}[0]) if ${rows} else [])`,
        '    w.writeheader()',
        `    w.writerows(${rows})`,
      )
    } else if (g.kind === 'files')
      out.push(
        `os.makedirs(f"{OUT}/${g.name}", exist_ok=True)`,
        `# write each file into f"{OUT}/${g.name}/"`,
      )
    else
      out.push(
        `with open(f"{OUT}/${g.name}", "w") as f:`,
        '    f.write(str(""))  # the value',
      )
  }
  return out.join('\n') + '\n'
}

function shell({ gets, gives }: StarterIo): string {
  const out = ['set -eu']
  for (const g of gets) {
    const v = ident(g.name)
    out.push('', `# ${said(g)}`)
    if (g.kind === 'table') out.push(`${v}="$CIVEX_IN/${g.name}.csv"`)
    else if (g.kind === 'files')
      out.push(`${v}_dir="$CIVEX_IN/${g.name}"  # one file per entry`)
    else out.push(`${v}=$(cat "$CIVEX_IN/${g.name}")`)
  }
  out.push('', '# Your commands here.')
  for (const g of gives) {
    out.push('', `# gives ${g.kind === 'value' ? 'value' : g.kind}: ${g.name}`)
    if (g.kind === 'table')
      out.push(`# write a CSV with a header row to "$CIVEX_OUT/${g.name}.csv"`)
    else if (g.kind === 'files') out.push(`mkdir -p "$CIVEX_OUT/${g.name}"`)
    else out.push(`echo "" > "$CIVEX_OUT/${g.name}"`)
  }
  return out.join('\n') + '\n'
}

function r({ gets, gives }: StarterIo): string {
  const out = [
    gets.length ? 'IN <- Sys.getenv("CIVEX_IN")' : null,
    'OUT <- Sys.getenv("CIVEX_OUT")',
  ].filter((l): l is string => l !== null)
  for (const g of gets) {
    const v = ident(g.name)
    out.push('', `# ${said(g)}`)
    if (g.kind === 'table')
      out.push(
        `${v} <- read.csv(file.path(IN, "${g.name}.csv"), check.names = FALSE)`,
      )
    else if (g.kind === 'files')
      out.push(
        `${v} <- list.files(file.path(IN, "${g.name}"), full.names = TRUE)`,
      )
    else
      out.push(
        `${v} <- trimws(paste(readLines(file.path(IN, "${g.name}")), collapse = "\\n"))`,
      )
  }
  out.push('', '# Your code here.')
  const table = gets.find((g) => g.kind === 'table')
  for (const g of gives) {
    out.push('', `# gives ${g.kind === 'value' ? 'value' : g.kind}: ${g.name}`)
    if (g.kind === 'table')
      out.push(
        `write.csv(${table ? ident(table.name) : 'data.frame()'}, file.path(OUT, "${g.name}.csv"), row.names = FALSE)`,
      )
    else if (g.kind === 'files')
      out.push(`dir.create(file.path(OUT, "${g.name}"), showWarnings = FALSE)`)
    else out.push(`writeLines("", file.path(OUT, "${g.name}"))`)
  }
  return out.join('\n') + '\n'
}

function node({ gets, gives }: StarterIo): string {
  const out = [
    "const fs = require('fs')",
    "const path = require('path')",
    gets.length ? 'const IN = process.env.CIVEX_IN' : null,
    'const OUT = process.env.CIVEX_OUT',
  ].filter((l): l is string => l !== null)
  for (const g of gets) {
    const v = ident(g.name)
    out.push('', `// ${said(g)}`)
    if (g.kind === 'table')
      out.push(
        `const ${v}Csv = fs.readFileSync(path.join(IN, '${g.name}.csv'), 'utf8')  // CSV text, header row first`,
      )
    else if (g.kind === 'files')
      out.push(
        `const ${v} = fs.readdirSync(path.join(IN, '${g.name}')).sort().map((n) => path.join(IN, '${g.name}', n))`,
      )
    else
      out.push(
        `const ${v} = fs.readFileSync(path.join(IN, '${g.name}'), 'utf8').trim()`,
      )
  }
  out.push('', '// Your code here.')
  for (const g of gives) {
    out.push('', `// gives ${g.kind === 'value' ? 'value' : g.kind}: ${g.name}`)
    if (g.kind === 'table')
      out.push(
        `fs.writeFileSync(path.join(OUT, '${g.name}.csv'), '')  // CSV text, header row first`,
      )
    else if (g.kind === 'files')
      out.push(`fs.mkdirSync(path.join(OUT, '${g.name}'), { recursive: true })`)
    else out.push(`fs.writeFileSync(path.join(OUT, '${g.name}'), '')`)
  }
  return out.join('\n') + '\n'
}

/** The starter for a language (`python`, `r`, `node`, `shell`); null for one
 * there is none for. */
export function starterCode(language: string, io: StarterIo): string | null {
  if (language === 'python') return python(io)
  if (language === 'shell') return shell(io)
  if (language === 'r') return r(io)
  if (language === 'node') return node(io)
  return null
}
