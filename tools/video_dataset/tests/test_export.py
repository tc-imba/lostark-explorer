from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


def story_fixture() -> dict[str, object]:
    return {
        "schemaVersion": 2,
        "storyline": {
            "storylineId": "0",
            "displayTitle": "序幕：遗忘之地",
        },
        "scenes": [
            {
                "sceneId": "scene-0-001",
                "headingZh": "内景 · 神秘空间 · 日",
                "continuity": {
                    "inZh": "无",
                    "outZh": "光柱升起",
                },
                "shots": [
                    {
                        "shotId": "shot-0-001",
                        "characters": [
                            {"displayName": "贝拉"},
                            {"displayName": "冒险家"},
                        ],
                        "blocks": [
                            {
                                "type": "action",
                                "textZh": "贝拉从光中现身。",
                                "provenance": {
                                    "evidenceIds": [
                                        "Q101901:summary:0001"
                                    ]
                                },
                            },
                            {
                                "type": "dialogue",
                                "speakerZh": "贝拉",
                                "textZh": "我是贝拉……",
                                "provenance": {
                                    "evidenceIds": [
                                        "Q101901:dialogue:0001"
                                    ]
                                },
                            },
                        ],
                        "provenance": {
                            "questEvidenceIds": [
                                "Q101901:summary:0001",
                                "Q101901:dialogue:0001",
                            ],
                            "cutsceneEvidenceIds": [],
                        },
                    },
                    {
                        "shotId": "shot-0-002",
                        "characters": [],
                        "blocks": [
                            {
                                "type": "action",
                                "textZh": "光柱升起。",
                                "provenance": {
                                    "evidenceIds": [
                                        "Q101901:dialogue:0006"
                                    ]
                                },
                            }
                        ],
                        "provenance": {
                            "questEvidenceIds": [
                                "Q101901:dialogue:0006"
                            ],
                            "cutsceneEvidenceIds": [],
                        },
                    },
                ],
            }
        ],
    }


