# Full Corpus Audit and Release Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Provide one reproducible command that generates, validates, builds, tests, audits, and atomically publishes the complete 4,006-quest main/side Story Explorer.

**Architecture:** Compose Plans 1–4 as explicit cached stages, export one schema-v2 candidate tree, validate source and artifact digests, then build the frontend once and run production-artifact E2E. Publication remains fail-closed and atomically promotes public plus dist trees only after every gate succeeds.

**Tech Stack:** Python 3.11, Node/npm, Vite, Vitest, Playwright, GitHub Actions, existing digest/secret-scan/promotion utilities.

---

## Signed commit protocol

Before every commit, execute the identity and signing checks from `AGENTS.md`,
set `HOME=$env:USERPROFILE`, ensure the configured secret key is available,
commit with `-S`, and verify with `git verify-commit HEAD`. Never use an
unsigned fallback.

## File map

- Modify `package.json`: full source/generate/validate/auto commands.
- Modify `tools/story_generation/cli.py`: `auto-full` orchestration.
- Modify `tools/story_generation/pipeline.py`: stage composition, progress, retries, atomic promotion.
- Modify `tools/story_generation/export.py`: schema-v2 root manifest, aggregate downloads, digest projections, secret scanning.
- Modify `tools/story_generation/validation.py`: unified 4,006-task audit and release attestation.
- Modify `tools/story_generation/tests/test_pipeline.py`: all fail-closed and promotion cases.
- Modify `tools/story_generation/tests/test_validation.py`: full audit requirements.
- Modify `.github/workflows/story-explorer-pages.yml`: full candidate verification.
- Modify `apps/story-explorer/tests/e2e/assert-real-artifacts.mjs`: schema-v2 real artifact preflight.
- Modify `README.md`: exact end-to-end commands and counts.

### Task 1: Define the unified schema-v2 manifest and audit

**Files:**
- Modify: `tools/story_generation/contracts.py`
- Modify: `tools/story_generation/validation.py`
- Modify: `tools/story_generation/tests/test_validation.py`

- [ ] **Step 1: Write failing unified audit tests**

Require:

```python
report = build_full_audit(
    source=source_fixture(quests=4006, main=631, non_main=3375),
    main_audit=main_audit_fixture(storylines=22),
    side_audit=side_audit_fixture(classified=3375),
    cutscene_audit=cutscene_audit_fixture(),
    frontend_contract=frontend_contract_fixture(),
)
assert report["coverage"] == {
    "quests": "4006 / 4006",
    "mainQuests": "631 / 631",
    "mainStorylines": "22 / 22",
    "classifiedNonMainQuests": "3375 / 3375",
    "narrativeSideSummaries": "all / all",
    "sideScreenplays": "all / all",
}
assert report["candidateContentPassed"] is True
```

Fail on any unclassified quest, narrative side without screenplay, source
without disposition, default match without evidence, or side text injected
into main document provenance.

- [ ] **Step 2: Run and verify failure**

```powershell
py -3 -m unittest tools.story_generation.tests.test_validation -v
```

Expected: FAIL because the full audit does not exist.

- [ ] **Step 3: Implement exact aggregate contracts**

Add:

```python
FULL_SCHEMA_VERSION = 2


def build_full_audit(
    source,
    main_audit,
    side_audit,
    cutscene_audit,
    frontend_contract,
) -> dict[str, Any]:
    # Merge structured issues, verify exact current-snapshot counts, require
    # all independent gates, and set publishable=False for candidate output.
```

Define a v2 manifest containing main/side manifest paths, cutscene/match roots,
search/audit/download paths, counts, and source digest.

