# Side Story Generation and Matching Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Classify all 3,375 non-main quests, summarize every narrative quest, build audited side-story chains and movie screenplays, then produce explainable supplement recommendations for main scenes without modifying main screenplay content.

**Architecture:** Use typed LOA conditions and alternates to construct authoritative side-story graphs, classify mixed content at row level, generate evidence-bound quest summaries and chain screenplays, and match side stories to immutable main documents. Matching outputs live in separate files and cache namespaces so recommendation changes cannot alter main screenplay bytes.

**Tech Stack:** Python 3.11, existing Responses client/cache, deterministic graph processing, `unittest`, enriched source from Plan 1, main documents from Plan 2.

---

## Signed commit protocol

Before every commit, run the identity/source checks from `AGENTS.md`, set
`HOME=$env:USERPROFILE`, confirm signing key
`C0EEFB67A412BC6A279118064A878EB21FDB9AF8` is available, commit with `-S`,
and verify with `git verify-commit HEAD`. Stop if the effective identity is
missing, ambiguous, or belongs to another user.

## File map

- Create `tools/story_generation/side_classification.py`: task and row classification.
- Create `tools/story_generation/side_graph.py`: authoritative chain, branch, alternate, and cycle modeling.
- Create `tools/story_generation/side_prompts.py`: quest summary and side screenplay prompts.
- Create `tools/story_generation/side_screenplay.py`: side document builder.
- Create `tools/story_generation/side_matching.py`: side-main structural and semantic matching.
- Create `tools/story_generation/side_validation.py`: all non-main coverage and match audits.
- Modify `tools/story_generation/contracts.py`: side and match public contracts.
- Modify `tools/story_generation/pipeline.py`: side stages and caches.
- Modify `tools/story_generation/export.py`: side, match, and summary artifacts.
- Modify `tools/story_generation/cli.py`: side generation/validation modes.
- Add focused tests under `tools/story_generation/tests/`.

### Task 1: Classify every non-main quest and evidence row

**Files:**
- Create: `tools/story_generation/side_classification.py`
- Create: `tools/story_generation/tests/test_side_classification.py`

- [ ] **Step 1: Write failing category and mixed-content tests**

```python
def test_repeatable_condition_does_not_hide_independent_story():
    quest = side_quest_fixture(
        title="每日洗衣工",
        start_conditions=["Cond_RepeatOnceADay"],
        summary="居民讲述战争后缺少衣物的生活。",
        dialogue=["我们只是想让孩子穿上干净的衣服。"],
    )
    result = classify_side_quest(quest)
    assert result.category == "narrative-world"
    assert result.repeatable is True


def test_pure_button_tutorial_is_gameplay_guide():
    result = classify_side_quest(
        side_quest_fixture(
            title="[指引]通过精炼锻炼装备！",
            summary="点击精炼按钮强化装备。",
            dialogue=[],
        )
    )
    assert result.category == "gameplay-guide"
```

Add fixtures for `narrative-character`, `narrative-journey`,
`narrative-affinity`, `narrative-class`, `narrative-event`, `system-only`,
`alternate`, and `unresolved`.

- [ ] **Step 2: Run and verify failure**

```powershell
py -3 -m unittest tools.story_generation.tests.test_side_classification -v
```

Expected: FAIL because the classifier is missing.

- [ ] **Step 3: Implement row-first classification**

Define:

```python
SIDE_CATEGORIES = {
    "narrative-world",
    "narrative-character",
    "narrative-journey",
    "narrative-affinity",
    "narrative-class",
    "narrative-event",
    "gameplay-guide",
    "repeatable",
    "system-only",
    "alternate",
    "unresolved",
}


def classify_side_quest(quest: dict[str, Any]) -> SideQuestClassification:
    # Classify every evidence row first. A repeatable or guide signal is an
    # attribute until the remaining narrative evidence is proven empty.
```

Require `reasonZh`, `evidenceIds`, `repeatable`, `historicalEvent`,
`classKeys`, and `confidence`.

- [ ] **Step 4: Run classification tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_side_classification -v
```

Expected: PASS.

- [ ] **Step 5: Commit side classification**

```powershell
git add tools/story_generation/side_classification.py tools/story_generation/tests/test_side_classification.py
git commit -S -m "feat: classify all non-main story quests"
git verify-commit HEAD
```

### Task 2: Build authoritative side-story graphs and variants

**Files:**
- Create: `tools/story_generation/side_graph.py`
- Create: `tools/story_generation/tests/test_side_graph.py`

- [ ] **Step 1: Write failing chain, branch, and alternate tests**

```python
graph = build_side_story_graph([
    quest(100, relationships=[rel("precede", 101)]),
    quest(101, relationships=[rel("choice-precede", 102)]),
    quest(102),
])
story = graph.stories[0]
assert story.root_quest_ids == [100]
assert story.ordered_quest_ids == [100, 101, 102]
assert story.branches[0].kind == "choice"


