# Opus Storyline Acceptance Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a resumable, immutable workflow that sends every completed Lost Ark main-story screenplay through canonical `claude-opus-5` review and full-document rewrite loops until an exact, machine-valid document receives `ACCEPT`.

**Architecture:** Keep `tools/story_generation/opus_review.py` as the low-level Claude protocol and rubric layer. Add a content-addressed artifact store plus a digest-bound state machine, freeze video anchor identity across rewrites, and publish only a verified accepted chapter through an allowlisted whole-tree transaction. The canonical review targets after storyline `1` are the 21 IDs `2, 3, 4, 4+19, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 19+20, 20`.

**Tech Stack:** Python 3.11, `unittest`, Claude CLI structured output, SHA-256 content addressing, JSON event chains, existing main-story validators, existing story publication transactions, and existing video dataset contracts.

**Repository constraint:** Preserve the dirty worktree. Do not commit or push unless the user explicitly asks.

---

### Task 1: Define the canonical target order and complete visible projection

**Files:**
- Modify: `tools/story_generation/main_screenplay.py`
- Test: `tools/story_generation/tests/test_main_screenplay.py`
- Create: `tools/story_generation/tests/test_opus_review_workflow.py`

- [ ] **Step 1: Write failing target-order tests**

Add:

```python
EXPECTED_REMAINING_MAIN_STORYLINE_IDS = [
    "2", "3", "4", "4+19", "5", "6", "7", "8", "9", "10",
    "11", "12", "13", "14", "15", "16", "17", "18", "19",
    "19+20", "20",
]

def test_resolve_review_targets_uses_canonical_slots():
    from tools.story_generation.opus_review_workflow import (
        resolve_review_targets,
    )

    self.assertEqual(
        EXPECTED_REMAINING_MAIN_STORYLINE_IDS,
        resolve_review_targets(start_after="1"),
    )
```

Also assert that `"21"` and `"22"` are rejected as unknown storyline IDs.

- [ ] **Step 2: Write the failing visible-projection test**

Build a document containing a scene heading, continuity, transition, shot
characters, action, dialogue with `speakerZh`, and a discontinuity block.
Assert:

```python
projection = project_visible_main_screenplay(document)
self.assertIn("艾伦", projection)
self.assertIn("因为前路已经打开", projection)
self.assertIn("【剧情断点：", projection)
self.assertNotIn('"references"', projection)
self.assertNotIn('"dispositions"', projection)
```

- [ ] **Step 3: Run focused tests and verify RED**

Run:

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_main_screenplay tools.story_generation.tests.test_opus_review_workflow -v
```

Expected: import or assertion failures because the workflow and projection do
not exist.

- [ ] **Step 4: Implement deterministic visible projection**

Add:

```python
def project_visible_main_screenplay(
    document: Mapping[str, Any],
) -> str:
    lines: list[str] = [str(document["titleZh"]).strip()]
    for scene in document["scenes"]:
        lines.extend(
            [
                str(scene["headingZh"]).strip(),
                str(scene["continuity"]["inZh"]).strip(),
                str(scene["transition"]["textZh"]).strip(),
            ]
        )
        for shot in scene["shots"]:
            names = [
                str(character["displayName"]).strip()
                for character in shot.get("characters") or []
            ]
            if names:
                lines.append("出场：" + "、".join(names))
            for block in shot["blocks"]:
                block_type = block["type"]
                text = str(block["textZh"]).strip()
                if block_type == "dialogue":
                    lines.append(
                        f'{str(block["speakerZh"]).strip()}：{text}'
                    )
                elif block_type == "discontinuity":
                    lines.append(f"【剧情断点：{text}】")
                else:
                    lines.append(text)
    return "\n".join(line for line in lines if line)
