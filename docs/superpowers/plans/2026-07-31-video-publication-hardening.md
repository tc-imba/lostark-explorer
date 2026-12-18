# Video Publication Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the canonical video export and full-story release share one fail-closed, whole-tree publication protocol so an advertised video dataset is always complete and concurrent releases cannot overwrite one another.

**Architecture:** Build and validate canonical video output in a sibling staging directory, then promote the complete `video/` directory under a release lock keyed only by the resolved public story-data root. Hold that same lock across the full-story pipeline from its first public-tree snapshot through final promotion. Strengthen the root exporter’s availability gate so the manifest schema, JSONL syntax, row counts, generation rows, and per-shot shards agree before video is preserved or advertised.

**Tech Stack:** Python 3, `unittest`, filesystem staging with `os.replace`, the existing `atomic_promote`/`repository_release_lock` helpers, and the existing video dataset validators.

**Repository constraint:** The worktree contains extensive user changes. Do not revert unrelated files and do not create a commit unless the user explicitly requests one.

---

### Task 1: Reject malformed or count-inconsistent video trees

**Files:**
- Modify: `tools/story_generation/tests/test_export_video_manifest.py`
- Modify: `tools/story_generation/export.py:1366-1445`
- Test: `tools/story_generation/tests/test_export_video_manifest.py`

- [ ] **Step 1: Add failing manifest and JSONL completeness tests**

Extend `RootVideoManifestTests.write_video_dataset()` with optional generation and alignment JSONL contents, then add table-driven tests equivalent to:

```python
def test_wrong_or_missing_video_schema_is_not_advertised(self):
    for value in (None, 2, "1", True):
        overrides = {"schemaVersion": value}
        with self.subTest(value=value), tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(root, manifest_overrides=overrides)
            self.assertNotIn("video", self.export(root))


def test_malformed_or_non_object_jsonl_rows_are_not_advertised(self):
    cases = (
        {"generation_contents": "{not-json\n"},
        {"generation_contents": "[]\n"},
        {"alignment_contents": "{not-json\n"},
        {"alignment_contents": "[]\n"},
    )
    for options in cases:
        with self.subTest(options=options), tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(root, **options)
            self.assertNotIn("video", self.export(root))


def test_declared_jsonl_counts_must_match_rows(self):
    cases = (
        {"manifest_overrides": {"generationRecordCount": 2}},
        {"manifest_overrides": {"alignmentCount": 1}},
    )
    for options in cases:
        with self.subTest(options=options), tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(root, **options)
            self.assertNotIn("video", self.export(root))
```

Also add one mismatch case where the generation row’s `shotId` or `videoReferences` does not equal the corresponding shard. This prevents a syntactically valid but unrelated generation JSONL from being advertised.

- [ ] **Step 2: Run the focused tests and verify RED**

Run:

```powershell
python -m unittest tools.story_generation.tests.test_export_video_manifest -v
```

Expected: the new cases fail because `_video_dataset_is_available()` currently ignores `schemaVersion`, `alignmentCount`, JSONL parsing, and generation-row/shard parity.

- [ ] **Step 3: Add a safe JSONL reader and enforce the manifest contract**

In `tools/story_generation/export.py`, add a private helper that:

```python
def _video_jsonl_rows(path: Path) -> list[dict[str, Any]] | None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return None
    rows: list[dict[str, Any]] = []
    for line in lines:
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            return None
        if not isinstance(row, dict):
            return None
        rows.append(row)
    return rows
```

Update `_video_dataset_is_available()` to require:

```python
video_manifest.get("schemaVersion") == 1
type(video_manifest.get("generationRecordCount")) is int
type(video_manifest.get("alignmentCount")) is int
```

Resolve all three dependency files with the existing safe path helpers, parse both JSONL files, and require:

```python
len(generation_rows) == generation_record_count
len(alignment_rows) == alignment_count
```

Collect generation rows by unique safe ASCII `shotId`, require each row’s `videoReferences` to be a list, and require the set of generation shot IDs to equal the set of valid shard shot IDs. Parse each shard once and require its `videoReferences` to equal the matching generation row. Keep all existing catalog, frame, path, symlink/reparse, and shard validation.

- [ ] **Step 4: Run the focused tests and verify GREEN**

Run:

```powershell
python -m unittest tools.story_generation.tests.test_export_video_manifest -v
```

Expected: all root video manifest tests pass.

---

### Task 2: Make canonical video re-export a whole-tree transaction

**Files:**
- Modify: `tools/video_dataset/tests/test_cli.py`
- Modify: `tools/video_dataset/cli.py:1674-1805`
- Create: `tools/story_publication.py`
- Reuse through compatibility wrappers: `tools/story_generation/export.py:2096-2164`
- Test: `tools/video_dataset/tests/test_cli.py`