- [ ] **Step 4: Run validation tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_validation tools.story_generation.tests.test_contracts -v
```

Expected: PASS.

- [ ] **Step 5: Commit unified audit**

```powershell
git add tools/story_generation/contracts.py tools/story_generation/validation.py tools/story_generation/tests/test_validation.py
git commit -S -m "feat: define full corpus audit gate"
git verify-commit HEAD
```

### Task 2: Export one complete schema-v2 candidate tree

**Files:**
- Modify: `tools/story_generation/export.py`
- Modify: `tools/story_generation/tests/test_pipeline.py`

- [ ] **Step 1: Write failing candidate-tree tests**

Assert exact root files and counts:

```python
manifest = export_full_candidate(
    root,
    source=source_fixture(),
    main_documents=main_documents_fixture(22),
    side_documents=side_documents_fixture(),
    quest_summaries=summary_fixture(),
    cutscenes=cutscene_fixture(),
    matches=match_fixture(),
    audit=full_audit_fixture(),
)
assert manifest["schemaVersion"] == 2
assert (root / "main" / "manifest.json").is_file()
assert (root / "side" / "manifest.json").is_file()
assert (root / "downloads" / "all-side-screenplays.json").is_file()
```

Assert no private enriched source, prompt, raw response, API endpoint, or
credential value is copied.

- [ ] **Step 2: Run and verify failure**

```powershell
py -3 -m unittest tools.story_generation.tests.test_pipeline.FullExportTests -v
```

Expected: FAIL because `export_full_candidate` is missing.

- [ ] **Step 3: Implement full candidate export**

```python
def export_full_candidate(
    root,
    *,
    source,
    main_documents,
    side_documents,
    quest_summaries,
    cutscenes,
    matches,
    audit,
) -> dict[str, Any]:
    # Write the exact design tree, public projections only, search index,
    # aggregate downloads, main/side manifests, and root manifest.
```

Public quest shards may retain `soundEvent`; they must never retain local file
system paths or raw binary offsets unless the value is explicitly part of a
public source reference.

- [ ] **Step 4: Run export tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_pipeline.FullExportTests -v
```

Expected: PASS.

- [ ] **Step 5: Commit candidate export**

```powershell
git add tools/story_generation/export.py tools/story_generation/tests/test_pipeline.py
git commit -S -m "feat: export complete story corpus artifacts"
git verify-commit HEAD
```

### Task 3: Fix registered-secret scanning without weakening detection

**Files:**
- Modify: `tools/story_generation/client.py`
- Modify: `tools/story_generation/cli.py`
- Modify: `tools/story_generation/pipeline.py`
- Modify: `tools/story_generation/export.py`
- Modify: `tools/story_generation/tests/test_client.py`
- Modify: `tools/story_generation/tests/test_pipeline.py`

- [ ] **Step 1: Reproduce the current audit false positive**

Write a regression proving the redaction registry contains endpoint fragments
that may legitimately appear in public diagnostics, while only bearer tokens
belong in exact secret scanning:

```python
config = explicit_config_fixture(
    endpoint="https://proxy.example/v1/responses",
    token="super-secret-token-123456",
)
assert "proxy.example" in config.sensitive_values
assert config.secret_values == ("super-secret-token-123456",)

scan_for_secrets([root], registered_values=config.secret_values)
```

Put `proxy.example` in `audit-report.json` and assert scanning passes. Put the
token in the same file and assert scanning fails.

- [ ] **Step 2: Run and confirm the regression fails**

```powershell
py -3 -m unittest tools.story_generation.tests.test_pipeline.SecretScanTests -v
```

Expected: FAIL because `ClientConfig` has no `secret_values`, or because the
pipeline still passes every redaction value to the public secret scan.

- [ ] **Step 3: Separate redaction values from exact secret values**

Extend the client contract:

```python
@dataclass(frozen=True)
class ClientConfig:
    endpoint_url: str = field(repr=False)
    bearer_token: str = field(repr=False)
    mode: str
    wire_api: str
    redactor: Redactor = field(repr=False, compare=False)
    sensitive_values: tuple[str, ...] = field(repr=False, compare=False)
    secret_values: tuple[str, ...] = field(repr=False, compare=False)
```

Every configuration mode sets `secret_values=(bearer_token,)`.
`sensitive_values` remains the broader redaction set. Pass
`secret_values` to `scan_for_secrets` and retain `sensitive_values` only for
error/log redaction. Do not add entropy or length heuristics.

