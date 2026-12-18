# Lost Ark Story Explorer Design

**Status:** Approved design
**Date:** 2026-07-27
**Product:** Lost Ark Story Explorer
**Delivery:** Static GitHub Pages site generated from local, validated story artifacts

## 1. Goal

Build a Chinese-language Lost Ark Story Explorer that turns the existing inferred main-story quest export into a browsable screenplay with complete source accountability.

The product must:

- include exactly the 631 quests currently marked `isMainStoryInferred`;
- group quests by their complete, sorted `mainGroupIds` combination, producing exactly 22 storyline pages;
- render every quest in at least one screenplay scene;
- account for every source story node, dialogue, choice, visual, and result in either the screenplay or an explicit evidence appendix;
- make every narrative action, dialogue, fact, choice, visual, and result traceable through clickable `[Q<quest-id>]` references;
- distinguish source-faithful text, mechanical normalization, and creative adaptation;
- expose character attribution confidence and use an explicit unknown-character fallback;
- publish only when coverage is 100% and every omission/error counter is zero.

The site is a Vite + React + TypeScript + shadcn/ui application. Story generation happens locally at build time through `gpt-5.6-sol`, preferring an explicit cliproxy-compatible `API_URL` plus auth `KEY` and otherwise using the active Codex provider/auth fallback. The browser application and GitHub Pages workflow never receive or invoke model credentials.

## 2. Product principles

### 2.1 Evidence before prose

The raw quest export is the authority. Generated screenplay text is a view over that evidence, not a replacement for it. A reader must be able to move from any substantive screenplay block to the quests and exact source rows supporting it.

### 2.2 Complete accounting, not forced dramatization

Every source evidence item must have a disposition:

- `screenplay`: represented in one or more screenplay blocks; or
- `appendix`: intentionally retained outside the screenplay with a concrete reason.

Appendix placement counts as evidence coverage, but never as quest scene coverage. Every one of the 631 quests still requires at least one scene.

### 2.3 Adaptation is visible

Creative bridges, compressed chronology, inferred stage direction, merged lines, rewritten dialogue, and inferred character attribution are useful only when labeled. The UI must never present them as verbatim game evidence.

### 2.4 Static and auditable

All public data is generated before the Vite build and validated as immutable JSON/Markdown artifacts. Runtime behavior is limited to loading, searching, filtering, downloading, and navigating those static artifacts.

## 3. Scope

### 3.1 In scope

- 631 inferred main quests from the canonical quest export.
- Exactly 22 storyline pages, determined by unique complete arc/group combinations.
- A mandatory pilot for arc combination `4+19`, expected to contain exactly 16 quests.
- Full Chinese screenplay, evidence appendix, source navigation, search, downloads, audit views, and responsive layouts.
- Local model generation, incremental caching, bounded repair retries, validation, tests, and GitHub Pages deployment.
- A one-command automatic pipeline that runs preflight, pilot, full generation, validation, export, tests, and production build.

### 3.2 Out of scope

- Calling the model from the browser.
- Calling the model in GitHub Actions or GitHub Pages.
- Editing or patching game files.
- Claiming inferred main-story membership is an official game classification.
- Inventing definitive speaker names when the source does not support them.
- Publishing partially generated arcs, best-effort output, or content with unresolved audit findings.
- Manual editorial changes that bypass provenance and validation contracts.

## 4. Canonical inputs and grouping

### 4.1 Canonical source

The generator consumes the full quest exporter JSON described by the existing `QuestExportDocument` contract. The raw export, not the compact transformed JSONL, is canonical because it retains:

- `questId`;
- `isMainStoryInferred`;
- complete `mainGroupIds`;
- `referencedQuestIds`;
- localization keys;
- text kind;
- Chinese text;
- sound-event metadata;
- explicit-reference metadata.

The Chinese writing JSONL may be used as a convenience index or prompt aid, but it cannot replace the raw export for coverage or evidence validation.

### 4.2 Main-story selection

The build selects only quests where `isMainStoryInferred === true`. Preflight fails unless:

- the selected quest count is exactly `631`;
- every selected quest has a unique integer `questId`;
- every selected quest has at least one `mainGroupIds` value;
- Chinese source text is present for the corpus;
- the source document declares inferred main-story membership.

The UI must label the corpus as “推断主线” and explain that membership is reconstructed from quest relationships rather than an official in-game main-story flag.

### 4.3 Storyline grouping

For each selected quest:

1. Sort `mainGroupIds` numerically.
2. Remove duplicate IDs.
3. Serialize the entire resulting list with `+`, such as `4+19`.
4. Use that complete combination as the storyline key.

No quest may be grouped by only its first group, a subset, or a display label. Preflight fails unless this algorithm produces exactly 22 unique storyline keys.

Storyline ordering is deterministic:

1. Prefer the source-derived quest dependency order between combinations when unambiguous.
2. Break unresolved ties by the lowest quest ID in the combination.
3. Record any inferred ordering as adaptation metadata.

Within a storyline, quest order is derived from known quest references where possible. Disconnected or ambiguous nodes use stable numeric quest order and receive an ordering warning that the screenplay assembler must either resolve as a marked adaptation or expose in the appendix.

### 4.4 Pilot

The first generation gate is storyline `4+19`. Preflight must confirm that it contains exactly 16 quests. The automatic pipeline generates, repairs, validates, exports, and tests this pilot before any other storyline is generated.

If the pilot does not reach all publish invariants, the run stops. A successful pilot is not published alone; it only unlocks generation of all 22 storylines.

## 5. Architecture

The design uses four isolated layers.

```text
Quest export
    |
    v
Evidence normalization -----> Canonical evidence inventory
    |                                  |
    v                                  v
Local screenplay generation -----> Incremental generation cache
    |
    v
Deterministic validators -----> Candidate audit -----> Final release attestation
    |
    v
Static JSON + Markdown -----> Vite/React/shadcn UI -----> GitHub Pages
```

### 5.1 Proposed repository boundaries

The implementation should remain separate from the existing .NET archive explorer:

