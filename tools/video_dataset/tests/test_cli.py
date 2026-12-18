from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tools.video_dataset import (
    SHOT_VIDEO_ALIGNMENT_SCHEMA_VERSION,
    VIDEO_CATALOG_SCHEMA_VERSION,
    VIDEO_SEGMENTS_SCHEMA_VERSION,
)
from tools.video_dataset import cli, publication
from tools.video_dataset.alignment import VideoAlignmentError
from tools.video_dataset.catalog import CatalogError
from tools.video_dataset.cli import EXIT_PROCESSING, main, parser
from tools.video_dataset.observations import (
    VIDEO_OBSERVATIONS_SCHEMA_VERSION,
)
from tools.video_dataset.publication import (
    TARGET_NAME,
    PublicationError,
    exclusive_index_lock,
    open_output_directory,
)
from tools.video_dataset.tooling import MediaTools, VideoToolError
from tools.story_generation import export as story_export
from tools.story_generation.pipeline import FullStoryPipeline


def catalog_fixture(*, scan_status: str = "complete") -> dict[str, object]:
    digest = "sha256:" + hashlib.sha256(b"video").hexdigest()
    identity_token = (
        "identity-sha256:"
        + hashlib.sha256(b"fixture-identity").hexdigest()
    )
    scan_issues: list[dict[str, str]] = []
    skipped: list[dict[str, object]] = []
    if scan_status == "partial":
        scan_issues.append(
            {
                "relativePath": "unavailable",
                "reason": "directory-unavailable",
            }
        )
        skipped.append(
            {
                "relativePath": "unavailable",
                "stage": "discovery",
                "reason": "directory-unavailable",
            }
        )
    return {
        "schemaVersion": VIDEO_CATALOG_SCHEMA_VERSION,
        "root": {
            "pathPolicy": "video-root-relative-posix",
            "sourceAccess": "read-only",
        },
        "scanStatus": scan_status,
        "scanIssues": scan_issues,
        "videos": [
            {
                "videoId": "video-ffabf9ce7c33c405",
                "relativePath": "clip.mp4",
                "contentSha256": digest,
                "byteSize": 5,
                "mtimeNs": 100,
                "sourceState": {
                    "identityToken": identity_token,
                    "byteSize": 5,
                    "mtimeNs": 100,
                    "contentSha256": digest,
                },
                "durationMs": 12_346,
                "selectedVideoStreamIndex": 0,
                "width": 1920,
                "height": 1080,
                "frameRate": {
                    "numerator": 30_000,
                    "denominator": 1_001,
                },
                "videoCodec": "h264",
                "audioCodec": "aac",
                "audioStreams": [
                    {
                        "codec": "aac",
                        "channels": 2,
                        "sampleRateHz": 48_000,
                    }
                ],
                "container": {
                    "formatName": "mov,mp4",
                    "formatLongName": "QuickTime / MOV",
                    "tags": {},
                },
                "probe": {"status": "complete"},
                "duplicateContent": {"status": "unique-content"},
            }
        ],
        "skipped": skipped,
        "duplicateContentGroups": [],
        "totals": {
            "discovered": 1,
            "cataloged": 1,
            "skipped": len(skipped),
            "duplicateContentGroups": 0,
        },
    }


def fake_media_tools() -> MediaTools:
    return MediaTools(
        ffmpeg=Path("resolved-ffmpeg.exe"),
        ffprobe=Path("resolved-ffprobe.exe"),
    )


def cli_story_fixture(
    storyline_id: str,
    *,
    shot_id: str,
    dialogue: str,
) -> dict[str, object]:
    return {
        "schemaVersion": 2,
        "storyline": {
            "storylineId": storyline_id,
            "displayTitle": f"故事线 {storyline_id}",
        },
        "scenes": [
            {
                "sceneId": f"scene-{storyline_id}-001",
                "headingZh": f"外景 · 地点 {storyline_id} · 日",
                "dramaticPurposeZh": "推进故事。",
                "continuity": {
                    "inZh": "前一状态",
                    "outZh": "后一状态",
                },
                "shots": [
                    {
                        "shotId": shot_id,
                        "sequence": 1,
                        "characters": [
                            {
                                "characterId": "speaker",
                                "displayName": "讲述者",
                            }
                        ],
                        "blocks": [
                            {
                                "type": "dialogue",
                                "speakerZh": "讲述者",
                                "textZh": dialogue,
                            }
                        ],
                        "provenance": {
                            "questEvidenceIds": [
                                f"Q{storyline_id}:dialogue:0001"
                            ],
                            "cutsceneEvidenceIds": [],
                        },
                    }
                ],
            }
        ],
    }


def reviewed_observation(
    *,
    video_id: str,
    segment_id: str,
    start_ms: int,
    end_ms: int,
    subtitle: str,
) -> dict[str, object]:
    return {
        "segmentId": segment_id,
        "startMs": start_ms,
        "endMs": end_ms,
        "referenceFramePaths": [
            f"frames/{video_id}/{segment_id}/first.jpg"
        ],
        "subtitleZh": [subtitle],
        "visibleCharacters": ["讲述者"],
        "actionsZh": [],
        "locationZh": "地点",
        "lightingZh": None,
        "cameraScaleZh": None,
        "cameraMovementZh": None,
        "hasHud": False,
        "hasCommentary": False,
        "hasWatermark": False,
        "usage": "usable",
        "reviewStatus": "reviewed",
        "confidence": 1.0,
        "method": "human-or-agent-review",
        "reviewer": "fixture-reviewer",
        "reviewedAt": "2026-07-31T00:00:00Z",
    }


