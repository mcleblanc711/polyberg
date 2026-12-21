export const RESEARCH_OPERATIONS = [
  'init', 'search', 'inspect', 'follow', 'list', 'show', 'refresh', 'unfollow', 'refollow',
  'status', 'tags', 'archive', 'unarchive', 'projects', 'project_create', 'project_add',
  'project_remove', 'note', 'verify', 'rules', 'annotate', 'relate', 'compare', 'history',
  'price_history', 'book', 'packet', 'render', 'venue_search', 'venue_preview', 'venue_link',
  'venue_unlink', 'venues', 'relationship_verify', 'relationship_unverify', 'scenarios', 'hedge',
  'spec_propose', 'spec_set', 'spec_verify', 'spec_reject', 'specs', 'observables',
  'hedge_save', 'hedge_studies', 'affected', 'observations_import', 'observations', 'rate_board'
] as const
export const SPANS = ['1d', '1w', '1m', 'max'] as const
// polyberg.research.affected.MAX_DEPTH
export const MAX_AFFECTED_DEPTH = 3
export type ResearchSpan = typeof SPANS[number]
export const RESEARCH_IPC = {
  request: 'research:request', watchStart: 'research:watch:start', watchStop: 'research:watch:stop',
  changed: 'research:changed', workspace: 'workspace:select', importObservations: 'research:observations:import'
} as const
// polyberg.research.observations.portwatch.MAX_BYTES: a PortWatch file travels in its request.
export const MAX_OBSERVATION_FILE_BYTES = 32000000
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
export const SIDES = ['YES', 'NO'] as const
export type Side = typeof SIDES[number]
export const SIZING_MODES = ['shares', 'budget', 'max_loss_in_target', 'min_retained_profit'] as const
export type SizingMode = typeof SIZING_MODES[number]
// Classes in rank order (scenarios.CLASSES); deterministic kinds can become constraints once verified.
export const HEDGE_CLASSES = ['guaranteed_arbitrage', 'full_downside_hedge', 'partial_hedge', 'no_protection'] as const
export const DETERMINISTIC_KINDS = ['mutually_exclusive', 'exhaustive', 'implication'] as const
// Measurement specs (polyberg.research.measurement.SpecFields): the same choices and limits.
export const AGGREGATIONS = ['SUM', 'MAX', 'MIN', 'MEAN', 'ROLLING_MEAN_ON', 'MAX_ROLLING_MEAN', 'FIRST_PASSAGE_BY'] as const
export const SPEC_OPERATORS = ['>=', '>', '<=', '<', 'between'] as const
export const REVISION_POLICIES = ['final_published', 'sticky_first_qualifying', 'unknown'] as const
export interface SpecFields {
  observable_key: string; aggregation: typeof AGGREGATIONS[number]; window_start?: string | null; window_end: string
  rolling_days?: number | null; operator: typeof SPEC_OPERATORS[number]; threshold?: number | null
  band_low?: number | null; band_high?: number | null; rounding?: string | null
  revision_policy: typeof REVISION_POLICIES[number]; vessel_scope: string; rule_quote: string; note?: string | null
}
export interface MeasurementSpec extends SpecFields {
  spec_id: number; market_id: string; rules_version_id: number; rules_sha256: string; identity_sha256: string
  status: 'proposed' | 'verified' | 'rejected'; source: string; created_at: string
  stale: boolean; stale_reason: string | null; identity_stale: boolean; effective: 'proposed' | 'verified' | 'rejected' | 'stale'
}
export interface SpecDerivation {
  from_market: string; to_market: string; from_spec: number; to_spec: number; observable_key: string
  rule: string | null; reason: string; relationship_id?: number
}
export interface SpecEntry {
  market_id: string; current: MeasurementSpec | null; history: MeasurementSpec[]
  siblings: {market_id: string; question: string; spec_id: number; effective: string}[]
  derivations: SpecDerivation[]
}
export interface SpecProposal { market_id: string; spec_id: number | null; reason: string | null; warnings: string[] }
export interface DerivationReport { derived: SpecDerivation[]; confirming: SpecDerivation[]; removed: Record<string, unknown>[]; not_derived: SpecDerivation[] }
// Hypothetical legs the user types in. Never positions, balances or orders.
export interface ResearchLeg { market: string; side: Side; shares: number; price: number }
export interface HedgePrimary { market: string; side: Side; shares: number; entry_price: number }
export interface HedgeSizing { mode: SizingMode; value: number }
export interface ResearchSource { url: string; title?: string; published_at?: string | null; observed_at?: string | null }
export interface ResearchRequest {
  operation: typeof RESEARCH_OPERATIONS[number]
  reference?: string; market?: string; event?: string; project?: string
  all_markets?: boolean; include_closed?: boolean; status?: string; tags?: string[]
  category?: string; text?: string; sources?: ResearchSource[]; entry_id?: number
  version_id?: number; kind?: string; source_url?: string; other_market?: string; packet_id?: string
  span?: ResearchSpan; refetch?: boolean; since?: string
  venue?: VenueName; external_id?: string; external_outcome?: string; outcome_id?: string
  relation?: VenueRelation; orientation?: VenueOrientation; link_id?: number
  relationship_id?: number; market_ids?: string[]; legs?: ResearchLeg[]; primary?: HedgePrimary
  candidates?: string[]; sizing?: HedgeSizing; fee_rate?: number
  scenario_probabilities?: Record<string, number>; reduce_fraction?: number
  spec_id?: number; spec?: SpecFields
  // Packet v2 (relationship context) and affected contracts (M05).
  context?: boolean; depth?: number
  // Observations (M06): a PortWatch file the user picked, read by the main process.
  content?: string; file_name?: string; observable_key?: string; date_from?: string; date_to?: string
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
  // Research responses only; frozen packets carry none of these.
  verified_at?: string | null; relationship_class?: 'deterministic' | 'probabilistic' | 'hypothesis' | 'context'
  role?: 'constraint' | 'context'
  // Set on implications derived from two measurement specs; these follow their specs.
  derived_rule?: string | null; derived_specs?: number[]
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
  // Ended markets left out of this listing (absent from older responses).
  hidden_closed?: number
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
  // expected_market_ids is every child (following an event follows all of them); contracts
  // lists only the children shown, which leaves out ended ones unless include_closed is set;
  // open_market_ids is every child that has not ended, in both modes.
  events: {event_id: string; title: string; expected_market_ids: string[]; contracts?: ResearchIdentity[]; open_market_ids?: string[]}[]
  markets: {identification: ResearchIdentity; warnings: string[]}[]; warnings: string[]
  hidden_closed?: number
}
export interface ResearchPacketResult {
  packet_id: string; snapshot_sha256: string
  packet: { schema_version: 'polyberg_research_packet_v1' | 'polyberg_research_packet_v2' | 'polyberg_research_packet_v3'; markets: ResearchMarket[]; warnings: string[]; generated_at: string }
  contents: Record<'canonical.json' | 'shared.md' | 'gpt.md' | 'claude.md', string>
  export?: { directory: string }
}
export interface HedgeFill {
  requested: number | null; shares: number; average_price: number | null; notional: number
  fees: number; levels_used: number; insufficient_depth: boolean
}
export interface HedgeConstraint { kind: string; members: string[]; provenance: string }
export interface HedgeContext {
  relationship_id: number; from_market: string; to_market: string; kind: string; relationship_class: string
  verified: boolean; explanation: string; source_url: string | null; reason: string
}
export interface HedgeScenarioRow {
  key: string; label: string; primary_lifetime: number; hedge: number; combined_lifetime: number
  primary_incremental: number | null; combined_incremental: number | null
  losing: boolean; covered: boolean; probability: number | null
}
export interface HedgeCandidate {
  market: string; side: Side; label: string; kind: typeof HEDGE_CLASSES[number]; insufficient_depth: boolean
  hedge_shares: number; hedge_cost: number; fill: HedgeFill | null; closed_form_estimate: number | null
  scenarios: HedgeScenarioRow[]; target_scenario: string | null; target_pnl: number | null
  primary_win_pnl: number | null; min_pnl: number; max_pnl: number; worst_case_change: number | null
  incremental_min: number | null; incremental_max: number | null; covered: string[]; uncovered: string[]
  capital_efficiency: number | null; probabilities: string; expected_pnl: number | null
  probability_of_loss: number | null; expected_shortfall: number | null
  constraints: HedgeConstraint[]; warnings: string[]
}
export interface HedgeBaseline {
  name: 'unchanged' | 'exit' | 'reduce'; description: string; available: boolean; pnl_by_scenario: Record<string, number>
  min_pnl: number | null; max_pnl: number | null; warnings: string[]
}
export interface HedgeAnalysis {
  primary: HedgePrimary; primary_label: string; sizing: HedgeSizing; reduce_fraction: number
  fees: string; fee_terms: {market_id: string; rate: number; exponent: number; source: string}[]
  exit: HedgeFill | null; baselines: HedgeBaseline[]; candidates: HedgeCandidate[]
  excluded: {market_id: string; reason: string}[]; constraints: HedgeConstraint[]; context: HedgeContext[]
  probabilities: string; warnings: string[]; limitations: string[]
}
export interface ObservationImport {
  import_id: number; source: string; source_url: string; file_name: string; file_sha256: string
  window_start: string; window_end: string; imported_at: string; rows_read: number; rows_untracked: number
  rows_outside_window: number; values_new: number; values_unchanged: number
}
// One picked file's outcome (M08): its import, or Polyberg's refusal. Files import one after another.
export type ObservationFileResult =
  | {file_name: string; import: ObservationImport; observable_keys: string[]; chokepoint: string | null}
  | {file_name: string; error: string}