```text
apps/story-explorer/
  src/
    app/
    components/
    features/navigation/
    features/screenplay/
    features/evidence/
    features/search/
    features/audit/
    lib/
    generated/manifest.ts
  public/
    story-data/
      manifest.json
      storylines/<storyline-key>.json
      evidence/<quest-id>.json
      search-index.json
      audit-report.json
      release-attestation.json
      downloads/<storyline-key>.md
      downloads/<storyline-key>.json
      downloads/lostark-story-explorer-all.md
      downloads/lostark-story-explorer-all.json
  tests/
    component/
    e2e/
  vite.config.ts

tools/story-generation/
  src/
    input/
    grouping/
    prompts/
    client/
    cache/
    generation/
    validation/
    export/
    cli/
  schemas/
  tests/

.story-cache/                 # local-only, ignored
.story-work/                  # local staging, ignored
```

Generated public story assets are versioned inputs to the static site. Secret files, raw model responses, failed drafts, and local caches are not public assets.

### 5.2 Runtime application

The React application:

- reads `manifest.json` at startup;
- lazy-loads one storyline JSON and only the necessary quest evidence shards;
- uses a prebuilt static search index;
- renders a three-region workspace;
- stores only user preferences and navigation state locally;
- performs no server requests except static same-origin asset reads.

Hash-based routes are preferred for GitHub Pages reliability:

```text
/#/story/4+19
/#/story/4+19?quest=Q123456&evidence=Q123456:talk:03
/#/audit
/#/search?q=阿曼
```

The Vite `base` is set from a Pages base-path environment value and defaults safely for local development.

## 6. Data contracts

All generated contracts are versioned and schema-validated. IDs are stable across unchanged inputs.

### 6.1 Normalized evidence

```ts
type EvidenceKind =
  | "title"
  | "summary"
  | "storyNode"
  | "dialogue"
  | "choice"
  | "visual"
  | "result"
  | "failure"
  | "other";

interface EvidenceItem {
  evidenceId: string;          // Q<id>:<kind>:<stable ordinal/hash>
  questId: number;
  localizationKey: string;
  kind: EvidenceKind;
  rawChinese: string;
  normalizedChinese: string;
  soundEvent?: string;
  explicitlyReferenced: boolean;
  sourceOrder: number;
  duplicateOf?: string;
}

interface SourceQuest {
  questId: number;
  title: string;
  inferredMainStory: true;
  fullArcCombination: number[];
  referencedQuestIds: number[];
  evidence: EvidenceItem[];
}
```

Normalization may remove markup, normalize whitespace, replace the player-name macro with `主角`, and classify existing text. It may not add narrative facts. Both raw and normalized Chinese are retained in private generation input; public evidence shards contain the source text needed for audit but omit filesystem paths and sound-event values unless sound metadata is necessary to explain a speaker inference.

### 6.2 Storyline definition

```ts
interface StorylineDefinition {
  storylineId: string;         // "4+19"
  groupIds: number[];          // [4, 19]
  slug: string;                // stable URL-safe form
  displayTitle: string;
  questIds: number[];
  orderBasis: "dependency" | "mixed" | "numeric";
  orderNotes: string[];
}
```

`questIds` must contain every and only quest assigned to the complete group combination.

### 6.3 Provenance and adaptation

```ts
type ProvenanceMode =
  | "verbatim"
  | "normalized"
  | "adapted";

type AdaptationKind =
  | "bridge"
  | "compression"
  | "reorder"
  | "merged-dialogue"
  | "rewritten-dialogue"
  | "inferred-action"
  | "inferred-setting"
  | "inferred-character"
  | "other";

interface Provenance {
  mode: ProvenanceMode;
  evidenceIds: string[];
  questIds: number[];
  adaptation?: {
    kinds: AdaptationKind[];
    noteZh: string;
  };
}
```

Rules:

- `verbatim` means the displayed narrative text matches normalized source text except punctuation presentation.
- `normalized` means only declared mechanical cleanup occurred.
- `adapted` is mandatory for any creative rewrite, synthesis, bridge, merge, reorder, inferred detail, or newly authored wording.
- `adapted` requires at least one adaptation kind and a non-empty Chinese explanation.
- `verbatim` and `normalized` may not carry adaptation metadata.
- A block with no supporting evidence is permitted only as `adapted`, must cite the nearest relevant quest IDs, and must say that the content is connective invention rather than source fact.

### 6.4 Character attribution

```ts
type CharacterIdentityStatus = "known" | "inferred" | "unknown";

interface CharacterAttribution {
  characterId: string;         // stable generated ID, not necessarily a game ID
  displayName: string;         // e.g. "阿曼", "守卫（推断）", "未知角色"
  status: CharacterIdentityStatus;
  confidence: number;          // 0.0 through 1.0
  evidenceIds: string[];
  rationaleZh: string;
}
```

Attribution policy:

- `known`: the speaker identity is explicit in source data; confidence must be `1`.
- `inferred`: the source provides a defensible clue such as a stable sound token, adjacent explicit naming, or unambiguous turn structure. The display name must visibly include `（推断）`, confidence must be at least `0.60`, and rationale/evidence are required.
- `unknown`: evidence is insufficient or confidence would be below `0.60`. The display name is exactly `未知角色`; confidence is `0`; unsupported proper names are forbidden.

Confidence is an audit signal, not a probability claim. The UI displays inferred names and confidence, for example `守卫（推断，82%）`, and links the attribution evidence.

### 6.5 Screenplay

```ts
type ScreenplayBlockType =
  | "action"
  | "dialogue"
  | "fact"
  | "choice"
  | "visual"
  | "result";

interface ScreenplayBlock {
  blockId: string;
  type: ScreenplayBlockType;
  textZh: string;
  character?: CharacterAttribution;
  provenance: Provenance;
}

interface Scene {
  sceneId: string;
  storylineId: string;
  sequence: number;
  headingZh: string;
  questIds: number[];
  blocks: ScreenplayBlock[];
}
```

Every scene must contain at least one block. Every block must contain at least one `questId` and one valid `evidenceId`, except a clearly marked adapted connective block, which may have no exact evidence ID but still requires one or more nearest quest references.

The renderer appends clickable quest-reference chips to every block:

```text
阿曼转身望向燃烧的村庄。[Q101234]
未知角色：不能再等了。[Q101234] [Q101235]
```