```

The projection must contain only content visible in the screenplay pane and
must not include references, audit data, or dispositions.

- [ ] **Step 5: Run focused tests and verify GREEN**

Run the command from Step 3. Expected: all focused tests pass.

---

### Task 2: Freeze stable video anchors across Opus rewrites

**Files:**
- Modify: `tools/story_generation/main_screenplay.py`
- Modify: `tools/story_generation/main_contracts.py`
- Test: `tools/story_generation/tests/test_main_screenplay.py`
- Test: `tools/story_generation/tests/test_main_contracts.py`

- [ ] **Step 1: Write failing anchor tests**

Add tests proving that the following rewrite changes are rejected:

```python
candidate["scenes"][0]["shots"][0]["shotId"] = "shot-renamed"
candidate["scenes"][0]["shots"].pop()
candidate["scenes"][1]["shots"].append(
    candidate["scenes"][0]["shots"].pop()
)
candidate["scenes"][0]["shots"][0]["provenance"][
    "questEvidenceIds"
] = ["Q999:summary:0001"]
```

Also assert that changing screenplay prose while preserving anchor identity is
accepted.

- [ ] **Step 2: Run focused tests and verify RED**

Run:

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_main_contracts tools.story_generation.tests.test_main_screenplay -v
```

Expected: failures because anchor extraction and comparison do not exist.

- [ ] **Step 3: Implement anchor extraction and validation**

Add:

```python
def main_video_anchor_bindings(
    document: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    bindings: dict[str, dict[str, Any]] = {}
    for scene in document["scenes"]:
        scene_id = str(scene["sceneId"])
        for shot in scene["shots"]:
            shot_id = str(shot["shotId"])
            provenance = shot.get("provenance") or {}
            bindings[shot_id] = {
                "sceneId": scene_id,
                "questEvidenceIds": sorted(
                    str(value)
                    for value in provenance.get("questEvidenceIds") or []
                ),
                "cutsceneEvidenceIds": sorted(
                    str(value)
                    for value in provenance.get("cutsceneEvidenceIds") or []
                ),
            }
    return bindings
```

Add `validate_stable_video_anchors(original, candidate)` that requires exact
equality of this mapping and raises the existing main-contract validation
error type on mismatch.

- [ ] **Step 4: Add anchor validation to every rewrite boundary**

The Opus workflow validator must run:

```python
validate_stable_video_anchors(initial_document, candidate_document)
```

after the ordinary storyline contract validation and before the candidate is
stored as the next active document.

- [ ] **Step 5: Run focused tests and verify GREEN**

Run the command from Step 2. Expected: all focused tests pass.

---

### Task 3: Preserve raw Claude calls without mutation

**Files:**
- Modify: `tools/story_generation/opus_review.py`
- Test: `tools/story_generation/tests/test_opus_review.py`

- [ ] **Step 1: Write failing raw-envelope tests**

Use a runner returning UTF-8 JSON bytes and assert that the low-level call
result exposes:

```python
self.assertEqual(raw_stdout, result.raw_stdout)
self.assertEqual(b"", result.raw_stderr)
self.assertEqual("claude-opus-5", result.canonical_model)
self.assertEqual(
    {"verdict": "ACCEPT", "issues": []},
    result.structured_output,
)
```

Assert that parsing or normalization never changes `raw_stdout`.

- [ ] **Step 2: Run the focused tests and verify RED**

Run:

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_opus_review -v
```

Expected: failures because `_run_structured_call()` returns only structured
output.

- [ ] **Step 3: Introduce a call-result value object**

Add:

```python
@dataclass(frozen=True)
class OpusStructuredCall:
    raw_stdout: bytes
    raw_stderr: bytes
    envelope: dict[str, Any]
    structured_output: dict[str, Any]
    canonical_model: str
