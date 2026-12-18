# Video Generation Dataset Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Index the external Lost Ark recordings, create timecoded narrative segments, align them to screenplay shots, and export a provenance-rich JSONL dataset suitable for future video-generation models.

**Architecture:** Add a separate read-only video package that uses explicit `ffmpeg/ffprobe` executables, deterministic catalogs, sampled frames, replaceable observation providers, monotonic narrative alignment, and static dataset exports. The story pipeline remains independent and publishable when video tooling or footage is missing.

**Tech Stack:** Python 3.11 standard library, FFmpeg/FFprobe 8.x command line, optional OCR/vision observations, unittest, React 19, TypeScript, Vitest, Vite, Playwright.

**Repository rule:** Do not create commits or push unless the user explicitly requests it. Never modify, move, truncate, or transcode source videos in place.

---

## File structure

- Create `tools/video_dataset/__init__.py`: package marker and schema versions.
- Create `tools/video_dataset/contracts.py`: video catalog, segment, alignment, and generation-record validators.
- Create `tools/video_dataset/tooling.py`: explicit media-tool resolution and subprocess runner.
- Create `tools/video_dataset/catalog.py`: stable-file discovery, hashing, and ffprobe metadata.
- Create `tools/video_dataset/segments.py`: scene detection and sampled-frame extraction.
- Create `tools/video_dataset/observations.py`: human/AI observation records and optional OCR adapter.
- Create `tools/video_dataset/alignment.py`: filename hints, dialogue matching, and monotonic shot alignment.
- Create `tools/video_dataset/export.py`: JSON/JSONL and per-shot static exports.
- Create `tools/video_dataset/cli.py`: `index`, `segment`, `align`, `export`, and `all` commands.
- Create `tools/video_dataset/tests/`: focused unit and integration fixtures.
- Modify `tools/story_generation/export.py`: advertise optional video artifacts in the root manifest.
- Modify `apps/story-explorer/src/types.ts`: video-reference contracts.
- Modify `apps/story-explorer/src/CinematicApp.tsx`: lazy-load per-shot video references.
- Modify `apps/story-explorer/src/components/ScreenplayView.tsx`: collapsed video references.
- Modify `.gitignore`: ignore source-derived frames, local tool downloads, and temporary video work.

### Task 1: Add media tooling contracts and preflight

**Files:**
- Create: `tools/video_dataset/__init__.py`
- Create: `tools/video_dataset/tooling.py`
- Create: `tools/video_dataset/contracts.py`
- Create: `tools/video_dataset/tests/__init__.py`
- Create: `tools/video_dataset/tests/test_tooling.py`
- Create: `tools/video_dataset/tests/test_contracts.py`

- [ ] **Step 1: Write failing executable-resolution tests**

```python
def test_resolves_ffmpeg_and_ffprobe_from_explicit_directory(tmp_path):
    touch_exe(tmp_path / "ffmpeg.exe")
    touch_exe(tmp_path / "ffprobe.exe")
    tools = resolve_media_tools(tmp_path)
    assert tools.ffmpeg == tmp_path / "ffmpeg.exe"
    assert tools.ffprobe == tmp_path / "ffprobe.exe"


def test_missing_tools_reports_both_names(tmp_path):
    with self.assertRaises(VideoToolError) as error:
        resolve_media_tools(tmp_path)
    assert "ffmpeg.exe" in str(error.exception)
    assert "ffprobe.exe" in str(error.exception)
```

- [ ] **Step 2: Run tests and verify RED**

```powershell
py -3 -B -m unittest tools.video_dataset.tests.test_tooling tools.video_dataset.tests.test_contracts -v
```

Expected: import failure because the package is absent.

- [ ] **Step 3: Implement explicit tool resolution**

```python
@dataclass(frozen=True)
class MediaTools:
    ffmpeg: Path
    ffprobe: Path


def resolve_media_tools(directory: Path | None) -> MediaTools:
    names = ("ffmpeg.exe", "ffprobe.exe")
    if directory is not None:
        paths = [directory / name for name in names]
    else:
        paths = [
            Path(value)
            for name in ("ffmpeg", "ffprobe")
            if (value := shutil.which(name))
        ]
    if len(paths) != 2 or any(not path.is_file() for path in paths):
        raise VideoToolError(
            "video processing requires ffmpeg.exe and ffprobe.exe"
        )
    return MediaTools(ffmpeg=paths[0], ffprobe=paths[1])
```