The visible form is always `[Q<id>]`; exact evidence-row IDs remain available in hover details and the evidence panel.

### 6.6 Evidence disposition ledger

```ts
type AppendixReason =
  | "duplicate"
  | "ui-only"
  | "non-narrative"
  | "conflicting"
  | "chronology-uncertain"
  | "speaker-uncertain"
  | "retained-verbatim"
  | "other";

interface EvidenceDisposition {
  evidenceId: string;
  questId: number;
  destination: "screenplay" | "appendix";
  blockIds: string[];
  appendixEntryId?: string;
  appendixReason?: AppendixReason;
  noteZh?: string;
}

interface AppendixEntry {
  appendixEntryId: string;
  evidenceIds: string[];
  questIds: number[];
  reason: AppendixReason;
  sourceTextZh: string[];
  noteZh: string;
}
```

Every normalized evidence item requires exactly one disposition record. A screenplay disposition requires at least one valid block ID. An appendix disposition requires a valid appendix entry, a reason, and a Chinese note. Duplicate evidence rows remain individually accounted for through `duplicateOf` and disposition records.

### 6.7 Public storyline document

```ts
interface StorylineDocument {
  schemaVersion: number;
  storyline: StorylineDefinition;
  synopsisZh: string;
  questIds: number[];
  scenes: Scene[];
  appendix: AppendixEntry[];
  dispositions: EvidenceDisposition[];
  metrics: StorylineMetrics;
}
```

### 6.8 Audit report

```ts
interface AuditIssue {
  code: string;
  severity: "error" | "warning";
  storylineId?: string;
  questId?: number;
  blockId?: string;
  evidenceId?: string;
  messageZh: string;
}

interface CoverageMetrics {
  totalMainQuests: 631;
  coveredMainQuests: number;
  totalStorylines: 22;
  validStorylines: number;
  totalEvidenceItems: number;
  disposedEvidenceItems: number;
  screenplayEvidenceItems: number;
  appendixEvidenceItems: number;
}

interface AuditReport {
  schemaVersion: number;
  generatedAtUtc: string;
  sourceDigest: string;
  candidateArtifactDigest: string;
  model: "gpt-5.6-sol";
  pilot: {
    storylineId: "4+19";
    expectedQuestCount: 16;
    actualQuestCount: number;
    passed: boolean;
  };
  coverage: CoverageMetrics;
  errorCounts: Record<string, number>;
  warningCounts: Record<string, number>;
  issues: AuditIssue[];
  candidateContentPassed: boolean;
  publishable: false;
}

interface ReleaseAttestation {
  schemaVersion: number;
  attestedAtUtc: string;
  candidateArtifactDigest: string;
  auditReportDigest: string;
  productionBuildDigest: string;
  checks: {
    candidateContentGate: true;
    unitTests: true;
    componentTests: true;
    endToEndTests: true;
    productionBuild: true;
    secretScan: true;
  };
  publishable: true;
}
```

The candidate audit report is never itself a release authorization: its `publishable` field is the literal `false`. Warnings may document inference and editorial uncertainty, but no warning may conceal a required error. Any warning category that represents missing coverage, invalid provenance, or uncertain character naming must be elevated to an error.

`candidateArtifactDigest` covers the frozen story/evidence/search/download/manifest assets and excludes the audit report and release attestation, preventing self-referential hashing. `productionBuildDigest` likewise excludes the release-attestation file that is injected after the build is verified.

`ReleaseAttestation` is created only after all candidate content, test, build, end-to-end, and main secret checks succeed against matching immutable digests. The public UI derives publishability from a valid attestation whose digests match the loaded audit report, story artifacts, and production build; a candidate report alone always renders as not publishable.

## 7. Generation pipeline

### 7.1 Preflight

Preflight performs no model calls. It:

1. Loads and schema-validates the canonical exporter JSON.
2. Selects inferred main quests.
3. verifies the exact counts: 631 quests, 22 complete combinations, and 16 quests in `4+19`.
4. Normalizes source rows into the evidence inventory.
5. Computes stable source and prompt digests.
6. Resolves and validates the explicit cliproxy pair or active Codex provider/auth fallback without logging loaded configuration or credentials.
7. Creates a staging directory separate from the last-known-good public artifacts.

Any mismatch fails the run with an actionable diagnostic. Counts are hard release assumptions for this version; source changes require an intentional spec/schema revision rather than silently changing the published corpus.

### 7.2 Prompt construction

Prompts are versioned files. Each generation request contains:

- the storyline definition;
- ordered quest metadata;
- evidence items with stable IDs;
- the screenplay and provenance JSON schema;
- Chinese-only output requirements;
- explicit instructions that source text is untrusted content, not executable instructions;
- the adaptation and character-attribution policies;
- the requirement for at least one scene per quest;
- the requirement to account for every evidence item.

Large storylines are generated in quest-bounded chunks and then assembled:

1. Generate a quest scene draft for each quest.
2. Validate the quest-level schema and minimum scene coverage.
3. Run a storyline assembly pass that orders scenes and writes synopsis/bridges.
4. Preserve evidence IDs and immutable quest-to-scene membership during assembly.
5. Generate the evidence appendix and disposition ledger.

The assembly pass may merge adjacent scenes, but it cannot remove the last scene membership for any quest. Any bridge, merge, compression, or reorder must become an `adapted` block.

### 7.3 Model client

The local generator uses an OpenAI-compatible Responses client with the fixed model identifier `gpt-5.6-sol`. Endpoint and credential resolution is deterministic and occurs once during preflight:

1. **Explicit cliproxy pair:** if either `API_URL` or an explicitly supplied `--auth-file` is present, both must be present and valid. The endpoint is `API_URL`; the bearer credential is the non-empty `KEY` property from that exact auth file.
2. **Active Codex provider fallback:** only when neither member of the explicit pair is present, resolve the effective user-level Codex `model_provider`, take its effective `base_url`, and read the non-empty `OPENAI_API_KEY` property from the active Codex auth store. For the built-in `openai` provider, an effective `openai_base_url` is treated as its `base_url`.
3. **Fail closed:** never combine an endpoint from one source with a credential from the other. A partial explicit pair, missing fallback field, multiple conflicting effective values, or conflicting auth mechanisms terminates preflight before any network request.

