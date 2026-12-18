"""Scene segmentation and reference-frame extraction."""

from __future__ import annotations

import math
import os
import re
import secrets
import stat
import subprocess
import sys
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import (
    AbstractContextManager,
    ExitStack,
    contextmanager,
)
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import TypeVar

from .catalog import (
    CatalogError,
    DirectoryGuardChain,
    DiscoveredVideo,
    FileIdentity,
    SourceGuard,
    open_directory_guard_chain,
    open_source_guard,
)
from .publication import (
    ArtifactSnapshot,
    WindowsArtifactHandle,
    open_output_directory,
)
from .tooling import MediaTools, run_media_command_limited


_PTS_TIME_PATTERN = re.compile(r"\bpts_time:([^\s]+)")
_SAFE_IDENTIFIER_PATTERN = re.compile(
    r"[a-z0-9]+(?:-[a-z0-9]+)*\Z"
)
_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "aux",
        "con",
        "nul",
        "prn",
        *(f"com{index}" for index in range(1, 10)),
        *(f"lpt{index}" for index in range(1, 10)),
    }
)
_MAX_TIMESTAMP_MS = (1 << 63) - 1
_T = TypeVar("_T")
SCENE_DETECTION_TIMEOUT_SECONDS = 60.0
SCENE_DETECTION_STDOUT_LIMIT_BYTES = 1024
SCENE_DETECTION_STDERR_LIMIT_BYTES = 256 * 1024
FRAME_EXTRACTION_TIMEOUT_SECONDS = 30.0
FRAME_EXTRACTION_STDOUT_LIMIT_BYTES = 16 * 1024 * 1024
FRAME_EXTRACTION_STDERR_LIMIT_BYTES = 64 * 1024


class VideoSegmentError(RuntimeError):
    """A safe scene-segmentation or frame-extraction failure."""


def _valid_identifier(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) <= 128
        and _SAFE_IDENTIFIER_PATTERN.fullmatch(value) is not None
        and value not in _WINDOWS_RESERVED_NAMES
    )


def _normalized_absolute_path(
    value: object,
) -> tuple[Path, tuple[str, ...]]:
    if isinstance(value, bool):
        raise TypeError
    raw_path = os.fspath(value)
    if not isinstance(raw_path, str) or not raw_path:
        raise TypeError
    absolute = Path(os.path.abspath(raw_path))
    comparison_path = str(absolute)
    if os.name == "nt":
        if comparison_path.startswith("\\\\?\\UNC\\"):
            comparison_path = "\\\\" + comparison_path[8:]
        elif comparison_path.startswith("\\\\?\\"):
            comparison_path = comparison_path[4:]
    comparison_path = os.path.realpath(comparison_path)
    parts = tuple(
        unicodedata.normalize("NFC", part).casefold()
        for part in Path(comparison_path).parts
    )
    return absolute, parts


def _command_path_text(value: object) -> str:
    if isinstance(value, bool):
        raise TypeError
    text = os.fspath(value)
    if (
        not isinstance(text, str)
        or not text
        or "\x00" in text
    ):
        raise TypeError
    return text


def _parts_contain(
    parent: tuple[str, ...],
    child: tuple[str, ...],
) -> bool:
    return (
        len(parent) <= len(child)
        and child[: len(parent)] == parent
    )


def _is_reparse_point(file_stat: os.stat_result) -> bool:
    attributes = getattr(file_stat, "st_file_attributes", 0)
    reparse_flag = getattr(
        stat,
        "FILE_ATTRIBUTE_REPARSE_POINT",
        0x400,
    )
    return bool(attributes & reparse_flag)


def _source_item(source: Path) -> DiscoveredVideo:
    file_stat = os.lstat(source)
    if (
        stat.S_ISLNK(file_stat.st_mode)
        or _is_reparse_point(file_stat)
        or not stat.S_ISREG(file_stat.st_mode)
    ):
        raise OSError("source file is unsafe")
    identity = FileIdentity(
        device_id=file_stat.st_dev,
        file_id=file_stat.st_ino,
        byte_size=file_stat.st_size,
        mtime_ns=file_stat.st_mtime_ns,
    )
    return DiscoveredVideo(
        path=source,
        relative_path=source.name,
        byte_size=file_stat.st_size,
        mtime_ns=file_stat.st_mtime_ns,
        identity=identity,
    )


