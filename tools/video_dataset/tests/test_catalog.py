from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import math
import stat
import subprocess
import tempfile
import time
import unicodedata
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools.video_dataset import catalog
from tools.video_dataset import VIDEO_CATALOG_SCHEMA_VERSION
from tools.video_dataset.catalog import (
    CatalogError,
    DiscoveredVideo,
    _reject_casefold_collisions,
    discover_videos,
)
from tools.video_dataset.contracts import validate_catalog
from tools.video_dataset.tooling import MediaTools, VideoToolError


def create_file(path: Path, content: bytes = b"video") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def set_age(path: Path, *, seconds: float) -> None:
    modified = time.time() - seconds
    os.utime(path, (modified, modified))


def set_mtime(path: Path, *, timestamp: float) -> None:
    os.utime(path, (timestamp, timestamp))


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


class ScandirContext:
    def __init__(self, entries):
        self.entries = entries

    def __enter__(self):
        return iter(self.entries)

    def __exit__(self, exc_type, exc_value, traceback):
        return False


class UnavailableEntry:
    def __init__(self, name: str):
        self.name = name

    def stat(self, *, follow_symlinks: bool):
        raise PermissionError("do not expose this path")


class SnapshotEntry:
    def __init__(self, name: str, file_stat):
        self.name = name
        self._file_stat = file_stat

    def stat(self, *, follow_symlinks: bool):
        return self._file_stat

    def is_symlink(self):
        return False


class FakePosixDirectoryGuard:
    file_descriptor = 10
    scandir_target = 10
    identity = None

    def assert_stable(self):
        return None


class FakePathDirectoryGuard:
    scandir_target = Path("root")
    identity = None

    def assert_stable(self):
        return None


class RecordingReader(io.BytesIO):
    def __init__(self, value: bytes):
        super().__init__(value)
        self.read_sizes: list[int] = []

    def read(self, size: int = -1) -> bytes:
        self.read_sizes.append(size)
        return super().read(size)


class NonLockingSourceGuard:
    def __init__(self, item: DiscoveredVideo):
        self.item = item
        self.identity = item.identity

    def __enter__(self):
        self.assert_stable()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def assert_stable(self):
        if (
            self.identity is None
            or catalog._identity_from_path(self.item.path) != self.identity
        ):
            raise catalog.SourceChangedDuringScan(
                "source file changed during catalog scan"
            )

    def hash_sha256(self):
        with self.item.path.open("rb") as stream:
            return "sha256:" + hashlib.sha256(stream.read()).hexdigest()


class HashChangingSourceGuard(NonLockingSourceGuard):
    def hash_sha256(self):
        raise catalog.SourceChangedDuringScan(
            "source file changed during catalog scan"
        )


class DescriptorSourceGuard(NonLockingSourceGuard):
    def probe_target(self):
        return Path("/proc/self/fd/77"), (77,)


class ChangedDirectoryGuard:
    def __enter__(self):
        raise catalog.SourceChangedDuringScan(
            "directory changed during catalog scan"
        )

    def __exit__(self, exc_type, exc_value, traceback):
        return False


def ffprobe_payload(
    *,
    format_duration: str | None = "12.3456",
    video_duration: str | None = None,
) -> dict[str, object]:
    video_stream: dict[str, object] = {
        "index": 0,
        "codec_type": "video",
        "codec_name": "h264",
        "width": 1920,
        "height": 1080,
        "avg_frame_rate": "30000/1001",
        "disposition": {
            "default": 1,
            "attached_pic": 0,
            "still_image": 0,
        },
    }
    if video_duration is not None:
        video_stream["duration"] = video_duration
    format_data: dict[str, object] = {
        "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
        "format_long_name": "QuickTime / MOV",
        "tags": {
            "title": "Ancient Ruins",
            "date": "2026",
            "comment": "safe note",
            "encoder": "private encoder",
            "location": "D:\\Users\\SECRET",
        },
    }
    if format_duration is not None:
        format_data["duration"] = format_duration
    return {
        "format": format_data,
        "streams": [
            video_stream,
            {
                "index": 1,
                "codec_type": "audio",
                "codec_name": "aac",
                "channels": 2,
                "sample_rate": "48000",
            },
            {
                "index": 2,
                "codec_type": "audio",
                "codec_name": "opus",
                "channels": 6,
                "sample_rate": "96000",
            },
        ],
    }


def fake_media_tools() -> MediaTools:
    return MediaTools(
        ffmpeg=Path("ffmpeg.exe"),
        ffprobe=Path("ffprobe.exe"),
    )