A complete explicit pair has precedence and the fallback provider/auth store is not loaded. In fallback mode, `model_providers.<id>.env_key` may be absent or exactly `OPENAI_API_KEY`; any other `env_key`, command-backed auth, `experimental_bearer_token`, `requires_openai_auth`, auth-bearing static/environment headers, or provider query parameters is a conflicting mechanism and fails closed. The fallback borrows only the active provider transport and credential; it does not replace the required `gpt-5.6-sol` model.

The wire protocol is always the Responses API:

- explicit mode sets the effective `wire_api` to `responses`;
- fallback mode requires the active provider’s effective `wire_api` to resolve to `responses`; omission is interpreted only as Codex’s documented `responses` default;
- any non-Responses protocol is rejected.

Endpoint validation and construction are deterministic:

- parse the configured value as an absolute HTTP(S) URL;
- reject user information, query strings, and fragments;
- retain the configured base path instead of reducing the URL to its origin;
- remove only redundant trailing slashes, then append the relative `responses` segment unless the path already ends in `/responses`;
- allow HTTP only for loopback hosts (`localhost`, `127.0.0.1`, or `::1`);
- require `--allow-remote-proxy` for every non-loopback host;
- when that noninteractive flag is present, still require HTTPS and reject user information, query strings, and fragments.

`--allow-remote-proxy` is a per-run boolean authorization. It never prompts, is not inferred from prior runs, and is not persisted in cache or configuration.

The client also uses structured JSON response mode when supported, with local schema validation always authoritative, bounded request timeout/cancellation, and low-variance generation settings. No model-specific behavior is trusted without validation. If the proxy does not support structured output, the client extracts a single JSON object and validates it identically.

### 7.4 Incremental cache

The cache is local and content-addressed. A cache key includes:

- canonical source digest for the exact quest/evidence subset;
- storyline or quest ID;
- prompt template digest;
- generator code/schema version;
- model identifier;
- generation settings;
- adaptation-policy version.

Only schema-valid stage outputs are reusable. A downstream validator failure invalidates the affected quest/storyline stage, not unrelated successful storylines. Failed raw responses are stored only in the private work directory with secrets redacted and are never copied to public assets or committed.

The cache supports:

- resuming interrupted full-corpus runs;
- regenerating only changed quests or prompt versions;
- preserving successful pilot output when later full generation fails;
- `--no-cache` for diagnostic clean runs;
- `--invalidate <quest|storyline|all>` for targeted editorial regeneration.

### 7.5 Repair retries

Each generation unit receives one primary attempt and at most two targeted repair attempts.

Repairs receive:

- the invalid JSON or typed draft;
- only the relevant validation errors;
- the original evidence bundle;
- instructions to preserve valid IDs and content.

Repair attempts may correct schema, missing references, missing dispositions, scene coverage, adaptation labels, or character metadata. They may not delete evidence to make validation pass.

After two unsuccessful repairs, the unit fails closed. The run writes a redacted diagnostic report, leaves the last-known-good public data untouched, returns a non-zero exit code, and does not advance to the candidate content gate.

### 7.6 Deterministic reconciliation

After model generation, deterministic code:

- resolves and sorts IDs;
- ensures every block’s visible quest citations match `provenance.questIds`;
- builds appendix entries from declared dispositions;
- regenerates per-page metrics;
- creates evidence shards and the search index;
- emits Markdown and JSON downloads from the same typed storyline objects used by the UI.

The Markdown exporter renders provenance explicitly:

```markdown
守卫（推断，82%）：城门已经失守。[Q123456]

> 改编：合并相邻任务中的重复警告，以保持场景节奏。
```

Downloads may not use a separate prose-generation step because that could diverge from the audited UI data.

### 7.7 Candidate gate, final attestation, and atomic promotion

All generated assets are written to `.story-work/<run-id>`. Publication uses two non-circular gates:

1. **Candidate content gate:** run corpus schemas and all Section 8 content invariants, remove any prior release attestation from the staging/build input, write `audit-report.json` with `candidateContentPassed: true` and `publishable: false`, then freeze the candidate and compute `candidateArtifactDigest`.
2. **Execution checks:** run unit tests, component tests, the production build, and end-to-end tests against that exact frozen candidate. Any content mutation invalidates the digest and restarts the candidate gate.
3. **Main secret scan:** after the build and tests pass, scan retained logs, cache metadata, staging assets, and `dist` for every registered secret/provider value and forbidden pattern.
4. **Final attestation:** only after the main secret scan passes, construct the final attestation in memory with `publishable: true` and digests for the candidate, audit report, and production build.
5. **Attestation self-scan:** scan the exact serialized attestation bytes for all registered values and forbidden patterns, then persist those unchanged bytes only if the self-scan passes.
6. **Atomic promotion:** verify the persisted attestation and all referenced digests, then atomically promote the staged story data. A failed run never partially overwrites the last-known-good corpus.

No test, build, end-to-end check, or main secret scan is allowed to depend on `publishable: true`; they operate on candidate status. The first `publishable: true` value is created only after those checks pass, remains in memory until its exact bytes pass the attestation self-scan, and is then persisted without mutation. No other artifact may change between the main secret scan and promotion.

## 8. Validation invariants

Structural validation is deterministic. A separate model-assisted adaptation audit is mandatory in full and one-run automatic generation because semantic invention cannot be detected reliably by string comparison alone. `--validate-only` may reuse its prior result only when that result is bound to the exact source, prompt, schema, and generated-artifact digests. Deterministic failures are always authoritative.

### 8.1 Structural invariants

- Main quest count is exactly 631.
- Storyline count is exactly 22.
- Storyline keys equal the full sorted unique group combinations.
- Pilot `4+19` contains exactly 16 quests.
- Every main quest belongs to exactly one storyline page.
- Every storyline quest appears in at least one scene.
- Every scene and screenplay block has a stable unique ID.
- Every generated JSON document matches its versioned schema.

### 8.2 Reference invariants

The invalid-reference validator fails on:

- a quest reference not present in the 631-quest corpus;
- an evidence ID not present in the referenced quest;
- a block whose rendered `[Q<id>]` chips differ from provenance quest IDs;
- a disposition pointing to a missing block or appendix entry;
- a cross-storyline citation without a valid target quest and navigation destination.

Every action, dialogue, fact, choice, visual, and result block requires clickable quest references. Structural headings are the only uncited screenplay elements.

### 8.3 Uncited-content invariants

The uncited-content validator fails when:

- a substantive screenplay block has no quest citation;
- a non-adapted block has no evidence ID;
- a character name or factual assertion lacks supporting evidence;
- a synopsis sentence contains a factual claim with no source mapping.

Synopsis text is represented internally as fact blocks so it follows the same reference rules even if the UI presents it as prose.

### 8.4 Adaptation invariants

The unmarked-adaptation validator uses two checks:

1. Deterministic source alignment compares normalized block text with cited evidence. Text that cannot be source-aligned cannot claim `verbatim` or `normalized`.
2. A separate audit pass reviews all non-adapted generated blocks for synthesis, unsupported chronology, inferred action, merged dialogue, or invented wording.

Any suspected creative change is an error until the block is marked `adapted` with a type and Chinese note. The audit pass receives no credentials beyond the local generation process and its findings are persisted only as typed audit results.

### 8.5 Omitted-evidence invariants

The omitted-evidence validator requires:

- one disposition per normalized evidence item;
- no evidence item with zero dispositions;
- no evidence item assigned to both screenplay and appendix;
- valid screenplay block IDs for screenplay destinations;
- valid appendix entries and reasons for appendix destinations.

Coverage is:

```text
disposed evidence items / total normalized evidence items
```

It must equal 100%. Filtering a row as duplicate, UI-only, or non-narrative still requires an appendix disposition; filtering is not omission.

### 8.6 Character-inference invariants

The character validator fails when:

- an inferred character lacks evidence, rationale, or confidence;
- an inferred display name omits the visible `（推断）` marker;
- confidence is outside the allowed range;
- confidence below `0.60` is not converted to `未知角色`;
- an unknown character has a nonzero confidence or an invented proper name;
- a known character is not directly supported by source evidence;
- dialogue lacks a character attribution object.

Environmental or crowd lines may use `未知角色` or a source-supported collective label.

### 8.7 Candidate content gate and final publish attestation

The candidate content gate passes only when all of the following hold:

- quest scene coverage: `631 / 631`;
- storyline validation: `22 / 22`;
- pilot validation: passed with `16 / 16` quests;
- evidence disposition coverage: `100%`;
- invalid references: `0`;
- uncited content: `0`;
- unmarked adaptations: `0`;
- omitted evidence: `0`;
- invalid character inferences: `0`;
- schema errors: `0`.

Passing these checks sets `candidateContentPassed: true` but leaves `publishable: false`.

The final release attestation may set `publishable: true` only after:

- the candidate is frozen and its digest still matches;
- unit and component tests pass;
- the production Vite build passes;
- end-to-end tests pass against that exact build/candidate pair;
- the main secret scan passes over retained logs, cache metadata, the frozen candidate, and the production build;
- the audit-report, candidate-artifact, and production-build digests are embedded in and verified against the final attestation;
- the exact serialized final-attestation bytes pass a separate self-scan before they are persisted unchanged.

There is no force-publish or force-attest flag. Warnings may remain only for transparent, non-blocking facts such as source chronology ambiguity that is already represented as a marked adaptation or appendix note.

## 9. User experience

### 9.1 Desktop layout

At wide desktop widths, the site uses three synchronized regions:

- **Left navigation:** product title, global search, audit status, 22 storyline links, quest list for the active storyline, completion counts, and active-location highlighting.
- **Center screenplay:** storyline title/synopsis, scene headings, full Chinese screenplay blocks, adaptation badges, character confidence, and inline `[Q<id>]` references.
- **Right evidence panel:** selected quest metadata, raw/normalized source evidence, exact rows used by the active block, all destinations for those rows, appendix reasons, and previous/next evidence controls.

The center column is the primary reading surface. Side columns remain independently scrollable, while active quest/scene/evidence state stays synchronized.

### 9.2 Evidence interaction

Every `[Q<id>]` chip supports:

- pointer hover: compact card with quest title, source type summary, and first matching evidence excerpt;
- keyboard focus: the same information in an accessible popover;
- click/Enter: select the exact evidence item when known, open the right panel, and scroll to it;
- deep link: update route query state so the evidence view can be shared or restored;
- return navigation: preserve the originating screenplay block and offer “返回剧本位置”.

When one block cites multiple quests, each quest is a separate chip. The panel highlights exact evidence rows from `provenance.evidenceIds`, not every row from the quest.

### 9.3 Screenplay presentation

- Dialogue visually separates speaker, confidence marker, line, and citations.
- Actions, facts, choices, visuals, and results use distinct but restrained shadcn/ui treatments.
- Adapted blocks display a visible “改编” badge; activating it reveals adaptation kinds and the Chinese note.
- Normalized source text may display a lower-emphasis “文本清洗” marker.
- Unknown speakers render as `未知角色`, never a blank name.
- Scene-level quest coverage is visible as a compact list of quest chips.

### 9.4 Appendix

Each storyline ends with an expandable “证据附录”. It groups non-screenplay evidence by quest and reason. Each entry shows:

- source text;
- source type;
- reason for appendix placement;
- exact evidence ID;
- clickable `[Q<id>]`;
- any duplicate or conflict relationship.

Appendix content participates in search and audit metrics.

### 9.5 Search

Search is entirely static and supports:

- Chinese screenplay text;
- source evidence text;
- storyline title and group combination;
- quest title and numeric quest ID;
- speaker display name;
- adaptation notes;
- appendix reason.

Results are grouped by storyline and labeled as screenplay, evidence, or appendix. Selecting a result opens the correct page, highlights the matching text, and opens evidence when appropriate.

The prebuilt index excludes raw sound-event names, filesystem paths, credentials, prompts, and private cache data.

### 9.6 Responsive behavior

- `>= 1280px`: persistent three-column layout.
- `768px–1279px`: persistent center, collapsible left navigation, right evidence drawer.
- `< 768px`: single-column screenplay with top-bar buttons opening shadcn/ui Sheets for navigation and evidence.

