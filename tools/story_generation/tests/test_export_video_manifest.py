import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.story_generation import export as story_export
from tools.story_generation.export import (
    _safe_video_relative_path,
    export_full_candidate,
)
from tools.video_dataset.paths import canonical_reference_frame_path


def valid_catalog(videos=None):
    return {
        "schemaVersion": 1,
        "videos": (
            videos
            if videos is not None
            else [
                {
                    "videoId": "video-1",
                    "relativePath": "录像/video 1.mp4",
                    "displayName": "录像一",
                    "title": "第一段录像",
                    "durationMs": 10_000,
                    "contentSha256": "sha256:" + ("1" * 64),
                }
            ]
        ),
    }


def valid_reference(frame_paths, **overrides):
    reference = {
        "videoId": "video-1",
        "segmentId": "segment-1",
        "startMs": 1_000,
        "endMs": 2_000,
        "confidence": 1.0,
        "status": "high-confidence",
        "reviewStatus": "reviewed",
        "usage": "usable",
        "referenceFramePaths": frame_paths,
    }
    reference.update(overrides)
    return reference


def valid_generation_record(references, **overrides):
    record = {
        "schemaVersion": 1,
        "storylineId": "1",
        "storylineTitleZh": "测试故事线",
        "sceneId": "scene-1",
        "shotId": "shot-1",
        "sceneHeadingZh": "内景 · 测试场景 · 日",
        "screenplayZh": "冒险家检查录像证据。",
        "actionsZh": ["冒险家检查录像证据。"],
        "dialogueZh": [],
        "charactersZh": ["冒险家"],
        "dramaticIntentZh": "确认录像与剧本镜头一致。",
        "cameraGuidanceZh": [],
        "targetDurationSeconds": 4,
        "continuity": {
            "inputZh": "冒险家抵达现场。",
            "outputZh": "证据得到确认。",
        },
        "positivePromptZh": "内景，冒险家检查录像证据",
        "negativePromptZh": "游戏 HUD、任务追踪、按键提示",
        "videoStatus": "available",
        "videoReferences": references,
        "reviewStatus": "reviewed",
        "provenance": {
            "questEvidenceIds": [],
            "cutsceneEvidenceIds": [],
        },
    }
    record.update(overrides)
    return record


def valid_main_document():
    return {
        "schemaVersion": 2,
        "storyline": {
            "storylineId": "1",
            "groupIds": [1],
            "slug": "1",
            "displayTitle": "测试故事线",
        },
        "questIds": [],
        "cutsceneIds": [],
        "synopsisZh": "用于视频导出契约测试。",
        "scenes": [
            {
                "sequence": 1,
                "sceneId": "scene-1",
                "headingZh": "内景 · 测试场景 · 日",
                "questIds": [],
                "shots": [
                    {
                        "sequence": 1,
                        "shotId": "shot-1",
                        "blocks": [],
                        "characters": [],
                        "provenance": {
                            "questEvidenceIds": [],
                            "cutsceneEvidenceIds": [],
                        },
                    }
                ],
            }
        ],
    }


def valid_export_audit():
    return {
        "schemaVersion": 2,
        "generatedAtUtc": "2026-07-31T00:00:00+00:00",
        "sourceDigest": "sha256:video-manifest-test",
        "coverage": {
            "mainQuests": "0 / 0",
            "mainStorylines": "1 / 1",
        },
    }


