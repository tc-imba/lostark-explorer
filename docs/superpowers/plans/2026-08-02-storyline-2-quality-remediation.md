# Storyline 2 Quality Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the local Storyline 2 `claude-opus-5` runner capable of producing, reviewing, replaying, and immutably accepting a source-grounded feature-film screenplay rather than an evidence-blind treatment.

**Architecture:** Keep the local-only two-file runner/test boundary, but introduce canonical request builders and hash-bound grounding shared by writer, reviewer, rewriter, and replay. Add a resumable writer state machine parallel to the existing review state machine, strengthen machine gates around exact shots and materialized gaps, and seal the complete writable root after acceptance.

**Tech Stack:** Python 3.11, `unittest`, JSON Schema supplied to Claude CLI, SHA-256 file records, Windows-native atomic filesystem operations, canonical JSON serialization.

**Repository constraint:** Do not commit, push, publish, or modify public story data. Modify only:

- `.story-work/opus-candidates/storyline-2-temp/run_storyline2.py`
- `.story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py`

---

### Task 1: Strict writer contract and act-boundary grounding

**Files:**

- Modify: `.story-work/opus-candidates/storyline-2-temp/run_storyline2.py`
- Test: `.story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py`

- [ ] **Step 1: Write failing tests for the real act payloads**

Add tests that build each act exclusively from `prepare_bundle()` and `act_payload()`—never from `raw_movie_document()`—and assert:

```python
def test_writer_schema_describes_complete_act_document() -> None:
    schema = runner.WRITER_SCHEMA["properties"]["document"]
    assert schema["type"] == "object"
    assert set(schema["required"]) == {"actCode", "titleZh", "scenes"}
    assert schema["additionalProperties"] is False
    scene_schema = schema["properties"]["scenes"]["items"]
    shot_schema = scene_schema["properties"]["shots"]["items"]
    block_schema = shot_schema["properties"]["blocks"]["items"]
    assert {"sceneId", "sequence", "headingZh", "shots"} <= set(
        scene_schema["required"]
    )
    assert {"shotId", "sequence", "blocks", "characters"} <= set(
        shot_schema["required"]
    )
    assert {"type", "textZh", "provenance"} <= set(
        block_schema["required"]
    )


def test_later_act_payload_contains_predecessor_boundary_context() -> None:
    bundle = runner.prepare_bundle()
    act_two = runner.act_payload(bundle, runner.ACT_SPECS[1])
    act_three = runner.act_payload(bundle, runner.ACT_SPECS[2])
    assert "Q601007:summary:0001" in {
        item["evidenceId"]
        for item in act_two["boundaryContext"]["previous"]["evidence"]
    }
    assert "Q602009:summary:0001" in {
        item["evidenceId"]
        for item in act_three["boundaryContext"]["previous"]["evidence"]
    }
```

Also add a fake Claude runner that receives only the actual payload, validates the strict schema, and constructs the first transition of Acts 2 and 3 from `boundaryContext.previous`.

- [ ] **Step 2: Run the focused tests and verify RED**

Run:

```powershell
py -3 -B .story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py WriterPayloadQualityTests -v
```

Expected: failures because `WRITER_SCHEMA.document` is unconstrained and `boundaryContext` does not exist.

- [ ] **Step 3: Define reusable strict schemas**

Define complete schemas once and reuse them:

```python
PROVENANCE_SCHEMA = {
    "type": "object",
    "properties": {
        "mode": {
            "type": "string",
            "enum": ["verbatim", "adapted", "inferred"],
        },
        "evidenceIds": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
            "uniqueItems": True,
        },
        "adaptation": {
            "type": ["object", "null"],
            "properties": {
                "kinds": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                },
                "noteZh": {"type": "string", "minLength": 1},
            },
            "required": ["kinds", "noteZh"],
            "additionalProperties": False,
        },
    },
    "required": ["mode", "evidenceIds", "adaptation"],
    "additionalProperties": False,
}

ACT_DOCUMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "actCode": {"type": "string"},
        "titleZh": {"type": "string", "minLength": 1},
        "scenes": {
            "type": "array",
            "minItems": 1,
            "items": STRICT_RAW_SCENE_SCHEMA,
        },
    },
    "required": ["actCode", "titleZh", "scenes"],
    "additionalProperties": False,
}

WRITER_SCHEMA = {
    "type": "object",
    "properties": {"document": ACT_DOCUMENT_SCHEMA},
    "required": ["document"],
    "additionalProperties": False,
}
REWRITE_SCHEMA = {
    "type": "object",
    "properties": {"document": STRICT_NORMALIZED_DOCUMENT_SCHEMA},
    "required": ["document"],
    "additionalProperties": False,
}
```