export type ObservationImportResult = {canceled: true} | {canceled: false; files: ObservationFileResult[]}
export interface ObservedPoint { date: string; value: number | null; first_seen_at: string | null; vintages: number }
export type ObservedStatus = 'met' | 'not_met' | 'open'
export interface ObservedReadout {
  spec_id: number; market_id: string; observable_key: string; aggregation: string; operator: string
  threshold: number | null; band_low: number | null; band_high: number | null; rolling_days: number | null
  rounding: string | null; revision_policy: string; categories: string[]; window_start: string; window_end: string
  data_through: string | null; days_total: number; days_elapsed: number; days_remaining: number
  missing_dates: string[]; value: number | null; compared_value: number | null; latest_status: ObservedStatus
  met_in_any_vintage: boolean | null; first_met_at: string | null; status: ObservedStatus
  revised_dates: string[]; note: string
}
export interface ObservedCardData {
  market_id: string; spec: MeasurementSpec | null; readout: ObservedReadout | null
  compared: {date: string; value: number}[]; series: ObservedPoint[]; reason: string | null
  imports: ObservationImport[]
}

export interface ResearchBridge {
  request: <T = Record<string, unknown>>(request: ResearchRequest) => Promise<T>
  // Opens a file picker in the main process; the renderer never names a path.
  importObservations: () => Promise<ObservationImportResult>
  selectWorkspace: (workspace: 'research' | 'legacy') => Promise<void>
  onChange: (cb: () => void) => () => void
}

