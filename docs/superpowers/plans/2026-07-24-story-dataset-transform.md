# Lost Ark Chinese Story Dataset Transformation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Convert the verified bilingual quest export into a compact Chinese-only JSONL corpus plus a main-story writing/video corpus.

**Architecture:** A standalone Python standard-library transformer reads the source JSON once, cleans game markup, classifies narrative material, and writes deterministic UTF-8 JSONL. Pure transformation helpers are covered by `unittest`; an integration test exercises both outputs from a small fixture before the real 4,006-quest export runs.

**Tech Stack:** Python 3.11 standard library (`json`, `html`, `re`, `argparse`, `unittest`), JSON Lines.

---

## File map

- Create `scripts/story_data/transform_quests.py`: text cleanup, material classification, speaker aliasing, record conversion, CLI, and JSONL writing.
- Create `scripts/story_data/test_transform_quests.py`: unit and integration coverage for the transformation contract.
- Generate `C:/Users/ADMIN/AppData/Local/Temp/claude-agent-tmp/lostark-story-all.zh.jsonl`: all quests in minimal Chinese-only form.
- Generate `C:/Users/ADMIN/AppData/Local/Temp/claude-agent-tmp/lostark-story-main.zh.jsonl`: inferred main-story quests in writing/video form.
- Generate `C:/Users/ADMIN/AppData/Local/Temp/claude-agent-tmp/lostark-story-dataset-readme.zh.md`: concise schema and usage notes.

### Task 1: Lock the cleanup and classification contract

**Files:**
- Create: `scripts/story_data/test_transform_quests.py`
- Test: `scripts/story_data/test_transform_quests.py`

- [ ] **Step 1: Write failing cleanup tests**

Test that `clean_text()` keeps Chinese text while converting `<br>` and `</next>` to paragraph breaks, stripping formatting tags and images, replacing `<$PCname/>` with `主角`, replacing action macros with `（动作）`, removing hotkey macros, decoding entities, and normalizing whitespace.

- [ ] **Step 2: Run the focused test and verify RED**

Run: `py -3 -m unittest scripts.story_data.test_transform_quests.CleanTextTests -v`

Expected: import failure because `scripts.story_data.transform_quests` does not exist.

- [ ] **Step 3: Implement the minimum cleanup helper**

Create `clean_text(value: str) -> str` using compiled case-insensitive regular expressions and `html.unescape`. Preserve paragraph boundaries as `\n`, collapse horizontal whitespace, collapse three or more newlines to two, and strip the result.

- [ ] **Step 4: Run the cleanup tests and verify GREEN**

Run: `py -3 -m unittest scripts.story_data.test_transform_quests.CleanTextTests -v`

Expected: all cleanup tests pass.

### Task 2: Build minimal and writing-oriented quest records

**Files:**
- Modify: `scripts/story_data/transform_quests.py`
- Modify: `scripts/story_data/test_transform_quests.py`

- [ ] **Step 1: Write failing record-conversion tests**

Use a fixture containing title, summary, objectives, generic and meaningful success text, talk choices, spoken dialogue, balloons, popups, Korean text, localization keys, sound IDs, and empty fields. Assert this all-quest shape:

```json
{"id":105001,"main":true,"groups":[10],"next":[105002],"title":"洛恒戴尔港口","summary":"剧情摘要","beats":["调查魔力"],"dialogue":["对白"],"choices":["询问方舟。"],"visuals":["魔力球裂开。"],"outcome":"获得入港许可证"}
```

Assert the main-story shape uses `arc`, `premise`, `plot`, and structured `script` entries whose values are Chinese-only; speaker identities become stable per-quest aliases such as `角色1`. Assert generic `任务成功`, UI-only notices, duplicate strings, Korean, source paths, localization keys, and raw sound IDs are absent.

- [ ] **Step 2: Run record tests and verify RED**

Run: `py -3 -m unittest scripts.story_data.test_transform_quests.RecordConversionTests -v`

Expected: failure because record conversion functions are missing.

- [ ] **Step 3: Implement minimal record conversion**

Implement `to_minimal_record(quest)` and `to_writing_record(quest)`. Keep explicitly referenced objectives plus useful unreferenced objectives, deduplicate while preserving order, classify player-action phrases into `choices`, retain `talk` and `balloon` as dialogue, retain narrative `popup`/`other` text as visuals, omit UI material by macro and gameplay-notice patterns, and keep a non-generic success as `outcome`. Omit empty optional properties.

- [ ] **Step 4: Run record tests and verify GREEN**

Run: `py -3 -m unittest scripts.story_data.test_transform_quests.RecordConversionTests -v`

Expected: all record tests pass.

### Task 3: Add deterministic two-file export

**Files:**
- Modify: `scripts/story_data/transform_quests.py`
- Modify: `scripts/story_data/test_transform_quests.py`

- [ ] **Step 1: Write a failing integration test**

Write a two-quest temporary input, run `transform_file(input_path, all_path, main_path)`, and assert the all file has two valid JSON lines while the main file has only the inferred-main quest. Assert UTF-8 Chinese is emitted directly (`ensure_ascii=False`) and each line is compact JSON.

- [ ] **Step 2: Run the integration test and verify RED**

Run: `py -3 -m unittest scripts.story_data.test_transform_quests.ExportIntegrationTests -v`

Expected: failure because `transform_file` is missing.

- [ ] **Step 3: Implement exporter and CLI**

Add `transform_file()` with source-shape validation, atomic temporary output files, deterministic compact serialization, counters, and cleanup on error. Add CLI arguments `--input`, `--all-output`, `--main-output`, and `--readme-output`; write a Chinese schema guide describing ordering limits and the inferred nature of main-story membership.

- [ ] **Step 4: Run the complete script test suite**

Run: `py -3 -m unittest discover -s scripts/story_data -p 'test_*.py' -v`

Expected: all tests pass with no errors.

### Task 4: Transform and validate the real dataset

**Files:**
- Generate: `C:/Users/ADMIN/AppData/Local/Temp/claude-agent-tmp/lostark-story-all.zh.jsonl`
- Generate: `C:/Users/ADMIN/AppData/Local/Temp/claude-agent-tmp/lostark-story-main.zh.jsonl`
- Generate: `C:/Users/ADMIN/AppData/Local/Temp/claude-agent-tmp/lostark-story-dataset-readme.zh.md`

- [ ] **Step 1: Run the real transformation**

Run `py -3 scripts/story_data/transform_quests.py` with the verified input and the three exact output paths above.

Expected: 4,006 all-quest records and 631 inferred-main records.

- [ ] **Step 2: Validate every emitted line and the content contract**

Parse every JSONL line; assert unique quest IDs, expected record counts, no `korean`, `sourcePath`, localization key, `<FONT`, `<img`, `S_Dialog_`, or game hotkey residue, and no Hangul characters in serialized output. Verify all main IDs are present in the all dataset and marked `main: true`.

- [ ] **Step 3: Report output sizes and representative records**

Measure the three files and inspect representative main/non-main records to confirm the schema is useful for retrieval, screenplay adaptation, and shot planning.

## Self-review

- Spec coverage: both selected datasets, Chinese-only cleanup, story-relevant filtering, AI-oriented schemas, deterministic generation, and real-data validation are covered.
- Placeholder scan: no deferred implementation or unspecified error-handling steps remain.
- Type consistency: cleanup returns strings; both conversion functions return JSON objects; exporter consumes the verified root `quests` array and writes one object per line.
