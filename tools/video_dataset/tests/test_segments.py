from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools.video_dataset.tooling import MediaTools, VideoToolError


class SecretRunnerError(RuntimeError):
    pass


def fake_media_tools() -> MediaTools:
    return MediaTools(
        ffmpeg=Path("ffmpeg.exe"),
        ffprobe=Path("ffprobe.exe"),
    )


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


class SceneDetectionCommandTests(unittest.TestCase):
    def test_builds_read_only_scene_detection_command(self):
        try:
            from tools.video_dataset.segments import scene_detection_command
        except ModuleNotFoundError:
            self.fail("scene detection command is not implemented")

        command = scene_detection_command(
            fake_media_tools(),
            Path("source.mp4"),
            threshold=0.35,
        )

        self.assertEqual(
            [
                "ffmpeg.exe",
                "-hide_banner",
                "-nostdin",
                "-i",
                "source.mp4",
                "-filter:v",
                "select='gt(scene,0.35)',showinfo",
                "-f",
                "null",
                "-",
            ],
            command,
        )

    def test_rejects_invalid_tools_source_and_threshold(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            scene_detection_command,
        )

        cases = [
            (object(), Path("source.mp4"), 0.35),
            (fake_media_tools(), "", 0.35),
            (fake_media_tools(), b"source.mp4", 0.35),
            (fake_media_tools(), Path("source.mp4"), True),
            (fake_media_tools(), Path("source.mp4"), float("nan")),
            (fake_media_tools(), Path("source.mp4"), float("inf")),
            (fake_media_tools(), Path("source.mp4"), -0.1),
            (fake_media_tools(), Path("source.mp4"), 1.1),
            (fake_media_tools(), Path("source.mp4"), "0.35"),
        ]
        for tools, source, threshold in cases:
            with self.subTest(
                tools_type=type(tools).__name__,
                source=source,
                threshold=threshold,
            ):
                try:
                    scene_detection_command(
                        tools,
                        source,
                        threshold=threshold,
                    )
                except VideoSegmentError as error:
                    self.assertEqual(
                        "scene detection inputs are invalid",
                        str(error),
                    )
                except Exception:
                    self.fail(
                        "invalid command inputs must raise VideoSegmentError"
                    )
                else:
                    self.fail("invalid command inputs must be rejected")


class SceneDetectionExecutionTests(unittest.TestCase):
    def test_runs_with_bounded_outputs_and_returns_merged_boundaries(self):
        try:
            from tools.video_dataset.segments import detect_scene_boundaries
        except ImportError:
            self.fail("scene detection execution is not implemented")

        calls = []

        def runner(arguments, **options):
            calls.append((arguments, options))
            return subprocess.CompletedProcess(
                args=arguments,
                returncode=0,
                stdout=b"",
                stderr=(
                    b"pts_time:1\n"
                    b"pts_time:1.5\n"
                    b"pts_time:1.8\n"
                ),
            )

        source = Path("private/source.mp4")
        boundaries = detect_scene_boundaries(
            fake_media_tools(),
            source,
            duration_ms=3000,
            runner=runner,
        )

        self.assertEqual([1000, 1800], boundaries)
        self.assertEqual(1, len(calls))
        arguments, options = calls[0]
        self.assertEqual(
            "select='gt(scene,0.35)',showinfo",
            arguments[arguments.index("-filter:v") + 1],
        )
        self.assertEqual(60.0, options["timeout"])
        self.assertEqual(1024, options["stdout_limit"])
        self.assertEqual(256 * 1024, options["stderr_limit"])
        self.assertEqual((str(source),), options["secret_values"])

    def test_tool_and_malformed_runner_failures_are_generic_and_safe(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            detect_scene_boundaries,
        )

        secret = "D:/SECRET/source.mp4"
        runners = [
            lambda *args, **kwargs: SimpleNamespace(
                stderr=object(),
            ),
            lambda *args, **kwargs: (_ for _ in ()).throw(
                VideoToolError(f"failure {secret} token=TOP_SECRET")
            ),
        ]
        for runner in runners:
            with self.subTest(runner=runner):
                try:
                    detect_scene_boundaries(
                        fake_media_tools(),
                        Path(secret),
                        duration_ms=3000,
                        runner=runner,
                    )
                except VideoSegmentError as error:
                    self.assertEqual(
                        "scene detection failed",
                        str(error),
                    )
                    self.assertNotIn("SECRET", str(error))
                except Exception:
                    self.fail(
                        "runner failures must raise VideoSegmentError"
                    )
                else:
                    self.fail("runner failure must be rejected")

    def test_rejects_invalid_execution_inputs_before_runner(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            detect_scene_boundaries,
        )

        cases = [
            {"duration_ms": 0},
            {"duration_ms": True},
            {"duration_ms": 1.0},
            {"duration_ms": float("nan")},
            {"duration_ms": float("inf")},
            {"threshold": True},
            {"threshold": float("nan")},
            {"threshold": -0.1},
            {"runner": None},
        ]
        for overrides in cases:
            calls = []

            def runner(*args, **kwargs):
                calls.append((args, kwargs))
                self.fail("runner must not be called")

            arguments = {
                "duration_ms": 3000,
                "threshold": 0.35,
                "runner": runner,
            }
            arguments.update(overrides)
            with self.subTest(overrides=overrides):
                with self.assertRaises(VideoSegmentError) as error:
                    detect_scene_boundaries(
                        fake_media_tools(),
                        Path("source.mp4"),
                        **arguments,
                    )
                self.assertEqual(
                    "scene detection inputs are invalid",
                    str(error.exception),
                )
                self.assertEqual([], calls)

    def test_unexpected_runner_exceptions_and_timeouts_are_generic_safe(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            detect_scene_boundaries,
        )

        secret = "D:/SECRET/source.mp4"
        failures = [
            SecretRunnerError(
                f"unexpected failure {secret} token=TOP_SECRET"
            ),
            subprocess.TimeoutExpired(
                cmd=["ffmpeg.exe", secret, "token=TOP_SECRET"],
                timeout=1,
                output=f"partial {secret}",
                stderr="token=TOP_SECRET",
            ),
        ]
        for failure in failures:
            with self.subTest(failure_type=type(failure).__name__):
                def runner(*args, **kwargs):
                    raise failure

                try:
                    detect_scene_boundaries(
                        fake_media_tools(),
                        Path(secret),
                        duration_ms=3000,
                        runner=runner,
                    )
                except VideoSegmentError as error:
                    self.assertEqual(
                        "scene detection failed",
                        str(error),
                    )
                    self.assertNotIn("SECRET", str(error))
                    self.assertNotIn("TOP_SECRET", str(error))
                except Exception:
                    self.fail(
                        "unexpected runner exceptions must be wrapped"
                    )
                else:
                    self.fail("runner failure must be rejected")

    def test_detection_base_exceptions_propagate_unchanged(self):
        from tools.video_dataset.segments import detect_scene_boundaries

        failures = [
            KeyboardInterrupt(),
            MemoryError("must propagate"),
            SystemExit(7),
        ]
        for failure in failures:
            with self.subTest(failure_type=type(failure).__name__):
                def runner(*args, **kwargs):
                    raise failure

                with self.assertRaises(type(failure)) as caught:
                    detect_scene_boundaries(
                        fake_media_tools(),
                        Path("source.mp4"),
                        duration_ms=3000,
                        runner=runner,
                    )
                self.assertIs(failure, caught.exception)