// Validate before spawning; Python independently rejects unknown operations and fields.
export function validateResearchRequest(value: unknown): ResearchRequest {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('Invalid research request')
  const v = value as Record<string, unknown>
  const strings = ['reference', 'market', 'event', 'project', 'status', 'category', 'text', 'kind', 'source_url', 'other_market', 'packet_id', 'external_id', 'external_outcome', 'outcome_id']
  const keys = new Set(['operation', ...strings, ...OBSERVATION_FIELDS, 'all_markets', 'include_closed', 'refetch', 'context', 'depth', 'span', 'since', 'tags', 'sources', 'entry_id', 'version_id', 'venue', 'relation', 'orientation', 'link_id', ...HEDGE_FIELDS])
  if (Object.keys(v).some(k => !keys.has(k)) || !RESEARCH_OPERATIONS.includes(v.operation as never)) throw new Error('Invalid research operation or field')
  for (const key of strings) if (v[key] !== undefined && (typeof v[key] !== 'string' || (v[key] as string).length > 200000)) throw new Error('Invalid research string')
  for (const key of ['all_markets', 'include_closed', 'refetch', 'context']) if (v[key] !== undefined && typeof v[key] !== 'boolean') throw new Error('Invalid research flag')
  if (v.span !== undefined && !SPANS.includes(v.span as never)) throw new Error('Invalid price history span')
  if (v.since !== undefined && (typeof v.since !== 'string' || !isIsoTime(v.since))) throw new Error('Invalid since time')
  if (v.venue !== undefined && !VENUES.includes(v.venue as never)) throw new Error('Invalid venue')
  if (v.relation !== undefined && !VENUE_RELATIONS.includes(v.relation as never)) throw new Error('Invalid venue relation')
  if (v.orientation !== undefined && !ORIENTATIONS.includes(v.orientation as never)) throw new Error('Invalid venue orientation')
  if (v.external_id !== undefined && !/^[A-Za-z0-9._:-]{1,200}$/.test(v.external_id as string)) throw new Error('Invalid venue market identifier')
  for (const key of ['external_outcome', 'outcome_id']) if (v[key] !== undefined && (v[key] as string).length > 200) throw new Error('Invalid venue outcome')
  if (v.depth !== undefined && (!Number.isSafeInteger(v.depth) || (v.depth as number) < 1 || (v.depth as number) > MAX_AFFECTED_DEPTH)) throw new Error('Invalid affected depth')
  for (const key of ['entry_id', 'version_id', 'link_id', 'relationship_id', 'spec_id']) if (v[key] !== undefined && (!Number.isSafeInteger(v[key]) || (v[key] as number) < 1)) throw new Error('Invalid research ID')
  validateHedgeFields(v)
  validateObservationFields(v)
  if (v.spec !== undefined) validateSpecFields(v.spec)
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
  const most = v.operation === 'observations_import' ? MAX_OBSERVATION_FILE_BYTES + 100000 : 2000000
  if (new TextEncoder().encode(JSON.stringify(v)).length > most) throw new Error('Research request too large')
  return v as unknown as ResearchRequest
}