def write_cli_workflow_fixture(
    root: Path,
) -> tuple[Path, Path, str, list[str]]:
    story_data = root / "story-data"
    storylines = story_data / "main" / "storylines"
    output = root / "dataset"
    observations = output / "observations"
    segments_directory = output / "video-segments"
    storylines.mkdir(parents=True)
    observations.mkdir(parents=True)
    segments_directory.mkdir(parents=True)

    story_entries = [
        {
            "storylineId": "10",
            "displayTitle": "故事线 10",
            "storyPath": "main/storylines/10.json",
        },
        {
            "storylineId": "2",
            "displayTitle": "故事线 2",
            "storyPath": "main/storylines/2.json",
        },
        {
            "storylineId": "1",
            "displayTitle": "故事线 1",
            "storyPath": "main/storylines/1.json",
        },
        {
            "storylineId": "0",
            "displayTitle": "故事线 0",
            "storyPath": "main/storylines/0.json",
        },
    ]
    (story_data / "main" / "manifest.json").write_text(
        json.dumps({"storylines": story_entries}, ensure_ascii=False),
        encoding="utf-8",
    )
    (storylines / "10.json").write_text(
        json.dumps(
            cli_story_fixture(
                "10",
                shot_id="shot-10-001",
                dialogue="第十句",
            ),
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (storylines / "2.json").write_text(
        json.dumps(
            cli_story_fixture(
                "2",
                shot_id="shot-2-001",
                dialogue="第二句",
            ),
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (storylines / "1.json").write_text(
        json.dumps(
            cli_story_fixture(
                "1",
                shot_id="shot-1-001",
                dialogue="第一句",
            ),
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (storylines / "0.json").write_text(
        json.dumps(
            cli_story_fixture(
                "0",
                shot_id="shot-0-001",
                dialogue="序幕句",
            ),
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    catalog = catalog_fixture()
    video = catalog["videos"][0]
    assert isinstance(video, dict)
    video_id = str(video["videoId"])
    (output / TARGET_NAME).write_text(
        json.dumps(catalog, ensure_ascii=False),
        encoding="utf-8",
    )

    segment_ids = [
        f"seg-{video_id}-0001",
        f"seg-{video_id}-0002",
        f"seg-{video_id}-0003",
        f"seg-{video_id}-0004",
    ]
    segments = {
        "schemaVersion": VIDEO_SEGMENTS_SCHEMA_VERSION,
        "videoId": video_id,
        "durationMs": video["durationMs"],
        "segments": [
            {
                "segmentId": segment_ids[0],
                "startMs": 0,
                "endMs": 1_000,
                "usage": "unresolved",
            },
            {
                "segmentId": segment_ids[1],
                "startMs": 1_000,
                "endMs": 2_000,
                "usage": "unresolved",
            },
            {
                "segmentId": segment_ids[2],
                "startMs": 2_000,
                "endMs": 3_000,
                "usage": "unresolved",
            },
            {
                "segmentId": segment_ids[3],
                "startMs": 3_000,
                "endMs": 4_000,
                "usage": "unresolved",
            },
        ],
    }
    (segments_directory / f"{video_id}.json").write_text(
        json.dumps(segments, ensure_ascii=False),
        encoding="utf-8",
    )
    observation_document = {
        "schemaVersion": VIDEO_OBSERVATIONS_SCHEMA_VERSION,
        "videoId": video_id,
        "observations": [
            reviewed_observation(
                video_id=video_id,
                segment_id=segment_ids[0],
                start_ms=0,
                end_ms=1_000,
                subtitle="序幕句",
            ),
            reviewed_observation(
                video_id=video_id,
                segment_id=segment_ids[1],
                start_ms=1_000,
                end_ms=2_000,
                subtitle="第一句",
            ),
            reviewed_observation(
                video_id=video_id,
                segment_id=segment_ids[2],
                start_ms=2_000,
                end_ms=3_000,
                subtitle="第二句",
            ),
            reviewed_observation(
                video_id=video_id,
                segment_id=segment_ids[3],
                start_ms=3_000,
                end_ms=4_000,
                subtitle="第十句",
            ),
        ],
    }
    (observations / f"{video_id}.json").write_text(
        json.dumps(observation_document, ensure_ascii=False),
        encoding="utf-8",
    )
    for segment_id in segment_ids:
        frame = output / "frames" / video_id / segment_id / "first.jpg"
        frame.parent.mkdir(parents=True)
        frame.write_bytes(b"\xff\xd8fixture\xff\xd9")
    return story_data, output, video_id, segment_ids


def write_cli_alignment_artifact(
    output: Path,
    video_id: str,
    segment_ids: list[str],
) -> None:
    alignment = {
        "alignmentId": (
            f"align-{video_id}-{segment_ids[0]}-shot-0-001"
        ),
        "videoId": video_id,
        "segmentId": segment_ids[0],
        "shotId": "shot-0-001",
        "startMs": 0,
        "endMs": 1_000,
        "confidence": 0.95,
        "status": "high-confidence",
        "reviewStatus": "reviewed",
        "usage": "usable",
        "reasons": ["exact-dialogue"],
        "referenceFramePaths": [
            f"frames/{video_id}/{segment_ids[0]}/first.jpg"
        ],
    }
    (output / "shot-video-alignments.json").write_text(
        json.dumps(
            {
                "schemaVersion": SHOT_VIDEO_ALIGNMENT_SCHEMA_VERSION,
                "alignments": [alignment],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def write_public_alignment_rows(
    story_data: Path,
    rows: list[dict[str, object]],
) -> None:
    video_output = story_data / "video"
    video_output.mkdir(parents=True, exist_ok=True)
    (video_output / "shot-video-alignments.jsonl").write_text(
        "".join(
            json.dumps(
                row,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            + "\n"
            for row in rows
        ),
        encoding="utf-8",
    )


def public_alignment_row(
    *,
    video_id: str,
    segment_id: str,
    shot_id: str,
    start_ms: int,
    end_ms: int,
    confidence: float = 0.72,
    review_status: str = "reviewed",
) -> dict[str, object]:
    return {
        "videoId": video_id,
        "segmentId": segment_id,
        "shotId": shot_id,
        "startMs": start_ms,
        "endMs": end_ms,
        "confidence": confidence,
        "status": "candidate",
        "reviewStatus": review_status,
        "usage": "usable",
        "referenceFramePaths": [
            f"frames/{video_id}/{segment_id}/first.jpg"
        ],
    }


def write_story_root_manifest(
    story_data: Path,
    document: dict[str, object] | None = None,
) -> bytes:
    value = (
        {
            "schemaVersion": 2,
            "main": {"manifestPath": "main/manifest.json"},
            "marker": "preserve-me",
        }
        if document is None
        else document
    )
    payload = json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    (story_data / "manifest.json").write_bytes(payload)
    return payload


def run_main(argv: list[str]) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        exit_code = main(argv)
    return exit_code, stdout.getvalue(), stderr.getvalue()


def tree_bytes(root: Path) -> dict[str, bytes]:
    if not root.exists():
        return {}
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def index_argv(
    video_root: Path,
    output: Path | str,
    *,
    ffmpeg_dir: Path | None = None,
) -> list[str]:
    argv = [
        "index",
        "--video-root",
        str(video_root),
        "--output",
        str(output),
    ]
    if ffmpeg_dir is not None:
        argv.extend(["--ffmpeg-dir", str(ffmpeg_dir)])
    return argv


def create_windows_junction(junction: Path, target: Path) -> bool:
    environment = os.environ.copy()
    environment.update(
        {
            "VIDEO_TEST_JUNCTION": str(junction),
            "VIDEO_TEST_TARGET": str(target),
        }
    )
    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            (
                "New-Item -ItemType Junction "
                "-Path $env:VIDEO_TEST_JUNCTION "
                "-Target $env:VIDEO_TEST_TARGET | Out-Null"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
        env=environment,
    )
    return result.returncode == 0


class VideoDatasetParserTests(unittest.TestCase):
    def test_index_parser_defaults_stable_age(self):
        args = parser().parse_args(
            [
                "index",
                "--video-root",
                r"D:\lostark-videos\传奇冒险家大摩羯\方舟",
                "--output",
                ".story-work/video-dataset",
                "--ffmpeg-dir",
                ".story-tools/ffmpeg/bin",
            ]
        )

        self.assertEqual("index", args.mode)
        self.assertEqual(60, args.stable_age_seconds)

    def test_index_defaults_output_and_path_tool_resolution(self):
        args = parser().parse_args(["index", "--video-root", "videos"])

        self.assertEqual(".story-work/video-dataset", args.output)
        self.assertIsNone(args.ffmpeg_dir)

    def test_parser_exposes_only_mode_specific_arguments(self):
        cases = (
            (
                [
                    "segment",
                    "--video-root",
                    "videos",
                    "--video-id",
                    "video-a",
                ],
                {
                    "mode": "segment",
                    "output": ".story-work/video-dataset",
                    "ffmpeg_dir": None,
                    "video_id": "video-a",
                },
            ),
            (
                [
                    "align",
                    "--story-data",
                    "story-data",
                    "--observations",
                    "observations.json",
                ],
                {
                    "mode": "align",
                    "story_data": "story-data",
                    "observations": "observations.json",
                },
            ),
            (
                [
                    "export",
                    "--story-data",
                    "story-data",
                    "--public-output",
                    "public/video-dataset",
                ],
                {
                    "mode": "export",
                    "public_output": "public/video-dataset",
                },
            ),
            (
                [
                    "all",
                    "--video-root",
                    "videos",
                    "--story-data",
                    "story-data",
                    "--public-output",
                    "public/video-dataset",
                    "--observations",
                    "observations.json",
                ],
                {
                    "mode": "all",
                    "ffmpeg_dir": None,
                    "stable_age_seconds": 60,
                    "observations": "observations.json",
                },
            ),
        )
        for argv, expected in cases:
            with self.subTest(mode=argv[0]):
                args = parser().parse_args(argv)
                for name, value in expected.items():
                    self.assertEqual(value, getattr(args, name))

    def test_mode_specific_required_arguments_are_enforced(self):
        cases = (
            ["index"],
            ["segment"],
            ["align"],
            ["export", "--public-output", "public"],
        )
        for argv in cases:
            with self.subTest(argv=argv):
                with self.assertRaises(SystemExit) as error:
                    parser().parse_args(argv)
                self.assertEqual(2, error.exception.code)

    def test_export_public_output_is_optional(self):
        args = parser().parse_args(
            ["export", "--story-data", "story-data"]
        )
        self.assertIsNone(args.public_output)

    def test_all_public_output_is_optional(self):
        try:
            args = parser().parse_args(
                [
                    "all",
                    "--video-root",
                    "videos",
                    "--story-data",
                    "story-data",
                ]
            )
        except SystemExit as error:
            self.fail(f"all unexpectedly required public output: {error}")
        self.assertIsNone(args.public_output)

    def test_unknown_mode_combinations_are_rejected(self):
        cases = (
            [
                "index",
                "--video-root",
                "videos",
                "--story-data",
                "story-data",
            ],
            [
                "segment",
                "--video-root",
                "videos",
                "--stable-age-seconds",
                "30",
            ],
            [
                "align",
                "--story-data",
                "story-data",
                "--video-root",
                "videos",
            ],
            [
                "export",
                "--story-data",
                "story-data",
                "--observations",
                "observations.json",
            ],
            [
                "all",
                "--video-root",
                "videos",
                "--story-data",
                "story-data",
                "--public-output",
                "public",
                "--video-id",
                "video-a",
            ],
        )
        for argv in cases:
            with self.subTest(argv=argv):
                with self.assertRaises(SystemExit) as error:
                    parser().parse_args(argv)
                self.assertEqual(2, error.exception.code)

    def test_stable_age_rejects_negative_and_non_finite_values(self):
        for value in ("-1", "nan", "inf", "-inf"):
            with self.subTest(value=value):
                with self.assertRaises(SystemExit) as error:
                    parser().parse_args(
                        [
                            "index",
                            "--video-root",
                            "videos",
                            "--stable-age-seconds",
                            value,
                        ]
                    )
                self.assertEqual(2, error.exception.code)


class VideoDatasetIndexTests(unittest.TestCase):
    def test_index_resolves_builds_and_writes_deterministic_json(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "output"
            ffmpeg_dir = root / "tools"
            video_root.mkdir()
            document = catalog_fixture()

            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    return_value=fake_media_tools(),
                ) as resolve_tools,
                patch.object(
                    cli,
                    "build_video_catalog",
                    return_value=copy.deepcopy(document),
                ) as build_catalog,
                patch.object(
                    cli,
                    "validate_catalog",
                    return_value=[],
                ) as validate_contract,
                patch.object(
                    cli,
                    "validate_built_catalog",
                    return_value=[],
                ) as validate_built,
            ):
                first = run_main(
                    index_argv(
                        video_root,
                        output,
                        ffmpeg_dir=ffmpeg_dir,
                    )
                    + ["--stable-age-seconds", "45"]
                )
                first_bytes = (output / TARGET_NAME).read_bytes()
                second = run_main(
                    index_argv(
                        video_root,
                        output,
                        ffmpeg_dir=ffmpeg_dir,
                    )
                    + ["--stable-age-seconds", "45"]
                )
                second_bytes = (output / TARGET_NAME).read_bytes()

        expected = (
            json.dumps(
                document,
                ensure_ascii=False,
                allow_nan=False,
                sort_keys=True,
                indent=2,
            )
            + "\n"
        ).encode("utf-8")
        self.assertEqual(0, first[0])
        self.assertEqual(0, second[0])
        self.assertEqual("", first[2])
        self.assertEqual(expected, first_bytes)
        self.assertEqual(first_bytes, second_bytes)
        resolve_tools.assert_called_with(ffmpeg_dir)
        build_catalog.assert_called_with(
            video_root.resolve(),
            fake_media_tools(),
            stable_age_seconds=45.0,
        )
        self.assertGreaterEqual(validate_contract.call_count, 4)
        self.assertGreaterEqual(validate_built.call_count, 4)
        self.assertIn("status=complete", first[1])
        self.assertNotIn(str(video_root), first[1] + first[2])
        self.assertNotIn(str(ffmpeg_dir), first[1] + first[2])

    def test_default_output_is_bound_before_build_changes_cwd(self):
        previous = Path.cwd()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            elsewhere = root / "elsewhere"
            video_root.mkdir()
            elsewhere.mkdir()

            def change_cwd_then_build(*args, **kwargs):
                del args, kwargs
                os.chdir(elsewhere)
                return catalog_fixture()

            try:
                os.chdir(root)
                with (
                    patch.object(
                        cli,
                        "resolve_media_tools",
                        return_value=fake_media_tools(),
                    ),
                    patch.object(
                        cli,
                        "build_video_catalog",
                        side_effect=change_cwd_then_build,
                    ),
                ):
                    exit_code, stdout, stderr = run_main(
                        ["index", "--video-root", str(video_root)]
                    )
            finally:
                os.chdir(previous)

            catalog_path = (
                root
                / ".story-work"
                / "video-dataset"
                / TARGET_NAME
            )
            wrong_path = (
                elsewhere
                / ".story-work"
                / "video-dataset"
                / TARGET_NAME
            )
            catalog_exists = catalog_path.is_file()
            wrong_exists = wrong_path.exists()

        self.assertEqual(0, exit_code)
        self.assertIn(TARGET_NAME, stdout)
        self.assertEqual("", stderr)
        self.assertTrue(catalog_exists)
        self.assertFalse(wrong_exists)

    def test_partial_catalog_is_written_and_reported_as_partial(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "output"
            video_root.mkdir()
            document = catalog_fixture(scan_status="partial")
            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    return_value=fake_media_tools(),
                ),
                patch.object(
                    cli,
                    "build_video_catalog",
                    return_value=document,
                ),
            ):
                exit_code, stdout, stderr = run_main(
                    index_argv(video_root, output)
                )
            written = json.loads(
                (output / TARGET_NAME).read_text(encoding="utf-8")
            )

        self.assertEqual(0, exit_code)
        self.assertEqual("partial", written["scanStatus"])
        self.assertIn("status=partial", stdout)
        self.assertIn("skipped=1", stdout)
        self.assertEqual("", stderr)

    def test_align_persists_natural_enriched_deterministic_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            argv = [
                "align",
                "--story-data",
                str(story_data),
                "--output",
                str(output),
            ]

            first = run_main(argv)
            self.assertEqual(0, first[0], first)
            first_input = (output / "alignment-input.json").read_bytes()
            first_alignment = (
                output / "shot-video-alignments.json"
            ).read_bytes()
            second = run_main(argv)
            self.assertEqual(0, second[0], second)
            second_input = (output / "alignment-input.json").read_bytes()
            second_alignment = (
                output / "shot-video-alignments.json"
            ).read_bytes()
            alignment_input = json.loads(first_input)
            alignment_document = json.loads(first_alignment)

        self.assertEqual(0, first[0])
        self.assertEqual(0, second[0])
        self.assertEqual("", first[2])
        self.assertEqual(first_input, second_input)
        self.assertEqual(first_alignment, second_alignment)
        self.assertEqual(
            [
                "shot-0-001",
                "shot-1-001",
                "shot-2-001",
                "shot-10-001",
            ],
            [shot["shotId"] for shot in alignment_input["shots"]],
        )
        self.assertEqual(
            ["序幕句"],
            alignment_input["videos"][0]["segments"][0]["subtitleZh"],
        )
        self.assertEqual(
            "usable",
            alignment_input["videos"][0]["segments"][0]["usage"],
        )
        self.assertEqual(
            [
                "shot-0-001",
                "shot-1-001",
                "shot-2-001",
                "shot-10-001",
            ],
            [
                alignment["shotId"]
                for alignment in alignment_document["alignments"]
            ],
        )
        self.assertEqual(
            segment_ids,
            [
                alignment["segmentId"]
                for alignment in alignment_document["alignments"]
            ],
        )
        self.assertEqual(
            [
                (
                    f"frames/{video_id}/{segment_ids[0]}/first.jpg"
                )
            ],
            alignment_document["alignments"][0][
                "referenceFramePaths"
            ],
        )

    def test_align_binds_explicit_observation_file_or_directory_early(self):
        previous = Path.cwd()
        for use_directory in (False, True):
            with (
                self.subTest(use_directory=use_directory),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                story_data, output, video_id, _ = (
                    write_cli_workflow_fixture(root)
                )
                elsewhere = root / "elsewhere"
                elsewhere.mkdir()
                observation_path = (
                    output / "observations"
                    if use_directory
                    else output / "observations" / f"{video_id}.json"
                )
                relative_observations = observation_path.relative_to(root)
                real_load_stories = cli._load_stories

                def change_cwd_after_story_load(*args, **kwargs):
                    result = real_load_stories(*args, **kwargs)
                    os.chdir(elsewhere)
                    return result

                try:
                    os.chdir(root)
                    with patch.object(
                        cli,
                        "_load_stories",
                        side_effect=change_cwd_after_story_load,
                    ):
                        exit_code, stdout, stderr = run_main(
                            [
                                "align",
                                "--story-data",
                                str(story_data),
                                "--output",
                                str(output),
                                "--observations",
                                str(relative_observations),
                            ]
                        )
                finally:
                    os.chdir(previous)

                self.assertEqual(0, exit_code, (stdout, stderr))

    def test_align_accepts_unreviewed_local_ocr_candidates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, _ = (
                write_cli_workflow_fixture(root)
            )
            observation_path = (
                output / "observations" / f"{video_id}.json"
            )
            document = json.loads(
                observation_path.read_text(encoding="utf-8")
            )
            for observation in document["observations"]:
                observation["usage"] = "unresolved"
                observation["reviewStatus"] = "unreviewed"
                observation["confidence"] = 0.8
                observation["method"] = "local-ocr"
                observation["reviewer"] = None
                observation["reviewedAt"] = None
            observation_path.write_text(
                json.dumps(document, ensure_ascii=False),
                encoding="utf-8",
            )

            exit_code, stdout, stderr = run_main(
                [
                    "align",
                    "--story-data",
                    str(story_data),
                    "--output",
                    str(output),
                ]
            )
            self.assertEqual(0, exit_code, (stdout, stderr))
            alignments = json.loads(
                (output / "shot-video-alignments.json").read_text(
                    encoding="utf-8"
                )
            )["alignments"]

        self.assertEqual(
            ["unreviewed"] * 4,
            [
                alignment["reviewStatus"]
                for alignment in alignments
            ],
        )

    def test_align_overlays_public_history_before_writing_work_artifact(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            historical = public_alignment_row(
                video_id=video_id,
                segment_id=segment_ids[0],
                shot_id="shot-0-001",
                start_ms=0,
                end_ms=1_000,
            )
            appended = public_alignment_row(
                video_id=video_id,
                segment_id=segment_ids[0],
                shot_id="shot-1-001",
                start_ms=0,
                end_ms=1_000,
            )
            write_public_alignment_rows(
                story_data,
                [historical, appended],
            )

            argv = [
                "align",
                "--story-data",
                str(story_data),
                "--output",
                str(output),
            ]
            first = run_main(argv)
            first_bytes = (
                output / "shot-video-alignments.json"
            ).read_bytes()
            second = run_main(argv)
            second_bytes = (
                output / "shot-video-alignments.json"
            ).read_bytes()
            rows = json.loads(first_bytes)["alignments"]

        self.assertEqual(0, first[0], first)
        self.assertEqual(0, second[0], second)
        self.assertEqual(first_bytes, second_bytes)
        self.assertEqual(5, len(rows))
        self.assertEqual(0.72, rows[0]["confidence"])
        self.assertEqual("reviewed", rows[0]["reviewStatus"])
        self.assertEqual(
            f"align-{video_id}-{segment_ids[0]}-shot-0-001",
            rows[0]["alignmentId"],
        )
        self.assertEqual(
            (segment_ids[0], "shot-1-001"),
            (rows[1]["segmentId"], rows[1]["shotId"]),
        )

    def test_align_rejects_stale_public_history_without_replacing_work(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            stale = public_alignment_row(
                video_id=video_id,
                segment_id=segment_ids[0],
                shot_id="shot-stale",
                start_ms=0,
                end_ms=1_000,
            )
            write_public_alignment_rows(story_data, [stale])
            target = output / "shot-video-alignments.json"
            original = b'{"preserve":"existing-work"}\n'
            target.write_bytes(original)

            exit_code, stdout, stderr = run_main(
                [
                    "align",
                    "--story-data",
                    str(story_data),
                    "--output",
                    str(output),
                ]
            )
            after = target.read_bytes()

        self.assertEqual(EXIT_PROCESSING, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("video alignment failed", stderr)
        self.assertEqual(original, after)

    def test_align_normalizes_legacy_public_status_from_confidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            legacy = public_alignment_row(
                video_id=video_id,
                segment_id=segment_ids[0],
                shot_id="shot-0-001",
                start_ms=0,
                end_ms=1_000,
                confidence=0.6,
                review_status="unreviewed",
            )
            write_public_alignment_rows(story_data, [legacy])

            exit_code, stdout, stderr = run_main(
                [
                    "align",
                    "--story-data",
                    str(story_data),
                    "--output",
                    str(output),
                ]
            )
            self.assertEqual(0, exit_code, (stdout, stderr))
            rows = json.loads(
                (output / "shot-video-alignments.json").read_text(
                    encoding="utf-8"
                )
            )["alignments"]

        self.assertEqual("", stderr)
        self.assertEqual(0.6, rows[0]["confidence"])
        self.assertEqual("unresolved", rows[0]["status"])
        self.assertEqual("unreviewed", rows[0]["reviewStatus"])

    def test_export_writes_local_and_public_shards_and_frames(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            expected_catalog = json.loads(
                (output / TARGET_NAME).read_text(encoding="utf-8")
            )
            expected_catalog_bytes = (
                json.dumps(
                    expected_catalog,
                    ensure_ascii=False,
                    allow_nan=False,
                    sort_keys=True,
                    indent=2,
                )
                + "\n"
            ).encode("utf-8")
            public_output = root / "public" / "video"

            exit_code, stdout, stderr = run_main(
                [
                    "export",
                    "--story-data",
                    str(story_data),
                    "--output",
                    str(output),
                    "--public-output",
                    str(public_output),
                ]
            )
            self.assertEqual(0, exit_code, (stdout, stderr))
            local_catalog_path = (
                output / "export" / "video-catalog.json"
            )
            public_catalog_path = public_output / "video-catalog.json"
            self.assertTrue(local_catalog_path.is_file())
            self.assertTrue(public_catalog_path.is_file())
            local_catalog_bytes = local_catalog_path.read_bytes()
            public_catalog_bytes = public_catalog_path.read_bytes()
            local_catalog = json.loads(local_catalog_bytes)
            public_catalog = json.loads(public_catalog_bytes)
            local_manifest = json.loads(
                (output / "export" / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            public_manifest = json.loads(
                (public_output / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            local_output = output / "export"
            records = [
                json.loads(line)
                for line in (
                    local_output
                    / "video-generation-dataset.jsonl"
                ).read_text(encoding="utf-8").splitlines()
            ]
            shard_and_frame_checks: list[bool] = []
            frame_payloads: list[bytes] = []
            for export_root in (local_output, public_output):
                for record in records:
                    shard_and_frame_checks.append(
                        (
                            export_root
                            / "alignments"
                            / "by-shot"
                            / f"{record['shotId']}.json"
                        ).is_file()
                    )
                    for reference in record["videoReferences"]:
                        for frame_path in reference[
                            "referenceFramePaths"
                        ]:
                            frame = export_root.joinpath(
                                *frame_path.split("/")
                            )
                            frame_exists = frame.is_file()
                            shard_and_frame_checks.append(frame_exists)
                            if frame_exists:
                                frame_payloads.append(
                                    frame.read_bytes()
                                )

        self.assertEqual(0, exit_code)
        self.assertEqual("", stderr)
        self.assertIn("records=4", stdout)
        self.assertEqual(4, local_manifest["generationRecordCount"])
        self.assertEqual(local_manifest, public_manifest)
        self.assertEqual(expected_catalog, local_catalog)
        self.assertEqual(expected_catalog, public_catalog)
        self.assertEqual(expected_catalog_bytes, local_catalog_bytes)
        self.assertEqual(local_catalog_bytes, public_catalog_bytes)
        self.assertEqual(
            {
                "pathPolicy": "video-root-relative-posix",
                "sourceAccess": "read-only",
            },
            local_catalog["root"],
        )
        self.assertNotIn(str(root), local_catalog_bytes.decode("utf-8"))
        self.assertEqual(4, len(records))
        self.assertTrue(all(shard_and_frame_checks))
        self.assertTrue(frame_payloads)
        self.assertTrue(
            all(
                payload == b"\xff\xd8fixture\xff\xd9"
                for payload in frame_payloads
            )
        )

    def test_export_overlays_public_history_onto_work_alignments(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            historical = public_alignment_row(
                video_id=video_id,
                segment_id=segment_ids[1],
                shot_id="shot-1-001",
                start_ms=1_000,
                end_ms=2_000,
            )
            write_public_alignment_rows(story_data, [historical])
            public_output = root / "public" / "video"

            exit_code, stdout, stderr = run_main(
                [
                    "export",
                    "--story-data",
                    str(story_data),
                    "--output",
                    str(output),
                    "--public-output",
                    str(public_output),
                ]
            )
            local_rows = [
                json.loads(line)
                for line in (
                    output
                    / "export"
                    / "shot-video-alignments.jsonl"
                ).read_text(encoding="utf-8").splitlines()
            ]
            public_rows = [
                json.loads(line)
                for line in (
                    public_output / "shot-video-alignments.jsonl"
                ).read_text(encoding="utf-8").splitlines()
            ]

        self.assertEqual(0, exit_code, (stdout, stderr))
        self.assertEqual("", stderr)
        self.assertEqual(2, len(local_rows))
        self.assertEqual(local_rows, public_rows)
        self.assertEqual(0.72, local_rows[0]["confidence"])
        self.assertEqual("shot-1-001", local_rows[0]["shotId"])

    def test_export_rejects_malformed_public_history_as_export_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            malformed = public_alignment_row(
                video_id=video_id,
                segment_id=segment_ids[1],
                shot_id="shot-1-001",
                start_ms=1_000,
                end_ms=2_000,
            )
            del malformed["segmentId"]
            write_public_alignment_rows(story_data, [malformed])

            exit_code, stdout, stderr = run_main(
                [
                    "export",
                    "--story-data",
                    str(story_data),
                    "--output",
                    str(output),
                ]
            )

        self.assertEqual(EXIT_PROCESSING, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("video export failed", stderr)
        self.assertFalse((output / "export" / "manifest.json").exists())

    def test_local_export_unconditionally_validates_generation_records(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )

            with patch.object(
                cli,
                "validate_generation_records",
                return_value=["injected generation issue"],
            ) as validate:
                exit_code, stdout, stderr = run_main(
                    [
                        "export",
                        "--story-data",
                        str(story_data),
                        "--output",
                        str(output),
                    ]
                )

        self.assertEqual(cli.EXIT_WRITE, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("write failed", stderr)
        validate.assert_called()

    def test_local_export_rejects_corrupted_generation_references(self):
        cases = (
            (
                "confidence-status",
                {"confidence": 0.1},
            ),
            (
                "review-status",
                {"reviewStatus": "unreviewed"},
            ),
            (
                "nonusable-usage",
                {"usage": "gameplay-heavy"},
            ),
        )
        for name, updates in cases:
            with (
                self.subTest(case=name),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                story_data, output, video_id, segment_ids = (
                    write_cli_workflow_fixture(root)
                )
                write_cli_alignment_artifact(
                    output,
                    video_id,
                    segment_ids,
                )
                real_export = cli.export_generation_dataset

                def corrupt_local_generation(**kwargs):
                    manifest = real_export(**kwargs)
                    export_output = Path(kwargs["output"])
                    if export_output == output / "export":
                        path = (
                            export_output
                            / "video-generation-dataset.jsonl"
                        )
                        rows = [
                            json.loads(line)
                            for line in path.read_text(
                                encoding="utf-8"
                            ).splitlines()
                        ]
                        rows[0]["videoReferences"][0].update(updates)
                        path.write_text(
                            "".join(
                                json.dumps(
                                    row,
                                    ensure_ascii=False,
                                    sort_keys=True,
                                    separators=(",", ":"),
                                )
                                + "\n"
                                for row in rows
                            ),
                            encoding="utf-8",
                        )
                        shard_path = (
                            export_output
                            / "alignments"
                            / "by-shot"
                            / f"{rows[0]['shotId']}.json"
                        )
                        shard = json.loads(
                            shard_path.read_text(encoding="utf-8")
                        )
                        shard["videoReferences"][0].update(updates)
                        shard_path.write_text(
                            json.dumps(
                                shard,
                                ensure_ascii=False,
                                sort_keys=True,
                                indent=2,
                            )
                            + "\n",
                            encoding="utf-8",
                        )
                    return manifest

                with patch.object(
                    cli,
                    "export_generation_dataset",
                    side_effect=corrupt_local_generation,
                ):
                    exit_code, stdout, stderr = run_main(
                        [
                            "export",
                            "--story-data",
                            str(story_data),
                            "--output",
                            str(output),
                        ]
                    )

                self.assertEqual(cli.EXIT_WRITE, exit_code)
                self.assertEqual("", stdout)
                self.assertIn("write failed", stderr)

    def test_export_does_not_mutate_loaded_source_segment_usage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            real_load = cli._load_segment_inputs
            loaded_indexes: list[dict[str, dict[str, object]]] = []

            def capture_loaded_segments(*args, **kwargs):
                videos, segment_index = real_load(*args, **kwargs)
                loaded_indexes.append(segment_index)
                return videos, segment_index

            with patch.object(
                cli,
                "_load_segment_inputs",
                side_effect=capture_loaded_segments,
            ):
                exit_code, stdout, stderr = run_main(
                    [
                        "export",
                        "--story-data",
                        str(story_data),
                        "--output",
                        str(output),
                    ]
                )

            self.assertEqual(0, exit_code, (stdout, stderr))
            self.assertEqual(1, len(loaded_indexes))
            source_segment = loaded_indexes[0][segment_ids[0]]

        self.assertEqual("unresolved", source_segment["usage"])

    def test_local_frame_writer_cleans_temporary_on_system_exceptions(
        self,
    ):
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
                local_output = dataset / "export"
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
                    local_output
                    / "frames"
                    / "video-a"
                    / "segment-a"
                    / "first.jpg"
                )
                token = "c" * 32
                temporary = destination.with_name(
                    f".{destination.name}.{token}.tmp"
                )

                with (
                    patch.object(
                        cli.secrets,
                        "token_hex",
                        return_value=token,
                    ),
                    patch.object(
                        cli.shutil,
                        "copyfileobj",
                        side_effect=original,
                    ),
                    self.assertRaises(type(original)) as caught,
                ):
                    cli._publish_local_reference_frames(
                        dataset_root=dataset,
                        local_output=local_output,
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

    def test_local_frame_cleanup_failure_preserves_system_exception(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = root / "dataset"
            local_output = dataset / "export"
            source = (
                dataset
                / "frames"
                / "video-a"
                / "segment-a"
                / "first.jpg"
            )
            source.parent.mkdir(parents=True)
            source.write_bytes(b"\xff\xd8fixture\xff\xd9")
            original = MemoryError("memory")
            cleanup_error = KeyboardInterrupt("cleanup")

            with (
                patch.object(
                    cli.shutil,
                    "copyfileobj",
                    side_effect=original,
                ),
                patch.object(
                    Path,
                    "unlink",
                    side_effect=cleanup_error,
                ) as unlink,
                self.assertRaises(MemoryError) as caught,
            ):
                cli._publish_local_reference_frames(
                    dataset_root=dataset,
                    local_output=local_output,
                    references=[
                        {
                            "referenceFramePaths": [
                                "frames/video-a/segment-a/first.jpg"
                            ]
                        }
                    ],
                )

            self.assertIs(original, caught.exception)
            unlink.assert_called_once()

    def test_local_frame_paths_match_canonical_reference_policy(self):
        cases = (
            (
                "frames/video-a/segment-a/first.jpg",
                True,
            ),
            (
                r"frames\video-a\segment-a\first.jpg",
                False,
            ),
            (
                "frames/video-a/C:/first.jpg",
                False,
            ),
            (
                "frames/video-a//segment-a/first.jpg",
                False,
            ),
        )
        for raw_path, accepted in cases:
            with (
                self.subTest(raw_path=raw_path),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                dataset = root / "dataset"
                local_output = dataset / "export"
                source = (
                    dataset
                    / "frames"
                    / "video-a"
                    / "segment-a"
                    / "first.jpg"
                )
                source.parent.mkdir(parents=True)
                source.write_bytes(b"\xff\xd8fixture\xff\xd9")
                canonical = cli.canonical_reference_frame_path(
                    raw_path
                )

                self.assertEqual(accepted, canonical is not None)
                if accepted:
                    copied = cli._publish_local_reference_frames(
                        dataset_root=dataset,
                        local_output=local_output,
                        references=[
                            {"referenceFramePaths": [raw_path]}
                        ],
                    )
                    self.assertEqual(1, copied)
                    self.assertEqual(
                        source.read_bytes(),
                        local_output.joinpath(
                            *canonical.parts
                        ).read_bytes(),
                    )
                else:
                    with self.assertRaises(
                        cli.ExportWorkflowError
                    ):
                        cli._publish_local_reference_frames(
                            dataset_root=dataset,
                            local_output=local_output,
                            references=[
                                {"referenceFramePaths": [raw_path]}
                            ],
                        )

    def test_public_verification_rejects_empty_frame_path_components(self):
        with tempfile.TemporaryDirectory() as directory:
            public = Path(directory)
            frame = (
                public
                / "frames"
                / "video-a"
                / "segment-a"
                / "mid.jpg"
            )
            frame.parent.mkdir(parents=True)
            frame.write_bytes(b"\xff\xd8fixture\xff\xd9")

            with self.assertRaises(cli.DatasetWriteError):
                cli._safe_published_frame_path(
                    public,
                    "frames/video-a//segment-a/mid.jpg",
                )

    def test_export_catalog_write_failure_is_redacted_and_precedes_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            public_output = root / "public" / "video"
            secret = root / "SECRET-catalog-target"

            with (
                patch.object(
                    cli,
                    "_write_workflow_json",
                    side_effect=cli.DatasetWriteError(
                        f"failed at {secret} token=TOP_SECRET"
                    ),
                ) as write_catalog,
                patch.object(
                    cli,
                    "export_generation_dataset",
                ) as export_dataset,
            ):
                exit_code, stdout, stderr = run_main(
                    [
                        "export",
                        "--story-data",
                        str(story_data),
                        "--output",
                        str(output),
                        "--public-output",
                        str(public_output),
                    ]
                )

            local_manifest_exists = (
                output / "export" / "manifest.json"
            ).exists()
            public_manifest_exists = (
                public_output / "manifest.json"
            ).exists()

        self.assertEqual(cli.EXIT_WRITE, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("write failed", stderr)
        self.assertNotIn(str(secret), stderr)
        self.assertNotIn("TOP_SECRET", stderr)
        self.assertFalse(local_manifest_exists)
        self.assertFalse(public_manifest_exists)
        write_catalog.assert_called_once()
        export_dataset.assert_not_called()

    def test_export_binds_relative_public_output_before_work_changes_cwd(self):
        previous = Path.cwd()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            elsewhere = root / "elsewhere"
            elsewhere.mkdir()
            real_export = cli.export_generation_dataset
            calls = 0

            def change_cwd_then_export(**kwargs):
                nonlocal calls
                calls += 1
                if calls == 1:
                    os.chdir(elsewhere)
                return real_export(**kwargs)

            try:
                os.chdir(root)
                with patch.object(
                    cli,
                    "export_generation_dataset",
                    side_effect=change_cwd_then_export,
                ):
                    exit_code, stdout, stderr = run_main(
                        [
                            "export",
                            "--story-data",
                            str(story_data),
                            "--output",
                            str(output),
                            "--public-output",
                            "public/video",
                        ]
                    )
            finally:
                os.chdir(previous)
            expected_manifest = root / "public" / "video" / "manifest.json"
            wrong_manifest = (
                elsewhere / "public" / "video" / "manifest.json"
            )
            expected_exists = expected_manifest.is_file()
            wrong_exists = wrong_manifest.exists()

        self.assertEqual(0, exit_code, (stdout, stderr))
        self.assertTrue(expected_exists)
        self.assertFalse(wrong_exists)

    def test_export_rejects_noncanonical_story_data_overlap(self):
        cases = ("other-child", "parent")
        for case in cases:
            with (
                self.subTest(case=case),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                story_data, output, video_id, segment_ids = (
                    write_cli_workflow_fixture(root)
                )
                story_container = root / "story-container"
                story_container.mkdir()
                moved_story_data = story_container / "story-data"
                story_data.rename(moved_story_data)
                story_data = moved_story_data
                write_cli_alignment_artifact(
                    output,
                    video_id,
                    segment_ids,
                )
                public_output = (
                    story_data / "other"
                    if case == "other-child"
                    else story_container
                )

                exit_code, stdout, stderr = run_main(
                    [
                        "export",
                        "--story-data",
                        str(story_data),
                        "--output",
                        str(output),
                        "--public-output",
                        str(public_output),
                    ]
                )

                self.assertEqual(cli.EXIT_CONFIG, exit_code)
                self.assertEqual("", stdout)
                self.assertIn("configuration error", stderr)
                self.assertNotIn(str(story_data), stderr)
                self.assertFalse(
                    (output / "export" / "manifest.json").exists()
                )

    def test_canonical_public_export_advertises_video_last(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            write_story_root_manifest(story_data)
            public_output = story_data / "video"

            exit_code, stdout, stderr = run_main(
                [
                    "export",
                    "--story-data",
                    str(story_data),
                    "--output",
                    str(output),
                    "--public-output",
                    str(public_output),
                ]
            )
            self.assertEqual(0, exit_code, (stdout, stderr))
            root_manifest = json.loads(
                (story_data / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            public_manifest = json.loads(
                (public_output / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            public_catalog_exists = (
                public_output / "video-catalog.json"
            ).is_file()
            records = [
                json.loads(line)
                for line in (
                    public_output
                    / "video-generation-dataset.jsonl"
                ).read_text(encoding="utf-8").splitlines()
            ]
            complete = public_catalog_exists
            for record in records:
                complete = complete and (
                    public_output
                    / "alignments"
                    / "by-shot"
                    / f"{record['shotId']}.json"
                ).is_file()
                for reference in record["videoReferences"]:
                    for frame_path in reference[
                        "referenceFramePaths"
                    ]:
                        complete = complete and public_output.joinpath(
                            *frame_path.split("/")
                        ).is_file()

        self.assertEqual(
            {
                "manifestPath": "video/manifest.json",
                "available": True,
                "storySnapshotDigest": public_manifest[
                    "storySnapshotDigest"
                ],
            },
            root_manifest["video"],
        )
        self.assertEqual("preserve-me", root_manifest["marker"])
        self.assertEqual(4, public_manifest["generationRecordCount"])
        self.assertTrue(complete)

    def test_canonical_video_manifest_binds_story_snapshot_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            write_story_root_manifest(story_data)

            exit_code, stdout, stderr = run_main(
                [
                    "export",
                    "--story-data",
                    str(story_data),
                    "--output",
                    str(output),
                    "--public-output",
                    str(story_data / "video"),
                ]
            )
            root_manifest = json.loads(
                (story_data / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            video_manifest = json.loads(
                (
                    story_data / "video" / "manifest.json"
                ).read_text(encoding="utf-8")
            )

        self.assertEqual(0, exit_code, (stdout, stderr))
        digest = video_manifest["storySnapshotDigest"]
        self.assertRegex(digest, r"^sha256:[0-9a-f]{64}$")
        self.assertEqual(
            digest,
            root_manifest["video"]["storySnapshotDigest"],
        )

    def test_canonical_first_publication_digest_binds_promoted_alignment_bytes(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            write_story_root_manifest(story_data)
            promoted_alignment = (
                story_data / "video" / "shot-video-alignments.jsonl"
            )
            self.assertFalse(promoted_alignment.exists())

            exit_code, stdout, stderr = run_main(
                [
                    "export",
                    "--story-data",
                    str(story_data),
                    "--output",
                    str(output),
                    "--public-output",
                    str(story_data / "video"),
                ]
            )
            _, story_metadata = cli._load_stories(
                story_data,
                error_type=RuntimeError,
            )
            recomputed = cli._story_snapshot_digest(
                story_data,
                story_metadata,
            )
            video_manifest = json.loads(
                (
                    story_data / "video" / "manifest.json"
                ).read_text(encoding="utf-8")
            )
            root_manifest = json.loads(
                (story_data / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(0, exit_code, (stdout, stderr))
            self.assertTrue(promoted_alignment.is_file())
            declared = video_manifest["storySnapshotDigest"]
            self.assertEqual(recomputed, declared)
            self.assertEqual(
                recomputed,
                root_manifest["video"]["storySnapshotDigest"],
            )
            self.assertTrue(
                FullStoryPipeline._video_snapshot_is_compatible(
                    story_data
                )
            )

    def test_canonical_digest_is_revalidated_inside_live_promotion(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            original_root = write_story_root_manifest(story_data)
            real_promote = cli.promote_video_tree_with_root_commit
            mutation_ran = []

            def mutate_after_candidate_check(**kwargs):
                candidate = Path(kwargs["candidate_video"])
                alignment_path = (
                    candidate / "shot-video-alignments.jsonl"
                )
                row = json.loads(
                    alignment_path.read_text(encoding="utf-8")
                )
                alignment_path.write_text(
                    json.dumps(
                        row,
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(", ", ": "),
                    )
                    + "\n",
                    encoding="utf-8",
                )
                mutation_ran.append(True)
                return real_promote(**kwargs)

            with patch.object(
                cli,
                "promote_video_tree_with_root_commit",
                side_effect=mutate_after_candidate_check,
            ):
                exit_code, stdout, stderr = run_main(
                    [
                        "export",
                        "--story-data",
                        str(story_data),
                        "--output",
                        str(output),
                        "--public-output",
                        str(story_data / "video"),
                    ]
                )

            self.assertEqual([True], mutation_ran)
            self.assertEqual(cli.EXIT_WRITE, exit_code)
            self.assertEqual("", stdout)
            self.assertIn("write failed", stderr)
            self.assertEqual(
                original_root,
                (story_data / "manifest.json").read_bytes(),
            )
            self.assertFalse((story_data / "video").exists())

    def test_canonical_export_rejects_story_change_after_candidate_build(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            original_root = write_story_root_manifest(story_data)
            story_path = story_data / "main" / "storylines" / "0.json"
            real_export = cli.export_generation_dataset
            changed_story: bytes | None = None

            def mutate_story_after_candidate(**kwargs):
                nonlocal changed_story
                manifest = real_export(**kwargs)
                if Path(kwargs["output"]) != output / "export":
                    document = json.loads(
                        story_path.read_text(encoding="utf-8")
                    )
                    document["scenes"][0]["shots"][0]["blocks"][0][
                        "textZh"
                    ] = "发布期间变化的故事文本"
                    changed_story = json.dumps(
                        document,
                        ensure_ascii=False,
                        sort_keys=True,
                    ).encode("utf-8")
                    story_path.write_bytes(changed_story)
                return manifest

            with patch.object(
                cli,
                "export_generation_dataset",
                side_effect=mutate_story_after_candidate,
            ):
                exit_code, stdout, stderr = run_main(
                    [
                        "export",
                        "--story-data",
                        str(story_data),
                        "--output",
                        str(output),
                        "--public-output",
                        str(story_data / "video"),
                    ]
                )

            final_root = (story_data / "manifest.json").read_bytes()
            final_story = story_path.read_bytes()
            public_manifest_exists = (
                story_data / "video" / "manifest.json"
            ).exists()

        self.assertEqual(cli.EXIT_WRITE, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("write failed", stderr)
        self.assertEqual(original_root, final_root)
        self.assertEqual(changed_story, final_story)
        self.assertFalse(public_manifest_exists)

    def test_canonical_export_rejects_history_change_after_candidate_build(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            historical = public_alignment_row(
                video_id=video_id,
                segment_id=segment_ids[1],
                shot_id="shot-1-001",
                start_ms=1_000,
                end_ms=2_000,
            )
            write_public_alignment_rows(story_data, [historical])
            original_root = write_story_root_manifest(story_data)
            history_path = (
                story_data / "video" / "shot-video-alignments.jsonl"
            )
            real_export = cli.export_generation_dataset
            changed_history: bytes | None = None

            def mutate_history_after_candidate(**kwargs):
                nonlocal changed_history
                manifest = real_export(**kwargs)
                if Path(kwargs["output"]) != output / "export":
                    changed = dict(historical)
                    changed["confidence"] = 0.73
                    changed_history = (
                        json.dumps(
                            changed,
                            ensure_ascii=False,
                            sort_keys=True,
                            separators=(",", ":"),
                        )
                        + "\n"
                    ).encode("utf-8")
                    history_path.write_bytes(changed_history)
                return manifest

            with patch.object(
                cli,
                "export_generation_dataset",
                side_effect=mutate_history_after_candidate,
            ):
                exit_code, stdout, stderr = run_main(
                    [
                        "export",
                        "--story-data",
                        str(story_data),
                        "--output",
                        str(output),
                        "--public-output",
                        str(story_data / "video"),
                    ]
                )

            final_root = (story_data / "manifest.json").read_bytes()
            final_history = history_path.read_bytes()

        self.assertEqual(cli.EXIT_WRITE, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("write failed", stderr)
        self.assertEqual(original_root, final_root)
        self.assertEqual(changed_history, final_history)

    def test_canonical_root_manifest_write_failure_preserves_old_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            old_bytes = write_story_root_manifest(story_data)
            root_manifest_path = story_data / "manifest.json"
            public_output = story_data / "video"

            real_publish = cli._publish_story_video_manifest
            real_replace = os.replace

            def fail_atomic_root_replace(*args, **kwargs):
                def replace(source, destination):
                    if Path(destination) == root_manifest_path:
                        raise OSError(
                            f"SECRET failure at {root_manifest_path}"
                        )
                    return real_replace(source, destination)

                with patch.object(
                    cli.os,
                    "replace",
                    side_effect=replace,
                ):
                    return real_publish(*args, **kwargs)

            with patch.object(
                cli,
                "_publish_story_video_manifest",
                side_effect=fail_atomic_root_replace,
            ):
                exit_code, stdout, stderr = run_main(
                    [
                        "export",
                        "--story-data",
                        str(story_data),
                        "--output",
                        str(output),
                        "--public-output",
                        str(public_output),
                    ]
                )

            final_bytes = root_manifest_path.read_bytes()
            public_manifest_exists = (
                public_output / "manifest.json"
            ).is_file()

        self.assertEqual(cli.EXIT_WRITE, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("write failed", stderr)
        self.assertNotIn("SECRET", stderr)
        self.assertNotIn(str(root_manifest_path), stderr)
        self.assertEqual(old_bytes, final_bytes)
        self.assertFalse(public_manifest_exists)

    def test_root_commit_failure_rolls_back_existing_video_tree_exactly(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            write_story_root_manifest(story_data)
            public_output = story_data / "video"
            argv = [
                "export",
                "--story-data",
                str(story_data),
                "--output",
                str(output),
                "--public-output",
                str(public_output),
            ]
            first_exit, first_stdout, first_stderr = run_main(argv)
            self.assertEqual(
                0,
                first_exit,
                (first_stdout, first_stderr),
            )
            old_root_manifest = (
                story_data / "manifest.json"
            ).read_bytes()
            old_video_tree = tree_bytes(public_output)

            (
                output
                / "frames"
                / video_id
                / segment_ids[0]
                / "first.jpg"
            ).write_bytes(b"\xff\xd8replacement\xff\xd9")
            root_manifest_path = story_data / "manifest.json"

            real_publish = cli._publish_story_video_manifest
            real_replace = os.replace

            def fail_atomic_root_replace(*args, **kwargs):
                def replace(source, destination):
                    if Path(destination) == root_manifest_path:
                        raise OSError("root commit failed")
                    return real_replace(source, destination)

                with patch.object(
                    cli.os,
                    "replace",
                    side_effect=replace,
                ):
                    return real_publish(*args, **kwargs)

            with patch.object(
                cli,
                "_publish_story_video_manifest",
                side_effect=fail_atomic_root_replace,
            ):
                exit_code, stdout, stderr = run_main(argv)

            self.assertEqual(cli.EXIT_WRITE, exit_code)
            self.assertEqual("", stdout)
            self.assertIn("write failed", stderr)
            self.assertEqual(
                old_root_manifest,
                root_manifest_path.read_bytes(),
            )
            self.assertEqual(old_video_tree, tree_bytes(public_output))

    def test_failed_canonical_reexport_preserves_advertised_video_tree(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            write_story_root_manifest(story_data)
            public_output = story_data / "video"
            argv = [
                "export",
                "--story-data",
                str(story_data),
                "--output",
                str(output),
                "--public-output",
                str(public_output),
            ]
            first_exit, first_stdout, first_stderr = run_main(argv)
            self.assertEqual(
                0,
                first_exit,
                (first_stdout, first_stderr),
            )
            old_root_manifest = (
                story_data / "manifest.json"
            ).read_bytes()
            old_video_tree = tree_bytes(public_output)
            real_export = cli.export_generation_dataset
            candidate_outputs: list[Path] = []

            def remove_candidate_shard_after_export(**kwargs):
                manifest = real_export(**kwargs)
                candidate_output = Path(kwargs["output"])
                if candidate_output != output / "export":
                    candidate_outputs.append(candidate_output)
                    (
                        candidate_output
                        / "alignments"
                        / "by-shot"
                        / "shot-0-001.json"
                    ).unlink()
                return manifest

            with patch.object(
                cli,
                "export_generation_dataset",
                side_effect=remove_candidate_shard_after_export,
            ):
                exit_code, stdout, stderr = run_main(argv)

            self.assertEqual(cli.EXIT_WRITE, exit_code)
            self.assertEqual("", stdout)
            self.assertIn("write failed", stderr)
            self.assertEqual(1, len(candidate_outputs))
            self.assertNotEqual(public_output, candidate_outputs[0])
            self.assertEqual(
                old_root_manifest,
                (story_data / "manifest.json").read_bytes(),
            )
            self.assertEqual(old_video_tree, tree_bytes(public_output))
            self.assertTrue(
                story_export._video_dataset_is_available(story_data)
            )

    def test_canonical_export_contends_on_story_release_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            write_story_root_manifest(story_data)
            before = tree_bytes(story_data)
            lock_path = story_export.publication_release_lock_path(
                story_data,
                root / "unused-dist",
            )

            with story_export.repository_release_lock(lock_path):
                exit_code, stdout, stderr = run_main(
                    [
                        "export",
                        "--story-data",
                        str(story_data),
                        "--output",
                        str(output),
                        "--public-output",
                        str(story_data / "video"),
                    ]
                )

            self.assertEqual(cli.EXIT_WRITE, exit_code)
            self.assertEqual("", stdout)
            self.assertIn("write failed", stderr)
            self.assertEqual(before, tree_bytes(story_data))

    def test_canonical_reads_root_manifest_inside_story_release_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            write_story_root_manifest(story_data)
            lock_path = story_export.publication_release_lock_path(
                story_data,
                root / "unused-dist",
            )
            real_load = cli._load_story_root_manifest
            lock_was_held: list[bool] = []

            def load_while_asserting_lock(path):
                try:
                    with story_export.repository_release_lock(lock_path):
                        lock_was_held.append(False)
                except RuntimeError as error:
                    self.assertEqual(
                        "story release lock is already held",
                        str(error),
                    )
                    lock_was_held.append(True)
                return real_load(path)

            with patch.object(
                cli,
                "_load_story_root_manifest",
                side_effect=load_while_asserting_lock,
            ):
                exit_code, stdout, stderr = run_main(
                    [
                        "export",
                        "--story-data",
                        str(story_data),
                        "--output",
                        str(output),
                        "--public-output",
                        str(story_data / "video"),
                    ]
                )

            self.assertEqual(0, exit_code, (stdout, stderr))
            self.assertEqual([True], lock_was_held)

    def test_external_public_export_does_not_update_story_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            old_bytes = write_story_root_manifest(story_data)
            public_output = root / "staging" / "video"

            exit_code, stdout, stderr = run_main(
                [
                    "export",
                    "--story-data",
                    str(story_data),
                    "--output",
                    str(output),
                    "--public-output",
                    str(public_output),
                ]
            )
            final_bytes = (story_data / "manifest.json").read_bytes()
            public_manifest_exists = (
                public_output / "manifest.json"
            ).is_file()

        self.assertEqual(0, exit_code, (stdout, stderr))
        self.assertEqual(old_bytes, final_bytes)
        self.assertTrue(public_manifest_exists)

    def test_external_public_validation_failure_preserves_existing_tree(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            public_output = root / "external" / "video"
            argv = [
                "export",
                "--story-data",
                str(story_data),
                "--output",
                str(output),
                "--public-output",
                str(public_output),
            ]
            first = run_main(argv)
            self.assertEqual(0, first[0], first)
            before = tree_bytes(public_output)
            real_export = cli.export_generation_dataset

            def remove_external_candidate_shard(**kwargs):
                manifest = real_export(**kwargs)
                candidate = Path(kwargs["output"])
                if candidate != output / "export":
                    (
                        candidate
                        / "alignments"
                        / "by-shot"
                        / "shot-0-001.json"
                    ).unlink()
                return manifest

            with patch.object(
                cli,
                "export_generation_dataset",
                side_effect=remove_external_candidate_shard,
            ):
                exit_code, stdout, stderr = run_main(argv)

            after = tree_bytes(public_output)

        self.assertEqual(cli.EXIT_WRITE, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("write failed", stderr)
        self.assertEqual(before, after)

    def test_external_public_promotion_failure_rolls_back_existing_tree(self):
        from tools import story_publication

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            public_output = root / "external" / "video"
            argv = [
                "export",
                "--story-data",
                str(story_data),
                "--output",
                str(output),
                "--public-output",
                str(public_output),
            ]
            first = run_main(argv)
            self.assertEqual(0, first[0], first)
            before = tree_bytes(public_output)
            document = json.loads(
                (output / "shot-video-alignments.json").read_text(
                    encoding="utf-8"
                )
            )
            document["alignments"].append(
                {
                    "alignmentId": (
                        f"align-{video_id}-{segment_ids[1]}-shot-1-001"
                    ),
                    "videoId": video_id,
                    "segmentId": segment_ids[1],
                    "shotId": "shot-1-001",
                    "startMs": 1_000,
                    "endMs": 2_000,
                    "confidence": 0.95,
                    "status": "high-confidence",
                    "reviewStatus": "reviewed",
                    "usage": "usable",
                    "reasons": ["fixture"],
                    "referenceFramePaths": [
                        f"frames/{video_id}/{segment_ids[1]}/first.jpg"
                    ],
                }
            )
            (output / "shot-video-alignments.json").write_text(
                json.dumps(document, ensure_ascii=False),
                encoding="utf-8",
            )
            real_replace = os.replace
            failed_promotion = False

            def fail_candidate_promotion(promotions, **kwargs):
                def replace(source, destination):
                    nonlocal failed_promotion
                    if (
                        not failed_promotion
                        and Path(destination).resolve()
                        == public_output.resolve()
                        and "release" in str(Path(source).parent)
                    ):
                        failed_promotion = True
                        raise OSError("injected promotion failure")
                    return real_replace(source, destination)

                return story_publication.atomic_promote_many(
                    promotions,
                    replace=replace,
                    **kwargs,
                )

            with patch.object(
                cli,
                "atomic_promote_many",
                side_effect=fail_candidate_promotion,
                create=True,
            ):
                exit_code, stdout, stderr = run_main(argv)

            after = tree_bytes(public_output)
            release_artifacts = [
                path
                for path in public_output.parent.iterdir()
                if "release" in path.name or "backup" in path.name
            ]

        self.assertEqual(cli.EXIT_WRITE, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("write failed", stderr)
        self.assertEqual(before, after)
        self.assertEqual([], release_artifacts)

    def test_external_public_replacement_removes_stale_shards_and_frames(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            public_output = root / "external" / "video"
            stale_shard = (
                public_output
                / "alignments"
                / "by-shot"
                / "stale-shot.json"
            )
            stale_frame = (
                public_output
                / "frames"
                / "stale-video"
                / "stale-segment"
                / "first.jpg"
            )
            stale_shard.parent.mkdir(parents=True)
            stale_shard.write_text("stale", encoding="utf-8")
            stale_frame.parent.mkdir(parents=True)
            stale_frame.write_bytes(b"stale")

            exit_code, stdout, stderr = run_main(
                [
                    "export",
                    "--story-data",
                    str(story_data),
                    "--output",
                    str(output),
                    "--public-output",
                    str(public_output),
                ]
            )
            stale_shard_exists = stale_shard.exists()
            stale_frame_exists = stale_frame.exists()

        self.assertEqual(0, exit_code, (stdout, stderr))
        self.assertFalse(stale_shard_exists)
        self.assertFalse(stale_frame_exists)

    def test_canonical_export_rejects_invalid_root_manifest(self):
        cases = ("missing", "malformed", "wrong-schema")
        for case in cases:
            with (
                self.subTest(case=case),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                story_data, output, video_id, segment_ids = (
                    write_cli_workflow_fixture(root)
                )
                write_cli_alignment_artifact(
                    output,
                    video_id,
                    segment_ids,
                )
                root_manifest_path = story_data / "manifest.json"
                before: bytes | None = None
                if case == "malformed":
                    before = b"{not-json"
                    root_manifest_path.write_bytes(before)
                elif case == "wrong-schema":
                    before = write_story_root_manifest(
                        story_data,
                        {"schemaVersion": 1, "marker": "old"},
                    )

                exit_code, stdout, stderr = run_main(
                    [
                        "export",
                        "--story-data",
                        str(story_data),
                        "--output",
                        str(output),
                        "--public-output",
                        str(story_data / "video"),
                    ]
                )
                after = (
                    root_manifest_path.read_bytes()
                    if root_manifest_path.exists()
                    else None
                )

                self.assertEqual(cli.EXIT_WRITE, exit_code)
                self.assertEqual("", stdout)
                self.assertIn("write failed", stderr)
                self.assertEqual(before, after)
                self.assertFalse(
                    (story_data / "video" / "manifest.json").exists()
                )

    def test_incomplete_canonical_publication_is_not_advertised(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, video_id, segment_ids = (
                write_cli_workflow_fixture(root)
            )
            write_cli_alignment_artifact(
                output,
                video_id,
                segment_ids,
            )
            old_bytes = write_story_root_manifest(story_data)
            public_output = story_data / "video"
            real_export = cli.export_generation_dataset

            def remove_public_shard_after_export(**kwargs):
                manifest = real_export(**kwargs)
                candidate_output = Path(kwargs["output"])
                if candidate_output != output / "export":
                    (
                        candidate_output
                        / "alignments"
                        / "by-shot"
                        / "shot-0-001.json"
                    ).unlink()
                return manifest

            with patch.object(
                cli,
                "export_generation_dataset",
                side_effect=remove_public_shard_after_export,
            ):
                exit_code, stdout, stderr = run_main(
                    [
                        "export",
                        "--story-data",
                        str(story_data),
                        "--output",
                        str(output),
                        "--public-output",
                        str(public_output),
                    ]
                )

            final_bytes = (story_data / "manifest.json").read_bytes()
            public_manifest_exists = (
                public_output / "manifest.json"
            ).is_file()

        self.assertEqual(cli.EXIT_WRITE, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("write failed", stderr)
        self.assertEqual(old_bytes, final_bytes)
        self.assertFalse(public_manifest_exists)

    def test_all_runs_each_stage_in_order_and_stops_on_first_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "videos").mkdir()
            (root / "story-data").mkdir()
            argv = [
                "all",
                "--video-root",
                str(root / "videos"),
                "--story-data",
                str(root / "story-data"),
                "--output",
                str(root / "output"),
                "--public-output",
                str(root / "public"),
            ]
            calls: list[str] = []

            def stage(name: str, result: int = 0):
                def run(_args):
                    calls.append(name)
                    return result

                return run

            with (
                patch.object(cli, "_run_index", side_effect=stage("index")),
                patch.object(
                    cli,
                    "_run_segment",
                    side_effect=stage("segment"),
                ),
                patch.object(
                    cli,
                    "_run_align",
                    side_effect=stage("align"),
                    create=True,
                ),
                patch.object(
                    cli,
                    "_run_export",
                    side_effect=stage("export"),
                    create=True,
                ),
            ):
                success = run_main(argv)
            self.assertEqual(0, success[0])
            self.assertEqual(
                ["index", "segment", "align", "export"],
                calls,
            )

            calls.clear()
            with (
                patch.object(cli, "_run_index", side_effect=stage("index")),
                patch.object(
                    cli,
                    "_run_segment",
                    side_effect=stage("segment", EXIT_PROCESSING),
                ),
                patch.object(
                    cli,
                    "_run_align",
                    side_effect=stage("align"),
                    create=True,
                ),
                patch.object(
                    cli,
                    "_run_export",
                    side_effect=stage("export"),
                    create=True,
                ),
            ):
                failure = run_main(argv)
            self.assertEqual(EXIT_PROCESSING, failure[0])
            self.assertEqual(["index", "segment"], calls)

    def test_all_binds_relative_paths_before_the_first_stage(self):
        previous = Path.cwd()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            elsewhere = root / "elsewhere"
            elsewhere.mkdir()
            (root / "videos").mkdir()
            (root / "story-data").mkdir()
            captured: list[dict[str, str | None]] = []

            def stage(name: str):
                def run(args):
                    captured.append(
                        {
                            "name": name,
                            "video_root": args.video_root,
                            "story_data": args.story_data,
                            "output": args.output,
                            "observations": args.observations,
                            "public_output": args.public_output,
                            "ffmpeg_dir": args.ffmpeg_dir,
                        }
                    )
                    if name == "index":
                        os.chdir(elsewhere)
                    return 0

                return run

            try:
                os.chdir(root)
                with (
                    patch.object(
                        cli,
                        "_run_index",
                        side_effect=stage("index"),
                    ),
                    patch.object(
                        cli,
                        "_run_segment",
                        side_effect=stage("segment"),
                    ),
                    patch.object(
                        cli,
                        "_run_align",
                        side_effect=stage("align"),
                    ),
                    patch.object(
                        cli,
                        "_run_export",
                        side_effect=stage("export"),
                    ),
                ):
                    exit_code, stdout, stderr = run_main(
                        [
                            "all",
                            "--video-root",
                            "videos",
                            "--story-data",
                            "story-data",
                            "--output",
                            "dataset",
                            "--observations",
                            "observations",
                            "--public-output",
                            "public/video",
                            "--ffmpeg-dir",
                            "tools",
                        ]
                    )
            finally:
                os.chdir(previous)

        expected = {
            "video_root": str(root / "videos"),
            "story_data": str(root / "story-data"),
            "output": str(root / "dataset"),
            "observations": str(root / "observations"),
            "public_output": str(root / "public" / "video"),
            "ffmpeg_dir": str(root / "tools"),
        }
        self.assertEqual(0, exit_code, (stdout, stderr))
        self.assertEqual(4, len(captured))
        for stage_args in captured:
            for name, value in expected.items():
                self.assertEqual(value, stage_args[name])

    def test_all_rejects_public_overlap_before_any_stage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_parent = root / "video-container"
            story_parent = root / "story-container"
            output_parent = root / "output-container"
            video_root = video_parent / "videos"
            story_data = story_parent / "story-data"
            output = output_parent / "dataset"
            video_root.mkdir(parents=True)
            story_data.mkdir(parents=True)
            output_parent.mkdir()
            public_outputs = (
                video_root / "public",
                video_parent,
                story_data / "public",
                story_parent,
                output / "public",
                output_parent,
            )
            for public_output in public_outputs:
                with (
                    self.subTest(public_output=public_output),
                    patch.object(
                        cli,
                        "_run_index",
                        return_value=0,
                    ) as run_index,
                    patch.object(
                        cli,
                        "_run_segment",
                        return_value=0,
                    ) as run_segment,
                    patch.object(
                        cli,
                        "_run_align",
                        return_value=0,
                    ) as run_align,
                    patch.object(
                        cli,
                        "_run_export",
                        return_value=0,
                    ) as run_export,
                ):
                    exit_code, stdout, stderr = run_main(
                        [
                            "all",
                            "--video-root",
                            str(video_root),
                            "--story-data",
                            str(story_data),
                            "--output",
                            str(output),
                            "--public-output",
                            str(public_output),
                        ]
                    )

                    self.assertEqual(cli.EXIT_CONFIG, exit_code)
                    self.assertEqual("", stdout)
                    self.assertIn("configuration error", stderr)
                    self.assertNotIn(str(public_output), stderr)
                    run_index.assert_not_called()
                    run_segment.assert_not_called()
                    run_align.assert_not_called()
                    run_export.assert_not_called()

    def test_all_allows_canonical_story_video_public_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            story_data = root / "story-data"
            output = root / "dataset"
            video_root.mkdir()
            story_data.mkdir()
            calls: list[str] = []

            def stage(name: str):
                def run(_args):
                    calls.append(name)
                    return 0

                return run

            with (
                patch.object(
                    cli,
                    "_run_index",
                    side_effect=stage("index"),
                ),
                patch.object(
                    cli,
                    "_run_segment",
                    side_effect=stage("segment"),
                ),
                patch.object(
                    cli,
                    "_run_align",
                    side_effect=stage("align"),
                ),
                patch.object(
                    cli,
                    "_run_export",
                    side_effect=stage("export"),
                ),
            ):
                exit_code, stdout, stderr = run_main(
                    [
                        "all",
                        "--video-root",
                        str(video_root),
                        "--story-data",
                        str(story_data),
                        "--output",
                        str(output),
                        "--public-output",
                        str(story_data / "video"),
                    ]
                )

        self.assertEqual(0, exit_code, (stdout, stderr))
        self.assertEqual(
            ["index", "segment", "align", "export"],
            calls,
        )

    @unittest.skipUnless(os.name == "nt", "Windows publication workflow")
    def test_all_hands_real_stage_artifacts_to_local_export(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            story_data = root / "story-data"
            storylines = story_data / "main" / "storylines"
            output = root / "dataset"
            video_root.mkdir()
            storylines.mkdir(parents=True)
            source = video_root / "clip.mp4"
            source.write_bytes(b"video")
            source_before = source.read_bytes()
            (story_data / "main" / "manifest.json").write_text(
                json.dumps(
                    {
                        "storylines": [
                            {
                                "storylineId": "0",
                                "displayTitle": "故事线 0",
                                "storyPath": (
                                    "main/storylines/0.json"
                                ),
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (storylines / "0.json").write_text(
                json.dumps(
                    cli_story_fixture(
                        "0",
                        shot_id="shot-0-001",
                        dialogue="序幕句",
                    ),
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            fixture_video = catalog_fixture()["videos"][0]
            assert isinstance(fixture_video, dict)
            probe_metadata = {
                key: copy.deepcopy(fixture_video[key])
                for key in (
                    "durationMs",
                    "selectedVideoStreamIndex",
                    "width",
                    "height",
                    "frameRate",
                    "videoCodec",
                    "audioCodec",
                    "audioStreams",
                    "container",
                )
            }

            def fake_extract(
                tools,
                source,
                *,
                source_root,
                output,
                video_id,
                segment_id,
                start_ms,
                end_ms,
            ):
                del tools, source, source_root
                frame_paths = [
                    f"frames/{video_id}/{segment_id}/first.jpg",
                    f"frames/{video_id}/{segment_id}/mid.jpg",
                    f"frames/{video_id}/{segment_id}/final.jpg",
                ]
                for frame_path in frame_paths:
                    frame = output.joinpath(*frame_path.split("/"))
                    frame.parent.mkdir(parents=True, exist_ok=True)
                    frame.write_bytes(b"\xff\xd8all-fixture\xff\xd9")
                observation = reviewed_observation(
                    video_id=video_id,
                    segment_id=segment_id,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    subtitle="序幕句",
                )
                observation["referenceFramePaths"] = frame_paths
                observation_path = (
                    output / "observations" / f"{video_id}.json"
                )
                observation_path.parent.mkdir(
                    parents=True,
                    exist_ok=True,
                )
                observation_path.write_text(
                    json.dumps(
                        {
                            "schemaVersion": (
                                VIDEO_OBSERVATIONS_SCHEMA_VERSION
                            ),
                            "videoId": video_id,
                            "observations": [observation],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                return frame_paths

            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    return_value=fake_media_tools(),
                ),
                patch(
                    "tools.video_dataset.catalog.probe_video_metadata",
                    return_value=probe_metadata,
                ),
                patch.object(
                    cli,
                    "detect_scene_boundaries",
                    return_value=[],
                ),
                patch.object(
                    cli,
                    "extract_segment_frames",
                    side_effect=fake_extract,
                ),
            ):
                try:
                    exit_code, stdout, stderr = run_main(
                        [
                            "all",
                            "--video-root",
                            str(video_root),
                            "--story-data",
                            str(story_data),
                            "--output",
                            str(output),
                            "--stable-age-seconds",
                            "0",
                        ]
                    )
                except SystemExit as error:
                    self.fail(
                        "local-only all unexpectedly failed parsing: "
                        f"{error}"
                    )
            self.assertEqual(0, exit_code, (stdout, stderr))

            source_after = source.read_bytes()
            local_output = output / "export"
            manifest = json.loads(
                (local_output / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            record = json.loads(
                (
                    local_output
                    / "video-generation-dataset.jsonl"
                ).read_text(encoding="utf-8").splitlines()[0]
            )
            shard_exists = (
                local_output
                / "alignments"
                / "by-shot"
                / "shot-0-001.json"
            ).is_file()
            referenced_frames_exist = all(
                local_output.joinpath(*frame_path.split("/")).is_file()
                for reference in record["videoReferences"]
                for frame_path in reference["referenceFramePaths"]
            )

        self.assertEqual(0, exit_code, (stdout, stderr))
        self.assertEqual("", stderr)
        self.assertIn("indexed video-catalog.json", stdout)
        self.assertIn("video segmentation complete", stdout)
        self.assertIn("video alignment complete", stdout)
        self.assertIn("video export complete", stdout)
        self.assertEqual(source_before, source_after)
        self.assertEqual(1, manifest["generationRecordCount"])
        self.assertEqual("available", record["videoStatus"])
        self.assertTrue(shard_exists)
        self.assertTrue(referenced_frames_exist)

    def test_alignment_errors_are_redacted_and_mapped_to_processing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story_data, output, _, _ = write_cli_workflow_fixture(root)
            secret = root / "SECRET-observation.json"
            with patch.object(
                cli,
                "align_segments",
                side_effect=VideoAlignmentError(
                    f"failed at {secret} token=TOP_SECRET"
                ),
                create=True,
            ):
                exit_code, stdout, stderr = run_main(
                    [
                    "align",
                    "--story-data",
                        str(story_data),
                    "--output",
                        str(output),
                    ]
                )

        self.assertEqual(EXIT_PROCESSING, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("video alignment failed", stderr)
        self.assertNotIn(str(secret), stderr)
        self.assertNotIn("TOP_SECRET", stderr)


class VideoDatasetSegmentTests(unittest.TestCase):
    def test_segment_selected_video_writes_segments_frames_and_review(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "output"
            video_root.mkdir()
            output.mkdir()
            (video_root / "clip.mp4").write_bytes(b"video")
            (output / TARGET_NAME).write_text(
                json.dumps(catalog_fixture()),
                encoding="utf-8",
            )

            def fake_extract(
                tools,
                source,
                *,
                source_root,
                output,
                video_id,
                segment_id,
                start_ms,
                end_ms,
            ):
                del tools, source, source_root, output, start_ms, end_ms
                return [
                    f"frames/{video_id}/{segment_id}/first.jpg",
                    f"frames/{video_id}/{segment_id}/mid.jpg",
                    f"frames/{video_id}/{segment_id}/final.jpg",
                ]

            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    return_value=fake_media_tools(),
                ),
                patch.object(
                    cli,
                    "detect_scene_boundaries",
                    return_value=[1_000],
                ) as detect,
                patch.object(
                    cli,
                    "extract_segment_frames",
                    side_effect=fake_extract,
                ) as extract,
                patch.object(
                    cli,
                    "export_review_worksheet",
                    return_value=(
                        "review/video-ffabf9ce7c33c405.json"
                    ),
                ) as export_review,
            ):
                exit_code, stdout, stderr = run_main(
                    [
                        "segment",
                        "--video-root",
                        str(video_root),
                        "--output",
                        str(output),
                        "--video-id",
                        "video-ffabf9ce7c33c405",
                    ]
                )

            document = json.loads(
                (
                    output
                    / "video-segments"
                    / "video-ffabf9ce7c33c405.json"
                ).read_text(encoding="utf-8")
            )

        self.assertEqual(0, exit_code)
        self.assertEqual("", stderr)
        self.assertIn("segmented=1", stdout)
        self.assertEqual(VIDEO_SEGMENTS_SCHEMA_VERSION, document["schemaVersion"])
        self.assertEqual(
            [
                {
                    "segmentId": (
                        "seg-video-ffabf9ce7c33c405-0001"
                    ),
                    "startMs": 0,
                    "endMs": 1_000,
                    "usage": "unresolved",
                },
                {
                    "segmentId": (
                        "seg-video-ffabf9ce7c33c405-0002"
                    ),
                    "startMs": 1_000,
                    "endMs": 12_346,
                    "usage": "unresolved",
                },
            ],
            document["segments"],
        )
        detect.assert_called_once()
        self.assertEqual(2, extract.call_count)
        export_review.assert_called_once()

    def test_segment_rejects_unknown_video_id_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "output"
            video_root.mkdir()
            output.mkdir()
            (output / TARGET_NAME).write_text(
                json.dumps(catalog_fixture()),
                encoding="utf-8",
            )

            exit_code, stdout, stderr = run_main(
                [
                    "segment",
                    "--video-root",
                    str(video_root),
                    "--output",
                    str(output),
                    "--video-id",
                    "video-unknown",
                ]
            )

            segments_directory = output / "video-segments"

        self.assertEqual(3, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("video segmentation failed", stderr)
        self.assertFalse(segments_directory.exists())


class VideoDatasetIndexSafetyTests(unittest.TestCase):
    def assert_no_transaction_artifacts(self, output: Path) -> None:
        names = [path.name for path in output.iterdir()]
        self.assertFalse(
            any(
                name.endswith((".tmp", ".backup", ".completed"))
                or ".garbage." in name
                for name in names
            ),
            names,
        )

    def test_non_windows_publication_fails_before_any_write(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "must-not-exist"
            video_root.mkdir()

            with (
                patch.object(
                    cli,
                    "_publication_platform_name",
                    return_value="posix",
                ),
                patch.object(
                    cli,
                    "resolve_media_tools",
                    side_effect=AssertionError("must not resolve"),
                ) as resolve_tools,
                patch.object(
                    cli,
                    "build_video_catalog",
                    side_effect=AssertionError("must not build"),
                ) as build_catalog,
            ):
                exit_code, stdout, stderr = run_main(
                    index_argv(video_root, output)
                )

            output_exists = output.exists()

        self.assertEqual(2, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("publication requires Windows", stderr)
        self.assertFalse(output_exists)
        resolve_tools.assert_not_called()
        build_catalog.assert_not_called()

    def test_source_and_output_containment_is_rejected_both_directions(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            video_root = workspace / "source" / "videos"
            video_root.mkdir(parents=True)
            marker = video_root / "source-marker.txt"
            marker.write_bytes(b"read-only")
            for output in (
                video_root,
                video_root / "generated",
                video_root.parent,
            ):
                with (
                    self.subTest(output=output.name),
                    patch.object(
                        cli,
                        "resolve_media_tools",
                        return_value=fake_media_tools(),
                    ) as resolve_tools,
                    patch.object(
                        cli,
                        "build_video_catalog",
                        return_value=catalog_fixture(),
                    ) as build_catalog,
                ):
                    exit_code, stdout, stderr = run_main(
                        index_argv(video_root, output)
                    )
                    self.assertEqual(2, exit_code)
                    self.assertEqual("", stdout)
                    self.assertIn("configuration error", stderr)
                    resolve_tools.assert_not_called()
                    build_catalog.assert_not_called()
            self.assertEqual(b"read-only", marker.read_bytes())
            self.assertFalse((video_root / "generated").exists())

    def test_index_uses_atomic_output_create_and_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "missing" / "nested-output"
            video_root.mkdir()
            real_open_output = publication.open_output_directory

            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    return_value=fake_media_tools(),
                ),
                patch.object(
                    cli,
                    "build_video_catalog",
                    return_value=catalog_fixture(),
                ),
                patch.object(
                    cli,
                    "open_output_directory",
                    wraps=real_open_output,
                ) as open_output,
            ):
                exit_code, stdout, stderr = run_main(
                    index_argv(video_root, output)
                )

        self.assertEqual(0, exit_code)
        self.assertIn(TARGET_NAME, stdout)
        self.assertEqual("", stderr)
        open_output.assert_called_once_with(
            output.resolve(strict=False),
            create=True,
        )

    def test_success_does_not_modify_video_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "output"
            video_root.mkdir()
            marker = video_root / "marker.txt"
            marker.write_bytes(b"unchanged")
            before = {
                path.relative_to(video_root).as_posix(): path.read_bytes()
                for path in video_root.rglob("*")
                if path.is_file()
            }
            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    return_value=fake_media_tools(),
                ),
                patch.object(
                    cli,
                    "build_video_catalog",
                    return_value=catalog_fixture(),
                ),
            ):
                exit_code, _, _ = run_main(
                    index_argv(video_root, output)
                )
            after = {
                path.relative_to(video_root).as_posix(): path.read_bytes()
                for path in video_root.rglob("*")
                if path.is_file()
            }

        self.assertEqual(0, exit_code)
        self.assertEqual(before, after)

    def test_output_symlink_or_junction_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            target = root / "target"
            output = root / "output-link"
            video_root.mkdir()
            target.mkdir()
            marker = target / "marker.txt"
            marker.write_bytes(b"unchanged")
            try:
                os.symlink(target, output, target_is_directory=True)
            except OSError:
                if not (
                    os.name == "nt"
                    and create_windows_junction(output, target)
                ):
                    self.skipTest(
                        "directory symlink/reparse creation unavailable"
                    )
            with patch.object(
                cli,
                "resolve_media_tools",
                return_value=fake_media_tools(),
            ) as resolve_tools:
                exit_code, stdout, stderr = run_main(
                    index_argv(video_root, output)
                )
            marker_bytes = marker.read_bytes()

        self.assertEqual(4, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("write failed", stderr)
        self.assertEqual(b"unchanged", marker_bytes)
        resolve_tools.assert_not_called()

    def test_existing_catalog_symlink_or_reparse_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "output"
            target = root / "target.json"
            video_root.mkdir()
            output.mkdir()
            target.write_bytes(b"old target")
            catalog_path = output / TARGET_NAME
            try:
                os.symlink(target, catalog_path)
            except OSError:
                target.unlink()
                target.mkdir()
                (target / "marker.txt").write_bytes(b"old target")
                if not (
                    os.name == "nt"
                    and create_windows_junction(catalog_path, target)
                ):
                    self.skipTest(
                        "file symlink/reparse creation unavailable"
                    )
            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    return_value=fake_media_tools(),
                ),
                patch.object(
                    cli,
                    "build_video_catalog",
                    return_value=catalog_fixture(),
                ) as build_catalog,
            ):
                exit_code, stdout, stderr = run_main(
                    index_argv(video_root, output)
                )

        self.assertEqual(2, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("configuration error", stderr)
        build_catalog.assert_not_called()

    def test_held_os_lock_fails_fast_without_building(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "output"
            video_root.mkdir()
            output.mkdir()
            with open_output_directory(output) as guarded:
                with exclusive_index_lock(guarded):
                    with patch.object(
                        cli,
                        "build_video_catalog",
                        return_value=catalog_fixture(),
                    ) as build_catalog:
                        exit_code, stdout, stderr = run_main(
                            index_argv(video_root, output)
                        )
            lock_exists = (output / ".index.lock").is_file()

        self.assertEqual(4, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("write failed", stderr)
        self.assertTrue(lock_exists)
        build_catalog.assert_not_called()

    def test_persistent_unlocked_lock_file_is_reused(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "output"
            video_root.mkdir()
            output.mkdir()
            lock = output / ".index.lock"
            lock.write_bytes(b"previous diagnostic")
            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    return_value=fake_media_tools(),
                ),
                patch.object(
                    cli,
                    "build_video_catalog",
                    return_value=catalog_fixture(),
                ),
            ):
                exit_code, stdout, stderr = run_main(
                    index_argv(video_root, output)
                )
            lock_exists = lock.is_file()

        self.assertEqual(0, exit_code)
        self.assertIn(TARGET_NAME, stdout)
        self.assertEqual("", stderr)
        self.assertTrue(lock_exists)

    def test_recovery_runs_before_tool_resolution_and_build(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "output"
            video_root.mkdir()
            output.mkdir()
            old_payload = b"old"
            new_payload = b"new"
            (output / TARGET_NAME).write_bytes(old_payload)

            def crash_after_published(stage, _record):
                if stage == "after-published":
                    raise publication.PublicationCrash(stage)

            with open_output_directory(output) as guarded_output:
                with exclusive_index_lock(guarded_output):
                    with publication.open_transaction_log(
                        guarded_output
                    ) as journal:
                        with self.assertRaises(
                            publication.PublicationCrash
                        ):
                            publication.publish_catalog(
                                guarded_output,
                                new_payload,
                                transaction_log=journal,
                                lifecycle_hook=crash_after_published,
                            )

            def assert_recovered_then_build(*args, **kwargs):
                del args, kwargs
                self.assertFalse(any(output.glob("*.tmp")))
                self.assertFalse(any(output.glob("*.backup")))
                self.assertEqual(
                    new_payload,
                    (output / TARGET_NAME).read_bytes(),
                )
                return catalog_fixture()

            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    return_value=fake_media_tools(),
                ) as resolve_tools,
                patch.object(
                    cli,
                    "build_video_catalog",
                    side_effect=assert_recovered_then_build,
                ) as build_catalog,
            ):
                exit_code, stdout, stderr = run_main(
                    index_argv(video_root, output)
                )

        self.assertEqual(0, exit_code)
        self.assertIn(TARGET_NAME, stdout)
        self.assertEqual("", stderr)
        resolve_tools.assert_called_once()
        build_catalog.assert_called_once()

    def test_transaction_log_handle_is_held_during_build(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "output"
            video_root.mkdir()

            def assert_log_is_protected(*args, **kwargs):
                del args, kwargs
                log_path = output / publication.TRANSACTION_LOG_NAME
                replacement = output / "replacement.log"
                replacement.write_bytes(b"foreign")
                with self.assertRaises(OSError):
                    os.replace(replacement, log_path)
                self.assertEqual(
                    b"foreign",
                    replacement.read_bytes(),
                )
                return catalog_fixture()

            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    return_value=fake_media_tools(),
                ),
                patch.object(
                    cli,
                    "build_video_catalog",
                    side_effect=assert_log_is_protected,
                ),
            ):
                exit_code, stdout, stderr = run_main(
                    index_argv(video_root, output)
                )

        self.assertEqual(0, exit_code)
        self.assertIn(TARGET_NAME, stdout)
        self.assertEqual("", stderr)

    def test_inconsistent_recovery_fails_before_build_and_preserves_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "output"
            video_root.mkdir()
            output.mkdir()
            old_payload = b"old"
            new_payload = b"new"
            (output / TARGET_NAME).write_bytes(old_payload)

            def crash_after_published(stage, _record):
                if stage == "after-published":
                    raise publication.PublicationCrash(stage)

            with open_output_directory(output) as guarded_output:
                with exclusive_index_lock(guarded_output):
                    with publication.open_transaction_log(
                        guarded_output
                    ) as journal:
                        with self.assertRaises(
                            publication.PublicationCrash
                        ):
                            publication.publish_catalog(
                                guarded_output,
                                new_payload,
                                transaction_log=journal,
                                lifecycle_hook=crash_after_published,
                            )
            foreign = output / "foreign-catalog.json"
            foreign.write_bytes(b"foreign")
            os.replace(foreign, output / TARGET_NAME)
            before = {
                path.name: path.read_bytes()
                for path in output.iterdir()
            }
            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    side_effect=AssertionError("must not resolve"),
                ) as resolve_tools,
                patch.object(
                    cli,
                    "build_video_catalog",
                    side_effect=AssertionError("must not build"),
                ) as build_catalog,
            ):
                exit_code, stdout, stderr = run_main(
                    index_argv(video_root, output)
                )
            after = {
                path.name: path.read_bytes()
                for path in output.iterdir()
                if path.name != ".index.lock"
            }
            before_without_lock = {
                name: payload
                for name, payload in before.items()
                if name != ".index.lock"
            }

        self.assertEqual(4, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("write failed", stderr)
        self.assertEqual(before_without_lock, after)
        resolve_tools.assert_not_called()
        build_catalog.assert_not_called()

    def test_validation_failure_preserves_old_catalog_and_releases_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "output"
            video_root.mkdir()
            output.mkdir()
            catalog_path = output / TARGET_NAME
            old_payload = b"old catalog"
            catalog_path.write_bytes(old_payload)
            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    return_value=fake_media_tools(),
                ),
                patch.object(
                    cli,
                    "build_video_catalog",
                    return_value=catalog_fixture(),
                ),
                patch.object(
                    cli,
                    "validate_catalog",
                    return_value=["invalid"],
                ),
            ):
                exit_code, stdout, stderr = run_main(
                    index_argv(video_root, output)
                )
            with open_output_directory(output) as guarded:
                with exclusive_index_lock(guarded):
                    reacquired = True
            catalog_bytes = catalog_path.read_bytes()
            self.assert_no_transaction_artifacts(output)

        self.assertEqual(3, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("processing failed", stderr)
        self.assertEqual(old_payload, catalog_bytes)
        self.assertTrue(reacquired)

    def test_readback_failure_rolls_back_old_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "output"
            video_root.mkdir()
            output.mkdir()
            catalog_path = output / TARGET_NAME
            old_payload = b"old catalog"
            catalog_path.write_bytes(old_payload)
            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    return_value=fake_media_tools(),
                ),
                patch.object(
                    cli,
                    "build_video_catalog",
                    return_value=catalog_fixture(),
                ),
                patch.object(
                    cli,
                    "_validate_readback",
                    side_effect=PublicationError(
                        "SECRET readback failure"
                    ),
                ),
            ):
                exit_code, stdout, stderr = run_main(
                    index_argv(video_root, output)
                )
            catalog_bytes = catalog_path.read_bytes()
            self.assert_no_transaction_artifacts(output)

        self.assertEqual(4, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("write failed", stderr)
        self.assertNotIn("SECRET", stderr)
        self.assertEqual(old_payload, catalog_bytes)

    def test_build_system_exception_propagates_and_releases_lock(self):
        exception_factories = (
            lambda: KeyboardInterrupt(),
            lambda: MemoryError("must propagate"),
            lambda: SystemExit(9),
        )
        for factory in exception_factories:
            with self.subTest(exception=factory().__class__.__name__):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    video_root = root / "videos"
                    output = root / "output"
                    video_root.mkdir()
                    original = factory()
                    with (
                        patch.object(
                            cli,
                            "resolve_media_tools",
                            return_value=fake_media_tools(),
                        ),
                        patch.object(
                            cli,
                            "build_video_catalog",
                            side_effect=original,
                        ),
                        self.assertRaises(type(original)) as raised,
                    ):
                        run_main(index_argv(video_root, output))
                    self.assertIs(original, raised.exception)
                    with open_output_directory(output) as guarded:
                        with exclusive_index_lock(guarded):
                            reacquired = True
                    self.assertTrue(reacquired)
                    self.assert_no_transaction_artifacts(output)

    def test_lock_release_failure_maps_to_write_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "output"
            video_root.mkdir()
            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    return_value=fake_media_tools(),
                ),
                patch.object(
                    cli,
                    "build_video_catalog",
                    return_value=catalog_fixture(),
                ),
                patch.object(
                    publication,
                    "_release_os_lock",
                    side_effect=PublicationError(
                        "SECRET release failure"
                    ),
                ),
            ):
                exit_code, stdout, stderr = run_main(
                    index_argv(video_root, output)
                )
            catalog_exists = (output / TARGET_NAME).is_file()

        self.assertEqual(4, exit_code)
        self.assertEqual("", stdout)
        self.assertIn("write failed", stderr)
        self.assertNotIn("SECRET", stderr)
        self.assertTrue(catalog_exists)

    @unittest.skipUnless(os.name == "nt", "Windows guard behavior")
    def test_output_guard_blocks_rename_during_build(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "videos"
            output = root / "output"
            renamed = root / "renamed-output"
            video_root.mkdir()

            def try_rename_then_build(*args, **kwargs):
                del args, kwargs
                with self.assertRaises(OSError):
                    output.rename(renamed)
                return catalog_fixture()

            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    return_value=fake_media_tools(),
                ),
                patch.object(
                    cli,
                    "build_video_catalog",
                    side_effect=try_rename_then_build,
                ),
            ):
                exit_code, stdout, stderr = run_main(
                    index_argv(video_root, output)
                )

        self.assertEqual(0, exit_code)
        self.assertIn(TARGET_NAME, stdout)
        self.assertEqual("", stderr)
        self.assertFalse(renamed.exists())

    def test_exit_codes_and_errors_are_deterministic_and_redacted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video_root = root / "SECRET-video-root"
            output = root / "output"
            ffmpeg_dir = root / "SECRET-tools"
            video_root.mkdir()
            argv = index_argv(
                video_root,
                output,
                ffmpeg_dir=ffmpeg_dir,
            )
            with patch.object(
                cli,
                "resolve_media_tools",
                side_effect=VideoToolError(
                    f"failure at {ffmpeg_dir} token=TOP_SECRET"
                ),
            ):
                tool_result = run_main(argv)
            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    return_value=fake_media_tools(),
                ),
                patch.object(
                    cli,
                    "build_video_catalog",
                    side_effect=CatalogError(
                        f"failure at {video_root} token=TOP_SECRET"
                    ),
                ),
            ):
                catalog_result = run_main(argv)
            with (
                patch.object(
                    cli,
                    "resolve_media_tools",
                    return_value=fake_media_tools(),
                ),
                patch.object(
                    cli,
                    "build_video_catalog",
                    return_value=catalog_fixture(),
                ),
                patch.object(
                    cli,
                    "publish_catalog",
                    side_effect=PublicationError(
                        f"failure at {output} token=TOP_SECRET"
                    ),
                ),
            ):
                write_result = run_main(argv)
            missing_result = run_main(
                index_argv(root / "missing-secret-root", output)
            )

        self.assertEqual(3, tool_result[0])
        self.assertEqual(3, catalog_result[0])
        self.assertEqual(4, write_result[0])
        self.assertEqual(2, missing_result[0])
        combined = "".join(
            result[1] + result[2]
            for result in (
                tool_result,
                catalog_result,
                write_result,
                missing_result,
            )
        )
        self.assertNotIn(str(video_root), combined)
        self.assertNotIn(str(ffmpeg_dir), combined)
        self.assertNotIn(str(output), combined)
        self.assertNotIn("TOP_SECRET", combined)

    def test_parser_error_does_not_echo_absolute_argument_values(self):
        secret_root = Path(tempfile.gettempdir()) / "SECRET-source-path"
        secret_tools = Path(tempfile.gettempdir()) / "SECRET-tool-path"
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            redirect_stdout(stdout),
            redirect_stderr(stderr),
            self.assertRaises(SystemExit) as error,
        ):
            main(
                [
                    "index",
                    "--video-root",
                    str(secret_root),
                    "--ffmpeg-dir",
                    str(secret_tools),
                    "--story-data",
                    "not-allowed",
                ]
            )

        self.assertEqual(2, error.exception.code)
        combined = stdout.getvalue() + stderr.getvalue()
        self.assertNotIn(str(secret_root), combined)
        self.assertNotIn(str(secret_tools), combined)


if __name__ == "__main__":
    unittest.main()
