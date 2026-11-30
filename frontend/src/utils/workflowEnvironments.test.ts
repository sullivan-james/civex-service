import { describe, expect, it } from 'vitest'
import {
  DEFAULT_ENVIRONMENT,
  ENVIRONMENTS,
  environmentOf,
} from './workflowEnvironments'

describe('environments', () => {
  it('are saved pinned and still read as their plain label', () => {
    for (const e of ENVIRONMENTS) {
      expect(e.image).toMatch(/@sha256:[0-9a-f]{64}$/)
      expect(environmentOf(e.image)?.label).toBe(e.label)
    }
    expect(environmentOf(DEFAULT_ENVIRONMENT)?.label).toBe('Python')
  })

  it('know a pinned image by its name alone', () => {
    expect(environmentOf('python:3.12-slim')?.label).toBe('Python')
    expect(
      environmentOf('ghcr.io/me/tool:1@sha256:' + 'a'.repeat(64)),
    ).toBeUndefined()
  })
})