- [ ] **Step 1: Add a failing regression for poisoning an existing advertised tree**

Create a canonical export fixture, perform one successful export, and snapshot:

```python
old_root_manifest = (story_data / "manifest.json").read_bytes()
old_video_tree = tree_bytes(story_data / "video")
```

During a second export, remove one staged shard after `export_generation_dataset()` returns. Assert:

```python
self.assertEqual(cli.EXIT_WRITE, exit_code)
self.assertEqual(old_root_manifest, (story_data / "manifest.json").read_bytes())
self.assertEqual(old_video_tree, tree_bytes(story_data / "video"))
self.assertTrue(_video_dataset_is_available(story_data))
```

The hook must identify the canonical publication staging output rather than assuming writes still target `story_data / "video"`.

- [ ] **Step 2: Run the regression and verify RED**

Run:

```powershell
python -m unittest tools.video_dataset.tests.test_cli.VideoDatasetCliTests.test_failed_canonical_reexport_preserves_advertised_video_tree -v
```

Expected: failure because the current exporter mutates the live `video/` tree before verification.

- [ ] **Step 3: Stage canonical public output outside the live story root**

For `--public-output <story-data>/video`, create a temporary sibling directory with `tempfile.mkdtemp(..., dir=story_data.parent)`. Put the candidate at `<temporary>/video`, and direct frame publication, catalog writing, `export_generation_dataset()`, and `_verify_public_export_complete()` to that candidate.

Required lifecycle:

```python
release_root = Path(tempfile.mkdtemp(
    prefix=f".{story_data.name}-video-release-",
    dir=story_data.parent,
))
candidate_video = release_root / "video"
try:
    # write and validate candidate_video
    ...
finally:
    if release_root.exists():
        shutil.rmtree(release_root)
```

Noncanonical `--public-output` behavior remains unchanged.

- [ ] **Step 4: Promote only after candidate verification**

Under the shared release lock introduced in Task 3:

1. Reload and validate the current root manifest.
2. Precompute the exact updated root-manifest bytes.
3. Move the old `video/` tree to an owned backup.
4. Promote `candidate_video` to `story_data / "video"`.
5. Atomically write the root manifest’s `video.available: true` declaration.
6. Delete the backup only after the root manifest commit succeeds.

If candidate construction or verification fails, the live root manifest and live video tree must remain byte-identical. If the root-manifest write fails after video promotion, restore the old video tree and the exact old root-manifest bytes before reporting failure. First publication must remove the newly promoted video tree when the root commit fails.

Add a second regression that injects failure into the root-manifest atomic replace after the video directory was promoted and asserts exact rollback of both live artifacts.

- [ ] **Step 5: Run canonical export tests and verify GREEN**

Run:

```powershell
python -m unittest tools.video_dataset.tests.test_cli.VideoDatasetCliTests.test_canonical_public_export_advertises_video_last tools.video_dataset.tests.test_cli.VideoDatasetCliTests.test_incomplete_canonical_publication_is_not_advertised tools.video_dataset.tests.test_cli.VideoDatasetCliTests.test_failed_canonical_reexport_preserves_advertised_video_tree -v
```

Expected: all pass.

---

### Task 3: Share one lock from snapshot through promotion

**Files:**
- Create: `tools/story_publication.py`
- Modify: `tools/story_generation/tests/test_pipeline.py`
- Modify: `tools/video_dataset/tests/test_cli.py`
- Modify: `tools/story_generation/export.py:2166-2235`
- Modify: `tools/story_generation/pipeline.py:4111-4418,4640-4675`
- Modify: `tools/video_dataset/cli.py`
- Test: `tools/story_generation/tests/test_pipeline.py`
- Test: `tools/video_dataset/tests/test_cli.py`

- [ ] **Step 1: Add failing lock identity and scope tests**

Add a lock identity test proving the lock is keyed by the resolved public root, not by `dist_root`:

```python
first = publication_release_lock_path(public, root / "dist-a")
second = publication_release_lock_path(public, root / "dist-b")
self.assertEqual(first, second)
```

Add a full-pipeline scope test that attempts to reacquire the same lock inside `_preserve_existing_video_dataset()` and expects `RuntimeError("story release lock is already held")`. This proves the lock is held before the video snapshot, not only during final promotion.

Add a canonical CLI contention test:

```python
lock_path = publication_release_lock_path(story_data, root / "unused-dist")
with repository_release_lock(lock_path):
    exit_code, stdout, stderr = run_main([... canonical export ...])
self.assertEqual(cli.EXIT_WRITE, exit_code)
self.assertEqual(old_root, snapshot(story_data))
```

- [ ] **Step 2: Run the focused lock tests and verify RED**