- [ ] **Step 4: Run secret-scan tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_pipeline.SecretScanTests -v
```

Expected: PASS.

- [ ] **Step 5: Commit the regression fix**

```powershell
git add tools/story_generation/client.py tools/story_generation/cli.py tools/story_generation/pipeline.py tools/story_generation/export.py tools/story_generation/tests/test_client.py tools/story_generation/tests/test_pipeline.py
git commit -S -m "fix: avoid short-value secret scan collisions"
git verify-commit HEAD
```

### Task 4: Compose one full cached pipeline and CLI command

**Files:**
- Modify: `tools/story_generation/cli.py`
- Modify: `tools/story_generation/pipeline.py`
- Modify: `tools/story_generation/tests/test_cli.py`
- Modify: `tools/story_generation/tests/test_pipeline.py`
- Modify: `package.json`

- [ ] **Step 1: Write failing orchestration tests**

Require stage order:

```python
assert FullStoryPipeline.STAGES == (
    "source",
    "cutscenes",
    "main",
    "side-classification",
    "side-summaries",
    "side-screenplays",
    "matching",
    "export",
    "candidate-audit",
    "frontend-tests",
    "promotion",
)
```

Assert a failed side screenplay prevents export/promotion but retains successful
source, main, and summary caches.

- [ ] **Step 2: Run and verify failure**

```powershell
py -3 -m unittest tools.story_generation.tests.test_cli tools.story_generation.tests.test_pipeline.FullPipelineTests -v
```

Expected: FAIL because `auto-full` orchestration is missing.

- [ ] **Step 3: Implement CLI and stage composition**

Add modes:

```text
source
generate-full
validate-full
auto-full
```

`source` delegates to `enrich_story_sources()` and requires `--input`,
`--efgame`, and `--source-output`.

Add package scripts:

```json
{
  "story:source": "npm run story:cli -- source",
  "story:full": "npm run story:cli -- generate-full",
  "story:validate-full": "npm run story:cli -- validate-full",
  "story:auto-full": "npm run story:cli -- auto-full"
}
```

`auto-full` accepts `--input`, `--efgame`, `--output`, `--work-dir`,
`--cache-dir`, existing auth/provider options, and targeted invalidations.
Print progress counters for all 4,006 tasks and every generated story.

- [ ] **Step 4: Run orchestration tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_cli tools.story_generation.tests.test_pipeline.FullPipelineTests -v
```

Expected: PASS.

- [ ] **Step 5: Commit full orchestration**

```powershell
git add tools/story_generation/cli.py tools/story_generation/pipeline.py tools/story_generation/tests/test_cli.py tools/story_generation/tests/test_pipeline.py package.json
git commit -S -m "feat: orchestrate full story corpus generation"
git verify-commit HEAD
```

### Task 5: Add build, E2E, digest, and atomic promotion gates

**Files:**
- Modify: `tools/story_generation/pipeline.py`
- Modify: `tools/story_generation/export.py`
- Modify: `tools/story_generation/tests/test_pipeline.py`

- [ ] **Step 1: Write failing release-gate tests**

Require:

1. candidate audit passes before frontend build;
2. build runs once against staging public data;
3. production E2E runs against that exact dist;
4. candidate and production digests are bound into attestation;
5. public/dist promotion is one rollback-safe operation.

Test a failing E2E rollback leaves old public and dist trees byte-identical.

- [ ] **Step 2: Run and verify failure**

```powershell
py -3 -m unittest tools.story_generation.tests.test_pipeline.FullReleaseTests -v
```

Expected: FAIL on missing schema-v2 gates.

- [ ] **Step 3: Implement full release sequence**

Use the existing repository lock and `atomic_promote_many`. Build commands:

```powershell
npm --prefix apps/story-explorer test -- --run
npm --prefix apps/story-explorer run build
npm --prefix apps/story-explorer run test:e2e
```

Generate `release-attestation.json` only after all checks. The attestation must
contain exact candidate, audit, and production digests and `publishable: true`.

