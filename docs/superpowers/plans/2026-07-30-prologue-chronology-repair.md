# Prologue and Chronology Repair Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `0 序幕：遗忘之地`, relocate context evidence such as `Q201001.summary`, and replace weak wrapper/zone continuity with evidence-bound event chronology across all 22 canonical main storylines.

**Architecture:** Preserve the locked 22-storyline/631-quest corpus and add a separate prologue collection. Convert quest and cutscene evidence into role-labelled narrative events, apply source-controlled chronology overrides, assemble screenplay scenes from event order, and fail validation when continuity relies only on a shared wrapper or zone.

**Tech Stack:** Python 3.11 standard library, existing cinematic schema v2 pipeline, unittest, React 19, TypeScript, Vitest, Vite, Playwright.

**Repository rule:** Do not create commits or push unless the user explicitly requests it. Each task ends with a verification checkpoint instead of a commit.

---

## File structure

- Create `tools/story_generation/chronology.py`: event roles, override loading, chronology classification, and transition-strength rules.
- Create `tools/story_generation/data/chronology_overrides.json`: evidence-bound manual chronology corrections.
- Modify `tools/story_generation/corpus.py`: build the separate chapter-0 corpus without changing the 22/631 canonical set.
- Modify `tools/story_generation/narrative_timeline.py`: emit evidence-level ordered events.
- Modify `tools/story_generation/pipeline.py`: generate chapter 0 and assemble main screenplay from event order.
- Modify `tools/story_generation/main_contracts.py`: validate chapter type, transition reasons, and chronology dispositions.
- Modify `tools/story_generation/main_validation.py`: audit prologue coverage, weak continuity, and chronology conflicts.
- Modify `tools/story_generation/export.py`: export chapter 0 before the canonical main storylines.
- Modify `tools/story_generation/validation.py`: accept one prologue plus 22 canonical main stories.
- Modify `apps/story-explorer/src/types.ts`: add chapter type and prologue totals.
- Modify `apps/story-explorer/src/components/StoryNavigation.tsx`: render 23 chapters in natural order.
- Modify `apps/story-explorer/src/components/ScreenplayView.tsx`: label chapter 0 as a prologue.
- Modify tests listed in the tasks below.

### Task 1: Add chronology roles and audited overrides

**Files:**
- Create: `tools/story_generation/chronology.py`
- Create: `tools/story_generation/data/chronology_overrides.json`
- Create: `tools/story_generation/tests/test_chronology.py`

- [ ] **Step 1: Write the failing override and default-role tests**

```python
from tools.story_generation.chronology import (
    classify_temporal_role,
    load_chronology_overrides,
)


def test_q201001_summary_moves_to_prologue():
    overrides = load_chronology_overrides()
    result = classify_temporal_role(
        {
            "evidenceId": "Q201001:summary:0001",
            "kind": "summary",
            "normalizedChinese": (
                "你跟随光晕，最终抵达了不知位于何处的，"
                "古老的圣疗殿堂内部。"
            ),
        },
        overrides=overrides,
    )
    assert result == {
        "role": "preamble",
        "destinationChapterId": "0",
        "reasonCode": "explicit-chronology-override",
    }


def test_stage_objective_defaults_to_present():
    result = classify_temporal_role(
        {
            "evidenceId": "Q201002:stageObjective:0002",
            "kind": "stageObjective",
            "normalizedChinese": "营救挂在悬崖上的艾伦",
        },
        overrides={},
    )
    assert result["role"] == "present"
    assert result["destinationChapterId"] is None
```

- [ ] **Step 2: Run the focused test and verify RED**

Run:

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_chronology -v
```

Expected: import failure because `chronology.py` does not exist.

- [ ] **Step 3: Implement the minimal chronology module**

Add:

```python
CHRONOLOGY_POLICY_VERSION = "chronology-v1"
TEMPORAL_ROLES = {
    "preamble",
    "present",
    "retrospective",
    "transition",
    "conflicting",
}


def load_chronology_overrides(
    path: Path | None = None,
) -> dict[str, dict[str, str]]:
    source = path or Path(__file__).with_name("data").joinpath(
        "chronology_overrides.json"
    )
    document = json.loads(source.read_text(encoding="utf-8"))
    return {
        str(item["evidenceId"]): item
        for item in document["overrides"]
    }


