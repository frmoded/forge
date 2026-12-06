# Forge — Core Invariants and Discipline (V2a v32)

## Mission

Forge is a **constructionist environment**. People learn — and create
their most meaningful work — by making artifacts they care about, in a
medium that lets them tinker freely. The system exists to make that
possible at every scale: a beginner making their first parametric
greeting, a student composing a 12-bar blues, a researcher orchestrating
a multi-note simulation.

The building blocks are **notes** — markdown files with frontmatter
and one or more facets. Notes come in two shapes: an **action note**
that computes a result, and a **data note** that stores literal
content. Both must be:

- **Concrete** — every note produces a visible, immediately legible
  artifact (text, score, image, simulation, computed value). The user
  sees what they made.
- **Parametric** — every note exposes inputs the user can tweak and
  re-run. Variation is cheap.
- **Composable** — notes call notes; small things become bigger
  things; the call graph is visible to author and reader, not hidden.
- **Personally meaningful** — users author for what *they* want to
  build, not for a curriculum's prescribed exercises.

The environment itself must have:

- A **low floor** — the cost to author and run a first note is small.
  A beginner can be productive within minutes.
- A **high ceiling** — the cost to author the hundredth note stays
  small. Complex work composes from simple parts without combinatorial
  pain.
- **Wide walls** — many directions to play (music, simulation, math,
  image, text, anything code can do), not a single linear curriculum.

**Every design decision is evaluated against the play loop.** Does this
make adding a note cheaper or more expensive? Does this make tweaking
a value cheaper or more expensive? Does this make sharing a creation
cheaper or more expensive? If a feature costs the user more than it
gives, it is the wrong feature — even if it is elegant.

**The LLM is in service of the play loop, not the other way around.**
The LLM lowers the entry barrier (free Description → structured Recipe)
and is allowed to be slow or fuzzy *at transpile time*. At runtime, the
system is deterministic, debuggable, and cheap — so users iterate without
waiting and without per-click LLM cost. Architectural guarantees below
serve this principle.

**Recipe is the authoritative representation of a note's compute.**
Every action note has a Description facet (free prose capturing
intent + mechanics + inputs) and a Recipe facet (a structured grammar
that compiles deterministically to Python). The Recipe uses wikilink
references to other notes (`[[note]]`), control-flow keywords, and
`{{ ... }}` value slots so the call graph is legible without
specifying mechanism. The LLM is invoked only at `/generate` time
(Description → Recipe) and at `/resolve-slot` time
(`{{ ... }}` → Python expression) — never to decide program structure
at runtime. After Recipe is in hand, the deterministic transpiler
emits Python; the LLM is out of the runtime path. This is the
load-bearing implementation choice that makes the runtime determinism
+ cheap-tweak properties above realizable.

Legacy action notes (two-facet English + Python shape) remain valid;
the engine accepts both shapes.

The clauses that follow (Purpose, Core abstractions, A/B/F/D/C-series)
are the invariants and disciplines that make this mission realizable.
When a decision is unclear, the mission is the yardstick.

## Vocabulary

These terms are authoritative throughout this document and across
`forge-client-obsidian`, `forge-service`, and `forge-runtime`.
`snippet_id` and `AmbiguousSnippetResolutionError` retain historical
naming as `forge-runtime` code identifiers.

1. **Note** — the file unit. A `.md` file with frontmatter and one or
   more facets. Umbrella term covering both shapes below.
2. **Action note** — a note that returns a computed result.
3. **Data note** — a note that returns literal data.
4. **Description** — free-prose facet capturing intent, mechanics,
   design notes, and parameter documentation. Required on every action
   note.
5. **Recipe** — structured-grammar facet that compiles to Python.
   Required on every action note. Syntax: `Let X = Y.`,
   `Input NAME: TYPE = DEFAULT.` (parameter declaration; omit
   `= DEFAULT` for a required parameter), `Call [[note]] with k=v.`,
   `Return X.`, `Print X.` (v29 — see B7.1), `If/Otherwise`,
   `For each/Repeat`, `{{...}}` slots.
   Frontmatter `inputs:` is DERIVED from `Input` declarations (or,
   for pre-drain-2000 notes with no `Input` statement, from a
   backward-compatible typed-`Let`-at-top inference) — cohort never
   hand-edits it.
6. **Python** — the compiled-from-Recipe Python facet. Always present
   at compute time; this is what `forge-runtime` executes at runtime. What
   Python content contains depends on S9's state machine: if
   Description was last hand-edited, Python is regenerated via
   Description → Recipe → Python; if Recipe was last hand-edited,
   Python is regenerated via Recipe → Python (no LLM call); if Python
   was last hand-edited, Python content stays as authored.
7. **Library note** — a callable action note shipped by `forge-runtime`.
   Python lives in `forge/forge/<domain>/lib.py`; facets are served
   read-only via the library-note view (Description from docstring,
   Recipe from synthetic signature, Python from function source).
   Virtual at the vault level (no `.md` materializes). Callable from
   any Recipe via wikilink.
8. **Vault note** — a callable action note authored by the cohort.
   Full three-facet shape with S9 state machine. Callable from any
   Recipe via wikilink. Distinct from library notes only in
   authorship (cohort vs engine) and editability.
9. **Library** — the union of engine primitives + vault notes that
   are callable.
10. **Cohort author** — composes notes from existing notes. Writes
    Description + Recipe. Never writes Python directly.
11. **Engineer** — extends the library by adding library notes in
    `forge/forge/<domain>/lib.py`.
12. **Chip** — a palette UX construct. Palette entries insert
    wikilinks or grammar shapes into the active note. Chips are not
    model concepts; they reference notes (library or vault). Every
    chip in the palette corresponds to a note.
13. **Chip palette** — the UI affordance for inserting chips into a
    Recipe. Not a model concept.
14. **`forge-client-obsidian`** — the Obsidian plugin and the
    primary client of `forge-service`. Other clients (agentic
    clients, CLI, alternate editors) are possible and consume the
    same `forge-service` interface. See Components.
15. **`forge-service`** — the hosted backend. Owns all logic: S9
    state machine, LLM edges, deterministic transpile, closure
    checks, dependency graph resolution, pipeline orchestration.
    Stateless. See Components for endpoint list.
16. **`forge-runtime`** — the Python execution runtime. Pyodide-
    bundled, in-process inside its host client. Executes compiled
    Python. Offline-safe. See Components.

**Vault import** — a declaration in one vault's `forge.toml` that its
Recipes may reference notes belonging to another vault. Imports are how
a shared primitive lives in one place instead of being copied into every
vault that needs it. Spec: `docs/specs/vault-imports.md`. Declared but
not yet implemented as of drain `2026-08-03-1500`.

**Import pin** — the exact git SHA an import is fixed to. A vault that
imports another is reproducible only if it names a commit rather than a
branch; the pin is what makes "this vault built correctly" a durable
statement rather than a claim about the day it was built. A `tag` may
accompany a pin as a readability hint, but the SHA is authoritative.

**Import namespace** — the `[[import-name:note-id]]` form, naming which
vault a wikilink refers to. `[[local:note-id]]` names the containing
vault. The bare `[[note-id]]` form resolves by search order and errors
rather than guessing when two vaults both answer.

## Purpose

Forge is a research environment for AI-augmented creative work. Humans
articulate intent in English; LLMs help realize it in Python; the system
runs the Python and renders the result. Forge optimizes for expressivity
and improv, accepting that reproducibility and other architectural
guarantees are traded away for flexibility and creative range.

The work in Forge is meant to feel less like writing a deterministic
program and more like improvising at an instrument: each unfrozen
performance may differ, each iteration explores a different realization,
the artifacts are alive rather than fixed. Snapshots and freezing exist
so that the user can stabilize parts of the DAG at will, locking
specific improvisations in place while the rest stays live.

## Components

Forge is three parts. Names below are canonical throughout this
document.

**`forge-client-obsidian`** — the Obsidian plugin, and the primary
client of `forge-service`. Other clients are possible (agentic
clients, CLI, alternate editors) and consume the same
`forge-service` interface; `forge-client-obsidian` is not privileged
architecturally, it is the first-shipped client. Scope: Obsidian
I/O and local disk storage; nothing else. Owns commands, palette,
hover previews, CM6 view decorations, event handlers, and sole
ownership of note data on disk (for cohort using this client). On
Forge click, bundles the action note's facets + frontmatter +
resolved dependency subgraph and sends to `forge-service`. Applies
returned mutations to disk; hands returned Python to `forge-runtime`.
For view rendering, computes hexa-state suffixes locally via
mechanical SHA compare (frontmatter-stored hash vs. current body
hash). The S9 state machine itself lives in `forge-service`.

**`forge-service`** — the hosted backend. Scope: all logic. Owns
the S9 state machine, LLM edges, deterministic transpile, closure
checks, dependency graph resolution, pipeline orchestration.
Stateless — derives every decision from the bundle the client sends.
Serves any client that speaks its HTTP surface.

*Endpoints* — all authenticated via bearer token, HTTPS. All are
first-class public surfaces of `forge-service`.