- [ ] **Step 4: Implement schema validators**

Add validators for:

- catalog schema version and unique video IDs;
- non-negative duration;
- `0 <= startMs < endMs <= durationMs`;
- known segment usage values;
- alignment references to existing shot IDs;
- reviewed/high-confidence status rules.

- [ ] **Step 5: Run tests and verify GREEN**

Run the command from Step 2. Expected: all tests pass.

### Task 2: Discover stable videos and build the catalog

**Files:**
- Create: `tools/video_dataset/catalog.py`
- Create: `tools/video_dataset/tests/test_catalog.py`

- [ ] **Step 1: Write failing discovery tests**

```python
def test_discovers_old_mp4_and_skips_m4s_and_recent_files(tmp_path):
    old = create_file(tmp_path / "【遗忘之地】《1-上古遗迹》.mp4")
    set_age(old, seconds=600)
    recent = create_file(tmp_path / "downloading.mp4")
    set_age(recent, seconds=5)
    create_file(tmp_path / "video-part.m4s")

    result = discover_videos(tmp_path, stable_age_seconds=60)

    assert [item.path.name for item in result.completed] == [
        "【遗忘之地】《1-上古遗迹》.mp4"
    ]
    assert {item.reason for item in result.skipped} == {
        "temporary-extension",
        "recently-modified",
    }
```

- [ ] **Step 2: Run the test and verify RED**

```powershell
py -3 -B -m unittest tools.video_dataset.tests.test_catalog -v
```

- [ ] **Step 3: Implement deterministic discovery and IDs**

Use case-insensitive `.mp4` inclusion, `.m4s` exclusion, modification-age
gating, SHA-256 content hashes, and:

```python
video_id = "video-" + sha256_bytes(relative_path.casefold())[:16]
```

Store both path-derived ID and content digest so renamed duplicate videos can
be detected.

- [ ] **Step 4: Add ffprobe metadata**

Invoke:

```powershell
ffprobe.exe -v error -print_format json -show_format -show_streams source.mp4
```

Record duration, width, height, average frame rate, codecs, audio streams, and
container tags. The subprocess receives an argument list, never a shell-built
command.

- [ ] **Step 5: Run tests and verify GREEN**

Run the command from Step 2. Expected: pass.

### Task 3: Add the video CLI and read-only index command

**Files:**
- Create: `tools/video_dataset/cli.py`
- Create: `tools/video_dataset/tests/test_cli.py`

- [ ] **Step 1: Write the failing CLI parser test**

```python
args = parser().parse_args([
    "index",
    "--video-root",
    r"D:\lostark-videos\传奇冒险家大摩羯\方舟",
    "--output",
    ".story-work/video-dataset",
    "--ffmpeg-dir",
    ".story-tools/ffmpeg/bin",
])
assert args.mode == "index"
assert args.stable_age_seconds == 60
```

- [ ] **Step 2: Run and verify RED**

```powershell
py -3 -B -m unittest tools.video_dataset.tests.test_cli -v
```

- [ ] **Step 3: Implement modes and arguments**

Modes:

```text
index
segment
align
export
all
```

Arguments:

```text
--video-root
--output
--story-data
--ffmpeg-dir
--stable-age-seconds
--video-id
--observations
```

Default output is `.story-work/video-dataset`.

- [ ] **Step 4: Run and verify GREEN**

Run the command from Step 2. Expected: pass.

### Task 4: Detect scene boundaries and sample reference frames

**Files:**
- Create: `tools/video_dataset/segments.py`
- Create: `tools/video_dataset/tests/test_segments.py`
- Modify: `.gitignore`

- [ ] **Step 1: Write failing command-generation and parser tests**

```python
def test_builds_read_only_scene_detection_command():
    command = scene_detection_command(
        tools,
        Path("source.mp4"),
        threshold=0.35,
    )
    assert "-filter:v" in command
    assert "select='gt(scene,0.35)',showinfo" in command
    assert command[-1] == "-"


def test_builds_ordered_segments_from_scene_times():
    assert segments_from_boundaries(60_000, [10_000, 35_000]) == [
        (0, 10_000),
        (10_000, 35_000),
        (35_000, 60_000),
    ]
```

- [ ] **Step 2: Run and verify RED**

```powershell
py -3 -B -m unittest tools.video_dataset.tests.test_segments -v
```