def extended_catalog_fixture() -> dict[str, object]:
    digest = "sha256:" + hashlib.sha256(b"video").hexdigest()
    identity_token = (
        "identity-sha256:"
        + hashlib.sha256(b"fixture-identity").hexdigest()
    )
    relative_path = "clip.mp4"
    video_id = catalog.video_id_for_relative_path(relative_path)
    return {
        "schemaVersion": VIDEO_CATALOG_SCHEMA_VERSION,
        "root": {
            "pathPolicy": "video-root-relative-posix",
            "sourceAccess": "read-only",
        },
        "scanStatus": "complete",
        "scanIssues": [],
        "videos": [
            {
                "videoId": video_id,
                "relativePath": relative_path,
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
        "skipped": [
            {
                "relativePath": "bad.mp4",
                "stage": "probe",
                "reason": "no-video-stream",
                "probe": {
                    "status": "failed",
                    "reason": "no-video-stream",
                },
            }
        ],
        "duplicateContentGroups": [],
        "totals": {
            "discovered": 2,
            "cataloged": 1,
            "skipped": 1,
            "duplicateContentGroups": 0,
        },
    }


class VideoDiscoveryTests(unittest.TestCase):
    def test_discovers_old_mp4_and_skips_m4s_and_recent_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old = create_file(root / "【遗忘之地】《1-上古遗迹》.mp4")
            set_age(old, seconds=600)
            recent = create_file(root / "downloading.mp4")
            set_age(recent, seconds=5)
            create_file(root / "video-part.m4s")

            result = discover_videos(root, stable_age_seconds=60)

        self.assertEqual(
            ["【遗忘之地】《1-上古遗迹》.mp4"],
            [item.path.name for item in result.completed],
        )
        self.assertEqual(
            {"temporary-extension", "recently-modified"},
            {item.reason for item in result.skipped},
        )

    def test_recurses_accepts_case_insensitive_mp4_and_sorts_relative_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = (
                create_file(root / "z-last.MP4"),
                create_file(root / "A-first.mp4"),
                create_file(root / "nested" / "Middle.Mp4"),
            )
            create_file(root / "notes.txt")
            for path in paths:
                set_mtime(path, timestamp=100)

            result = discover_videos(
                root,
                stable_age_seconds=60,
                now=1_000,
            )

        self.assertEqual(
            ["A-first.mp4", "nested/Middle.Mp4", "z-last.MP4"],
            [item.relative_path for item in result.completed],
        )
        self.assertEqual(
            ["unsupported-extension"],
            [item.reason for item in result.skipped],
        )

    def test_future_mtime_is_recent_and_unstable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            future = create_file(root / "future.mp4")
            set_mtime(future, timestamp=2_000)

            result = discover_videos(
                root,
                stable_age_seconds=0,
                now=1_000,
            )

        self.assertEqual((), result.completed)
        self.assertEqual("recently-modified", result.skipped[0].reason)

    def test_rejects_invalid_stable_age_and_now_values(self):
        invalid_values = (
            True,
            False,
            -1,
            math.nan,
            math.inf,
            -math.inf,
            "60",
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for value in invalid_values:
                with self.subTest(stable_age=value):
                    with self.assertRaises(CatalogError):
                        discover_videos(root, stable_age_seconds=value)
            for value in invalid_values:
                with self.subTest(now=value):
                    with self.assertRaises(CatalogError):
                        discover_videos(root, now=value)

    def test_rejects_extreme_time_values_before_nanosecond_conversion(self):
        huge_integer = int("9" * 4_000)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for field, value in (
                ("stable_age_seconds", huge_integer),
                ("now", huge_integer),
                ("stable_age_seconds", 1e100),
                ("now", 1e100),
            ):
                with self.subTest(field=field):
                    kwargs = {field: value}
                    with self.assertRaises(CatalogError):
                        discover_videos(root, **kwargs)

    def test_rejects_missing_and_non_directory_roots_without_echoing_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            missing = root / "SECRET-missing"
            ordinary_file = create_file(root / "SECRET-file")
            for invalid_root in (missing, ordinary_file):
                with self.subTest(root=invalid_root.name):
                    with self.assertRaises(CatalogError) as error:
                        discover_videos(invalid_root)
                    self.assertNotIn(str(root), str(error.exception))
                    self.assertNotIn("SECRET", str(error.exception))

    def test_file_stat_failure_becomes_safe_per_file_skip(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch(
                "tools.video_dataset.catalog.os.scandir",
                return_value=ScandirContext(
                    [UnavailableEntry("SECRET-gone.mp4")]
                ),
            ):
                result = discover_videos(
                    root,
                    stable_age_seconds=0,
                    now=1_000,
                )

        self.assertEqual((), result.completed)
        self.assertEqual("file-unavailable", result.skipped[0].reason)
        self.assertEqual(
            "source file could not be inspected",
            result.skipped[0].error,
        )

    def test_discovery_projection_is_json_safe_and_omits_absolute_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = create_file(root / "nested" / "clip.mp4")
            set_mtime(source, timestamp=100)

            result = discover_videos(
                root,
                stable_age_seconds=0,
                now=1_000,
            )
            projection = result.to_json()

        serialized = str(projection)
        self.assertNotIn(str(root), serialized)
        self.assertEqual(
            "nested/clip.mp4",
            projection["completed"][0]["relativePath"],
        )

    def test_casefold_path_collision_fails_closed(self):
        first = DiscoveredVideo(
            path=Path("A.mp4"),
            relative_path="A.mp4",
            byte_size=1,
            mtime_ns=1,
        )
        second = DiscoveredVideo(
            path=Path("a.MP4"),
            relative_path="a.MP4",
            byte_size=1,
            mtime_ns=1,
        )

        with self.assertRaises(CatalogError):
            _reject_casefold_collisions([first, second])

    def test_nfc_canonicalizes_collision_sort_and_id_but_preserves_raw_path(self):
        composed = "é.mp4"
        decomposed = unicodedata.normalize("NFD", composed)
        expected = (
            "video-"
            + hashlib.sha256(
                composed.casefold().encode("utf-8")
            ).hexdigest()[:16]
        )

        self.assertEqual(
            expected,
            catalog.video_id_for_relative_path(decomposed),
        )
        with self.assertRaises(CatalogError):
            _reject_casefold_collisions([composed, decomposed])

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = create_file(root / decomposed)
            set_mtime(source, timestamp=100)

            result = discover_videos(
                root,
                stable_age_seconds=0,
                now=1_000,
            )
            reopened_content = (
                root / result.completed[0].relative_path
            ).read_bytes()

        self.assertEqual(
            decomposed,
            result.completed[0].relative_path,
        )
        self.assertEqual(source, result.completed[0].path)
        self.assertEqual(b"video", reopened_content)

    def test_casefold_collision_includes_recent_mp4_before_stability_filter(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stable = create_file(root / "ß.mp4")
            recent = create_file(root / "ss.mp4")
            create_file(root / "SS.m4s")
            create_file(root / "SS.txt")
            set_mtime(stable, timestamp=100)
            set_mtime(recent, timestamp=995)

            with self.assertRaises(CatalogError) as error:
                discover_videos(
                    root,
                    stable_age_seconds=60,
                    now=1_000,
                )

        self.assertEqual(
            "video paths collide under Unicode case-insensitive matching",
            str(error.exception),
        )

    def test_casefold_collision_includes_mp4_identity_scan_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            unavailable = create_file(root / "ß.mp4")
            other = create_file(root / "ss.mp4")
            set_mtime(unavailable, timestamp=100)
            set_mtime(other, timestamp=100)
            original_identity = catalog._identity_from_path

            def identity(path, *, directory=False):
                if not directory and Path(path).name == "ß.mp4":
                    raise OSError("simulated identity failure")
                return original_identity(path, directory=directory)

            with (
                patch(
                    "tools.video_dataset.catalog._identity_from_path",
                    side_effect=identity,
                ),
                self.assertRaises(CatalogError),
            ):
                discover_videos(
                    root,
                    stable_age_seconds=0,
                    now=1_000,
                )

    def test_lone_surrogate_mp4_is_safely_skipped_before_identity(self):
        lone_surrogate = "\ud800.mp4"
        snapshot_stat = SimpleNamespace(
            st_dev=1,
            st_ino=111,
            st_size=5,
            st_mtime_ns=100,
            st_mode=stat.S_IFREG,
        )
        completed = []
        skipped = []
        with (
            patch(
                "tools.video_dataset.catalog.os.scandir",
                return_value=ScandirContext(
                    [SnapshotEntry(lone_surrogate, snapshot_stat)]
                ),
            ),
            patch(
                "tools.video_dataset.catalog._identity_from_path",
                side_effect=AssertionError(
                    "unsupported path must not be reopened"
                ),
            ),
        ):
            catalog._scan_directory(
                Path("root"),
                Path("root"),
                "",
                directory_guard=FakePathDirectoryGuard(),
                directory_guard_factory=catalog.open_directory_guard,
                directory_lifecycle_hook=None,
                mp4_candidates=completed,
                mp4_relative_paths=[],
                skipped=skipped,
            )

        self.assertEqual([], completed)
        self.assertEqual(
            ["unsupported-path-encoding"],
            [item.reason for item in skipped],
        )
        projection = skipped[0].to_json()
        self.assertNotIn("relativePath", projection)
        self.assertRegex(
            projection["pathToken"],
            r"path-sha256:[0-9a-f]{64}\Z",
        )
        json.dumps(projection, ensure_ascii=False).encode("utf-8")

    @unittest.skipIf(os.name == "nt", "surrogateescape filename is POSIX")
    def test_posix_surrogateescape_filename_isolated_from_normal_video(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw_root = os.fsencode(root)
            bad_name = b"\xff.mp4"
            file_descriptor = os.open(
                os.path.join(raw_root, bad_name),
                os.O_WRONLY | os.O_CREAT,
                0o600,
            )
            os.write(file_descriptor, b"bad")
            os.close(file_descriptor)
            decoded_bad_name = os.fsdecode(bad_name)
            legacy_digest = hashlib.sha256(
                decoded_bad_name.encode(
                    "utf-8",
                    errors="surrogatepass",
                )
            ).hexdigest()[:16]
            good_name = f"unsupported-path-{legacy_digest}.mp4"
            good = create_file(root / good_name)
            set_mtime(good, timestamp=100)

            with patch(
                "tools.video_dataset.catalog.probe_video_metadata",
                return_value=catalog.parse_ffprobe_metadata(
                    ffprobe_payload()
                ),
            ):
                document = catalog.build_video_catalog(
                    root,
                    fake_media_tools(),
                    stable_age_seconds=0,
                    now=1_000,
                )

        self.assertEqual(
            [good_name],
            [item["relativePath"] for item in document["videos"]],
        )
        self.assertEqual(
            ["unsupported-path-encoding"],
            [item["reason"] for item in document["skipped"]],
        )
        self.assertNotIn("relativePath", document["skipped"][0])
        self.assertRegex(
            document["skipped"][0]["pathToken"],
            r"path-sha256:[0-9a-f]{64}\Z",
        )

    def test_recent_and_temporary_files_are_not_opened(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recent = create_file(root / "recent.mp4")
            temporary = create_file(root / "partial.m4s")
            set_mtime(recent, timestamp=995)
            set_mtime(temporary, timestamp=100)

            with patch.object(
                Path,
                "open",
                side_effect=AssertionError("source contents were read"),
            ):
                result = discover_videos(
                    root,
                    stable_age_seconds=60,
                    now=1_000,
                )

        self.assertEqual((), result.completed)
        self.assertEqual(
            {"recently-modified", "temporary-extension"},
            {item.reason for item in result.skipped},
        )

    def test_directory_identity_change_is_partial_and_not_traversed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            nested = root / "nested"
            source = create_file(nested / "outside.mp4")
            set_mtime(source, timestamp=100)
            hook_calls: list[str] = []

            def guard_factory(path):
                if path.name == "nested":
                    return ChangedDirectoryGuard()
                return catalog.open_directory_guard(path)

            def lifecycle_hook(stage, path):
                hook_calls.append(f"{stage}:{path.name}")

            result = discover_videos(
                root,
                stable_age_seconds=0,
                now=1_000,
                directory_guard_factory=guard_factory,
                directory_lifecycle_hook=lifecycle_hook,
            )

        self.assertEqual((), result.completed)
        self.assertEqual(
            ["directory-changed-during-scan"],
            [item.reason for item in result.skipped],
        )
        self.assertIn("before-directory:nested", hook_calls)

    @unittest.skipUnless(os.name == "nt", "Windows directory share mode")
    def test_windows_directory_guard_blocks_root_rename_and_swap(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            root = workspace / "root"
            external = workspace / "external"
            root.mkdir()
            external.mkdir()
            create_file(root / "inside.txt", b"inside")
            create_file(external / "outside.txt", b"outside")
            moved = workspace / "moved"

            with catalog.open_directory_guard(root) as guard:
                with self.assertRaises(OSError):
                    os.rename(root, moved)
                with self.assertRaises(OSError):
                    os.replace(external, root)
                self.assertEqual(
                    ["inside.txt"],
                    sorted(
                        entry.name
                        for entry in os.scandir(guard.scandir_target)
                    ),
                )
                guard.assert_stable()

            os.rename(root, moved)
            self.assertTrue((moved / "inside.txt").is_file())

    def test_posix_child_openat_identity_rebind_is_skipped(self):
        snapshot_stat = SimpleNamespace(
            st_dev=1,
            st_ino=111,
            st_size=0,
            st_mtime_ns=100,
            st_mode=stat.S_IFDIR,
        )
        rebound_stat = SimpleNamespace(
            st_dev=1,
            st_ino=222,
            st_size=0,
            st_mtime_ns=100,
            st_mode=stat.S_IFDIR,
        )
        skipped = []
        with (
            patch.object(
                catalog.os,
                "O_NOFOLLOW",
                0x20000,
                create=True,
            ),
            patch.object(
                catalog.os,
                "O_DIRECTORY",
                0x10000,
                create=True,
            ),
            patch(
                "tools.video_dataset.catalog.os.scandir",
                return_value=ScandirContext(
                    [SnapshotEntry("nested", snapshot_stat)]
                ),
            ),
            patch(
                "tools.video_dataset.catalog.os.stat",
                return_value=snapshot_stat,
            ) as relative_stat,
            patch(
                "tools.video_dataset.catalog.os.open",
                return_value=77,
            ) as relative_open,
            patch(
                "tools.video_dataset.catalog.os.fstat",
                return_value=rebound_stat,
            ),
            patch("tools.video_dataset.catalog.os.close"),
            patch(
                "tools.video_dataset.catalog._identity_from_path",
                side_effect=AssertionError(
                    "POSIX child must not reopen by path"
                ),
            ),
        ):
            catalog._scan_directory(
                Path("root"),
                Path("root"),
                "",
                directory_guard=FakePosixDirectoryGuard(),
                directory_guard_factory=catalog.open_directory_guard,
                directory_lifecycle_hook=None,
                mp4_candidates=[],
                mp4_relative_paths=[],
                skipped=skipped,
            )

        self.assertEqual(
            ["directory-changed-during-scan"],
            [item.reason for item in skipped],
        )
        relative_stat.assert_called_with(
            "nested",
            dir_fd=10,
            follow_symlinks=False,
        )
        self.assertEqual("nested", relative_open.call_args.args[0])
        self.assertEqual(10, relative_open.call_args.kwargs["dir_fd"])

    def test_posix_regular_rebind_skips_one_file_and_continues(self):
        first_snapshot = SimpleNamespace(
            st_dev=1,
            st_ino=111,
            st_size=5,
            st_mtime_ns=100,
            st_mode=stat.S_IFREG,
        )
        first_rebound = SimpleNamespace(
            st_dev=1,
            st_ino=222,
            st_size=5,
            st_mtime_ns=100,
            st_mode=stat.S_IFREG,
        )
        second_snapshot = SimpleNamespace(
            st_dev=1,
            st_ino=333,
            st_size=5,
            st_mtime_ns=100,
            st_mode=stat.S_IFREG,
        )
        completed = []
        skipped = []

        def relative_stat(name, *, dir_fd, follow_symlinks):
            return {
                "a.mp4": first_snapshot,
                "b.mp4": second_snapshot,
            }[name]

        def relative_open(name, flags, *, dir_fd):
            return {"a.mp4": 77, "b.mp4": 88}[name]

        def opened_stat(file_descriptor):
            return {
                77: first_rebound,
                88: second_snapshot,
            }[file_descriptor]

        with (
            patch.object(
                catalog.os,
                "O_NOFOLLOW",
                0x20000,
                create=True,
            ),
            patch(
                "tools.video_dataset.catalog.os.scandir",
                return_value=ScandirContext(
                    [
                        SnapshotEntry("a.mp4", first_snapshot),
                        SnapshotEntry("b.mp4", second_snapshot),
                    ]
                ),
            ),
            patch(
                "tools.video_dataset.catalog.os.stat",
                side_effect=relative_stat,
            ),
            patch(
                "tools.video_dataset.catalog.os.open",
                side_effect=relative_open,
            ),
            patch(
                "tools.video_dataset.catalog.os.fstat",
                side_effect=opened_stat,
            ),
            patch("tools.video_dataset.catalog.os.close"),
        ):
            catalog._scan_directory(
                Path("root"),
                Path("root"),
                "",
                directory_guard=FakePosixDirectoryGuard(),
                directory_guard_factory=catalog.open_directory_guard,
                directory_lifecycle_hook=None,
                mp4_candidates=completed,
                mp4_relative_paths=[],
                skipped=skipped,
            )

        self.assertEqual(
            ["b.mp4"],
            [item.relative_path for item in completed],
        )
        self.assertEqual(
            [("a.mp4", "discovery", "changed-during-scan")],
            [
                (item.relative_path, item.stage, item.reason)
                for item in skipped
            ],
        )

    @unittest.skipUnless(os.name == "nt", "Windows junction contract")
    def test_windows_root_junction_is_rejected_before_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            external = workspace / "external"
            junction = workspace / "root-junction"
            external.mkdir()
            outside = create_file(external / "outside.mp4")
            set_mtime(outside, timestamp=100)
            if not create_windows_junction(junction, external):
                self.skipTest("Windows junction creation is unavailable")
            try:
                with self.assertRaises(CatalogError):
                    discover_videos(
                        junction,
                        stable_age_seconds=0,
                        now=1_000,
                    )
            finally:
                if junction.exists():
                    os.rmdir(junction)

    @unittest.skipUnless(os.name == "nt", "Windows ancestor junction")
    def test_windows_root_beneath_ancestor_junction_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            external = workspace / "external"
            actual_root = external / "actual-root"
            junction = workspace / "ancestor-junction"
            actual_root.mkdir(parents=True)
            outside = create_file(actual_root / "outside.mp4")
            set_mtime(outside, timestamp=100)
            if not create_windows_junction(junction, external):
                self.skipTest("Windows junction creation is unavailable")
            nominal_root = junction / "actual-root"
            try:
                with self.assertRaises(CatalogError):
                    discover_videos(
                        nominal_root,
                        stable_age_seconds=0,
                        now=1_000,
                    )
            finally:
                if junction.exists():
                    os.rmdir(junction)

    @unittest.skipUnless(os.name == "nt", "Windows ancestor handle chain")
    def test_windows_directory_guard_chain_blocks_ancestor_swap(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            ancestor = workspace / "ancestor"
            root = ancestor / "root"
            replacement = workspace / "replacement"
            root.mkdir(parents=True)
            replacement.mkdir()
            create_file(root / "inside.txt")
            create_file(replacement / "outside.txt")
            moved = workspace / "moved"

            with catalog.open_directory_guard_chain(root) as chain:
                with self.assertRaises(OSError):
                    os.rename(ancestor, moved)
                with self.assertRaises(OSError):
                    os.replace(replacement, ancestor)
                chain.assert_stable()

            os.rename(ancestor, moved)
            self.assertTrue((moved / "root" / "inside.txt").is_file())

    @unittest.skipUnless(os.name == "nt", "Windows ancestor identity")
    def test_windows_guard_chain_ignores_sibling_changes_in_shared_ancestor(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            ancestor = workspace / "ancestor"
            root = ancestor / "root"
            root.mkdir(parents=True)

            with catalog.open_directory_guard_chain(root) as chain:
                for index in range(100):
                    sibling = ancestor / f"sibling-{index}"
                    sibling.mkdir()
                    sibling.rmdir()
                    chain.assert_stable()

class VideoIdentityAndHashTests(unittest.TestCase):
    def test_video_id_uses_casefolded_posix_relative_path(self):
        relative_path = "章节/【遗忘之地】《1-上古遗迹》.MP4"
        expected = (
            "video-"
            + hashlib.sha256(
                relative_path.casefold().encode("utf-8")
            ).hexdigest()[:16]
        )

        self.assertEqual(
            expected,
            catalog.video_id_for_relative_path(relative_path),
        )

    def test_video_id_rejects_absolute_backslash_and_parent_paths(self):
        for value in (
            "",
            "/absolute.mp4",
            "C:/absolute.mp4",
            "nested\\clip.mp4",
            "../outside.mp4",
            "nested/../outside.mp4",
            True,
        ):
            with self.subTest(value=value):
                with self.assertRaises(CatalogError):
                    catalog.video_id_for_relative_path(value)

    def test_stream_sha256_reads_in_bounded_chunks(self):
        reader = RecordingReader(b"abcdefghij")

        digest = catalog._stream_sha256(reader, chunk_size=4)

        self.assertEqual(hashlib.sha256(b"abcdefghij").hexdigest(), digest)
        self.assertEqual([4, 4, 4, 4], reader.read_sizes)

    def test_hash_rejects_file_changed_before_hashing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = create_file(Path(directory) / "clip.mp4", b"before")
            before = path.stat()
            item = DiscoveredVideo(
                path=path,
                relative_path="clip.mp4",
                byte_size=before.st_size,
                mtime_ns=before.st_mtime_ns,
            )
            path.write_bytes(b"changed-size")

            with self.assertRaises(catalog.SourceChangedDuringScan):
                catalog.hash_discovered_video(item)

    def test_hash_rejects_file_changed_during_hashing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = create_file(root / "clip.mp4", b"before")
            set_mtime(path, timestamp=100)
            item = discover_videos(
                root,
                stable_age_seconds=0,
                now=1_000,
            ).completed[0]
            with patch(
                "tools.video_dataset.catalog.open_source_guard",
                return_value=HashChangingSourceGuard(item),
            ):
                with self.assertRaises(catalog.SourceChangedDuringScan):
                    catalog.hash_discovered_video(item)

    def test_hash_reports_file_disappearance_without_path_leak(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = create_file(root / "SECRET-clip.mp4")
            file_stat = path.stat()
            item = DiscoveredVideo(
                path=path,
                relative_path="SECRET-clip.mp4",
                byte_size=file_stat.st_size,
                mtime_ns=file_stat.st_mtime_ns,
            )
            path.unlink()

            with self.assertRaises(catalog.SourceUnavailable) as error:
                catalog.hash_discovered_video(item)

        self.assertNotIn(str(root), str(error.exception))

    def test_same_size_and_mtime_replacement_is_rejected_by_file_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = create_file(root / "clip.mp4", b"AAAA")
            set_mtime(source, timestamp=100)
            item = discover_videos(
                root,
                stable_age_seconds=0,
                now=1_000,
            ).completed[0]
            replacement = create_file(root / "replacement.tmp", b"BBBB")
            os.utime(
                replacement,
                ns=(item.mtime_ns, item.mtime_ns),
            )
            os.replace(replacement, source)
            replaced_stat = source.stat()
            self.assertEqual(item.byte_size, replaced_stat.st_size)
            self.assertEqual(item.mtime_ns, replaced_stat.st_mtime_ns)

            with self.assertRaises(catalog.SourceChangedDuringScan):
                catalog.hash_discovered_video(item)

    @unittest.skipUnless(os.name == "nt", "Windows share-mode contract")
    def test_windows_source_guard_allows_read_and_blocks_write_and_rename(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = create_file(root / "clip.mp4", b"video")
            set_mtime(source, timestamp=100)
            item = discover_videos(
                root,
                stable_age_seconds=0,
                now=1_000,
            ).completed[0]

            with catalog.open_source_guard(item):
                with source.open("rb") as reader:
                    self.assertEqual(b"video", reader.read())
                with self.assertRaises(OSError):
                    source.open("r+b")
                with self.assertRaises(OSError):
                    os.replace(source, root / "renamed.mp4")

    def test_source_guard_exposes_platform_safe_probe_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = create_file(root / "clip.mp4", b"video")
            set_mtime(source, timestamp=100)
            item = discover_videos(
                root,
                stable_age_seconds=0,
                now=1_000,
            ).completed[0]

            with catalog.open_source_guard(item) as guard:
                target, pass_fds = guard.probe_target()
                if os.name == "nt":
                    self.assertEqual(source, target)
                    self.assertEqual((), pass_fds)
                else:
                    self.assertEqual(
                        (guard.file_descriptor,),
                        pass_fds,
                    )
                    self.assertIn(
                        str(target.parent),
                        {"/proc/self/fd", "/dev/fd"},
                    )
                    self.assertEqual(
                        b"video",
                        Path(target).read_bytes(),
                    )

    def test_build_passes_guard_probe_descriptor_to_probe(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = create_file(root / "clip.mp4")
            set_mtime(source, timestamp=100)

            with patch(
                "tools.video_dataset.catalog.probe_video_metadata",
                return_value=catalog.parse_ffprobe_metadata(
                    ffprobe_payload()
                ),
            ) as probe:
                catalog.build_video_catalog(
                    root,
                    fake_media_tools(),
                    stable_age_seconds=0,
                    now=1_000,
                    source_guard_factory=DescriptorSourceGuard,
                )

        probe.assert_called_once()
        probe_item, probe_tools = probe.call_args.args
        self.assertEqual(Path("/proc/self/fd/77"), probe_item.path)
        self.assertEqual(fake_media_tools(), probe_tools)
        self.assertEqual((77,), probe.call_args.kwargs["pass_fds"])


class FfprobeMetadataTests(unittest.TestCase):
    def test_ffprobe_uses_exact_safe_argument_vector(self):
        with tempfile.TemporaryDirectory() as directory:
            source = create_file(Path(directory) / "clip.mp4")
            file_stat = source.stat()
            item = DiscoveredVideo(
                path=source,
                relative_path="clip.mp4",
                byte_size=file_stat.st_size,
                mtime_ns=file_stat.st_mtime_ns,
            )
            completed = subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout=json.dumps(ffprobe_payload()).encode("utf-8"),
                stderr=b"",
            )
            with patch(
                "tools.video_dataset.catalog.run_media_command_limited",
                return_value=completed,
            ) as runner:
                metadata = catalog.probe_video_metadata(
                    item,
                    fake_media_tools(),
                )

        runner.assert_called_once_with(
            [
                "ffprobe.exe",
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(source),
            ],
            stdout_limit=catalog.FFPROBE_STDOUT_LIMIT_BYTES,
            stderr_limit=catalog.FFPROBE_STDERR_LIMIT_BYTES,
            secret_values=(str(source),),
        )
        self.assertEqual(12_346, metadata["durationMs"])

    def test_parses_fraction_audio_codecs_container_and_allowlisted_tags(self):
        payload = ffprobe_payload()
        payload["streams"][1]["tags"] = {
            "language": "English",
            "title": "Narration",
        }
        metadata = catalog.parse_ffprobe_metadata(payload)

        self.assertEqual(12_346, metadata["durationMs"])
        self.assertEqual(0, metadata["selectedVideoStreamIndex"])
        self.assertEqual(1920, metadata["width"])
        self.assertEqual(1080, metadata["height"])
        self.assertEqual(
            {"numerator": 30_000, "denominator": 1_001},
            metadata["frameRate"],
        )
        self.assertEqual("h264", metadata["videoCodec"])
        self.assertEqual("aac", metadata["audioCodec"])
        self.assertEqual(
            [
                {
                    "codec": "aac",
                    "channels": 2,
                    "sampleRateHz": 48_000,
                    "language": "English",
                },
                {
                    "codec": "opus",
                    "channels": 6,
                    "sampleRateHz": 96_000,
                },
            ],
            metadata["audioStreams"],
        )
        self.assertEqual(
            {
                "formatName": "mov,mp4,m4a,3gp,3g2,mj2",
                "formatLongName": "QuickTime / MOV",
                "tags": {},
            },
            metadata["container"],
        )

    def test_selects_default_playable_video_over_attached_picture(self):
        payload = ffprobe_payload()
        main_video = payload["streams"][0]
        main_video["index"] = 4
        main_video["width"] = 1280
        main_video["height"] = 720
        cover = {
            "index": 1,
            "codec_type": "video",
            "codec_name": "mjpeg",
            "width": 3000,
            "height": 3000,
            "avg_frame_rate": "0/0",
            "disposition": {
                "default": 1,
                "attached_pic": 1,
                "still_image": 0,
            },
        }
        fallback_video = copy.deepcopy(main_video)
        fallback_video["index"] = 3
        fallback_video["width"] = 3840
        fallback_video["height"] = 2160
        fallback_video["disposition"]["default"] = 0
        payload["streams"][1]["index"] = 5
        payload["streams"][2]["index"] = 6
        payload["streams"] = [
            cover,
            fallback_video,
            main_video,
            *payload["streams"][1:],
        ]

        metadata = catalog.parse_ffprobe_metadata(payload)

        self.assertEqual(4, metadata["selectedVideoStreamIndex"])
        self.assertEqual(1280, metadata["width"])
        self.assertEqual(720, metadata["height"])
        self.assertEqual("h264", metadata["videoCodec"])

    def test_invalid_non_default_video_does_not_reject_valid_default(self):
        payload = ffprobe_payload()
        invalid_secondary = {
            "index": 3,
            "codec_type": "video",
            "codec_name": "hevc",
            "width": 3840,
            "height": 2160,
            "avg_frame_rate": "0/0",
            "disposition": {
                "default": 0,
                "attached_pic": 0,
                "still_image": 0,
            },
        }
        payload["streams"].insert(1, invalid_secondary)

        metadata = catalog.parse_ffprobe_metadata(payload)

        self.assertEqual(0, metadata["selectedVideoStreamIndex"])
        self.assertEqual("h264", metadata["videoCodec"])

    def test_duplicate_stream_indexes_fail_even_with_valid_default(self):
        for duplicate_kind in ("video", "audio"):
            with self.subTest(kind=duplicate_kind):
                payload = ffprobe_payload()
                if duplicate_kind == "video":
                    duplicate = copy.deepcopy(payload["streams"][0])
                    duplicate["disposition"]["default"] = 0
                    payload["streams"].append(duplicate)
                else:
                    payload["streams"][1]["index"] = 0

                with self.assertRaises(catalog.ProbeFailure) as error:
                    catalog.parse_ffprobe_metadata(payload)

                self.assertEqual(
                    "invalid-video-metadata",
                    error.exception.reason,
                )

    def test_public_projection_drops_free_text_and_private_machine_values(self):
        payload = ffprobe_payload()
        payload["format"]["tags"] = {
            "title": "TOP_SECRET",
            "comment": "free text",
            "creation_time": "2026-01-01T00:00:00Z?query=private",
        }
        payload["streams"][1]["tags"] = {
            "language": "en-US",
            "title": "TOP_SECRET audio",
        }
        payload["streams"][2]["tags"] = {
            "language": "www.private",
            "title": "query=private",
        }

        metadata = catalog.parse_ffprobe_metadata(payload)

        self.assertEqual({}, metadata["container"]["tags"])
        self.assertEqual("en-US", metadata["audioStreams"][0]["language"])
        self.assertNotIn("title", metadata["audioStreams"][0])
        self.assertNotIn("language", metadata["audioStreams"][1])
        serialized = json.dumps(metadata, ensure_ascii=False)
        for private_text in (
            "TOP_SECRET",
            "free text",
            "www.private",
            "query=private",
        ):
            self.assertNotIn(private_text, serialized)

    def test_rejects_unsafe_codec_and_format_tokens(self):
        cases = (
            (
                "video-codec-drive-path",
                lambda payload: payload["streams"][0].update(
                    {"codec_name": "D:\\SECRET-root\\private.mp4"}
                ),
            ),
            (
                "audio-codec-unc-path",
                lambda payload: payload["streams"][1].update(
                    {"codec_name": "\\\\server\\share\\private"}
                ),
            ),
            (
                "format-url",
                lambda payload: payload["format"].update(
                    {"format_name": "https://evil.invalid/video"}
                ),
            ),
            (
                "codec-control",
                lambda payload: payload["streams"][0].update(
                    {"codec_name": "h264\nSECRET"}
                ),
            ),
            (
                "codec-too-long",
                lambda payload: payload["streams"][0].update(
                    {"codec_name": "a" * 129}
                ),
            ),
        )
        for name, mutate in cases:
            with self.subTest(case=name):
                payload = ffprobe_payload()
                mutate(payload)

                with self.assertRaises(catalog.ProbeFailure) as error:
                    catalog.parse_ffprobe_metadata(payload)

                self.assertEqual(
                    "invalid-video-metadata",
                    error.exception.reason,
                )

    def test_drops_unsafe_human_metadata_text(self):
        payload = ffprobe_payload()
        payload["format"]["format_long_name"] = (
            "D:\\SECRET-root\\private.mp4"
        )
        payload["format"]["tags"] = {
            "title": "https://evil.invalid/private",
            "date": "2026\nSECRET",
            "comment": "x" * 1_001,
        }
        payload["streams"][1]["tags"] = {
            "language": "https://evil.invalid/language",
            "title": "\\\\server\\share\\private.mp4",
        }

        metadata = catalog.parse_ffprobe_metadata(payload)

        self.assertEqual(
            {
                "formatName": "mov,mp4,m4a,3gp,3g2,mj2",
                "tags": {},
            },
            metadata["container"],
        )
        self.assertEqual(
            {
                "codec": "aac",
                "channels": 2,
                "sampleRateHz": 48_000,
            },
            metadata["audioStreams"][0],
        )
        serialized = json.dumps(metadata, ensure_ascii=False)
        for secret in (
            "SECRET-root",
            "evil.invalid",
            "server",
            "SECRET",
        ):
            self.assertNotIn(secret, serialized)

    def test_drops_posix_absolute_and_tilde_human_metadata_paths(self):
        payload = ffprobe_payload()
        payload["format"]["format_long_name"] = (
            "container cache /var/lib/SECRET/private.mp4"
        )
        payload["format"]["tags"] = {
            "title": "/opt/SECRET/title.txt",
            "date": "~/SECRET/date.txt",
            "comment": "notes at /srv/SECRET/comment.txt",
        }
        payload["streams"][1]["tags"] = {
            "language": "/tmp/SECRET/language.txt",
            "title": "voice at /mnt/SECRET/audio.txt",
        }

        metadata = catalog.parse_ffprobe_metadata(payload)

        self.assertEqual(
            {
                "formatName": "mov,mp4,m4a,3gp,3g2,mj2",
                "tags": {},
            },
            metadata["container"],
        )
        self.assertEqual(
            {
                "codec": "aac",
                "channels": 2,
                "sampleRateHz": 48_000,
            },
            metadata["audioStreams"][0],
        )
        self.assertNotIn(
            "SECRET",
            json.dumps(metadata, ensure_ascii=False),
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = create_file(root / "clip.mp4")
            set_mtime(source, timestamp=100)
            completed = subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout=json.dumps(payload).encode("utf-8"),
                stderr=b"",
            )
            with patch(
                "tools.video_dataset.catalog.run_media_command_limited",
                return_value=completed,
            ):
                document = catalog.build_video_catalog(
                    root,
                    fake_media_tools(),
                    stable_age_seconds=0,
                    now=1_000,
                )

        self.assertNotIn(
            "SECRET",
            json.dumps(document, ensure_ascii=False),
        )

    def test_drops_ordinary_free_text_but_keeps_safe_machine_language(self):
        payload = ffprobe_payload()
        payload["format"]["format_long_name"] = "QuickTime / MOV"
        payload["format"]["tags"] = {
            "title": "剧情/对白",
            "comment": "audio/video reference",
        }
        payload["streams"][1]["tags"] = {
            "language": "zh-Hans",
            "title": "Dialogue/Voice",
        }

        metadata = catalog.parse_ffprobe_metadata(payload)

        self.assertEqual(
            "QuickTime / MOV",
            metadata["container"]["formatLongName"],
        )
        self.assertEqual({}, metadata["container"]["tags"])
        self.assertEqual(
            "zh-Hans",
            metadata["audioStreams"][0]["language"],
        )
        self.assertNotIn("title", metadata["audioStreams"][0])

    def test_uses_video_stream_duration_when_format_duration_is_missing(self):
        metadata = catalog.parse_ffprobe_metadata(
            ffprobe_payload(
                format_duration=None,
                video_duration="3.5",
            )
        )

        self.assertEqual(3_500, metadata["durationMs"])

    def test_no_audio_stream_is_valid(self):
        payload = ffprobe_payload()
        payload["streams"] = [
            stream
            for stream in payload["streams"]
            if stream["codec_type"] != "audio"
        ]

        metadata = catalog.parse_ffprobe_metadata(payload)

        self.assertIsNone(metadata["audioCodec"])
        self.assertEqual([], metadata["audioStreams"])

    def test_rejects_corrupt_json_without_exposing_payload(self):
        secret = "SUPER_SECRET_PAYLOAD"
        completed = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=("{not-json " + secret).encode("utf-8"),
            stderr=b"",
        )
        item = DiscoveredVideo(
            path=Path("clip.mp4"),
            relative_path="clip.mp4",
            byte_size=1,
            mtime_ns=1,
        )
        with patch(
            "tools.video_dataset.catalog.run_media_command_limited",
            return_value=completed,
        ):
            with self.assertRaises(catalog.ProbeFailure) as error:
                catalog.probe_video_metadata(item, fake_media_tools())

        self.assertEqual("invalid-ffprobe-json", error.exception.reason)
        self.assertNotIn(secret, str(error.exception))

    def test_rejects_missing_video_stream_invalid_dimensions_and_frame_rate(self):
        no_video = ffprobe_payload()
        no_video["streams"] = [
            stream
            for stream in no_video["streams"]
            if stream["codec_type"] != "video"
        ]
        with self.assertRaises(catalog.ProbeFailure) as no_video_error:
            catalog.parse_ffprobe_metadata(no_video)
        self.assertEqual("no-video-stream", no_video_error.exception.reason)

        invalid_cases = (
            ("width", 0),
            ("height", -1),
            ("avg_frame_rate", "0/0"),
            ("avg_frame_rate", "NaN"),
            ("avg_frame_rate", "inf"),
            ("avg_frame_rate", "not-a-rate"),
        )
        for field, value in invalid_cases:
            with self.subTest(field=field, value=value):
                payload = ffprobe_payload()
                payload["streams"][0][field] = value
                with self.assertRaises(catalog.ProbeFailure) as error:
                    catalog.parse_ffprobe_metadata(payload)
                self.assertEqual(
                    "invalid-video-metadata",
                    error.exception.reason,
                )

    def test_rejects_unreasonably_large_duration_as_metadata_failure(self):
        payload = ffprobe_payload(format_duration="1e1000000")

        with self.assertRaises(catalog.ProbeFailure) as error:
            catalog.parse_ffprobe_metadata(payload)

        self.assertEqual(
            "invalid-video-metadata",
            error.exception.reason,
        )

    def test_rejects_numeric_and_json_resource_limits(self):
        def width_too_large(payload):
            payload["streams"][0]["width"] = 65_536

        def height_too_large(payload):
            payload["streams"][0]["height"] = 65_536

        def channels_too_large(payload):
            payload["streams"][1]["channels"] = 65

        def sample_rate_too_large(payload):
            payload["streams"][1]["sample_rate"] = "768001"

        def exponent_frame_rate(payload):
            payload["streams"][0]["avg_frame_rate"] = "1e2"

        def excessive_frame_rate(payload):
            payload["streams"][0]["avg_frame_rate"] = "1001/1"

        def huge_integer_text(payload):
            payload["streams"][0]["width"] = "9" * 4_000

        def huge_duration_exponent(payload):
            payload["format"]["duration"] = "1e10000"

        def too_many_streams(payload):
            audio = copy.deepcopy(payload["streams"][1])
            payload["streams"] = [payload["streams"][0]] + [
                copy.deepcopy(audio) for _ in range(256)
            ]

        def too_many_tags(payload):
            payload["format"]["tags"] = {
                f"field-{index}": "value"
                for index in range(257)
            }

        def oversized_unknown_string(payload):
            payload["streams"][0]["unknown"] = "x" * 4_097

        cases = (
            ("width", width_too_large),
            ("height", height_too_large),
            ("channels", channels_too_large),
            ("sample-rate", sample_rate_too_large),
            ("frame-rate-exponent", exponent_frame_rate),
            ("frame-rate-bound", excessive_frame_rate),
            ("integer-text", huge_integer_text),
            ("duration-exponent", huge_duration_exponent),
            ("stream-count", too_many_streams),
            ("tag-count", too_many_tags),
            ("string-length", oversized_unknown_string),
        )
        for name, mutate in cases:
            with self.subTest(case=name):
                payload = ffprobe_payload()
                mutate(payload)

                with self.assertRaises(catalog.ProbeFailure) as error:
                    catalog.parse_ffprobe_metadata(payload)

                self.assertEqual(
                    "invalid-video-metadata",
                    error.exception.reason,
                )

    def test_tool_failure_is_classified_with_generic_safe_error(self):
        item = DiscoveredVideo(
            path=Path("D:/SECRET-root/clip.mp4"),
            relative_path="clip.mp4",
            byte_size=1,
            mtime_ns=1,
        )
        with patch(
            "tools.video_dataset.catalog.run_media_command_limited",
            side_effect=VideoToolError(
                "ffprobe failed D:\\SECRET-root token=TOP_SECRET"
            ),
        ):
            with self.assertRaises(catalog.ProbeFailure) as error:
                catalog.probe_video_metadata(item, fake_media_tools())

        self.assertEqual("ffprobe-failed", error.exception.reason)
        self.assertEqual("ffprobe could not inspect source", str(error.exception))
        self.assertNotIn("SECRET", str(error.exception))


class VideoCatalogBuildTests(unittest.TestCase):
    def test_builds_valid_catalog_with_source_state_and_duplicate_groups(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = create_file(root / "A.mp4", b"duplicate")
            second = create_file(root / "nested" / "b.MP4", b"duplicate")
            unique = create_file(root / "unique.mp4", b"unique")
            for path in (first, second, unique):
                set_mtime(path, timestamp=100)
            completed = subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout=json.dumps(ffprobe_payload()).encode("utf-8"),
                stderr=b"",
            )

            with patch(
                "tools.video_dataset.catalog.run_media_command_limited",
                return_value=completed,
            ):
                document = catalog.build_video_catalog(
                    root,
                    fake_media_tools(),
                    stable_age_seconds=60,
                    now=1_000,
                )

        self.assertEqual(VIDEO_CATALOG_SCHEMA_VERSION, document["schemaVersion"])
        self.assertEqual(
            {
                "pathPolicy": "video-root-relative-posix",
                "sourceAccess": "read-only",
            },
            document["root"],
        )
        self.assertEqual([], validate_catalog(document))
        self.assertEqual(
            ["A.mp4", "nested/b.MP4", "unique.mp4"],
            [video["relativePath"] for video in document["videos"]],
        )
        for video in document["videos"]:
            self.assertEqual(
                catalog.video_id_for_relative_path(video["relativePath"]),
                video["videoId"],
            )
            self.assertEqual(
                {
                    "identityToken": video["sourceState"][
                        "identityToken"
                    ],
                    "byteSize": video["byteSize"],
                    "mtimeNs": video["mtimeNs"],
                    "contentSha256": video["contentSha256"],
                },
                video["sourceState"],
            )
            self.assertEqual({"status": "complete"}, video["probe"])

        duplicate_group = document["duplicateContentGroups"][0]
        self.assertEqual("duplicate-content", duplicate_group["status"])
        self.assertEqual(
            [
                catalog.video_id_for_relative_path("A.mp4"),
                catalog.video_id_for_relative_path("nested/b.MP4"),
            ],
            duplicate_group["videoIds"],
        )
        duplicate_videos = document["videos"][:2]
        self.assertTrue(
            all(
                video["duplicateContent"]["status"]
                == "duplicate-content"
                for video in duplicate_videos
            )
        )
        self.assertEqual(
            "unique-content",
            document["videos"][2]["duplicateContent"]["status"],
        )
        self.assertEqual(
            {
                "discovered": 3,
                "cataloged": 3,
                "skipped": 0,
                "duplicateContentGroups": 1,
            },
            document["totals"],
        )
        serialized = json.dumps(document, ensure_ascii=False)
        self.assertNotIn(str(root), serialized)

    def test_changed_during_hash_is_skipped_without_probing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = create_file(root / "clip.mp4")
            set_mtime(source, timestamp=100)
            with (
                patch(
                    "tools.video_dataset.catalog.probe_video_metadata"
                ) as probe,
            ):
                document = catalog.build_video_catalog(
                    root,
                    fake_media_tools(),
                    stable_age_seconds=0,
                    now=1_000,
                    source_guard_factory=HashChangingSourceGuard,
                )

        probe.assert_not_called()
        self.assertEqual([], document["videos"])
        self.assertEqual("hashing", document["skipped"][0]["stage"])
        self.assertEqual(
            "changed-during-scan",
            document["skipped"][0]["reason"],
        )

    def test_identity_change_after_hash_or_probe_never_emits_mixed_record(self):
        for target_stage in ("after-hash", "after-probe"):
            with self.subTest(stage=target_stage):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    source = create_file(root / "clip.mp4", b"AAAA")
                    set_mtime(source, timestamp=100)
                    replacement = root / "replacement.tmp"

                    def lifecycle_hook(stage, item, guard):
                        if stage != target_stage:
                            return
                        create_file(replacement, b"BBBB")
                        os.utime(
                            replacement,
                            ns=(item.mtime_ns, item.mtime_ns),
                        )
                        os.replace(replacement, item.path)

                    with patch(
                        "tools.video_dataset.catalog.probe_video_metadata",
                        return_value=catalog.parse_ffprobe_metadata(
                            ffprobe_payload()
                        ),
                    ) as probe:
                        document = catalog.build_video_catalog(
                            root,
                            fake_media_tools(),
                            stable_age_seconds=0,
                            now=1_000,
                            source_guard_factory=NonLockingSourceGuard,
                            lifecycle_hook=lifecycle_hook,
                        )

                self.assertEqual([], document["videos"])
                self.assertEqual(
                    "changed-during-scan",
                    document["skipped"][0]["reason"],
                )
                if target_stage == "after-hash":
                    probe.assert_not_called()
                else:
                    probe.assert_called_once()

    def test_negative_source_mtime_is_valid_and_stable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = create_file(root / "pre-epoch.mp4", b"old")
            set_mtime(source, timestamp=-10)
            negative_mtime_ns = source.stat().st_mtime_ns
            self.assertLess(negative_mtime_ns, 0)

            with patch(
                "tools.video_dataset.catalog.probe_video_metadata",
                return_value=catalog.parse_ffprobe_metadata(
                    ffprobe_payload()
                ),
            ):
                document = catalog.build_video_catalog(
                    root,
                    fake_media_tools(),
                    stable_age_seconds=60,
                    now=1_000,
                )

        video = document["videos"][0]
        self.assertEqual(negative_mtime_ns, video["mtimeNs"])
        self.assertEqual(
            negative_mtime_ns,
            video["sourceState"]["mtimeNs"],
        )
        self.assertEqual([], catalog.validate_built_catalog(document))

    def test_probe_failure_skips_one_video_and_continues(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bad = create_file(root / "bad.mp4", b"bad")
            good = create_file(root / "good.mp4", b"good")
            for path in (bad, good):
                set_mtime(path, timestamp=100)

            def probe(item, tools):
                if item.relative_path == "bad.mp4":
                    raise catalog.ProbeFailure(
                        "no-video-stream",
                        "source contains no video stream",
                    )
                return catalog.parse_ffprobe_metadata(ffprobe_payload())

            with patch(
                "tools.video_dataset.catalog.probe_video_metadata",
                side_effect=probe,
            ):
                document = catalog.build_video_catalog(
                    root,
                    fake_media_tools(),
                    stable_age_seconds=0,
                    now=1_000,
                )

        self.assertEqual(
            ["good.mp4"],
            [video["relativePath"] for video in document["videos"]],
        )
        failed = document["skipped"][0]
        self.assertEqual("probe", failed["stage"])
        self.assertEqual("no-video-stream", failed["reason"])
        self.assertEqual(
            {
                "status": "failed",
                "reason": "no-video-stream",
            },
            failed["probe"],
        )

    def test_combined_discovery_and_processing_skips_are_sorted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = create_file(root / "a.mp4")
            create_file(root / "z.txt")
            set_mtime(source, timestamp=100)
            with patch(
                "tools.video_dataset.catalog.probe_video_metadata",
                side_effect=catalog.ProbeFailure(
                    "no-video-stream",
                    "source contains no video stream",
                ),
            ):
                document = catalog.build_video_catalog(
                    root,
                    fake_media_tools(),
                    stable_age_seconds=0,
                    now=1_000,
                )

        self.assertEqual(
            ["a.mp4", "z.txt"],
            [item["relativePath"] for item in document["skipped"]],
        )

    def test_malicious_probe_failure_text_is_not_published_or_fatal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bad = create_file(root / "a.mp4")
            good = create_file(root / "b.mp4")
            set_mtime(bad, timestamp=100)
            set_mtime(good, timestamp=100)

            def probe(item, tools):
                if item.relative_path == "a.mp4":
                    raise catalog.ProbeFailure(
                        "invalid-video-metadata",
                        f"{root} TOP_SECRET s3://private/query=yes",
                    )
                return catalog.parse_ffprobe_metadata(ffprobe_payload())

            with patch(
                "tools.video_dataset.catalog.probe_video_metadata",
                side_effect=probe,
            ):
                document = catalog.build_video_catalog(
                    root,
                    fake_media_tools(),
                    stable_age_seconds=0,
                    now=1_000,
                )

        self.assertEqual(
            ["b.mp4"],
            [item["relativePath"] for item in document["videos"]],
        )
        serialized = json.dumps(document, ensure_ascii=False)
        self.assertNotIn(str(root), serialized)
        self.assertNotIn("TOP_SECRET", serialized)
        self.assertNotIn("private", serialized)

    def test_malformed_very_long_width_isolated_and_next_video_completes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bad = create_file(root / "a-bad.mp4", b"bad")
            good = create_file(root / "b-good.mp4", b"good")
            for path in (bad, good):
                set_mtime(path, timestamp=100)

            def ffprobe_result(arguments, **kwargs):
                payload = ffprobe_payload()
                if str(arguments[-1]).endswith("a-bad.mp4"):
                    payload["streams"][0]["width"] = "9" * 5_000
                return subprocess.CompletedProcess(
                    args=arguments,
                    returncode=0,
                    stdout=json.dumps(payload).encode("utf-8"),
                    stderr=b"",
                )

            with patch(
                "tools.video_dataset.catalog.run_media_command_limited",
                side_effect=ffprobe_result,
            ):
                document = catalog.build_video_catalog(
                    root,
                    fake_media_tools(),
                    stable_age_seconds=0,
                    now=1_000,
                )

        self.assertEqual(
            ["b-good.mp4"],
            [video["relativePath"] for video in document["videos"]],
        )
        self.assertEqual(
            "invalid-video-metadata",
            document["skipped"][0]["reason"],
        )
        self.assertEqual("probe", document["skipped"][0]["stage"])

    def test_missing_or_malformed_critical_metadata_isolated_per_video(self):
        def remove_format_name(payload):
            payload["format"].pop("format_name")

        def wrong_format_name_type(payload):
            payload["format"]["format_name"] = ["mp4"]

        def remove_video_width(payload):
            payload["streams"][0].pop("width")

        def remove_audio_codec(payload):
            payload["streams"][1].pop("codec_name")

        def corrupt_audio_channels(payload):
            payload["streams"][1]["channels"] = "two"

        def corrupt_audio_sample_rate(payload):
            payload["streams"][1]["sample_rate"] = "NaN"

        cases = (
            ("missing-format-name", remove_format_name),
            ("wrong-format-name", wrong_format_name_type),
            ("missing-video-width", remove_video_width),
            ("missing-audio-codec", remove_audio_codec),
            ("bad-audio-channels", corrupt_audio_channels),
            ("bad-audio-sample-rate", corrupt_audio_sample_rate),
        )
        for name, mutate in cases:
            with self.subTest(case=name):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    bad = create_file(root / "a-bad.mp4", b"bad")
                    good = create_file(root / "b-good.mp4", b"good")
                    for path in (bad, good):
                        set_mtime(path, timestamp=100)

                    def ffprobe_result(arguments, **kwargs):
                        payload = ffprobe_payload()
                        if str(arguments[-1]).endswith("a-bad.mp4"):
                            mutate(payload)
                        return subprocess.CompletedProcess(
                            args=arguments,
                            returncode=0,
                            stdout=json.dumps(payload).encode("utf-8"),
                            stderr=b"",
                        )

                    with patch(
                        "tools.video_dataset.catalog.run_media_command_limited",
                        side_effect=ffprobe_result,
                    ):
                        document = catalog.build_video_catalog(
                            root,
                            fake_media_tools(),
                            stable_age_seconds=0,
                            now=1_000,
                        )

                self.assertEqual(
                    ["b-good.mp4"],
                    [
                        video["relativePath"]
                        for video in document["videos"]
                    ],
                )
                self.assertEqual("probe", document["skipped"][0]["stage"])
                self.assertEqual(
                    "invalid-video-metadata",
                    document["skipped"][0]["reason"],
                )

    def test_deep_json_recursion_isolated_and_next_video_completes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bad = create_file(root / "a-deep.mp4", b"deep")
            good = create_file(root / "b-good.mp4", b"good")
            for path in (bad, good):
                set_mtime(path, timestamp=100)
            deeply_nested_json = ("[" * 1_200) + "0" + ("]" * 1_200)

            def ffprobe_result(arguments, **kwargs):
                stdout = (
                    deeply_nested_json
                    if str(arguments[-1]).endswith("a-deep.mp4")
                    else json.dumps(ffprobe_payload())
                )
                return subprocess.CompletedProcess(
                    args=arguments,
                    returncode=0,
                    stdout=stdout.encode("utf-8"),
                    stderr=b"",
                )

            with patch(
                "tools.video_dataset.catalog.run_media_command_limited",
                side_effect=ffprobe_result,
            ):
                document = catalog.build_video_catalog(
                    root,
                    fake_media_tools(),
                    stable_age_seconds=0,
                    now=1_000,
                )

        self.assertEqual(
            ["b-good.mp4"],
            [video["relativePath"] for video in document["videos"]],
        )
        self.assertEqual("probe", document["skipped"][0]["stage"])
        self.assertEqual(
            "invalid-ffprobe-json",
            document["skipped"][0]["reason"],
        )
        self.assertNotIn(deeply_nested_json, str(document["skipped"][0]))

    def test_invalid_utf8_probe_output_isolated_and_next_video_completes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bad = create_file(root / "a-invalid-utf8.mp4", b"bad")
            good = create_file(root / "b-good.mp4", b"good")
            for path in (bad, good):
                set_mtime(path, timestamp=100)

            def ffprobe_result(arguments, **kwargs):
                stdout = (
                    b"\xff\xfe\xfa"
                    if str(arguments[-1]).endswith("a-invalid-utf8.mp4")
                    else json.dumps(ffprobe_payload()).encode("utf-8")
                )
                return subprocess.CompletedProcess(
                    args=arguments,
                    returncode=0,
                    stdout=stdout,
                    stderr=b"",
                )

            with patch(
                "tools.video_dataset.catalog.run_media_command_limited",
                side_effect=ffprobe_result,
            ):
                document = catalog.build_video_catalog(
                    root,
                    fake_media_tools(),
                    stable_age_seconds=0,
                    now=1_000,
                )

        self.assertEqual(
            ["b-good.mp4"],
            [video["relativePath"] for video in document["videos"]],
        )
        self.assertEqual(
            "invalid-ffprobe-json",
            document["skipped"][0]["reason"],
        )

    def test_authoritative_fields_cannot_be_overwritten_by_probe_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = create_file(root / "clip.mp4", b"video")
            set_mtime(source, timestamp=100)
            metadata = catalog.parse_ffprobe_metadata(ffprobe_payload())
            metadata.update(
                {
                    "videoId": "attacker-video-id",
                    "relativePath": "D:/SECRET/outside.mp4",
                    "contentSha256": "sha256:" + ("0" * 64),
                    "byteSize": 999_999,
                    "mtimeNs": 999_999,
                    "sourceState": {
                        "byteSize": 999_999,
                        "mtimeNs": 999_999,
                        "contentSha256": "sha256:" + ("0" * 64),
                    },
                    "probe": {"status": "attacker-controlled"},
                }
            )

            with patch(
                "tools.video_dataset.catalog.probe_video_metadata",
                return_value=metadata,
            ):
                document = catalog.build_video_catalog(
                    root,
                    fake_media_tools(),
                    stable_age_seconds=0,
                    now=1_000,
                )

        video = document["videos"][0]
        digest = "sha256:" + hashlib.sha256(b"video").hexdigest()
        self.assertEqual(
            catalog.video_id_for_relative_path("clip.mp4"),
            video["videoId"],
        )
        self.assertEqual("clip.mp4", video["relativePath"])
        self.assertEqual(digest, video["contentSha256"])
        self.assertEqual(5, video["byteSize"])
        self.assertEqual(100_000_000_000, video["mtimeNs"])
        self.assertEqual(
            {
                "identityToken": video["sourceState"]["identityToken"],
                "byteSize": 5,
                "mtimeNs": 100_000_000_000,
                "contentSha256": digest,
            },
            video["sourceState"],
        )
        self.assertEqual({"status": "complete"}, video["probe"])

    def test_malformed_mock_probe_metadata_fails_catalog_validation(self):
        mutations = (
            ("width", "1920"),
            ("frameRate", {"numerator": 0, "denominator": 0}),
            ("audioStreams", "not-a-list"),
            ("container", ["not", "an", "object"]),
        )
        for field, value in mutations:
            with self.subTest(field=field):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    source = create_file(root / "clip.mp4")
                    set_mtime(source, timestamp=100)
                    metadata = catalog.parse_ffprobe_metadata(
                        ffprobe_payload()
                    )
                    metadata[field] = value

                    with patch(
                        "tools.video_dataset.catalog.probe_video_metadata",
                        return_value=metadata,
                    ):
                        with self.assertRaises(CatalogError) as error:
                            catalog.build_video_catalog(
                                root,
                                fake_media_tools(),
                                stable_age_seconds=0,
                                now=1_000,
                            )

                self.assertEqual(
                    "generated video catalog failed validation",
                    str(error.exception),
                )

    def test_catalog_invokes_validator_and_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = create_file(root / "clip.mp4")
            set_mtime(source, timestamp=100)
            with (
                patch(
                    "tools.video_dataset.catalog.probe_video_metadata",
                    return_value=catalog.parse_ffprobe_metadata(
                        ffprobe_payload()
                    ),
                ),
                patch(
                    "tools.video_dataset.catalog.validate_catalog",
                    return_value=["forced issue"],
                ) as validator,
            ):
                with self.assertRaises(CatalogError) as error:
                    catalog.build_video_catalog(
                        root,
                        fake_media_tools(),
                        stable_age_seconds=0,
                        now=1_000,
                    )

        validator.assert_called_once()
        self.assertEqual(
            "generated video catalog failed validation",
            str(error.exception),
        )
        self.assertNotIn(str(root), str(error.exception))

    def test_probe_errors_do_not_expose_absolute_root_or_secret(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = create_file(root / "clip.mp4")
            set_mtime(source, timestamp=100)
            with patch(
                "tools.video_dataset.catalog.run_media_command_limited",
                side_effect=VideoToolError(
                    f"failure at {root} token=TOP_SECRET"
                ),
            ):
                document = catalog.build_video_catalog(
                    root,
                    fake_media_tools(),
                    stable_age_seconds=0,
                    now=1_000,
                )

        serialized = json.dumps(document, ensure_ascii=False)
        self.assertNotIn("diagnostic", document["skipped"][0])
        self.assertNotIn(str(root), serialized)
        self.assertNotIn("TOP_SECRET", serialized)


class ExtendedCatalogContractTests(unittest.TestCase):
    def test_accepts_complete_extended_catalog(self):
        document = extended_catalog_fixture()

        self.assertEqual([], catalog.validate_built_catalog(document))

    def test_lone_surrogate_paths_return_issues_instead_of_exceptions(self):
        lone_surrogate = "\ud800.mp4"
        with self.assertRaises(CatalogError):
            catalog.video_id_for_relative_path(lone_surrogate)

        document = extended_catalog_fixture()
        document["videos"][0]["relativePath"] = lone_surrogate
        document["videos"][0]["videoId"] = "video-invalid"

        issues = catalog.validate_built_catalog(document)

        self.assertTrue(
            any("relativePath" in issue for issue in issues),
            issues,
        )

    def test_unsupported_path_encoding_shape_is_closed(self):
        valid_token = "path-sha256:" + ("a" * 64)

        valid = extended_catalog_fixture()
        valid["skipped"].append(
            {
                "stage": "discovery",
                "reason": "unsupported-path-encoding",
                "pathToken": valid_token,
            }
        )
        valid["totals"]["skipped"] = 2
        self.assertEqual([], catalog.validate_built_catalog(valid))

        cases = (
            {
                "stage": "discovery",
                "reason": "unsupported-path-encoding",
                "relativePath": "aaa.mp4",
            },
            {
                "stage": "discovery",
                "reason": "unsupported-path-encoding",
            },
            {
                "stage": "discovery",
                "reason": "unsupported-path-encoding",
                "pathToken": "path-sha256:not-a-digest",
            },
            {
                "stage": "discovery",
                "reason": "unsupported-path-encoding",
                "relativePath": "aaa.mp4",
                "pathToken": valid_token,
            },
        )
        for index, invalid_outcome in enumerate(cases):
            with self.subTest(case=index):
                document = extended_catalog_fixture()
                document["skipped"].append(invalid_outcome)
                document["totals"]["skipped"] = 2

                issues = catalog.validate_built_catalog(document)

                self.assertTrue(issues)

        duplicate = copy.deepcopy(valid)
        duplicate["skipped"].append(
            copy.deepcopy(duplicate["skipped"][-1])
        )
        duplicate["totals"]["skipped"] = 3
        issues = catalog.validate_built_catalog(duplicate)
        self.assertTrue(
            any("pathToken" in issue and "unique" in issue for issue in issues),
            issues,
        )

    def test_rejects_extended_structure_and_cross_field_inconsistency(self):
        cases = (
            (
                "selected-stream-index-bound",
                lambda document: document["videos"][0].update(
                    {"selectedVideoStreamIndex": 2**31}
                ),
                "selectedVideoStreamIndex",
            ),
            (
                "source-state",
                lambda document: document["videos"][0]["sourceState"].update(
                    {"byteSize": 999}
                ),
                "sourceState.byteSize",
            ),
            (
                "probe-status",
                lambda document: document["videos"][0]["probe"].update(
                    {"status": "pending"}
                ),
                "probe.status",
            ),
            (
                "width-type",
                lambda document: document["videos"][0].update(
                    {"width": "1920"}
                ),
                "width",
            ),
            (
                "frame-rate",
                lambda document: document["videos"][0].update(
                    {
                        "frameRate": {
                            "numerator": 0,
                            "denominator": 0,
                        }
                    }
                ),
                "frameRate",
            ),
            (
                "codec",
                lambda document: document["videos"][0].update(
                    {"videoCodec": ""}
                ),
                "videoCodec",
            ),
            (
                "audio-streams",
                lambda document: document["videos"][0].update(
                    {"audioStreams": "not-a-list"}
                ),
                "audioStreams",
            ),
            (
                "container",
                lambda document: document["videos"][0].update(
                    {"container": ["not-an-object"]}
                ),
                "container",
            ),
            (
                "tag-allowlist",
                lambda document: document["videos"][0]["container"][
                    "tags"
                ].update({"location": "D:\\Users\\SECRET"}),
                "tags",
            ),
            (
                "duplicate-status",
                lambda document: document["videos"][0].update(
                    {
                        "duplicateContent": {
                            "status": "duplicate-content",
                            "groupId": "duplicate-wrong",
                        }
                    }
                ),
                "duplicateContent",
            ),
            (
                "duplicate-group",
                lambda document: document[
                    "duplicateContentGroups"
                ].append(
                    {
                        "groupId": "duplicate-wrong",
                        "status": "duplicate-content",
                        "contentSha256": document["videos"][0][
                            "contentSha256"
                        ],
                        "videoIds": [document["videos"][0]["videoId"]],
                    }
                ),
                "duplicateContentGroups",
            ),
            (
                "totals",
                lambda document: document["totals"].update(
                    {"cataloged": 99}
                ),
                "totals.cataloged",
            ),
            (
                "skipped-probe",
                lambda document: document["skipped"][0]["probe"].update(
                    {"reason": "different-reason"}
                ),
                "skipped[0].probe.reason",
            ),
        )
        for name, mutate, expected in cases:
            with self.subTest(case=name):
                document = copy.deepcopy(extended_catalog_fixture())
                mutate(document)

                issues = catalog.validate_built_catalog(document)

                self.assertTrue(
                    any(expected in issue for issue in issues),
                    issues,
                )

    def test_rejects_invalid_path_outcomes_and_scan_contract(self):
        cases = (
            (
                "cataloged-extension",
                lambda document: document["videos"][0].update(
                    {
                        "relativePath": "clip.txt",
                        "videoId": catalog.video_id_for_relative_path(
                            "clip.txt"
                        ),
                    }
                ),
                ".mp4",
            ),
            (
                "probe-extension",
                lambda document: document["skipped"][0].update(
                    {"relativePath": "bad.txt"}
                ),
                "stage/reason/extension",
            ),
            (
                "temporary-reason-on-mp4",
                lambda document: document["skipped"][0].update(
                    {
                        "stage": "discovery",
                        "reason": "temporary-extension",
                        "probe": None,
                    }
                ),
                "stage/reason/extension",
            ),
            (
                "extra-diagnostic",
                lambda document: document["skipped"][0].update(
                    {"diagnostic": "free text"}
                ),
                "invalid skipped fields",
            ),
            (
                "video-skipped-overlap",
                lambda document: document["skipped"][0].update(
                    {"relativePath": "CLIP.mp4"}
                ),
                "mutually exclusive",
            ),
            (
                "duplicate-skipped",
                lambda document: document["skipped"].append(
                    copy.deepcopy(document["skipped"][0])
                ),
                "unique",
            ),
            (
                "invalid-stage-reason",
                lambda document: document["skipped"][0].update(
                    {
                        "stage": "hashing",
                        "reason": "no-video-stream",
                        "probe": None,
                    }
                ),
                "stage/reason",
            ),
            (
                "partial-without-issues",
                lambda document: document.update(
                    {"scanStatus": "partial"}
                ),
                "scanStatus",
            ),
            (
                "issue-without-directory-skip",
                lambda document: (
                    document.update(
                        {
                            "scanStatus": "partial",
                            "scanIssues": [
                                {
                                    "relativePath": "nested",
                                    "reason": "directory-unavailable",
                                }
                            ],
                        }
                    )
                ),
                "scanIssues",
            ),
        )
        for name, mutate, expected in cases:
            with self.subTest(case=name):
                document = extended_catalog_fixture()
                mutate(document)

                issues = catalog.validate_built_catalog(document)

                self.assertTrue(
                    any(expected in issue for issue in issues),
                    issues,
                )

    def test_partial_scan_projection_matches_directory_failures(self):
        document = extended_catalog_fixture()
        document["skipped"].append(
            {
                "relativePath": "nested",
                "stage": "discovery",
                "reason": "directory-unavailable",
            }
        )
        document["scanStatus"] = "partial"
        document["scanIssues"] = [
            {
                "relativePath": "nested",
                "reason": "directory-unavailable",
            }
        ]
        document["totals"]["skipped"] = 2

        self.assertEqual([], catalog.validate_built_catalog(document))

    def test_identity_token_allows_consistent_hardlinks_and_rejects_drift(self):
        document = extended_catalog_fixture()
        first = document["videos"][0]
        second = copy.deepcopy(first)
        second["relativePath"] = "hardlink.MP4"
        second["videoId"] = catalog.video_id_for_relative_path(
            "hardlink.MP4"
        )
        digest = first["contentSha256"]
        group_id = f"duplicate-{digest.removeprefix('sha256:')[:16]}"
        for video in (first, second):
            video["duplicateContent"] = {
                "status": "duplicate-content",
                "groupId": group_id,
            }
        document["videos"].append(second)
        document["duplicateContentGroups"] = [
            {
                "groupId": group_id,
                "status": "duplicate-content",
                "contentSha256": digest,
                "videoIds": [first["videoId"], second["videoId"]],
            }
        ]
        document["totals"].update(
            {
                "discovered": 3,
                "cataloged": 2,
                "duplicateContentGroups": 1,
            }
        )

        self.assertEqual([], catalog.validate_built_catalog(document))

        second["mtimeNs"] = 101
        second["sourceState"]["mtimeNs"] = 101
        issues = catalog.validate_built_catalog(document)
        self.assertTrue(
            any("identityToken" in issue for issue in issues),
            issues,
        )


if __name__ == "__main__":
    unittest.main()