def _frame_extraction_supported() -> bool:
    return os.name == "nt"


def _timestamp_text(timestamp_ms: int) -> str:
    seconds, milliseconds = divmod(timestamp_ms, 1000)
    return f"{seconds}.{milliseconds:03d}"


def _frame_pipe_command(
    tools: MediaTools,
    source: Path,
    *,
    timestamp_ms: int,
) -> list[str]:
    command = frame_extraction_command(
        tools,
        source,
        timestamp_ms=timestamp_ms,
        output_path=Path("frame.jpg"),
    )
    return [
        *command[:-4],
        "-f",
        "image2pipe",
        "-c:v",
        "mjpeg",
        "-",
    ]


def _close_frame_handles(
    handles: list[WindowsArtifactHandle],
    *,
    delete: bool,
) -> None:
    active_error = sys.exception()
    first_cleanup_error: BaseException | None = None
    for handle in reversed(handles):
        if delete:
            try:
                handle.delete_on_close()
            except BaseException as error:
                if first_cleanup_error is None:
                    first_cleanup_error = error
        try:
            handle.close()
        except BaseException as error:
            if first_cleanup_error is None:
                first_cleanup_error = error
    if first_cleanup_error is None:
        return
    if active_error is not None:
        try:
            active_error.add_note("frame handle cleanup failed")
        except BaseException:
            pass
        return
    raise first_cleanup_error from None


def _close_stack_preserving_error(
    stack: ExitStack,
    *,
    cleanup_note: str,
) -> None:
    active_error = sys.exception()
    try:
        stack.close()
    except BaseException:
        if active_error is None:
            raise
        try:
            active_error.add_note(cleanup_note)
        except BaseException:
            pass


def _close_source_guard_stack(
    stack: ExitStack,
    *,
    source_guard: SourceGuard | None,
    source_directory_guard: DirectoryGuardChain | None,
) -> None:
    active_error = sys.exception()
    first_cleanup_error: BaseException | None = None
    retained_directory_guards = tuple(
        getattr(source_directory_guard, "_guards", ())
    )
    try:
        stack.close()
    except BaseException as error:
        first_cleanup_error = error
    if first_cleanup_error is None:
        return
    retry_actions: list[Callable[[], None]] = []
    if source_guard is not None:
        retry_actions.append(source_guard.close)
    retry_actions.extend(
        guard.close for guard in reversed(retained_directory_guards)
    )
    if source_directory_guard is not None:
        retry_actions.append(source_directory_guard.close)
    for action in retry_actions:
        try:
            action()
        except BaseException:
            pass
    if active_error is not None:
        try:
            active_error.add_note("source guard cleanup failed")
        except BaseException:
            pass
        return
    if isinstance(
        first_cleanup_error,
        (KeyboardInterrupt, MemoryError, SystemExit),
    ):
        raise first_cleanup_error
    raise VideoSegmentError("frame extraction failed") from None


@contextmanager
def _preserving_context(
    manager: AbstractContextManager[_T],
    *,
    cleanup_note: str,
) -> Iterator[_T]:
    stack = ExitStack()
    try:
        yield stack.enter_context(manager)
    finally:
        _close_stack_preserving_error(
            stack,
            cleanup_note=cleanup_note,
        )


def scene_detection_command(
    tools: MediaTools,
    source: Path,
    threshold: float = 0.35,
) -> list[str]:
    """Build the read-only FFmpeg scene-detection argument vector."""
    try:
        if not isinstance(tools, MediaTools):
            raise TypeError
        ffmpeg = _command_path_text(tools.ffmpeg)
        source_text = _command_path_text(source)
        if (
            isinstance(threshold, bool)
            or not isinstance(threshold, (int, float))
            or not math.isfinite(threshold)
            or not 0 <= threshold <= 1
        ):
            raise TypeError
    except (OSError, TypeError, ValueError):
        raise VideoSegmentError(
            "scene detection inputs are invalid"
        ) from None
    return [
        ffmpeg,
        "-hide_banner",
        "-nostdin",
        "-i",
        source_text,
        "-filter:v",
        f"select='gt(scene,{threshold:g})',showinfo",
        "-f",
        "null",
        "-",
    ]