def test_untyped_reference_does_not_merge_stories():
    graph = build_side_story_graph([
        quest(200, untyped_refs=[300]),
        quest(300),
    ])
    assert len(graph.stories) == 2
```

Add tests for multi-root shared continuations, `QuestAlternate` class variants,
cycles, and a standalone narrative quest.

- [ ] **Step 2: Run and verify failure**

```powershell
py -3 -m unittest tools.story_generation.tests.test_side_graph -v
```

Expected: FAIL because graph construction is missing.

- [ ] **Step 3: Implement directed graph construction**

Expose:

```python
@dataclass(frozen=True)
class SideStoryDefinition:
    side_story_id: str
    root_quest_ids: list[int]
    ordered_quest_ids: list[int]
    branches: list[SideStoryBranch]
    class_variants: list[SideStoryVariant]
    ordering_basis: str
    warnings: list[str]


def build_side_story_graph(
    quests: list[dict[str, Any]],
    alternates: dict[int, list[int]],
) -> SideStoryGraph:
    # Create authoritative directed edges only from typed relationships.
    # Preserve SCC cycles as graph structures with warnings.
```

Use `S<rootQuestId>` IDs and deterministic suffixes from sorted branch metadata.

- [ ] **Step 4: Run graph tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_side_graph -v
```

Expected: PASS.

- [ ] **Step 5: Commit side graph construction**

```powershell
git add tools/story_generation/side_graph.py tools/story_generation/tests/test_side_graph.py
git commit -S -m "feat: construct authoritative side story graphs"
git verify-commit HEAD
```

### Task 3: Generate evidence-bound summaries for every narrative side quest

**Files:**
- Create: `tools/story_generation/side_prompts.py`
- Create: `tools/story_generation/tests/test_side_prompts.py`

- [ ] **Step 1: Write failing quest-summary prompt tests**

Require:

```python
summary = {
    "questId": 105103,
    "shortSummaryZh": "一名魔法师调查银色港湾的异常魔力。",
    "facts": [{
        "textZh": "调查与洛恒戴尔主线中的魔力异动有关。",
        "evidenceIds": ["Q105103:summary:0001"],
    }],
    "characters": [{
        "displayName": "未知角色",
        "status": "unknown",
        "confidence": 0,
        "evidenceIds": ["Q105103:dialogue:0001"],
        "rationaleZh": "来源未给出国服角色名。",
    }],
    "sourceDigest": "expected",
}
assert validate_side_quest_summary(summary, quest_fixture()) == []
```

Reject gameplay-only facts, uncited facts, and display names absent from the CN
catalog unless status is `unknown`.

- [ ] **Step 2: Run and verify failure**

```powershell
py -3 -m unittest tools.story_generation.tests.test_side_prompts -v
```

Expected: FAIL because the prompt module is missing.

- [ ] **Step 3: Implement summary prompts and validator**

Define:

```python
SIDE_SUMMARY_PROMPT_VERSION = "side-summary-v1"


def build_side_quest_summary_prompt(quest, character_catalog) -> str:
    # Request only short summary, cited facts, and evidence-bound characters.


def validate_side_quest_summary(value, quest) -> list[str]:
    # Require the exact quest ID, source digest, valid evidence membership,
    # and no gameplay-only evidence in facts.
```

