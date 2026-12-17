# Lost Ark Explorer

Standalone Lost Ark archive explorer toolkit.
<img width="1221" height="1029" alt="image" src="https://github.com/user-attachments/assets/cf34d771-0d77-471f-bc59-2df04a0ed848" />

## Download
[Download the standalone release here](https://github.com/Poyoanon/lostark-explorer/releases)

Current archive crypto coverage includes `NAEU` / `CN` / `KR` for `.lpk`, plus `NAEU` / `CN` / `KR` payload keys for `.ipk`.

## Project layout

- `src/LostArk.Archive.Core`: core archive parsing code.
- `src/LostArk.Archive.Cli`: command-line entrypoint for validation and automation.
- `src/LostArk.Archive.Gui`: GUI explorer for `.lpk` / `.ipk` / `.upk` / `.bnk`.
- `scripts/build_artifacts.sh`: local/CI artifact build script.

## Prerequisites (local)

Required tools:

- `dotnet` SDK 8.0+

Optional tools:

- `appimagetool` (only needed if you want a Linux `.AppImage`)

Arch example:
```bash
paru -S --needed dotnet-sdk-8.0
paru -S --needed appimagetool-bin
```

## Current commands

CLI inspect:

```bash
dotnet run --project src/LostArk.Archive.Cli -- inspect data1.lpk
dotnet run --project src/LostArk.Archive.Cli -- inspect research/99JHRKRYZV4O6ZIX3DWD3DIWD.bnk
```

Quest text export from an extracted game tree:

```powershell
dotnet run --project src/LostArk.Archive.Cli -- quest-export D:\lostark-extracted\EFGame `
  --output quests.json `
  --language both `
  --scope all
```

The exporter uses current numeric quest `.loa` files as the quest set, then includes every
`que.<quest-id>.*` row from `EFTable_GameMsg.db`. This captures titles, summaries, objectives,
NPC conversations, balloons, pop-ups, choices, success/failure text, and Wwise sound event names.
Use `--scope main` to keep inferred main-story paths from `EFTable_QuestMainGroup.db`; main-story
membership is heuristic because raw LOA quest references do not identify relationship direction.
Use `--language chinese` or `--language korean` for a single language and `--compact` for smaller JSON.
For source safety, the output path must be outside the selected `EFGame` directory. Localization row
counts represent merged localization keys, not the sum of physical rows across language tables.

CLI patch:

```bash
dotnet run --project src/LostArk.Archive.Cli -- patch font.lpk \
  --replace "Exuberance.ttf=/path/to/Exuberance.ttf" \
  --replace "Monarcha.ttf=/path/to/Monarcha.ttf" \
  --in-place

dotnet run --project src/LostArk.Archive.Cli -- patch /path/to/file.ipk \
  --file /path/to/replacement.png \
  --in-place
```

Patch notes:

- `.lpk` `--replace` matching order is:
  - exact entry path
  - exact file name
  - path substring (must resolve to a single match)
- `.ipk` patching requires the input archive file name to match the original game file name
  because key derivation includes the file name.
- `.ipk` patching now enforces this: output file name must match the input file name.
  - Default non-in-place output path is `patched/<original-filename>.ipk`.
- Patch safety guard:
  - replacement content kind must match the original entry kind (for example PNG->PNG, TTF->TTF).

GUI explorer:

```bash
dotnet run --project src/LostArk.Archive.Gui -- research/data1.lpk
```

In the GUI:

- `Patch Selected` lets you select an exact file entry from the tree and replace it using a file picker.
  - `.lpk` output: `patched/<archive>_patched.lpk`
  - `.ipk` output: `patched/<original-filename>.ipk` (filename preserved by design)
- `Extract Selected` exports the selected file or selected folder subtree.
- `Extract All` exports all entries in the currently opened archive.
- `.bnk` support:
  - decrypts Lost Ark Wwise soundbanks using the archived Steam/RU/JP/TW/CN audio keys
  - parses `BKHD` / `DIDX` / `DATA` sections
  - extracts embedded Wwise `.wem` files from the soundbank
- `Index Archive Folder` scans a folder for `.ipk` and `.upk` files and shows deobfuscated names.
- The folder index accepts Lost Ark root, `EFGame`, `Movies`, or `ExtRes`.
- `Search` filters indexed results by deobfuscated name, original file name, and path.
- Large folder-index views are capped to the first 5000 matched files in-tree for responsiveness.
- `Open Selected Indexed Archive` jumps from an indexed result into normal archive mode.
- Indexed `.ipk` items can be expanded in index mode; selecting `[Decoded Payload]` shows PNG/JPG/BK2/TXT preview directly.
- `.upk` supports PNG previews/extraction via:
  - embedded PNG stream scan (raw PNG streams only)

## Build artifacts

Use the packaging script to produce:

- Windows standalone `.exe`
- optional Linux `.AppImage` when `appimagetool` is available
- (default) clean `artifacts/` first so only current outputs remain

```bash
scripts/build_artifacts.sh
```

Artifact naming defaults to the repo `Version` in `Directory.Build.props`, for example:

- `LostArkExplorer-linux-x64-v1.1.0.AppImage`
- `LostArkExplorer-win-x64-v1.1.0.exe`

Keep old artifacts instead of cleaning:

```bash
CLEAN_ARTIFACTS=0 scripts/build_artifacts.sh
```

Force the script to fail if AppImage packaging is unavailable or fails:

```bash
APPIMAGE_REQUIRED=1 scripts/build_artifacts.sh
```

## IPK decryption notes

- IPK payload detection/decryption uses the original logical path convention:
  - `EXT://EXTRES\...`
  - `EXT://MOVIES\...`
- If you open copied IPK files outside the game directory, Lost Ark Explorer also tries
  logical prefixes indexed from your local install tree.
- Auto-detected game roots:
  - `~/.steam/steam/steamapps/common/Lost Ark`
  - `~/.local/share/Steam/steamapps/common/Lost Ark`
  - `C:\Program Files (x86)\Steam\steamapps\common\Lost Ark`
  - `C:\Program Files\Steam\steamapps\common\Lost Ark`
  - `C:\Program Files\Smilegate\Games\LOST ARK`
  - `<drive>:\WeGameApps\rail_apps\lostark(2000811)`
- On Windows, additional Steam libraries are also discovered from
  `steamapps\libraryfolders.vdf`.
- Optional override (useful for custom install locations):

```bash
export LOSTARK_GAME_ROOT="/path/to/Lost Ark"
```

## UPK PNG preview notes

- Lost Ark Explorer first scans the UPK directly for embedded PNG streams and exposes them
  as browsable/extractable entries.
- If no PNG entries are discovered, that UPK likely stores textures as serialized/compressed
  Unreal assets instead of raw PNG streams.

## BNK / audio notes

- Lost Ark `.bnk` and standalone `.wem` files in `WwiseAudio/` are wrapped with a Lost Ark-specific xor layer.
- Lost Ark Explorer removes that wrapper for `.bnk` files and exports embedded `.wem` payloads.
- Exported `.wem` files are valid Wwise media, but they are not automatically transcoded to a more common format such as `.ogg` / `.mp3`.
- To convert extracted `.wem` files to a more usable format, use [ww2ogg](https://github.com/hcs64/ww2ogg).
- To play `.wem` files directly, or to use a broader game-audio playback/conversion toolchain, use [vgmstream](https://vgmstream.org/).

## Mini DB preview

- For LPK DB-like entries (`packed_size == 0`), the GUI can decrypt SQLite payloads
  and show:
  - table list
  - row counts (first 12 tables)
  - first table column list

## LOA heuristic preview

- For LPK `.loa` entries, the GUI provides a heuristic visualization panel with:
  - decoded size and header hex view
  - extracted ASCII / UTF-16 strings
  - likely resource-key and path-like strings
  - namespace-prefix frequency hints (useful for browsing LOA internals)

## Other version support
- If you'd like this tool to support other versions beyond the currently wired `NAEU` / `CN` / `KR` combinations, I would still need that version's LPK Blowfish/DB keys and a representative IPK folder layout. I don't have the capability to pull those on my own.

## Story Explorer generation

The schema-v2 Story Explorer exports the complete cinematic corpus:

- 4,006 classified quests.
- 631 main quests across 22 naturally ordered main movie screenplays.
- 3,375 non-main quests, including 3,178 cited narrative summaries.
- 1,775 side-story movie screenplays.
- 1,034 cutscene shards, including all 415 confirmed cutscenes and 2,698
  non-empty Chinese dialogue entries.
- 39,342 explainable side-to-main matches. Only confirmed/high matches are
  shown as default supplemental suggestions.

The screenplay content removes gameplay instructions. Quest, cutscene, and
supplement records remain available as references in the right-side panel.
Every shot includes source provenance and character analysis; public Chinese
names come from the CN character catalog.

Install the pinned frontend dependencies once:

```powershell
npm --prefix apps/story-explorer ci
```

Run the complete source, generation, validation, build, production E2E,
secret-scan, digest, attestation, and atomic-publication pipeline:

```powershell
npm run story:auto-full -- `
  --input C:\Users\ADMIN\AppData\Local\Temp\claude-agent-tmp\lostark-quests-verified.json `
  --efgame D:\lostark-extracted\EFGame `
  --output apps\story-explorer\public\story-data `
  --work-dir .story-work `
  --cache-dir .story-cache
```

This command enriches the private source as
`.story-work\story-sources.json`, generates the complete candidate, mounts it
for frontend verification, and atomically promotes both
`apps\story-explorer\public\story-data` and
`apps\story-explorer\dist` only after every gate passes. A failed gate leaves
the previous public and production trees unchanged.

Successful output ends with:

```text
quests=4006 / 4006; main=631 / 631; storylines=22 / 22; nonMainClassified=3375 / 3375; candidate=true; promoted=true
```

### Resume and targeted invalidation

Rerun the identical `story:auto-full` command after an interruption. Validated
source, main, summary, screenplay, and match cache entries are reused; private
work files are never promoted.

To regenerate only main storyline 1 while reusing every unrelated cache:

```powershell
npm run story:auto-full -- `
  --input C:\Users\ADMIN\AppData\Local\Temp\claude-agent-tmp\lostark-quests-verified.json `
  --efgame D:\lostark-extracted\EFGame `
  --output apps\story-explorer\public\story-data `
  --work-dir .story-work `
  --cache-dir .story-cache `
  --invalidate main:1
```

To regenerate a side quest summary, its side screenplay, and its main-story
matching together:

```powershell
npm run story:auto-full -- `
  --input C:\Users\ADMIN\AppData\Local\Temp\claude-agent-tmp\lostark-quests-verified.json `
  --efgame D:\lostark-extracted\EFGame `
  --output apps\story-explorer\public\story-data `
  --work-dir .story-work `
  --cache-dir .story-cache `
  --invalidate side-quest:105103 `
  --invalidate side-story:S105103 `
  --invalidate side-match:S105103
```

Supported full-pipeline invalidation prefixes are:

- `main:<storyline-id>`
- `side-quest:<quest-id>`
- `side-story:<side-story-id>`
- `side-match:<side-story-id>`

Use `--no-cache` only when intentionally rebuilding every generated item.

### Validation and local preview

Validate existing schema-v2 artifacts without regeneration:

```powershell
npm run story:validate-full -- `
  --source .story-work\story-sources.json `
  --output apps\story-explorer\public\story-data
```

Build, run production-artifact E2E, and preview locally:

```powershell
npm --prefix apps/story-explorer test -- --run
npm --prefix apps/story-explorer run typecheck
npm --prefix apps/story-explorer run build
npm --prefix apps/story-explorer run test:e2e
npm --prefix apps/story-explorer run preview
```

Production `test:e2e` refuses fixture output and validates schema version 2,
the exact 4,006/631/22/3,375 snapshot, every narrative summary, every side
screenplay path, and evidence for every default supplement recommendation.
The separate `test:e2e:fixtures:*` commands are only isolated frontend tests.

GitHub Pages removes any committed release attestation before candidate
checks, builds once with the repository project base, runs production E2E
against those exact bytes, and creates a new schema-v2
`publishable: true` attestation only after all measured gates pass.

`.story-work/`, `.story-cache/`, raw source exports, credentials, raw
responses, and local run reports are private. Never place them under
`apps/story-explorer/public/` or `dist/`. Public JSON/Markdown, manifests,
audits, and release attestations contain public projections only.