Run:

```powershell
python -m unittest tools.story_generation.tests.test_pipeline.AtomicPromotionTests.test_publication_release_lock_is_shared_by_public_root tools.story_generation.tests.test_pipeline.FullPipelineTests.test_full_release_holds_lock_before_video_snapshot tools.video_dataset.tests.test_cli.VideoDatasetCliTests.test_canonical_export_contends_on_story_release_lock -v
```

Expected: lock identity differs by `dist_root`, the snapshot occurs unlocked, and canonical video export ignores the story release lock.

- [ ] **Step 3: Extract a neutral shared publication module**

Create `tools/story_publication.py` containing the generic directory promotion, shared lock, and canonical video/root transaction primitives. `tools/story_generation/export.py` should keep compatibility imports or wrappers so existing callers and tests do not break; `tools/video_dataset/cli.py` must import from the neutral module rather than reverse-depending on the large story exporter.

Keep `publication_release_lock_path(public_root, dist_root=None)` backward-compatible, but hash only:

```python
{
    "publicRoot": os.path.normcase(str(Path(public_root).resolve())),
}
```

The public root is the shared mutable resource. Different full-build destinations for the same public root must therefore contend.

- [ ] **Step 4: Hold the lock across the full-story critical section**

In `FullStoryPipeline.run()`:

- `validate-full` acquires the shared lock while reading the published tree.
- `generate-full` and `auto-full` acquire the lock before the stage loop and retain it through `_stage_export`, candidate audit, frontend verification/mounting, and `_stage_promotion`.
- Remove the nested non-reentrant lock acquisition from `_stage_promotion()`; it should assume `run()` owns the lock.

This guarantees the existing video snapshot copied during `_stage_export()` cannot become stale before the containing public root is promoted.

- [ ] **Step 5: Use the same lock in canonical video publication**

Import or move the shared `publication_release_lock_path`, `repository_release_lock`, and `atomic_promote` helpers so `tools/video_dataset/cli.py` can use them without duplicating lock semantics.

Acquire the lock only for the live publication section after the candidate video tree has been fully built. While holding it:

```python
root_document, root_payload = _load_story_root_manifest(story_data)
updated_payload = _serialized_story_video_manifest(root_document)
promote_video_tree_with_root_commit(
    candidate_video=candidate_video,
    story_data,
    original_root_payload=root_payload,
    updated_root_payload=updated_payload,
)
```

Do not read the root manifest before acquiring the shared lock.

Use `threading.Event` or `threading.Barrier` for cross-publisher tests. Do not use timing sleeps. Include both interleavings:

- FullStory owns the lock before snapshot, so canonical CLI fails fast without publishing B.
- Canonical CLI owns the lock during live commit, so FullStory cannot enter its video snapshot.

- [ ] **Step 6: Run lock and publication regressions and verify GREEN**

Run:

```powershell
python -m unittest tools.story_generation.tests.test_pipeline tools.video_dataset.tests.test_cli -v
```

Expected: all tests pass, including deterministic contention and failed re-export preservation.

---

### Task 4: Integrated verification and independent re-review

**Files:**
- Verify only; no new production files unless a failing test identifies a root cause.

- [ ] **Step 1: Run story/video publication suites**

```powershell
python -m unittest tools.story_generation.tests.test_export_video_manifest tools.story_generation.tests.test_pipeline tools.video_dataset.tests.test_cli tools.video_dataset.tests.test_publication -v
```

Expected: all pass, with only previously documented platform skips.

- [ ] **Step 2: Run the complete video suite**

```powershell
python -m unittest discover -s tools/video_dataset/tests -v
```

Expected: all pass, with only expected skips.

- [ ] **Step 3: Run frontend and real-artifact checks**

```powershell
npm.cmd test --prefix apps/story-explorer
npm.cmd run typecheck --prefix apps/story-explorer
npm.cmd run build --prefix apps/story-explorer
npm.cmd run test:e2e --prefix apps/story-explorer
```

Expected: unit/component tests, typecheck, production build, and E2E all pass.

- [ ] **Step 4: Request independent spec and code-quality reviews**

The spec reviewer must confirm:

- malformed schema/JSONL/counts are never advertised;
- failed re-export cannot mutate an advertised tree;
- full-story snapshot through promotion and canonical video promotion share one lock;
- first publication and re-publication both fail closed.

The quality reviewer must inspect rollback behavior, lock identity, cleanup on `BaseException`, Windows same-volume rename assumptions, and absence of unrelated worktree changes.

- [ ] **Step 5: Re-run focused tests after every review fix**

Any reviewer finding must first receive a failing regression test, then the smallest implementation change, then focused and full verification. Repeat review until both reviewers approve.
