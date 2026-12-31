/** Text from someone else with what would not be seen in it written out: control
 * characters, and those that hide or reorder what is around them, so that a
 * command reads as it runs. Line ends and tabs stay. */
export function visibleText(text: string): string {
  return text.replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu, (c) =>
    c === '\n' || c === '\t'
      ? c
      : `\\u{${c.codePointAt(0)!.toString(16).padStart(4, '0')}}`,
  )
}
