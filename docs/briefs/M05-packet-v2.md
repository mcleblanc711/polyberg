+++
title = "Graph-aware research packet v2 (opt-in), saved hedge studies, affected contracts"
+++

## Goal

Give the model packets the relationship context: constraints, context relationships, specs and
shared observables, related prices, catalysts, saved hedge studies and other-venue evidence.
This lets a model reason about how a thesis fails and what pays when it does. It is one new
packet version behind a per-freeze opt-in, and `polyberg_research_packet_v1` stays
byte-identical. Background: `docs/RESEARCH_ARCHITECTURE.md`.

## Scope

1. **`polyberg_research_packet_v2`.**
   - A new strict model next to `ResearchPacket`, with a v2 JSON schema in
     `schemas/research_packet_v2.schema.json` and a section in `docs/INTERFACE_CONTRACT.md`.
   - `freeze()` takes `context: bool` (default false). False builds v1 exactly as today; true
     builds v2.
   - v2 carries everything in v1, unchanged and in the same field order, plus a top-level
     `context` object.
   - The packet ID stays the SHA-256 of the canonical JSON.
   - `export_packet` / `verify_export` handle both versions.
2. **The v2 `context` contents**, all built from stored records only (no network during
   freeze), for the selected markets:
   - **Constraints:** from M03 `build_constraints`, with provenance.
   - **Context relationships:** grouped by class (probabilistic / hypothesis / context), each
     with its explanation and source URL.
   - **Specs and observables:** measurement specs (current, with stale flags), and sibling
     markets on the same `observable_key`.
   - **Related markets:** markets linked to a selected market but not themselves selected,
     with their latest stored quotes and retrieval times.
   - **Catalysts:** research entries with `category = catalyst` on selected or linked markets,
     with their sources.
   - **Hedge studies:** saved hedge studies on selected markets (scope 3), each with its
     uncovered scenarios.
   - **Venues:** confirmed venue links and the latest cached comparison per link, marked
     information only.
3. **Saved hedge studies: storage schema 6, `hedge_studies`.** Append-only, with:
   - `study_id`, `market_id`, `inputs` (canonical JSON of the M03 `hedge` request);
   - `result` (canonical JSON of the result), `result_sha256`, `computed_at`, `note`.

   Operations `hedge-save` (re-runs `hedge` and stores it) and `hedge-studies`. Leg fields keep
   the neutral names (`primary`, `legs`); never `positions`.
4. **Affected contracts.** Operation `affected`: from a market, a breadth-first search to depth
   2 (configurable, maximum 3) over relationships of every class and shared `observable_key`.
   It returns each market reached, with its path and the class of each edge. Plain Python over
   SQLite; no graph library. GUI: an "Affected" list in the Relationships sub-tab.
5. **Rendering.** `shared_markdown` renders v2 context sections after the existing
   per-market sections, in fixed order, with fixed headings:
   - `## Verified constraints`
   - `## Context relationships (not constraints)`
   - `## Measurement specs and shared observables`
   - `## Related markets`
   - `## Catalysts`
   - `## Saved hedge studies`
   - `## Other venues (information only)`

   Empty sections say "none". GPT and Claude v2 instructions add these questions:

   1. What is the thesis?
   2. How can it fail?
   3. Which related contracts pay under those failures?
   4. Which have already repriced?
   5. Which relationships are guaranteed by the rules?
   6. Which depend on causal assumptions?
   7. What developments should prompt reassessment?
   8. Is there hidden concentration?

   They also state that the payoffs and constraints listed are computed, while the context
   relationships are hypotheses.
6. **GUI.**
   - An "Include context (packet v2)" checkbox in the Exports sub-tab, off by default.
   - "Save study" on the Hedge sub-tab.
   - The Affected list.
7. **Docs.** `INTERFACE_CONTRACT.md` (v2 pinned), `RESEARCH_STORAGE.md` (schema 6),
   `RESEARCH_WORKFLOW.md`, and a README bullet.

## Out of scope

- PortWatch observations in packets (M06 adds that section).
- Probabilistic inference, correlation estimates or any number derived from context
  relationships.
- Catalyst triggers or watchlists.
- The legacy `canonical_session.json` and `packet.md`.

## Acceptance criteria

- `freeze` without `context` produces v1 byte-identical to before for an existing fixture
  database. The existing packet tests pass unchanged.
- v2 validates against the new schema. `verify_export` round-trips v2.
- The packet ID changes when any context input changes and is stable otherwise.
- **Correlated routes (Suez vs Bab el-Mandeb).** A `correlated` relationship appears under
  context, not constraints, with its explanation and source. `scenarios` for the pair keeps all
  four combinations.
- **Agreement vs normalization.** A `causal` relationship from a diplomatic-agreement market to
  a traffic-normalization market keeps both independent (four scenarios) and is rendered as a
  hypothesis.
- **Central-bank sequence.** Policy-rate markets sharing a manual `observable_key` appear as
  siblings. Only verified implications prune scenarios; an unverified "behavioural"
  relationship does not.
- `affected` returns the expected markets and paths on a three-hop fixture, respects the depth
  limit and the maximum, and terminates on cycles.
- Saved hedge studies are immutable (the trigger rejects UPDATE and DELETE). The packet renders
  each study's uncovered scenarios.
- The isolation tests still pass: no account-shaped keys in storage or exports.
- Lint, the Python tests and the GUI test, typecheck and build all pass.
