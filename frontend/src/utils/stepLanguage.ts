import { ENVIRONMENTS, environmentOf } from './workflowEnvironments'

/** The languages a commands step's code can be in. The builder keeps code in a
 * file of the workflow's folder, named after the step, and the step runs it
 * with `<runner> <file>`; YAML written by hand may still hold shell inline. */
export interface StepLanguage {
  id: 'python' | 'r' | 'node' | 'julia' | 'java' | 'shell'
  label: string
  ext: string
  runner: string
}

export const STEP_LANGUAGES: StepLanguage[] = [
  { id: 'python', label: 'Python', ext: 'py', runner: 'python' },
  { id: 'r', label: 'R', ext: 'R', runner: 'Rscript' },
  { id: 'node', label: 'Node', ext: 'js', runner: 'node' },
  { id: 'julia', label: 'Julia', ext: 'jl', runner: 'julia' },
  { id: 'java', label: 'Java', ext: 'java', runner: 'java' },
  { id: 'shell', label: 'Shell', ext: 'sh', runner: 'sh' },
]

const SHELL = STEP_LANGUAGES[STEP_LANGUAGES.length - 1]

/** The languages a step's code file (`file: clean.py`) can be in: Java runs
 * from a .sh file. */
export const FILE_LANGUAGES = STEP_LANGUAGES.filter((l) => l.id !== 'java')

export const languageById = (id: string) =>
  STEP_LANGUAGES.find((l) => l.id === id) ?? SHELL

/** The language a step's environment is for: Python in a Python image, and so
 * on; shell with no environment (or one that isn't a listed language). */
export function languageOfImage(image: string): StepLanguage {
  const env = environmentOf(image)
  return languageById(env?.id ?? 'shell')
}

/** The file a step's code is kept in: `<step id>.<ext>`. */
export const fileFor = (stepId: string, lang: StepLanguage) =>
  `${stepId.replace(/[^\w.-]/g, '_')}.${lang.ext}`

/** The line that runs `file` in `lang`. */
export const runLine = (lang: StepLanguage, file: string) =>
  `${lang.runner} ${file}`

const RUNNER = /^(python3?|Rscript|node|julia|sh|bash|java)\s+(\S+)\s*$/

/** The file a run line points at when it is exactly `<runner> <file>` and that
 * file is one of the workflow's, else null (code written inline, or a line
 * with more on it). */
export function fileOfRunLine(command: string, files: string[]): string | null {
  const m = RUNNER.exec(command.trim())
  return m && files.includes(m[2]) ? m[2] : null
}

/** The language the file's extension says (the runner stays the one on the run
 * line when it names one). */
export function languageOfFile(file: string): StepLanguage {
  const ext = file.split('.').pop() ?? ''
  return (
    STEP_LANGUAGES.find((l) => l.ext === (ext === 'r' ? 'R' : ext)) ?? SHELL
  )
}

/** The line civex runs a step's `file:` with: `python clean.py`. */
export const fileLine = (file: string) =>
  `${languageOfFile(file).runner} ${file}`

/** The image a step's `file:` runs in when neither the step nor the workflow
 * names one ('' for a shell script: this computer, or the host's say). */
export function defaultImageOf(file: string): string {
  const id = languageOfFile(file).id
  return ENVIRONMENTS.find((e) => e.id === id)?.image ?? ''
}

const FILE_NAME =
  /^[A-Za-z0-9_][A-Za-z0-9_.-]*(\/[A-Za-z0-9_][A-Za-z0-9_.-]*)*$/

/** Why `name` can't be a step's code file, or null (civex checks the same). */
export function fileNameProblem(name: string): string | null {
  if (!FILE_NAME.test(name) || name.split('/').includes('..'))
    return 'Use letters, digits, “_”, “-” and “.”, with “/” between folders.'
  const ext = name.includes('.') ? name.slice(name.lastIndexOf('.') + 1) : ''
  if (ext === 'java') return 'Run Java from a .sh file (java Main.java).'
  if (!FILE_LANGUAGES.some((l) => l.ext === ext) && ext !== 'r')
    return `End it in ${FILE_LANGUAGES.map((l) => '.' + l.ext).join(', ')}.`
  return null
}

/** Which language inline commands look written in, when it isn't shell; null
 * when they look like shell (or can't be told). Looks at the lines that have
 * something on them, never runs anything. */
export function looksLike(command: string): StepLanguage | null {
  const lines = command
    .split('\n')
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith('#'))
  if (lines.length === 0) return null
  const first = lines[0]
  if (
    /^(python3?|Rscript|node|sh|bash|java)\s/.test(first) &&
    lines.length === 1
  )
    return null
  if (
    lines.some((l) =>
      /^(import \w|from [\w.]+ import |def \w+\(|class \w+[:(]|print\()/.test(
        l,
      ),
    )
  )
    return languageById('python')
  if (
    lines.some(
      (l) =>
        /^(library|require)\(/.test(l) ||
        /^\w[\w.]*\s*<-\s/.test(l) ||
        /^(read\.csv|write\.csv)\(/.test(l),
    )
  )
    return languageById('r')
  if (
    lines.some((l) =>
      /^(const|let) \w+ = |^require\(['"]|^console\.log\(|^import .* from ['"]/.test(
        l,
      ),
    )
  )
    return languageById('node')
  if (lines.some((l) => /^public (static |final )*class \w+/.test(l)))
    return languageById('java')
  return null
}

/** The sentence for a step whose inline commands look like another language
 * than the shell they run in; null when there is nothing to say. */
export function inlineWarning(command: string): string | null {
  const lang = looksLike(command)
  return lang
    ? `This looks like ${lang.label}, but it runs as shell commands. Move it to a .${lang.ext} file.`
    : null
}
