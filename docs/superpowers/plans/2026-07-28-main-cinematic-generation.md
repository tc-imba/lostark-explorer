# Main Cinematic Generation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate audited movie-screenplay documents for all 22 main storylines, using quest and confirmed-cutscene evidence without gameplay instructions.

**Architecture:** Consume the enriched source from Plan 1, derive a deterministic narrative ledger, ask the model only for evidence-bound scene/shot assembly and constrained adaptations, then validate and export all 22 main documents. Keep generation contracts separate from side-story matching so main screenplay bytes are unaffected by later recommendation changes.

**Tech Stack:** Python 3.11, existing Responses client and digest cache, deterministic JSON/Markdown, `unittest`, existing StoryPipeline.

---

## Signed commit protocol

Before every commit, inspect the effective Git identity and signing key using
the exact commands in `AGENTS.md`, set `HOME` to `$env:USERPROFILE`, and confirm
the configured secret key is available. Stop if identity is wrong or ambiguous.
Use `git commit -S` and verify every commit with `git verify-commit HEAD`.

## File map

- Create `tools/story_generation/narrative_filter.py`: classify evidence as narrative, gameplay, duplicate, or reference-only.
- Create `tools/story_generation/main_contracts.py`: v2 main scene/shot validation.
- Create `tools/story_generation/main_prompts.py`: evidence-bound main assembly prompt and response validator.
- Create `tools/story_generation/main_screenplay.py`: deterministic main screenplay builder.
- Create `tools/story_generation/main_validation.py`: per-main-story and aggregate audits.
- Modify `tools/story_generation/corpus.py`: main corpus from enriched source and natural storyline sorting.
- Modify `tools/story_generation/pipeline.py`: add main-v2 stages and cache namespaces.
- Modify `tools/story_generation/export.py`: write `main/storylines` and main downloads.
- Modify `tools/story_generation/cli.py`: accept `--source` and main-specific invalidation.
- Modify `tools/story_generation/contracts.py`: mirror public main v2 contracts.
- Add focused tests under `tools/story_generation/tests/`.

### Task 1: Add natural storyline ordering and enriched main corpus loading

**Files:**
- Modify: `tools/story_generation/corpus.py`
- Modify: `tools/story_generation/tests/test_corpus.py`

- [ ] **Step 1: Write failing natural-sort and source-loader tests**

```python
def test_storyline_ids_use_integer_tuple_order():
    ids = ["10", "4+19", "2", "1", "20", "19+20", "19", "4"]
    assert sorted(ids, key=storyline_sort_key) == [
        "1", "2", "4", "4+19", "10", "19", "19+20", "20"
    ]


def test_main_corpus_reads_confirmed_cutscenes_from_enriched_source():
    corpus = build_main_corpus(enriched_source_fixture())
    q202001 = next(q for q in corpus["quests"] if q["questId"] == 202001)
    assert q202001["cutsceneIds"] == ["C1000104"]
```

- [ ] **Step 2: Run focused tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_corpus -v
```

Expected: FAIL because `storyline_sort_key` and `build_main_corpus` do not exist.

- [ ] **Step 3: Implement the main corpus API**

```python
def storyline_sort_key(storyline_id: str) -> tuple[int, ...]:
    parts = storyline_id.split("+")
    if not parts or any(not part.isdigit() for part in parts):
        raise CorpusError(f"invalid storyline ID: {storyline_id}")
    return tuple(int(part) for part in parts)


def build_main_corpus(source: dict[str, Any]) -> dict[str, Any]:
    # Select exactly isMainStoryInferred quests, preserve confirmed cutscene
    # IDs and typed relationships, build the existing 22 group combinations,
    # and sort definitions with storyline_sort_key.
```

Keep the verified `4+19` quest chain assertion and add exact count assertions
for 631 quests and 22 storylines.

- [ ] **Step 4: Run corpus tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_corpus -v
```

Expected: PASS.

- [ ] **Step 5: Commit main corpus support**

```powershell
git add tools/story_generation/corpus.py tools/story_generation/tests/test_corpus.py
git commit -S -m "feat: load naturally ordered cinematic main corpus"
git verify-commit HEAD
```

### Task 2: Classify gameplay and narrative evidence

**Files:**
- Create: `tools/story_generation/narrative_filter.py`
- Create: `tools/story_generation/tests/test_narrative_filter.py`