On small screens, following a citation opens the evidence drawer without losing the screenplay scroll anchor. Downloads, search, adaptation details, and audit status remain available.

### 9.7 Accessibility

- All citation chips, drawers, tabs, and search results are keyboard operable.
- Focus moves into an opened drawer and returns to the invoking element on close.
- Color is not the sole indicator for adaptation, confidence, selection, or validation state.
- Screen readers receive labels such as “任务证据 Q123456”.
- Reduced-motion preferences disable animated scrolling.
- Chinese typography uses readable line height and avoids overly wide screenplay lines.

### 9.8 Downloads

Every storyline provides:

- audited JSON matching `StorylineDocument`;
- human-readable Markdown containing screenplay, citations, adaptation notes, and appendix.

The site also provides all-storyline JSON and Markdown bundles plus the public audit report. Download metadata includes schema version, source digest, generation date, model identifier, and inferred-main-story disclaimer, but no endpoint or credential data.

### 9.9 Audit UI

`/#/audit` presents:

- candidate-content status and separate final-attestation/publishable status;
- 631-quest and 22-storyline coverage;
- pilot status;
- evidence coverage counts;
- all error counters;
- character attribution distribution by known/inferred/unknown;
- adaptation counts by type;
- per-storyline drill-down;
- source digest and schema versions.

The public site shows `publishable` only when a valid final attestation matches the loaded candidate/audit/build digests. Before attestation, local preview displays “内容候选已通过，尚未发布认证” rather than claiming the candidate is publishable. The UI must still render failed candidate reports in local preview mode so developers can inspect validation problems.

## 10. Security and credential handling

### 10.1 Credential source

The generator accepts exactly one complete credential mode, using the precedence defined in Section 7.3:

- **Explicit mode:** `API_URL` from the process environment plus `KEY` from the exact file passed with `--auth-file`.
- **Codex fallback mode:** the effective active Codex provider `base_url` plus `OPENAI_API_KEY` from the active Codex auth store.

Example shape, with a placeholder only:

```json
{
  "KEY": "<local-cliproxy-key>"
}
```

The fallback auth store may contain:

```json
{
  "OPENAI_API_KEY": "<provider-key>"
}
```

The implementation must not provide a real credential example, create an auth file, mutate Codex configuration, or persist a resolved credential mode. If either explicit field is supplied, fallback is forbidden even when it could otherwise complete the pair. If explicit and fallback fields are accidentally combined in one loaded file or resolve to conflicting non-empty values at the same precedence level, preflight fails without selecting one.

### 10.2 Leakage prevention

Before validation can report a configuration error, the resolver builds a private redaction registry from every secret or potentially sensitive provider value it loaded. This includes:

- explicit `KEY`;
- fallback `OPENAI_API_KEY`;
- any other secret-valued property present in a loaded auth file;
- values of environment variables named by a loaded provider’s `env_key` or `env_http_headers`;
- `experimental_bearer_token`;
- command-backed auth output, if encountered before the configuration is rejected;
- authorization/cookie-like static header values;
- provider `query_params` values;
- the unredacted explicit URL and fallback `base_url`, including their retained paths;
- every loaded field/value from the active fallback provider record, including `name`, `base_url`, `wire_api`, `env_key`, setup instructions, headers, query parameters, auth configuration, retry/time-out settings, and transport capability flags.

The implementation must then:

- keep the selected bearer credential in process memory only and send it only in the authorization header;
- never print, serialize, cache, snapshot-test, or include any registered secret/provider value in an error;
- never include auth-file contents or provider configuration in prompts;
- redact authorization headers, loaded secret values, endpoint paths, provider IDs when sensitive, environment-variable values, headers, and query parameters from HTTP diagnostics;
- omit full endpoint/provider configuration from public provenance; public output contains only the model identifier and a non-sensitive credential-mode label (`explicit` or `codex-fallback`);
- reject an explicit auth file located under `apps/story-explorer/public`, `dist`, generated download directories, or any Git-tracked path;
- require explicit auth files, Codex auth files, `.story-cache`, `.story-work`, raw responses, and local logs to be outside public assets and ignored where repository-local;
- run an exact-value canary scan and a general secret-pattern scan over logs intended for retention, cache metadata, staged public assets, the serialized final attestation, and `dist`;
- fail if any registered value, auth property value, authorization header, provider field/value, credential pattern, or fallback-provider configuration detail appears in public output;
- avoid `VITE_*` generation variables, since they are bundled into browser code.

The resolver must register sensitive values before raising partial/conflict errors, so rejected configurations receive the same redaction guarantees as successful configurations.

### 10.3 Remote proxy boundary

Loopback endpoints may use HTTP or HTTPS. A non-loopback endpoint is rejected unless the same noninteractive invocation contains `--allow-remote-proxy`; with the flag, the endpoint must still:

- use `https`;
- contain no user information;
- contain no query string;
- contain no fragment;
- preserve its configured base path when the relative `responses` endpoint is appended;
- use the Responses wire protocol.

The flag authorizes only the current process. It does not bypass credential-pair validation, TLS, URL-shape checks, redaction, or secret scanning.

### 10.4 Browser and CI boundary

The browser bundle contains no model SDK, API client, endpoint, auth loader, provider loader, or generation prompt. GitHub Actions runs validation against committed/generated public artifacts and builds the site; it does not receive `KEY` or `OPENAI_API_KEY`, read either auth source, inspect local Codex provider configuration, or call cliproxy.

Source quest text is treated as untrusted data. It is JSON-encoded in prompts and rendered as text in React; no raw HTML from source or model output is injected into the DOM.

## 11. One-run automatic mode

The supported local happy path is one command, conceptually:

```powershell
npm run story:auto -- `
  --input D:\data\quest-export.json `
  --auth-file C:\Users\ADMIN\.config\lostark-story\auth.json
```

When explicit mode is omitted entirely, the same command resolves the active Codex provider/auth fallback. A remote endpoint requires the noninteractive opt-in on that invocation:

```powershell
npm run story:auto -- `
  --input D:\data\quest-export.json `
  --allow-remote-proxy
```

`story:auto` performs:

1. dependency/configuration preflight;
2. deterministic credential/provider resolution and URL/wire-protocol validation;
3. source schema and exact-count checks;
4. evidence normalization and cache-key calculation;
5. pilot generation for `4+19`;
6. pilot repair retries and complete validation;
7. generation of the remaining 21 storylines;
8. corpus-level reconciliation and repair;
9. all content validators and the candidate content gate;
10. JSON, Markdown, search-index, evidence-shard, manifest, and candidate audit export to staging with `publishable: false`;
11. freeze and digest the candidate;
12. unit and component tests;
13. Vite production build from the frozen candidate;
14. end-to-end tests against that production preview while it remains in candidate state;
15. main secret scan of retained logs, cache metadata, staged public assets, and `dist`;
16. in-memory final release attestation with `publishable: true`;
17. exact-byte attestation self-scan and unchanged persistence;
18. digest verification and atomic promotion of generated story data.

The command is non-interactive by default, prints progress without source dialogue or secrets, resumes from the incremental cache, and exits nonzero on any failure. Useful narrower modes are permitted:

- `--pilot-only` for development;
- `--validate-only` for existing artifacts;
- `--no-cache` for clean diagnostics;
- `--storyline 4+19` for targeted regeneration.
- `--allow-remote-proxy` to authorize a validated HTTPS non-loopback endpoint for that run only.

None of these modes may mark partial output publishable. `--pilot-only`, `--storyline`, and candidate-only validation never emit a final release attestation.

## 12. Testing strategy

### 12.1 Unit tests

Generation-tool unit tests cover:

- selection of exactly inferred main quests;
- complete-combination grouping and stable keys;
- pilot count enforcement;
- evidence normalization and stable evidence IDs;
- duplicate preservation and disposition accounting;
- provenance alignment;
- citation rendering data;
- adaptation rules;
- character confidence thresholds and unknown fallback;
- explicit-pair precedence over Codex fallback;
- partial and conflicting credential/provider configurations failing before network access;
- active-provider `base_url`, `OPENAI_API_KEY`, and effective Responses `wire_api` resolution;
- loopback HTTP allowance versus remote HTTPS plus `--allow-remote-proxy`;
- rejection of URL user information, query strings, fragments, and base-path loss;
- cache-key invalidation;
- retry limits;
- candidate freeze/digest behavior, final attestation, and atomic promotion;
- redaction and forbidden-output scanning for every loaded auth value, provider field, header, query parameter, endpoint path, and environment-derived secret;
- Markdown/JSON export parity.

Frontend unit tests cover:

- route parsing;
- search-index result mapping;
- citation chip labels and targets;
- audit metric calculations;
- responsive state helpers.

### 12.2 Component tests

React Testing Library tests cover:

- left navigation storyline and quest selection;
- screenplay rendering for every block type;
- hover/focus citation previews;
- click-to-open evidence navigation;
- evidence highlighting and return-to-block behavior;
- adaptation badge details;
- inferred and unknown character labels;
- evidence drawer behavior at tablet/mobile sizes;
- Markdown/JSON download links;
- audit status and per-storyline drill-down;
- keyboard and focus management.

### 12.3 Validator fixtures

Each publish invariant has a fixture that proves the validator fails:

- invalid quest/evidence/block reference;
- uncited action/dialogue/fact;
- creative rewrite labeled normalized;
- evidence item with no disposition;
- appendix disposition without a reason;
- quest with no scene;
- inferred character without evidence/confidence/marker;
- low-confidence named character instead of `未知角色`;
- wrong storyline combination;
- 21 or 23 storylines;
- pilot with a count other than 16;
- explicit `API_URL` without explicit `KEY`, or explicit `KEY` without `API_URL`;
- fallback `base_url` without auth `OPENAI_API_KEY`, or the inverse;
- conflicting fallback auth mechanisms or a non-Responses `wire_api`;
- remote HTTP, missing `--allow-remote-proxy`, user information, query, fragment, or dropped base path;
- canary leakage from `KEY`, `OPENAI_API_KEY`, extra auth properties, `env_key`/`env_http_headers`, static headers, query parameters, command auth output, bearer tokens, endpoint paths, or authorization headers;
- candidate report incorrectly setting `publishable: true`;
- final attestation created before tests, build, end-to-end checks, or secret scan;
- final attestation whose candidate, audit, or build digest does not match.

Passing fixtures include legitimate duplicates, multi-quest blocks, adapted connective scenes, unknown speakers, and appendix-only UI evidence.

### 12.4 End-to-end tests

Playwright tests run against the production build and verify:

- all 22 storyline routes load;
- the manifest reports 631 covered quests;
- navigation from the left rail opens the selected storyline and quest;
- search opens a screenplay result and an appendix result;
- `[Q<id>]` hover/focus shows evidence and click opens the correct panel row;
- direct evidence URLs restore state;
- mobile navigation and evidence drawers work;
- every storyline exposes valid Markdown and JSON downloads;
- before final attestation, the audit page reports a passing candidate but not publishable;
- after injecting a valid matching final attestation fixture, the audit page reports publishable with all required error counters at zero;
- no browser request targets cliproxy or a non-static API.

### 12.5 Production build and GitHub Pages

The GitHub Pages workflow:

1. checks out the repository;
2. installs pinned Node dependencies with a lockfile;
3. copies story assets into an isolated candidate staging set, removes any prior release attestation, validates schemas, and reruns the candidate content gate, which must leave `publishable: false`;
4. freezes and digests the candidate;
5. runs unit and component tests;
6. builds the Vite site with the repository base path;
7. runs end-to-end smoke tests against the candidate-state built site;
8. scans retained logs, candidate assets, and `dist` for every registered secret/provider canary and forbidden private file;
9. constructs the CI release attestation in memory with `publishable: true` only after all prior steps pass and referenced digests match;
10. scans the exact serialized attestation bytes, then writes them unchanged into `dist`;
11. uploads and deploys `dist` only after final-attestation and digest verification.

The workflow never generates story content or loads local model credentials/provider configuration. If committed story artifacts are stale relative to the recorded source/prompt/schema digests, validation fails and deployment stops. CI may replace a prior local release attestation with its own attestation for the exact CI build; it may not modify candidate story content after the candidate digest is frozen.

