# Cinematic Source Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a deterministic, audited source layer for all 4,006 quests, typed quest relationships, confirmed cutscenes, Chinese dialogue, and character-name evidence.

**Architecture:** Keep the existing C# quest export as the canonical localization corpus, then enrich it with Python parsers built on `scripts/story_data/loa_structure.py`. The enrichment command reads the extracted EFGame tree and emits one private, schema-validated source document consumed by later main/side generation plans.

**Tech Stack:** Python 3.11 standard library, SQLite, existing .NET 8 quest exporter, `unittest`, deterministic JSON, current extracted CN data.

---

## Signed commit protocol

Before every commit in this plan, run:

```powershell
git config --show-origin --show-scope --get-regexp '^user\.(name|email|signingkey)$'
git var GIT_AUTHOR_IDENT
git var GIT_COMMITTER_IDENT
$env:HOME=$env:USERPROFILE
gpg --batch --list-secret-keys --with-colons C0EEFB67A412BC6A279118064A878EB21FDB9AF8
```

Stop and ask the user if the effective identity is missing, ambiguous, or not
the configured user. Commit with `-S` and run `git verify-commit HEAD`.

## File map

- Modify `scripts/story_data/loa_structure.py`: expose generic tokens and typed task-condition payloads.
- Create `scripts/story_data/loa_tokens.py`: shared safe binary cursor and length-prefixed token scanner.
- Create `scripts/story_data/story_source_contracts.py`: source schema constants and validation.
- Create `scripts/story_data/story_source_tables.py`: read-only SQLite access for SceneReplay, quest zones, NPCs, policy, alternates, and localization.
- Create `scripts/story_data/cutscene_structure.py`: TriggerMapData and Matinee candidate parsing.
- Create `scripts/story_data/cutscene_resolver.py`: quest-cutscene confirmation and dialogue extraction.
- Create `scripts/story_data/character_catalog.py`: CN name resolution and alias evidence.
- Create `scripts/story_data/enrich_story_sources.py`: full enrichment CLI and atomic JSON writer.
- Create matching `scripts/story_data/test_*.py` files for every module.
- Modify `tools/story_generation/corpus.py`: load enriched source without changing current public artifacts.
- Modify `tools/story_generation/contracts.py`: add internal source TypedDicts.
- Test through `tools/story_generation/tests/test_corpus.py`.

### Task 1: Extract a reusable LOA token and cursor layer

**Files:**
- Create: `scripts/story_data/loa_tokens.py`
- Modify: `scripts/story_data/loa_structure.py`
- Create: `scripts/story_data/test_loa_tokens.py`
- Test: `scripts/story_data/test_loa_structure.py`

- [ ] **Step 1: Write failing cursor and token tests**

Add tests that require bounds-checked primitive reads and preserve exact token offsets:

```python
import unittest

from scripts.story_data.loa_tokens import BinaryCursor, scan_length_prefixed_ascii


class LoaTokenTests(unittest.TestCase):
    def test_cursor_rejects_out_of_bounds_reads(self):
        cursor = BinaryCursor(b"\x01\x00\x00\x00")
        self.assertEqual(1, cursor.read_u32(0))
        with self.assertRaises(ValueError):
            cursor.read_u32(1)

    def test_scanner_returns_offset_text_and_payload_end(self):
        data = b"\x00" * 8 + (8).to_bytes(4, "little") + b"CEFToken"
        self.assertEqual(
            [{"offset": 8, "length": 8, "text": "CEFToken", "endOffset": 20}],
            scan_length_prefixed_ascii(data),
        )
```

- [ ] **Step 2: Run tests and verify the new module is missing**

Run:

```powershell
py -3 -m unittest scripts.story_data.test_loa_tokens -v
```

Expected: FAIL with `ModuleNotFoundError: scripts.story_data.loa_tokens`.

- [ ] **Step 3: Implement the safe cursor and scanner**

Create the exact public API:

```python
@dataclass(frozen=True)
class BinaryCursor:
    data: bytes

    def read_u32(self, offset: int) -> int:
        if offset < 0 or offset + 4 > len(self.data):
            raise ValueError(f"u32 read outside payload at {offset}")
        return struct.unpack_from("<I", self.data, offset)[0]

    def read_i32(self, offset: int) -> int:
        if offset < 0 or offset + 4 > len(self.data):
            raise ValueError(f"i32 read outside payload at {offset}")
        return struct.unpack_from("<i", self.data, offset)[0]


def scan_length_prefixed_ascii(
    data: bytes,
    *,
    prefixes: tuple[str, ...] = (),
    min_length: int = 4,
    max_length: int = 160,
) -> list[dict[str, int | str]]:
    # Scan every byte offset, validate the length, decode ASCII, and retain
    # offset/length/endOffset/text. Apply prefixes only after decoding.
```

