import { api } from './client'

/** An organisation someone works for, with its ROR id when known. */
export interface Affiliation {
  name: string
  ror?: string | null
}

/** A creator (author) or contributor: a person with given and family names,
 * or an organisation with a name. A contributor's `role` is a DataCite contributor type. */
export interface Party {
  type: 'person' | 'organisation'
  given?: string
  family?: string
  name?: string
  orcid?: string | null
  affiliations?: Affiliation[]
  role?: string | null
}

export interface Licence {
  spdx_id?: string | null
  name?: string | null
  url?: string | null
}

export interface Funding {
  funder_name: string
  funder_id?: string | null
  funder_id_type?: string | null
  award_number?: string | null
  award_title?: string | null
  award_uri?: string | null
}

export interface RelatedIdentifier {
  relation: string
  identifier: string
  scheme: string
}

/** The project's citation (`GET /citation`): each release made from now on
 * freezes a copy of it. */
export interface Citation {
  title: string
  description: string | null
  creators: Party[]
  contributors: Party[]
  licence: Licence | null
  keywords: string[]
  language: string | null
  funding: Funding[]
  related_identifiers: RelatedIdentifier[]
  publisher: string | null
  resource_type: string
}

/** The words a citation takes from DataCite, and common licences. */
export interface CitationLists {
  roles: string[]
  relations: string[]
  schemes: string[]
  resource_types: string[]
  licences: Record<string, string>
}

export const citationApi = {
  get: () => api.get<Citation>('/citation'),
  update: (body: Partial<Citation>) => api.patch<Citation>('/citation', body),
  lists: () => api.get<CitationLists>('/citation/lists'),
}

/** How a creator is shown: `Given Family`, or an organisation's name. */
export function partyName(p: Party): string {
  if (p.type === 'organisation') return p.name ?? ''
  return [p.given, p.family].filter(Boolean).join(' ')
}
