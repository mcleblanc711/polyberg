import type { ResearchRequest } from '../../../shared/research'

// Ended markets (closed, archived, inactive, or stored as open with an end date long past) are
// left out of the sidebar and of search results unless the user asks for them. The choice is
// saved in localStorage under this key and shared by both requests.
export const SHOW_CLOSED_KEY = 'polyberg:research.showClosed'

export interface ListQuery { project?: string; all_markets?: boolean }

export const listRequest = (query: ListQuery, showClosed: boolean): ResearchRequest =>
  ({operation: 'list', ...query, ...(showClosed ? {include_closed: true} : {})})

export const searchRequest = (reference: string, showClosed: boolean): ResearchRequest =>
  ({operation: 'search', reference, ...(showClosed ? {include_closed: true} : {})})

export const hiddenNote = (hidden: number | undefined): string =>
  hidden ? `${hidden} closed ${hidden === 1 ? 'contract' : 'contracts'} hidden` : ''