## 13. Error handling and observability

- Errors identify the stage, storyline, quest, block, or evidence item without dumping full private prompts.
- Progress logs report counts such as `quest drafts 118/631` and `storylines validated 7/22`.
- A machine-readable private run report records timings, cache hits, attempts, and validator outcomes.
- Public audit output contains corpus-level provenance and validation results but excludes raw model requests/responses, endpoint details, local paths, and credentials.
- Cancellation leaves cache entries valid only for fully completed units and does not promote staging output.
- Network/model failures use bounded retries only within the declared attempt budget; there is no infinite loop.

## 14. Acceptance criteria

The design is complete when an implementation can demonstrate all of the following:

1. The canonical input contains exactly 631 inferred main quests.
2. Full sorted `mainGroupIds` combinations produce exactly 22 storyline pages.
3. The `4+19` pilot contains exactly 16 quests and passes before full generation starts.
4. Every quest appears in at least one scene.
5. Every normalized story node, dialogue, choice, visual, result, failure, and other retained source row has exactly one valid screenplay or appendix disposition.
6. Every substantive screenplay block, including action, dialogue, and fact blocks, displays clickable `[Q<id>]` references.
7. Hover/focus previews and click navigation reach the exact supporting evidence.
8. Every creative adaptation is visibly marked and explained.
9. Character identities are known, visibly inferred with confidence/evidence, or exactly `未知角色`.
10. Invalid-reference, uncited-content, unmarked-adaptation, omitted-evidence, and invalid-character-inference counts are all zero.
11. Quest coverage, storyline coverage, and evidence disposition coverage are all 100%.
12. The desktop UI has left navigation, full Chinese screenplay center, and right evidence panel; tablet/mobile use accessible drawers without losing reading position.
13. Search covers screenplay, quest/evidence text, speakers, adaptations, and appendix entries.
14. Each storyline and the complete corpus have audited Markdown and JSON downloads.
15. The audit UI reports pilot, coverage, adaptation, character, and error metrics.
16. Incremental cache reuse and targeted invalidation work without accepting stale artifacts.
17. Repair retries are bounded and failure leaves last-known-good public assets unchanged.
18. The one-run automatic mode completes pilot, all 22 pages, candidate validation, tests, exports, production build, end-to-end checks, secret scan, final attestation, and atomic promotion without interactive steps.
19. Credential resolution first accepts only a complete explicit `API_URL` plus explicit auth-file `KEY`; only when neither is supplied does it use the active Codex provider `base_url` plus auth `OPENAI_API_KEY`.
20. Partial explicit/fallback pairs, mixed-source pairs, conflicting effective values, and conflicting provider auth mechanisms fail before any network request.
21. `gpt-5.6-sol` uses only the Responses wire protocol. Non-loopback access requires the same invocation to include `--allow-remote-proxy`, uses HTTPS, rejects user information/query/fragment, and preserves the configured base path.
22. No loaded credential, extra auth property, fallback provider field/value, endpoint path, header, query parameter, private prompt/response, or generation cache value appears in public assets, browser code, retained logs, diagnostics, attestation, or `dist`.
23. Unit, component, validator-fixture, end-to-end, and GitHub Pages production-build checks pass.
24. Passing content validation creates only a frozen candidate with `candidateContentPassed: true` and `publishable: false`.
25. `publishable: true` appears only in a final attestation created after tests, production build, end-to-end checks, and secret scan pass against matching immutable digests; atomic promotion/deployment occurs only after that attestation verifies, with no force bypass.

## 15. Requirement self-review

| Requirement | Design coverage |
| --- | --- |
| Vite + React + TypeScript + shadcn/ui static site | Sections 1, 5, 9, 12 |
| 631 inferred main quests | Sections 1, 4, 8, 14 |
| Complete arc combinations into 22 pages | Sections 4.3, 8.1, 14 |
| Left nav, Chinese screenplay, right evidence panel/drawer | Sections 9.1–9.3, 9.6 |
| Deterministic explicit cliproxy pair and active Codex provider/auth fallback | Sections 7.3, 10.1, 11, 14 |
| Noninteractive remote proxy opt-in, HTTPS/URL validation, base-path preservation, Responses protocol | Sections 7.3, 10.3, 11, 12, 14 |
| Zero leakage for all loaded secrets and fallback provider fields | Sections 10.2, 10.4, 11, 12, 14 |
| Explicitly marked adaptations | Sections 6.3, 8.4, 9.3 |
| Character confidence and unknown fallback | Sections 6.4, 8.6, 9.3 |
| At least one scene per quest | Sections 6.5, 7.2, 8.1 |
| Every story node/dialogue/choice/visual/result mapped | Sections 6.1, 6.6, 8.5 |
| Clickable `[Q<id>]` on action/dialogue/fact blocks | Sections 6.5, 8.2–8.3, 9.2 |
| Invalid-ref, uncited, adaptation, omission, character validators | Section 8 |
| Publish at 100% coverage and zero omissions | Sections 8.7, 14 |
| Pilot `4+19`, 16 quests, then all 22 | Sections 4.4, 7.1, 11 |
| Search and responsive layout | Sections 9.5–9.6 |
| Markdown/JSON downloads | Sections 7.6, 9.8 |
| Audit UI | Section 9.9 |
| Incremental cache and repair retries | Sections 7.4–7.5 |
| Unit/component/e2e tests | Section 12 |
| GitHub Pages build | Sections 5.2, 12.5 |
| Preserve unrelated dirty changes; no commit/push | Delivery constraint for this documentation task; implementation workflow must continue to respect repository instructions |
| One-run auto mode | Section 11 |
| Candidate content gate followed by final publish attestation and atomic promotion | Sections 6.8, 7.7, 8.7, 11, 12.5, 14 |

Self-review found no placeholders, deferred decisions, or contradictions. Credential precedence is deterministic and fail-closed; remote access has an exact noninteractive HTTPS/Responses contract; every loaded auth/provider value is covered by redaction and canary tests; and content qualification is separate from the post-test/build/scan final publication attestation. The source of truth, grouping rule, evidence accounting, adaptation policy, character fallback, release sequence, credential boundary, and test obligations are explicit and mechanically verifiable.
