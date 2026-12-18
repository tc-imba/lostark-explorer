# Quest Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a `quest-export` CLI command that exports every current quest and its complete Chinese/Korean quest-text corpus from an extracted Lost Ark installation.

**Architecture:** A new `LostArk.Archive.Core.Quests` module resolves the extracted layout, scans heuristic LOA keys/references, reads localization and main-group SQLite tables, resolves inferred main-story membership, and produces deterministic JSON models. The CLI remains a thin option-parsing and reporting layer over the Core API.

**Tech Stack:** .NET 8, C# 12, Microsoft.Data.Sqlite, System.Text.Json, xUnit

---

### Task 1: Add the test project and source-layout resolver

**Files:**
- Create: `src/LostArk.Archive.Core.Tests/LostArk.Archive.Core.Tests.csproj`
- Create: `src/LostArk.Archive.Core.Tests/Quests/QuestInstallLayoutTests.cs`
- Create: `src/LostArk.Archive.Core/Quests/QuestInstallLayout.cs`
- Modify: `LostArk.Archive.sln`

- [ ] **Step 1: Write failing layout tests**

Create temporary extracted directory shapes and assert that `QuestInstallLayout.Resolve` accepts either the parent game root or `EFGame`, returns the three required paths, and throws an exception naming a missing resource.

- [ ] **Step 2: Run the tests and verify RED**

Run: `dotnet test src/LostArk.Archive.Core.Tests --filter QuestInstallLayoutTests`

Expected: compilation fails because `QuestInstallLayout` does not exist.

- [ ] **Step 3: Implement the minimal resolver**

Add an immutable record with `EfGameRoot`, `QuestDirectory`, `GameMsgDatabasePath`, and `QuestMainGroupDatabasePath`. Resolve paths with `Path.GetFullPath`, detect an `EFGame` child, and validate each required path.

- [ ] **Step 4: Run the tests and verify GREEN**

Run the same filtered command. Expected: all layout tests pass.

### Task 2: Scan LOA quest keys and references

**Files:**
- Create: `src/LostArk.Archive.Core.Tests/Quests/QuestLoaScannerTests.cs`
- Create: `src/LostArk.Archive.Core/Quests/QuestLoaScanner.cs`
- Create: `src/LostArk.Archive.Core/Quests/QuestLoaInfo.cs`

- [ ] **Step 1: Write failing scanner tests**

Build byte fixtures containing a quest ID at offset 8, null-terminated ASCII `que.<id>.*` keys, duplicates, unrelated strings, and little-endian references to known quest IDs in the final 320 bytes. Assert unique sorted keys/references and rejection of filenames whose ID disagrees with the payload ID.

- [ ] **Step 2: Run tests and verify RED**

Run: `dotnet test src/LostArk.Archive.Core.Tests --filter QuestLoaScannerTests`

Expected: compilation fails because the scanner types do not exist.

- [ ] **Step 3: Implement the minimal scanner**

Extract printable ASCII runs of length four or more, retain keys beginning with `que.<id>.`, and scan every byte in the final 320 bytes for little-endian values contained in the current-ID set. Exclude the current quest ID and return sorted arrays.

- [ ] **Step 4: Run tests and verify GREEN**

Run the same filtered command. Expected: all scanner tests pass.

### Task 3: Classify and read localized quest text

**Files:**
- Modify: `src/LostArk.Archive.Core/LostArk.Archive.Core.csproj`
- Create: `src/LostArk.Archive.Core.Tests/Quests/QuestTextClassifierTests.cs`
- Create: `src/LostArk.Archive.Core.Tests/Quests/QuestDatabaseReaderTests.cs`
- Create: `src/LostArk.Archive.Core/Quests/QuestTextKind.cs`
- Create: `src/LostArk.Archive.Core/Quests/QuestTextClassifier.cs`
- Create: `src/LostArk.Archive.Core/Quests/QuestDatabaseReader.cs`
- Create: `src/LostArk.Archive.Core/Quests/QuestLocalizationRow.cs`
- Create: `src/LostArk.Archive.Core/Quests/QuestMainGroup.cs`

- [ ] **Step 1: Write failing classifier tests, verify RED, implement, and verify GREEN**