- **`/forge`** — primary orchestration endpoint. Input: bundle of
  facets + frontmatter + resolved dependency subgraph + optional
  registry references. Output: updated frontmatter + updated facet
  bodies + `python_to_execute` + notice text. Internally
  orchestrates the S9 state machine, invokes `/generate` and
  `/transpile` per canonical state, and calls `/resolve-slot` when
  the Recipe contains slots.
- **`/generate`** — LLM generation. Input: source facet body +
  dialect (`recipe` for Description → Recipe; `python` for legacy
  V1 English → Python) + vault note inventory as authoring context
  + optional `generation_notes` per B5.1. Output: generated body in
  the target dialect. Used by `/forge` and available to clients
  that need standalone generation.
- **`/transpile`** — deterministic Recipe → Python. Input: Recipe
  body + context/schema for wikilink resolution. Output: Python
  code. No LLM; pure E-- transpile rules. Used by `/forge` and
  available to clients that need standalone transpile.
- **`/resolve-slot`** — LLM value-slot resolution. Input: slot
  expression (`{{ ... }}` body) + surrounding context. Output:
  Python expression to splice into the transpiled Python. Called
  during transpile-time when the Recipe contains slots (see B7.3).
  Available to clients that need standalone slot resolution.
- **`/publish`** (registry — future) — publish a note into the
  registry. Input: note body + frontmatter + declared scope
  (global / cohort / private). Output: `(registry_id, version)`.
  Deferred; the wire format admits registry references from day one.
- **`/notes/{id}?version=X`** (registry — future) — fetch a
  published note. Input: registry ID + optional version pin.
  Output: note body + frontmatter. Deferred; used by `/forge`'s
  dependency walk when the bundle contains registry references.

All endpoints are individually usable; `/forge` composes them for
the common orchestration case. Clients may call sub-endpoints
directly when they need finer-grained control.