- [ ] **Step 1: Write failing classification tests**

```python
def test_ui_and_transport_objectives_are_gameplay_only():
    for text in (
        "通过位置查看按钮，确认任务执行位置后点击传送点移动",
        "按Z键使用特性技能",
        "道具等级达到635级",
    ):
        result = classify_evidence(evidence("storyNode", text))
        assert result.destination == "gameplay-only"


def test_plot_battle_result_becomes_narrative_candidate():
    result = classify_evidence(
        evidence("summary", "主角击退青爪团，并从库高身上取得命令书。")
    )
    assert result.destination == "narrative"
    assert result.narrative_role == "plot-action"
```

Include a mixed multiline summary test that keeps narrative lines and disposes
only UI lines.

- [ ] **Step 2: Run and verify failure**

```powershell
py -3 -m unittest tools.story_generation.tests.test_narrative_filter -v
```

Expected: FAIL because the module is missing.

- [ ] **Step 3: Implement deterministic filtering**

Define:

```python
@dataclass(frozen=True)
class EvidenceClassification:
    destination: Literal[
        "narrative", "gameplay-only", "reference-only", "duplicate"
    ]
    narrative_role: str | None
    retained_text_zh: str
    reason_zh: str


def classify_evidence(item: dict[str, Any]) -> EvidenceClassification:
    # Cutscene dialogue is narrative. Quest title is reference-only.
    # Duplicate rows are duplicate. Stage objectives are never automatically
    # narrative; only summaries/results/dialogue provide plot outcomes.
```

Reuse `clean_text()` but move all UI/mechanical patterns into named rule sets
with tests for each rule.

- [ ] **Step 4: Run classification tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_narrative_filter -v
```

Expected: PASS.

- [ ] **Step 5: Commit the classifier**

```powershell
git add tools/story_generation/narrative_filter.py tools/story_generation/tests/test_narrative_filter.py
git commit -S -m "feat: separate gameplay from narrative evidence"
git verify-commit HEAD
```

### Task 3: Define main screenplay v2 contracts

**Files:**
- Create: `tools/story_generation/main_contracts.py`
- Create: `tools/story_generation/tests/test_main_contracts.py`
- Modify: `tools/story_generation/contracts.py`

- [ ] **Step 1: Write failing scene/shot contract tests**

Require:

```python
shot = {
    "shotId": "shot-1-001",
    "sequence": 1,
    "characterAssessment": "identified",
    "characters": [character_fixture("艾伦", status="known")],
    "blocks": [block_fixture("dialogue")],
    "provenance": {
        "questEvidenceIds": ["Q202001:dialogue:0001"],
        "cutsceneEvidenceIds": ["C1000104:dialogue:0001"],
    },
}
assert validate_main_document(main_document_fixture(shots=[shot])) == []
```

Add failures for an empty provenance union, `inferred` confidence below 0.75,
`none-visible` with non-empty characters, and the displayed name `阿曼`.

- [ ] **Step 2: Run and verify failure**

```powershell
py -3 -m unittest tools.story_generation.tests.test_main_contracts -v
```

Expected: FAIL because v2 contract validation is absent.

- [ ] **Step 3: Implement exact public contracts**

Define validators for:

```python
MAIN_SCHEMA_VERSION = 2
CHARACTER_ASSESSMENTS = {"identified", "unknown", "none-visible"}
CHARACTER_STATUSES = {"known", "inferred", "unknown"}


def validate_main_document(
    document: dict[str, Any],
    *,
    evidence_index: dict[str, dict[str, Any]],
) -> list[str]:
    # Validate exact IDs, scene/shot sequence, source membership, character
    # thresholds, adaptation markers, and 100% disposition coverage.
```

Mirror the same fields in `tools/story_generation/contracts.py`.

- [ ] **Step 4: Run contract tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_main_contracts tools.story_generation.tests.test_contracts -v
```

Expected: PASS.

- [ ] **Step 5: Commit v2 contracts**

```powershell
git add tools/story_generation/main_contracts.py tools/story_generation/tests/test_main_contracts.py tools/story_generation/contracts.py
git commit -S -m "feat: define cinematic main screenplay contracts"
git verify-commit HEAD
```

### Task 4: Add the evidence-bound main assembly prompt

**Files:**
- Create: `tools/story_generation/main_prompts.py`
- Create: `tools/story_generation/tests/test_main_prompts.py`

