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

The Story Explorer generator consumes the full quest-export JSON produced by `quest-export`.
Pass that canonical source explicitly with `--input`; generated public assets are written under
`apps/story-explorer/public/story-data/`.

Build the private schema-v2 cinematic source before generating the movie screenplays:

```powershell
py -3 -m scripts.story_data.enrich_story_sources `
  --input C:\Users\ADMIN\AppData\Local\Temp\claude-agent-tmp\lostark-quests-verified.json `
  --efgame D:\lostark-extracted\EFGame `
  --output .story-work\story-sources.json
```

The enrichment command validates and atomically replaces the output. It combines all 4,006
quests with typed LOA relationships, read-only story tables, confirmed Trigger/SceneReplay
evidence, `cin.*` Chinese cutscene dialogue, and the CN-authoritative character catalog.
`.story-work/story-sources.json` is private source material and must never be copied into
`apps/story-explorer/public/`, a frontend bundle, or release artifacts.

Explicit API mode requires both `API_URL` and an auth file whose `KEY` value is used only in
memory:

```json
{
  "KEY": "<local-proxy-key>"
}
```

```powershell
$env:API_URL = "http://127.0.0.1:8080/v1"
npm run story:auto -- `
  --input D:\story-source\quests.json `
  --auth-file C:\Users\you\.config\lostark-story\auth.json
```

`story:auto` uses the final CLI contract directly: it runs the complete local generation and
verification pipeline itself. It does not accept trusted result files or any other way to inject
pre-claimed test, build, scan, or digest results.

If neither `API_URL` nor `--auth-file` is supplied, the generator safely falls back to the
active Codex provider configuration and its `OPENAI_API_KEY`. It does not modify Codex config or
persist the resolved credential. Supplying only half of the explicit pair fails closed instead
of mixing credential sources.

Loopback endpoints may use HTTP. A non-loopback proxy must use HTTPS and requires an explicit,
per-run opt-in:

```powershell
npm run story:auto -- `
  --input D:\story-source\quests.json `
  --allow-remote-proxy
```

The narrower commands are available for pilot-first generation, full generation, and
credential-free validation:

```powershell
npm run story:pilot -- --input D:\story-source\quests.json
npm run story:generate -- --input D:\story-source\quests.json
npm run story:validate -- --input D:\story-source\quests.json
```

Install the pinned frontend dependencies, validate, and preview the static site locally:

```powershell
npm --prefix apps/story-explorer ci
npm run story:validate -- --input D:\story-source\quests.json
npm --prefix apps/story-explorer test -- --run
npm --prefix apps/story-explorer run build
npm --prefix apps/story-explorer run test:e2e
npm --prefix apps/story-explorer run preview
```

The production `test:e2e` command refuses fixture output and runs against the existing `dist/`
generated by `npm run build`. The separate `test:e2e:fixtures:*` commands are only for isolated
frontend fixtures and are never release gates. For local root preview, leave
`STORY_EXPLORER_BASE` unset as shown above. GitHub Pages validates the real committed 631-quest /
22-storyline / 17,397-evidence public candidate, removes any prior release attestation, builds
once with the repository base path, and runs candidate-compatible browser tests at that project
base against the exact production output. Only after candidate validation, tests, build, E2E,
the full secret scan, and digest verification pass does CI create and insert a matching
`publishable: true` attestation for deployment.

Credential files, `.story-cache/`, `.story-work/`, raw responses, and local run reports are
private and ignored. Never place them under `apps/story-explorer/public/` or `dist/`. Public
generated story JSON/Markdown, manifests, audits, and release attestations remain versionable.
The browser and GitHub Pages workflow validate and publish static artifacts only; they receive
no model credentials and make no model calls.