def detect_scene_boundaries(
    tools: MediaTools,
    source: Path,
    *,
    duration_ms: int,
    threshold: float = 0.35,
    runner: Callable[..., subprocess.CompletedProcess[bytes]] = (
        run_media_command_limited
    ),
) -> list[int]:
    """Run bounded, read-only scene detection and return safe boundaries."""
    if (
        type(duration_ms) is not int
        or duration_ms <= 0
        or not callable(runner)
    ):
        raise VideoSegmentError(
            "scene detection inputs are invalid"
        )
    command = scene_detection_command(tools, source, threshold)
    source_text = command[4]
    try:
        result = runner(
            command,
            timeout=SCENE_DETECTION_TIMEOUT_SECONDS,
            stdout_limit=SCENE_DETECTION_STDOUT_LIMIT_BYTES,
            stderr_limit=SCENE_DETECTION_STDERR_LIMIT_BYTES,
            secret_values=(source_text,),
        )
        return parse_scene_boundaries(
            result.stderr,
            duration_ms=duration_ms,
        )
    except MemoryError:
        raise
    except Exception:
        raise VideoSegmentError("scene detection failed") from None


def parse_scene_boundaries(
    showinfo: bytes | str,
    *,
    duration_ms: int,
) -> list[int]:
    """Parse FFmpeg showinfo scene timestamps as sorted milliseconds."""
    if (
        not isinstance(showinfo, (bytes, str))
        or type(duration_ms) is not int
        or duration_ms <= 0
    ):
        raise VideoSegmentError(
            "scene boundary inputs are invalid"
        )
    text = (
        showinfo.decode("utf-8", errors="replace")
        if isinstance(showinfo, bytes)
        else showinfo
    )
    boundaries: set[int] = set()
    for match in _PTS_TIME_PATTERN.finditer(text):
        try:
            milliseconds = int(
                (Decimal(match.group(1)) * 1000).to_integral_value(
                    rounding=ROUND_HALF_UP
                )
            )
        except (InvalidOperation, OverflowError, ValueError):
            continue
        if 0 < milliseconds < duration_ms:
            boundaries.add(milliseconds)
    return merge_scene_boundaries(sorted(boundaries))


def merge_scene_boundaries(
    boundaries: list[int] | tuple[int, ...],
) -> list[int]:
    """Sort, deduplicate, and merge scene boundaries less than 800 ms apart."""
    if (
        not isinstance(boundaries, (list, tuple))
        or any(
            type(boundary) is not int or boundary < 0
            for boundary in boundaries
        )
    ):
        raise VideoSegmentError(
            "scene boundary inputs are invalid"
        )
    retained: list[int] = []
    for boundary in sorted(set(boundaries)):
        if not retained or boundary - retained[-1] >= 800:
            retained.append(boundary)
    return retained


def segments_from_boundaries(
    duration_ms: int,
    boundaries: list[int] | tuple[int, ...],
) -> list[tuple[int, int]]:
    """Build ordered, gap-free segments covering the full duration."""
    if type(duration_ms) is not int or duration_ms <= 0:
        raise VideoSegmentError("segment inputs are invalid")
    if (
        not isinstance(boundaries, (list, tuple))
        or any(
            type(boundary) is not int
            or boundary < 0
            or boundary > duration_ms
            for boundary in boundaries
        )
    ):
        raise VideoSegmentError("segment inputs are invalid")
    points = [0, *sorted(set(boundaries)), duration_ms]
    segments: list[tuple[int, int]] = []
    for start_ms, end_ms in zip(points, points[1:]):
        if start_ms >= end_ms:
            continue
        if end_ms - start_ms <= 30_000:
            segments.append((start_ms, end_ms))
            continue
        window_start = start_ms
        while window_start < end_ms:
            window_end = min(window_start + 15_000, end_ms)
            segments.append((window_start, window_end))
            window_start = window_end
    return segments


