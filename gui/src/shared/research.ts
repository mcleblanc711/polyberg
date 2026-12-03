export const RESEARCH_OPERATIONS = [
  'init', 'search', 'inspect', 'follow', 'list', 'show', 'refresh', 'unfollow', 'refollow',
  'status', 'tags', 'archive', 'unarchive', 'projects', 'project_create', 'project_add',
  'project_remove', 'note', 'verify', 'rules', 'annotate', 'relate', 'compare', 'history',
  'price_history', 'book', 'packet', 'render', 'venue_search', 'venue_preview', 'venue_link',
  'venue_unlink', 'venues'
] as const
export const SPANS = ['1d', '1w', '1m', 'max'] as const
export type ResearchSpan = typeof SPANS[number]
export const RESEARCH_IPC = {
  request: 'research:request', watchStart: 'research:watch:start', watchStop: 'research:watch:stop',
  changed: 'research:changed', workspace: 'workspace:select'
} as const
export const STATUSES = ['discovered', 'screening', 'researching', 'monitoring', 'rejected', 'archived'] as const
export const CATEGORIES = ['observation', 'evidence_summary', 'question', 'catalyst', 'hypothesis', 'scenario', 'contradiction', 'model_interpretation'] as const
export const RELATIONSHIPS = ['related', 'same_topic', 'correlated', 'mutually_exclusive', 'exhaustive', 'complementary', 'overlapping', 'alternative_deadline', 'same_measurement', 'implication', 'causal', 'prerequisite'] as const
// Other venues are information only; Polymarket remains the sole trading venue.
export const VENUES = ['kalshi', 'manifold'] as const
export const VENUE_RELATIONS = ['same', 'near', 'related', 'mirror'] as const
export const ORIENTATIONS = ['same', 'inverted'] as const
export type VenueName = typeof VENUES[number]
export type VenueRelation = typeof VENUE_RELATIONS[number]
export type VenueOrientation = typeof ORIENTATIONS[number]
export const ANNOTATIONS = ['conditions', 'oracle', 'resolution_source', 'fallback', 'ambiguity', 'dispute', 'measurement_period', 'resolution_deadline'] as const
export interface ResearchSource { url: string; title?: string; published_at?: string | null; observed_at?: string | null }
export interface ResearchRequest {
  operation: typeof RESEARCH_OPERATIONS[number]
  reference?: string; market?: string; event?: string; project?: string
  all_markets?: boolean; include_closed?: boolean; status?: string; tags?: string[]
  category?: string; text?: string; sources?: ResearchSource[]; entry_id?: number
  version_id?: number; kind?: string; source_url?: string; other_market?: string; packet_id?: string
  span?: ResearchSpan; refetch?: boolean
  venue?: VenueName; external_id?: string; external_outcome?: string; outcome_id?: string
  relation?: VenueRelation; orientation?: VenueOrientation; link_id?: number
}
export interface ResearchOutcome {
  outcome_id: string; index: number; label: string; token_id: string | null
  position_id: string | null; asset_id: string | null
}
export interface ResearchIdentity {
  market_id: string; event_id: string | null; slug: string | null; question: string
  condition_id: string | null; question_id: string | null; protocol: string | null
  lifecycle: string; trading_start: string | null; trading_end: string | null
  page_url: string | null; api_url: string; outcomes: ResearchOutcome[]
}
export interface ResearchQuote {
  outcome_id: string; displayed_price: number | null; displayed_at: string | null
  best_bid: number | null; best_ask: number | null; midpoint: number | null; last_trade: number | null
  book_retrieved_at: string | null; midpoint_retrieved_at: string | null
  last_trade_retrieved_at: string | null; book_timestamp: string | null
  source_urls: string[]; warnings: string[]
}
export interface RulesAnnotation {
  annotation_id: number; kind: string; text: string; source_url: string
  created_at: string; rules_version_id: number; needs_review: boolean
}
export interface ResearchRules {
  text: string; text_sha256: string; api_url: string; page_url: string | null
  resolution_source: string | null; resolution_status: string | null
  rules_version_id: number; first_retrieved_at: string; observations: string[]; annotations: RulesAnnotation[]
}
export interface ResearchEntry {
  entry_id: number; category: string; text: string; created_at: string
  verified_at: string | null; sources: ResearchSource[]
}
export interface ResearchRelationship {
  relationship_id: number; from_market: string; to_market: string; kind: string
  explanation: string; source_url: string | null; created_at: string
}
export interface ResearchMarket {
  identification: ResearchIdentity; status: string; followed: boolean; tags: string[]; projects: string[]
  snapshot: { snapshot_id: number; retrieved_at: string; rules_version_id: number | null; quotes: ResearchQuote[]; warnings: string[] } | null
  rules: ResearchRules | null; entries: ResearchEntry[]; relationships: ResearchRelationship[]
  last_attempt_at: string | null; last_success_at: string | null; warnings: string[]
}
export interface ResearchActivity {
  retrieved_at: string; volume_total: number | null; volume_24h: number | null; volume_1w: number | null
  liquidity: number | null; price_change_1d: number | null; price_change_1w: number | null; spread: number | null
  open_interest: number | null; open_interest_retrieved_at: string | null; source_urls: string[]; warnings: string[]
}
export interface ResearchEventContext { title: string; description: string | null; page_url: string | null; retrieved_at: string | null }
export type VenueMoneyKind = 'real' | 'play' | 'forecast'
export type VenuePriceKind = 'last_trade' | 'midpoint' | 'play_money_probability' | 'community_forecast'
export type VenueStatus = 'open' | 'closed' | 'resolved' | 'unknown'
export interface VenueRules {
  primary: string; primary_sha256: string; secondary: string | null; secondary_sha256: string | null
  sources: {name: string; url: string}[]; terms_url: string | null
}
export interface VenueOutcome { key: string; label: string }
export interface VenueQuote {
  outcome_key: string; probability: number | null; price_kind: VenuePriceKind
  best_bid: number | null; best_ask: number | null; volume: number | null; volume_unit: string | null
  volume_24h: number | null; open_interest: number | null; open_interest_unit: string | null
  traders: number | null; forecasters: number | null; upstream_as_of: string | null; warnings: string[]
}
export interface VenueMarket {
  venue: VenueName; external_id: string; parent_id: string | null; title: string; url: string | null
  api_url: string; status: VenueStatus; close_time: string | null; market_type: string | null
  money_kind: VenueMoneyKind; data_source: string; delay_note: string | null; mirror_hint: boolean
  outcomes: VenueOutcome[]; warnings: string[]
}
export interface VenueObservation { market: VenueMarket; rules: VenueRules | null; quotes: VenueQuote[]; retrieved_at: string }
export interface VenueCandidate {
  venue: VenueName; external_id: string; parent_id: string | null; title: string; url: string | null
  status: VenueStatus; close_time: string | null; market_type: string | null; money_kind: VenueMoneyKind
  probability: number | null; price_kind: VenuePriceKind; traders: number | null
  open_interest: number | null; mirror_hint: boolean; score: number
}
export interface VenueSearchResult { venue: VenueName; query: string; configured: boolean; candidates: VenueCandidate[] }
export interface VenueLink {
  link_id: number; market_id: string; outcome_id: string; venue: VenueName; external_id: string
  external_outcome: string; relation: VenueRelation; orientation: VenueOrientation; note: string
  linked_rules_version_id: number | null; created_at: string
}
export interface VenueComparison {
  link: VenueLink; market: VenueMarket | null; rules: VenueRules | null; rules_version_id: number | null
  rules_changed_since_link: boolean; quote: VenueQuote | null; effective_probability: number | null
  derivation: 'direct' | 'inverted'; polymarket_probability: number | null
  polymarket_price_kind: 'midpoint' | 'displayed_price' | 'last_trade' | null; polymarket_as_of: string | null
  gap_pp: number | null; retrieved_at: string | null; warnings: string[]
}
export interface VenueCompareResult { market_id: string; configured: Record<string, boolean>; comparisons: VenueComparison[] }
export interface VenueSummary {
  link_id: number; venue: VenueName; relation: VenueRelation; title: string | null
  money_kind: VenueMoneyKind | null; price_kind: VenuePriceKind | null
  effective_probability: number | null; gap_pp: number | null; retrieved_at: string | null
}
export interface ResearchList {
  markets: ResearchMarket[]; projects: { name: string; created_at: string }[]
  activity: Record<string, ResearchActivity>; events: Record<string, ResearchEventContext>
  venues: Record<string, VenueSummary[]>
}
export interface ResearchPricePoint { t: number; p: number; r: number }
export interface ResearchPriceSeries {
  outcome_id: string; label: string; asset_id: string | null; span: ResearchSpan
  source_url: string | null; retrieved_at: string | null; points: ResearchPricePoint[]; warnings: string[]
}
export interface ResearchPriceHistory { market_id: string; span: ResearchSpan; series: ResearchPriceSeries[] }
export interface ResearchBookLevel { price: number; size: number; cumulative: number }
export interface ResearchOutcomeBook {
  outcome_id: string; label: string; asset_id: string | null; bids: ResearchBookLevel[]; asks: ResearchBookLevel[]
  bid_levels: number; ask_levels: number; best_bid: number | null; best_ask: number | null
  spread: number | null; book_midpoint: number | null
  tick_size: number | null; min_order_size: number | null; book_timestamp: string | null
  retrieved_at: string | null; source_url: string | null; warnings: string[]
}
export interface ResearchBook { market_id: string; outcomes: ResearchOutcomeBook[] }
export interface ResearchRulesChange {
  previous_version_id: number; text_diff: string[]; fields: Record<string, [string | null, string | null]>
}
export interface ResearchRulesResult { versions: ResearchRules[]; changes: Record<string, ResearchRulesChange> }
export interface ResearchDiscovery {
  events: {event_id: string; title: string; expected_market_ids: string[]}[]
  markets: {identification: ResearchIdentity; warnings: string[]}[]; warnings: string[]
}
export interface ResearchPacketResult {
  packet_id: string; snapshot_sha256: string
  packet: { markets: ResearchMarket[]; warnings: string[]; generated_at: string }
  contents: Record<'canonical.json' | 'shared.md' | 'gpt.md' | 'claude.md', string>
  export?: { directory: string }
}
export interface ResearchBridge {
  request: <T = Record<string, unknown>>(request: ResearchRequest) => Promise<T>
  selectWorkspace: (workspace: 'research' | 'legacy') => Promise<void>
  onChange: (cb: () => void) => () => void
}