The strict scene/shot/block schemas must match the fields accepted by `normalize_writer_document()` and `movie_requirement_issues()`; do not add test-only fields.

- [ ] **Step 4: Add canonical predecessor boundary context**

Add:

```python
def _previous_act_boundary(
    bundle: dict[str, Any],
    spec: dict[str, Any],
) -> dict[str, Any] | None:
    first_index = ORDERED_SHOT_IDS.index(spec["shotIds"][0])
    if first_index == 0:
        return None
    previous_shot_id = ORDERED_SHOT_IDS[first_index - 1]
    anchor = next(
        item
        for item in bundle["sourceShots"]
        if item["shotId"] == previous_shot_id
    )
    evidence_ids = {
        *anchor["questEvidenceIds"],
        *anchor["cutsceneEvidenceIds"],
    }
    return {
        "terminalAnchor": copy.deepcopy(anchor),
        "evidence": [
            copy.deepcopy(item)
            for item in bundle["evidence"]
            if item["evidenceId"] in evidence_ids
        ],
    }
```

`act_payload()` must include:

```python
"boundaryContext": {
    "previous": _previous_act_boundary(bundle, spec),
},
```

The writer rules must say boundary context is continuity evidence only and must not create or reorder output shots.

- [ ] **Step 5: Run focused writer tests GREEN**

Run the focused command from Step 2.

Expected: all writer payload/schema tests pass.

---

### Task 2: Resumable and atomically durable writer phase

**Files:**

- Modify: `.story-work/opus-candidates/storyline-2-temp/run_storyline2.py`
- Test: `.story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py`

- [ ] **Step 1: Write crash-recovery and atomic-publication tests**

Cover:

```python
def test_writer_adopts_completed_call_after_pre_state_crash() -> None: ...
def test_writer_journals_failed_call_and_retries_same_act() -> None: ...
def test_writer_journals_incomplete_call_directory() -> None: ...
def test_writer_resume_after_act_two_does_not_repeat_accepted_calls() -> None: ...
def test_atomic_immutable_write_never_exposes_partial_final_file() -> None: ...
```

The tests must simulate:

- completed Claude call before writer-state persistence;
- failed transport before persistence;
- directory created with incomplete request/stdout;
- crash after Acts 1 or 2;
- injected failure immediately before atomic publication.

- [ ] **Step 2: Run focused tests and verify RED**

Run:

```powershell
py -3 -B .story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py WriterRecoveryTests -v
```

Expected: rerun fails on nonempty `writer-calls`; atomic-write test observes the current direct-final-path design.

- [ ] **Step 3: Replace direct immutable writes with staged atomic publication**

Implement same-directory staging, file flush, `os.fsync`, no-overwrite publication, and cleanup:

```python
def write_immutable_bytes(path: Path, value: bytes) -> None:
    assert_write_scope(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise ImmutableArtifactError(f"immutable artifact exists: {path}")
    stage = path.with_name(f".{path.name}.{uuid.uuid4().hex}.stage")
    try:
        with stage.open("xb") as handle:
            handle.write(value)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(stage, path)  # fails rather than overwriting
    except FileExistsError as error:
        raise ImmutableArtifactError(
            f"immutable artifact exists: {path}"
        ) from error
    finally:
        if stage.exists():
            stage.unlink()
```

If hard links are unavailable in an injected test filesystem, use a no-overwrite same-directory atomic publisher with equivalent semantics. Never use `os.replace()` over an existing immutable destination.

- [ ] **Step 4: Add immutable writer state and call adoption**

Create content-addressed `writer-states/state-*.json` plus atomic `active-writer.json`. State fields:

```python
{
    "schemaVersion": 1,
    "status": "WRITING",
    "storylineId": STORYLINE_ID,
    "nextActOrdinal": 1,
    "successfulActs": [],
    "attempts": [],
    "previousState": None,
}
```

Before each call:

- verify/adopt one unrecorded completed call whose canonical request matches the expected act;
- record failed manifests as failed attempts;
- convert incomplete call directories into immutable interrupted manifests;
- allocate the next call directory by total attempt sequence, not act number.

After each completed act, persist state before moving to the next act. After merge/audit succeeds, mark writer state `COMPLETED`.

- [ ] **Step 5: Update writer verification**

`_verify_writer_state()` must replay all writer attempts, identify exactly one successful canonical call per act in order, authenticate failed/interrupted attempts, and reject orphan call directories.

- [ ] **Step 6: Run focused recovery tests GREEN**

Run the focused command from Step 2.

Expected: all recovery and atomic-publication tests pass.

---

### Task 3: Evidence-grounded canonical review/rewrite and replay

**Files:**

- Modify: `.story-work/opus-candidates/storyline-2-temp/run_storyline2.py`
- Test: `.story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py`

- [ ] **Step 1: Write failing grounding and replay tests**

Add:

```python
def test_review_and_rewrite_requests_bind_compact_grounding_bundle() -> None: ...
def test_replay_rejects_tampered_review_rubric_or_grounding() -> None: ...
def test_replay_rejects_tampered_rewrite_issues_or_anchors() -> None: ...
def test_writer_replay_requires_exact_canonical_payload_and_prompt() -> None: ...
def test_validator_identity_covers_transitive_local_dependencies() -> None: ...
```

Mutate one field at a time while preserving internal artifact hashes in the fixture so replay must fail because the request is not canonical, not merely because a file record is stale.

- [ ] **Step 2: Run focused tests and verify RED**

Run:

```powershell
py -3 -B .story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py CanonicalGroundingReplayTests -v
```

- [ ] **Step 3: Build one compact hash-bound grounding bundle**

Add:

```python
def review_grounding_bundle() -> dict[str, Any]:
    bundle = prepare_bundle()
    return {
        "schemaVersion": 1,
        "storylineId": STORYLINE_ID,
        "evidenceIndexCount": bundle["evidenceIndexCount"],
        "sourceShots": bundle["sourceShots"],
        "evidence": bundle["evidence"],
        "timeline": bundle["video"]["timeline"],
        "videoPolicy": copy.deepcopy(DOCUMENT_VIDEO_POLICY),
        "gapPolicies": copy.deepcopy(GAP_POLICIES),
        "requiredMovieBeats": copy.deepcopy(REQUIRED_MOVIE_BEATS),
    }
```

Persist it once as content-addressed JSON and include both the value and SHA-256 identity in every writer/review/rewrite canonical request.

- [ ] **Step 4: Centralize canonical request builders**

Implement and use:

```python
def canonical_writer_request(
    bundle: dict[str, Any],
    spec: dict[str, Any],
) -> dict[str, Any]: ...

def canonical_review_request(
    document: dict[str, Any],
    grounding: dict[str, Any],
) -> dict[str, Any]: ...

def canonical_rewrite_request(
    document: dict[str, Any],
    issues: list[dict[str, Any]],
    frozen: dict[str, Any],
    grounding: dict[str, Any],
) -> dict[str, Any]: ...
```

The live call path and every replay path must invoke the same builders.

- [ ] **Step 5: Authenticate requests byte-for-byte**

For writer, review, and rewrite:

```python
stored_request_path = verify_file_record(...)
expected_request = canonical_*_request(...)
if stored_request_path.read_bytes() != json_bytes(expected_request):
    raise LineageError("call request is not canonical")
```

Recompute from the parent document, frozen anchors, exact issues, act spec, source/timeline identities, and grounding bundle.

- [ ] **Step 6: Bind transitive validator dependencies**

Expand `VALIDATOR_PATHS` to include at least:

```python
"chronology.py": ROOT / "tools/story_generation/chronology.py",
"main_contracts.py": ROOT / "tools/story_generation/main_contracts.py",
```

Also add a test that parses local `tools.story_generation.*` imports from each validator and fails when a transitive dependency is absent from `VALIDATOR_PATHS`.

- [ ] **Step 7: Run focused replay tests GREEN**

Run the focused command from Step 2.

---

### Task 4: Feature-film and exact-beat machine gates

**Files:**

- Modify: `.story-work/opus-candidates/storyline-2-temp/run_storyline2.py`
- Test: `.story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py`