- [ ] **Step 3: Implement scene detection**

Run FFmpeg with no output media write:

```text
-filter:v select='gt(scene,0.35)',showinfo -f null -
```

Parse `pts_time`. Merge boundaries closer than 800 ms and split any remaining
segment longer than 30 seconds into deterministic 15-second review windows.

- [ ] **Step 4: Extract sampled frames outside the source tree**

For each segment extract:

- first narrative-safe frame;
- midpoint frame;
- final frame.

Write JPEGs under:

```text
.story-work/video-dataset/frames/<video-id>/<segment-id>/
```

Use `-ss`, `-frames:v 1`, and scale width to 960 while preserving aspect
ratio. Never write beside the source video.

- [ ] **Step 5: Ignore derived local assets**

Add:

```gitignore
.story-tools/
.story-work/video-dataset/frames/
.story-work/video-dataset/contact-sheets/
```

- [ ] **Step 6: Run tests and verify GREEN**

Run the command from Step 2. Expected: pass.

### Task 5: Add human/AI visual observation records

**Files:**
- Create: `tools/video_dataset/observations.py`
- Create: `tools/video_dataset/tests/test_observations.py`

- [ ] **Step 1: Write failing observation-contract tests**

```python
def test_reviewed_observation_requires_timecode_and_frame():
    observation = {
        "segmentId": "seg-video-a-0001",
        "startMs": 1000,
        "endMs": 5000,
        "referenceFramePaths": ["frames/a/1.jpg"],
        "subtitleZh": ["我是贝拉……"],
        "visibleCharacters": ["贝拉", "冒险家"],
        "actionsZh": ["贝拉从光芒中现身。"],
        "usage": "usable",
        "reviewStatus": "reviewed",
        "confidence": 1.0,
        "method": "human-or-agent-review",
    }
    assert validate_observation(observation) == []
```

- [ ] **Step 2: Run and verify RED**

```powershell
py -3 -B -m unittest tools.video_dataset.tests.test_observations -v
```

- [ ] **Step 3: Implement observation records**

Support:

```python
USAGE_VALUES = {
    "usable",
    "gameplay-heavy",
    "duplicate",
    "commentary",
    "unresolved",
}
```

Fields include subtitles, visible characters, actions, location, lighting,
camera scale/movement, HUD/commentary/watermark flags, confidence, method,
reviewer, and review timestamp.

- [ ] **Step 4: Export a review worksheet**

Generate:

```text
.story-work/video-dataset/review/<video-id>.json
```

with empty observation fields and concrete frame paths. This is the interface
for manual review, local OCR, or a future multimodal model.

- [ ] **Step 5: Run tests and verify GREEN**

Run the command from Step 2. Expected: pass.

### Task 6: Align video observations to screenplay shots

**Files:**
- Create: `tools/video_dataset/alignment.py`
- Create: `tools/video_dataset/tests/test_alignment.py`

- [ ] **Step 1: Write failing exact-dialogue and monotonic-order tests**

```python
def test_exact_dialogue_aligns_beatrice_segment_to_prologue_shot():
    result = align_segments(
        shots=[shot("shot-0-001", ["我是贝拉……"])],
        segments=[segment("seg-1", ["我是贝拉……"], 1000, 5000)],
        filename_hints=["遗忘之地"],
    )
    assert result[0]["shotId"] == "shot-0-001"
    assert result[0]["confidence"] >= 0.95
    assert "exact-dialogue" in result[0]["reasons"]


def test_alignment_does_not_reverse_segment_order():
    result = align_segments(
        shots=[shot("a", ["第一句"]), shot("b", ["第二句"])],
        segments=[
            segment("s1", ["第一句"], 1000, 2000),
            segment("s2", ["第二句"], 3000, 4000),
        ],
        filename_hints=[],
    )
    assert [item["segmentId"] for item in result] == ["s1", "s2"]
```

- [ ] **Step 2: Run and verify RED**

```powershell
py -3 -B -m unittest tools.video_dataset.tests.test_alignment -v
```

- [ ] **Step 3: Implement normalized matching**

Normalize markup, whitespace, punctuation, player placeholders, and
`阿曼 -> 艾伦`. Score:

```python
score = (
    exact_dialogue * 0.55
    + normalized_text_overlap * 0.20
    + character_overlap * 0.10
    + location_compatibility * 0.05
    + filename_chapter_hint * 0.10
)
```