const OBSERVATION_FIELDS = ['content', 'file_name', 'observable_key', 'date_from', 'date_to']
function validateObservationFields(v: Record<string, unknown>): void {
  for (const key of OBSERVATION_FIELDS) if (v[key] !== undefined && typeof v[key] !== 'string') throw new Error('Invalid observation field')
  if ((v.content !== undefined || v.file_name !== undefined) && v.operation !== 'observations_import') throw new Error('Invalid observation field')
  if (v.operation === 'observations_import' && (typeof v.content !== 'string' || typeof v.file_name !== 'string')) throw new Error('An observation import needs a file')
  if (typeof v.content === 'string' && new TextEncoder().encode(v.content).length > MAX_OBSERVATION_FILE_BYTES) throw new Error('The file is larger than 32 MB')
  if (typeof v.file_name === 'string' && (v.file_name.length < 1 || v.file_name.length > 200)) throw new Error('Invalid file name')
  if (v.observable_key !== undefined && !/^[a-z0-9_]+(:[a-z0-9_]+)+$/.test(v.observable_key as string)) throw new Error('Invalid observable key')
  for (const key of ['date_from', 'date_to']) if (v[key] !== undefined && !/^\d{4}-\d{2}-\d{2}$/.test(v[key] as string)) throw new Error('Invalid observation date')
}