def classify_temporal_role(
    evidence: dict[str, Any],
    *,
    overrides: Mapping[str, dict[str, str]],
) -> dict[str, str | None]:
    evidence_id = str(evidence["evidenceId"])
    if evidence_id in overrides:
        item = overrides[evidence_id]
        return {
            "role": item["role"],
            "destinationChapterId": item.get("destinationChapterId"),
            "reasonCode": "explicit-chronology-override",
        }
    kind = str(evidence.get("kind") or "")
    role = "present"
    if kind == "summary":
        role = "retrospective"
    elif kind in {"result", "success"}:
        role = "retrospective"
    return {
        "role": role,
        "destinationChapterId": None,
        "reasonCode": f"default-{kind or 'other'}",
    }
```

Create `chronology_overrides.json` with:

```json
{
  "schemaVersion": 1,
  "overrides": [
    {
      "evidenceId": "Q201001:summary:0001",
      "role": "preamble",
      "destinationChapterId": "0",
      "reasonZh": "该摘要承接贝拉与光晕序幕，发生在罗纳道袭击之前。"
    }
  ]
}
```

- [ ] **Step 4: Validate override fields**

Reject duplicate evidence IDs, invalid roles, blank reasons, and a destination
other than `"0"` or a known canonical storyline ID.

- [ ] **Step 5: Run the focused test and verify GREEN**

Run the command from Step 2. Expected: all chronology tests pass.

### Task 2: Build chapter 0 without changing canonical coverage

**Files:**
- Modify: `tools/story_generation/corpus.py`
- Modify: `tools/story_generation/tests/test_corpus.py`

- [ ] **Step 1: Write the failing prologue-corpus test**

```python
def test_builds_separate_prologue_without_changing_22_631():
    corpus = build_main_corpus(realistic_source_fixture())

    assert len(corpus["storylines"]) == 22
    assert len(corpus["quests"]) == 631
    assert corpus["prologues"] == [
        {
            "storylineId": "0",
            "chapterType": "prologue",
            "groupIds": [],
            "slug": "0",
            "displayTitle": "序幕：遗忘之地",
            "questIds": [101901],
            "supportingQuestIds": [201001],
            "evidenceIds": [
                "Q101901:summary:0001",
                "Q101901:talk:0001",
                "Q101901:talk:0002",
                "Q101901:talk:0003",
                "Q101901:talk:0004",
                "Q101901:talk:0005",
                "Q101901:talk:0006",
                "Q201001:summary:0001",
            ],
        }
    ]
```

- [ ] **Step 2: Run the corpus test and verify RED**

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_corpus -v
```

Expected: failure because `prologues` is absent.

- [ ] **Step 3: Add a fixed prologue definition**

Add constants:

```python
PROLOGUE_STORYLINE_ID = "0"
PROLOGUE_TITLE_ZH = "序幕：遗忘之地"
PROLOGUE_QUEST_IDS = (101901,)
PROLOGUE_SUPPORTING_QUEST_IDS = (201001,)
```

Build the prologue from source quests after canonical grouping. Select all
narrative evidence from `Q101901` and only evidence redirected to chapter 0
from `Q201001`.

- [ ] **Step 4: Preserve source indexes for both owners**

Add:

```python
"prologues": [prologue],
"prologueQuests": [normalized_q101901, normalized_q201001_projection],
```

Do not remove `Q201001` from storyline 1 supporting quests; only its redirected
summary is excluded from the storyline-1 visible event stream.

- [ ] **Step 5: Run corpus tests and verify GREEN**

Run the command from Step 2. Expected: all corpus tests pass and existing
22/631 assertions remain unchanged.

### Task 3: Emit evidence-level narrative events

**Files:**
- Modify: `tools/story_generation/narrative_timeline.py`
- Modify: `tools/story_generation/tests/test_narrative_timeline.py`

- [ ] **Step 1: Replace the quest-only fixture with an evidence-order test**