```

Add a low-level `run_structured_call_artifact()` that invokes Claude with
`text=False`, parses a copy of `raw_stdout`, verifies the exact canonical
model, and returns `OpusStructuredCall`.

Keep `_run_structured_call()` as a compatibility wrapper returning a deep
copy of `structured_output`.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run the command from Step 2. Expected: all Opus protocol tests pass.

---

### Task 4: Add immutable content-addressed review artifacts

**Files:**
- Create: `tools/story_generation/opus_review_artifacts.py`
- Create: `tools/story_generation/tests/test_opus_review_artifacts.py`

- [ ] **Step 1: Write failing immutable-store tests**

Cover:

- repeated identical writes return the same path;
- an existing different payload at a content-addressed path is rejected;
- `read_verified()` rejects modified bytes;
- events bind `previousEventSha256`;
- a broken or reordered event chain is rejected;
- the mutable head is atomically replaced and binds the latest event;
- acceptance creation uses exclusive create and cannot overwrite an existing
  manifest.

- [ ] **Step 2: Run the focused tests and verify RED**

Run:

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_opus_review_artifacts -v
```

Expected: import failure because the artifact store does not exist.

- [ ] **Step 3: Implement canonical serialization and immutable writes**

Expose:

```python
def canonical_json_bytes(value: Any) -> bytes:
    return (
        json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")
```

Implement:

```python
class ImmutableArtifactStore:
    def put_bytes(self, kind: str, payload: bytes) -> ArtifactRecord: ...
    def put_json(self, kind: str, value: Any) -> ArtifactRecord: ...
    def read_verified(self, record: Mapping[str, Any]) -> bytes: ...
    def append_event(
        self,
        event: Mapping[str, Any],
        previous: Mapping[str, Any] | None,
    ) -> ArtifactRecord: ...
    def load_event_chain(
        self,
        head: Mapping[str, Any],
    ) -> list[dict[str, Any]]: ...
    def write_head_atomic(self, value: Mapping[str, Any]) -> None: ...
    def write_acceptance_exclusive(
        self,
        value: Mapping[str, Any],
    ) -> ArtifactRecord: ...
```

Only the head pointer may change. Raw request, raw stdout/stderr, parsed
envelopes, documents, validations, events, and acceptance manifests are
immutable.

- [ ] **Step 4: Implement acceptance-manifest verification**

`validate_acceptance_manifest()` must verify every declared path, size, and
SHA-256; the full event chain; `verdict == "ACCEPT"`; empty reviewer issues;
machine validation success; exact `canonicalModel == "claude-opus-5"`; and
cross-hashes for source bundle, visible projection, accepted document,
validation, final review call, and lineage head.

- [ ] **Step 5: Run focused tests and verify GREEN**

Run the command from Step 2. Expected: all immutable-store tests pass.

---

### Task 5: Build the digest-bound resumable state machine

**Files:**
- Create: `tools/story_generation/opus_review_workflow.py`
- Modify: `tools/story_generation/pipeline.py`
- Test: `tools/story_generation/tests/test_opus_review_workflow.py`
- Test: `tools/story_generation/tests/test_pipeline.py`

- [ ] **Step 1: Write failing crash-boundary and resume tests**

Parameterize failures immediately after:

1. initial validation storage;
2. review raw response storage;
3. parsed review storage;
4. rewrite raw response storage;
5. rewritten document storage;
6. rewritten validation storage;
7. final ACCEPT response storage;
8. acceptance manifest creation.

For each boundary, rerun and assert that already completed model calls are not
repeated.

- [ ] **Step 2: Write failing no-op-after-ACCEPT tests**

Snapshot every file under the review run, rerun the workflow, and assert:

```python
self.assertEqual(0, runner.call_count)
self.assertEqual(before_tree, tree_bytes(run_root))
```

Also assert that changing source bundle bytes or the initial document rejects
the old state instead of silently rebasing it.

- [ ] **Step 3: Run focused tests and verify RED**

Run:

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_opus_review_workflow tools.story_generation.tests.test_pipeline -v
```

Expected: import or behavior failures because the state machine is absent.

- [ ] **Step 4: Expose the complete review context**

Add:

```python
def main_review_context(
    self,
    storyline_id: str,
) -> dict[str, Any]:
    return {
        "storylineId": storyline_id,
        "sourceBundle": complete_source_bundle,
        "sourceBundleSha256": canonical_sha256(complete_source_bundle),
        "document": generated_document,
        "evidenceIndex": evidence_index,
    }