const SPEC_REQUIRED = ['observable_key', 'aggregation', 'window_end', 'operator', 'revision_policy', 'vessel_scope', 'rule_quote']
const SPEC_OPTIONAL = ['window_start', 'rolling_days', 'threshold', 'band_low', 'band_high', 'rounding', 'note']
const isDate = (x: unknown): boolean => typeof x === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(x) && !Number.isNaN(Date.parse(`${x}T00:00:00Z`)) && new Date(`${x}T00:00:00Z`).toISOString().startsWith(x)
const text = (x: unknown, most: number): boolean => typeof x === 'string' && x.length >= 1 && x.length <= most
// A measurement spec: an exact allowlist with the same limits as SpecFields.
export function validateSpecFields(value: unknown): SpecFields {
  if (!isObject(value) || Object.keys(value).some(k => !SPEC_REQUIRED.includes(k) && !SPEC_OPTIONAL.includes(k)) || SPEC_REQUIRED.some(k => !(k in value))) throw new Error('Invalid measurement spec')
  const s = value
  if (!text(s.observable_key, 200) || !/^[a-z0-9_]+(:[a-z0-9_]+)+$/.test(s.observable_key as string)) throw new Error('Invalid observable key')
  if (!AGGREGATIONS.includes(s.aggregation as never) || !SPEC_OPERATORS.includes(s.operator as never) || !REVISION_POLICIES.includes(s.revision_policy as never)) throw new Error('Invalid measurement spec choice')
  if (!isDate(s.window_end) || (s.window_start != null && !isDate(s.window_start))) throw new Error('Invalid measurement window')
  if (s.window_start != null && (s.window_start as string) > (s.window_end as string)) throw new Error('Invalid measurement window')
  if (s.rolling_days != null && (!Number.isSafeInteger(s.rolling_days) || (s.rolling_days as number) < 1 || (s.rolling_days as number) > 366)) throw new Error('Invalid rolling days')
  if (['ROLLING_MEAN_ON', 'MAX_ROLLING_MEAN'].includes(s.aggregation as string) !== (s.rolling_days != null)) throw new Error('Invalid rolling days')
  if (s.aggregation === 'ROLLING_MEAN_ON' && s.window_start !== s.window_end) throw new Error('Invalid measurement window')
  for (const key of ['threshold', 'band_low', 'band_high']) if (s[key] != null && !finite(s[key], 0, 1e12)) throw new Error('Invalid measurement threshold')
  if (s.operator === 'between' ? s.band_low == null || s.band_high == null || s.threshold != null || (s.band_low as number) > (s.band_high as number) : s.threshold == null || s.band_low != null || s.band_high != null) throw new Error('Invalid measurement condition')
  if (!text(s.vessel_scope, 500) || !text(s.rule_quote, 5000) || (s.rounding != null && !text(s.rounding, 100)) || (s.note != null && (typeof s.note !== 'string' || s.note.length > 2000))) throw new Error('Invalid measurement spec text')
  return s as unknown as SpecFields
}
const HEDGE_FIELDS = ['spec_id', 'spec', 'relationship_id', 'market_ids', 'legs', 'primary', 'candidates', 'sizing', 'fee_rate', 'scenario_probabilities', 'reduce_fraction']
const isObject = (x: unknown): x is Record<string, unknown> => !!x && typeof x === 'object' && !Array.isArray(x)
const finite = (x: unknown, low: number, high: number): boolean => typeof x === 'number' && Number.isFinite(x) && x >= low && x <= high
const marketId = (x: unknown): boolean => typeof x === 'string' && x.length > 0 && x.length <= 200
function exactKeys(value: unknown, keys: string[], what: string): Record<string, unknown> {
  if (!isObject(value) || Object.keys(value).some(k => !keys.includes(k)) || keys.some(k => !(k in value))) throw new Error(`Invalid ${what}`)
  return value
}
// Hypothetical legs and hedge parameters: exact allowlists, so account-shaped keys never pass.
function validateHedgeFields(v: Record<string, unknown>): void {
  // The same limits as polyberg.research.service.Request.
  for (const [key, most] of [['market_ids', 50], ['candidates', 100]] as const) {
    const list = v[key]
    if (list !== undefined && (!Array.isArray(list) || list.length > most || !list.every(marketId))) throw new Error('Invalid market list')
  }
  if (v.legs !== undefined) {
    if (!Array.isArray(v.legs) || v.legs.length > 50) throw new Error('Invalid legs')
    for (const leg of v.legs) {
      const l = exactKeys(leg, ['market', 'side', 'shares', 'price'], 'leg')
      if (!marketId(l.market) || !SIDES.includes(l.side as never) || !finite(l.shares, 0, 1e9) || !finite(l.price, 0, 1)) throw new Error('Invalid leg')
    }
  }
  if (v.primary !== undefined) {
    const p = exactKeys(v.primary, ['market', 'side', 'shares', 'entry_price'], 'primary leg')
    if (!marketId(p.market) || !SIDES.includes(p.side as never) || !finite(p.shares, Number.MIN_VALUE, 1e9) || !finite(p.entry_price, 0, 1)) throw new Error('Invalid primary leg')
  }
  if (v.sizing !== undefined) {
    const z = exactKeys(v.sizing, ['mode', 'value'], 'sizing')
    if (!SIZING_MODES.includes(z.mode as never) || !finite(z.value, 0, 1e9)) throw new Error('Invalid sizing')
  }
  if (v.fee_rate !== undefined && !finite(v.fee_rate, 0, 1)) throw new Error('Invalid fee rate')
  if (v.reduce_fraction !== undefined && !finite(v.reduce_fraction, 0, 1)) throw new Error('Invalid reduce fraction')
  if (v.scenario_probabilities !== undefined) {
    const probabilities = v.scenario_probabilities
    if (!isObject(probabilities) || Object.keys(probabilities).length > 64 || Object.values(probabilities).some(p => !finite(p, 0, 1))) throw new Error('Invalid scenario probabilities')
  }
}