Use dynamic programming to maximize total score while preserving segment
order.

- [ ] **Step 4: Apply review thresholds**

```python
if score >= 0.90:
    status = "high-confidence"
elif score >= 0.65:
    status = "candidate"
else:
    status = "unresolved"
```

Only reviewed or high-confidence usable alignments can influence chronology.

- [ ] **Step 5: Run tests and verify GREEN**

Run the command from Step 2. Expected: pass.

### Task 7: Export model-ready dataset records

**Files:**
- Create: `tools/video_dataset/export.py`
- Create: `tools/video_dataset/tests/test_export.py`

- [ ] **Step 1: Write the failing generation-record test**

```python
def test_exports_video_generation_record_with_provenance(tmp_path):
    export_generation_dataset(
        output=tmp_path,
        stories={"0": prologue_document()},
        catalog=video_catalog_fixture(),
        segments=segment_fixture(),
        alignments=alignment_fixture(),
    )
    record = read_jsonl(tmp_path / "video-generation-dataset.jsonl")[0]
    assert record["shotId"] == "shot-0-001"
    assert record["videoReferences"][0]["startMs"] == 1000
    assert "游戏 HUD" in record["negativePromptZh"]
    assert record["provenance"]["questEvidenceIds"]
```

- [ ] **Step 2: Run and verify RED**

```powershell
py -3 -B -m unittest tools.video_dataset.tests.test_export -v
```

- [ ] **Step 3: Export required artifacts**

Write:

```text
video-catalog.json
video-segments/<video-id>.json
shot-video-alignments.jsonl
video-generation-dataset.jsonl
alignments/by-shot/<shot-id>.json
manifest.json
```

Generation records include screenplay text, dialogue, characters, visual
observations, dramatic intent, camera guidance, target duration, continuity
input/output state, positive prompt, negative prompt, video timecodes, frame
paths, and provenance.

- [ ] **Step 4: Export missing-video shots**

Every screenplay shot receives a record. Without alignment:

```json
{
  "videoStatus": "missing",
  "videoReferences": [],
  "reviewStatus": "unreviewed"
}
```

- [ ] **Step 5: Run tests and verify GREEN**

Run the command from Step 2. Expected: pass.

### Task 8: Expose collapsed video references in the web app

**Files:**
- Modify: `tools/story_generation/export.py`
- Modify: `apps/story-explorer/src/types.ts`
- Modify: `apps/story-explorer/src/CinematicApp.tsx`
- Modify: `apps/story-explorer/src/components/ScreenplayView.tsx`
- Modify: `apps/story-explorer/src/styles.css`
- Modify: `apps/story-explorer/src/__tests__/evidence-interactions.test.tsx`
- Modify: `apps/story-explorer/src/__tests__/artifact-contract.test.ts`

- [ ] **Step 1: Write failing frontend tests**

```typescript
expect(
  screen.getByRole("button", { name: "查看本镜头视频参考" }),
).toHaveAttribute("aria-expanded", "false");

await user.click(
  screen.getByRole("button", { name: "查看本镜头视频参考" }),
);
expect(screen.getByText("00:01.000–00:05.000")).toBeVisible();
expect(screen.getByAltText("录像参考帧 1")).toBeVisible();
```

- [ ] **Step 2: Run and verify RED**

```powershell
npm.cmd --prefix apps/story-explorer test -- --run evidence-interactions artifact-contract
```

- [ ] **Step 3: Add optional video manifest paths**

The root manifest advertises:

```json
{
  "video": {
    "manifestPath": "video/manifest.json",
    "available": true
  }
}
```

If absent, the app renders no video controls and continues normally.

- [ ] **Step 4: Lazy-load per-shot references**

Fetch `video/alignments/by-shot/<shot-id>.json` only when the shot disclosure
opens. Display title, time range, confidence, usage, reference frames, and
source-path seek instructions. Do not autoplay.

- [ ] **Step 5: Run and verify GREEN**

Run the command from Step 2. Expected: pass.

### Task 9: Acquire local media tools without changing source videos

**Files:**
- Local-only: `.story-tools/`

- [ ] **Step 1: Download an FFmpeg package to the ignored tool directory**

Run:

```powershell
New-Item -ItemType Directory -Force '.story-tools\downloads' | Out-Null
winget download `
  --id Gyan.FFmpeg.Essentials `
  --exact `
  --download-directory '.story-tools\downloads' `
  --accept-package-agreements `
  --accept-source-agreements