- [ ] **Step 1: Write failing prompt and validator tests**

Require a response plan containing scene and shot membership only:

```python
response = {
    "titleZh": "钥之石板与边境灾祸",
    "synopsisFacts": [cited_fact()],
    "scenes": [{
        "sceneId": "scene-1-001",
        "headingZh": "外景 · 罗格希尔 · 黄昏",
        "evidenceIds": ["Q203003:summary:0001"],
        "shots": [{
            "shotId": "shot-1-001",
            "evidenceIds": [
                "Q203003:dialogue:0005",
                "C1000104:dialogue:0001",
            ],
            "characterProposals": [inferred_character_fixture(0.82)],
            "adaptation": {
                "kinds": ["compression"],
                "noteZh": "压缩普通任务对白，保留过场原文。",
            },
        }],
    }],
    "metadataAudit": audit_fixture(),
}
assert validate_main_assembly(response, source_fixture()) == []
```

Reject reordered cutscene dialogue, uncited facts, invented evidence IDs, and
character proposals with only one signal.

- [ ] **Step 2: Run the tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_main_prompts -v
```

Expected: FAIL because the prompt module is missing.

- [ ] **Step 3: Implement prompt and response validation**

Use:

```python
MAIN_PROMPT_VERSION = "main-cinematic-v1"
MAIN_POLICY_VERSION = "cinematic-policy-v1"


def build_main_prompt(storyline, quests, cutscenes) -> str:
    # Include only normalized evidence, typed order constraints, confirmed
    # cutscene ordering, CN character candidates, and the exact output schema.


def validate_main_assembly(value, source) -> list[str]:
    # Require exact evidence membership, all narrative evidence disposed,
    # cutscene dialogue order preserved, and audit digest equality.
```

- [ ] **Step 4: Run prompt tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_main_prompts -v
```

Expected: PASS.

- [ ] **Step 5: Commit main prompts**

```powershell
git add tools/story_generation/main_prompts.py tools/story_generation/tests/test_main_prompts.py
git commit -S -m "feat: add evidence-bound main screenplay assembly"
git verify-commit HEAD
```

### Task 5: Build deterministic main screenplay documents

**Files:**
- Create: `tools/story_generation/main_screenplay.py`
- Create: `tools/story_generation/tests/test_main_screenplay.py`

- [ ] **Step 1: Write failing builder tests**

```python
document = build_main_document(
    storyline=storyline_fixture("1"),
    quests=quest_fixtures(),
    cutscenes=cutscene_fixtures(),
    assembly=assembly_fixture(),
)
assert len(document["scenes"]) < len(document["questIds"])
assert document["scenes"][0]["shots"][0]["characters"][0]["displayName"] == "艾伦"
assert all(
    "点击" not in block["textZh"]
    for scene in document["scenes"]
    for shot in scene["shots"]
    for block in shot["blocks"]
)
```

Assert cutscene dialogue is verbatim after markup normalization, while quest
dialogue compression is `adapted` with evidence IDs.

- [ ] **Step 2: Run and verify failure**

```powershell
py -3 -m unittest tools.story_generation.tests.test_main_screenplay -v
```

Expected: FAIL because the builder is missing.

- [ ] **Step 3: Implement the builder**

```python
def build_main_document(
    storyline: dict[str, Any],
    quests: list[dict[str, Any]],
    cutscenes: list[dict[str, Any]],
    assembly: dict[str, Any],
) -> dict[str, Any]:
    # Classify every evidence item, instantiate scene/shot plans, preserve
    # cutscene dialogue, render adapted quest blocks, resolve characters, and
    # create exactly one disposition per source item.
```

Use stable scene and shot IDs from the validated assembly; do not derive IDs
from array positions after construction.

