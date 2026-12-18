# Continuous Main Screenplays Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Recover dungeon-internal narrative for all 22 main storylines and publish continuous Chinese movie screenplays with explicit transition confidence and collapsed references.

**Architecture:** Extend source enrichment with trusted zone provenance and `ZoneLevel` dungeon-entry chains, preserve those quests as supporting main-story evidence, build an event ledger, and let the main assembly produce evidence-bound screenplay prose. Add continuity release gates and make reference material opt-in in the UI.

**Tech Stack:** Python 3.11, SQLite read-only tables, LOA binary parsers, unittest, React 19, TypeScript, Vitest, Vite, Playwright.

---

### Task 1: Read dungeon-entry quest chains

**Files:**
- Modify: `scripts/story_data/story_source_tables.py`
- Test: `scripts/story_data/test_story_source_tables.py`

- [ ] **Step 1: Write the failing table-reader test**

Add a fixture `ZoneLevel` table with `InitialDungeonQuest01 = 201001` and
assert:

```python
self.assertEqual(
    {10212: [201001]},
    catalog.dungeon_initial_quests,
)
```

- [ ] **Step 2: Run the focused test and verify RED**

Run:

```powershell
py -3 -B -m unittest scripts.story_data.test_story_source_tables -v
```

Expected: failure because `StoryTableCatalog` has no
`dungeon_initial_quests`.

- [ ] **Step 3: Implement the read-only `ZoneLevel` reader**

Add:

```python
def _read_dungeon_initial_quests(
    efgame_root: Path,
) -> dict[int, list[int]]:
    connection = _connect_readonly(efgame_root, "EFTable_ZoneLevel.db")
    try:
        columns = ", ".join(
            f"InitialDungeonQuest{index:02d}" for index in range(1, 8)
        )
        result: dict[int, list[int]] = {}
        for row in connection.execute(
            f"SELECT PrimaryKey, {columns} FROM ZoneLevel ORDER BY PrimaryKey"
        ):
            quest_ids = [
                int(row[f"InitialDungeonQuest{index:02d}"])
                for index in range(1, 8)
                if int(row[f"InitialDungeonQuest{index:02d}"]) > 0
            ]
            if quest_ids:
                result[int(row["PrimaryKey"])] = quest_ids
        return result
    finally:
        connection.close()
```

Add the field to `StoryTableCatalog` and populate it in
`read_story_tables`.

- [ ] **Step 4: Run the focused test and verify GREEN**

Run the command from Step 2. Expected: all table-reader tests pass.

### Task 2: Attach trusted zone provenance and supporting dungeon quests

**Files:**
- Modify: `scripts/story_data/enrich_story_sources.py`
- Modify: `scripts/story_data/story_source_contracts.py`
- Test: `scripts/story_data/test_enrich_story_sources.py`
- Test: `scripts/story_data/test_story_source_contracts.py`

- [ ] **Step 1: Write the failing storyline-1 enrichment test**

Create source fixtures for `Q201001` through `Q201004`, a SceneReplay row
linking `Q201004` to zone `10212`, and a dungeon initial mapping
`10212 -> Q201001`. Assert:

```python
self.assertEqual(
    [201001, 201002, 201003],
    q201004["dungeonNarrativeQuestIds"],
)
self.assertIn(
    {
        "zoneId": 10212,
        "sources": ["scene-replay-condition"],
    },
    q201004["zoneEvidence"],
)
```

Also assert that a zone supported only by `binary-scan` does not attach a
dungeon chain.

- [ ] **Step 2: Run the focused tests and verify RED**

Run:

```powershell
py -3 -B -m unittest scripts.story_data.test_enrich_story_sources scripts.story_data.test_story_source_contracts -v
```

Expected: failures because zone provenance and dungeon narrative IDs do not
exist.

- [ ] **Step 3: Implement provenance and chain expansion**

Add helpers with these signatures:

```python
def _quest_zone_evidence(
    quest_id: int,
    *,
    table_zones: set[int],
    binary_zones: set[int],
    scene_replays: list[SceneReplayRow],
    confirmed_cutscenes: list[ResolvedCutscene],
) -> list[dict[str, Any]]: ...

def _dungeon_narrative_chain(
    initial_quest_ids: list[int],
    quests_by_id: Mapping[int, dict[str, Any]],
) -> list[int]: ...
```

Only `quest-zone-table`, `scene-replay-condition`, and
`confirmed-cutscene` are trusted for automatic dungeon attachment.
Traverse references only while the target is non-main.

Store on each wrapper:

```python
"zoneEvidence": [...],
"dungeonNarrativeQuestIds": [...],
"dungeonNarrativeLinks": [
    {
        "zoneId": 10212,
        "initialQuestIds": [201001],
        "questIds": [201001, 201002, 201003],
        "confidence": "confirmed",
        "reasons": [
            "zone-level-initial-quest",
            "scene-replay-condition",
            "trigger-quest-condition",
        ],
    }
],
```

- [ ] **Step 4: Extend source validation**