def sample_timestamps(
    start_ms: int,
    end_ms: int,
) -> dict[str, int]:
    """Return deterministic first, midpoint, and final sample timestamps."""
    if (
        type(start_ms) is not int
        or type(end_ms) is not int
        or start_ms < 0
        or end_ms <= start_ms
    ):
        raise VideoSegmentError("sample inputs are invalid")
    span_ms = end_ms - start_ms
    last_ms = end_ms - 1
    inset_ms = min(500, (span_ms - 1) // 4)
    return {
        "first": start_ms + inset_ms,
        "mid": min(last_ms, start_ms + span_ms // 2),
        "final": min(last_ms, end_ms - inset_ms),
    }


def frame_extraction_command(
    tools: MediaTools,
    source: Path,
    *,
    timestamp_ms: int,
    output_path: Path,
) -> list[str]:
    """Build a no-overwrite FFmpeg command for one scaled JPEG frame."""
    try:
        if not isinstance(tools, MediaTools):
            raise TypeError
        ffmpeg = _command_path_text(tools.ffmpeg)
        source_text = _command_path_text(source)
        output_text = _command_path_text(output_path)
        if (
            type(timestamp_ms) is not int
            or timestamp_ms < 0
            or timestamp_ms > _MAX_TIMESTAMP_MS
            or Path(output_text).suffix.casefold()
            not in {".jpg", ".jpeg"}
        ):
            raise TypeError
    except (OSError, TypeError, ValueError):
        raise VideoSegmentError("frame inputs are invalid") from None
    return [
        ffmpeg,
        "-hide_banner",
        "-nostdin",
        "-ss",
        _timestamp_text(timestamp_ms),
        "-i",
        source_text,
        "-frames:v",
        "1",
        "-vf",
        "scale=960:-2",
        "-q:v",
        "2",
        "-f",
        "image2",
        "-n",
        output_text,
    ]


def extract_segment_frames(
    tools: MediaTools,
    source: Path,
    *,
    source_root: Path,
    output: Path,
    video_id: str,
    segment_id: str,
    start_ms: int,
    end_ms: int,
    runner: Callable[..., subprocess.CompletedProcess[bytes]] = (
        run_media_command_limited
    ),
) -> list[str]:
    """Extract and publish first/mid/final JPEG frames for one segment."""
    if (
        not isinstance(tools, MediaTools)
        or not callable(runner)
        or not _valid_identifier(video_id)
        or not _valid_identifier(segment_id)
    ):
        raise VideoSegmentError("frame inputs are invalid")
    if not _frame_extraction_supported():
        raise VideoSegmentError("frame extraction is unsupported")
    try:
        timestamps = sample_timestamps(start_ms, end_ms)
    except VideoSegmentError:
        raise VideoSegmentError("frame inputs are invalid") from None
    try:
        source_path, source_parts = _normalized_absolute_path(source)
        source_root_path, source_root_parts = _normalized_absolute_path(
            source_root
        )
        output_path, output_parts = _normalized_absolute_path(output)
    except (
        OSError,
        TypeError,
        UnicodeError,
        ValueError,
    ):
        raise VideoSegmentError("frame inputs are invalid") from None
    if (
        not _parts_contain(source_root_parts, source_parts)
        or _parts_contain(source_root_parts, output_parts)
        or _parts_contain(output_parts, source_root_parts)
    ):
        raise VideoSegmentError("frame inputs are invalid")
    source_guards = ExitStack()
    source_directory_guard = None
    source_guard = None
    try:
        if os.name == "nt":
            source_directory_guard = source_guards.enter_context(
                open_directory_guard_chain(source_path.parent)
            )
            source_directory_guard.assert_stable()
        source_guard = source_guards.enter_context(
            open_source_guard(_source_item(source_path))
        )
        guarded_source_path, source_pass_fds = (
            source_guard.probe_target()
        )
    except (
        CatalogError,
        OSError,
    ):
        _close_source_guard_stack(
            source_guards,
            source_guard=source_guard,
            source_directory_guard=source_directory_guard,
        )
        raise VideoSegmentError("frame inputs are invalid") from None
    except BaseException:
        _close_source_guard_stack(
            source_guards,
            source_guard=source_guard,
            source_directory_guard=source_directory_guard,
        )
        raise
    labels = ("first", "mid", "final")
    relative_paths = [
        f"frames/{video_id}/{segment_id}/{label}.jpg"
        for label in labels
    ]
    segment_directory = (
        output_path / "frames" / video_id / segment_id
    )
    try:
        with _preserving_context(
            open_output_directory(
                segment_directory,
                create=True,
            ),
            cleanup_note="output guard cleanup failed",
        ) as guarded_output:
            handles: list[WindowsArtifactHandle] = []
            snapshots: list[ArtifactSnapshot] = []
            transaction_complete = False
            try:
                guarded_output.assert_stable()
                existing_names = {
                    entry.name.casefold()
                    for entry in os.scandir(guarded_output.path)
                }
                if existing_names & {
                    f"{label}.jpg" for label in labels
                }:
                    raise OSError("frame target already exists")
                for label in labels:
                    runner_options: dict[str, object] = {
                        "timeout": FRAME_EXTRACTION_TIMEOUT_SECONDS,
                        "stdout_limit": (
                            FRAME_EXTRACTION_STDOUT_LIMIT_BYTES
                        ),
                        "stderr_limit": (
                            FRAME_EXTRACTION_STDERR_LIMIT_BYTES
                        ),
                        "secret_values": (str(source_path),),
                    }
                    if source_pass_fds:
                        runner_options["pass_fds"] = source_pass_fds
                    result = runner(
                        _frame_pipe_command(
                            tools,
                            guarded_source_path,
                            timestamp_ms=timestamps[label],
                        ),
                        **runner_options,
                    )
                    payload = getattr(result, "stdout", None)
                    if (
                        not isinstance(payload, bytes)
                        or not payload
                        or len(payload)
                        > FRAME_EXTRACTION_STDOUT_LIMIT_BYTES
                    ):
                        raise OSError("frame output is invalid")
                    if source_directory_guard is not None:
                        source_directory_guard.assert_stable()
                    if source_guard is None:
                        raise OSError("source guard is unavailable")
                    source_guard.assert_stable()
                    guarded_output.assert_stable()
                    temp_name = (
                        f".{label}.{secrets.token_hex(16)}.tmp.jpg"
                    )
                    handle = guarded_output.create_artifact_handle(
                        temp_name
                    )
                    handles.append(handle)
                    snapshots.append(handle.write_durable(payload))
                guarded_output.assert_stable()
                for label, handle in zip(labels, handles):
                    handle.rename_no_replace(f"{label}.jpg")
                guarded_output.assert_stable()
                if source_directory_guard is not None:
                    source_directory_guard.assert_stable()
                if source_guard is None:
                    raise OSError("source guard is unavailable")
                source_guard.assert_stable()
                for label, handle, expected in zip(
                    labels,
                    handles,
                    snapshots,
                ):
                    if handle.name != f"{label}.jpg":
                        raise OSError("frame publication changed")
                    if handle.snapshot() != expected:
                        raise OSError("frame publication changed")
                guarded_output.assert_stable()
                transaction_complete = True
            finally:
                _close_frame_handles(
                    handles,
                    delete=not transaction_complete,
                )
    except MemoryError:
        raise
    except Exception:
        raise VideoSegmentError("frame extraction failed") from None
    finally:
        _close_source_guard_stack(
            source_guards,
            source_guard=source_guard,
            source_directory_guard=source_directory_guard,
        )
    return relative_paths


__all__ = [
    "FRAME_EXTRACTION_STDERR_LIMIT_BYTES",
    "FRAME_EXTRACTION_STDOUT_LIMIT_BYTES",
    "FRAME_EXTRACTION_TIMEOUT_SECONDS",
    "SCENE_DETECTION_STDERR_LIMIT_BYTES",
    "SCENE_DETECTION_STDOUT_LIMIT_BYTES",
    "SCENE_DETECTION_TIMEOUT_SECONDS",
    "VideoSegmentError",
    "detect_scene_boundaries",
    "extract_segment_frames",
    "frame_extraction_command",
    "merge_scene_boundaries",
    "parse_scene_boundaries",
    "sample_timestamps",
    "scene_detection_command",
    "segments_from_boundaries",
]