- [ ] **Step 4: Run builder and validator tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_main_screenplay tools.story_generation.tests.test_main_contracts -v
```

Expected: PASS.

- [ ] **Step 5: Commit the builder**

```powershell
git add tools/story_generation/main_screenplay.py tools/story_generation/tests/test_main_screenplay.py
git commit -S -m "feat: build cinematic main screenplay documents"
git verify-commit HEAD
```

### Task 6: Add per-story and aggregate main audits

**Files:**
- Create: `tools/story_generation/main_validation.py`
- Create: `tools/story_generation/tests/test_main_validation.py`

- [ ] **Step 1: Write failing audit tests**

Assert the aggregate requires:

```python
report = validate_all_main(
    documents=documents_fixture(count=22),
    corpus=main_corpus_fixture(quests=631),
)
assert report["coverage"]["mainQuests"] == "631 / 631"
assert report["coverage"]["mainStorylines"] == "22 / 22"
assert report["candidateContentPassed"] is True
```

Add failures for gameplay phrases, a missing shot source, an unconfirmed
cutscene in screenplay, and a bad CN name.

- [ ] **Step 2: Run and verify failure**

```powershell
py -3 -m unittest tools.story_generation.tests.test_main_validation -v
```

Expected: FAIL because the validator is missing.

- [ ] **Step 3: Implement exact audits**

```python
def validate_main_story(document, source_index) -> dict[str, Any]:
    # Return coverage plus structured issues with storylineId, sceneId,
    # shotId, evidenceId, and error code.


def validate_all_main(documents, corpus) -> dict[str, Any]:
    # Require 22 naturally sorted definitions, 631 unique main quests,
    # every narrative source disposed, and zero blocking issues.
```

- [ ] **Step 4: Run audit tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_main_validation -v
```

Expected: PASS.

- [ ] **Step 5: Commit main audits**

```powershell
git add tools/story_generation/main_validation.py tools/story_generation/tests/test_main_validation.py
git commit -S -m "feat: audit all cinematic main storylines"
git verify-commit HEAD
```

### Task 7: Integrate main v2 into CLI, cache, pipeline, and exports

**Files:**
- Modify: `tools/story_generation/cli.py`
- Modify: `tools/story_generation/pipeline.py`
- Modify: `tools/story_generation/export.py`
- Modify: `tools/story_generation/tests/test_cli.py`
- Modify: `tools/story_generation/tests/test_pipeline.py`

- [ ] **Step 1: Write failing CLI and pipeline tests**

Require:

```python
args = _parser().parse_args([
    "generate-main",
    "--source", "story-sources.json",
    "--storyline", "1",
])
assert args.mode == "generate-main"

result = pipeline.run_main()
assert list(result["documents"]) == natural_storyline_ids()
assert result["audit"]["coverage"]["mainStorylines"] == "22 / 22"
```

Assert cache keys include `MAIN_PROMPT_VERSION`,
`MAIN_POLICY_VERSION`, and the enriched source digest.

- [ ] **Step 2: Run focused integration tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_cli tools.story_generation.tests.test_pipeline -v
```

Expected: FAIL because the new mode and source option do not exist.

- [ ] **Step 3: Implement main-v2 pipeline stages**

Add CLI modes:

```text
generate-main
validate-main
```

Add `--source`, retain `--storyline`, and support
`--invalidate main:<storylineId>`.

Export:

```text
story-data/main/storylines/<slug>.json
story-data/main/downloads/<slug>.json
story-data/main/downloads/<slug>.md
story-data/main/manifest.json
story-data/main/audit-report.json
story-data/downloads/all-main.json
story-data/downloads/all-main.md
```

Keep current v1 files untouched until the frontend migration plan switches
consumers.

- [ ] **Step 4: Run all generator tests**

```powershell
py -3 -m unittest discover -s tools/story_generation/tests -p "test_*.py" -v
```

Expected: PASS.

- [ ] **Step 5: Commit main integration**

```powershell
git add tools/story_generation/cli.py tools/story_generation/pipeline.py tools/story_generation/export.py tools/story_generation/tests/test_cli.py tools/story_generation/tests/test_pipeline.py
git commit -S -m "feat: integrate all-main cinematic generation"
git verify-commit HEAD
```

## Plan 2 completion gate

Run:

```powershell
npm run story:cli -- generate-main --source .story-work\story-sources.json --output .story-work\main-candidate
npm run story:cli -- validate-main --source .story-work\story-sources.json --output .story-work\main-candidate
py -3 -m unittest discover -s tools/story_generation/tests -p "test_*.py" -v
```

Required evidence:

- Exactly 22 naturally ordered main documents.
- Exactly 631 unique main quests.
- Every main document uses scenes containing shots.
- No stage objective is copied directly into screenplay action.
- Confirmed cutscene dialogue order is preserved.
- No unconfirmed cutscene enters screenplay.
- Every shot has source provenance and character analysis.
- `艾伦` is used wherever the CN catalog resolves that character.
- All main audit blocking issue counts are zero.