Validate that all dungeon quest IDs resolve, wrapper links use trusted
provenance, confidence is one of `confirmed`, `supported`, or `candidate`,
and every link has at least one reason.

- [ ] **Step 5: Run focused tests and verify GREEN**

Run the command from Step 2. Expected: all tests pass.

### Task 3: Preserve supporting quests in the main corpus

**Files:**
- Modify: `tools/story_generation/corpus.py`
- Modify: `tools/story_generation/pipeline.py`
- Create: `tools/story_generation/narrative_timeline.py`
- Test: `tools/story_generation/tests/test_corpus.py`
- Create: `tools/story_generation/tests/test_narrative_timeline.py`
- Modify: `tools/story_generation/tests/test_pipeline.py`

- [ ] **Step 1: Write failing corpus and timeline tests**

Assert that:

```python
self.assertEqual(631, len(corpus["quests"]))
self.assertEqual(
    [201001, 201002, 201003],
    storyline["supportingQuestIds"],
)
```

For the event ledger:

```python
self.assertEqual(
    [
        "main:201004",
        "dungeon:201001",
        "dungeon:201002",
        "dungeon:201003",
        "main:202009",
    ],
    [event["eventId"] for event in events[:5]],
)
```

- [ ] **Step 2: Run focused tests and verify RED**

Run:

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_corpus tools.story_generation.tests.test_narrative_timeline tools.story_generation.tests.test_pipeline -v
```

Expected: failures because supporting quests and the event ledger do not
exist.

- [ ] **Step 3: Add supporting corpus projections**

Keep `corpus["quests"]` as the 631 canonical main quests. Add:

```python
"supportingQuests": [...],
```

and on every storyline:

```python
"supportingQuestIds": [...],
```

Normalize supporting quest evidence with the same evidence-ID rules as main
quests.

- [ ] **Step 4: Implement the narrative event ledger**

Expose:

```python
def build_narrative_events(
    storyline: dict[str, Any],
    main_quests: list[dict[str, Any]],
    supporting_quests: list[dict[str, Any]],
    cutscenes: list[dict[str, Any]],
) -> list[dict[str, Any]]: ...
```

Each event records wrapper position, zone, quest/cutscene IDs, evidence IDs,
chronology confidence, and transition hints. Supporting chains are inserted
at their wrapper position and are never appended as unrelated side stories.

- [ ] **Step 5: Update pipeline source assembly**

`_main_story_parts` returns main quests, supporting quests, cutscenes, and
events. Cache keys include all four collections so recovered dungeon content
invalidates only the affected storyline.

- [ ] **Step 6: Run focused tests and verify GREEN**

Run the command from Step 2. Expected: all focused tests pass.

### Task 4: Generate actual screenplay prose and continuity markers

**Files:**
- Modify: `tools/story_generation/main_prompts.py`
- Modify: `tools/story_generation/main_screenplay.py`
- Modify: `tools/story_generation/main_contracts.py`
- Modify: `tools/story_generation/main_validation.py`
- Test: `tools/story_generation/tests/test_main_prompts.py`
- Test: `tools/story_generation/tests/test_main_screenplay.py`
- Test: `tools/story_generation/tests/test_main_contracts.py`
- Test: `tools/story_generation/tests/test_main_validation.py`

- [ ] **Step 1: Write failing screenplay behavior tests**

Add a storyline-1 fixture and assert:

```python
text = "\n".join(
    block["textZh"]
    for scene in document["scenes"]
    for shot in scene["shots"]
    for block in shot["blocks"]
)
self.assertIn("悬崖", text)
self.assertIn("拽", text)
self.assertIn("大殿堂", text)
self.assertNotIn("点击", text)
```

Add a transition test:

```python
self.assertIn(
    scene["transition"]["status"],
    {"continuous", "inferred", "discontinuous"},
)
```

and require a `discontinuity` block when the status is `discontinuous`.

- [ ] **Step 2: Run focused tests and verify RED**

Run:

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_main_prompts tools.story_generation.tests.test_main_screenplay tools.story_generation.tests.test_main_contracts tools.story_generation.tests.test_main_validation -v
```

Expected: failures because authored blocks and scene transitions are absent.

- [ ] **Step 3: Replace the assembly schema**

The assembly output for each shot becomes:

```python
{
    "shotId": "shot-1-001",
    "characters": [...],
    "blocks": [
        {
            "type": "action",
            "textZh": "马车在山道上失去控制。",
            "speakerZh": None,
            "mode": "adapted",
            "evidenceIds": [
                "Q201002:storyNode:0002",
                "Q201003:summary:0001",
            ],
        }
    ],
}
```

The prompt permits restrained connective prose, requires evidence for every
factual block, preserves cutscene dialogue order, and requires one classified
transition for every scene after the first.

- [ ] **Step 4: Build authored blocks**

`build_main_document` copies validated authored prose instead of emitting one
block per evidence row. Store:

```python
"transition": {
    "status": "continuous",
    "textZh": "两人继续赶往莱恩哈特。",
    "evidenceIds": [...],
}
```