- [ ] **Step 4: Run summary prompt tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_side_prompts -v
```

Expected: PASS.

- [ ] **Step 5: Commit side quest summaries**

```powershell
git add tools/story_generation/side_prompts.py tools/story_generation/tests/test_side_prompts.py
git commit -S -m "feat: summarize narrative side quests"
git verify-commit HEAD
```

### Task 4: Define and build side-story screenplay documents

**Files:**
- Modify: `tools/story_generation/side_prompts.py`
- Create: `tools/story_generation/side_screenplay.py`
- Create: `tools/story_generation/tests/test_side_screenplay.py`
- Modify: `tools/story_generation/contracts.py`

- [ ] **Step 1: Write failing single-quest and branched-story tests**

```python
document = build_side_document(
    definition=single_quest_story("S105103", 105103),
    quests=[quest_fixture(105103)],
    summaries={105103: summary_fixture()},
    cutscenes=[],
    assembly=side_assembly_fixture(),
)
assert document["shortSummaryZh"]
assert document["fullSummaryZh"]
assert document["scenes"][0]["shots"]
assert document["questIds"] == [105103]
```

For a class variant, assert `availability.classKeys` is populated and the
variant is not flattened into the default path.

- [ ] **Step 2: Run and verify failure**

```powershell
py -3 -m unittest tools.story_generation.tests.test_side_screenplay -v
```

Expected: FAIL because the builder is missing.

- [ ] **Step 3: Implement side assembly prompt and builder**

Extend `side_prompts.py` with:

```python
SIDE_SCREENPLAY_PROMPT_VERSION = "side-screenplay-v1"


def build_side_screenplay_prompt(definition, quests, summaries, cutscenes) -> str:
    # Request title, full cited summary, scene/shot assembly, chronology notes,
    # and character proposals. Preserve branch metadata.
```

Create:

```python
def build_side_document(
    definition,
    quests,
    summaries,
    cutscenes,
    assembly,
) -> dict[str, Any]:
    # Apply the same screenplay block, provenance, character, and gameplay
    # rules as main_screenplay.py, with side-specific availability metadata.
```

Mirror `SideStoryDocument`, `SideStoryDefinition`, and `SideAvailability` in
`contracts.py`.

- [ ] **Step 4: Run side screenplay tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_side_screenplay tools.story_generation.tests.test_contracts -v
```

Expected: PASS.

- [ ] **Step 5: Commit side screenplay generation**

```powershell
git add tools/story_generation/side_prompts.py tools/story_generation/side_screenplay.py tools/story_generation/tests/test_side_screenplay.py tools/story_generation/contracts.py
git commit -S -m "feat: generate side story movie screenplays"
git verify-commit HEAD
```

### Task 5: Produce explainable side-main supplement matches

**Files:**
- Create: `tools/story_generation/side_matching.py`
- Create: `tools/story_generation/tests/test_side_matching.py`

- [ ] **Step 1: Write failing match-level tests**

```python
match = match_side_story(
    side=side_story_fixture(
        quest_relationships=[typed_link(target_quest=105004)],
        characters=["艾伦"],
        zones=[10501],
    ),
    main_index=main_index_fixture(),
)
assert match.level == "confirmed"
assert match.target.storyline_id == "10"
assert match.placement in {"before", "during", "after"}
assert match.evidence_signals[0]["kind"] == "typed-quest-relation"
```

Add tests:

- two independent structural signals plus semantic support produce `high`;
- semantic similarity alone produces `thematic`;
- chronology conflict produces `rejected`;
- class-exclusive variants carry an availability warning.

- [ ] **Step 2: Run and verify failure**

```powershell
py -3 -m unittest tools.story_generation.tests.test_side_matching -v
```

Expected: FAIL because matching is missing.

- [ ] **Step 3: Implement staged matching**

Define:

```python
MATCH_LEVELS = {"confirmed", "high", "thematic", "rejected"}
SUPPLEMENT_TYPES = {
    "character-background",
    "worldbuilding",
    "foreshadowing",
    "concurrent-event",
    "aftermath",
    "resolution",
    "alternate-perspective",
}


def match_side_story(side, main_index) -> list[SideMainMatch]:
    # Stage 1: explicit typed relationship/trigger candidates.
    # Stage 2: zone, character, entity, and chronology signals.
    # Stage 3: evidence-bound semantic explanation.
    # Stage 4: reject time/choice/class conflicts.
```

Default recommendations are only `confirmed` and `high`. Main documents are
read-only inputs; write matches to separate objects.