class SceneBoundaryParsingTests(unittest.TestCase):
    def test_parses_pts_times_in_deterministic_order(self):
        try:
            from tools.video_dataset.segments import parse_scene_boundaries
        except ImportError:
            self.fail("scene boundary parsing is not implemented")

        stderr = (
            b"[Parsed_showinfo_0] n:2 pts:3500 pts_time:3.5 pos:10\n"
            b"[Parsed_showinfo_0] n:0 pts:1000 pts_time:1.000 pos:2\n"
            b"[Parsed_showinfo_0] n:1 pts:2250 pts_time:2.25 pos:6\n"
        )

        self.assertEqual(
            [1000, 2250, 3500],
            parse_scene_boundaries(stderr, duration_ms=5000),
        )

    def test_ignores_malformed_non_finite_and_out_of_duration_times(self):
        from tools.video_dataset.segments import parse_scene_boundaries

        stderr = "\n".join(
            [
                "pts_time:not-a-number SECRET=C:/private/source.mp4",
                "pts_time:nan",
                "pts_time:inf",
                "pts_time:-1",
                "pts_time:0",
                "pts_time:1.25",
                "pts_time:5",
                "pts_time:6",
            ]
        )

        try:
            boundaries = parse_scene_boundaries(
                stderr,
                duration_ms=5000,
            )
        except (OverflowError, ValueError):
            self.fail("invalid scene timestamps must be ignored")

        self.assertEqual([1250], boundaries)

    def test_retains_boundary_only_at_least_800ms_after_previous_retained(self):
        try:
            from tools.video_dataset.segments import merge_scene_boundaries
        except ImportError:
            self.fail("scene boundary merging is not implemented")

        self.assertEqual(
            [1000, 1800, 2600],
            merge_scene_boundaries(
                [2600, 1799, 1000, 1800, 1000, 1801]
            ),
        )

    def test_parser_applies_scene_boundary_merge_policy(self):
        from tools.video_dataset.segments import parse_scene_boundaries

        self.assertEqual(
            [1000, 1800],
            parse_scene_boundaries(
                "pts_time:1\npts_time:1.799\npts_time:1.8\n",
                duration_ms=3000,
            ),
        )

    def test_parser_rejects_wrong_input_types_with_safe_error(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            parse_scene_boundaries,
        )

        cases = [
            (object(), 1000),
            ("pts_time:1", 0),
            ("pts_time:1", True),
            ("pts_time:1", 1.0),
            ("pts_time:1", float("nan")),
            ("pts_time:1", float("inf")),
            ("pts_time:1", "1000"),
        ]
        for showinfo, duration_ms in cases:
            with self.subTest(
                showinfo_type=type(showinfo).__name__,
                duration_ms=duration_ms,
            ):
                try:
                    parse_scene_boundaries(
                        showinfo,
                        duration_ms=duration_ms,
                    )
                except VideoSegmentError as error:
                    self.assertEqual(
                        "scene boundary inputs are invalid",
                        str(error),
                    )
                except Exception:
                    self.fail(
                        "invalid parser inputs must raise VideoSegmentError"
                    )
                else:
                    self.fail("invalid parser inputs must be rejected")

    def test_merge_rejects_booleans_non_finite_and_wrong_types(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            merge_scene_boundaries,
        )

        invalid_values = [
            None,
            "1000",
            [True],
            [1.0],
            [float("nan")],
            [float("inf")],
            [-1],
        ]
        for value in invalid_values:
            with self.subTest(value=value):
                try:
                    merge_scene_boundaries(value)
                except VideoSegmentError as error:
                    self.assertEqual(
                        "scene boundary inputs are invalid",
                        str(error),
                    )
                except Exception:
                    self.fail(
                        "invalid merge inputs must raise VideoSegmentError"
                    )
                else:
                    self.fail("invalid merge inputs must be rejected")


class SegmentConstructionTests(unittest.TestCase):
    def test_builds_ordered_full_coverage_from_scene_boundaries(self):
        try:
            from tools.video_dataset.segments import segments_from_boundaries
        except ImportError:
            self.fail("segment construction is not implemented")

        self.assertEqual(
            [
                (0, 10_000),
                (10_000, 35_000),
                (35_000, 60_000),
            ],
            segments_from_boundaries(60_000, [10_000, 35_000]),
        )

    def test_splits_only_spans_longer_than_30000_into_15000_windows(self):
        from tools.video_dataset.segments import segments_from_boundaries

        cases = [
            (
                30_001,
                [(0, 15_000), (15_000, 30_000), (30_000, 30_001)],
            ),
            (
                45_000,
                [(0, 15_000), (15_000, 30_000), (30_000, 45_000)],
            ),
            (30_000, [(0, 30_000)]),
            (1, [(0, 1)]),
        ]
        for duration_ms, expected in cases:
            with self.subTest(duration_ms=duration_ms):
                self.assertEqual(
                    expected,
                    segments_from_boundaries(duration_ms, []),
                )

    def test_rejects_non_positive_duration_with_safe_error(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            segments_from_boundaries,
        )

        invalid_values = [0, -1]
        for value in invalid_values:
            with self.subTest(value=value):
                try:
                    segments_from_boundaries(value, [])
                except VideoSegmentError as error:
                    self.assertEqual(
                        "segment inputs are invalid",
                        str(error),
                    )
                except Exception:
                    self.fail(
                        "non-positive duration must raise VideoSegmentError"
                    )
                else:
                    self.fail("non-positive duration must be rejected")

    def test_rejects_boolean_duration_as_wrong_type(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            segments_from_boundaries,
        )

        with self.assertRaises(VideoSegmentError) as error:
            segments_from_boundaries(True, [])

        self.assertEqual("segment inputs are invalid", str(error.exception))

    def test_rejects_boolean_boundary_as_wrong_type(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            segments_from_boundaries,
        )

        with self.assertRaises(VideoSegmentError) as error:
            segments_from_boundaries(1000, [True])

        self.assertEqual("segment inputs are invalid", str(error.exception))

    def test_deduplicates_sorts_and_ignores_explicit_duration_bounds(self):
        from tools.video_dataset.segments import segments_from_boundaries

        self.assertEqual(
            [(0, 500), (500, 1000)],
            segments_from_boundaries(
                1000,
                [1000, 500, 0, 500],
            ),
        )

    def test_rejects_nan_inf_out_of_bounds_and_wrong_types(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            segments_from_boundaries,
        )

        cases = [
            (1.0, []),
            (float("nan"), []),
            (float("inf"), []),
            ("1000", []),
            (None, []),
            (1000, None),
            (1000, "500"),
            (1000, {500}),
            (1000, [1.0]),
            (1000, [float("nan")]),
            (1000, [float("inf")]),
            (1000, [-1]),
            (1000, [1001]),
        ]
        for duration_ms, boundaries in cases:
            with self.subTest(
                duration_ms=duration_ms,
                boundaries=boundaries,
            ):
                try:
                    segments_from_boundaries(
                        duration_ms,
                        boundaries,
                    )
                except VideoSegmentError as error:
                    self.assertEqual(
                        "segment inputs are invalid",
                        str(error),
                    )
                except Exception:
                    self.fail(
                        "invalid segment inputs must raise VideoSegmentError"
                    )
                else:
                    self.fail("invalid segment inputs must be rejected")


class SampleTimestampTests(unittest.TestCase):
    def test_uses_inset_first_midpoint_final_and_clamps_tiny_segments(self):
        try:
            from tools.video_dataset.segments import sample_timestamps
        except ImportError:
            self.fail("sample timestamp policy is not implemented")

        cases = [
            (
                (0, 10_000),
                {"first": 500, "mid": 5000, "final": 9500},
            ),
            (
                (0, 1),
                {"first": 0, "mid": 0, "final": 0},
            ),
            (
                (0, 2),
                {"first": 0, "mid": 1, "final": 1},
            ),
            (
                (100, 103),
                {"first": 100, "mid": 101, "final": 102},
            ),
        ]
        for segment, expected in cases:
            with self.subTest(segment=segment):
                self.assertEqual(expected, sample_timestamps(*segment))

    def test_rejects_invalid_segment_bounds_and_types(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            sample_timestamps,
        )

        cases = [
            (0, 0),
            (100, 99),
            (-1, 1),
            (0, True),
            (0, 1.0),
            (0, float("nan")),
            (0, float("inf")),
            ("0", 1),
            (None, 1),
        ]
        for start_ms, end_ms in cases:
            with self.subTest(start_ms=start_ms, end_ms=end_ms):
                try:
                    sample_timestamps(start_ms, end_ms)
                except VideoSegmentError as error:
                    self.assertEqual(
                        "sample inputs are invalid",
                        str(error),
                    )
                except Exception:
                    self.fail(
                        "invalid sample inputs must raise VideoSegmentError"
                    )
                else:
                    self.fail("invalid sample inputs must be rejected")