- [ ] **Step 1: Write failing tests against the treatment fixture**

Add tests proving `normalized_movie_document()` is rejected for:

- exactly one action block per shot;
- zero dialogue blocks;
- zero character appearances;
- missing materialized discontinuities;
- missing crater after the energy column;
- missing explicit Thanatos defeat/aftermath;
- required rain, Morai opening, recovery, and departure beats outside their exact evidence-bound shots.

Use independent removal/misplacement tests for each exact beat.

- [ ] **Step 2: Run focused tests and verify RED**

Run:

```powershell
py -3 -B .story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py FeatureFilmGateTests -v
```

- [ ] **Step 3: Define exact beat contracts**

Move the existing local dictionary to a top-level constant and add exact bindings:

```python
REQUIRED_MOVIE_BEATS = {
    "rain-device-chain": {
        "shotId": "shot-2-027",
        "evidenceIds": ["Q602008:summary:0001"],
        "termGroups": [
            ["冒险家", "中央装置", "蓝白光", "雨"],
        ],
    },
    "morai-opening-chain": {
        "shotId": "shot-2-028",
        "evidenceIds": ["Q602009:summary:0001"],
        "termGroups": [
            ["圆形机关", "绿色光束", "石壁", "爆裂"],
        ],
    },
    "thanatos-aftermath": {
        "shotId": "shot-2-031",
        "evidenceIds": ["Q602010:dialogue:0001"],
        "termGroups": [["特纳托斯", "倒下"], ["特纳托斯", "败"]],
    },
    "demon-crater": {
        "shotId": "shot-2-032",
        "evidenceIds": ["Q602010:summary:0001"],
        "termGroups": [["能量柱", "弹坑"], ["能量柱", "坑"]],
    },
    "allen-recovery": {...},
    "caravan-departure": {...},
}
```

Validate each beat inside its exact shot and with at least one required evidence ID in the same block provenance.

- [ ] **Step 4: Require materialized gap policies**

For every `GAP_POLICIES` entry with `disposition == "materialize"`:

- require one `discontinuity` block in one allowed shot;
- require all policy evidence IDs in that block;
- require policy semantics in the block text;
- require allowed adjacent shot IDs;
- reject a discontinuity for any `do-not-materialize` policy.

- [ ] **Step 5: Reject treatment skeletons**

Add gates:

```python
if len(blocks) <= len(shots):
    issues.add("feature-film-block-density")
if not any(block.get("type") == "dialogue" for block in blocks):
    issues.add("feature-film-dialogue-missing")
if not any(shot.get("characters") for shot in shots):
    issues.add("feature-film-character-staging-missing")
```

Do not require dialogue in every shot or forbid legitimate visual-only shots.

- [ ] **Step 6: Run feature-film tests GREEN**

Run the focused command from Step 2.

---

### Task 5: Complete root-wide acceptance seal

**Files:**

- Modify: `.story-work/opus-candidates/storyline-2-temp/run_storyline2.py`
- Test: `.story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py`

- [ ] **Step 1: Write failing root-mutation tests**

After fixture acceptance, independently add:

- `root-extra.json`;
- `final-runs/sibling-run/extra.json`;
- `writer-states/orphan.json`;
- `acceptance-staging/unlisted.json`.

Each mutation must make `verify_acceptance()` fail.

- [ ] **Step 2: Run focused tests and verify RED**

Run:

```powershell
py -3 -B .story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py RootSealTests -v
```

- [ ] **Step 3: Replace selected-path sealing with complete inventory**

Implement:

```python
def _sealed_root_inventory(
    root: Path,
    *,
    manifest_path: Path,
    seal_path: Path,
) -> list[Path]:
    excluded = {manifest_path.resolve(), seal_path.resolve()}
    return [
        path
        for path in sorted(root.rglob("*"))
        if path.is_file() and path.resolve() not in excluded
    ]
```

The acceptance manifest stores this complete inventory. Verification recomputes the same inventory and compares both path set and file records. Root-level source runner/test files are part of the seal.

- [ ] **Step 4: Run root-seal tests GREEN**

Run the focused command from Step 2.

---

### Task 6: Distributed feature-film density

**Files:**

- Modify: `.story-work/opus-candidates/storyline-2-temp/run_storyline2.py`
- Test: `.story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py`

