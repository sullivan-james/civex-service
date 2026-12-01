/** The environments a `run:` step can be given by name: a fixed list, each
 * one container image. A step may also name an image of its own. */
export interface Environment {
  id: string
  label: string
  image: string
}

/** Each environment is saved as its pinned image (`name@sha256:…`: a host runs
 * nothing it can't pin), and shown by its plain label everywhere. The digests
 * live here and nowhere else; `scripts/refresh-environment-digests.py` updates
 * them (run it when an image has a security update). */
export const ENVIRONMENTS: Environment[] = [
  {
    id: 'python',
    label: 'Python',
    image:
      'python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016',
  },
  {
    id: 'java',
    label: 'Java',
    image:
      'eclipse-temurin:21-jdk@sha256:928e6025be4491872ec701d072bf7a0699a91555b7a346b02b54f3729d832bea',
  },
  {
    id: 'r',
    label: 'R',
    image:
      'rocker/r-ver:4.4@sha256:3dae5d2eeddf74f10e0a81fb6b7ae350295e288000304f438b844b2c1e00fe2c',
  },
  {
    id: 'node',
    label: 'Node',
    image:
      'node:22-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb',
  },
  {
    id: 'julia',
    label: 'Julia',
    image:
      'julia:1.11@sha256:d5ee107d21db337c1d5b32c1c1abb4d5711fc13d8339bee35d48d1512efe0917',
  },
]

/** The environment new commands steps start in (Python). */
export const DEFAULT_ENVIRONMENT = ENVIRONMENTS[0].image

/** The listed environment an image is, if any (a digest pin on the end still
 * counts: `python:3.12-slim@sha256:…`). */
export function environmentOf(image: string): Environment | undefined {
  const bare = image.split('@')[0]
  return ENVIRONMENTS.find((e) => e.image.split('@')[0] === bare)
}

const IMAGE = /^[A-Za-z0-9][A-Za-z0-9._/:@+-]*$/

/** Why `image` can't be an image reference, or null. */
export function imageProblem(image: string): string | null {
  return image && !IMAGE.test(image)
    ? 'An image name has no spaces and can’t start with “-”.'
    : null
}