class FrameExtractionCommandTests(unittest.TestCase):
    def test_builds_single_scaled_jpeg_frame_command(self):
        try:
            from tools.video_dataset.segments import frame_extraction_command
        except ImportError:
            self.fail("frame extraction command is not implemented")

        command = frame_extraction_command(
            fake_media_tools(),
            Path("source.mp4"),
            timestamp_ms=1250,
            output_path=Path("frame.jpg"),
        )

        self.assertEqual(
            [
                "ffmpeg.exe",
                "-hide_banner",
                "-nostdin",
                "-ss",
                "1.250",
                "-i",
                "source.mp4",
                "-frames:v",
                "1",
                "-vf",
                "scale=960:-2",
                "-q:v",
                "2",
                "-f",
                "image2",
                "-n",
                "frame.jpg",
            ],
            command,
        )

    def test_rejects_invalid_tools_paths_timestamp_and_non_jpeg_output(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            frame_extraction_command,
        )

        cases = [
            (object(), Path("source.mp4"), 0, Path("frame.jpg")),
            (fake_media_tools(), "", 0, Path("frame.jpg")),
            (fake_media_tools(), b"source.mp4", 0, Path("frame.jpg")),
            (fake_media_tools(), Path("source.mp4"), True, Path("frame.jpg")),
            (fake_media_tools(), Path("source.mp4"), -1, Path("frame.jpg")),
            (fake_media_tools(), Path("source.mp4"), 1.0, Path("frame.jpg")),
            (
                fake_media_tools(),
                Path("source.mp4"),
                float("nan"),
                Path("frame.jpg"),
            ),
            (
                fake_media_tools(),
                Path("source.mp4"),
                float("inf"),
                Path("frame.jpg"),
            ),
            (fake_media_tools(), Path("source.mp4"), 0, ""),
            (fake_media_tools(), Path("source.mp4"), 0, b"frame.jpg"),
            (
                fake_media_tools(),
                Path("source.mp4"),
                0,
                Path("frame.png"),
            ),
        ]
        for tools, source, timestamp_ms, output_path in cases:
            with self.subTest(
                tools_type=type(tools).__name__,
                source=source,
                timestamp_ms=timestamp_ms,
                output_path=output_path,
            ):
                try:
                    frame_extraction_command(
                        tools,
                        source,
                        timestamp_ms=timestamp_ms,
                        output_path=output_path,
                    )
                except VideoSegmentError as error:
                    self.assertEqual(
                        "frame inputs are invalid",
                        str(error),
                    )
                except Exception:
                    self.fail(
                        "invalid frame command inputs must raise "
                        "VideoSegmentError"
                    )
                else:
                    self.fail(
                        "invalid frame command inputs must be rejected"
                    )

    def test_rejects_timestamp_too_large_for_float_formatting(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            frame_extraction_command,
        )

        with self.assertRaises(VideoSegmentError) as caught:
            frame_extraction_command(
                fake_media_tools(),
                Path("source.mp4"),
                timestamp_ms=10**400,
                output_path=Path("frame.jpg"),
            )

        self.assertEqual("frame inputs are invalid", str(caught.exception))