- [ ] **Step 1: Write near-threshold treatment regressions**

Add a `DistributedFeatureFilmDensityTests` class proving that a 40-shot
document is rejected when it has:

- fewer than `9_000` non-whitespace screenplay-body characters;
- any act with fewer than `2_500` body characters;
- any scene with fewer than `220` body characters;
- fewer than two dialogue-bearing scenes in any act;
- fewer than four character-staged shots in any act.

Also prove that an otherwise cinematic document may contain individual
visual-only shots and scenes without dialogue.

- [ ] **Step 2: Run focused tests RED**

Run:

```powershell
py -3 -B .story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py DistributedFeatureFilmDensityTests -v
```

- [ ] **Step 3: Add explicit density constants and gates**

Define:

```python
MIN_SCREENPLAY_BODY_CHARS = 9_000
MIN_ACT_BODY_CHARS = 2_500
MIN_SCENE_BODY_CHARS = 220
MIN_DIALOGUE_SCENES_PER_ACT = 2
MIN_STAGED_SHOTS_PER_ACT = 4
```

Compute act membership from `ACT_SPECS`, not scene sequence guesses.
Emit distinct machine issue codes for total, act, scene, dialogue
distribution, and character-staging distribution.

- [ ] **Step 4: Upgrade the passing fixture**

Expand the passing test screenplay across all three acts:

- distribute dialogue-bearing scenes and character appearances;
- add meaningful action/dialogue text, not repeated padding;
- keep exact provenance, anchors, materialized gaps, and required beats.

- [ ] **Step 5: Run focused tests GREEN**

Run the command from Step 2 and the existing
`FeatureFilmGateTests`.

---

### Task 7: Negation-aware required movie beats

**Files:**

- Modify: `.story-work/opus-candidates/storyline-2-temp/run_storyline2.py`
- Test: `.story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py`

- [ ] **Step 1: Write one negation regression per required beat**

For every `REQUIRED_MOVIE_BEATS` contract, preserve all required terms
and provenance but explicitly negate the event. Include:

```text
特纳托斯没有倒下。
能量柱没有留下弹坑。
冒险家没有找到虚脱的艾伦。
天空始终没有下雨。
绿色光束没有出现，石壁没有爆裂。
艾伦没有随商队启程。
```

Each document must report the corresponding missing-beat code.

- [ ] **Step 2: Run focused tests RED**

Run:

```powershell
py -3 -B .story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py NegatedRequiredBeatTests -v
```

- [ ] **Step 3: Add local affirmative-event matching**

Implement:

```python
BEAT_NEGATION = re.compile(
    r"(?:没有|没能|没|尚未|并未|未曾|从未|未|"
    r"不曾|不能|无法|始终没有|拒绝)"
)


def _term_has_affirmative_occurrence(text: str, term: str) -> bool:
    for match in re.finditer(re.escape(term), text):
        prefix = text[max(0, match.start() - 12):match.start()]
        if not BEAT_NEGATION.search(prefix):
            return True
    return False
```

`_block_has_exact_movie_beat()` must require every term in one
alternative group to have an affirmative local occurrence.

- [ ] **Step 4: Run focused tests GREEN**

Run the command from Step 2 and existing exact-beat tests.

---

### Task 8: Recover semantic-invalid writer calls and aggregate epochs

**Files:**

- Modify: `.story-work/opus-candidates/storyline-2-temp/run_storyline2.py`
- Test: `.story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py`

- [ ] **Step 1: Write failing recovery tests**

Cover:

```python
def test_writer_retries_completed_wrong_act_output() -> None: ...
def test_writer_retries_completed_wrong_partition_output() -> None: ...
def test_writer_retries_completed_semantic_contract_failure() -> None: ...
def test_aggregate_machine_failure_starts_new_writer_epoch() -> None: ...
def test_writer_replay_authenticates_failed_epochs() -> None: ...
```

The second invocation must create a new call directory and may succeed;
it must not re-raise forever from the original pending completed call.

- [ ] **Step 2: Run focused tests RED**

Run:

```powershell
py -3 -B .story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py WriterSemanticRecoveryTests -v
```

- [ ] **Step 3: Use act-specific schemas**

Add:

```python
def writer_schema_for_spec(spec: dict[str, Any]) -> dict[str, Any]:
    schema = copy.deepcopy(WRITER_SCHEMA)
    document = schema["properties"]["document"]
    document["properties"]["actCode"] = {"const": spec["actCode"]}
    shot_schema = (
        document["properties"]["scenes"]["items"]
        ["properties"]["shots"]["items"]
    )
    shot_schema["properties"]["shotId"] = {
        "type": "string",
        "enum": list(spec["shotIds"]),
    }
    return schema
```

Use it for the live call and replay envelope validation. Continue to
enforce exact ordered shot IDs after parsing.

- [ ] **Step 4: Journal completed semantic failures**

When transport succeeded but act code/partition/semantic validation
fails:

- preserve the completed call manifest;
- write a content-addressed semantic failure artifact;
- append a writer attempt with `status == "FAILED"` and
  `transportStatus == "COMPLETED"`;
- persist writer state without advancing `nextActOrdinal`;
- retry the same act in a new call directory.

Writer replay must authenticate both transport-failed and
semantic-failed attempts.

- [ ] **Step 5: Add recoverable aggregate writer epochs**

State must include:

```python
{
    "epoch": 1,
    "nextActOrdinal": 1,
    "successfulActs": [],
    "aggregateFailures": [],
}
```

When all three acts merge but machine validation fails:

- persist the invalid report and exact successful-call identities;
- append an immutable aggregate-failure record;
- increment `epoch`;
- reset `nextActOrdinal` and current `successfulActs`;
- persist state, then return an error.

The next invocation starts three new calls while preserving prior epoch
history. Final writer audit and replay authenticate every failed epoch
and exactly one successful final epoch.

- [ ] **Step 6: Run focused tests GREEN**

Run the command from Step 2 plus `WriterRecoveryTests` and writer replay
tests.

---

### Task 9: Recursive forbidden-localization validation

**Files:**

- Modify: `.story-work/opus-candidates/storyline-2-temp/run_storyline2.py`
- Test: `.story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py`

- [ ] **Step 1: Write hidden-field regressions**

Place `阿曼` independently in:

- `block.provenance.adaptation.noteZh`;
- `synopsisProvenance[*].textZh`;
- `dispositions[*].reasonZh`;
- character rationale/description;
- transition/continuity metadata.

Every case must produce `forbidden-old-name`.

- [ ] **Step 2: Run focused tests RED**

Run:

```powershell
py -3 -B .story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py RecursiveLocalizationTests -v
```

- [ ] **Step 3: Recursively scan every document string**

Add:

```python
def _iter_document_strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_document_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _iter_document_strings(item)
```

Final `movie_requirement_issues()` must add
`forbidden-old-name` if any persisted string contains `阿曼`.
Keep the initial writer normalization rejection as defense in depth.

- [ ] **Step 4: Run focused tests GREEN**

Run the command from Step 2 and rewrite/final-validation tests.

---

### Task 10: Full verification and two-stage re-review

**Files:**

- Verify only; no new files.

- [ ] **Step 1: Run every focused test class**

Run:

```powershell
py -3 -B .story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py `
  WriterPayloadQualityTests `
  WriterRecoveryTests `
  CanonicalGroundingReplayTests `
  FeatureFilmGateTests `
  RootSealTests -v
```

Expected: all pass.

- [ ] **Step 2: Run the full runner suite once**

Run:

```powershell
py -3 -B .story-work/opus-candidates/storyline-2-temp/test_run_storyline2.py -v
```

Expected: exit 0 and zero failures/errors.

- [ ] **Step 3: Run live input verification**

Run:

```powershell
py -3 -B .story-work/opus-candidates/storyline-2-temp/run_storyline2.py verify-input
```

Expected:

- evidence index: `381`;
- shots: `40`;
- video segments: `226`;
- repository issues: `[]`;
- source and timeline SHA-256 unchanged.

- [ ] **Step 4: Re-run specification review**

Provide immutable runner/test/source/timeline hashes to the existing specification reviewer. Require exact `SPEC_APPROVED`.

- [ ] **Step 5: Re-run independent quality review**

Provide the same immutable hashes to Curie. Require exact `QUALITY_APPROVED`.

- [ ] **Step 6: Do not commit**

Per user instruction, leave all changes local and do not commit, push, publish, or mutate public story data.
