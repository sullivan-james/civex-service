/** The environments a `run:` step can be given by name: a fixed list, each
 * one container image. A step may also name an image of its own. */
export interface Environment {
  id: string
  label: string
  image: string
}

export const ENVIRONMENTS: Environment[] = [
  { id: 'python', label: 'Python', image: 'python:3.12-slim' },
  { id: 'java', label: 'Java', image: 'eclipse-temurin:21-jre' },
  { id: 'r', label: 'R', image: 'rocker/r-ver:4.4' },
  { id: 'node', label: 'Node', image: 'node:22-slim' },
]

/** The listed environment an image is, if any (a digest pin on the end still
 * counts: `python:3.12-slim@sha256:…`). */
export function environmentOf(image: string): Environment | undefined {
  const bare = image.split('@')[0]
  return ENVIRONMENTS.find((e) => e.image === bare)
}

const IMAGE = /^[A-Za-z0-9][A-Za-z0-9._/:@+-]*$/

/** Why `image` can't be an image reference, or null. */
export function imageProblem(image: string): string | null {
  return image && !IMAGE.test(image)
    ? 'An image name has no spaces and can’t start with “-”.'
    : null
}