class FrameExtractionTests(unittest.TestCase):
    def test_extraction_fails_before_runner_or_output_off_windows(self):
        from tools.video_dataset import segments
        from tools.video_dataset.segments import VideoSegmentError

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "output"
            runner_called = False

            def runner(arguments, **options):
                nonlocal runner_called
                runner_called = True
                self.fail("runner must not be called off Windows")

            with (
                patch.object(
                    segments,
                    "_frame_extraction_supported",
                    return_value=False,
                    create=True,
                ),
                self.assertRaises(VideoSegmentError) as caught,
            ):
                segments.extract_segment_frames(
                    fake_media_tools(),
                    root / "missing.mp4",
                    source_root=root / "missing-source",
                    output=output,
                    video_id="video-a",
                    segment_id="segment-a",
                    start_ms=0,
                    end_ms=1000,
                    runner=runner,
                )

            self.assertEqual(
                "frame extraction is unsupported",
                str(caught.exception),
            )
            self.assertFalse(runner_called)
            self.assertFalse(output.exists())

    def test_extracts_three_frames_outside_source_and_returns_posix_paths(self):
        try:
            from tools.video_dataset.segments import extract_segment_frames
        except ImportError:
            self.fail("segment frame extraction is not implemented")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            output = root / "output"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")
            calls = []

            def runner(arguments, **options):
                calls.append((arguments, options))
                return subprocess.CompletedProcess(
                    args=arguments,
                    returncode=0,
                    stdout=b"jpeg",
                    stderr=b"",
                )

            relative_paths = extract_segment_frames(
                fake_media_tools(),
                source,
                source_root=source_root,
                output=output,
                video_id="video-a",
                segment_id="segment-a",
                start_ms=0,
                end_ms=10_000,
                runner=runner,
            )

            self.assertEqual(
                [
                    "frames/video-a/segment-a/first.jpg",
                    "frames/video-a/segment-a/mid.jpg",
                    "frames/video-a/segment-a/final.jpg",
                ],
                relative_paths,
            )
            for relative_path in relative_paths:
                self.assertEqual(
                    b"jpeg",
                    (output / Path(relative_path)).read_bytes(),
                )
            self.assertEqual([], list(source_root.rglob("*.jpg")))
            self.assertEqual(3, len(calls))
            self.assertEqual(
                ["0.500", "5.000", "9.500"],
                [
                    arguments[arguments.index("-ss") + 1]
                    for arguments, _ in calls
                ],
            )
            for arguments, options in calls:
                self.assertEqual(30.0, options["timeout"])
                self.assertEqual(
                    16 * 1024 * 1024,
                    options["stdout_limit"],
                )
                self.assertEqual(
                    64 * 1024,
                    options["stderr_limit"],
                )
                self.assertEqual(
                    (str(source),),
                    options["secret_values"],
                )
                self.assertEqual("-", arguments[-1])
                self.assertEqual(
                    "image2pipe",
                    arguments[arguments.index("-f") + 1],
                )
                self.assertEqual(
                    "mjpeg",
                    arguments[arguments.index("-c:v") + 1],
                )

    def test_rejects_unsafe_video_and_segment_identifiers_before_runner(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        invalid_ids = [
            "",
            ".",
            "..",
            "../escape",
            "video/escape",
            r"video\escape",
            "VIDEO-A",
            "con",
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")

            for value in invalid_ids:
                for field in ("video_id", "segment_id"):
                    with self.subTest(value=value, field=field):
                        arguments = {
                            "video_id": "video-a",
                            "segment_id": "segment-a",
                        }
                        arguments[field] = value
                        with self.assertRaises(VideoSegmentError) as error:
                            extract_segment_frames(
                                fake_media_tools(),
                                source,
                                source_root=source_root,
                                output=root / "output",
                                start_ms=0,
                                end_ms=1000,
                                runner=lambda *args, **kwargs: self.fail(
                                    "runner must not be called"
                                ),
                                **arguments,
                            )
                        self.assertEqual(
                            "frame inputs are invalid",
                            str(error.exception),
                        )

    def test_rejects_invalid_tools_runner_and_segment_before_output_write(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        cases = [
            {"tools": object()},
            {"runner": None},
            {"start_ms": -1},
            {"start_ms": True},
            {"start_ms": 0.0},
            {"start_ms": float("nan")},
            {"end_ms": 0},
            {"end_ms": True},
            {"end_ms": 1.0},
            {"end_ms": float("inf")},
        ]
        for overrides in cases:
            with self.subTest(overrides=overrides):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    source_root = root / "source"
                    output = root / "output"
                    source_root.mkdir()
                    source = source_root / "clip.mp4"
                    source.write_bytes(b"fixture")
                    arguments = {
                        "tools": fake_media_tools(),
                        "runner": lambda *args, **kwargs: self.fail(
                            "runner must not be called"
                        ),
                        "start_ms": 0,
                        "end_ms": 1000,
                    }
                    arguments.update(overrides)

                    with self.assertRaises(VideoSegmentError) as error:
                        extract_segment_frames(
                            arguments.pop("tools"),
                            source,
                            source_root=source_root,
                            output=output,
                            video_id="video-a",
                            segment_id="segment-a",
                            **arguments,
                        )

                    self.assertEqual(
                        "frame inputs are invalid",
                        str(error.exception),
                    )
                    self.assertFalse(output.exists())

    def test_rejects_source_output_containment_and_casefold_hazards(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "Source"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")
            cases = [
                source_root / "derived",
                root,
                root / "source" / "derived",
            ]
            for output in cases:
                with self.subTest(output=output):
                    with self.assertRaises(VideoSegmentError) as error:
                        extract_segment_frames(
                            fake_media_tools(),
                            source,
                            source_root=source_root,
                            output=output,
                            video_id="video-a",
                            segment_id="segment-a",
                            start_ms=0,
                            end_ms=1000,
                            runner=lambda *args, **kwargs: self.fail(
                                "runner must not be called"
                            ),
                        )
                    self.assertEqual(
                        "frame inputs are invalid",
                        str(error.exception),
                    )

    @unittest.skipUnless(os.name == "nt", "Windows extended path test")
    def test_rejects_extended_path_alias_physically_inside_source_root(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")
            physical_output = source_root / "derived"
            extended_output = Path(
                "\\\\?\\" + str(physical_output)
            )

            with self.assertRaises(VideoSegmentError) as error:
                extract_segment_frames(
                    fake_media_tools(),
                    source,
                    source_root=source_root,
                    output=extended_output,
                    video_id="video-a",
                    segment_id="segment-a",
                    start_ms=0,
                    end_ms=1000,
                    runner=lambda *args, **kwargs: self.fail(
                        "runner must not be called"
                    ),
                )

            self.assertEqual(
                "frame inputs are invalid",
                str(error.exception),
            )
            self.assertFalse(physical_output.exists())

    def test_rejects_existing_exact_or_casefold_frame_collisions(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            output = root / "output"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")
            cases = [
                ("segment-a", "first.jpg"),
                ("segment-b", "FIRST.JPG"),
            ]
            for segment_id, filename in cases:
                segment_directory = (
                    output / "frames" / "video-a" / segment_id
                )
                segment_directory.mkdir(parents=True)
                foreign = segment_directory / filename
                foreign.write_bytes(b"foreign")

                with self.subTest(filename=filename):
                    with self.assertRaises(VideoSegmentError) as error:
                        extract_segment_frames(
                            fake_media_tools(),
                            source,
                            source_root=source_root,
                            output=output,
                            video_id="video-a",
                            segment_id=segment_id,
                            start_ms=0,
                            end_ms=1000,
                            runner=lambda *args, **kwargs: self.fail(
                                "runner must not be called"
                            ),
                        )
                    self.assertEqual(
                        "frame extraction failed",
                        str(error.exception),
                    )
                    self.assertEqual(b"foreign", foreign.read_bytes())

    def test_rejects_source_symlink_before_runner_or_output_write(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            source_root.mkdir()
            target = source_root / "target.mp4"
            source = source_root / "clip.mp4"
            target.write_bytes(b"fixture")
            try:
                os.symlink(target, source)
            except OSError:
                self.skipTest("file symlink creation is unavailable")

            with self.assertRaises(VideoSegmentError) as error:
                extract_segment_frames(
                    fake_media_tools(),
                    source,
                    source_root=source_root,
                    output=root / "output",
                    video_id="video-a",
                    segment_id="segment-a",
                    start_ms=0,
                    end_ms=1000,
                    runner=lambda *args, **kwargs: self.fail(
                        "runner must not be called"
                    ),
                )

            self.assertEqual(
                "frame inputs are invalid",
                str(error.exception),
            )
            self.assertFalse((root / "output").exists())

    @unittest.skipUnless(os.name == "nt", "Windows junction test")
    def test_rejects_source_root_junction_before_runner_or_output_write(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "target"
            source_root = root / "source-junction"
            target.mkdir()
            source = target / "clip.mp4"
            source.write_bytes(b"fixture")
            if not create_windows_junction(source_root, target):
                self.skipTest("junction creation is unavailable")

            with self.assertRaises(VideoSegmentError) as error:
                extract_segment_frames(
                    fake_media_tools(),
                    source_root / "clip.mp4",
                    source_root=source_root,
                    output=root / "output",
                    video_id="video-a",
                    segment_id="segment-a",
                    start_ms=0,
                    end_ms=1000,
                    runner=lambda *args, **kwargs: self.fail(
                        "runner must not be called"
                    ),
                )

            self.assertEqual(
                "frame inputs are invalid",
                str(error.exception),
            )
            self.assertFalse((root / "output").exists())

    @unittest.skipUnless(os.name == "nt", "Windows ancestor junction test")
    def test_rejects_source_root_beneath_ancestor_junction_before_writes(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "target"
            junction = root / "ancestor-junction"
            source_root = junction / "ordinary-source-root"
            physical_source_root = target / "ordinary-source-root"
            target.mkdir()
            physical_source_root.mkdir()
            source = physical_source_root / "clip.mp4"
            source.write_bytes(b"fixture")
            if not create_windows_junction(junction, target):
                self.skipTest("junction creation is unavailable")

            with self.assertRaises(VideoSegmentError) as error:
                extract_segment_frames(
                    fake_media_tools(),
                    source_root / "clip.mp4",
                    source_root=source_root,
                    output=root / "output",
                    video_id="video-a",
                    segment_id="segment-a",
                    start_ms=0,
                    end_ms=1000,
                    runner=lambda *args, **kwargs: self.fail(
                        "runner must not be called"
                    ),
                )

            self.assertEqual(
                "frame inputs are invalid",
                str(error.exception),
            )
            self.assertFalse((root / "output").exists())

    @unittest.skipUnless(os.name == "nt", "Windows junction test")
    def test_rejects_output_junction_without_writing_foreign_target(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            target = root / "foreign-output"
            output = root / "output-junction"
            source_root.mkdir()
            target.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")
            if not create_windows_junction(output, target):
                self.skipTest("junction creation is unavailable")

            with self.assertRaises(VideoSegmentError) as error:
                extract_segment_frames(
                    fake_media_tools(),
                    source,
                    source_root=source_root,
                    output=output,
                    video_id="video-a",
                    segment_id="segment-a",
                    start_ms=0,
                    end_ms=1000,
                    runner=lambda *args, **kwargs: self.fail(
                        "runner must not be called"
                    ),
                )

            self.assertEqual(
                "frame extraction failed",
                str(error.exception),
            )
            self.assertEqual([], list(target.iterdir()))

    def test_rejects_empty_runner_output_without_touching_source(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            output = root / "output"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")

            def runner(arguments, **options):
                return subprocess.CompletedProcess(
                    args=arguments,
                    returncode=0,
                    stdout=b"",
                    stderr=b"",
                )

            with self.assertRaises(VideoSegmentError) as error:
                extract_segment_frames(
                    fake_media_tools(),
                    source,
                    source_root=source_root,
                    output=output,
                    video_id="video-a",
                    segment_id="segment-a",
                    start_ms=0,
                    end_ms=1000,
                    runner=runner,
                )

            self.assertEqual(
                "frame extraction failed",
                str(error.exception),
            )
            self.assertEqual(b"fixture", source.read_bytes())
            segment_directory = (
                output / "frames" / "video-a" / "segment-a"
            )
            self.assertEqual([], list(segment_directory.glob("*.jpg")))

    def test_source_change_attempt_during_runner_is_blocked(self):
        from tools.video_dataset.segments import extract_segment_frames

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            output = root / "output"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")
            mutation_blocked = False

            def runner(arguments, **options):
                nonlocal mutation_blocked
                try:
                    source.write_bytes(b"changed")
                except OSError:
                    mutation_blocked = True
                return subprocess.CompletedProcess(
                    args=arguments,
                    returncode=0,
                    stdout=b"jpeg",
                    stderr=b"",
                )

            paths = extract_segment_frames(
                fake_media_tools(),
                source,
                source_root=source_root,
                output=output,
                video_id="video-a",
                segment_id="segment-a",
                start_ms=0,
                end_ms=1000,
                runner=runner,
            )

            self.assertTrue(mutation_blocked)
            self.assertEqual(b"fixture", source.read_bytes())
            self.assertEqual(3, len(paths))

    @unittest.skipUnless(os.name == "nt", "Windows source handle contract")
    def test_source_handle_blocks_same_size_mutation_with_restored_mtime(self):
        from tools.video_dataset.segments import extract_segment_frames

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            output = root / "output"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            original = b"AAAA"
            source.write_bytes(original)
            original_stat = source.stat()
            mutation_blocked = False

            def runner(arguments, **options):
                nonlocal mutation_blocked
                try:
                    with source.open("r+b") as stream:
                        stream.write(b"BBBB")
                    os.utime(
                        source,
                        ns=(
                            original_stat.st_atime_ns,
                            original_stat.st_mtime_ns,
                        ),
                    )
                except OSError:
                    mutation_blocked = True
                if arguments[-1] != "-":
                    Path(arguments[-1]).write_bytes(b"jpeg")
                return subprocess.CompletedProcess(
                    args=arguments,
                    returncode=0,
                    stdout=b"jpeg",
                    stderr=b"",
                )

            extract_segment_frames(
                fake_media_tools(),
                source,
                source_root=source_root,
                output=output,
                video_id="video-a",
                segment_id="segment-a",
                start_ms=0,
                end_ms=1000,
                runner=runner,
            )

            self.assertTrue(mutation_blocked)
            self.assertEqual(original, source.read_bytes())

    def test_runner_failure_is_generic_safe_and_cleans_staging(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "SECRET-source"
            output = root / "output"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")

            def runner(arguments, **options):
                raise VideoToolError(
                    f"failure {source} token=TOP_SECRET"
                )

            with self.assertRaises(VideoSegmentError) as error:
                extract_segment_frames(
                    fake_media_tools(),
                    source,
                    source_root=source_root,
                    output=output,
                    video_id="video-a",
                    segment_id="segment-a",
                    start_ms=0,
                    end_ms=1000,
                    runner=runner,
                )

            self.assertEqual(
                "frame extraction failed",
                str(error.exception),
            )
            self.assertNotIn("SECRET", str(error.exception))
            segment_directory = (
                output / "frames" / "video-a" / "segment-a"
            )
            self.assertEqual([], list(segment_directory.iterdir()))

    @unittest.skipUnless(os.name == "nt", "Windows handle publication")
    def test_runner_failure_preserves_foreign_replacement_at_temp_name(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            output = root / "output"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")
            token = "a" * 32
            foreign_temp = (
                output
                / "frames"
                / "video-a"
                / "segment-a"
                / f".first.{token}.tmp.jpg"
            )

            def runner(arguments, **options):
                foreign_temp.write_bytes(b"foreign")
                raise SecretRunnerError("runner failed")

            with (
                patch(
                    "tools.video_dataset.segments.secrets.token_hex",
                    return_value=token,
                ),
                self.assertRaises(VideoSegmentError),
            ):
                extract_segment_frames(
                    fake_media_tools(),
                    source,
                    source_root=source_root,
                    output=output,
                    video_id="video-a",
                    segment_id="segment-a",
                    start_ms=0,
                    end_ms=1000,
                    runner=runner,
                )

            if not foreign_temp.exists():
                self.fail("foreign temp replacement must be preserved")
            self.assertEqual(b"foreign", foreign_temp.read_bytes())

    @unittest.skipUnless(os.name == "nt", "Windows handle publication")
    def test_rollback_never_unlinks_foreign_swap_after_identity_check(self):
        from tools.video_dataset import publication
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            output = root / "output"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")
            segment_directory = (
                output / "frames" / "video-a" / "segment-a"
            )
            first = segment_directory / "first.jpg"
            foreign = root / "foreign.jpg"
            foreign.write_bytes(b"foreign")

            def runner(arguments, **options):
                if arguments[-1] != "-":
                    Path(arguments[-1]).write_bytes(b"jpeg")
                return subprocess.CompletedProcess(
                    args=arguments,
                    returncode=0,
                    stdout=b"jpeg",
                    stderr=b"",
                )

            real_link = os.link
            link_count = 0

            def fail_second_link(source_path, target_path):
                nonlocal link_count
                link_count += 1
                if link_count == 2:
                    raise SecretRunnerError("publish failed")
                return real_link(source_path, target_path)

            real_lstat = os.lstat
            first_lstat_count = 0

            def swap_after_lstat(path):
                nonlocal first_lstat_count
                file_stat = real_lstat(path)
                if Path(path) == first:
                    first_lstat_count += 1
                    if first_lstat_count == 2:
                        os.replace(foreign, first)
                return file_stat

            real_rename = (
                publication.WindowsArtifactHandle.rename_no_replace
            )
            rename_count = 0

            def fail_second_handle_rename(handle, target_name):
                nonlocal rename_count
                rename_count += 1
                if rename_count == 2:
                    try:
                        os.replace(foreign, first)
                    except OSError:
                        pass
                    raise publication.PublicationError(
                        "publish failed"
                    )
                return real_rename(handle, target_name)

            with (
                patch(
                    "tools.video_dataset.segments.os.link",
                    side_effect=fail_second_link,
                ),
                patch(
                    "tools.video_dataset.segments.os.lstat",
                    side_effect=swap_after_lstat,
                ),
                patch.object(
                    publication.WindowsArtifactHandle,
                    "rename_no_replace",
                    new=fail_second_handle_rename,
                ),
                self.assertRaises(VideoSegmentError),
            ):
                extract_segment_frames(
                    fake_media_tools(),
                    source,
                    source_root=source_root,
                    output=output,
                    video_id="video-a",
                    segment_id="segment-a",
                    start_ms=0,
                    end_ms=1000,
                    runner=runner,
                )

            if not foreign.exists():
                self.fail("foreign replacement must not be unlinked")
            self.assertEqual(b"foreign", foreign.read_bytes())
            self.assertFalse(first.exists())

    @unittest.skipUnless(os.name == "nt", "Windows handle publication")
    def test_published_frame_cannot_be_replaced_during_later_publish(self):
        from tools.video_dataset import publication
        from tools.video_dataset.segments import extract_segment_frames

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            output = root / "output"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")
            first = (
                output
                / "frames"
                / "video-a"
                / "segment-a"
                / "first.jpg"
            )
            foreign = root / "foreign.jpg"
            foreign.write_bytes(b"foreign")
            replacement_blocked = False

            def runner(arguments, **options):
                if arguments[-1] != "-":
                    Path(arguments[-1]).write_bytes(b"jpeg")
                return subprocess.CompletedProcess(
                    args=arguments,
                    returncode=0,
                    stdout=b"jpeg",
                    stderr=b"",
                )

            real_lstat = os.lstat
            first_lstat_seen = False

            def replace_after_identity_check(path):
                nonlocal first_lstat_seen
                file_stat = real_lstat(path)
                if Path(path) == first and not first_lstat_seen:
                    first_lstat_seen = True
                    os.replace(foreign, first)
                return file_stat

            real_rename = (
                publication.WindowsArtifactHandle.rename_no_replace
            )

            def try_replace_held_target(handle, target_name):
                nonlocal replacement_blocked
                result = real_rename(handle, target_name)
                if target_name == "first.jpg":
                    try:
                        os.replace(foreign, first)
                    except OSError:
                        replacement_blocked = True
                return result

            with (
                patch(
                    "tools.video_dataset.segments.os.lstat",
                    side_effect=replace_after_identity_check,
                ),
                patch.object(
                    publication.WindowsArtifactHandle,
                    "rename_no_replace",
                    new=try_replace_held_target,
                ),
            ):
                paths = extract_segment_frames(
                    fake_media_tools(),
                    source,
                    source_root=source_root,
                    output=output,
                    video_id="video-a",
                    segment_id="segment-a",
                    start_ms=0,
                    end_ms=1000,
                    runner=runner,
                )

            self.assertTrue(replacement_blocked)
            self.assertEqual(b"jpeg", first.read_bytes())
            self.assertEqual(
                "frames/video-a/segment-a/first.jpg",
                paths[0],
            )

    @unittest.skipUnless(os.name == "nt", "Windows handle publication")
    def test_success_rejects_frame_that_gains_external_hardlink(self):
        from tools.video_dataset import publication
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            output = root / "output"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")
            first = (
                output
                / "frames"
                / "video-a"
                / "segment-a"
                / "first.jpg"
            )
            external = root / "external.jpg"
            hardlink_created = False

            def runner(arguments, **options):
                if arguments[-1] != "-":
                    Path(arguments[-1]).write_bytes(b"jpeg")
                return subprocess.CompletedProcess(
                    args=arguments,
                    returncode=0,
                    stdout=b"jpeg",
                    stderr=b"",
                )

            real_link = os.link
            real_lstat = os.lstat
            first_lstat_seen = False

            def hardlink_after_identity_check(path):
                nonlocal first_lstat_seen, hardlink_created
                file_stat = real_lstat(path)
                if Path(path) == first and not first_lstat_seen:
                    first_lstat_seen = True
                    real_link(first, external)
                    hardlink_created = True
                return file_stat

            real_rename = (
                publication.WindowsArtifactHandle.rename_no_replace
            )

            def try_hardlink_held_target(handle, target_name):
                nonlocal hardlink_created
                result = real_rename(handle, target_name)
                if target_name == "first.jpg":
                    try:
                        real_link(first, external)
                    except OSError:
                        pass
                    else:
                        hardlink_created = True
                return result

            failure = None
            paths = None
            with (
                patch(
                    "tools.video_dataset.segments.os.lstat",
                    side_effect=hardlink_after_identity_check,
                ),
                patch.object(
                    publication.WindowsArtifactHandle,
                    "rename_no_replace",
                    new=try_hardlink_held_target,
                ),
            ):
                try:
                    paths = extract_segment_frames(
                        fake_media_tools(),
                        source,
                        source_root=source_root,
                        output=output,
                        video_id="video-a",
                        segment_id="segment-a",
                        start_ms=0,
                        end_ms=1000,
                        runner=runner,
                    )
                except VideoSegmentError as error:
                    failure = error

            if hardlink_created and failure is None:
                self.fail(
                    "externally hardlinked frame must not be returned"
                )
            if hardlink_created:
                self.assertEqual(
                    "frame extraction failed",
                    str(failure),
                )
                self.assertEqual(b"jpeg", external.read_bytes())
            else:
                self.assertIsNone(failure)
                self.assertIsNotNone(paths)

    @unittest.skipUnless(os.name == "nt", "Windows handle publication")
    def test_intra_snapshot_hardlink_fails_and_preserves_external_link(self):
        from tools.video_dataset import publication
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            output = root / "output"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")
            first = (
                output
                / "frames"
                / "video-a"
                / "segment-a"
                / "first.jpg"
            )
            external = root / "external.jpg"
            real_snapshot = publication.WindowsArtifactHandle.snapshot
            real_fstat = os.fstat
            target_snapshot_active = False
            target_fstat_count = 0
            hardlink_created = False

            def runner(arguments, **options):
                return subprocess.CompletedProcess(
                    args=arguments,
                    returncode=0,
                    stdout=b"jpeg",
                    stderr=b"",
                )

            def mark_final_first_snapshot(handle):
                nonlocal target_snapshot_active, target_fstat_count
                if handle.name != "first.jpg":
                    return real_snapshot(handle)
                target_snapshot_active = True
                target_fstat_count = 0
                try:
                    return real_snapshot(handle)
                finally:
                    target_snapshot_active = False

            def add_hardlink_after_initial_stat(descriptor):
                nonlocal target_fstat_count, hardlink_created
                file_stat = real_fstat(descriptor)
                if target_snapshot_active:
                    target_fstat_count += 1
                    if target_fstat_count == 1:
                        os.link(first, external)
                        hardlink_created = True
                return file_stat

            with (
                patch.object(
                    publication.WindowsArtifactHandle,
                    "snapshot",
                    new=mark_final_first_snapshot,
                ),
                patch.object(
                    publication.os,
                    "fstat",
                    side_effect=add_hardlink_after_initial_stat,
                ),
                self.assertRaises(VideoSegmentError) as caught,
            ):
                extract_segment_frames(
                    fake_media_tools(),
                    source,
                    source_root=source_root,
                    output=output,
                    video_id="video-a",
                    segment_id="segment-a",
                    start_ms=0,
                    end_ms=1000,
                    runner=runner,
                )

            self.assertEqual("frame extraction failed", str(caught.exception))
            self.assertTrue(hardlink_created)
            self.assertEqual(b"jpeg", external.read_bytes())
            self.assertEqual([], list(first.parent.iterdir()))

    def test_unexpected_runner_exceptions_and_timeouts_are_generic_safe(self):
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        failures = [
            SecretRunnerError(
                "unexpected D:/SECRET/source.mp4 token=TOP_SECRET"
            ),
            subprocess.TimeoutExpired(
                cmd=[
                    "ffmpeg.exe",
                    "D:/SECRET/source.mp4",
                    "token=TOP_SECRET",
                ],
                timeout=1,
                output="partial D:/SECRET/source.mp4",
                stderr="token=TOP_SECRET",
            ),
        ]
        for failure in failures:
            with self.subTest(failure_type=type(failure).__name__):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    source_root = root / "SECRET-source"
                    output = root / "output"
                    source_root.mkdir()
                    source = source_root / "clip.mp4"
                    source.write_bytes(b"fixture")

                    def runner(arguments, **options):
                        raise failure

                    try:
                        extract_segment_frames(
                            fake_media_tools(),
                            source,
                            source_root=source_root,
                            output=output,
                            video_id="video-a",
                            segment_id="segment-a",
                            start_ms=0,
                            end_ms=1000,
                            runner=runner,
                        )
                    except VideoSegmentError as error:
                        self.assertEqual(
                            "frame extraction failed",
                            str(error),
                        )
                        self.assertNotIn("SECRET", str(error))
                        self.assertNotIn("TOP_SECRET", str(error))
                    except Exception:
                        self.fail(
                            "unexpected runner exceptions must be wrapped"
                        )
                    else:
                        self.fail("runner failure must be rejected")

                    segment_directory = (
                        output / "frames" / "video-a" / "segment-a"
                    )
                    self.assertEqual([], list(segment_directory.iterdir()))

    def test_extraction_base_exceptions_propagate_and_cleanup(self):
        from tools.video_dataset.segments import extract_segment_frames

        failures = [
            KeyboardInterrupt(),
            MemoryError("must propagate"),
            SystemExit(7),
        ]
        for failure in failures:
            with self.subTest(failure_type=type(failure).__name__):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    source_root = root / "source"
                    output = root / "output"
                    source_root.mkdir()
                    source = source_root / "clip.mp4"
                    source.write_bytes(b"fixture")

                    def runner(arguments, **options):
                        raise failure

                    with self.assertRaises(type(failure)) as caught:
                        extract_segment_frames(
                            fake_media_tools(),
                            source,
                            source_root=source_root,
                            output=output,
                            video_id="video-a",
                            segment_id="segment-a",
                            start_ms=0,
                            end_ms=1000,
                            runner=runner,
                        )
                    self.assertIs(failure, caught.exception)
                    segment_directory = (
                        output / "frames" / "video-a" / "segment-a"
                    )
                    self.assertEqual([], list(segment_directory.iterdir()))
                    source_root.rename(root / "renamed-source")

    @unittest.skipUnless(os.name == "nt", "Windows source guard cleanup")
    def test_source_close_failure_preserves_active_base_exception(self):
        from tools.video_dataset import catalog
        from tools.video_dataset.segments import extract_segment_frames

        failures = [
            KeyboardInterrupt(),
            MemoryError("must propagate"),
            SystemExit(7),
        ]
        for failure in failures:
            with self.subTest(failure_type=type(failure).__name__):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    source_root = root / "SECRET-source"
                    output = root / "output"
                    source_root.mkdir()
                    source = source_root / "clip.mp4"
                    source.write_bytes(b"fixture")
                    close_calls = 0
                    opened_guards = []
                    real_close = catalog.SourceGuard.close

                    def runner(arguments, **options):
                        raise failure

                    def fail_first_close(guard):
                        nonlocal close_calls
                        close_calls += 1
                        opened_guards.append(guard)
                        if close_calls == 1:
                            raise OSError(
                                "D:/SECRET-source token=TOP_SECRET"
                            )
                        return real_close(guard)

                    try:
                        with (
                            patch.object(
                                catalog.SourceGuard,
                                "close",
                                new=fail_first_close,
                            ),
                            self.assertRaises(type(failure)) as caught,
                        ):
                            extract_segment_frames(
                                fake_media_tools(),
                                source,
                                source_root=source_root,
                                output=output,
                                video_id="video-a",
                                segment_id="segment-a",
                                start_ms=0,
                                end_ms=1000,
                                runner=runner,
                            )

                        self.assertIs(failure, caught.exception)
                        notes = getattr(caught.exception, "__notes__", [])
                        self.assertIn(
                            "source guard cleanup failed",
                            notes,
                        )
                        self.assertNotIn("SECRET", " ".join(notes))
                        self.assertNotIn("TOP_SECRET", " ".join(notes))
                        self.assertGreaterEqual(close_calls, 2)
                        source_root.rename(root / "renamed-source")
                    finally:
                        for guard in opened_guards:
                            real_close(guard)

    @unittest.skipUnless(os.name == "nt", "Windows handle publication")
    def test_publication_base_exception_cleans_owned_partial_finals(self):
        from tools.video_dataset import publication
        from tools.video_dataset.segments import extract_segment_frames

        failures = [
            KeyboardInterrupt(),
            MemoryError("must propagate"),
            SystemExit(7),
        ]
        for failure in failures:
            with self.subTest(failure_type=type(failure).__name__):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    source_root = root / "source"
                    output = root / "output"
                    source_root.mkdir()
                    source = source_root / "clip.mp4"
                    source.write_bytes(b"fixture")

                    def runner(arguments, **options):
                        if arguments[-1] != "-":
                            Path(arguments[-1]).write_bytes(b"jpeg")
                        return subprocess.CompletedProcess(
                            args=arguments,
                            returncode=0,
                            stdout=b"jpeg",
                            stderr=b"",
                        )

                    real_link = os.link
                    link_count = 0

                    def fail_second_link(source_path, target_path):
                        nonlocal link_count
                        link_count += 1
                        if link_count == 2:
                            raise failure
                        return real_link(source_path, target_path)

                    real_rename = (
                        publication.WindowsArtifactHandle.
                        rename_no_replace
                    )
                    rename_count = 0

                    def fail_second_handle_rename(handle, target_name):
                        nonlocal rename_count
                        rename_count += 1
                        if rename_count == 2:
                            raise failure
                        return real_rename(handle, target_name)

                    with (
                        patch(
                            "tools.video_dataset.segments.os.link",
                            side_effect=fail_second_link,
                        ),
                        patch.object(
                            publication.WindowsArtifactHandle,
                            "rename_no_replace",
                            new=fail_second_handle_rename,
                        ),
                        self.assertRaises(type(failure)) as caught,
                    ):
                        extract_segment_frames(
                            fake_media_tools(),
                            source,
                            source_root=source_root,
                            output=output,
                            video_id="video-a",
                            segment_id="segment-a",
                            start_ms=0,
                            end_ms=1000,
                            runner=runner,
                        )

                    self.assertIs(failure, caught.exception)
                    segment_directory = (
                        output / "frames" / "video-a" / "segment-a"
                    )
                    self.assertEqual(
                        [],
                        list(segment_directory.iterdir()),
                    )

    @unittest.skipUnless(os.name == "nt", "Windows handle publication")
    def test_cleanup_failures_do_not_replace_publication_base_exception(self):
        from tools.video_dataset import publication
        from tools.video_dataset.segments import extract_segment_frames

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            output = root / "output"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")
            failure = KeyboardInterrupt()

            def runner(arguments, **options):
                return subprocess.CompletedProcess(
                    args=arguments,
                    returncode=0,
                    stdout=b"jpeg",
                    stderr=b"",
                )

            real_rename = (
                publication.WindowsArtifactHandle.rename_no_replace
            )
            rename_count = 0

            def fail_second_rename(handle, target_name):
                nonlocal rename_count
                rename_count += 1
                if rename_count == 2:
                    raise failure
                return real_rename(handle, target_name)

            real_delete = (
                publication.WindowsArtifactHandle.delete_on_close
            )

            def delete_then_fail(handle):
                real_delete(handle)
                raise SecretRunnerError("artifact cleanup failed")

            real_handle_close = publication.WindowsArtifactHandle.close

            def close_handle_then_fail(handle):
                real_handle_close(handle)
                raise SecretRunnerError("artifact close failed")

            real_output_close = publication.OutputDirectory.close

            def close_output_then_fail(output_directory):
                real_output_close(output_directory)
                raise SecretRunnerError("output close failed")

            with (
                patch.object(
                    publication.WindowsArtifactHandle,
                    "rename_no_replace",
                    new=fail_second_rename,
                ),
                patch.object(
                    publication.WindowsArtifactHandle,
                    "delete_on_close",
                    new=delete_then_fail,
                ),
                patch.object(
                    publication.WindowsArtifactHandle,
                    "close",
                    new=close_handle_then_fail,
                ),
                patch.object(
                    publication.OutputDirectory,
                    "close",
                    new=close_output_then_fail,
                ),
                self.assertRaises(KeyboardInterrupt) as caught,
            ):
                extract_segment_frames(
                    fake_media_tools(),
                    source,
                    source_root=source_root,
                    output=output,
                    video_id="video-a",
                    segment_id="segment-a",
                    start_ms=0,
                    end_ms=1000,
                    runner=runner,
                )

            self.assertIs(failure, caught.exception)
            segment_directory = (
                output / "frames" / "video-a" / "segment-a"
            )
            self.assertEqual([], list(segment_directory.iterdir()))
            source_root.rename(root / "renamed-source")

    @unittest.skipUnless(os.name == "nt", "Windows source guard cleanup")
    def test_post_commit_source_close_failure_is_generic_and_retryable(self):
        from tools.video_dataset import catalog
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "SECRET-source"
            output = root / "output"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")
            runner_calls = 0
            close_calls = 0
            opened_guards = []
            real_close = catalog.SourceGuard.close

            def runner(arguments, **options):
                nonlocal runner_calls
                runner_calls += 1
                return subprocess.CompletedProcess(
                    args=arguments,
                    returncode=0,
                    stdout=b"jpeg",
                    stderr=b"",
                )

            def fail_first_close(guard):
                nonlocal close_calls
                close_calls += 1
                opened_guards.append(guard)
                if close_calls == 1:
                    raise OSError(
                        "D:/SECRET-source/clip.mp4 token=TOP_SECRET"
                    )
                return real_close(guard)

            observed = None
            try:
                with patch.object(
                    catalog.SourceGuard,
                    "close",
                    new=fail_first_close,
                ):
                    try:
                        extract_segment_frames(
                            fake_media_tools(),
                            source,
                            source_root=source_root,
                            output=output,
                            video_id="video-a",
                            segment_id="segment-a",
                            start_ms=0,
                            end_ms=1000,
                            runner=runner,
                        )
                    except BaseException as error:
                        observed = error

                self.assertIsInstance(observed, VideoSegmentError)
                self.assertEqual("frame extraction failed", str(observed))
                self.assertNotIn("SECRET", str(observed))
                self.assertNotIn("TOP_SECRET", str(observed))
                self.assertGreaterEqual(close_calls, 2)
                segment_directory = (
                    output / "frames" / "video-a" / "segment-a"
                )
                expected_frames = {
                    "first.jpg": b"jpeg",
                    "mid.jpg": b"jpeg",
                    "final.jpg": b"jpeg",
                }
                self.assertEqual(
                    expected_frames,
                    {
                        path.name: path.read_bytes()
                        for path in segment_directory.iterdir()
                    },
                )
                renamed_source = root / "renamed-source"
                source_root.rename(renamed_source)
                renamed_source.rename(source_root)

                def retry_runner(*args, **kwargs):
                    self.fail(
                        "retry must fail on committed existing frames"
                    )

                with self.assertRaises(VideoSegmentError) as retry_error:
                    extract_segment_frames(
                        fake_media_tools(),
                        source,
                        source_root=source_root,
                        output=output,
                        video_id="video-a",
                        segment_id="segment-a",
                        start_ms=0,
                        end_ms=1000,
                        runner=retry_runner,
                    )
                self.assertEqual(
                    "frame extraction failed",
                    str(retry_error.exception),
                )
                self.assertEqual(3, runner_calls)
            finally:
                for guard in opened_guards:
                    real_close(guard)

    @unittest.skipUnless(os.name == "nt", "Windows handle cleanup")
    def test_post_commit_output_close_failures_keep_committed_frames(self):
        from tools.video_dataset import publication
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        for failure_layer in ("artifact", "output"):
            with self.subTest(failure_layer=failure_layer):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    source_root = root / "source"
                    output = root / "output"
                    source_root.mkdir()
                    source = source_root / "clip.mp4"
                    source.write_bytes(b"fixture")

                    def runner(arguments, **options):
                        return subprocess.CompletedProcess(
                            args=arguments,
                            returncode=0,
                            stdout=b"jpeg",
                            stderr=b"",
                        )

                    patches = []
                    if failure_layer == "artifact":
                        real_close = (
                            publication.WindowsArtifactHandle.close
                        )
                        close_calls = 0

                        def close_artifact_then_fail(handle):
                            nonlocal close_calls
                            close_calls += 1
                            real_close(handle)
                            if close_calls == 1:
                                raise OSError(
                                    "D:/SECRET token=TOP_SECRET"
                                )

                        patches.append(
                            patch.object(
                                publication.WindowsArtifactHandle,
                                "close",
                                new=close_artifact_then_fail,
                            )
                        )
                    else:
                        real_close = publication.OutputDirectory.close

                        def close_output_then_fail(output_directory):
                            real_close(output_directory)
                            raise OSError(
                                "D:/SECRET token=TOP_SECRET"
                            )

                        patches.append(
                            patch.object(
                                publication.OutputDirectory,
                                "close",
                                new=close_output_then_fail,
                            )
                        )

                    with (
                        patches[0],
                        self.assertRaises(VideoSegmentError) as caught,
                    ):
                        extract_segment_frames(
                            fake_media_tools(),
                            source,
                            source_root=source_root,
                            output=output,
                            video_id="video-a",
                            segment_id="segment-a",
                            start_ms=0,
                            end_ms=1000,
                            runner=runner,
                        )

                    self.assertEqual(
                        "frame extraction failed",
                        str(caught.exception),
                    )
                    self.assertNotIn("SECRET", str(caught.exception))
                    segment_directory = (
                        output / "frames" / "video-a" / "segment-a"
                    )
                    self.assertEqual(
                        {
                            "first.jpg": b"jpeg",
                            "mid.jpg": b"jpeg",
                            "final.jpg": b"jpeg",
                        },
                        {
                            path.name: path.read_bytes()
                            for path in segment_directory.iterdir()
                        },
                    )

                    def retry_runner(*args, **kwargs):
                        self.fail(
                            "retry must not overwrite committed frames"
                        )

                    with self.assertRaises(VideoSegmentError):
                        extract_segment_frames(
                            fake_media_tools(),
                            source,
                            source_root=source_root,
                            output=output,
                            video_id="video-a",
                            segment_id="segment-a",
                            start_ms=0,
                            end_ms=1000,
                            runner=retry_runner,
                        )

    def test_rollback_preserves_foreign_replacement_of_published_frame(self):
        from tools.video_dataset import publication
        from tools.video_dataset.segments import (
            VideoSegmentError,
            extract_segment_frames,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            output = root / "output"
            source_root.mkdir()
            source = source_root / "clip.mp4"
            source.write_bytes(b"fixture")

            def runner(arguments, **options):
                return subprocess.CompletedProcess(
                    args=arguments,
                    returncode=0,
                    stdout=b"jpeg",
                    stderr=b"",
                )

            first = (
                output
                / "frames"
                / "video-a"
                / "segment-a"
                / "first.jpg"
            )
            foreign = root / "foreign.jpg"
            foreign.write_bytes(b"foreign")
            replacement_blocked = False
            rename_count = 0
            real_rename = (
                publication.WindowsArtifactHandle.rename_no_replace
            )

            def adversarial_rename(handle, target_name):
                nonlocal replacement_blocked, rename_count
                rename_count += 1
                result = real_rename(handle, target_name)
                if rename_count == 1:
                    try:
                        os.replace(foreign, first)
                    except OSError:
                        replacement_blocked = True
                if rename_count == 2:
                    raise publication.PublicationError(
                        "simulated collision"
                    )
                return result

            with (
                patch.object(
                    publication.WindowsArtifactHandle,
                    "rename_no_replace",
                    new=adversarial_rename,
                ),
                self.assertRaises(VideoSegmentError) as error,
            ):
                extract_segment_frames(
                    fake_media_tools(),
                    source,
                    source_root=source_root,
                    output=output,
                    video_id="video-a",
                    segment_id="segment-a",
                    start_ms=0,
                    end_ms=1000,
                    runner=runner,
                )

            self.assertEqual(
                "frame extraction failed",
                str(error.exception),
            )
            self.assertTrue(replacement_blocked)
            self.assertEqual(b"foreign", foreign.read_bytes())
            self.assertFalse(first.exists())


if __name__ == "__main__":
    unittest.main()