Refactor `_scan_tokens()` in `loa_structure.py` to call this scanner and map
results back to the current `(offset, text)` shape.

- [ ] **Step 4: Run old and new parser tests**

Run:

```powershell
py -3 -m unittest scripts.story_data.test_loa_tokens scripts.story_data.test_loa_structure -v
```

Expected: PASS, including every pre-existing LOA structure test.

- [ ] **Step 5: Commit the isolated refactor**

Run the repository identity checks from `AGENTS.md`, then:

```powershell
git add scripts/story_data/loa_tokens.py scripts/story_data/loa_structure.py scripts/story_data/test_loa_tokens.py scripts/story_data/test_loa_structure.py
git commit -S -m "refactor: share safe LOA token scanning"
git verify-commit HEAD
```

Expected: signed commit verification succeeds.

### Task 2: Parse typed quest relationship payloads

**Files:**
- Modify: `scripts/story_data/loa_structure.py`
- Modify: `scripts/story_data/test_loa_structure.py`

- [ ] **Step 1: Add failing fixtures for typed relationship IDs**

Build fixture blocks for:

```python
RELATION_TYPES = {
    "CEFQuestStartCondition_PrecedeQuest": "precede",
    "CEFQuestStartCondition_ChoicePrecedeQuest": "choice-precede",
    "CEFQuestStartCondition_ProgressQuest": "progress",
    "CEFQuestStartCondition_NoneProgressQuest": "none-progress",
    "CEFQuestStartCondition_IncompleteQuest": "incomplete",
    "CEFQuestStartCondition_ExclusiveQuest": "exclusive",
}
```

Assert the parser returns:

```python
{
    "type": "precede",
    "className": "CEFQuestStartCondition_PrecedeQuest",
    "questIds": [203001],
    "offset": expected_offset,
    "confidence": "typed",
}
```

Also assert unrelated integers around the class block are not returned.

- [ ] **Step 2: Run the focused tests**

Run:

```powershell
py -3 -m unittest scripts.story_data.test_loa_structure.LoaStructureTests.test_parses_typed_relationship_ids -v
```

Expected: FAIL because `relationships` is absent.

- [ ] **Step 3: Implement bounded condition payload parsing**

Add:

```python
def _parse_relationships(
    data: bytes,
    tokens: list[tuple[int, str]],
    known_quest_ids: set[int],
) -> list[dict[str, Any]]:
    # For each recognized condition token, inspect only the bytes until the
    # next CEF token. Collect aligned little-endian IDs that exist in the
    # canonical quest set. Never scan beyond the owning condition block.
```

Expose `relationships` from `parse_loa_bytes()`. Keep
`referencedQuestIds` for backward compatibility.

- [ ] **Step 4: Verify all 4,006 real quest files parse**

Run:

```powershell
py -3 -m unittest scripts.story_data.test_loa_structure -v
py -3 -c "from scripts.story_data.loa_structure import scan_quest_directory; rows=scan_quest_directory(r'D:\lostark-extracted\EFGame\data1\Common_Extra\XMLData\Quest'); assert len(rows)==4006; assert all('relationships' in row for row in rows); print(len(rows))"
```

Expected: tests PASS and command prints `4006`.

- [ ] **Step 5: Commit typed relationships**

```powershell
git add scripts/story_data/loa_structure.py scripts/story_data/test_loa_structure.py
git commit -S -m "feat: parse typed quest relationships"
git verify-commit HEAD
```

### Task 3: Define and validate the enriched source contract

**Files:**
- Create: `scripts/story_data/story_source_contracts.py`
- Create: `scripts/story_data/test_story_source_contracts.py`
- Modify: `tools/story_generation/contracts.py`

- [ ] **Step 1: Write failing contract validation tests**

Require schema version 2 and exact top-level collections:

```python
SOURCE_KEYS = {
    "schemaVersion",
    "generatedAtUtc",
    "sourceDigest",
    "counts",
    "quests",
    "cutscenes",
    "characters",
    "warnings",
}


class StorySourceContractTests(unittest.TestCase):
    def test_source_contract_rejects_unaccounted_quest_counts(self):
        source = source_fixture()
        source["counts"] = {"quests": 4006, "main": 631, "nonMain": 3374}
        with self.assertRaisesRegex(ValueError, "main \\+ nonMain"):
            validate_story_source(source)
```

- [ ] **Step 2: Verify failure before implementation**

Run:

```powershell
py -3 -m unittest scripts.story_data.test_story_source_contracts -v
```

Expected: FAIL because the validator module does not exist.

- [ ] **Step 3: Implement exact validation and TypedDict mirrors**

Define:

```python
SOURCE_SCHEMA_VERSION = 2


def validate_story_source(value: Any) -> dict[str, Any]:
    # Require exact top-level keys, unique quest/cutscene/character IDs,
    # counts.quests == len(quests), counts.main + counts.nonMain == quests,
    # every evidence/relationship reference resolves, and every quest has
    # one main/non-main classification.
```

Add internal `TypedDict` definitions in
`tools/story_generation/contracts.py` for `StorySourceQuest`,
`QuestRelationship`, `CutsceneSource`, `CharacterCatalogEntry`, and
`StorySourceDocument`.

- [ ] **Step 4: Run contract tests**

```powershell
py -3 -m unittest scripts.story_data.test_story_source_contracts tools.story_generation.tests.test_contracts -v
```

Expected: PASS.

- [ ] **Step 5: Commit the contract**

```powershell
git add scripts/story_data/story_source_contracts.py scripts/story_data/test_story_source_contracts.py tools/story_generation/contracts.py
git commit -S -m "feat: define enriched story source contract"
git verify-commit HEAD
```

### Task 4: Read story-supporting SQLite tables

**Files:**
- Create: `scripts/story_data/story_source_tables.py`
- Create: `scripts/story_data/test_story_source_tables.py`

- [ ] **Step 1: Write read-only database fixture tests**

Create temporary SQLite tables and assert:

```python
catalog = read_story_tables(temp_root)
assert catalog.scene_replays[1000104].cond_quest_id == 202001
assert catalog.quest_zones[202001] == [10201]
assert catalog.quest_alternates[4501990] == [4501101, 4501102]
assert catalog.chinese_messages["sys.friendship.farewell_armen"].startswith("与")
```

Also patch `sqlite3.connect` and assert every URI contains `mode=ro`.

- [ ] **Step 2: Run the missing-module test**

```powershell
py -3 -m unittest scripts.story_data.test_story_source_tables -v
```

Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement focused table readers**

Expose:

```python
@dataclass(frozen=True)
class StoryTableCatalog:
    scene_replays: dict[int, SceneReplayRow]
    quest_zones: dict[int, list[int]]
    quest_alternates: dict[int, list[int]]
    quest_policies: dict[int, QuestPolicyRow]
    npc_rows: dict[int, NpcRow]
    chinese_messages: dict[str, GameMessage]
    korean_messages: dict[str, GameMessage]


def read_story_tables(efgame_root: str | Path) -> StoryTableCatalog:
    # Open only the six required databases in read-only mode and select only
    # fields used by the source contract.
```

- [ ] **Step 4: Run fixture and real-table smoke tests**

```powershell
py -3 -m unittest scripts.story_data.test_story_source_tables -v
py -3 -c "from scripts.story_data.story_source_tables import read_story_tables; c=read_story_tables(r'D:\lostark-extracted\EFGame'); print(len(c.scene_replays), len(c.npc_rows)); assert len(c.scene_replays)==1034"
```

Expected: tests PASS; smoke output starts with `1034`.

- [ ] **Step 5: Commit table readers**

```powershell
git add scripts/story_data/story_source_tables.py scripts/story_data/test_story_source_tables.py
git commit -S -m "feat: read cinematic story tables"
git verify-commit HEAD
```

### Task 5: Parse TriggerMapData and Matinee candidates

**Files:**
- Create: `scripts/story_data/cutscene_structure.py`
- Create: `scripts/story_data/test_cutscene_structure.py`

- [ ] **Step 1: Write binary fixture tests**

Require two independent parsers:

```python
trigger = parse_trigger_map_bytes(trigger_fixture())
assert trigger.units[10001].quest_conditions == [202001]
assert trigger.units[10001].matinee_names == ["10201_04"]
assert trigger.units[10001].dialogue_keys == [
    "scene.10201_04.dialogue_01",
    "scene.10201_04.dialogue_02",
]

matinee = parse_matinee_sync_bytes(matinee_fixture())
assert matinee.entries[0].name == "10201_04"
assert matinee.entries[0].actor_candidates == [20015, 20016]
```

- [ ] **Step 2: Run and confirm failure**

```powershell
py -3 -m unittest scripts.story_data.test_cutscene_structure -v
```

Expected: FAIL because the parser module is missing.

- [ ] **Step 3: Implement file-specific anchored parsing**

Expose:

```python
def parse_trigger_map_bytes(data: bytes) -> TriggerMapDocument:
    # Use CEF/action tokens as block anchors. Keep quest IDs, unit IDs,
    # matinee names, dialogue keys, and original offsets per unit.


def parse_matinee_sync_bytes(data: bytes) -> MatineeSyncDocument:
    # Parse stable names first. Actor IDs and camera fields are optional and
    # carry explicit confidence; missing optional fields never fail parsing.
```

Unknown blocks must be retained as warnings with offsets, not interpreted.

- [ ] **Step 4: Run unit and real-file smoke tests**

```powershell
py -3 -m unittest scripts.story_data.test_cutscene_structure -v
py -3 -c "from pathlib import Path; from scripts.story_data.cutscene_structure import parse_matinee_sync_bytes; p=Path(r'D:\lostark-extracted\EFGame\leveldata1\Common_Extra\MapData\10201\MatineeLocationSyncInfo.loa'); d=parse_matinee_sync_bytes(p.read_bytes()); print([e.name for e in d.entries])"
```

Expected: tests PASS and the real parser prints at least one stable name.

- [ ] **Step 5: Commit cutscene structure parsers**

```powershell
git add scripts/story_data/cutscene_structure.py scripts/story_data/test_cutscene_structure.py
git commit -S -m "feat: parse trigger and matinee story anchors"
git verify-commit HEAD
```

### Task 6: Resolve confirmed cutscenes and Chinese dialogue

**Files:**
- Create: `scripts/story_data/cutscene_resolver.py`
- Create: `scripts/story_data/test_cutscene_resolver.py`

- [ ] **Step 1: Write false-positive and dialogue-order tests**

Model the real `Q201004` ambiguity:

```python
result = resolve_cutscenes(
    quest=quest_fixture(201004, zones=[10212], trigger_units=[10001]),
    scene_replays=[
        scene(1000101, quest=201004, zone=10212, trigger=10001),
        scene(9000101, quest=201004, zone=10418, trigger=10001),
    ],
    trigger_maps=trigger_catalog_fixture(),
    messages=message_fixture(),
)
assert [item.cutscene_id for item in result.confirmed] == ["C1000101"]
assert [item.cutscene_id for item in result.unconfirmed] == ["C9000101"]
assert result.confirmed[0].entries[0].text_zh == "艾伦接住石板。"
```

- [ ] **Step 2: Run the tests**

```powershell
py -3 -m unittest scripts.story_data.test_cutscene_resolver -v
```

Expected: FAIL because `resolve_cutscenes` is missing.

- [ ] **Step 3: Implement compound confirmation**

Implement:

```python
def resolve_cutscenes(...) -> CutsceneResolution:
    # confirmed when:
    # 1) quest + zone + trigger unit match, or
    # 2) one TriggerMap unit references both quest and matinee/scene, or
    # 3) an explicit typed LOA relation points to that scene.
    # CondQuestId alone remains unconfirmed.
```

Create stable entry IDs and resolve Chinese text by exact localization key.
If a confirmed dialogue key is absent in Chinese, raise
`MissingConfirmedCutsceneDialogue`.

- [ ] **Step 4: Run resolver tests**

```powershell
py -3 -m unittest scripts.story_data.test_cutscene_resolver -v
```

Expected: PASS.

- [ ] **Step 5: Commit the resolver**

```powershell
git add scripts/story_data/cutscene_resolver.py scripts/story_data/test_cutscene_resolver.py
git commit -S -m "feat: confirm quest cutscenes and dialogue"
git verify-commit HEAD
```

### Task 7: Build the Chinese character and alias catalog

**Files:**
- Create: `scripts/story_data/character_catalog.py`
- Create: `scripts/story_data/test_character_catalog.py`

- [ ] **Step 1: Write name-source and confidence tests**

```python
catalog = build_character_catalog(table_catalog_fixture())
armen = catalog.resolve_alias("아만")
assert armen.display_name == "艾伦"
assert armen.status == "known"
assert "Armen" in armen.aliases

candidate = infer_character(
    signals=[
        CharacterSignal("sound-token", "armen", "Q202001:dialogue:0001"),
        CharacterSignal("scene-actor", "아만", "C1000104:actor:0001"),
    ],
    catalog=catalog,
)
assert candidate.display_name == "艾伦"
assert candidate.status == "inferred"
assert candidate.confidence >= 0.75
```

- [ ] **Step 2: Run and verify failure**

```powershell
py -3 -m unittest scripts.story_data.test_character_catalog -v
```

Expected: FAIL because the catalog module is missing.

- [ ] **Step 3: Implement deterministic name resolution**

Expose:

```python
def build_character_catalog(tables: StoryTableCatalog) -> CharacterCatalog:
    # Pair Chinese/Korean values by exact localization key, index NPC IDs,
    # normalize sound speaker tokens, and retain aliases internally.


def infer_character(
    signals: list[CharacterSignal],
    catalog: CharacterCatalog,
) -> CharacterCandidate:
    # known for deterministic ID/key joins; inferred only with two
    # independent signals and confidence >= 0.75; otherwise unknown.
```

Add a regression rule that displayed output never uses `阿曼` when the exact
CN catalog resolves `艾伦`.

- [ ] **Step 4: Run character tests**

```powershell
py -3 -m unittest scripts.story_data.test_character_catalog -v
```

Expected: PASS.

- [ ] **Step 5: Commit the catalog**

```powershell
git add scripts/story_data/character_catalog.py scripts/story_data/test_character_catalog.py
git commit -S -m "feat: resolve CN character names and aliases"
git verify-commit HEAD
```

### Task 8: Export and load the full enriched story source

**Files:**
- Create: `scripts/story_data/enrich_story_sources.py`
- Create: `scripts/story_data/test_enrich_story_sources.py`
- Modify: `tools/story_generation/corpus.py`
- Modify: `tools/story_generation/tests/test_corpus.py`
- Modify: `README.md`

- [ ] **Step 1: Write an end-to-end fixture export test**

Assert the command combines canonical JSON and a miniature EFGame tree:

```python
result = enrich_story_sources(canonical_path, efgame_root, output_path)
assert result["counts"] == {
    "quests": 4,
    "main": 1,
    "nonMain": 3,
    "cutscenes": 1,
    "characters": 2,
}
loaded = load_enriched_source(output_path)
assert loaded["quests"][0]["relationships"][0]["type"] == "precede"
```

Assert atomic replacement leaves the old output intact when validation fails.

- [ ] **Step 2: Run the failing export test**

```powershell
py -3 -m unittest scripts.story_data.test_enrich_story_sources -v
```

Expected: FAIL because the enrichment command is missing.

- [ ] **Step 3: Implement the CLI and loader**

Provide:

```python
def enrich_story_sources(
    canonical_path: Path,
    efgame_root: Path,
    output_path: Path,
) -> dict[str, Any]:
    # Load all canonical quests, parse all corresponding LOAs, read tables,
    # resolve cutscenes/characters, validate schema, and atomically replace.


def load_enriched_source(path: str | Path) -> dict[str, Any]:
    return validate_story_source(json.loads(Path(path).read_text("utf-8")))
```

CLI:

```powershell
py -3 -m scripts.story_data.enrich_story_sources `
  --input C:\Users\ADMIN\AppData\Local\Temp\claude-agent-tmp\lostark-quests-verified.json `
  --efgame D:\lostark-extracted\EFGame `
  --output .story-work\story-sources.json
```

- [ ] **Step 4: Run all source tests and full-data enrichment**

```powershell
py -3 -m unittest discover -s scripts/story_data -p "test_*.py" -v
py -3 -m scripts.story_data.enrich_story_sources --input C:\Users\ADMIN\AppData\Local\Temp\claude-agent-tmp\lostark-quests-verified.json --efgame D:\lostark-extracted\EFGame --output .story-work\story-sources.json
py -3 -c "import json; d=json.load(open(r'.story-work\story-sources.json',encoding='utf-8')); assert d['counts']['quests']==4006; assert d['counts']['main']==631; assert d['counts']['nonMain']==3375; print(d['counts'])"
```

Expected: all tests PASS and counts match the current extraction.

- [ ] **Step 5: Document the source command and commit**

Update `README.md` with the exact command, private output location, and the
rule that `.story-work/story-sources.json` is never copied to public assets.

```powershell
git add scripts/story_data/enrich_story_sources.py scripts/story_data/test_enrich_story_sources.py tools/story_generation/corpus.py tools/story_generation/tests/test_corpus.py README.md
git commit -S -m "feat: export enriched cinematic story sources"
git verify-commit HEAD
```

## Plan 1 completion gate

Run:

```powershell
py -3 -m unittest discover -s scripts/story_data -p "test_*.py" -v
py -3 -m unittest discover -s tools/story_generation/tests -p "test_*.py" -v
git diff --check
```

Required evidence:

- Every test passes.
- `.story-work/story-sources.json` validates with exactly 4,006 quests,
  631 main quests, and 3,375 non-main quests.
- Every typed relationship identifies its owning LOA block.
- `Q201004` shared `CondQuestId` candidates are not all confirmed.
- CN alias regression resolves `아만 / Armen / 阿曼` to `艾伦`.
- No public artifact shape has changed yet.