```

The source bundle must include the storyline definition, ordered main quests,
supporting dungeon quests, confirmed cutscenes, narrative event order, and
the source metadata needed by `validate_main_story()`.

- [ ] **Step 5: Implement workflow transitions**

Expose:

```python
def resolve_review_targets(
    *,
    start_after: str | None = None,
    requested: Sequence[str] | None = None,
) -> list[str]: ...

def resume_storyline_review(
    context: Mapping[str, Any],
    *,
    run_root: Path,
    runner: Callable[..., subprocess.CompletedProcess[Any]],
) -> dict[str, Any]: ...

def verify_accepted_storyline(
    run_root: Path,
) -> dict[str, Any]: ...
```

Each loop is:

```text
validate current document
→ store validation
→ canonical Opus review
→ store raw and parsed review
→ ACCEPT: build exclusive acceptance manifest and stop
→ REVISE: canonical Opus full-document rewrite
→ store raw and parsed rewrite
→ contract + stable-anchor + machine validation
→ append lineage event and continue
```

If a rewrite fails machine validation, retain all call artifacts, append a
failure event, and schedule a new uniquely numbered rewrite call. Never
overwrite the failed call.

- [ ] **Step 6: Run focused tests and verify GREEN**

Run the command from Step 3. Expected: all workflow and pipeline tests pass.

---

### Task 6: Enforce story/video snapshot compatibility

**Files:**
- Modify: `tools/story_generation/export.py`
- Modify: `tools/story_generation/pipeline.py`
- Modify: `tools/video_dataset/contracts.py`
- Test: `tools/story_generation/tests/test_export_video_manifest.py`
- Test: `tools/story_generation/tests/test_story_publication.py`
- Test: `tools/video_dataset/tests/test_contracts.py`

- [ ] **Step 1: Preserve the existing RED regressions**

The focused tests must demonstrate that publication rejects:

- a catalog video row without `contentSha256`;
- a generation row with empty `referenceFramePaths`;
- a syntactically valid but semantically invalid alignment row;
- partial or inconsistent generation rows;
- a video manifest whose `storySnapshotDigest` differs from the candidate
  story snapshot;
- re-advertising that omits `storySnapshotDigest`.

- [ ] **Step 2: Run focused tests and verify RED**

Run:

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_export_video_manifest tools.story_generation.tests.test_story_publication tools.video_dataset.tests.test_contracts -v
```

Expected before the fix: the malformed or stale datasets are accepted.

- [ ] **Step 3: Validate rows through shared video contracts**

Replace permissive handwritten row checks with the existing catalog,
alignment, generation-record, and shard validators. Require all dependency
paths to resolve safely below `video/`, all referenced frames to exist, and
all declared counts to match parsed semantic rows.

- [ ] **Step 4: Bind preservation and advertisement to the candidate story**

Compute the canonical candidate story snapshot while the shared release lock
is held. Preserve or advertise video only when:

```python
video_manifest["storySnapshotDigest"] == candidate_story_snapshot_digest
```

When re-advertising a valid dataset, copy the exact digest into the root
manifest declaration. If incompatible, omit the video declaration and do not
copy the stale video tree into the candidate.

- [ ] **Step 5: Run focused and complete video verification**

Run:

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_export_video_manifest tools.story_generation.tests.test_story_publication -v
py -3 -B -m unittest discover -s tools/video_dataset/tests -v
```

Expected: zero failures, with only documented platform skips.

---

### Task 7: Add allowlisted single-chapter publication

**Files:**
- Modify: `tools/story_publication.py`
- Modify: `tools/story_generation/pipeline.py`
- Test: `tools/story_generation/tests/test_story_publication.py`
- Test: `tools/story_generation/tests/test_pipeline.py`

- [ ] **Step 1: Write failing allowlist and rollback tests**

For accepted storyline `"2"`, allow only the chapter document, chapter
download JSON/Markdown, affected main manifests/audits, aggregate downloads,
and exact dependent match files to change. Add a mutation to an unrelated
storyline and assert publication fails before promotion.

Inject validation failure after promotion and assert the public and dist trees
are byte-identical to their original snapshots.

- [ ] **Step 2: Run focused tests and verify RED**

Run:

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_story_publication tools.story_generation.tests.test_pipeline -v
```