The **registry** is a subcomponent of `forge-service`: a note store
indexed by `(registry_id, version)`. Notes are dual-addressed —
local vault path (client's concern) and registry ID + version
(service's concern). Clients bundle local notes inline and published
notes by reference; `forge-service` resolves registry references
from its own store during dependency walk. Publish workflow and
version semantics are deferred; the wire format admits references
from day one.

**`forge-runtime`** — the Python execution runtime. Scope:
executing compiled Python. Pyodide-bundled, runs in-process inside
`forge-client-obsidian` (and in-process inside any future client
that ships it). Receives resolved Python + dependency values,
executes, returns result + snapshot. Offline-safe. No state, no
network.

**Current implementation.** State machine logic currently lives in
`forge-client-obsidian` rather than `forge-service`. Migration to
this architecture is planned; drift between this section and code
is expected until it lands.

## Core abstractions

**S1.** A *note* is a markdown file with frontmatter and one or more
facets. Notes come in two shapes:

- An **action note** (V2: Description + Recipe + optional Python;
  V1: English + Python) returns a computed result.
- A **data note** has stored content (either inline body or a sibling
  asset file referenced by `content_ref`) and returns the deserialized
  value.

Identified by `<vault_name>/<note_id>`.

**S2.** A *vault* is a directory containing notes and a `forge.toml`
manifest declaring name, version, description, and optional dependencies
on other vaults.

**S3.** The *registry* is a JSON catalog mapping vault names to versioned
tarball URLs with SHA-256 integrity hashes.

**S4.** The *built-in vault* (`forge`) is bundled inside `forge-runtime`
and contains platform machinery (install, registry/lookup, etc.).

**S5.** A *data note* is a note whose stored content (rather than
executable Python) is the value it represents. Content lives inline in
the body for text content types, or in a sibling asset file referenced
by `content_ref` for binary content types. Data notes have no
Description / Recipe / Python facets. They may be hand-authored by
users, captured from compute results, or system-generated by Forge as
snapshots.

**S6.** A *snapshot* is a system-generated data note capturing the
most recent computed value on a specific edge of the DAG (a
caller-callee pair). Forge writes snapshots automatically; users do
not author them directly. Snapshots are the storage mechanism Forge
uses to implement edge-level freezing.

**S7.** *Infrastructure files vs. notes.* Markdown files whose basename
starts with an underscore (`_`) are treated as vault **infrastructure
files**, not notes. They are excluded from note-registry discovery,
from chip-palette auto-derivation, from the Forge-click compute
surface, and from the static dependency analyzer. Examples:
`_meta/*.md` files (vault metadata), future `_config.md`,
`_aliases.md`, etc. The palette is discovered from `type: action`
notes directly (see S9). The `_` prefix is
a syntactically-explicit convention so authors know which files are
"real content" vs which are "tooling configuration" without reading
frontmatter. Infrastructure files MAY still be valid data notes in
shape (with frontmatter + body), and may be read by tooling (engine,
plugin, registry) via explicit-name lookups — they're simply not
auto-discovered as part of the note inventory. Auto-discovery rules in
registry-building, chip-palette construction, and any future discovery
surfaces MUST honor this exclusion.

**S8.** *Facet structure for action notes.* An action note has
three facets, in this order in the markdown body:

1. `# Description` — required. Free prose describing intent,
   mechanics, and design notes. Optionally contains a `## Inputs`
   sub-section listing parameters. The Description is load-bearing
   for `/generate` (LLM reads it to produce Recipe) and for cohort
   comprehension.
2. `# Recipe` — required. Structured grammar that compiles to Python
   via `forge-service`'s transpile. Uses chip-call syntax (per
   Vocabulary item 5).
3. `# Python` — required. Templates seed Python with
   `def compute(context): return None` so the section is populated
   from creation.

All three facets are always visible and always editable in the
source markdown. Python is not hidden by default — it IS what the
engine runs, so masking it would obscure "which layer is running?".

**S9.** *Source-facet state machine for action notes.*

Every action note stores which facet is authoritative in a
`source_facet` frontmatter field with values
`description | recipe | python | synced`. The source facet
drives runtime; other facets render lineage + freshness state.

*Field name.* `source_facet` replaces the earlier `canonical_facet`
name (V2a v21). Legacy notes carrying only `canonical_facet` are
read-tolerant: the field is honored on load, and the next write
migrates the note to `source_facet` (deleting `canonical_facet`).
The value grammar (`description | recipe | python | synced`) is
unchanged. Other uses of "canonical" in Forge (canonical URL,
canonical form of a note's compute, E-- canonical grammar) name
different concepts and are not affected.

State machine — transitions:

| From | Event | Guard | To | Actions |
|---|---|---|---|---|
| any | Description body modified | not a programmatic write | description | Write `source_facet=description`; update hash cache; view re-renders Recipe + Python as `— out of date` |
| any | Recipe body modified | not a programmatic write | recipe | Write `source_facet=recipe`; update hash cache; view re-renders Description `— ignored`, Python `— out of date` |
| any | Python body modified | not a programmatic write | python | Write `source_facet=python`; update hash cache; view re-renders Description + Recipe `— ignored` |
| description | click Forge | — | description | LLM Description → Recipe (`dialect=recipe`); closure-check wikilinks. On pass: write Recipe, stamp `recipe_derived_from_description_hash`. Transpile Recipe → Python; stamp `python_derived_from_recipe_hash`. Run Python. |
| recipe | click Forge | — | recipe | Transpile Recipe → Python (no LLM call); stamp `python_derived_from_recipe_hash`; run |
| python | click Forge | — | python | Run Python as-authored; no regeneration |
| synced | click Forge | — | synced | Same as `description` source (LLM regenerate → transpile → run) |
| any | programmatic write (transpile output, `/generate` write-back) | `_programmaticWriteInFlight` = true | (unchanged) | Update stored `<facet>_hash` + derived-from stamps; do NOT overwrite existing `source_facet` |
| any | out-of-process derivative write (CC drain, forge-mcp tool call, any writer outside the plugin's own runtime) declares `derivation_of: <facet>` in the same write | frontmatter carries `derivation_of` naming the facet it derives from | (unchanged) | Update stored `<facet>_hash` + derived-from stamps; do NOT overwrite existing `source_facet`; the `derivation_of` key is transient — the writer clears it in the same commit once the derived stamps are set, so it never persists as steady state |
| (absent) | backfill on first-open per session | source_facet absent AND V2 note | inferred (upstream-wins: Description > Recipe > Python) | Seed `source_facet` via hash-mismatch inference; seed derived-from stamps |
| any | external file rewrite (git checkout, `cp`, external editor) | multi-facet body-hash drift detected simultaneously | description | Write `source_facet=description` (CW-1800 upstream-wins tiebreak); refresh hash cache |

*Cross-process exemption for derivative writes (v28 amendment, 2026-08-26, driver-approved — Gate M).* The programmatic-write exemption above has only ever been implemented in-process (`_programmaticWriteInFlight`, a `Set` scoped to the running plugin instance). Any writer outside that process — CC's drains, forge-mcp's tools, `git checkout`, `cp` — cannot claim an exemption the constitution already grants it, because the flag cannot cross a process boundary. Two 2026-08-26 incidents demonstrated the gap concretely: a CC drain's write flipped `function_inputs`/`mood` from `source_facet: description` to `python`, and wizard's `forge_commit_recipe` call flipped `greeting` from `description` to `recipe` on a content-preserving round-trip — both were derivations mistaken for fresh authorship because the writer had no way to declare otherwise. The `derivation_of` frontmatter key is the on-disk, cross-process equivalent of `_programmaticWriteInFlight`: any writer performing a derivation (not fresh authorship) declares it explicitly in the same write, and the reader/engine honors it exactly as the in-process exemption already specifies. Implementation (forge-mcp tool support for the `derivation_of` parameter; engine-side honoring logic) is tracked as a follow-up drain, not yet shipped as of this amendment.

Frontmatter schema for lineage tracking:
- `description_hash`, `recipe_hash`, `python_hash` — SHA-256 of
  each facet's current body content.
- `recipe_derived_from_description_hash` — stamped at `/generate`
  time with Description's current hash. Recipe's parent in the
  D → R → P chain is Description.
- `python_derived_from_recipe_hash` — stamped at transpile time
  with Recipe's current hash. Python's parent is Recipe.

*Sync state is derived, never stored (v26 amendment, 2026-08-17, driver-approved; supersedes the v23 persisted rollup).* A note's sync state is computed on read from its stored hash lineage (`recipe_derived_from_description_hash` vs `description_hash`; `python_derived_from_recipe_hash` vs `recipe_hash`; interpreted under `source_facet`), by the single engine-owned derivation `forge.core.sync_state.derive_sync_state`. No component persists a `sync_state` field; a persisted copy of a computable fact is a cache that can lie, and this one did (five documented incidents, 2026-08-14..16 — vocabulary drift between independent writers, false `synced` on contradictory content, false `synced` manufactured by backfill, and a silently missing field).

The vocabulary names the FIRST broken link in the Description → Recipe → Python chain:

- `synced` — every derivation the note's source facet implies is current. (A `source_facet: python` note is always `synced`: nothing derives from Python; upstream facets render "— ignored".)
- `stale-recipe` — the Recipe is not a current derivation of the Description.
- `stale-python` — the Recipe is current (or is the source) and the Python is not a current derivation of the Recipe. This is the normal state immediately after `commit_recipe`, which deliberately does not re-transpile (I18).
- `unknown` — the lineage cannot be evaluated (legacy / never-stamped). A missing lineage NEVER reads as `synced`.

`stale-both` is retired: first-broken-link ordering makes it information-free (a stale Recipe implies stale downstream), and the 2026-08-16 consumer inventory found it had zero readers.

Live-edit detection ("is someone mid-edit right now") is deliberately NOT this value's job — the per-facet visibility suffixes cover it. This value answers "did the derivations this note claims actually happen against the content present."

forge-mcp returns the derived value on `forge_read_note` / `forge_read_notes_in_vault` so wizard / CC / CCQA / cohort scripts can query note state without loading the plugin. Any `sync_state` field still present in a note's frontmatter is ignored residue pending removal (Phase 3 of the 2026-08-16 retirement arc).

`sync_state` (derived) and `source_facet` (stored) are DIFFERENT concepts; neither replaces the other. `source_facet` records authorial intent (which facet drives runtime). The derived sync state records a freshness rollup for observers. Per-facet render-time state continues to be surfaced via the `FacetState` enum (below) and the per-facet visibility suffixes.

Visibility contract. Each non-source facet is annotated by the CM6
view plugin with a state suffix + body opacity reflecting lineage +
freshness:

- `— source`, full color: this facet is canonical.
- `— derived from Description`, 60% opacity (Recipe only): Recipe
  reflects current Description via `/generate` lineage.
- `— derived from Recipe`, 60% opacity (Python only): Python
  reflects current Recipe via transpile, AND Recipe is itself in
  sync with Description (transitive freshness).
- `— derived from Description, out of date`, 50% opacity (Recipe
  only): Recipe's lineage points at a prior Description state.
  Regenerating refreshes.
- `— derived from Recipe, out of date`, 50% opacity (Python only):
  Python's lineage points at a prior Recipe state OR Recipe is
  transitively out of date from Description. Regenerating refreshes.
- `— ignored`, 40% opacity: this facet is upstream of the current
  canonical in the D → R → P chain. No derivation relationship to
  the canonical. Content is preserved; not participating in runtime.
  Cohort can edit it to reclaim canonical status.

Description has no `— derived from X` variants (top of chain, never
derived). Description's states: `— source`, `— ignored`, or the
synced-state default (`— source` when all hashes align — the
Description-canonical authorial convention).

Transitive out-of-date: if Recipe is `— derived from Description,
out of date`, Python renders `— derived from Recipe, out of date`
regardless of local Python-vs-Recipe hash match. Cohort will
regenerate the whole chain from source; reporting Python as fresh
when Recipe is upstream-broken would mislead about the pipeline's
actual freshness.

Suffix widgets are view-only CM6 decorations. On-disk heading text
stays clean.

Cohort norm: forge after editing to normalize downstream from
out-of-date back to derived. Direct edits to any facet promote it
to canonical; other facets recompute state on next render.

A confirmation modal protects against unintended overwrite when
`/generate` would clobber a hand-edited Recipe. The hash-driven
locking replaces earlier explicit-lock mechanisms.

**S10.** *Engineer-mode action notes.* Some action notes carry
Python logic that Recipe grammar cannot express: lambdas,
comprehensions, music21 object construction with bound method
references, complex try/except, dynamic attribute access. These
notes are authored three-facet-shaped (participating in the palette
+ display contract) while remaining engineer-owned operationally
(Python is canonical, hand-authored, runs as-is on Forge-click).

Convention:

1. **Frontmatter signal**: `edit_mode: python` MUST appear.
2. **Facet structure**: all three facets present per S8, where
   Recipe body is a single HTML comment indicating engineer-mode
   (`<!-- engineer-mode: logic in # Python; edit_mode: python
   routes Forge-click to run Python directly. -->`).
3. **Routing precedence**: `forge-runtime`'s action-code resolver MUST
   check `edit_mode: python` BEFORE shape-based detection. The
   short-circuit ensures engineer-mode notes never route through
   Recipe transpilation.

Engineer-mode is engineer-authored. Cohort can READ Description but
should not edit Python; behavior changes go through engine work or
cohort forking the note.

The S9 state machine is bypassed for engineer-mode notes — the
engine treats Python as canonical without hash comparison. Hash
drift would surface false-positive "Python canonical" status when
Recipe is just a stub the cohort might edit by accident; the
routing decision is authoritative.

## Architectural guarantees

These are structural and behavioral properties `forge-runtime` guarantees
by construction (independent of what users write inside their notes).

**A1.** Every action note has three facets: Description (prose
intent), Recipe (structured grammar), and Python (executable code).
Every data note has a `content_type` declaration and either an
inline body (text content types) or a `content_ref` pointing to a
sibling asset file (binary content types).

**A2.** Action note Python facets define a top-level `compute`
function whose first parameter is `context`. Additional parameters
are bound by name from `forge-runtime`'s input dict at compute time;
`forge-runtime` invokes the function as `fn(context, *args, **inputs)`
where `inputs` is the kwargs dict derived per B5.2. Any of the following
shapes are valid: `def compute(context)`, `def compute(context, x, y)`,
`def compute(context, name)`, `def compute(context, *args, **kwargs)`,
etc. The function returns a value, which must be wire-serializable
per C7 unless the note declares `snapshot_capture: false`.

**A3.** `context.compute(snippet_id, *args, **kwargs)` invokes another
note and returns its value. For action notes, this runs Python;
for data notes, this deserializes the body. The caller does not
need to know which.

**A4.** Note resolution order: authoring vault → declared library
vaults (in manifest order) → built-in vault. Bare references match by
this order; qualified references (`vault/note`) dispatch directly.

**A4.1.** *Caller-scoped sibling resolution.* When
`context.compute(bare_id)` runs from a note whose qualified ID
has a subdirectory component (e.g. `forge-music/blues/song`), the
resolver applies the following ordered probes:

1. **Caller's own directory**: `{caller_vault}/{caller_dir}/{bare_id}`.
   Match wins immediately.
2. **Sibling subdirs within the caller's vault**: `{caller_vault}/*/{bare_id}`,
   excluding the caller's own directory probed in (1). If exactly one
   sibling subdir contains `{bare_id}`, match wins. If two or more
   sibling subdirs each contain a `{bare_id}` note, the resolver
   raises `AmbiguousSnippetResolutionError(bare_id, [candidates...])`,
   naming every candidate qualified path; the author must qualify
   the call explicitly to disambiguate.
3. **Fall through to A4** resolution order if (1) and (2) yield no
   match.

Qualified references (per A4) are unaffected — they dispatch directly
to the named vault. Caller directory takes priority over siblings.
Ambiguous bare references across siblings are an authoring error,
resolved by explicit qualification.

**A4.2.** *Shadowing is decided by the resolving index.* A name may
shadow another (vault note over engine chip, per A4) only if the
shadowing entry is resolvable by the SAME mechanism that will dispatch
it — `GraphResolver.resolve`, including the A4.1 caller-directory and
sibling-subdir probes. An index used to decide shadowing must be the
index used to resolve; where the deciding index is necessarily broader
(e.g. a basename inventory), shadow installation is gated on a
resolution check against the dispatching resolver. Ambiguity counts as
resolvable — a legible ambiguity error is a real answer; a shadow that
shadows successfully and then fails to resolve is not.

Rationale of record: the create_water_particles incident (2026-08) —
phantom `.forge/edges/` cache entries, ingested by an unpruned
library-vault walk, installed basename shims that shadowed working
engine chips and then raised `SnippetResolutionError` at dispatch. Ten
such collisions sat latent in music-theory alone. Two indexes, one
name, different answers. (Driver-approved 2026-08-24; predicate shipped
in forge `2491055`.)

**A5.** Vaults are distributed via per-vault GitHub repositories, with
tagged tarballs and SHA-256 integrity verification at install time.

**A5.1.** *Library-vault subdirectory convention.* When the installer
fetches a library vault into a user's vault, it places it at
`<user-vault>/<library-name>/` — the subdirectory name matches the
library's manifest `name`. `forge-runtime` treats any top-level
subdirectory of a vault that contains its own `forge.toml` as a
library vault, indexes its notes under the library's namespace, and
walks them in the parent vault's declared `dependencies` order when
resolving bare references (per A4). This is a fixed convention, not
user-configurable: renaming the subdirectory breaks resolution
because `forge-runtime` looks up the library by directory name +
manifest. Shadow files (a same-bare-id note at the user-vault root)
override the library version by A4 order; deleting the shadow
restores the library version with no copy needed.

**A5.2.** *Role tagging on library notes.* Library notes carry
an optional `role: root | leaf` frontmatter field that the installer
consumes at install-time, not at view-time or compute-time. `root`
marks a note that the installer should copy to the user-vault root
as the user's editable entry point (e.g. `setup`, `go`, an event
handler); `leaf` marks a library-internal note that stays in the
subdirectory and only becomes user-editable if the user explicitly
customizes it (creating a shadow). Notes without a role field
default to library-internal behavior (no auto-copy). The engine does
not consult `role` for resolution — A4 alone determines which copy
wins. `role` is purely an installer affordance.

**A5.3.** *Bundled distribution (V1).* For closed beta, a fixed set
of vaults (the "bundled libraries" — currently `forge-moda` and
`forge-music`) ships inside `forge-client-obsidian` at
`<plugin>/assets/vaults/<library-name>/`. `forge-runtime` mounts
these at startup and treats them per A5.1 (library-subdirectory
convention) without an install step. A user vault declares its use
of a bundled library by listing the corresponding domain in
`forge.toml` (per B9); `forge-client-obsidian` extracts the bundle
into the user's vault root as editable `.md` files only when the
domain is declared. Registry-fetched distribution per A5 remains
the path for v1.1+ vaults not in the bundle. Bundled-vault content
updates ship via `forge-client-obsidian` releases; user-edited
copies in the vault root take precedence via A4 shadowing.

**A5.4.** *Inlined-asset version stamping.* When the runtime
distribution channel does not deliver `forge-client-obsidian`'s
`assets/` tree alongside `main.js` (BRAT being the canonical example
— it pulls only `main.js`, `manifest.json`, `styles.css`,
`data.json`), `forge-client-obsidian` MUST:

1. Inline the required assets into `main.js` at build time and
   ship a runtime restore step on plugin onload that writes any
   missing files to disk under `<plugin-dir>/assets/`.
2. Stamp each inlined-assets bundle with the plugin's manifest
   version via a `.bundle-version` sentinel file written at the
   end of every successful restore.
3. Force-overwrite the entire inlined-asset tree on every plugin
   onload where the sentinel version does not match the bundle's
   embedded version. Skip-if-exists guards on individual files
   are FORBIDDEN — they cause silent staleness when an update
   replaces `main.js` but leaves the previously-restored asset
   tree untouched.

Any asset-bundling mechanism MUST follow this stamp + force-overwrite
pattern; per-file existence checks are not a substitute.

**A6.** The plugin renders structured output values by their tagged
shape (`{type, content}`). Current formats: `musicxml` (rendered via
Verovio inline). Future formats added as needed.

**A7.** For every edge (caller_note, callee_note) traversed
during a compute, Forge automatically captures the value the caller
received and stores it as a snapshot. If a snapshot already exists for
that edge, it is overwritten with the latest. Capture is automatic;
users do not invoke it. Capture requires the return value to be
wire-serializable per F3. A non-serializable return on a
capture-eligible note raises at return time, naming the note
and the offending type. Notes that declare `snapshot_capture:
false` (per C7) are not captured; the edge has no snapshot and
cannot be frozen.

**A8.** An edge may be in one of two states: *live* (default) or
*frozen*. When frozen, calling the callee from the caller returns the
captured snapshot value rather than recomputing. Freeze state is
per-edge: different callers of the same callee can have different
freeze states.

**A9.** Transitive freezing: if edge X→Y is frozen, Y is not invoked
when called from X — its snapshot is returned directly. Any
dependencies Y has on Z are not traversed for this call. Freezing one
edge short-circuits the entire subgraph below it from the caller's
perspective.

## Behavioral guarantees per component

The Components section names three parts (`forge-client-obsidian`,
`forge-service`, `forge-runtime`). Behavioral guarantees below are
grouped by which component owns them. Cross-component contracts —
behaviors depending on interfaces that no single component owns —
are called out in their own subsection.

These are how each component behaves at pipeline time and runtime;
behavior depends on what the user writes and how the components
interact via shared contracts.

### forge-runtime behavior

**B1.** *(forge-runtime)* `compute(note, args)` runs the note's
Python facet (for action notes) or returns the deserialized body
(for data notes). Whatever Python the author wrote runs.
`forge-runtime` does not verify, sandbox, or constrain behavior
beyond Python's own semantics.

**B2.** *(forge-runtime)* Action note Python has the full powers of
Python: imports, network calls, file I/O, randomness without explicit
seeds, LLM calls, mutation of inputs, side effects on the world. The
author chooses what their note does and accepts the consequences.

**B3.** *(forge-runtime)* Compute is **not** guaranteed to be
deterministic. Same inputs may produce different outputs, especially
for notes that call LLMs, sample randomly, or read external state.
This is a feature for exploratory and improvisational work.

**B4.** *(forge-runtime)* Snapshot capture (A7) happens regardless of
the note's determinism. For non-deterministic notes, the most recent
computation is what's captured. Repeat invocations may overwrite the
snapshot with successively different values until the edge is frozen.

**B5.2.** *(forge-runtime)* *Input derivation.* At compute time
`forge-runtime` determines which inputs to request from the user by
parsing the note's Python signature and taking the union of
(frontmatter-declared `inputs`) and (positional / keyword-only
params other than `context`). The Python signature is the source of
truth for what `compute` actually needs; frontmatter `inputs` is a
declarative hint that informs `forge-service`'s `/generate`
authoring context (per B5) and provides UI ordering in
`forge-client-obsidian`. When the LLM produces Python with params
not declared in frontmatter, `forge-runtime` still surfaces them to
the user via the input modal — the note's runtime contract
self-describes via its signature, not its frontmatter. Inputs are
delivered to `compute` as kwargs (via `**inputs` unpacking, per A2);
declared parameters bind by name. The `context` parameter is always
supplied by `forge-runtime` and never surfaced to the user.

**B9.** *(forge-runtime)* *Note execution namespace and declared
domains.* The runtime sandbox blocks `import` statements; notes
cannot pull in modules at compute time. Instead, `forge-runtime`
pre-injects a fixed set of names as globals into each note's
execution namespace. The base set — always injected regardless of
domain — includes `random`, `math`, and `numpy`. Domain layers
register additional names and `/generate` prompt fragments under a
domain key (e.g. `music`: music21 modules + composition helpers;
`moda`: `Particle` / `ParticleState`).

A vault **declares the runtime domains it relies on** via
`domains = ["..."]` in `forge.toml`. `forge-runtime` injects a
domain's globals, and `forge-service` includes its `/generate`
prompt fragment, **only for vaults that declare that domain**:

- field present with values → exactly those domains' globals +
  fragments;
- field present but empty (`domains = []`) → core-only: just the
  base globals and the base prompt, no domain extensions;
- field absent → **all registered domains** (back-compat for vaults
  authored before the field; `forge-runtime` logs a one-line
  load-time warning encouraging an explicit declaration).

The declared dependency is the contract: a vault that uses a
domain-injected name (e.g. `Particle`) without declaring the
corresponding domain fails at compute time with a `NameError`, and
its `/generate` prompt will not carry that domain's guidance. The
implicit version-coupling this clause previously only flagged is now
explicit and declared.

Cross-vault calls are **permissive** in v1: a `context.compute` into
another vault is not blocked at resolve time even if the calling
vault doesn't declare that callee's domain. The active vault's
declared domains govern the whole execution including nested calls;
per-callee-vault re-scoping is a recoverable future refinement, not a
v1 guarantee. `forge-core`'s built-in vault is domain-neutral and
available regardless of declared domains.

### forge-service behavior

**B5.** *(forge-service)* Generation: `forge-service`'s `/generate`
produces a Recipe facet from the note's Description facet (V2), or a
Python facet from its English facet (V1 legacy), augmented by
read-only access to the vault's note inventory. For each note in
scope, the LLM may consult the note's name, signature, and either
its Description facet (action notes) or its `description` and
`content_type` (data notes).

The LLM may use this information either to call notes explicitly
referenced in the Description of the note being authored, or to call
notes it discovers while implementing the target facet. Other notes
are treated as black boxes characterized by their declared intent
and signature; the LLM does not see other notes' Python facets or
their computed outputs at authoring time.

Generation does not execute notes at authoring time. The LLM's
decisions about which notes to call are based on what's documented
(Description) and declared (signatures), not on what the notes
actually compute.

**B5.1.** *(forge-service)* *`generation_notes` frontmatter field.*
A note's frontmatter may carry a `generation_notes` field — a
free-text block consumed by `forge-service`'s `/generate` as
additional authoring context for that specific note. The field
captures machine-targeted guidance (data shapes the LLM should
expect, idiomatic patterns specific to the domain, carve-out
semantics, edge cases) that would clutter the Description if written
there. The Description stays human-readable; the machine-targeted
hints live in `generation_notes`.

`generation_notes` is part of the note's authoring contract with
the LLM, not part of its public interface. It is visible to
`/generate` only when authoring *that* note's target facet; it is
not exposed when the note appears in another note's authoring
inventory (per B5). Consumers of the note see only its name,
signature, and Description (or `description` for data notes) —
implementation hints stay implementation-side. `forge-runtime`
ignores the field; `forge-client-obsidian`'s rendered view does not
display it prominently.

**B7.** *(forge-service)* After `/generate` produces a Python facet,
`forge-service` performs static analysis on the result to extract
direct dependencies (calls to `context.compute(...)` with
literal-string note IDs). These dependencies are written as a
`Dependencies` section in the note's body, formatted as wikilinks.
The section is delimited by a clearly-marked header indicating it is
system-maintained. The section is updated at `/generate` time and on
explicit user command; drift between the section and the current
Python facet may occur if the user edits the Python directly. Drift
is detected and surfaced by `forge-client-obsidian` but not
automatically resolved.

**B7.3.** *(forge-service)* *Value-slot resolution.*

When a Recipe contains a `{{ free-text }}` value slot, resolution
happens at **transpile time** via `forge-service`'s `/resolve-slot`
endpoint (parallel to `/generate`, same bearer-token auth). The
resolved expression is spliced into the transpiled Python; the
result lands in the note's `# Python` facet — the same cache surface
used by other transpile output. Hash-keyed bookkeeping that links
slot text to its resolution is persisted in a `# Slots` section
appended after `# Python`, as a YAML `slots:` map of
`sha256(slot_text + snippet_id + surrounding_context)` → resolved
Python expression string (never an executed value, so runtime
randomness is preserved). The section sits outside every facet's
hash-relevant text — each facet extractor stops at the next
top-level heading — so it never enters `description_hash`,
`recipe_hash`, or `python_hash`.

*Correction, v29 amendment, 2026-09-11 (forge-core).* This clause
previously read "lives transiently in memory during transpile and is
never persisted as a user-facing artifact," describing a design this
project shipped in June 2026 and then deliberately REVERSED: drain
`2026-08-24-2350` (driver-ruled: *"I am happy with caching slots,
recipe → python and Description → recipe. Not execution results"*)
wired the persistent `# Slots` sidecar precisely because the
transient in-memory version re-hit the LLM on every Forge-click and
made slot-bearing notes non-deterministic across runs, contradicting
the ruled caching policy. `forge/forge/core/slot_cache.py`'s own
docstring has read "WIRED as of drain 2026-08-24-2350" since that
landed; this document was never updated to match and is corrected
here. See `parse_slots_section` / `serialize_slots_section` in
`slot_cache.py` for the read/write contract, and
`forge-client-obsidian/src/slots-section-writer-core.ts` for the
plugin-side write path (`writeSlotsSection`, called from
`handleSlotCacheMiss` immediately after a `/resolve-slot`
round-trip, merging new resolutions non-destructively).

**Every action note persists `# Python` (S8); only slot-bearing
Recipes need it for cost.** Authoring (and restamping) writes
`# Python` for every action note, slot-free or not, so that opening a
note never writes to it. For a slot-free Recipe the persisted Python
is a derived artifact: transpile is deterministic and fast, so compute
MAY still transpile fresh, and the file is restamped when the Recipe
changes. Slot-bearing Recipes are the case where the cache pays for
itself, because the LLM resolution cost must be amortized.

*Clarification of B7.3 against S8 (v31 amendment, 2026-10-21, driver-approved).* The previous text said only slot-bearing Recipes persist `# Python`, which contradicted S8 (`# Python` is required) and the read-only-on-open goal. The driver ruled that all action notes carry `# Python`; B7.3 now governs only whether compute may reuse it. 36 slot-free notes in music-theory, music-core and forge-moda were backfilled on that basis (2026-10-21). Known exception, by driver decision: six slot-bearing notes without a `# Slots` cache are deferred. (The forge-tutorial `countdown` teaching note was an exception until 2026-10-22, when it began shipping the engine's own derived `# Python`, driver-approved; forge-tutorial `2e9e777`.)

Cache semantics follow S9's state machine. `forge-service` detects
Recipe changes via `recipe_derived_from_description_hash` and
re-resolves slots on hash mismatch. When Python is canonical
(engineer-mode per S10), the cached Python is used unconditionally
— engineer edits are the override path for any slot resolution they
want to refine.

**At runtime, `forge-runtime` MUST NOT hit the LLM.** If a note's
`# Python` is missing and its Recipe contains slots, `forge-runtime`
raises a cache-miss exception; `forge-client-obsidian` batches the
missing slots into one `/resolve-slot` call to `forge-service`,
`forge-service` returns resolutions, `forge-client-obsidian` writes
the resulting Python to `# Python`, and re-fires compute. The
user-visible flow is a single Forge-click; the miss + resolution +
write-back are internal.

The resolver is `forge-service`-side responsibility: `forge-runtime`
sees only the resolved Python expression, never the LLM. Per the
Mission's "low floor" property, cohort never sees an API key or
per-note LLM cost.

**Cache invalidation granularity is note-level.** Editing any
character of the Recipe triggers a full re-transpile (and
re-resolution of all slots) on the next compute. Region-level
invalidation is a deliberate non-commitment — see Anticipated
extensions. Rationale: notes are short per the Mission preamble,
slot counts are small (1-2 typical), and slot resolutions are cheap;
the architectural simplification of a single cache surface is worth
more than the marginal cost of re-resolving unchanged slots on edits.

See `docs/investigations/slot-resolution-design.md` for the
wire-format details and the in-memory hash contract used by the
transpile-time resolver.

**Cache invalidation on switch-to-English** (V1 legacy). Applies only
to V1-shape notes (English + Python facets); V2 notes use S9's
state machine and do not have this concern. When the user toggles
`edit_mode` from `python` back to `english` (B8),
`forge-client-obsidian` MUST delete the note's `english_hash`
frontmatter field as part of the transition. This forces a cache
miss + re-transpile on the next Forge-click, restoring
`forge-service`'s English-as-source-of-truth contract. Without this
rule, manual Python edits made during `python` mode would persist as
the cached output even after the user signaled they want
English-driven regeneration. The deletion is
`forge-client-obsidian`-side (`forge-service` never reads
`english_hash` for cache purposes outside this contract); it shares
the same field name as `forge-service`'s slot-resolution cache key
by construction.

### forge-client-obsidian behavior

**B7.2.** *(forge-client-obsidian)* *Builtin references.* Recipe uses
`Call [[name]] with ...` for every function invocation, including
Python builtins (`print`, `len`, `range`, etc.). When a wikilink
target matches a known Python builtin, `forge-client-obsidian`
intercepts the Obsidian wikilink-click and suppresses the default
"create unresolved file" behavior. The user sees a tooltip or Notice
naming the builtin; no stray file lands in the vault. Builtins are
NOT Forge notes and do not require backing `.md` files.

`forge-client-obsidian` maintains a vetted list of recognized
builtin names — common Python globals (`print`, `len`, `range`,
`str`, `int`, `float`, `bool`, `list`, `dict`, `set`, `tuple`,
`enumerate`, `zip`, `map`, `filter`, `sorted`, `reversed`, `min`,
`max`, `sum`, `abs`, `round`, `type`, `isinstance`, `getattr`,
`setattr`, `hasattr`, `open`, `input`). Calls to non-listed names
follow wikilink resolution per A4 + A4.1. Authors who want a
less-common builtin can qualify it (`[[python:name]]`) or ship a
sibling note that wraps it.

*Transpile vs. wikilink-click (v22, drain 2026-07-23-1705).* Two
distinct layers handle `[[builtin]]` references:

1. **Transpile-time** (forge-transpile). The recipe transpiler emits
   the bare identifier for a `[[print]]` call — `print("hello")` in
   the generated Python. No separate resolver runs at this layer;
   the wikilink target simply becomes a Python function name.
2. **Wikilink-click-time** (plugin). When the user clicks a
   `[[print]]` wikilink in the Obsidian editor, the plugin's builtin
   gate at `~/projects/forge-client-obsidian/src/python-builtins-core.ts:21`
   intercepts the click, checks membership via `isPythonBuiltin`,
   and shows a friendly Notice instead of creating a stray `print.md`.

Reference the plugin file (not any forge-transpile prompt) when
documenting builtin-wikilink behavior; the transpile layer is
transparent to this concern.

**B8** (V1 legacy). *(forge-client-obsidian)* This clause governs V1-shape
notes (English + Python facets). V2-shape notes (Description + Recipe +
Python) use S9's source_facet state machine instead; this section
is preserved for grandfathered V1 vaults but does not apply to V2 note
authoring.

Action notes carry an `edit_mode`
(`english` or `python`, defaulting to `english`). In `english` mode,
the Python facet is read-only in the editor and regenerated from
English when Forge runs the note. In `python` mode, the Python facet
is editable and regeneration is skipped; the English facet remains
as the canonical record. An explicit "Sync English to Python" action
canonicalizes English from current Python via a one-shot LLM call
(the inverse direction of B5). Round-trip regeneration is not
automatic; mode-flips and sync are explicit user gestures, never
side effects of edits.

**Drift detection in `python` mode.** When the user switches to
`python` mode, `forge-client-obsidian` snapshots `sha256(English
facet)` into a `locked_english_hash` frontmatter field. On editor
refresh, `forge-client-obsidian` recomputes the hash of the current
English facet and compares. If they differ (the user edited English
while in python mode), a yellow-tinted "drifted" indicator appears
on the mode toggle button + a hover tooltip prompts the user to
either run "Sync English ← Python" to canonicalize from the current
Python, or switch back to `english` mode to regenerate the Python
from the new English. The `locked_english_hash` field is
`forge-client-obsidian`-internal — `forge-service` and
`forge-runtime` do NOT read it; it is distinct from `english_hash`
(B7.3, which `forge-service` uses for slot-resolution cache
invalidation). The two fields coexist by accident of feature timing:
`locked_english_hash` predates the B7.3 unification; both happen to
hash the English facet but serve different consumers. A future
consolidation may unify them under a single field with two
consumers; until then, notes in `edit_mode: python` may carry both
fields with the same value.

**Symmetric facet-mutex invariant.** When a note's `# English` and
`# Python` headings are both present in the body,
`forge-client-obsidian`'s facet-mutex maintains the invariant
*exactly one facet visible at any time*. Two gestures trigger a flip:

- *Expand inactive*: unfolding the currently-hidden facet flips
  `edit_mode` to that facet and folds the other.
- *Collapse active*: folding the currently-visible facet flips
  `edit_mode` to the OTHER facet and expands it.

Both gestures produce identical post-mutex state. Both-folded and
both-visible are invalid states; `forge-client-obsidian` asserts the
invariant in a 100ms settle-window watchdog and surfaces violations
via `console.warn`. This watchdog is a proactive, self-healing
invariant check — not a caught runtime error — so `console.warn` is
intentional here and sits outside the scope of the
console.error-for-caught-errors discipline (cc-prompt-queue.md Hard
rules). The invariant applies only to note files whose body contains
BOTH headings; slot-free canonical notes (English + Dependencies
only, no Python heading) are exempt.

### Cross-component contracts

Behaviors depending on interfaces that no single component owns. All
three components honor these contracts.

**B6.** *(cross-component)* The Python produced by `forge-service`'s
`/generate` is then static code. It does not re-invoke `/generate`
at runtime. Runtime LLM calls inside Python are allowed and
explicit, distinct from the `/generate` mechanism. This is the
load-bearing invariant that separates authoring-time LLM cost from
runtime cost: `forge-runtime`, `forge-client-obsidian`, and
`forge-service` all honor the boundary.

**B7.1.** *(cross-component)* *Recipe grammar for calls.* Recipe is
written in E-- (see `~/projects/e--/docs/spec.md` for the full
grammar productions). The constitutional invariants of the grammar:

- **Deterministic and parser-readable without LLM disambiguation.**
- **Kwargs-only** for note calls: keyword arguments (`k=v`)
  correspond to the callee's declared parameters. No positional
  args.
- **Wikilink-based note references**: callable targets appear as
  `[[note_id]]`, qualified per A4 if needed.
- **Value slots**: `{{ free-text }}` — resolved to a Python
  expression at transpile time via `/resolve-slot` (see B7.3).
- **Statement categories**: assignments (`Let X = ...`), parameter
  declarations (`Input NAME: TYPE = DEFAULT.` or `Input NAME: TYPE.`
  for required — may appear anywhere in the Recipe; not lifted from
  position), calls (`Call [[y]] with k=v.`), returns (`Return expr.`),
  printing (`Print expr.` — v29, see below), control flow (`If cond`,
  `Otherwise`, `For each ... In ...`, `Repeat N times`).

*Domain Recipe languages and how a Recipe is built (v32 clarification, 2026-12-05, driver-approved).* A domain's Recipe language may be a variant of E-- with its own parser (the music Recipe is read by forge-client-obsidian's TypeScript grammar, never by the e-- compiler), provided it keeps E--'s determinism contract (`~/projects/e--/docs/spec.md` §1.1 and §1.2): code, never a model, decides the structure of every line, and a model is called only at transpile time. A Recipe is built group by group, one group of Recipe lines per Description line, and the last group can be popped with its line; a Description line written in the Recipe language's own syntax has its group produced by code, without a model.

**`Print expr.` (v29 amendment, 2026-09-13, driver-approved).** A
first-class statement keyword, transpiling to `print(expr)`. Added to
close a real gap this clause's own worked example had been silently
exposing: printing was previously only reachable via the wikilink-call
machinery, and the two shapes that machinery admits disagree with each
other. The kwargs form `Call [[print]] with text="...".` — the form
this Examples block itself showed until this amendment — transpiles
literally to `print(text="...")`, which raises `TypeError: print()
got an unexpected keyword argument 'text'` at runtime (Python's
builtin `print` has no `text` parameter); this was never a hypothesis,
`forge/tests/recipe/test_tutorial_exec_smoke.py`'s
`TestPrintShorthandVsKwargForm.test_kwarg_form_transpiles_to_text_kwarg_which_would_crash_at_runtime`
pins the crash as documented, expected behavior. The only form that
actually runs is an undocumented positional shorthand-call statement
(`[[print]] "hello, world".` → `print('hello, world')`, added v0.2.185
as `ExprStmt` specifically to absorb this LLM-bleed), which itself
violates this clause's own "kwargs-only, no positional args"
invariant — an unprincipled exception load-bearing enough that
`forge-tutorial`'s canonical `hello_world.md` was deliberately moved
OFF it entirely (drain `2026-07-23-1305`) rather than risk the LLM
few-shot-bleeding the broken kwargs form from it. `Print expr.`
resolves this cleanly: one statement keyword, no wikilink indirection,
no positional-args exception to the kwargs-only invariant (the
exception was only ever needed because `print` was being routed
through call syntax it doesn't fit), no LLM-bleed risk once the
shorthand and kwargs forms are retired in cohort-facing teaching
material. `[[print]]` (either shape) and `Call [[print]] with
text=...` remain parseable for legacy content per this document's
general "grammar expansions land as staged drains; cohort-authored
content re-generates through `/generate` when grammar conventions
shift" policy (Anticipated extensions, "Grammar-canonical Recipe") —
this amendment adds a keyword, it does not retire the wikilink forms.
Implementation (parser, transpiler, tests) tracked as a follow-up
drain, not yet shipped as of this amendment.

**Consumers of this contract**:

- `forge-service`'s `/generate` writes Recipe in this grammar.
- `forge-service`'s transpile reads Recipe in this grammar.
- `forge-service`'s `/resolve-slot` reads slot syntax.
- `forge-client-obsidian`'s chip palette, static dependency analyzer,
  wikilink-freeze affordance, and Obsidian graph-view edge rendering
  all consume Recipe via this shape.

Tooling that inserts calls (chip palette, chat) MUST produce text
matching this contract; tooling that reads calls (static analysis,
freeze) MUST accept text matching this contract. Grammar productions
live in E-- spec and evolve there; the contract-level invariants
above are constitutional.

Examples:

```
Let result = Call [[fibonacci]] with n=7.
Print "hello world".
Let chord = Call [[major_chord]] with root="C", inversion=2.
Let harmony = Call [[form]] with key_name="E", mode_name="major", tempo_bpm=70, ts_str="12/8".
Return harmony.
```

## Data notes

**D1.** A data note has frontmatter (`type: data`,
`content_type: <format>`, optional `description`, optional
`read_only` flag, optional structural signature). It has no English
facet. For text content types, the body contains the serialized value
as text. For binary content types, the body is empty and `content_ref`
in frontmatter points to a sibling asset file under
`<vault>/_assets/<snippet_id>.<ext>`. `content_ref` and body content
are mutually exclusive; pairing `content_ref` with a text content
type is a config error.

**D2.** Content types fall into two families:

- *Text* content types (`json`, `yaml`, `text`, `markdown`, `svg`,
  `musicxml`) store the value inline in the note body. Future
  additions: `ifc`, custom DSLs.
- *Binary* content types (`image/jpeg`, `image/png`, `audio/mpeg`,
  `audio/wav`, `video/mp4`) store the value in a sibling asset file
  referenced by `content_ref`.

A data note's `content_type` must be one for which Forge has the
appropriate handler. The bare name `jpeg` is preserved as a
back-compat alias for `image/jpeg`.

**D3.** When `context.compute(...)` resolves to a data note:

- For text content types, the runtime reads the body, deserializes
  per `content_type`, and returns the native Python value (dict for
  json/yaml, str for text/markdown/svg, music21 Stream for musicxml).
- For binary content types, the runtime resolves `content_ref`, reads
  the asset bytes, and returns a `(bytes, content_type)` tuple. The
  caller unpacks at the call site:
  `data, ct = context.compute("snippet_id")`.

No Python execution occurs in either case. Action and text-data calls
are indistinguishable to the caller; binary-data calls require the
unpack idiom by convention. The system prompt teaches the LLM this
idiom directly so generated code uses the right shape.

**D4.** Data notes have signatures expressed in frontmatter — at
minimum, the content type. Optionally, structural metadata (e.g., for
music: tempo, key, instrumentation; for IFC: building level count).
The LLM consumes these as part of B5's authoring context.

**D5.** Data notes are categorized by origin:

- **Hand-authored data notes** are user-created. For text content,
  the user writes the file directly. For binary content, the user
  drags the asset into the New Note modal; Forge copies the file
  to `_assets/` and writes the wrapper `.md` with `content_ref`. They
  live in the user's authoring vault. Forge's runtime does not write
  to them; modifications happen via the user editing the markdown
  file — including through a plugin UI the user operates directly (an
  explicit, user-initiated edit such as a widget's save or autosave,
  equivalent to typing in the editor) — or replacing the asset file.
  Note code never writes to a data note (D6).
- **Captured data notes** are created via the "Save as data
  note" action on a compute result. Forge writes the note
  initially (auto-detecting `content_type`, writing body or sibling
  asset as appropriate), but the artifact is user-owned thereafter.
  This is the standard path from a transient compute result to a
  durable, addressable artifact.
- **System-generated data notes** (snapshots) are written by Forge
  as part of edge capture. They live in `<vault>/.forge/edges/`. Users
  do not author these directly; Forge maintains them automatically.

*Clarification of hand-authored data notes (v30 amendment, 2026-10-07, driver-approved).* An explicit, user-initiated edit made through a plugin UI the user operates directly — for example a widget's autosave while the user edits a rhythm note in the Beat Box — is the user editing the file, exactly as typing in the editor is. Note code still never writes to a data note (D6). This came out of the beat-as-data Phase 5 work (a widget that edits a rhythm data note).

**D6.** *(Optional / deferred)* Runtime-writable data notes — where
note code mutates the body of another data note at compute time
— are not currently supported. They are mentioned here as a possible
future extension. The architectural cost (concurrency, vault file
rewriting, generated-vs-hand-authored ambiguity) is real and the use
case has not yet justified it.

**D7.** Hand-authored or captured data notes may be marked
`read_only: true` in frontmatter. When set, the editor surfaces a
read-only badge and edits require explicit toggle-off. This is a UI
guard against accidental edits to canonical references that
downstream notes structurally depend on (e.g., a JSON list whose
shape consumers parse). It does not affect runtime behavior. It is
distinct from edge freezing (F1–F9), which operates on caller→callee
edges rather than on notes themselves.

## Snapshots and freezing

**F1.** For every edge (caller, callee) traversed during a compute,
Forge writes a snapshot capturing the value the caller received from
the callee. Snapshots are written automatically; users do not invoke
this directly. (See A7.)

**F2.** Snapshots are stored at
`<vault>/.forge/edges/<caller_id>/<callee_id>.md`. Each file contains:

- Frontmatter: `type: snapshot`, `caller`, `callee`, `state` (live or
  frozen), `captured_at` timestamp, `content_type` matching the
  captured value's wire format.
- Body: the wire-format serialization of the captured value.

Note IDs containing slashes (e.g., `forge-core/hello_registry`)
become subdirectory paths in the storage hierarchy.

**F3.** A snapshot's body is the wire-format serialization of whatever
the callee returned, generated by Forge's serialization machinery.
Reading a snapshot deserializes the body back to a Python value via
the inverse machinery. The engine provides a wire-format codec that
domain layers may extend with additional types as needed. The set of
currently-supported types and their encoded shapes is maintained in
[`wire-format.md`](./wire-format.md), updated alongside codec changes.

If a return value falls outside the supported set, snapshot capture
for that edge is skipped and a warning is logged; compute itself
still succeeds in-process. The edge cannot be frozen until the codec
is extended to handle the value's type.

**F4.** The default edge state is *live*. In the live state, Forge
computes the callee normally on each call and updates the snapshot
afterward. In the *frozen* state, Forge skips computation and returns
the snapshot's stored value.

**F5.** Freezing an edge is a user action (UI gesture in
`forge-client-obsidian`, or command). The user identifies the edge
— the dependency from a specific caller to a specific callee — and
toggles its state. Freezing requires that a snapshot already exists
for the edge (the edge has been traversed at least once in a
previous compute).

**F6.** Unfreezing an edge returns it to the live state. Subsequent
computes recompute and overwrite the snapshot. The previously-frozen
value is not preserved unless the user has copied it elsewhere (e.g.,
created a hand-authored data note from it).

**F7.** Per-edge granularity: freezing the C→A edge does not affect
B→A. Different callers of the same callee can have different freeze
states.

**F8.** Transitive freezing: if X→Y is frozen, Y is not invoked when
called from X. The snapshot is returned directly. Any dependencies Y
has on other notes are not traversed for this call. Freezing one
edge cuts off the entire subgraph below it from that caller's
perspective.

**F9.** Snapshots persist indefinitely. Forge does not automatically
delete them. Users can manage cleanup via plugin commands when those
tools land.

## Cultural commitments (user discipline)

These are properties Forge encourages but cannot enforce.

**C1.** Notes intended to be reproducible should be written as pure
Python — no LLM calls, no randomness without explicit seeds, no
hidden side effects. The author opts into reproducibility by
disciplining their code.

**C2.** Notes intended to be exploratory or improvisational may
freely use LLM calls, randomness, and full Python expressivity. The
author opts into non-determinism deliberately.

**C3.** English facets (on action notes) are most useful when they
are self-describing about operations — what the note does and how
it uses any references. For data notes, the same role is played by
the optional `description` field in frontmatter — what value is held
and what shape. Thinner English (or thinner descriptions) produces
notes that are harder to regenerate, harder for the LLM to use as
building blocks, and harder for collaborators to understand. The
author chooses how much detail to articulate.

**C4.** External tools that produce notes (Claude Code in a vault,
domain-specific generators, future tooling) are encouraged to follow
the same English-thickness convention. The system does not enforce
this; community practice does.

**C5.** Authors are encouraged to be intentional about side effects in
compute. Network calls, file writes, LLM calls during compute should
be deliberate choices serving the note's purpose, not accidents of
code that should have been pure.

**C6.** Freezing is a tool for stabilizing finished sub-DAGs. Authors
should freeze when they want to stop exploring a part of the work and
commit to its current state. Premature freezing locks in choices not
yet evaluated; over-eager unfreezing loses captured states the author
might want to return to. Both extremes are user-controllable; the
system does not enforce timing.

**C7.** Action notes must return wire-serializable values from
`compute`. The engine attempts capture per A7; failure to serialize
raises a clear error at return time naming the note and the
offending Python type. Authors who deliberately need a non-capturable
return must declare `snapshot_capture: false` in frontmatter — the
engine then skips capture for that note (silently, no warning) and
the edge has no snapshot, no freeze, no replay. The default (field
omitted) is `snapshot_capture: true`. When a note's natural return
type isn't yet wire-serializable, the cleaner move is to extend the
engine's codec (see [`wire-format.md`](./wire-format.md)) rather than
reshape the return or opt out. Domain return types are first-class
once their wire encoding lands.

**C8.** Notes that depend on execution history — by reading their
own prior snapshots, accumulating state across invocations, or any
mechanism beyond their declared inputs — opt out of the
reproducibility and purity discipline of C1. This is intentional and
valuable for exploratory or iterative work (simulation steppers,
conversational state, iterative refinement) but means the note is
no longer a pure function: repeated calls with identical inputs may
return different values because history is part of the computation.
Use deliberately. Document the history-dependency in the English
facet so future readers — and the LLM during regeneration — know
the note's output depends on more than its declared inputs.

The concrete runtime mechanism is `context.read_snapshot()`: it
returns the latest snapshot this note itself produced (a scan of
the note's own outbound edge directory,
`<vault>/.forge/edges/<self_id>/`), or `None` if none exists. It is
a read-only runtime helper and is **independent of edge freezing
(F1–F9)** — it returns the stored snapshot whatever the edge state,
and never writes. Self-only by deliberate scope: it takes no
callee argument (reading *other* notes' snapshots is deferred
until a non-moda use case justifies it). Because Forge captures
snapshots per *edge* keyed by the callee, an entry-point note
(never a callee) reads its *outbound* captures; for a pass-through
note whose return equals its terminal callee's return this is
exactly "my last output", and a note that post-processes before
returning must account for the one-tick lag in its English facet.

**C9.** *Vault-driven authoring affordances.* Vaults may ship data
notes (conventionally prefixed `_*.md` at the vault root or in
installed domain subdirectories) that `forge-client-obsidian` reads
to surface domain-specific UI affordances. `forge-client-obsidian`'s
UI shells — sidebar palettes, menus, modals — are domain-neutral;
the content of these data notes defines what's available. Future
conventions (`_templates.md`, `_examples.md`) may define such
affordances. Authors shape the UI by editing markdown, not plugin
code.

The chip palette is NOT a vault-driven affordance — palette entries
come from `type: action` notes discovered in the vault + installed
library subdirs + hardcoded language primitives. A library note MAY
carry a `chip_insertion:` frontmatter field for a custom insertion
template; absent that field, the palette uses a plain wikilink.

## Current implementation choices

**I1.** Python is the realization language for action notes.

**I2.** Forge is delivered as an Obsidian plugin (`forge-client-obsidian`).
The plugin bundles Pyodide and runs `forge-runtime` (the Python
execution engine) in-process inside the Obsidian renderer; the user's
machine requires no Python install and no local backend. LLM-driven
`/generate` requests go to `forge-service` (the hosted backend) over
HTTPS (authenticated via a shared bearer token); all other compute
paths — `/compute`, note resolution, snapshot read/write — execute
locally inside `forge-client-obsidian`'s process via Pyodide. A legacy
HTTP backend mode (Python uvicorn serving the runtime) remains
supported for engine development workflows but is not exercised on
cohort installs.

**I3.** The plugin's renderer set is fixed at build time: SVG (browser
native), MusicXML (Verovio). New formats added through plugin updates.

**I4.** Heavy computation (e.g., music engraving prep, geometric
operations) happens server-side in Python; `forge-client-obsidian`
renders pre-computed structured outputs without performing domain
computation.

**I5.** The bundled LLM provider is Anthropic; configurable to others
via environment variable.

**I6.** Snapshot storage is at
`<vault>/.forge/edges/<caller_id>/<callee_id>.md`. Snapshot content is
wire-format text in the body; metadata in frontmatter.

**I7.** *Legacy shape support.* The engine accepts both the current
three-facet shape (Description + Recipe + Python + facet hashes per
S8-S9) and legacy two-facet notes (English + Python + frontmatter
inputs). Legacy notes are grandfathered indefinitely; new action
notes SHOULD be authored in the three-facet shape. Engineer-mode
(S10) is the documented operational shape for action notes whose
Python cannot be expressed via Recipe grammar.

## Deliberate non-commitments

These are things Forge does not currently address. They might be
addressed in future versions; their absence is intentional.

- Reproducibility guarantees on compute outputs.
- Determinism enforcement on note code.
- Cycle detection in the DAG (loops are the user's responsibility).
- Sandboxing of note code.
- Runtime-writable data notes (D6, mentioned as optional future
  extension).
- Multi-user collaboration on a single vault.
- Cloud / hosted execution.
- Streaming output for long-running computations.
- Automatic snapshot eviction or cleanup policies.
- **Backward compatibility for free-prose Description facets across
  Recipe-grammar shifts.** As the Recipe grammar evolves, free-prose
  Description content is regenerated to Recipe by `/generate` on
  demand. Notes authored under prior Recipe conventions may need
  re-running through `/generate` or hand-editing into current form.

## Anticipated extensions

Patterns the architecture admits cleanly, expected to land in future
versions when the use case demands them.

- **Runtime-writable data notes** — if a use case emerges
  justifying the architectural cost.
- **Snapshot eviction policies** — automatic cleanup when storage
  grows.
- **Multi-version snapshots** — keeping a history of past frozen
  values per edge, not just the latest.
- **Snapshot promotion** — converting a system-generated snapshot
  into a hand-authored data note for sharing or version control.
- **Per-vault Python virtualenvs** — vaults declare their Python
  dependencies; `forge-runtime` manages venv isolation.
- **Cassette-style record-and-replay** for testing — captured LLM
  responses and compute outputs replayed deterministically in test
  mode.
- **Cross-note generation tooling** — external tools (Claude Code,
  domain-specific generators) that create related sets of notes.
  Lives outside Forge core; integrates via the standard note
  contract.
- **Region-level transpilation caching.** B7.3 commits to note-level cache granularity: any English-facet edit triggers a full re-transpile + re-resolution of all slots on the next compute. The architecture admits a finer granularity — caching individual transpiled regions (per-statement, per-slot) and re-running only the changed regions on partial edits. Adoption trigger: evidence that real cohort usage pushes notes to N>3 slots where re-resolving unchanged slots becomes a real cost (LLM dollars, latency, or user-perceived sluggishness). The diagnostic for this trigger is concrete: per-vault slot-count histograms + post-edit re-transpile latency measurements. Until that evidence surfaces, note-level keeps the contract simple, the wire format small (one `# Python` heading, no per-region cache structures), and the user-facing surface minimal (no hash-keyed YAML for students to interpret).
- **Grammar-canonical Recipe (in progress).** The Recipe grammar is
  the deterministic compilation surface: cohort-authored Description
  → Recipe via `/generate` (LLM), Recipe → Python via transpile
  (deterministic). Future grammar expansions land as staged drains;
  cohort-authored content re-generates through `/generate` when
  grammar conventions shift.

## What Forge promises

- Three-facet authoring on action notes (Description + Recipe +
  Python) with LLM bridging (Description → Recipe via `/generate`)
  and deterministic transpile (Recipe → Python). Inert stored
  content on data notes (no computed facet).
- DAG composition via `context.compute`.
- Distribution via vaults and registry.
- Structured output rendering via standard formats.
- Full Python expressivity inside action notes.
- Improvisational, exploratory creative work as a first-class
  workflow.
- Per-edge automatic snapshot capture and per-edge freeze/unfreeze
  semantics for stabilizing parts of the DAG.
- Hand-editable, git-trackable artifacts throughout — notes,
  manifests, snapshots all live as markdown files in the vault.

## What Forge does not promise

- That the same compute returns the same value next time.
- That notes are pure.
- That side effects don't happen.
- That LLM calls don't happen at runtime.
- That dependency graphs don't have cycles.
- That output is reproducible across sessions without freezing.

These trade-offs are accepted as the cost of supporting the kind of
creative work Forge is for: exploratory, improvisational,
LLM-augmented composition where the artifacts are alive rather than
fixed.

## Licensing

Forge is open-source.

**Code** — `forge-client-obsidian`, `forge-service`, `forge-runtime`,
`forge-music`, and any future implementation components — ships under
**Apache 2.0**. Apache's explicit patent grant matters for a project
touching LLM tooling.

**Documentation** — constitution, protocols, intuitions, deliverables
docs, blog posts, READMEs — ships under **CC-BY-4.0**. Attribution
required; commercial redistribution allowed; encourages citation of
architectural and methodological artifacts.

**Hosted `forge-service` instance** — convenience default, offered by
the project maintainer at project cost. Users may consume the default
instance (free at cohort scale), self-host from the open source, or
BYOK for LLM calls if self-hosting. If usage of the default instance
grows to require sustained hosting cost, a paid tier for high-volume
access may be introduced; the code stays open regardless.

**Cohort content** — vaults, notes, music, simulations, and creative
work authored by cohort — is theirs. Forge's license applies only to
Forge's implementation, not to what cohort produces with it. Cohort
may license their own work under whatever they choose.

Companion doc: `LICENSE-STRATEGY.md` (dependencies, contribution
model, third-party attribution).

## Portability

The vault is markdown files in a directory; you can move it, share
it, version it. Python facets are real Python; English facets are
real prose; data note bodies are real wire-format text; snapshot
files are markdown with frontmatter and serialized values. Anyone
with a Python interpreter and a markdown viewer can inspect, copy,
modify, or fork your work. Snapshots travel with the vault,
preserving whatever frozen states the author has captured.