- [ ] **Step 4: Run matching tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_side_matching -v
```

Expected: PASS.

- [ ] **Step 5: Commit matching**

```powershell
git add tools/story_generation/side_matching.py tools/story_generation/tests/test_side_matching.py
git commit -S -m "feat: match side screenplays to main scenes"
git verify-commit HEAD
```

### Task 6: Audit all 3,375 non-main quests and side stories

**Files:**
- Create: `tools/story_generation/side_validation.py`
- Create: `tools/story_generation/tests/test_side_validation.py`

- [ ] **Step 1: Write failing full-coverage audit tests**

```python
report = validate_all_side(
    source=source_fixture(non_main=3375),
    classifications=classification_fixture(count=3375),
    stories=side_story_documents_fixture(),
    matches=match_fixture(),
)
assert report["coverage"]["classifiedNonMainQuests"] == "3375 / 3375"
assert report["candidateContentPassed"] is True
```

Fail on a narrative quest without summary, a narrative task not assigned to a
story/variant/standalone, a side story without screenplay shots, and a default
match without structure evidence.

- [ ] **Step 2: Run and verify failure**

```powershell
py -3 -m unittest tools.story_generation.tests.test_side_validation -v
```

Expected: FAIL because side validation is missing.

- [ ] **Step 3: Implement exact side audits**

```python
def validate_all_side(
    source,
    classifications,
    summaries,
    stories,
    matches,
) -> dict[str, Any]:
    # Require one classification per non-main quest, one summary per
    # narrative quest, assignment coverage, screenplay/source coverage,
    # and explainable default matches.
```

Report category counts, unresolved counts, story/variant counts, match levels,
and structured issues.

- [ ] **Step 4: Run audit tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_side_validation -v
```

Expected: PASS.

- [ ] **Step 5: Commit side audits**

```powershell
git add tools/story_generation/side_validation.py tools/story_generation/tests/test_side_validation.py
git commit -S -m "feat: audit complete side story coverage"
git verify-commit HEAD
```

### Task 7: Integrate side generation, caches, CLI, and exports

**Files:**
- Modify: `tools/story_generation/cli.py`
- Modify: `tools/story_generation/pipeline.py`
- Modify: `tools/story_generation/export.py`
- Modify: `tools/story_generation/tests/test_cli.py`
- Modify: `tools/story_generation/tests/test_pipeline.py`

- [ ] **Step 1: Write failing CLI and artifact tests**

Require:

```python
args = _parser().parse_args([
    "generate-side",
    "--source", "story-sources.json",
    "--main-root", "main-candidate",
])
assert args.mode == "generate-side"

result = pipeline.run_side()
assert result["audit"]["coverage"]["classifiedNonMainQuests"] == "3375 / 3375"
```

Assert files are written under the exact paths in the design.

- [ ] **Step 2: Run integration tests**

```powershell
py -3 -m unittest tools.story_generation.tests.test_cli tools.story_generation.tests.test_pipeline -v
```

Expected: FAIL because side modes and artifacts do not exist.

- [ ] **Step 3: Implement side pipeline stages**

Add modes:

```text
generate-side
validate-side
```

Add `--main-root` and invalidation forms:

```text
side-quest:<questId>
side-story:<sideStoryId>
side-match:<sideStoryId>
```

Export:

```text
story-data/side/manifest.json
story-data/side/stories/<sideStoryId>.json
story-data/side/quests/Q<questId>.json
story-data/side/downloads/<sideStoryId>.json
story-data/side/downloads/<sideStoryId>.md
story-data/matches/by-main/<storylineId>.json
story-data/matches/by-side/<sideStoryId>.json
story-data/downloads/all-side-summaries.json
story-data/downloads/all-side-summaries.md
story-data/downloads/all-side-screenplays.json
```

Use separate cache namespaces for classification, summary, screenplay, and
matching.

- [ ] **Step 4: Run all generator tests**

```powershell
py -3 -m unittest discover -s tools/story_generation/tests -p "test_*.py" -v
```

Expected: PASS.

- [ ] **Step 5: Commit side integration**

```powershell
git add tools/story_generation/cli.py tools/story_generation/pipeline.py tools/story_generation/export.py tools/story_generation/tests/test_cli.py tools/story_generation/tests/test_pipeline.py
git commit -S -m "feat: integrate full side story generation"
git verify-commit HEAD
```

## Plan 3 completion gate

Run:

```powershell
npm run story:cli -- generate-side --source .story-work\story-sources.json --main-root .story-work\main-candidate --output .story-work\full-candidate
npm run story:cli -- validate-side --source .story-work\story-sources.json --main-root .story-work\main-candidate --output .story-work\full-candidate
```

Required evidence:

- Exactly 3,375 non-main classifications.
- Every narrative quest has a cited summary.
- Every narrative quest is assigned to a side story, variant, or standalone.
- Every side story has short summary, full summary, scenes, shots, sources,
  and character analysis.
- Pure gameplay tasks remain audited but do not gain fabricated screenplay.
- Default matches are only `confirmed` or `high`.
- Every default match explains supplement type, placement, and signals.
- Matching output does not modify any main document digest.
