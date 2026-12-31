import type { Slot, StepInfo } from '../api/steps'
import {
  isCode,
  newStepId,
  type DraftGive,
  type DraftInput,
  type DraftStep,
  type PortKind,
} from './workflowModel'

/**
 * The ports of a workflow as the builder shows them: what each step gives,
 * and what a step can take. Read from the workflow and from what civex's own
 * steps declare, never from a run, so it is right before anything has run.
 * The rules are civex's (`workflows/contract_validation.py`): data flows only
 * down, and a port's kind must be the one asked for.
 */

export const SAVE = 'civex/save'

export interface Port {
  name: string
  /** Null: from a step this server doesn't know. */
  kind: PortKind | null
  /** The place (from 0) of the step that gives it; null: given at the start. */
  from: number | null
  /** What it is, in the words of the step that gives it. */
  about: string
}

const stepOf = (step: DraftStep, infos: StepInfo[]) =>
  infos.find((p) => p.id === step.uses)

/** The ports `step` gives, by name. */
export function givesOf(
  step: DraftStep,
  infos: StepInfo[],
): Omit<Port, 'from'>[] {
  const named = Object.entries(step.gives)
  if (isCode(step))
    return named.map(([name, g]) => ({ name, kind: g.kind ?? null, about: '' }))
  const own = stepOf(step, infos)?.gives ?? []
  const all: [string, DraftGive][] = named.length
    ? named
    : own.map((slot) => [slot.name, {}])
  return all.map(([name, g]) => {
    const slot = own.find((x) => x.name === (g.slot ?? name))
    return { name, kind: slot?.kind ?? null, about: slot?.description ?? '' }
  })
}

/** Every port the step at `index` can take: what is given at the start, then
 * what each step above gives, in order. */
export function portsAbove(
  index: number,
  steps: DraftStep[],
  inputs: DraftInput[],
  infos: StepInfo[],
): Port[] {
  return [
    ...inputs.map((i) => ({
      name: i.key,
      kind: i.type,
      from: null,
      about: i.label,
    })),
    ...steps
      .slice(0, index)
      .flatMap((s, from) => givesOf(s, infos).map((p) => ({ ...p, from }))),
  ]
}

/** Every port name of the workflow: each is given once. */
export const portNames = (
  steps: DraftStep[],
  inputs: DraftInput[],
  infos: StepInfo[],
) => portsAbove(steps.length, steps, inputs, infos).map((p) => p.name)

export const fits = (want: PortKind | undefined, port: Port) =>
  want === undefined || port.kind === null || port.kind === want

/** Its own ports a built-in step needs and was not given. */
export const missingGets = (step: DraftStep, infos: StepInfo[]): Slot[] =>
  (stepOf(step, infos)?.gets ?? []).filter(
    (slot) => slot.required && !step.gets[slot.name],
  )

/** What a step takes that nothing above it gives (its step was moved below
 * or removed): each as its own name for it and the port. */
export function brokenGets(
  index: number,
  steps: DraftStep[],
  inputs: DraftInput[],
  infos: StepInfo[],
): [string, string][] {
  const above = new Set(
    portsAbove(index, steps, inputs, infos).map((p) => p.name),
  )
  return Object.entries(steps[index].gets).filter(
    ([, port]) => port && !above.has(port),
  )
}

/** A new step put at `index` of `steps`, ready to use: the ports it gives
 * under names nothing else has, and what it needs taken from the nearest
 * step above that gives that kind. Save takes what fits, though it needs
 * none of it: rows if there are any, else files. */
export function wired(
  step: DraftStep,
  index: number,
  steps: DraftStep[],
  inputs: DraftInput[],
  infos: StepInfo[],
): DraftStep {
  const info = stepOf(step, infos)
  if (!info) return step
  const taken = portNames(steps, inputs, infos)
  const gives: Record<string, DraftGive> = {}
  for (const slot of info.gives) {
    const name = newStepId(slot.name, [...taken, ...Object.keys(gives)])
    gives[name] = { slot: slot.name }
  }
  const above = portsAbove(index, steps, inputs, infos).reverse()
  const gets = { ...step.gets }
  for (const slot of info.gets) {
    if (step.uses === SAVE && slot.kind !== 'table' && gets.rows) break
    if (step.uses === SAVE && slot.kind === 'value') break
    const from = above.find((p) => p.kind === slot.kind)
    if (from && !gets[slot.name]) gets[slot.name] = from.name
  }
  return { ...step, gets, gives }
}