class VideoGenerationExportTests(unittest.TestCase):
    def test_json_writer_cleans_temporary_on_system_exceptions(self):
        from tools.video_dataset import export as video_export

        failures = (
            KeyboardInterrupt("stop"),
            MemoryError("memory"),
            SystemExit(23),
        )
        for original in failures:
            with (
                self.subTest(error=type(original).__name__),
                tempfile.TemporaryDirectory() as directory,
            ):
                output = Path(directory) / "manifest.json"
                token = "a" * 32
                temporary = output.with_name(
                    f".{output.name}.{token}.tmp"
                )
                with (
                    patch.object(
                        video_export.secrets,
                        "token_hex",
                        return_value=token,
                    ),
                    patch.object(
                        video_export.os,
                        "replace",
                        side_effect=original,
                    ),
                    self.assertRaises(type(original)) as caught,
                ):
                    video_export._write_json(output, {"value": 1})

                self.assertIs(original, caught.exception)
                self.assertFalse(temporary.exists())

    def test_frame_writer_cleans_temporary_on_system_exceptions(self):
        from tools.video_dataset import export as video_export

        failures = (
            KeyboardInterrupt("stop"),
            MemoryError("memory"),
            SystemExit(23),
        )
        for original in failures:
            with (
                self.subTest(error=type(original).__name__),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                dataset = root / "dataset"
                public = root / "public"
                source = (
                    dataset
                    / "frames"
                    / "video-a"
                    / "segment-a"
                    / "first.jpg"
                )
                source.parent.mkdir(parents=True)
                source.write_bytes(b"\xff\xd8fixture\xff\xd9")
                destination = (
                    public
                    / "frames"
                    / "video-a"
                    / "segment-a"
                    / "first.jpg"
                )
                token = "b" * 32
                temporary = destination.with_name(
                    f".{destination.name}.{token}.tmp"
                )
                with (
                    patch.object(
                        video_export.secrets,
                        "token_hex",
                        return_value=token,
                    ),
                    patch.object(
                        video_export.shutil,
                        "copyfileobj",
                        side_effect=original,
                    ),
                    self.assertRaises(type(original)) as caught,
                ):
                    video_export.publish_reference_frames(
                        dataset_root=dataset,
                        public_output=public,
                        references=[
                            {
                                "referenceFramePaths": [
                                    "frames/video-a/segment-a/first.jpg"
                                ]
                            }
                        ],
                    )

                self.assertIs(original, caught.exception)
                self.assertFalse(temporary.exists())

    def test_exports_generation_records_and_by_shot_references(self):
        from tools.video_dataset.export import export_generation_dataset

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            manifest = export_generation_dataset(
                output=output,
                stories={"0": story_fixture()},
                catalog={
                    "videos": [
                        {
                            "videoId": "video-a",
                            "relativePath": "clip.mp4",
                            "durationMs": 10_000,
                        }
                    ]
                },
                segments={
                    "seg-video-a-0001": {
                        "videoId": "video-a",
                        "startMs": 1_000,
                        "endMs": 5_000,
                        "usage": "usable",
                        "referenceFramePaths": [
                            "frames/video-a/seg-video-a-0001/first.jpg"
                        ],
                    }
                },
                alignments=[
                    {
                        "videoId": "video-a",
                        "segmentId": "seg-video-a-0001",
                        "shotId": "shot-0-001",
                        "startMs": 1_000,
                        "endMs": 5_000,
                        "confidence": 0.95,
                        "status": "high-confidence",
                        "reviewStatus": "reviewed",
                        "referenceFramePaths": [
                            "frames/video-a/seg-video-a-0001/first.jpg"
                        ],
                    }
                ],
            )
            records = [
                json.loads(line)
                for line in (
                    output / "video-generation-dataset.jsonl"
                ).read_text(encoding="utf-8").splitlines()
            ]
            by_shot = json.loads(
                (
                    output
                    / "alignments"
                    / "by-shot"
                    / "shot-0-001.json"
                ).read_text(encoding="utf-8")
            )
            segment_rows = [
                json.loads(line)
                for line in (
                    output / "video-segments.jsonl"
                ).read_text(encoding="utf-8").splitlines()
            ]

        self.assertEqual(2, manifest["generationRecordCount"])
        self.assertEqual("video-segments.jsonl", manifest["segmentDatasetPath"])
        self.assertEqual(1, manifest["segmentCount"])
        self.assertEqual(
            [
                {
                    "schemaVersion": 1,
                    "segmentId": "seg-video-a-0001",
                    "videoId": "video-a",
                    "startMs": 1_000,
                    "endMs": 5_000,
                    "usage": "usable",
                    "referenceFramePaths": [
                        "frames/video-a/seg-video-a-0001/first.jpg"
                    ],
                }
            ],
            segment_rows,
        )
        self.assertEqual("available", records[0]["videoStatus"])
        self.assertEqual(1_000, records[0]["videoReferences"][0]["startMs"])
        self.assertIn("游戏 HUD", records[0]["negativePromptZh"])
        self.assertEqual(
            ["Q101901:summary:0001", "Q101901:dialogue:0001"],
            records[0]["provenance"]["questEvidenceIds"],
        )
        self.assertEqual("missing", records[1]["videoStatus"])
        self.assertEqual([], records[1]["videoReferences"])
        self.assertEqual("shot-0-001", by_shot["shotId"])
        self.assertEqual(1, len(by_shot["videoReferences"]))

    def test_unresolved_alignments_export_raw_but_not_as_generation_references(
        self,
    ):
        from tools.video_dataset.export import export_generation_dataset

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            manifest = export_generation_dataset(
                output=output,
                stories={"0": story_fixture()},
                catalog={
                    "videos": [
                        {
                            "videoId": "video-a",
                            "relativePath": "clip.mp4",
                            "durationMs": 10_000,
                        }
                    ]
                },
                segments={
                    "seg-video-a-0001": {
                        "videoId": "video-a",
                        "startMs": 1_000,
                        "endMs": 5_000,
                        "usage": "unresolved",
                    }
                },
                alignments=[
                    {
                        "videoId": "video-a",
                        "segmentId": "seg-video-a-0001",
                        "shotId": "shot-0-001",
                        "startMs": 1_000,
                        "endMs": 5_000,
                        "confidence": 0.95,
                        "status": "high-confidence",
                        "reviewStatus": "unreviewed",
                        "usage": "unresolved",
                        "referenceFramePaths": [
                            "frames/video-a/seg-video-a-0001/first.jpg"
                        ],
                    }
                ],
            )
            records = [
                json.loads(line)
                for line in (
                    output / "video-generation-dataset.jsonl"
                ).read_text(encoding="utf-8").splitlines()
            ]
            raw_alignments = [
                json.loads(line)
                for line in (
                    output / "shot-video-alignments.jsonl"
                ).read_text(encoding="utf-8").splitlines()
            ]

        self.assertEqual(1, manifest["alignmentCount"])
        self.assertEqual(1, len(raw_alignments))
        self.assertEqual("missing", records[0]["videoStatus"])
        self.assertEqual([], records[0]["videoReferences"])

    def test_publishes_only_referenced_frames_below_public_output(self):
        from tools.video_dataset.export import publish_reference_frames

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = root / "dataset"
            public = root / "public"
            source = (
                dataset
                / "frames"
                / "video-a"
                / "seg-video-a-0001"
                / "first.jpg"
            )
            source.parent.mkdir(parents=True)
            source.write_bytes(b"\xff\xd8fixture\xff\xd9")

            copied = publish_reference_frames(
                dataset_root=dataset,
                public_output=public,
                references=[
                    {
                        "referenceFramePaths": [
                            "frames/video-a/seg-video-a-0001/first.jpg"
                        ]
                    }
                ],
            )

            published = (
                public
                / "frames"
                / "video-a"
                / "seg-video-a-0001"
                / "first.jpg"
            )
            published_bytes = published.read_bytes()

        self.assertEqual(1, copied)
        self.assertEqual(b"\xff\xd8fixture\xff\xd9", published_bytes)

    def test_rejects_noncanonical_posix_reference_frame_paths(self):
        from tools.video_dataset.export import (
            VideoExportError,
            publish_reference_frames,
        )

        cases = (
            r"frames\video-a\seg-video-a-0001\first.jpg",
            "frames/video-a//seg-video-a-0001/first.jpg",
        )
        for raw_path in cases:
            with (
                self.subTest(raw_path=raw_path),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                dataset = root / "dataset"
                public = root / "public"
                source = (
                    dataset
                    / "frames"
                    / "video-a"
                    / "seg-video-a-0001"
                    / "first.jpg"
                )
                source.parent.mkdir(parents=True)
                source.write_bytes(b"\xff\xd8fixture\xff\xd9")

                with self.assertRaises(VideoExportError):
                    publish_reference_frames(
                        dataset_root=dataset,
                        public_output=public,
                        references=[
                            {"referenceFramePaths": [raw_path]}
                        ],
                    )

                self.assertFalse(
                    (
                        public
                        / "frames"
                        / "video-a"
                        / "seg-video-a-0001"
                        / "first.jpg"
                    ).exists()
                )


if __name__ == "__main__":
    unittest.main()