class RootVideoManifestTests(unittest.TestCase):
    def write_story_snapshot(self, root: Path) -> None:
        document = valid_main_document()
        story_export.export_main_candidate(
            root,
            {
                "schemaVersion": 2,
                "sourceDigest": "sha256:video-manifest-test",
                "storylines": [
                    {
                        **document["storyline"],
                        "questIds": [],
                    }
                ],
            },
            {"1": document},
            valid_export_audit(),
        )

    def write_video_dataset(
        self,
        root: Path,
        *,
        manifest_overrides=None,
        omitted_paths=(),
        frame_paths=None,
        write_frames=True,
        catalog=None,
        catalog_contents=None,
        reference_overrides=None,
        shard_overrides=None,
        shard_contents=None,
        generation_contents=None,
        generation_overrides=None,
        alignment_contents=None,
        alignment_overrides=None,
        segment_overrides=None,
        shot_id="shot-1",
        extra_frame_paths=(),
        bind_story_snapshot_digest=True,
    ):
        video_root = root / "video"
        video_root.mkdir(parents=True)
        frame_paths = frame_paths or [
            "frames/video-1/segment-1/first.jpg"
        ]
        references = [
            valid_reference(
                frame_paths,
                **(reference_overrides or {}),
            )
        ]
        shard = {
            "schemaVersion": 1,
            "shotId": shot_id,
            "videoStatus": "available",
            "reviewStatus": "reviewed",
            "videoReferences": references,
        }
        shard.update(shard_overrides or {})
        generation_record = valid_generation_record(
            shard.get("videoReferences"),
            shotId=shot_id,
        )
        generation_record.update(generation_overrides or {})
        alignment_row = {
            "alignmentId": f"align-video-1-segment-1-{shot_id}",
            "shotId": shot_id,
            **references[0],
        }
        alignment_row.update(alignment_overrides or {})
        segment_row = {
            "schemaVersion": 1,
            "segmentId": "segment-1",
            "videoId": "video-1",
            "startMs": 1_000,
            "endMs": 2_000,
            "usage": "usable",
            "referenceFramePaths": frame_paths,
        }
        segment_row.update(segment_overrides or {})
        manifest = {
            "schemaVersion": 1,
            "catalogPath": "video-catalog.json",
            "segmentDatasetPath": "video-segments.jsonl",
            "generationDatasetPath": "video-generation-dataset.jsonl",
            "alignmentDatasetPath": "shot-video-alignments.jsonl",
            "byShotPathTemplate": "alignments/by-shot/{shotId}.json",
            "storylineCount": 1,
            "segmentCount": 1,
            "generationRecordCount": 1,
            "alignmentCount": 1,
        }
        manifest.update(manifest_overrides or {})
        canonical_files = {
            "catalogPath": (
                "video-catalog.json",
                (
                    catalog_contents
                    if catalog_contents is not None
                    else json.dumps(catalog or valid_catalog())
                ),
            ),
            "segmentDatasetPath": (
                "video-segments.jsonl",
                json.dumps(segment_row) + "\n",
            ),
            "generationDatasetPath": (
                "video-generation-dataset.jsonl",
                (
                    generation_contents
                    if generation_contents is not None
                    else json.dumps(generation_record) + "\n"
                ),
            ),
            "alignmentDatasetPath": (
                "shot-video-alignments.jsonl",
                (
                    alignment_contents
                    if alignment_contents is not None
                    else json.dumps(alignment_row) + "\n"
                ),
            ),
        }
        for field, (relative_path, contents) in canonical_files.items():
            if field in omitted_paths:
                continue
            path = video_root / relative_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(contents, encoding="utf-8")
        if "byShotPathTemplate" not in omitted_paths:
            shard_path = (
                video_root
                / "alignments"
                / "by-shot"
                / f"{shot_id}.json"
            )
            shard_path.parent.mkdir(parents=True, exist_ok=True)
            shard_path.write_text(
                (
                    shard_contents
                    if shard_contents is not None
                    else json.dumps(shard)
                ),
                encoding="utf-8",
            )
        if write_frames:
            for frame_path in [*frame_paths, *extra_frame_paths]:
                path = video_root / frame_path
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"jpeg")
        if (
            bind_story_snapshot_digest
            and "storySnapshotDigest"
            not in (manifest_overrides or {})
        ):
            self.write_story_snapshot(root)
            digest = story_export._story_snapshot_digest(root)
            self.assertIsNotNone(digest)
            manifest["storySnapshotDigest"] = digest
        (video_root / "manifest.json").write_text(
            json.dumps(manifest),
            encoding="utf-8",
        )

    def export(self, root: Path, **options):
        document = valid_main_document()
        return export_full_candidate(
            root,
            source={
                "schemaVersion": 2,
                "sourceDigest": "sha256:video-manifest-test",
                "quests": [],
            },
            main_documents={"1": document},
            side_documents={},
            quest_summaries={},
            cutscenes=[],
            matches={},
            audit=valid_export_audit(),
            **options,
        )

    def test_manifest_missing_catalog_is_not_advertised(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(
                root,
                omitted_paths={"catalogPath"},
            )

            manifest = self.export(root)

            self.assertNotIn("video", manifest)

    def test_manifest_missing_segment_authority_is_not_advertised(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(
                root,
                omitted_paths={"segmentDatasetPath"},
            )

            manifest = self.export(root)

            self.assertNotIn("video", manifest)

    def test_empty_or_malformed_catalog_is_not_advertised(self):
        invalid_catalogs = (
            "",
            "not-json",
            json.dumps({}),
            json.dumps({"schemaVersion": 1, "videos": []}),
        )
        for catalog_contents in invalid_catalogs:
            with self.subTest(catalog_contents=catalog_contents):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    self.write_video_dataset(
                        root,
                        catalog_contents=catalog_contents,
                    )

                    manifest = self.export(root)

                    self.assertNotIn("video", manifest)

    def test_duplicate_catalog_video_ids_are_not_advertised(self):
        duplicate = {
            "videoId": "video-1",
            "relativePath": "录像/duplicate.mp4",
            "durationMs": 10_000,
            "contentSha256": "sha256:" + ("2" * 64),
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(
                root,
                catalog=valid_catalog(
                    [
                        valid_catalog()["videos"][0],
                        duplicate,
                    ]
                ),
            )

            manifest = self.export(root)

            self.assertNotIn("video", manifest)

    def test_catalog_rows_require_contract_content_digest(self):
        catalog = valid_catalog()
        del catalog["videos"][0]["contentSha256"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(root, catalog=catalog)

            manifest = self.export(root)

            self.assertNotIn("video", manifest)

    def test_manifest_integer_contract_is_exact_and_nonnegative(self):
        cases = (
            ("schemaVersion", None),
            ("schemaVersion", 2),
            ("schemaVersion", "1"),
            ("schemaVersion", True),
            ("storylineCount", None),
            ("storylineCount", -1),
            ("storylineCount", "1"),
            ("storylineCount", True),
            ("generationRecordCount", None),
            ("generationRecordCount", -1),
            ("generationRecordCount", "1"),
            ("generationRecordCount", True),
            ("alignmentCount", None),
            ("alignmentCount", -1),
            ("alignmentCount", "1"),
            ("alignmentCount", True),
        )
        for field, value in cases:
            with self.subTest(field=field, value=value):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    self.write_video_dataset(
                        root,
                        manifest_overrides={field: value},
                    )

                    manifest = self.export(root)

                    self.assertNotIn("video", manifest)

    def test_malformed_non_object_or_blank_jsonl_rows_are_not_advertised(
        self,
    ):
        references = [
            valid_reference(
                ["frames/video-1/segment-1/first.jpg"]
            )
        ]
        generation_row = json.dumps(
            valid_generation_record(references)
        )
        alignment_row = json.dumps(
            {
                "shotId": "shot-1",
                **references[0],
            }
        )
        cases = (
            {"generation_contents": "{not-json\n"},
            {"generation_contents": "[]\n"},
            {"generation_contents": generation_row + "\n\n"},
            {"alignment_contents": "{not-json\n"},
            {"alignment_contents": "[]\n"},
            {"alignment_contents": alignment_row + "\n\n"},
        )
        for options in cases:
            with self.subTest(options=options):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    self.write_video_dataset(root, **options)

                    manifest = self.export(root)

                    self.assertNotIn("video", manifest)

    def test_declared_jsonl_counts_must_match_rows(self):
        cases = (
            {"generationRecordCount": 2},
            {"alignmentCount": 2},
        )
        for manifest_overrides in cases:
            with self.subTest(
                manifest_overrides=manifest_overrides
            ):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    self.write_video_dataset(
                        root,
                        manifest_overrides=manifest_overrides,
                    )

                    manifest = self.export(root)

                    self.assertNotIn("video", manifest)

    def test_generation_rows_must_match_corresponding_shards(self):
        frame_paths = ["frames/video-1/segment-1/first.jpg"]
        references = [valid_reference(frame_paths)]
        cases = (
            valid_generation_record(
                references,
                shotId="shot-other",
            ),
            valid_generation_record(
                [
                    valid_reference(
                        frame_paths,
                        confidence=0.5,
                    )
                ]
            ),
        )
        for generation_record in cases:
            with self.subTest(
                generation_record=generation_record
            ):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    self.write_video_dataset(
                        root,
                        generation_contents=(
                            json.dumps(generation_record) + "\n"
                        ),
                    )

                    manifest = self.export(root)

                    self.assertNotIn("video", manifest)

    def test_generation_rows_must_satisfy_the_generation_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(
                root,
                generation_overrides={"schemaVersion": None},
            )

            manifest = self.export(root)

            self.assertNotIn("video", manifest)

    def test_generation_shot_ids_must_come_from_candidate_story(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(root, shot_id="shot-unknown")

            manifest = self.export(root)

            self.assertNotIn("video", manifest)

    def test_manifest_storyline_count_must_match_generation_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(
                root,
                manifest_overrides={"storylineCount": 2},
            )

            manifest = self.export(root)

            self.assertNotIn("video", manifest)

    def test_alignment_rows_are_semantically_validated(self):
        reference = valid_reference(
            ["frames/video-1/segment-1/first.jpg"]
        )
        valid_alignment = {
            "alignmentId": "align-video-1-segment-1-shot-1",
            "shotId": "shot-1",
            **reference,
        }
        invalid_rows = (
            {key: value for key, value in valid_alignment.items()
             if key != "alignmentId"},
            {
                **valid_alignment,
                "status": "candidate",
            },
            {
                **valid_alignment,
                "shotId": "shot-unknown",
            },
        )
        for row in invalid_rows:
            with (
                self.subTest(row=row),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                self.write_video_dataset(
                    root,
                    alignment_contents=json.dumps(row) + "\n",
                )

                manifest = self.export(root)

                self.assertNotIn("video", manifest)

    def test_alignment_references_must_match_generation_and_shards(self):
        cases = (
            (
                {"endMs": 2_100},
                (),
            ),
            (
                {
                    "confidence": 0.8,
                    "status": "candidate",
                },
                (),
            ),
            (
                {
                    "referenceFramePaths": [
                        "frames/video-1/segment-1/alternate.jpg"
                    ]
                },
                ("frames/video-1/segment-1/alternate.jpg",),
            ),
        )
        for alignment_overrides, extra_frame_paths in cases:
            with (
                self.subTest(
                    alignment_overrides=alignment_overrides
                ),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                self.write_video_dataset(
                    root,
                    alignment_overrides=alignment_overrides,
                    extra_frame_paths=extra_frame_paths,
                )

                manifest = self.export(root)

                self.assertNotIn("video", manifest)

    def test_alignment_and_generation_cannot_define_segment_authority(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(
                root,
                reference_overrides={
                    "startMs": 900,
                    "endMs": 2_100,
                },
            )

            manifest = self.export(root)

            self.assertNotIn("video", manifest)

    def test_alignment_only_referenced_frames_must_exist(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(
                root,
                write_frames=False,
                reference_overrides={
                    "confidence": 0.5,
                    "status": "unresolved",
                    "reviewStatus": "unreviewed",
                    "usage": "unresolved",
                },
                segment_overrides={"usage": "unresolved"},
                generation_overrides={
                    "videoStatus": "missing",
                    "reviewStatus": "unreviewed",
                    "videoReferences": [],
                },
                shard_overrides={
                    "videoStatus": "missing",
                    "reviewStatus": "unreviewed",
                    "videoReferences": [],
                },
            )

            manifest = self.export(root)

            self.assertNotIn("video", manifest)

    def test_omits_video_when_dataset_is_absent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            manifest = self.export(root)

            self.assertNotIn("video", manifest)
            self.assertTrue((root / "main" / "manifest.json").is_file())
            self.assertTrue((root / "side" / "manifest.json").is_file())

    def test_unsafe_dependency_paths_are_not_advertised(self):
        unsafe_paths = {
            "catalogPath": "../video-catalog.json",
            "generationDatasetPath": "../video-generation-dataset.jsonl",
            "alignmentDatasetPath": "../shot-video-alignments.jsonl",
            "byShotPathTemplate": "../by-shot/{shotId}.json",
        }
        for field, unsafe_path in unsafe_paths.items():
            with self.subTest(field=field):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    self.write_video_dataset(
                        root,
                        manifest_overrides={field: unsafe_path},
                    )
                    escaped_path = (
                        root
                        / "video"
                        / unsafe_path.replace("{shotId}", "shot-1")
                    )
                    escaped_path.parent.mkdir(parents=True, exist_ok=True)
                    escaped_path.write_text("{}", encoding="utf-8")

                    manifest = self.export(root)

                    self.assertNotIn("video", manifest)

    def test_encoded_dependency_paths_are_not_advertised(self):
        encoded_paths = (
            "%2e%2e/video-catalog.json",
            "%25252e%25252e/video-catalog.json",
        )
        for encoded_path in encoded_paths:
            with self.subTest(encoded_path=encoded_path):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    self.write_video_dataset(
                        root,
                        manifest_overrides={"catalogPath": encoded_path},
                    )
                    encoded_catalog = root / "video" / encoded_path
                    encoded_catalog.parent.mkdir(
                        parents=True,
                        exist_ok=True,
                    )
                    encoded_catalog.write_text("{}", encoding="utf-8")

                    manifest = self.export(root)

                    self.assertNotIn("video", manifest)

    def test_missing_referenced_frame_is_not_advertised(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(root, write_frames=False)

            manifest = self.export(root)

            self.assertNotIn("video", manifest)

    def test_unsafe_frame_path_is_not_advertised(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(
                root,
                frame_paths=["../outside.jpg"],
                write_frames=False,
            )
            (root / "outside.jpg").write_bytes(b"jpeg")

            manifest = self.export(root)

            self.assertNotIn("video", manifest)

    def test_encoded_frame_paths_follow_canonical_video_policy(self):
        encoded_segments = (
            "%2e%2e",
            "%25252e%25252e",
        )
        for encoded_segment in encoded_segments:
            with self.subTest(encoded_segment=encoded_segment):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    self.write_video_dataset(
                        root,
                        frame_paths=[
                            f"frames/{encoded_segment}/outside.jpg"
                        ],
                    )

                    manifest = self.export(root)

                    self.assertIsNotNone(
                        canonical_reference_frame_path(
                            f"frames/{encoded_segment}/outside.jpg"
                        )
                    )
                    self.assertIn("video", manifest)

    def test_path_policy_rejects_reserved_url_and_control_characters(self):
        unsafe_paths = (
            "frames/video%20one/first.jpg",
            "frames/video:one/first.jpg",
            "frames/video-one/first.jpg?download=1",
            "frames/video-one/first.jpg#preview",
            "frames\\video-one\\first.jpg",
            "frames/video-one/\tfirst.jpg",
            "frames/video-one/\x7ffirst.jpg",
            "../frames/first.jpg",
            "/frames/first.jpg",
            "frames/" + ("a" * 2_048) + ".jpg",
        )

        for unsafe_path in unsafe_paths:
            with self.subTest(unsafe_path=repr(unsafe_path)):
                self.assertIsNone(
                    _safe_video_relative_path(unsafe_path)
                )

    def test_unicode_and_spaces_remain_valid_artifact_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dependency_paths = {
                "catalogPath": "目录/video catalog.json",
                "generationDatasetPath": (
                    "生成数据/video generation dataset.jsonl"
                ),
                "alignmentDatasetPath": (
                    "对齐数据/shot video alignments.jsonl"
                ),
            }
            frame_path = "frames/角色 一/片段 1/首帧.jpg"
            self.write_video_dataset(
                root,
                manifest_overrides=dependency_paths,
                frame_paths=[frame_path],
            )
            canonical_paths = {
                "catalogPath": "video-catalog.json",
                "generationDatasetPath": (
                    "video-generation-dataset.jsonl"
                ),
                "alignmentDatasetPath": "shot-video-alignments.jsonl",
            }
            for field, path in dependency_paths.items():
                dependency = root / "video" / path
                dependency.parent.mkdir(parents=True, exist_ok=True)
                dependency.write_bytes(
                    (
                        root
                        / "video"
                        / canonical_paths[field]
                    ).read_bytes()
                )

            manifest = self.export(root)

            self.assertIn("video", manifest)

    def test_malformed_or_mismatched_shard_is_not_advertised(self):
        cases = (
            {"shard_contents": "not-json"},
            {"shard_overrides": {"shotId": "shot-other"}},
        )
        for options in cases:
            with self.subTest(options=options):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    self.write_video_dataset(root, **options)

                    manifest = self.export(root)

                    self.assertNotIn("video", manifest)

    def test_unknown_reference_video_id_is_not_advertised(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(
                root,
                reference_overrides={"videoId": "video-unknown"},
            )

            manifest = self.export(root)

            self.assertNotIn("video", manifest)

    def test_malformed_video_references_are_not_advertised(self):
        invalid_references = (
            {"videoId": ""},
            {"segmentId": ""},
            {"startMs": -1},
            {"endMs": 1_000},
            {"confidence": 1.1},
            {"status": "invalid"},
            {"reviewStatus": "invalid"},
            {"usage": "invalid"},
            {"referenceFramePaths": "not-a-list"},
            {"referenceFramePaths": []},
        )
        for overrides in invalid_references:
            with self.subTest(overrides=overrides):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    self.write_video_dataset(
                        root,
                        reference_overrides=overrides,
                    )

                    manifest = self.export(root)

                    self.assertNotIn("video", manifest)

    def test_nonusable_video_references_are_not_advertised(self):
        for usage in ("commentary", "gameplay-heavy", "unresolved"):
            with (
                self.subTest(usage=usage),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                self.write_video_dataset(
                    root,
                    reference_overrides={"usage": usage},
                )

                manifest = self.export(root)

                self.assertNotIn("video", manifest)

    def test_frame_reference_policy_matches_video_canonical_validator(
        self,
    ):
        cases = (
            "frames/video-1/segment-1/first.jpg",
            r"frames\video-1\segment-1\first.jpg",
            "frames/video-1/C:/first.jpg",
            "frames/video-1//segment-1/first.jpg",
            "frames/video-1/con/first.jpg",
        )
        for frame_path in cases:
            with self.subTest(frame_path=frame_path):
                reference = valid_reference([frame_path])
                shard = {
                    "schemaVersion": 1,
                    "shotId": "shot-1",
                    "videoStatus": "available",
                    "reviewStatus": "reviewed",
                    "videoReferences": [reference],
                }
                expected = (
                    canonical_reference_frame_path(frame_path)
                    is not None
                )

                with patch.object(
                    story_export,
                    "_existing_video_file",
                    return_value=Path("frame.jpg"),
                ):
                    actual = story_export._video_shard_is_valid(
                        Path("video"),
                        shard,
                        expected_shot_id="shot-1",
                        catalog_video_ids={"video-1"},
                        frame_cache={},
                    )

                self.assertEqual(expected, actual)

    def test_complete_frame_backed_video_dataset_is_advertised(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(root)
            self.export(root)
            digest = story_export._story_snapshot_digest(root)
            self.assertIsNotNone(digest)
            video_manifest_path = root / "video" / "manifest.json"
            video_manifest = json.loads(
                video_manifest_path.read_text(encoding="utf-8")
            )
            video_manifest["storySnapshotDigest"] = digest
            video_manifest_path.write_text(
                json.dumps(video_manifest),
                encoding="utf-8",
            )

            manifest = self.export(root)

            expected = {
                "manifestPath": "video/manifest.json",
                "available": True,
                "storySnapshotDigest": digest,
            }
            self.assertEqual(expected, manifest["video"])
            written = json.loads(
                (root / "manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(expected, written["video"])

    def test_mismatched_story_snapshot_digest_is_not_advertised(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(
                root,
                manifest_overrides={
                    "storySnapshotDigest": "sha256:" + ("0" * 64)
                },
            )

            manifest = self.export(root)

            self.assertNotIn("video", manifest)

    def test_missing_story_snapshot_digest_is_not_advertised(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_video_dataset(
                root,
                bind_story_snapshot_digest=False,
            )

            manifest = self.export(root)

            self.assertNotIn("video", manifest)

    def test_external_manifest_override_is_not_supported(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            external = root / "external" / "manifest.json"
            external.parent.mkdir(parents=True)
            external.write_text("{}", encoding="utf-8")

            with self.assertRaises(TypeError):
                self.export(root, video_manifest_path=external)


if __name__ == "__main__":
    unittest.main()
