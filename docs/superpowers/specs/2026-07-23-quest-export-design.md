# Quest Export Design

## Goal

Add a repeatable command-line export that turns an extracted Lost Ark `EFGame` tree into a research-friendly JSON corpus containing every current quest and all directly associated localized quest text.

## Scope

The exporter accepts either the game root or the `EFGame` directory and discovers:

- `data1/Common_Extra/XMLData/Quest/*.loa`
- `data2/EFGame_Extra/ClientData/TableData/EFTable_GameMsg.db`
- `data2/EFGame_Extra/ClientData/TableData/EFTable_QuestMainGroup.db`

Each `.loa` filename is the authoritative set of current quest IDs. For each ID, the exporter selects every localization row whose key starts with `que.<id>.`. This deliberately includes computed dialogue keys that are not stored literally in the `.loa` payload.

Version 1 does not infer NPC, item, or quest-note relationships from untyped integers in `.loa`. Those joins would create false positives until a typed LOA serializer is understood.

## Approaches Considered

1. Export only strings extracted from `.loa`. This is simple but misses most conversations, balloons, and pop-up text.
2. Export every `que.*` localization row. This includes obsolete rows for quests absent from the current client.
3. Use current `.loa` IDs as the quest set and expand each ID by localization prefix. This is the selected approach because it combines current-content filtering with complete quest-text coverage.

## Architecture

`LostArk.Archive.Core.Quests` contains focused components:

- `QuestInstallLayout` resolves and validates source paths.
- `QuestLoaScanner` reads a quest ID, explicit localization keys, and quest-ID references from a `.loa` payload.
- `QuestTextClassifier` maps localization-key suffixes to stable categories such as title, summary, talk, balloon, objective, choice, and failure.
- `QuestDatabaseReader` reads Chinese and Korean `GameMsg` tables and main-group endpoint rows from SQLite in read-only mode.
- `QuestMainStoryResolver` preserves serialized quest-reference direction and finds a shortest path between each declared main-group endpoint. Because a heuristic scanner cannot name each relationship field, membership is labeled inferred.
- `QuestExporter` combines the sources into immutable export models and writes JSON.

The CLI exposes:

```text
quest-export <game-root-or-EFGame> [--output <file>] [--language both|chinese|korean] [--scope all|main] [--compact]
```

Defaults are both languages, all quests, indented JSON, and `quest-export.json` in the current directory.

## Output

The document records source paths, counts, main-story resolution warnings, and quest records. Each quest contains:

- quest ID and source `.loa` path
- inferred main-story membership and group IDs
- referenced quest IDs
- explicit localization keys found in `.loa`
- every same-prefix localization row
- text kind, Chinese/Korean message, sound event, and explicit-reference flag

Text rows are sorted by key and quests by numeric ID so exports are deterministic apart from the generation timestamp and source/output paths.

## Error Handling

The command fails with an actionable message when required directories, databases, tables, or language selections are missing. Missing localization rows for an individual quest do not fail the export; the quest remains present with an empty text list. A failed main-group path produces a warning and retains both endpoint quests as inferred main members.

The database is opened read-only. Output paths inside `EFGame` are rejected so extracted source data cannot be overwritten. Output is written as readable UTF-8 to a temporary sibling file and atomically moved into place only after serialization succeeds.

## Testing

Tests use temporary `.loa` fixtures and SQLite databases to cover:

- install-layout resolution and validation
- LOA key/reference extraction
- text classification
- Chinese/Korean prefix expansion
- main-group path resolution and warning fallback
- language and scope filtering
- end-to-end deterministic JSON generation
- CLI option parsing through the public Core API where practical

The implementation follows test-driven development: each public behavior receives a failing test before production code.

## Non-goals

- Modifying game files or archives
- Decoding typed stage/objective fields beyond string and reference discovery
- Exporting or transcoding voice audio
- Joining NPC/item names from untyped numeric values
- Adding a GUI workflow in version 1