Expected: failures because accepted-document overlays and change allowlists do
not exist.

- [ ] **Step 3: Implement candidate-tree publication**

Under the existing repository release lock:

1. verify the acceptance manifest;
2. copy current public and dist roots into same-volume staging directories;
3. overlay the exact accepted document without mutation;
4. regenerate only deterministic dependencies;
5. compare every staged file digest against the original tree;
6. reject changes outside the storyline-specific allowlist;
7. run full main, video, frontend artifact, and root-manifest validation;
8. atomically promote the complete staged roots with rollback.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run the command from Step 2. Expected: all publication tests pass.

---

### Task 8: Add CLI commands and process all remaining storylines

**Files:**
- Modify: `tools/story_generation/cli.py`
- Test: `tools/story_generation/tests/test_cli.py`
- Generate immutable work artifacts under: `.story-work/opus-main/`
- Publish accepted artifacts under: `apps/story-explorer/public/story-data/`

- [ ] **Step 1: Write failing CLI tests**

Add:

```text
review-main-opus --storyline 2
review-main-opus --remaining
verify-main-opus --storyline 2
publish-main-opus --storyline 2
```

Reject unknown IDs, reject publication without a valid acceptance manifest,
and ensure `--remaining` uses the 21 canonical IDs in natural story order.

- [ ] **Step 2: Run CLI tests and verify RED**

Run:

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_cli -v
```

Expected: parser failures because the commands do not exist.

- [ ] **Step 3: Implement CLI integration**

Each review command prints the storyline ID, run ID, current action, latest
review verdict, issue count, accepted document SHA-256, and acceptance
manifest path. The command exits nonzero for any non-ACCEPT terminal state or
machine-validation failure.

- [ ] **Step 4: Run CLI and complete focused verification**

Run:

```powershell
py -3 -B -m unittest tools.story_generation.tests.test_cli tools.story_generation.tests.test_opus_review tools.story_generation.tests.test_opus_review_artifacts tools.story_generation.tests.test_opus_review_workflow -v
```

Expected: all tests pass.

- [ ] **Step 5: Process each remaining storyline serially**

For each canonical ID:

```powershell
py -3 -B -m tools.story_generation.cli review-main-opus --storyline <ID>
py -3 -B -m tools.story_generation.cli verify-main-opus --storyline <ID>
py -3 -B -m tools.story_generation.cli publish-main-opus --storyline <ID>
```

Do not begin publication until the storyline has:

- canonical `claude-opus-5` final reviewer;
- `verdict: ACCEPT`;
- zero reviewer issues;
- zero machine-validation issues;
- exact immutable accepted-document hash;
- valid acceptance manifest and event chain;
- compatible or deliberately unavailable video dataset.

- [ ] **Step 6: Run full repository verification after all 22 storylines**

Run:

```powershell
py -3 -B -m unittest discover -s scripts/story_data -v
py -3 -B -m unittest discover -s tools/story_generation/tests -v
py -3 -B -m unittest discover -s tools/video_dataset/tests -v
npm.cmd --prefix apps/story-explorer test -- --run
npm.cmd --prefix apps/story-explorer run typecheck
npm.cmd --prefix apps/story-explorer run build
npm.cmd --prefix apps/story-explorer run test:e2e
```

Expected: zero failures; every public storyline has a valid Opus acceptance
record; natural chapter order is `0, 1, 2, …, 10`; references remain collapsed
by default; and the visible screenplay contains no gameplay-operation prose.

- [ ] **Step 7: Request final independent reviews**

For every finished storyline, dispatch a fresh independent reviewer that
checks the exact accepted document and acceptance manifest. After all
storylines are published, dispatch:

1. one full spec-compliance reviewer;
2. one full code/data-quality reviewer.

Any finding returns to the responsible implementer or screenplay workflow,
receives a failing regression where applicable, and is re-reviewed until
approved.