Dialogue blocks include `speakerZh` when known. `discontinuity` blocks render
as `【剧情断点：……】`.

- [ ] **Step 5: Add continuity release gates**

Reject:

- a scene after the first without a transition;
- an inferred transition without evidence;
- a discontinuous transition without a discontinuity block;
- a screenplay with dialogue-only scenes and no action;
- the name `阿曼`;
- gameplay/UI text.

- [ ] **Step 6: Run focused tests and verify GREEN**

Run the command from Step 2. Expected: all focused tests pass.

### Task 5: Collapse references by default and preserve exact links

**Files:**
- Modify: `apps/story-explorer/src/CinematicApp.tsx`
- Modify: `apps/story-explorer/src/components/ScreenplayView.tsx`
- Modify: `apps/story-explorer/src/styles.css`
- Modify: `apps/story-explorer/src/types.ts`
- Modify: `apps/story-explorer/src/__tests__/evidence-interactions.test.tsx`
- Modify: `apps/story-explorer/src/__tests__/responsive-drawers.test.tsx`

- [ ] **Step 1: Write failing UI tests**

Assert that on a desktop viewport:

```typescript
expect(
  screen.queryByRole("complementary", { name: "剧情参考" }),
).not.toBeVisible();
```

Assert that source links are under a closed disclosure:

```typescript
expect(
  screen.getByRole("button", { name: "查看本镜头参考" }),
).toHaveAttribute("aria-expanded", "false");
```

Clicking an exact quest or cutscene link must open the workspace, select the
exact evidence item, and preserve the shot in the URL.

- [ ] **Step 2: Run UI tests and verify RED**

Run:

```powershell
npm.cmd --prefix apps/story-explorer test -- --run evidence-interactions responsive-drawers
```

Expected: failures because desktop references are always visible and
citations are inline.

- [ ] **Step 3: Implement one collapsed reference workspace**

Use `referenceOpen` on every viewport. The desktop grid has two columns while
closed and three while open. A direct route reference opens it automatically.

Wrap citations in a native or Radix collapsible labelled
`查看本镜头参考`, closed by default.

- [ ] **Step 4: Run UI tests and verify GREEN**

Run the command from Step 2. Expected: all focused UI tests pass.

### Task 6: Regenerate and audit all 22 storylines

**Files:**
- Modify generated artifacts under: `apps/story-explorer/public/story-data/`
- Modify generated work artifacts under: `.story-work/`
- Test: `tools/story_generation/tests/test_pipeline.py`
- Test: `apps/story-explorer/src/__tests__/real-artifact-preflight.test.ts`
- Test: `apps/story-explorer/tests/e2e/`

- [ ] **Step 1: Add full-corpus failing gates**

Require:

```python
self.assertEqual("22 / 22", report["coverage"]["continuousStorylines"])
self.assertEqual(0, report["totals"]["unexplainedTransitions"])
self.assertIn(201002, report["storylines"]["1"]["supportingQuestIds"])
```

The real-artifact test must locate the storyline-1 cliff-rescue action.

- [ ] **Step 2: Run full-corpus gates and verify RED**

Run:

```powershell
py -3 -B -m unittest discover -s tools/story_generation/tests -v
npm.cmd --prefix apps/story-explorer test -- --run
```

Expected: failures against the old generated corpus.

- [ ] **Step 3: Rebuild source and screenplay artifacts**

Run the source enrichment against:

```text
D:\lostark-extracted\EFGame
```

Then regenerate all 22 main storylines, validate every candidate, and promote
only if all continuity and evidence gates pass.

- [ ] **Step 4: Verify the full release candidate**

Run:

```powershell
py -3 -B -m unittest discover -s scripts/story_data -v
py -3 -B -m unittest discover -s tools/story_generation/tests -v
npm.cmd --prefix apps/story-explorer test -- --run
npm.cmd --prefix apps/story-explorer run typecheck
npm.cmd --prefix apps/story-explorer run build
npm.cmd --prefix apps/story-explorer run test:e2e
```

Expected: all commands exit zero, all 22 storylines pass continuity gates,
and the preview remains available on port `4173`.

### Task 7: Final manual screenplay review

**Files:**
- Review: `apps/story-explorer/public/story-data/main/storylines/1.json`
- Review: all files in `apps/story-explorer/public/story-data/main/storylines/`

- [ ] **Step 1: Review storyline 1 in the browser**

Confirm the opening reads as one continuous movie sequence from 罗纳道 through
the cliff rescue to the cathedral, with no visible gameplay instructions and
no source panel open by default.

- [ ] **Step 2: Review every storyline transition audit**

For each naturally sorted storyline, inspect all inferred and discontinuous
transitions. Every actual gap must be visible in the screenplay; no continuous
transition may conceal a source-order jump.

- [ ] **Step 3: Preserve the running preview**

Confirm:

```powershell
Get-NetTCPConnection -LocalPort 4173 -State Listen
```

Expected: one listener on `127.0.0.1:4173`.