// Affected contracts (polyberg.research.affected): one shortest path per market reached.
export interface AffectedStep {
  from: string; to: string; direction: 'forward' | 'reverse' | 'shared'; kind: string
  relationship_class: 'deterministic' | 'probabilistic' | 'hypothesis' | 'context' | 'observable'
  relationship_id: number | null; verified: boolean; observable_key: string | null
}
export interface AffectedResult {
  market_id: string; depth: number
  affected: {market_id: string; question: string; lifecycle?: string; ended?: boolean; distance: number; path: AffectedStep[]}[]
}
// A saved hedge study (polyberg.research.studies); the result is the HedgeAnalysis as computed.
export interface HedgeStudySummary {
  study_id: number; market_id: string; computed_at: string; note: string | null; result_sha256: string
  primary_side: Side; primary_shares: number; primary_entry_price: number; sizing_mode: string; sizing_value: number
  candidates: {market: string; side: Side; kind: string; min_pnl: number; max_pnl: number; uncovered: string[]; uncovered_labels: string[]}[]
}
export interface HedgeStudySaved { study_id: number; result_sha256: string; result: HedgeAnalysis }

// Rate-meetings board (polyberg.research.rates): a read-only view, never a constraint.
export interface RateBucketCell {
  key: string; label: string; market_id: string; question: string; ended: boolean
  price: number | null; price_source: 'midpoint' | 'displayed' | null; retrieved_at: string | null
  baseline: number | null; baseline_retrieved_at: string | null; delta: number | null
}
export interface RateMeeting {
  event_id: string; title: string; trading_end: string | null; ended: boolean
  buckets: (RateBucketCell | null)[]; sum: number
  expected_change_bps: number | null; baseline_expected_change_bps: number | null
  cumulative_expected_bps: number | null; baseline_cumulative_expected_bps: number | null
  warnings: string[]
}
export interface RateOtherMarket {
  market_id: string; question: string; ended: boolean; price: number | null; price_source: string | null
  retrieved_at: string | null; baseline: number | null; baseline_retrieved_at: string | null; delta: number | null
}
export interface RateBank {
  bank: string; name: string; meetings: RateMeeting[]
  last_decision: {event_id: string; title: string; trading_end: string | null; settled_bucket: string | null; settled_market_id: string | null; warnings: string[]} | null
  earlier_decisions: number
  other_markets: {event_id: string; title: string; trading_end: string | null; ended: boolean; warnings: string[]; markets: RateOtherMarket[]}[]
}
export interface RateBoardResult {
  project: string | null; since: string | null; computed_at: string
  assumption: string; cumulative_note: string; banks: RateBank[]
}
export const RATE_BUCKET_LABELS = ['−50+', '−25', 'Hold', '+25', '+50+'] as const

// polyberg.research.rates.parse_since: an ISO 8601 date or date-time ('T' separator; 'Z',
// ±HH:MM or no zone) of at most 40 characters, with real calendar values.
const ISO_TIME = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})(?::(\d{2})(?:\.\d{1,6})?)?(Z|[+-](\d{2}):(\d{2}))?)?$/
export function isIsoTime(value: string): boolean {
  const m = value.length <= 40 ? ISO_TIME.exec(value) : null
  if (!m) return false
  const [y, mo, d, h, mi, s] = [1, 2, 3, 4, 5, 6].map(i => Number(m[i] ?? 0))
  const [oh, om] = [8, 9].map(i => Number(m[i] ?? 0))
  const days = new Date(Date.UTC(y, mo, 0)).getUTCDate()
  return y >= 1 && mo >= 1 && mo <= 12 && d >= 1 && d <= days && h <= 23 && mi <= 59 && s <= 59 && oh <= 23 && om <= 59
}