// Validate before spawning; Python independently rejects unknown operations and fields.
export function validateResearchRequest(value: unknown): ResearchRequest {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('Invalid research request')
  const v = value as Record<string, unknown>
  const strings = ['reference', 'market', 'event', 'project', 'status', 'category', 'text', 'kind', 'source_url', 'other_market', 'packet_id', 'external_id', 'external_outcome', 'outcome_id']
  const keys = new Set(['operation', ...strings, 'all_markets', 'include_closed', 'refetch', 'span', 'tags', 'sources', 'entry_id', 'version_id', 'venue', 'relation', 'orientation', 'link_id'])
  if (Object.keys(v).some(k => !keys.has(k)) || !RESEARCH_OPERATIONS.includes(v.operation as never)) throw new Error('Invalid research operation or field')
  for (const key of strings) if (v[key] !== undefined && (typeof v[key] !== 'string' || (v[key] as string).length > 200000)) throw new Error('Invalid research string')
  for (const key of ['all_markets', 'include_closed', 'refetch']) if (v[key] !== undefined && typeof v[key] !== 'boolean') throw new Error('Invalid research flag')
  if (v.span !== undefined && !SPANS.includes(v.span as never)) throw new Error('Invalid price history span')
  if (v.venue !== undefined && !VENUES.includes(v.venue as never)) throw new Error('Invalid venue')
  if (v.relation !== undefined && !VENUE_RELATIONS.includes(v.relation as never)) throw new Error('Invalid venue relation')
  if (v.orientation !== undefined && !ORIENTATIONS.includes(v.orientation as never)) throw new Error('Invalid venue orientation')
  if (v.external_id !== undefined && !/^[A-Za-z0-9._:-]{1,200}$/.test(v.external_id as string)) throw new Error('Invalid venue market identifier')
  for (const key of ['external_outcome', 'outcome_id']) if (v[key] !== undefined && (v[key] as string).length > 200) throw new Error('Invalid venue outcome')
  for (const key of ['entry_id', 'version_id', 'link_id']) if (v[key] !== undefined && (!Number.isSafeInteger(v[key]) || (v[key] as number) < 1)) throw new Error('Invalid research ID')
  if (v.tags !== undefined && (!Array.isArray(v.tags) || v.tags.some(t => typeof t !== 'string'))) throw new Error('Invalid research tags')
  if (v.sources !== undefined) {
    if (!Array.isArray(v.sources)) throw new Error('Invalid research sources')
    for (const source of v.sources) {
      if (!source || typeof source !== 'object' || Array.isArray(source) || typeof source.url !== 'string') throw new Error('Invalid source')
      if (Object.keys(source).some(k => !['url', 'title', 'published_at', 'observed_at'].includes(k))) throw new Error('Invalid source field')
      if (Object.values(source).some(x => x !== null && typeof x !== 'string')) throw new Error('Invalid source value')
      const url = new URL(source.url)
      if (!['http:', 'https:'].includes(url.protocol)) throw new Error('Invalid source URL')
    }
  }
  if (new TextEncoder().encode(JSON.stringify(v)).length > 2000000) throw new Error('Research request too large')
  return v as unknown as ResearchRequest
}