- [ ] **Step 4: Run release tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_pipeline.FullReleaseTests -v
```

Expected: PASS.

- [ ] **Step 5: Commit release gates**

```powershell
git add tools/story_generation/pipeline.py tools/story_generation/export.py tools/story_generation/tests/test_pipeline.py
git commit -S -m "feat: gate and atomically publish full corpus"
git verify-commit HEAD
```

### Task 6: Update CI for the real full corpus

**Files:**
- Modify: `.github/workflows/story-explorer-pages.yml`
- Modify: `apps/story-explorer/tests/e2e/assert-real-artifacts.mjs`
- Modify: `apps/story-explorer/src/__tests__/real-artifact-preflight.test.ts`
- Modify: `apps/story-explorer/src/__tests__/tooling-contract.test.ts`

- [ ] **Step 1: Write failing workflow contract tests**

Require the workflow/preflight to assert:

```text
schemaVersion = 2
source quest count = 4006
main quest count = 631
main storyline count = 22
non-main classified count = 3375
all narrative side summaries present
all side screenplay manifests resolve
all default matches have evidence
```

The workflow must still remove any committed release attestation before
candidate validation and create a new one only after real build/E2E.

- [ ] **Step 2: Run and verify failure**

```powershell
npm --prefix apps/story-explorer test -- --run src/__tests__/real-artifact-preflight.test.ts src/__tests__/tooling-contract.test.ts
```

Expected: FAIL because tests expect v1/631-only artifacts.

- [ ] **Step 3: Implement schema-v2 CI checks**

Update the workflow Python/Node checks to enumerate every main and side file,
verify digest-bound manifests, then build and test the project-base site.

- [ ] **Step 4: Run tooling tests**

```powershell
npm --prefix apps/story-explorer test -- --run src/__tests__/real-artifact-preflight.test.ts src/__tests__/tooling-contract.test.ts
```

Expected: PASS.

- [ ] **Step 5: Commit CI migration**

```powershell
git add .github/workflows/story-explorer-pages.yml apps/story-explorer/tests/e2e/assert-real-artifacts.mjs apps/story-explorer/src/__tests__/real-artifact-preflight.test.ts apps/story-explorer/src/__tests__/tooling-contract.test.ts
git commit -S -m "ci: validate full main and side story corpus"
git verify-commit HEAD
```

### Task 7: Document and execute the real full-data run

**Files:**
- Modify: `README.md`
- Generated: `apps/story-explorer/public/story-data/**`
- Generated: `apps/story-explorer/dist/**`

- [ ] **Step 1: Add exact full-run documentation**

Document:

```powershell
npm run story:auto-full -- `
  --input C:\Users\ADMIN\AppData\Local\Temp\claude-agent-tmp\lostark-quests-verified.json `
  --efgame D:\lostark-extracted\EFGame `
  --output apps\story-explorer\public\story-data `
  --work-dir .story-work `
  --cache-dir .story-cache
```

Include targeted resume/invalidation commands and expected current-snapshot
counts.

- [ ] **Step 2: Run all local tests before generation**

```powershell
dotnet test LostArk.Archive.sln -c Release
py -3 -m unittest discover -s scripts/story_data -p "test_*.py" -v
py -3 -m unittest discover -s tools/story_generation/tests -p "test_*.py" -v
npm --prefix apps/story-explorer run typecheck
npm --prefix apps/story-explorer test -- --run
```

Expected: all PASS.

- [ ] **Step 3: Run the full generation to completion**

Run the documented `story:auto-full` command. If a transient model/network
failure occurs, rerun the identical command so validated caches resume work.
Do not weaken validation or inject trusted outputs.

Expected final console summary:

```text
quests=4006/4006
main=631/631
storylines=22/22
nonMainClassified=3375/3375
candidate=true
promoted=true
```

- [ ] **Step 4: Verify real production artifacts**

```powershell
npm --prefix apps/story-explorer run build
npm --prefix apps/story-explorer run test:e2e
py -3 -m tools.story_generation.cli validate-full --source .story-work\story-sources.json --output apps\story-explorer\public\story-data
git diff --check
```

Expected: all PASS and audit `candidateContentPassed=true`.

- [ ] **Step 5: Commit generated artifacts and docs**

Before committing, inspect effective identity/signing configuration and verify
the secret scan completed successfully.

```powershell
git add README.md apps/story-explorer/public/story-data
git commit -S -m "feat: publish full main and side story corpus"
git verify-commit HEAD
```

Do not commit `.story-work`, `.story-cache`, raw responses, credentials, or
local service logs.

## Plan 5 completion gate

Required evidence:

- `audit-report.json` proves all 4,006 tasks are classified/disposed.
- Main coverage is 631/631 across 22/22 screenplays.
- Every narrative side task has a summary.
- Every side story has a movie screenplay.
- Every default supplement recommendation has evidence and placement.
- Main document digests are unchanged by match generation.
- No gameplay instructions appear in main or side screenplay blocks.
- All parser, generator, frontend, build, E2E, secret-scan, digest, and
  promotion gates pass.
- Release attestation verifies the exact deployed candidate and production
  bytes.