```python
def test_moves_preamble_to_zero_and_keeps_present_events_in_storyline_one():
    chapter_zero = build_narrative_events(
        prologue_definition(),
        prologue_quests(),
        [],
        [],
        destination_chapter_id="0",
    )
    storyline_one = build_narrative_events(
        storyline_one_definition(),
        storyline_one_main_quests(),
        storyline_one_supporting_quests(),
        storyline_one_cutscenes(),
        destination_chapter_id="1",
    )

    assert "Q201001:summary:0001" in chapter_zero[0]["evidenceIds"]
    assert all(
        "Q201001:summary:0001" not in event["evidenceIds"]
        for event in storyline_one
    )
    assert [
        event["questId"] for event in storyline_one[:4]
    ] == [201004, 201001, 201002, 201003]
```

- [ ] **Step 2: Run the timeline test and verify RED**

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_narrative_timeline -v
```

Expected: failure because events have no temporal role or destination filter.

- [ ] **Step 3: Add evidence-event construction**

Expose:

```python
def build_narrative_events(
    storyline: dict[str, Any],
    main_quests: list[dict[str, Any]],
    supporting_quests: list[dict[str, Any]],
    cutscenes: list[dict[str, Any]],
    *,
    destination_chapter_id: str,
    chronology_overrides: Mapping[str, dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
```

Each event includes:

```python
{
    "eventId": "event:1:Q201001:stageObjective:0001",
    "sequence": 2,
    "chapterId": "1",
    "wrapperQuestId": 201004,
    "questId": 201001,
    "zoneId": 10212,
    "temporalRole": "present",
    "chronologyConfidence": "confirmed",
    "chronologyReasons": ["dungeon-stage-order"],
    "evidenceIds": ["Q201001:stageObjective:0001"],
}
```

- [ ] **Step 4: Apply stable role ordering within each quest**

Use:

```python
ROLE_ORDER = {
    "preamble": 0,
    "present": 1,
    "retrospective": 2,
    "transition": 3,
    "conflicting": 4,
}
```

Preserve source order inside the same role. Exclude evidence redirected to
another chapter. Keep conflicting evidence in the event ledger with
`visibleInScreenplay: false`.

- [ ] **Step 5: Run timeline tests and verify GREEN**

Run the command from Step 2. Expected: all timeline tests pass.

### Task 4: Assemble chapter 0 and remove the false cathedral scene

**Files:**
- Modify: `tools/story_generation/pipeline.py`
- Modify: `tools/story_generation/main_screenplay.py`
- Modify: `tools/story_generation/tests/test_pipeline.py`
- Modify: `tools/story_generation/tests/test_main_screenplay.py`

- [ ] **Step 1: Write the failing chapter-0 and storyline-1 regressions**

```python
def test_generates_prologue_before_storyline_one():
    documents = pipeline.run_main(no_cache=True)["documents"]
    assert list(documents)[:2] == ["0", "1"]
    assert documents["0"]["storyline"]["chapterType"] == "prologue"
    assert documents["0"]["questIds"] == [101901]


def test_storyline_one_does_not_reenter_cathedral_after_road_attack():
    document = documents["1"]
    first_headings = [scene["headingZh"] for scene in document["scenes"][:3]]
    text = screenplay_text(document)
    assert first_headings[0] == "外景 · 罗纳道 · 日"
    assert "内景 · 古老圣疗殿堂 · 日" not in first_headings
    assert "跟随光晕" not in text
    assert "忘却此前神奇的遭遇" not in text
```

- [ ] **Step 2: Run focused pipeline tests and verify RED**

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_pipeline tools.story_generation.tests.test_main_screenplay -v
```

Expected: chapter 0 is absent and storyline 1 contains the false cathedral
scene.

- [ ] **Step 3: Generalize main-story parts to chapters**

Add:

```python
def _main_chapter_parts(
    self,
    chapter_id: str,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
```

Resolve chapter 0 from `corpus["prologues"]` and canonical stories from
`corpus["storylines"]`. Include `CHRONOLOGY_POLICY_VERSION` and override bytes
in the main cache key.

- [ ] **Step 4: Assemble blocks from ordered events**

Change deterministic assembly to iterate ordered events. Merge adjacent events
only when they have compatible place, time, characters, and temporal role.
Create a chapter-0 closing transition whose evidence includes
`Q201001:summary:0001` and `Q201004:summary:0001`.

- [ ] **Step 5: Preserve conflicting evidence as collapsed reference**

Use disposition:

```python
{
    "evidenceId": evidence_id,
    "destination": "reference-only",
    "shotIds": [],
    "reasonZh": "来源时序与更强证据冲突，未进入可见剧本。",
    "chronologyStatus": "source-chronology-conflict",
}
```

- [ ] **Step 6: Run focused tests and verify GREEN**

Run the command from Step 2. Expected: focused tests pass.

### Task 5: Replace weak continuity classification

**Files:**
- Modify: `tools/story_generation/chronology.py`
- Modify: `tools/story_generation/pipeline.py`
- Modify: `tools/story_generation/main_contracts.py`
- Modify: `tools/story_generation/main_validation.py`
- Modify: `tools/story_generation/tests/test_chronology.py`
- Modify: `tools/story_generation/tests/test_main_contracts.py`
- Modify: `tools/story_generation/tests/test_main_validation.py`

- [ ] **Step 1: Write failing weak-continuity tests**

```python
def test_shared_zone_alone_is_not_continuous():
    assessment = assess_transition(
        previous_event(event_id="a", zone_id=10212),
        current_event(event_id="b", zone_id=10212),
    )
    assert assessment["status"] != "continuous"
    assert assessment["reasons"] == ["shared-zone-only"]


def test_contract_rejects_continuous_with_only_weak_reasons():
    document = two_scene_document()
    document["scenes"][1]["transition"] = {
        "status": "continuous",
        "textZh": "两场发生在同一区域。",
        "evidenceIds": ["Q1:summary:0001", "Q2:summary:0001"],
        "reasons": ["shared-zone"],
    }
    assert any(
        "strong chronology reason" in error
        for error in validate_main_document(
            document,
            evidence_index=evidence_index_fixture(),
        )
    )
```

- [ ] **Step 2: Run focused tests and verify RED**

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_chronology tools.story_generation.tests.test_main_contracts tools.story_generation.tests.test_main_validation -v
```

Expected: current transition schema lacks reasons and shared zone can mark a
transition continuous.

- [ ] **Step 3: Implement strong and weak transition reasons**

```python
STRONG_CONTINUITY_REASONS = {
    "explicit-dialogue-bridge",
    "quest-stage-order",
    "typed-successor",
    "confirmed-cutscene-order",
    "reviewed-video-order",
    "cause-effect-text",
}
WEAK_CONTINUITY_REASONS = {
    "shared-wrapper",
    "shared-zone",
    "main-group-order",
}
```

`continuous` requires at least one strong reason. Weak-only connections become
`inferred` when chronology order is supported, otherwise `discontinuous`.

- [ ] **Step 4: Add transition reasons to contracts and audit**

Every transition contains `reasons: list[str]`. Audit totals include:

```python
"weakContinuityTransitions": 0,
"sourceChronologyConflicts": source_conflict_count,
```

- [ ] **Step 5: Run focused tests and verify GREEN**

Run the command from Step 2. Expected: focused tests pass.

### Task 6: Export and render 23 ordered chapters

**Files:**
- Modify: `tools/story_generation/export.py`
- Modify: `tools/story_generation/validation.py`
- Modify: `tools/story_generation/tests/test_pipeline.py`
- Modify: `tools/story_generation/tests/test_validation.py`
- Modify: `apps/story-explorer/src/types.ts`
- Modify: `apps/story-explorer/src/components/StoryNavigation.tsx`
- Modify: `apps/story-explorer/src/components/ScreenplayView.tsx`
- Modify: `apps/story-explorer/src/__tests__/navigation-screenplay.test.tsx`
- Modify: `apps/story-explorer/src/__tests__/artifact-contract.test.ts`

- [ ] **Step 1: Write failing export and UI tests**

```python
assert [item["storylineId"] for item in manifest["storylines"][:2]] == [
    "0",
    "1",
]
assert manifest["totals"] == {
    "prologueChapters": "1 / 1",
    "mainQuests": "631 / 631",
    "mainStorylines": "22 / 22",
}
```

```typescript
expect(
  within(navigation).getAllByRole("link"),
).toHaveLength(23);
expect(
  within(navigation).getByRole("link", {
    name: /0 序幕：遗忘之地/,
  }),
).toBeVisible();
```

- [ ] **Step 2: Run focused tests and verify RED**

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_pipeline tools.story_generation.tests.test_validation -v
npm.cmd --prefix apps/story-explorer test -- --run navigation-screenplay artifact-contract
```

Expected: manifest contains only 22 entries and the frontend types lack
prologue totals.

- [ ] **Step 3: Export chapter 0 before canonical definitions**

Order definitions with `storyline_sort_key`; keep the aggregate main audit
calculated only from `corpus["storylines"]`. Add chapter type to manifest
entries and documents.

- [ ] **Step 4: Update frontend contracts and labels**

Add:

```typescript
chapterType: "prologue" | "main";
```

Render `23 CHAPTERS` in navigation while the audit view still shows the
separate prologue and canonical coverage values.

- [ ] **Step 5: Run focused tests and verify GREEN**

Run the command from Step 2. Expected: focused tests pass.

### Task 7: Generate a full chronology review report

**Files:**
- Create: `tools/story_generation/chronology_audit.py`
- Create: `tools/story_generation/tests/test_chronology_audit.py`
- Modify: `tools/story_generation/pipeline.py`
- Modify: `tools/story_generation/export.py`

- [ ] **Step 1: Write the failing report test**

```python
report = audit_chronology(documents, event_ledgers)
assert report["coverage"]["chapters"] == "23 / 23"
assert report["totals"]["weakContinuityTransitions"] == 0
assert report["totals"]["unexplainedTransitions"] == 0
assert "Q201001:summary:0001" in report["relocatedEvidenceIds"]
```

- [ ] **Step 2: Run the test and verify RED**

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_chronology_audit -v
```

- [ ] **Step 3: Implement report generation**

Write `main/chronology-audit.json` containing:

- chapter coverage;
- per-scene transition reasons;
- relocated evidence;
- source conflicts;
- weak-only transition attempts;
- unresolved locations;
- inferred character counts;
- review-required records.

- [ ] **Step 4: Run the test and verify GREEN**

Run the command from Step 2. Expected: pass.

### Task 8: Regenerate and review all chapters

**Files:**
- Modify generated artifacts under: `apps/story-explorer/public/story-data/`
- Modify generated work artifacts under: `.story-work/`
- Review: `apps/story-explorer/public/story-data/main/chronology-audit.json`

- [ ] **Step 1: Run focused Python and frontend tests**

```powershell
py -3 -B -m unittest discover -s tools/story_generation/tests -v
npm.cmd --prefix apps/story-explorer test -- --run
```

Expected: all tests pass before real-artifact regeneration.

- [ ] **Step 2: Regenerate the full corpus**

```powershell
py -3 -B -m tools.story_generation.cli generate-full `
  --source .story-work/story-sources.json `
  --output apps/story-explorer/public/story-data `
  --main-root .story-work/main-candidate `
  --work-dir .story-work `
  --cache-dir .story-cache
```

Expected: one prologue plus 22 canonical main documents; candidate promotion
passes.

- [ ] **Step 3: Review every chronology-audit finding**

For every `review-required` record:

1. inspect source evidence;
2. classify it as correctly inferred, relocatable, or conflicting;
3. add an evidence-bound override only when generic ordering cannot resolve
   it;
4. rerun the focused failing test before applying the override;
5. regenerate until no weak continuity remains.

- [ ] **Step 4: Run the complete verification suite**

```powershell
py -3 -B -m unittest discover -s scripts/story_data -v
py -3 -B -m unittest discover -s tools/story_generation/tests -v
npm.cmd --prefix apps/story-explorer test -- --run
npm.cmd --prefix apps/story-explorer run typecheck
npm.cmd --prefix apps/story-explorer run build
npm.cmd --prefix apps/story-explorer run test:e2e
py -3 -B -m tools.story_generation.cli validate-full `
  --source .story-work/story-sources.json `
  --output apps/story-explorer/public/story-data `
  --main-root .story-work/main-candidate `
  --work-dir .story-work `
  --cache-dir .story-cache
```

Expected:

- all commands exit zero;
- `prologueChapters = 1 / 1`;
- `mainStorylines = 22 / 22`;
- `mainQuests = 631 / 631`;
- `weakContinuityTransitions = 0`;
- `unexplainedTransitions = 0`;
- storyline 1 contains no false cathedral scene after the road attack.