Cover title, summary, success, numeric objective, talk, balloon, pop, select/choice, fail, and unknown suffixes.

- [ ] **Step 2: Write failing database tests**

Create fixture SQLite databases with `GameMsg_Chinese`, `GameMsg_Korean`, and `QuestMainGroup`. Assert read-only prefix expansion merges languages by key, preserves sound fallback, excludes other IDs, returns empty text for missing IDs, and reads ordered groups.

- [ ] **Step 3: Verify database RED**

Run: `dotnet test src/LostArk.Archive.Core.Tests --filter QuestDatabaseReaderTests`

Expected: compilation fails because `QuestDatabaseReader` does not exist.

- [ ] **Step 4: Implement the database reader and verify GREEN**

Add `Microsoft.Data.Sqlite` to Core, validate required tables, issue parameterized prefix queries, merge rows using ordinal keys, and honor Chinese/Korean flags. Run filtered tests and then the full test project.

### Task 4: Resolve main-story membership and assemble exports

**Files:**
- Create: `src/LostArk.Archive.Core.Tests/Quests/QuestMainStoryResolverTests.cs`
- Create: `src/LostArk.Archive.Core.Tests/Quests/QuestExporterTests.cs`
- Create: `src/LostArk.Archive.Core/Quests/QuestMainStoryResolver.cs`
- Create: `src/LostArk.Archive.Core/Quests/QuestExportOptions.cs`
- Create: `src/LostArk.Archive.Core/Quests/QuestExportModels.cs`
- Create: `src/LostArk.Archive.Core/Quests/QuestExporter.cs`

- [ ] **Step 1: Write failing main-story tests**

Assert shortest-path membership across a synthetic directed graph, rejection of reverse-edge shortcuts, multiple group membership, deterministic traversal, and endpoint-only fallback with a warning when no path exists.

- [ ] **Step 2: Verify RED, implement resolver, and verify GREEN**

Use breadth-first search with sorted neighbors, record group IDs per quest, and expose warnings for missing paths.

- [ ] **Step 3: Write failing exporter tests**

Build a miniature extracted tree with three LOAs and fixture databases. Assert all-scope/both-language output, main filtering, language filtering, explicit-reference flags, stable sorting, source counts, and atomic replacement.

- [ ] **Step 4: Verify exporter RED, implement, and verify GREEN**

Enumerate numeric LOAs, scan them, read only current-ID localization rows, resolve main membership, build records, serialize JSON, and replace the destination from a temporary sibling path. Run filtered and full tests.

### Task 5: Add the CLI command and documentation

**Files:**
- Modify: `src/LostArk.Archive.Cli/Program.cs`
- Modify: `README.md`

- [ ] **Step 1: Add a failing command smoke test**

Invoke the CLI against a fixture and assert defaults plus invalid option behavior.

- [ ] **Step 2: Verify RED**

Run the filtered smoke test and confirm `quest-export` is unknown.

- [ ] **Step 3: Implement CLI parsing**

Add dispatch and parse `--output`, `--language`, `--scope`, and `--compact`; reject duplicates and unknown options; call `QuestExporter.Export`; print counts.

- [ ] **Step 4: Document usage and caveats**

Explain that main membership is inferred while all-scope current quest IDs are authoritative.

- [ ] **Step 5: Verify GREEN**

Run all tests and a Release build.

### Task 6: Validate against the extracted client

- [ ] **Step 1: Run a real compact export**

Run: `dotnet run --project src\LostArk.Archive.Cli -- quest-export D:\lostark-extracted\EFGame --output "$env:TEMP\lostark-quests.json" --compact`

Expected: 4,006 quests and 110,399 current-quest localization rows.

- [ ] **Step 2: Parse and inspect generated JSON**

Confirm counts and inspect quest `1001003` for title, talk, and sound fields.

- [ ] **Step 3: Run final verification**

Run `dotnet test LostArk.Archive.sln --configuration Release`, `dotnet build LostArk.Archive.sln --configuration Release`, `git diff --check`, and `git status --short`.

Expected: tests pass, build succeeds, diff check is clean, and only intended files are modified.