```

Expected: a downloaded FFmpeg package under `.story-tools/downloads` without a
system-wide install.

- [ ] **Step 2: Extract and locate binaries**

Expand the downloaded archive into `.story-tools/ffmpeg` and verify:

```powershell
Get-ChildItem '.story-tools\ffmpeg' -Recurse -Filter ffmpeg.exe
Get-ChildItem '.story-tools\ffmpeg' -Recurse -Filter ffprobe.exe
```

Expected: exactly one usable pair. Record its containing directory for
`--ffmpeg-dir`.

- [ ] **Step 3: Verify tool versions**

```powershell
& '.story-tools\ffmpeg\bin\ffmpeg.exe' -version
& '.story-tools\ffmpeg\bin\ffprobe.exe' -version
```

Expected: both commands exit zero.

### Task 10: Process the current recordings

**Files:**
- Read only: `D:\lostark-videos\传奇冒险家大摩羯\方舟\`
- Generate: `.story-work/video-dataset/`
- Generate public projections: `apps/story-explorer/public/story-data/video/`

- [ ] **Step 1: Index only stable completed MP4 files**

```powershell
py -3 -B -m tools.video_dataset.cli index `
  --video-root 'D:\lostark-videos\传奇冒险家大摩羯\方舟' `
  --output '.story-work/video-dataset' `
  --ffmpeg-dir '.story-tools/ffmpeg/bin' `
  --stable-age-seconds 60
```

Expected: completed MP4s appear in the catalog; active `.m4s` files appear in
the skipped list.

- [ ] **Step 2: Segment completed recordings**

```powershell
py -3 -B -m tools.video_dataset.cli segment `
  --video-root 'D:\lostark-videos\传奇冒险家大摩羯\方舟' `
  --output '.story-work/video-dataset' `
  --ffmpeg-dir '.story-tools/ffmpeg/bin'
```

Expected: segment JSON and reference frames for every cataloged video.

- [ ] **Step 3: Review prologue and storyline-1 footage first**

Review:

- `【遗忘之地】《1-上古遗迹》.mp4`;
- `【阿尔忒弥斯】《2-相遇》.mp4`;
- `【我的旅途】.mp4`.

Record subtitles, visible characters, actions, locations, camera observations,
and contamination labels with exact timecodes. Mark reviewed observations as
`human-or-agent-review`.

- [ ] **Step 4: Align and export**

```powershell
py -3 -B -m tools.video_dataset.cli align `
  --story-data 'apps/story-explorer/public/story-data' `
  --output '.story-work/video-dataset'

py -3 -B -m tools.video_dataset.cli export `
  --story-data 'apps/story-explorer/public/story-data' `
  --output '.story-work/video-dataset' `
  --public-output 'apps/story-explorer/public/story-data/video'
```

Expected: chapter-0 and storyline-1 reviewed alignments plus missing-video
records for uncovered shots.

- [ ] **Step 5: Re-index after downloads finish**

Rerun `index` and `segment`. Content hashes prevent completed videos from
being reprocessed, while newly finalized MP4s enter the catalog.

### Task 11: Full verification

**Files:**
- Review generated video artifacts and web preview.

- [ ] **Step 1: Run all video tests**

```powershell
py -3 -B -m unittest discover -s tools/video_dataset/tests -v
```

- [ ] **Step 2: Run story and frontend regression suites**

```powershell
py -3 -B -m unittest discover -s tools/story_generation/tests -v
npm.cmd --prefix apps/story-explorer test -- --run
npm.cmd --prefix apps/story-explorer run typecheck
npm.cmd --prefix apps/story-explorer run build
npm.cmd --prefix apps/story-explorer run test:e2e
```

- [ ] **Step 3: Validate real video artifacts**

Confirm:

- every cataloged source hash matches the current source bytes;
- every segment range is inside media duration;
- every public frame path exists;
- all reviewed alignments reference existing shots;
- commentary/gameplay-heavy segments are not usable samples;
- every screenplay shot has one generation record;
- source video timestamps and file sizes are unchanged.

- [ ] **Step 4: Verify the preview**

```powershell
Invoke-WebRequest 'http://127.0.0.1:4173/' -UseBasicParsing
```

Expected: HTTP 200, chapter 0 appears first, and video references are collapsed
by default.
