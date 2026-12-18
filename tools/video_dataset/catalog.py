"""Stable video discovery and catalog construction."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import time
import unicodedata
from contextlib import AbstractContextManager
from collections.abc import Mapping
from dataclasses import dataclass, replace
from decimal import Decimal, DecimalException, InvalidOperation, ROUND_HALF_UP
from fractions import Fraction
from pathlib import Path
from typing import BinaryIO

from . import VIDEO_CATALOG_SCHEMA_VERSION
from .contracts import validate_catalog
from .tooling import (
    DEFAULT_STDERR_LIMIT_BYTES,
    DEFAULT_STDOUT_LIMIT_BYTES,
    MediaTools,
    VideoToolError,
    run_media_command_limited,
)


HASH_CHUNK_SIZE = 1024 * 1024
FFPROBE_STDOUT_LIMIT_BYTES = DEFAULT_STDOUT_LIMIT_BYTES
FFPROBE_STDERR_LIMIT_BYTES = DEFAULT_STDERR_LIMIT_BYTES
MAX_DURATION_MS = (2**63) - 1
MAX_TIME_NS = (2**63) - 1
MAX_TIME_SECONDS = MAX_TIME_NS // 1_000_000_000
MAX_DIMENSION = 65_535
MAX_AUDIO_CHANNELS = 64
MAX_SAMPLE_RATE_HZ = 768_000
MAX_STREAM_COUNT = 256
MAX_METADATA_FIELDS = 256
MAX_METADATA_STRING_LENGTH = 4_096
MAX_METADATA_DEPTH = 64
MAX_METADATA_NODES = 16_384
MAX_NUMERIC_TEXT_LENGTH = 64
MAX_FRAME_RATE_COMPONENT = 1_000_000_000
MAX_FRAME_RATE = Fraction(1_000, 1)
PUBLIC_TAGS: tuple[str, ...] = ()
PUBLIC_METADATA_FIELDS = (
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
TEMPORARY_EXTENSIONS = frozenset(
    {".crdownload", ".m4s", ".part", ".partial", ".tmp"}
)
_ABSOLUTE_PATH_PATTERN = re.compile(
    r"(?i)(?:[a-z]:[\\/]|\\\\|/(?:home|users)/)"
)
_POSIX_ABSOLUTE_TOKEN_PATTERN = re.compile(
    r"(?<!\w)/(?!/)(?=[^\s/])"
)
_TILDE_PATH_TOKEN_PATTERN = re.compile(r"(?<!\w)~/(?=\S)")
_URL_PATTERN = re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://")
_CODEC_TOKEN_PATTERN = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._+-]{0,127}\Z"
)
_FORMAT_TOKEN_PATTERN = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._,+-]{0,255}\Z"
)
_LANGUAGE_TOKEN_PATTERN = re.compile(
    r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8}){0,3}\Z"
)
_SHA256_PATTERN = re.compile(r"sha256:[0-9a-f]{64}\Z")
_IDENTITY_TOKEN_PATTERN = re.compile(
    r"identity-sha256:[0-9a-f]{64}\Z"
)
_PATH_TOKEN_PATTERN = re.compile(r"path-sha256:[0-9a-f]{64}\Z")
_UNSIGNED_INTEGER_PATTERN = re.compile(r"[0-9]+\Z")
_DECIMAL_PATTERN = re.compile(r"[0-9]+(?:\.[0-9]+)?\Z")
_FRAME_RATE_PATTERN = re.compile(
    r"(?:[0-9]+/[0-9]+|[0-9]+(?:\.[0-9]+)?)\Z"
)
_KNOWN_FORMAT_LONG_NAMES = frozenset({"QuickTime / MOV"})
_SKIP_REASONS_BY_STAGE = {
    "discovery": frozenset(
        {
            "changed-during-scan",
            "directory-changed-during-scan",
            "directory-unavailable",
            "file-unavailable",
            "recently-modified",
            "symlink-or-reparse-point",
            "temporary-extension",
            "unsupported-path-encoding",
            "unsupported-entry",
            "unsupported-extension",
        }
    ),
    "hashing": frozenset(
        {"changed-during-scan", "source-unavailable"}
    ),
    "probe": frozenset(
        {
            "ffprobe-failed",
            "invalid-ffprobe-json",
            "invalid-video-metadata",
            "no-video-stream",
        }
    ),
}
_DIRECTORY_SCAN_REASONS = frozenset(
    {"directory-changed-during-scan", "directory-unavailable"}
)
_PROBE_FAILURE_DIAGNOSTICS = {
    "ffprobe-failed": "ffprobe could not inspect source",
    "invalid-ffprobe-json": "ffprobe returned invalid JSON",
    "invalid-video-metadata": "ffprobe metadata is invalid",
    "no-video-stream": "source contains no playable video stream",
}

if os.name == "nt":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _GENERIC_READ = 0x80000000
    _FILE_LIST_DIRECTORY = 0x00000001
    _FILE_READ_ATTRIBUTES = 0x00000080
    _FILE_SHARE_READ = 0x00000001
    _FILE_SHARE_WRITE = 0x00000002
    _FILE_SHARE_DELETE = 0x00000004
    _OPEN_EXISTING = 3
    _FILE_ATTRIBUTE_NORMAL = 0x00000080
    _FILE_ATTRIBUTE_DIRECTORY = 0x00000010
    _FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
    _FILE_FLAG_SEQUENTIAL_SCAN = 0x08000000
    _FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
    _FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
    _INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    _WINDOWS_EPOCH_OFFSET_TICKS = 116_444_736_000_000_000

    class _WindowsFileTime(ctypes.Structure):
        _fields_ = [
            ("dwLowDateTime", wintypes.DWORD),
            ("dwHighDateTime", wintypes.DWORD),
        ]

    class _WindowsHandleInformation(ctypes.Structure):
        _fields_ = [
            ("dwFileAttributes", wintypes.DWORD),
            ("ftCreationTime", _WindowsFileTime),
            ("ftLastAccessTime", _WindowsFileTime),
            ("ftLastWriteTime", _WindowsFileTime),
            ("dwVolumeSerialNumber", wintypes.DWORD),
            ("nFileSizeHigh", wintypes.DWORD),
            ("nFileSizeLow", wintypes.DWORD),
            ("nNumberOfLinks", wintypes.DWORD),
            ("nFileIndexHigh", wintypes.DWORD),
            ("nFileIndexLow", wintypes.DWORD),
        ]

    _KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _CREATE_FILE_W = _KERNEL32.CreateFileW
    _CREATE_FILE_W.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    _CREATE_FILE_W.restype = wintypes.HANDLE
    _GET_FILE_INFORMATION = _KERNEL32.GetFileInformationByHandle
    _GET_FILE_INFORMATION.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_WindowsHandleInformation),
    ]
    _GET_FILE_INFORMATION.restype = wintypes.BOOL
    _CLOSE_HANDLE = _KERNEL32.CloseHandle
    _CLOSE_HANDLE.argtypes = [wintypes.HANDLE]
    _CLOSE_HANDLE.restype = wintypes.BOOL


class CatalogError(RuntimeError):
    """Raised when a safe, deterministic catalog cannot be produced."""


class SourceChangedDuringScan(CatalogError):
    """Raised when a source no longer matches its discovered state."""


class SourceUnavailable(CatalogError):
    """Raised when a source cannot be inspected or read."""


class ProbeFailure(CatalogError):
    """A safely classified ffprobe or metadata failure."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class FileIdentity:
    """Stable filesystem identity and mutable source state."""

    device_id: int
    file_id: int
    byte_size: int
    mtime_ns: int

    def to_json(self) -> dict[str, int]:
        return {
            "deviceId": self.device_id,
            "fileId": self.file_id,
            "byteSize": self.byte_size,
            "mtimeNs": self.mtime_ns,
        }


def _identity_token(identity: FileIdentity) -> str:
    payload = (
        f"{identity.device_id}:{identity.file_id}".encode("ascii")
    )
    return "identity-sha256:" + hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class DiscoveredVideo:
    """One stable MP4 source found beneath a video root."""

    path: Path
    relative_path: str
    byte_size: int
    mtime_ns: int
    identity: FileIdentity | None = None

    def to_json(self) -> dict[str, object]:
        result: dict[str, object] = {
            "relativePath": self.relative_path,
            "byteSize": self.byte_size,
            "mtimeNs": self.mtime_ns,
        }
        if self.identity is not None:
            result["fileIdentity"] = {
                "identityToken": _identity_token(self.identity),
                "byteSize": self.identity.byte_size,
                "mtimeNs": self.identity.mtime_ns,
            }
        return result


@dataclass(frozen=True)
class SkippedVideo:
    """One source entry excluded without aborting the complete scan."""

    path: Path | None
    relative_path: str | None
    stage: str
    reason: str
    error: str | None = None
    path_token: str | None = None

    def to_json(self) -> dict[str, object]:
        result: dict[str, object] = {
            "stage": self.stage,
            "reason": self.reason,
        }
        if self.relative_path is not None:
            result["relativePath"] = self.relative_path
        if self.path_token is not None:
            result["pathToken"] = self.path_token
        return result


@dataclass(frozen=True)
class ScanIssue:
    """One safe directory-level issue that made discovery partial."""

    relative_path: str
    reason: str

    def to_json(self) -> dict[str, str]:
        return {
            "relativePath": self.relative_path,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class DiscoveryResult:
    """Stable discovery output with JSON-safe relative projections."""

    root: Path
    completed: tuple[DiscoveredVideo, ...]
    skipped: tuple[SkippedVideo, ...]
    scan_status: str = "complete"
    scan_issues: tuple[ScanIssue, ...] = ()

    def to_json(self) -> dict[str, object]:
        return {
            "completed": [item.to_json() for item in self.completed],
            "skipped": [item.to_json() for item in self.skipped],
            "scanStatus": self.scan_status,
            "scanIssues": [
                item.to_json() for item in self.scan_issues
            ],
        }


def _validate_non_negative_finite(
    value: object,
    *,
    name: str,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CatalogError(f"{name} must be a finite non-negative number")
    try:
        if value < 0 or value > MAX_TIME_SECONDS:
            raise CatalogError(
                f"{name} must be a finite non-negative number"
            )
        if isinstance(value, float) and not math.isfinite(value):
            raise CatalogError(
                f"{name} must be a finite non-negative number"
            )
        return float(value)
    except (OverflowError, TypeError, ValueError):
        raise CatalogError(
            f"{name} must be a finite non-negative number"
        ) from None


def _relative_posix(parent: str, name: str) -> str:
    return f"{parent}/{name}" if parent else name


def _canonical_relative_path(relative_path: str) -> str:
    try:
        normalized = unicodedata.normalize("NFC", relative_path)
        normalized.encode("utf-8")
        return normalized
    except UnicodeError:
        raise CatalogError(
            "relative video path encoding is unsupported"
        ) from None


def _unsupported_path_token(relative_path: str) -> str:
    try:
        raw_path = os.fsencode(relative_path)
    except UnicodeError:
        raw_path = relative_path.encode(
            "utf-8",
            errors="surrogatepass",
        )
    return "path-sha256:" + hashlib.sha256(raw_path).hexdigest()


def _sort_key(relative_path: str) -> tuple[str, str]:
    normalized = _canonical_relative_path(relative_path)
    return normalized.casefold(), normalized


def _skipped_sort_key(
    value: SkippedVideo | Mapping[str, object],
) -> tuple[int, str, str]:
    if isinstance(value, SkippedVideo):
        relative_path = value.relative_path
        path_token = value.path_token
    else:
        relative_path = value.get("relativePath")
        path_token = value.get("pathToken")
    if isinstance(relative_path, str):
        folded, original = _sort_key(relative_path)
        return 0, folded, original
    if isinstance(path_token, str):
        return 1, path_token, path_token
    return 2, "", ""


def _is_reparse_point(file_stat: os.stat_result) -> bool:
    attributes = getattr(file_stat, "st_file_attributes", 0)
    marker = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(marker and attributes & marker)


def _identity_from_stat(file_stat: os.stat_result) -> FileIdentity:
    return FileIdentity(
        device_id=file_stat.st_dev,
        file_id=file_stat.st_ino,
        byte_size=file_stat.st_size,
        mtime_ns=file_stat.st_mtime_ns,
    )


def _windows_open_handle(
    path: Path,
    *,
    desired_access: int,
    share_mode: int,
    directory: bool,
) -> int:
    flags = _FILE_FLAG_OPEN_REPARSE_POINT
    flags |= (
        _FILE_FLAG_BACKUP_SEMANTICS
        if directory
        else _FILE_ATTRIBUTE_NORMAL | _FILE_FLAG_SEQUENTIAL_SCAN
    )
    handle = _CREATE_FILE_W(
        str(path),
        desired_access,
        share_mode,
        None,
        _OPEN_EXISTING,
        flags,
        None,
    )
    if handle == _INVALID_HANDLE_VALUE:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle


def _windows_identity_from_handle(
    handle: int,
    *,
    directory: bool,
) -> FileIdentity:
    information = _WindowsHandleInformation()
    if not _GET_FILE_INFORMATION(handle, ctypes.byref(information)):
        raise ctypes.WinError(ctypes.get_last_error())
    attributes = information.dwFileAttributes
    if attributes & _FILE_ATTRIBUTE_REPARSE_POINT:
        raise OSError("reparse points are not valid catalog sources")
    is_directory = bool(attributes & _FILE_ATTRIBUTE_DIRECTORY)
    if is_directory != directory:
        raise OSError("source type changed during catalog scan")
    file_time_ticks = (
        information.ftLastWriteTime.dwHighDateTime << 32
    ) | information.ftLastWriteTime.dwLowDateTime
    return FileIdentity(
        device_id=information.dwVolumeSerialNumber,
        file_id=(
            (information.nFileIndexHigh << 32)
            | information.nFileIndexLow
        ),
        byte_size=(
            (information.nFileSizeHigh << 32)
            | information.nFileSizeLow
        ),
        mtime_ns=(
            file_time_ticks - _WINDOWS_EPOCH_OFFSET_TICKS
        )
        * 100,
    )


def _identity_from_path(
    path: Path,
    *,
    directory: bool = False,
) -> FileIdentity:
    if os.name == "nt":
        handle = _windows_open_handle(
            path,
            desired_access=0,
            share_mode=(
                _FILE_SHARE_READ
                | _FILE_SHARE_WRITE
                | _FILE_SHARE_DELETE
            ),
            directory=directory,
        )
        try:
            return _windows_identity_from_handle(
                handle,
                directory=directory,
            )
        finally:
            _CLOSE_HANDLE(handle)

    file_stat = path.lstat()
    if stat.S_ISLNK(file_stat.st_mode):
        raise OSError("symbolic links are not valid catalog sources")
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(file_stat.st_mode):
        raise OSError("source type changed during catalog scan")
    return _identity_from_stat(file_stat)


def _identity_from_fd(
    file_descriptor: int,
    *,
    directory: bool = False,
) -> FileIdentity:
    if os.name == "nt":
        return _windows_identity_from_handle(
            msvcrt.get_osfhandle(file_descriptor),
            directory=directory,
        )
    file_stat = os.fstat(file_descriptor)
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(file_stat.st_mode):
        raise OSError("source type changed during catalog scan")
    return _identity_from_stat(file_stat)


def _same_file_object(
    left: FileIdentity,
    right: FileIdentity,
) -> bool:
    return (
        left.device_id == right.device_id
        and left.file_id == right.file_id
    )


def _open_posix_entry(
    parent_file_descriptor: int,
    name: str,
    snapshot_stat: os.stat_result,
    *,
    directory: bool,
) -> tuple[int, FileIdentity]:
    no_follow = getattr(os, "O_NOFOLLOW", None)
    if no_follow is None:
        raise OSError("O_NOFOLLOW is unavailable")
    flags = os.O_RDONLY | no_follow | getattr(os, "O_CLOEXEC", 0)
    if directory:
        directory_flag = getattr(os, "O_DIRECTORY", None)
        if directory_flag is None:
            raise OSError("O_DIRECTORY is unavailable")
        flags |= directory_flag

    current_stat = os.stat(
        name,
        dir_fd=parent_file_descriptor,
        follow_symlinks=False,
    )
    snapshot_identity = _identity_from_stat(snapshot_stat)
    current_identity = _identity_from_stat(current_stat)
    if not _same_file_object(snapshot_identity, current_identity):
        raise SourceChangedDuringScan(
            "directory entry changed during catalog scan"
        )
    expected_type = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected_type(current_stat.st_mode):
        raise SourceChangedDuringScan(
            "directory entry changed during catalog scan"
        )

    file_descriptor = os.open(
        name,
        flags,
        dir_fd=parent_file_descriptor,
    )
    try:
        opened_stat = os.fstat(file_descriptor)
        if not expected_type(opened_stat.st_mode):
            raise SourceChangedDuringScan(
                "directory entry changed during catalog scan"
            )
        opened_identity = _identity_from_stat(opened_stat)
        if not _same_file_object(current_identity, opened_identity):
            raise SourceChangedDuringScan(
                "directory entry changed during catalog scan"
            )
        if not directory and (
            opened_identity.byte_size != current_identity.byte_size
            or opened_identity.mtime_ns != current_identity.mtime_ns
        ):
            raise SourceChangedDuringScan(
                "source file changed during catalog scan"
            )
        return file_descriptor, opened_identity
    except BaseException:
        os.close(file_descriptor)
        raise


class SourceGuard(AbstractContextManager["SourceGuard"]):
    """Hold a no-follow read handle across hashing and probing."""

    def __init__(self, item: DiscoveredVideo):
        self.item = item
        self.identity: FileIdentity | None = None
        self._stream: BinaryIO | None = None

    def __enter__(self) -> "SourceGuard":
        try:
            if os.name == "nt":
                handle = _windows_open_handle(
                    self.item.path,
                    desired_access=_GENERIC_READ,
                    share_mode=_FILE_SHARE_READ,
                    directory=False,
                )
                try:
                    file_descriptor = msvcrt.open_osfhandle(
                        handle,
                        os.O_RDONLY | os.O_BINARY,
                    )
                except BaseException:
                    _CLOSE_HANDLE(handle)
                    raise
            else:
                flags = os.O_RDONLY
                flags |= getattr(os, "O_CLOEXEC", 0)
                no_follow = getattr(os, "O_NOFOLLOW", None)
                if no_follow is None:
                    raise OSError("O_NOFOLLOW is unavailable")
                file_descriptor = os.open(
                    self.item.path,
                    flags | no_follow,
                )
            self._stream = os.fdopen(
                file_descriptor,
                "rb",
                closefd=True,
            )
            self.identity = _identity_from_fd(
                self._stream.fileno(),
            )
            expected = self.item.identity
            if expected is not None and self.identity != expected:
                raise SourceChangedDuringScan(
                    "source file changed during catalog scan"
                )
            if (
                self.identity.byte_size != self.item.byte_size
                or self.identity.mtime_ns != self.item.mtime_ns
            ):
                raise SourceChangedDuringScan(
                    "source file changed during catalog scan"
                )
            self.assert_stable()
            return self
        except SourceChangedDuringScan:
            self.close()
            raise
        except OSError:
            self.close()
            raise SourceUnavailable(
                "source file is unavailable"
            ) from None

    def close(self) -> None:
        if self._stream is not None:
            self._stream.close()
            self._stream = None

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        self.close()
        return False

    def assert_stable(self) -> None:
        if self._stream is None or self.identity is None:
            raise SourceUnavailable("source file is unavailable")
        try:
            handle_identity = _identity_from_fd(
                self._stream.fileno(),
            )
            path_identity = _identity_from_path(self.item.path)
        except OSError:
            raise SourceChangedDuringScan(
                "source file changed during catalog scan"
            ) from None
        if (
            handle_identity != self.identity
            or path_identity != self.identity
        ):
            raise SourceChangedDuringScan(
                "source file changed during catalog scan"
            )

    @property
    def file_descriptor(self) -> int:
        if self._stream is None:
            raise SourceUnavailable("source file is unavailable")
        return self._stream.fileno()

    def probe_target(self) -> tuple[Path, tuple[int, ...]]:
        if os.name == "nt":
            return self.item.path, ()
        file_descriptor = self.file_descriptor
        for directory in (Path("/proc/self/fd"), Path("/dev/fd")):
            if directory.is_dir():
                return directory / str(file_descriptor), (file_descriptor,)
        raise SourceUnavailable(
            "safe descriptor path is unavailable"
        )

    def hash_sha256(self) -> str:
        if self._stream is None:
            raise SourceUnavailable("source file is unavailable")
        self._stream.seek(0)
        return f"sha256:{_stream_sha256(self._stream)}"


def open_source_guard(item: DiscoveredVideo) -> SourceGuard:
    """Open a stable read guard for one discovered video."""
    return SourceGuard(item)


class DirectoryGuard(AbstractContextManager["DirectoryGuard"]):
    """Hold and verify a no-follow directory identity during traversal."""

    def __init__(
        self,
        path: Path,
        *,
        file_descriptor: int | None = None,
        expected_identity: FileIdentity | None = None,
    ):
        self.path = path
        self.identity: FileIdentity | None = None
        self._handle: int | None = None
        self._file_descriptor = file_descriptor
        self._expected_identity = expected_identity

    def __enter__(self) -> "DirectoryGuard":
        try:
            if os.name == "nt":
                self._handle = _windows_open_handle(
                    self.path,
                    desired_access=(
                        _FILE_LIST_DIRECTORY | _FILE_READ_ATTRIBUTES
                    ),
                    share_mode=(
                        _FILE_SHARE_READ | _FILE_SHARE_WRITE
                    ),
                    directory=True,
                )
                self.identity = _windows_identity_from_handle(
                    self._handle,
                    directory=True,
                )
            else:
                if self._file_descriptor is None:
                    no_follow = getattr(os, "O_NOFOLLOW", None)
                    directory_flag = getattr(os, "O_DIRECTORY", None)
                    if no_follow is None or directory_flag is None:
                        raise OSError(
                            "safe directory handles are unavailable"
                        )
                    self._file_descriptor = os.open(
                        self.path,
                        os.O_RDONLY
                        | no_follow
                        | directory_flag
                        | getattr(os, "O_CLOEXEC", 0),
                    )
                self.identity = _identity_from_fd(
                    self._file_descriptor,
                    directory=True,
                )
                if (
                    self._expected_identity is not None
                    and not _same_file_object(
                        self.identity,
                        self._expected_identity,
                    )
                ):
                    raise SourceChangedDuringScan(
                        "directory changed during catalog scan"
                    )
            self.assert_stable()
            return self
        except SourceChangedDuringScan:
            self.close()
            raise
        except OSError:
            self.close()
            raise SourceUnavailable(
                "directory is unavailable"
            ) from None

    @property
    def scandir_target(self):
        if os.name == "nt":
            return self.path
        if self._file_descriptor is None:
            raise SourceUnavailable("directory is unavailable")
        return self._file_descriptor

    @property
    def file_descriptor(self) -> int | None:
        return self._file_descriptor

    def assert_stable(self) -> None:
        if self.identity is None:
            raise SourceUnavailable("directory is unavailable")
        try:
            if os.name == "nt":
                if self._handle is None:
                    raise OSError("directory handle is closed")
                handle_identity = _windows_identity_from_handle(
                    self._handle,
                    directory=True,
                )
            else:
                if self._file_descriptor is None:
                    raise OSError("directory handle is closed")
                handle_identity = _identity_from_fd(
                    self._file_descriptor,
                    directory=True,
                )
            path_identity = (
                _identity_from_path(self.path, directory=True)
                if os.name == "nt"
                else handle_identity
            )
        except OSError:
            raise SourceChangedDuringScan(
                "directory changed during catalog scan"
            ) from None
        if (
            not _same_file_object(handle_identity, self.identity)
            or not _same_file_object(path_identity, self.identity)
        ):
            raise SourceChangedDuringScan(
                "directory changed during catalog scan"
            )

    def close(self) -> None:
        if self._handle is not None:
            _CLOSE_HANDLE(self._handle)
            self._handle = None
        if self._file_descriptor is not None:
            os.close(self._file_descriptor)
            self._file_descriptor = None

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        self.close()
        return False


def open_directory_guard(path: Path) -> DirectoryGuard:
    """Open a stable no-follow guard for a directory."""
    return DirectoryGuard(path)


def _windows_directory_components(path: Path) -> tuple[Path, ...]:
    absolute = Path(os.path.abspath(os.fspath(path)))
    parts = absolute.parts
    if not parts or not absolute.anchor:
        raise CatalogError("video root must be an absolute directory")
    current = Path(absolute.anchor)
    components = [current]
    for part in parts[1:]:
        current = current / part
        components.append(current)
    return tuple(components)


class DirectoryGuardChain(
    AbstractContextManager["DirectoryGuardChain"]
):
    """Hold every nominal Windows ancestor against rename or reparse."""

    def __init__(self, root: Path):
        self.root = root
        self._guards: list[DirectoryGuard] = []

    @property
    def root_guard(self) -> DirectoryGuard:
        if not self._guards:
            raise SourceUnavailable("directory guard chain is unavailable")
        return self._guards[-1]

    def __enter__(self) -> "DirectoryGuardChain":
        if os.name != "nt":
            raise CatalogError(
                "directory guard chains are only available on Windows"
            )
        try:
            for component in _windows_directory_components(self.root):
                component_stat = component.lstat()
                if (
                    stat.S_ISLNK(component_stat.st_mode)
                    or _is_reparse_point(component_stat)
                    or not stat.S_ISDIR(component_stat.st_mode)
                ):
                    raise CatalogError(
                        "video root ancestors must be ordinary directories"
                    )
                observed_identity = _identity_from_path(
                    component,
                    directory=True,
                )
                guard = DirectoryGuard(component)
                guard.__enter__()
                self._guards.append(guard)
                if (
                    not isinstance(guard.identity, FileIdentity)
                    or not _same_file_object(
                        guard.identity,
                        observed_identity,
                    )
                ):
                    raise SourceChangedDuringScan(
                        "directory changed during guard-chain creation"
                    )
            self.assert_stable()
            return self
        except BaseException:
            self.close()
            raise

    def assert_stable(self) -> None:
        if not self._guards:
            raise SourceUnavailable("directory guard chain is unavailable")
        for guard in self._guards:
            guard.assert_stable()

    def close(self) -> None:
        while self._guards:
            self._guards.pop().close()

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        self.close()
        return False


def open_directory_guard_chain(root: Path) -> DirectoryGuardChain:
    """Open and hold all nominal Windows root ancestors."""
    return DirectoryGuardChain(root)


def _scan_directory(
    root: Path,
    directory: Path,
    relative_directory: str,
    *,
    directory_guard,
    directory_guard_factory,
    directory_lifecycle_hook,
    mp4_candidates: list[DiscoveredVideo],
    mp4_relative_paths: list[str],
    skipped: list[SkippedVideo],
) -> None:
    try:
        directory_guard.assert_stable()
        with os.scandir(directory_guard.scandir_target) as entries:
            snapshot = list(entries)
        directory_guard.assert_stable()
    except (OSError, SourceChangedDuringScan, SourceUnavailable):
        skipped.append(
            SkippedVideo(
                path=directory,
                relative_path=relative_directory or ".",
                stage="discovery",
                reason="directory-unavailable",
                error="directory could not be scanned",
            )
        )
        return

    for entry in snapshot:
        relative_path = _relative_posix(relative_directory, entry.name)
        path = directory / entry.name
        extension = Path(entry.name).suffix.casefold()
        parent_file_descriptor = getattr(
            directory_guard,
            "file_descriptor",
            None,
        )
        try:
            _canonical_relative_path(relative_path)
        except CatalogError:
            skipped.append(
                SkippedVideo(
                    path=None,
                    relative_path=None,
                    stage="discovery",
                    reason="unsupported-path-encoding",
                    path_token=_unsupported_path_token(relative_path),
                )
            )
            continue
        if extension == ".mp4":
            mp4_relative_paths.append(relative_path)
        try:
            file_stat = entry.stat(follow_symlinks=False)
            if entry.is_symlink() or _is_reparse_point(file_stat):
                skipped.append(
                    SkippedVideo(
                        path=path,
                        relative_path=relative_path,
                        stage="discovery",
                        reason="symlink-or-reparse-point",
                    )
                )
                continue
            if stat.S_ISDIR(file_stat.st_mode):
                try:
                    if directory_lifecycle_hook is not None:
                        directory_lifecycle_hook(
                            "before-directory",
                            path,
                        )
                    if parent_file_descriptor is not None:
                        child_file_descriptor, observed_identity = (
                            _open_posix_entry(
                                parent_file_descriptor,
                                entry.name,
                                file_stat,
                                directory=True,
                            )
                        )
                        child_context = DirectoryGuard(
                            path,
                            file_descriptor=child_file_descriptor,
                            expected_identity=observed_identity,
                        )
                    else:
                        observed_identity = _identity_from_path(
                            path,
                            directory=True,
                        )
                        child_context = directory_guard_factory(path)
                    with child_context as child_guard:
                        if (
                            not isinstance(
                                child_guard.identity,
                                FileIdentity,
                            )
                            or not _same_file_object(
                                child_guard.identity,
                                observed_identity,
                            )
                        ):
                            raise SourceChangedDuringScan(
                                "directory changed during catalog scan"
                            )
                        _scan_directory(
                            root,
                            path,
                            relative_path,
                            directory_guard=child_guard,
                            directory_guard_factory=(
                                directory_guard_factory
                            ),
                            directory_lifecycle_hook=(
                                directory_lifecycle_hook
                            ),
                            mp4_candidates=mp4_candidates,
                            mp4_relative_paths=mp4_relative_paths,
                            skipped=skipped,
                        )
                        child_guard.assert_stable()
                except SourceChangedDuringScan:
                    skipped.append(
                        SkippedVideo(
                            path=path,
                            relative_path=relative_path,
                            stage="discovery",
                            reason="directory-changed-during-scan",
                            error=(
                                "directory changed during catalog scan"
                            ),
                        )
                    )
                except (OSError, SourceUnavailable):
                    skipped.append(
                        SkippedVideo(
                            path=path,
                            relative_path=relative_path,
                            stage="discovery",
                            reason="directory-unavailable",
                            error="directory could not be scanned",
                        )
                    )
                continue
            if not stat.S_ISREG(file_stat.st_mode):
                skipped.append(
                    SkippedVideo(
                        path=path,
                        relative_path=relative_path,
                        stage="discovery",
                        reason="unsupported-entry",
                    )
                )
                continue
        except OSError:
            skipped.append(
                SkippedVideo(
                    path=path,
                    relative_path=relative_path,
                    stage="discovery",
                    reason="file-unavailable",
                    error="source file could not be inspected",
                )
            )
            continue

        if extension in TEMPORARY_EXTENSIONS:
            skipped.append(
                SkippedVideo(
                    path=path,
                    relative_path=relative_path,
                    stage="discovery",
                    reason="temporary-extension",
                )
            )
            continue
        if extension != ".mp4":
            skipped.append(
                SkippedVideo(
                    path=path,
                    relative_path=relative_path,
                    stage="discovery",
                    reason="unsupported-extension",
                )
            )
            continue
        try:
            if parent_file_descriptor is not None:
                file_descriptor, identity = _open_posix_entry(
                    parent_file_descriptor,
                    entry.name,
                    file_stat,
                    directory=False,
                )
                os.close(file_descriptor)
            else:
                identity = _identity_from_path(path)
        except SourceChangedDuringScan:
            skipped.append(
                SkippedVideo(
                    path=path,
                    relative_path=relative_path,
                    stage="discovery",
                    reason="changed-during-scan",
                    error="source file changed during catalog scan",
                )
            )
            continue
        except OSError:
            skipped.append(
                SkippedVideo(
                    path=path,
                    relative_path=relative_path,
                    stage="discovery",
                    reason="file-unavailable",
                    error="source file could not be inspected",
                )
            )
            continue
        if (
            identity.byte_size != file_stat.st_size
            or identity.mtime_ns != file_stat.st_mtime_ns
        ):
            skipped.append(
                SkippedVideo(
                    path=path,
                    relative_path=relative_path,
                    stage="discovery",
                    reason="changed-during-scan",
                    error="source file changed during catalog scan",
                )
            )
            continue
        mp4_candidates.append(
            DiscoveredVideo(
                path=path,
                relative_path=relative_path,
                byte_size=identity.byte_size,
                mtime_ns=identity.mtime_ns,
                identity=identity,
            )
        )


def _reject_casefold_collisions(
    items: list[DiscoveredVideo | str],
) -> None:
    relative_paths = sorted(
        (
            _canonical_relative_path(item.relative_path)
            if isinstance(item, DiscoveredVideo)
            else _canonical_relative_path(item)
            for item in items
        ),
        key=_sort_key,
    )
    previous: str | None = None
    for relative_path in relative_paths:
        if (
            previous is not None
            and previous.casefold() == relative_path.casefold()
        ):
            raise CatalogError(
                "video paths collide under Unicode case-insensitive matching"
            )
        previous = relative_path


def video_id_for_relative_path(relative_path: str) -> str:
    """Derive a stable ID from a canonical POSIX relative path."""
    if (
        not isinstance(relative_path, str)
        or not relative_path
        or "\\" in relative_path
        or relative_path.startswith("/")
    ):
        raise CatalogError("relative video path is invalid")
    normalized = _canonical_relative_path(relative_path)
    parts = normalized.split("/")
    if (
        any(part in {"", ".", ".."} for part in parts)
        or (len(parts[0]) >= 2 and parts[0][1] == ":")
    ):
        raise CatalogError("relative video path is invalid")
    try:
        digest = hashlib.sha256(
            normalized.casefold().encode("utf-8")
        ).hexdigest()
    except UnicodeEncodeError:
        raise CatalogError(
            "relative video path encoding is unsupported"
        ) from None
    return f"video-{digest[:16]}"


def _stream_sha256(
    stream: BinaryIO,
    *,
    chunk_size: int = HASH_CHUNK_SIZE,
) -> str:
    if (
        not isinstance(chunk_size, int)
        or isinstance(chunk_size, bool)
        or chunk_size <= 0
    ):
        raise CatalogError("hash chunk size must be a positive integer")
    digest = hashlib.sha256()
    while True:
        chunk = stream.read(chunk_size)
        if not chunk:
            return digest.hexdigest()
        digest.update(chunk)


def _stream_sha256_path(path: Path) -> str:
    with path.open("rb") as stream:
        return _stream_sha256(stream)


def _matches_discovered_state(
    file_stat: os.stat_result,
    item: DiscoveredVideo,
) -> bool:
    return (
        file_stat.st_size == item.byte_size
        and file_stat.st_mtime_ns == item.mtime_ns
    )


def hash_discovered_video(item: DiscoveredVideo) -> str:
    """Hash through a stable no-follow source guard."""
    with open_source_guard(item) as guard:
        guard.assert_stable()
        digest = guard.hash_sha256()
        guard.assert_stable()
        return digest


def _bounded_numeric_text(
    value: object,
    *,
    pattern: re.Pattern[str],
) -> str | None:
    if isinstance(value, bool) or not isinstance(
        value,
        (str, int, float, Decimal),
    ):
        return None
    text = str(value)
    if (
        not text
        or len(text) > MAX_NUMERIC_TEXT_LENGTH
        or pattern.fullmatch(text) is None
    ):
        return None
    return text


def _duration_ms(value: object) -> int | None:
    text = _bounded_numeric_text(value, pattern=_DECIMAL_PATTERN)
    if text is None:
        return None
    try:
        seconds = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    if (
        not seconds.is_finite()
        or seconds < 0
        or seconds > Decimal(MAX_DURATION_MS) / 1000
    ):
        return None
    try:
        milliseconds = int(
            (seconds * 1000).quantize(
                Decimal("1"),
                rounding=ROUND_HALF_UP,
            )
        )
    except (DecimalException, OverflowError, ValueError):
        return None
    if milliseconds > MAX_DURATION_MS:
        return None
    return milliseconds


def _positive_integer(
    value: object,
    *,
    maximum: int | None = None,
) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        parsed = value
    elif (
        isinstance(value, str)
        and len(value) <= MAX_NUMERIC_TEXT_LENGTH
        and _UNSIGNED_INTEGER_PATTERN.fullmatch(value) is not None
    ):
        parsed = int(value)
    else:
        return None
    if parsed <= 0 or (maximum is not None and parsed > maximum):
        return None
    return parsed


def _non_negative_integer(
    value: object,
    *,
    maximum: int | None = None,
) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        parsed = value
    elif (
        isinstance(value, str)
        and len(value) <= MAX_NUMERIC_TEXT_LENGTH
        and _UNSIGNED_INTEGER_PATTERN.fullmatch(value) is not None
    ):
        parsed = int(value)
    else:
        return None
    if parsed < 0 or (maximum is not None and parsed > maximum):
        return None
    return parsed


def _binary_disposition_flag(value: object) -> int | None:
    parsed = _non_negative_integer(value, maximum=1)
    return parsed


def _frame_rate(value: object) -> dict[str, int] | None:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    text = str(value)
    if (
        len(text) > MAX_NUMERIC_TEXT_LENGTH
        or _FRAME_RATE_PATTERN.fullmatch(text) is None
    ):
        return None
    try:
        if "/" in text:
            numerator_text, denominator_text = text.split("/", 1)
            numerator = int(numerator_text)
            denominator = int(denominator_text)
            if (
                numerator > MAX_FRAME_RATE_COMPONENT
                or denominator > MAX_FRAME_RATE_COMPONENT
            ):
                return None
            rate = Fraction(numerator, denominator)
        else:
            rate = Fraction(Decimal(text))
    except (
        DecimalException,
        OverflowError,
        ValueError,
        ZeroDivisionError,
    ):
        return None
    if (
        rate.numerator <= 0
        or rate.denominator <= 0
        or rate.numerator > MAX_FRAME_RATE_COMPONENT
        or rate.denominator > MAX_FRAME_RATE_COMPONENT
        or rate > MAX_FRAME_RATE
    ):
        return None
    return {
        "numerator": rate.numerator,
        "denominator": rate.denominator,
    }


def _optional_text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _safe_machine_token(
    value: object,
    *,
    pattern: re.Pattern[str],
) -> str | None:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        return None
    return value


def _safe_human_text(
    value: object,
    *,
    max_length: int,
) -> str | None:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > max_length
        or _ABSOLUTE_PATH_PATTERN.search(value)
        or _POSIX_ABSOLUTE_TOKEN_PATTERN.search(value)
        or _TILDE_PATH_TOKEN_PATTERN.search(value)
        or _URL_PATTERN.search(value)
        or any(
            ord(character) < 32 or ord(character) == 127
            for character in value
        )
    ):
        return None
    text = value.strip()
    if text.startswith(("/", "~/")):
        return None
    return text or None


def _public_tags(value: object) -> dict[str, str]:
    return {}


def _validate_metadata_resources(document: object) -> None:
    stack: list[tuple[object, int]] = [(document, 0)]
    node_count = 0
    while stack:
        value, depth = stack.pop()
        node_count += 1
        if node_count > MAX_METADATA_NODES or depth > MAX_METADATA_DEPTH:
            raise ProbeFailure(
                "invalid-video-metadata",
                "ffprobe metadata is invalid",
            )
        if isinstance(value, str):
            if len(value) > MAX_METADATA_STRING_LENGTH:
                raise ProbeFailure(
                    "invalid-video-metadata",
                    "ffprobe metadata is invalid",
                )
            continue
        if isinstance(value, Mapping):
            if len(value) > MAX_METADATA_FIELDS:
                raise ProbeFailure(
                    "invalid-video-metadata",
                    "ffprobe metadata is invalid",
                )
            for key, item in value.items():
                if (
                    not isinstance(key, str)
                    or len(key) > MAX_METADATA_STRING_LENGTH
                ):
                    raise ProbeFailure(
                        "invalid-video-metadata",
                        "ffprobe metadata is invalid",
                    )
                stack.append((item, depth + 1))
            continue
        if isinstance(value, list):
            if len(value) > MAX_STREAM_COUNT:
                raise ProbeFailure(
                    "invalid-video-metadata",
                    "ffprobe metadata is invalid",
                )
            stack.extend((item, depth + 1) for item in value)


def _parse_ffprobe_metadata(document: object) -> dict[str, object]:
    _validate_metadata_resources(document)
    if not isinstance(document, Mapping):
        raise ProbeFailure(
            "invalid-video-metadata",
            "ffprobe metadata is invalid",
        )
    streams = document.get("streams")
    if not isinstance(streams, list):
        raise ProbeFailure(
            "invalid-video-metadata",
            "ffprobe metadata is invalid",
        )
    declared_stream_indexes: set[int] = set()
    for stream in streams:
        if not isinstance(stream, Mapping):
            raise ProbeFailure(
                "invalid-video-metadata",
                "ffprobe metadata is invalid",
            )
        stream_index = _non_negative_integer(
            stream.get("index"),
            maximum=(2**31) - 1,
        )
        if (
            stream_index is None
            or stream_index in declared_stream_indexes
        ):
            raise ProbeFailure(
                "invalid-video-metadata",
                "ffprobe metadata is invalid",
            )
        declared_stream_indexes.add(stream_index)
    video_streams = [
        stream
        for stream in streams
        if isinstance(stream, Mapping)
        and stream.get("codec_type") == "video"
    ]
    if not video_streams:
        raise ProbeFailure(
            "no-video-stream",
            "source contains no video stream",
        )

    playable_video_streams: list[
        tuple[int, int, int, Mapping[str, object], dict[str, int], str]
    ] = []
    saw_invalid_playable_candidate = False
    for stream in video_streams:
        stream_index = _non_negative_integer(
            stream.get("index"),
            maximum=(2**31) - 1,
        )
        disposition = stream.get("disposition", {})
        if stream_index is None or not isinstance(disposition, Mapping):
            saw_invalid_playable_candidate = True
            continue
        flags: dict[str, int] = {}
        for field in ("default", "attached_pic", "still_image"):
            flag = _binary_disposition_flag(disposition.get(field, 0))
            if flag is None:
                flags = {}
                break
            flags[field] = flag
        if not flags:
            saw_invalid_playable_candidate = True
            continue
        if flags["attached_pic"] or flags["still_image"]:
            continue
        width = _positive_integer(
            stream.get("width"),
            maximum=MAX_DIMENSION,
        )
        height = _positive_integer(
            stream.get("height"),
            maximum=MAX_DIMENSION,
        )
        frame_rate = _frame_rate(stream.get("avg_frame_rate"))
        video_codec = _safe_machine_token(
            stream.get("codec_name"),
            pattern=_CODEC_TOKEN_PATTERN,
        )
        if (
            width is None
            or height is None
            or frame_rate is None
            or video_codec is None
        ):
            saw_invalid_playable_candidate = True
            continue
        playable_video_streams.append(
            (
                -flags["default"],
                -(width * height),
                stream_index,
                stream,
                frame_rate,
                video_codec,
            )
        )
    if not playable_video_streams:
        if saw_invalid_playable_candidate:
            raise ProbeFailure(
                "invalid-video-metadata",
                "ffprobe video metadata is invalid",
            )
        raise ProbeFailure(
            "no-video-stream",
            "source contains no playable video stream",
        )
    (
        _,
        _,
        selected_video_stream_index,
        video_stream,
        frame_rate,
        video_codec,
    ) = min(playable_video_streams)
    width = _positive_integer(
        video_stream.get("width"),
        maximum=MAX_DIMENSION,
    )
    height = _positive_integer(
        video_stream.get("height"),
        maximum=MAX_DIMENSION,
    )

    format_data = document.get("format")
    if not isinstance(format_data, Mapping):
        format_data = {}
    duration_ms = _duration_ms(format_data.get("duration"))
    if duration_ms is None:
        duration_ms = _duration_ms(video_stream.get("duration"))
    if duration_ms is None:
        raise ProbeFailure(
            "invalid-video-metadata",
            "ffprobe duration metadata is invalid",
        )

    audio_streams: list[dict[str, object]] = []
    for stream in streams:
        if (
            not isinstance(stream, Mapping)
            or stream.get("codec_type") != "audio"
        ):
            continue
        codec = _safe_machine_token(
            stream.get("codec_name"),
            pattern=_CODEC_TOKEN_PATTERN,
        )
        if codec is None:
            raise ProbeFailure(
                "invalid-video-metadata",
                "ffprobe audio metadata is invalid",
            )
        audio: dict[str, object] = {"codec": codec}
        if "channels" in stream:
            channels = _positive_integer(
                stream.get("channels"),
                maximum=MAX_AUDIO_CHANNELS,
            )
            if channels is None:
                raise ProbeFailure(
                    "invalid-video-metadata",
                    "ffprobe audio metadata is invalid",
                )
            audio["channels"] = channels
        if "sample_rate" in stream:
            sample_rate = _positive_integer(
                stream.get("sample_rate"),
                maximum=MAX_SAMPLE_RATE_HZ,
            )
            if sample_rate is None:
                raise ProbeFailure(
                    "invalid-video-metadata",
                    "ffprobe audio metadata is invalid",
                )
            audio["sampleRateHz"] = sample_rate
        if "tags" in stream:
            stream_tags = stream.get("tags")
            if not isinstance(stream_tags, Mapping):
                raise ProbeFailure(
                    "invalid-video-metadata",
                    "ffprobe audio metadata is invalid",
                )
            normalized_tags = {
                key.casefold(): tag_value
                for key, tag_value in stream_tags.items()
                if isinstance(key, str)
            }
            language = _safe_machine_token(
                normalized_tags.get("language"),
                pattern=_LANGUAGE_TOKEN_PATTERN,
            )
            if language is not None:
                audio["language"] = language
        audio_streams.append(audio)

    container: dict[str, object] = {}
    format_name = _safe_machine_token(
        format_data.get("format_name"),
        pattern=_FORMAT_TOKEN_PATTERN,
    )
    raw_format_long_name = format_data.get("format_long_name")
    format_long_name = (
        raw_format_long_name
        if raw_format_long_name in _KNOWN_FORMAT_LONG_NAMES
        else None
    )
    if format_name is None:
        raise ProbeFailure(
            "invalid-video-metadata",
            "ffprobe container metadata is invalid",
        )
    container["formatName"] = format_name
    if format_long_name is not None:
        container["formatLongName"] = format_long_name
    container["tags"] = _public_tags(format_data.get("tags"))

    return {
        "durationMs": duration_ms,
        "selectedVideoStreamIndex": selected_video_stream_index,
        "width": width,
        "height": height,
        "frameRate": frame_rate,
        "videoCodec": video_codec,
        "audioCodec": (
            audio_streams[0].get("codec") if audio_streams else None
        ),
        "audioStreams": audio_streams,
        "container": container,
    }


def parse_ffprobe_metadata(document: object) -> dict[str, object]:
    """Parse a safe public projection from ffprobe JSON."""
    try:
        return _parse_ffprobe_metadata(document)
    except ProbeFailure:
        raise
    except (
        DecimalException,
        OverflowError,
        RecursionError,
        TypeError,
        ValueError,
        ZeroDivisionError,
    ):
        raise ProbeFailure(
            "invalid-video-metadata",
            "ffprobe metadata is invalid",
        ) from None


def probe_video_metadata(
    item: DiscoveredVideo,
    tools: MediaTools,
    *,
    pass_fds: tuple[int, ...] = (),
) -> dict[str, object]:
    """Run ffprobe for one source and return validated public metadata."""
    source = str(item.path)
    try:
        arguments = [
            str(tools.ffprobe),
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            source,
        ]
        runner_options: dict[str, object] = {
            "stdout_limit": FFPROBE_STDOUT_LIMIT_BYTES,
            "stderr_limit": FFPROBE_STDERR_LIMIT_BYTES,
            "secret_values": (source,),
        }
        if pass_fds:
            runner_options["pass_fds"] = pass_fds
        result = run_media_command_limited(
            arguments,
            **runner_options,
        )
    except VideoToolError:
        raise ProbeFailure(
            "ffprobe-failed",
            "ffprobe could not inspect source",
        ) from None
    try:
        stdout = result.stdout.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise ProbeFailure(
            "invalid-ffprobe-json",
            "ffprobe returned invalid JSON",
        ) from None
    try:
        document = json.loads(stdout)
    except (
        json.JSONDecodeError,
        OverflowError,
        RecursionError,
        TypeError,
        ValueError,
    ):
        raise ProbeFailure(
            "invalid-ffprobe-json",
            "ffprobe returned invalid JSON",
        ) from None
    return parse_ffprobe_metadata(document)


def _processing_skip(
    item: DiscoveredVideo,
    *,
    stage: str,
    reason: str,
) -> dict[str, object]:
    skipped: dict[str, object] = {
        "relativePath": item.relative_path,
        "stage": stage,
        "reason": reason,
    }
    if stage == "probe":
        skipped["probe"] = {
            "status": "failed",
            "reason": reason,
        }
    return skipped


def _duplicate_content_metadata(
    videos: list[dict[str, object]],
) -> list[dict[str, object]]:
    by_digest: dict[str, list[dict[str, object]]] = {}
    for video in videos:
        digest = video["contentSha256"]
        assert isinstance(digest, str)
        by_digest.setdefault(digest, []).append(video)

    groups: list[dict[str, object]] = []
    for digest, matching_videos in by_digest.items():
        if len(matching_videos) == 1:
            matching_videos[0]["duplicateContent"] = {
                "status": "unique-content"
            }
            continue
        group_id = f"duplicate-{digest.removeprefix('sha256:')[:16]}"
        video_ids = [video["videoId"] for video in matching_videos]
        for video in matching_videos:
            video["duplicateContent"] = {
                "status": "duplicate-content",
                "groupId": group_id,
            }
        groups.append(
            {
                "groupId": group_id,
                "status": "duplicate-content",
                "contentSha256": digest,
                "videoIds": video_ids,
            }
        )
    groups.sort(key=lambda group: str(group["groupId"]))
    return groups


def _is_non_negative_integer(value: object) -> bool:
    return type(value) is int and value >= 0


def _is_integer(value: object) -> bool:
    return type(value) is int


def _is_positive_integer(value: object) -> bool:
    return type(value) is int and value > 0


def _is_non_empty_string(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_safe_public_text(value: object) -> bool:
    return (
        _safe_human_text(
            value,
            max_length=1_000,
        )
        is not None
    )


def _exact_keys(
    value: dict[str, object],
    expected: set[str],
    *,
    path: str,
    issues: list[str],
) -> None:
    actual = set(value)
    if actual != expected:
        issues.append(f"{path} must contain exactly {sorted(expected)!r}")


def _valid_relative_path(value: object, *, allow_dot: bool = False) -> bool:
    if allow_dot and value == ".":
        return True
    if not isinstance(value, str):
        return False
    try:
        video_id_for_relative_path(value)
    except (CatalogError, UnicodeError):
        return False
    return True


def _validate_source_state(
    video: dict[str, object],
    *,
    path: str,
    issues: list[str],
) -> None:
    state = video.get("sourceState")
    if not isinstance(state, dict):
        issues.append(f"{path}.sourceState must be an object")
        return
    _exact_keys(
        state,
        {
            "identityToken",
            "byteSize",
            "mtimeNs",
            "contentSha256",
        },
        path=f"{path}.sourceState",
        issues=issues,
    )
    identity_token = state.get("identityToken")
    if (
        not isinstance(identity_token, str)
        or _IDENTITY_TOKEN_PATTERN.fullmatch(identity_token) is None
    ):
        issues.append(
            f"{path}.sourceState.identityToken must be an opaque digest"
        )
    if not _is_non_negative_integer(state.get("byteSize")):
        issues.append(
            f"{path}.sourceState.byteSize must be a non-negative integer"
        )
    if not _is_integer(state.get("mtimeNs")):
        issues.append(
            f"{path}.sourceState.mtimeNs must be an integer"
        )
    digest = state.get("contentSha256")
    if not isinstance(digest, str) or not _SHA256_PATTERN.fullmatch(digest):
        issues.append(
            f"{path}.sourceState.contentSha256 must be a valid digest"
        )
    for field in ("byteSize", "mtimeNs", "contentSha256"):
        if state.get(field) != video.get(field):
            issues.append(
                f"{path}.sourceState.{field} must match {path}.{field}"
            )


def _validate_frame_rate(
    value: object,
    *,
    path: str,
    issues: list[str],
) -> None:
    if not isinstance(value, dict):
        issues.append(f"{path} must be an object")
        return
    _exact_keys(
        value,
        {"numerator", "denominator"},
        path=path,
        issues=issues,
    )
    numerator = value.get("numerator")
    denominator = value.get("denominator")
    if (
        not _is_positive_integer(numerator)
        or numerator > MAX_FRAME_RATE_COMPONENT
    ):
        issues.append(f"{path}.numerator must be a positive integer")
    if (
        not _is_positive_integer(denominator)
        or denominator > MAX_FRAME_RATE_COMPONENT
    ):
        issues.append(f"{path}.denominator must be a positive integer")
    if (
        _is_positive_integer(numerator)
        and _is_positive_integer(denominator)
        and Fraction(numerator, denominator) > MAX_FRAME_RATE
    ):
        issues.append(f"{path} must not exceed the maximum frame rate")


def _validate_audio_streams(
    value: object,
    *,
    path: str,
    audio_codec: object,
    issues: list[str],
) -> None:
    if not isinstance(value, list):
        issues.append(f"{path} must be a list")
        return
    if len(value) > MAX_STREAM_COUNT:
        issues.append(f"{path} contains too many streams")
    codecs: list[str] = []
    for index, stream in enumerate(value):
        stream_path = f"{path}[{index}]"
        if not isinstance(stream, dict):
            issues.append(f"{stream_path} must be an object")
            continue
        allowed = {
            "codec",
            "channels",
            "sampleRateHz",
            "language",
        }
        if not set(stream).issubset(allowed):
            issues.append(
                f"{stream_path} contains unsupported audio fields"
            )
        codec = stream.get("codec")
        if (
            _safe_machine_token(
                codec,
                pattern=_CODEC_TOKEN_PATTERN,
            )
            is None
        ):
            issues.append(f"{stream_path}.codec must be a safe codec token")
        else:
            codecs.append(codec)
        numeric_limits = {
            "channels": MAX_AUDIO_CHANNELS,
            "sampleRateHz": MAX_SAMPLE_RATE_HZ,
        }
        for field, maximum in numeric_limits.items():
            field_value = stream.get(field)
            if field in stream and (
                not _is_positive_integer(field_value)
                or field_value > maximum
            ):
                issues.append(
                    f"{stream_path}.{field} must be a reasonable "
                    "positive integer"
                )
        if "language" in stream and _safe_machine_token(
            stream.get("language"),
            pattern=_LANGUAGE_TOKEN_PATTERN,
        ) is None:
            issues.append(
                f"{stream_path}.language must be a safe language token"
            )
    expected_audio_codec = codecs[0] if codecs else None
    if audio_codec != expected_audio_codec:
        issues.append(
            f"{path.rsplit('.', 1)[0]}.audioCodec must match "
            "the first audio stream codec"
        )


def _validate_container(
    value: object,
    *,
    path: str,
    issues: list[str],
) -> None:
    if not isinstance(value, dict):
        issues.append(f"{path} must be an object")
        return
    allowed = {"formatName", "formatLongName", "tags"}
    if not set(value).issubset(allowed):
        issues.append(f"{path} contains unsupported container fields")
    if (
        _safe_machine_token(
            value.get("formatName"),
            pattern=_FORMAT_TOKEN_PATTERN,
        )
        is None
    ):
        issues.append(f"{path}.formatName must be a safe format token")
    if "formatLongName" in value and _safe_human_text(
        value.get("formatLongName"),
        max_length=512,
    ) is None:
        issues.append(f"{path}.formatLongName must be safe public text")
    elif (
        "formatLongName" in value
        and value.get("formatLongName") not in _KNOWN_FORMAT_LONG_NAMES
    ):
        issues.append(f"{path}.formatLongName is not an approved format name")
    tags = value.get("tags", {})
    if not isinstance(tags, dict):
        issues.append(f"{path}.tags must be an object")
        return
    if tags:
        issues.append(f"{path}.tags must be an empty public projection")


def _validate_video_record(
    video: object,
    *,
    index: int,
    issues: list[str],
) -> tuple[str, str, str] | None:
    path = f"catalog.videos[{index}]"
    if not isinstance(video, dict):
        issues.append(f"{path} must be an object")
        return None
    expected_fields = {
        "videoId",
        "relativePath",
        "contentSha256",
        "byteSize",
        "mtimeNs",
        "sourceState",
        "durationMs",
        "selectedVideoStreamIndex",
        "width",
        "height",
        "frameRate",
        "videoCodec",
        "audioCodec",
        "audioStreams",
        "container",
        "probe",
        "duplicateContent",
    }
    _exact_keys(video, expected_fields, path=path, issues=issues)

    relative_path = video.get("relativePath")
    relative_path_valid = _valid_relative_path(relative_path)
    if not relative_path_valid:
        issues.append(f"{path}.relativePath must be a POSIX relative path")
        expected_video_id = None
    else:
        expected_video_id = video_id_for_relative_path(relative_path)
        if Path(relative_path).suffix.casefold() != ".mp4":
            issues.append(f"{path}.relativePath must end with .mp4")
    video_id = video.get("videoId")
    if not _is_non_empty_string(video_id):
        issues.append(f"{path}.videoId must be a non-empty string")
    elif expected_video_id is not None and video_id != expected_video_id:
        issues.append(f"{path}.videoId must match relativePath")

    digest = video.get("contentSha256")
    if not isinstance(digest, str) or not _SHA256_PATTERN.fullmatch(digest):
        issues.append(f"{path}.contentSha256 must be a valid digest")
    if not _is_non_negative_integer(video.get("byteSize")):
        issues.append(f"{path}.byteSize must be a non-negative integer")
    if not _is_integer(video.get("mtimeNs")):
        issues.append(f"{path}.mtimeNs must be an integer")
    _validate_source_state(video, path=path, issues=issues)

    duration_ms = video.get("durationMs")
    if (
        not _is_non_negative_integer(duration_ms)
        or duration_ms > MAX_DURATION_MS
    ):
        issues.append(
            f"{path}.durationMs must be a reasonable non-negative integer"
        )
    if not _is_non_negative_integer(
        video.get("selectedVideoStreamIndex")
    ) or video.get("selectedVideoStreamIndex") > (2**31) - 1:
        issues.append(
            f"{path}.selectedVideoStreamIndex must be "
            "an integer between 0 and 2147483647"
        )
    for field in ("width", "height"):
        field_value = video.get(field)
        if (
            not _is_positive_integer(field_value)
            or field_value > MAX_DIMENSION
        ):
            issues.append(
                f"{path}.{field} must be a reasonable positive integer"
            )
    _validate_frame_rate(
        video.get("frameRate"),
        path=f"{path}.frameRate",
        issues=issues,
    )
    if (
        _safe_machine_token(
            video.get("videoCodec"),
            pattern=_CODEC_TOKEN_PATTERN,
        )
        is None
    ):
        issues.append(f"{path}.videoCodec must be a safe codec token")
    audio_codec = video.get("audioCodec")
    if audio_codec is not None and _safe_machine_token(
        audio_codec,
        pattern=_CODEC_TOKEN_PATTERN,
    ) is None:
        issues.append(
            f"{path}.audioCodec must be null or a safe codec token"
        )
    _validate_audio_streams(
        video.get("audioStreams"),
        path=f"{path}.audioStreams",
        audio_codec=audio_codec,
        issues=issues,
    )
    _validate_container(
        video.get("container"),
        path=f"{path}.container",
        issues=issues,
    )

    probe = video.get("probe")
    if not isinstance(probe, dict):
        issues.append(f"{path}.probe must be an object")
    else:
        _exact_keys(
            probe,
            {"status"},
            path=f"{path}.probe",
            issues=issues,
        )
        if probe.get("status") != "complete":
            issues.append(f"{path}.probe.status must equal 'complete'")

    duplicate = video.get("duplicateContent")
    if not isinstance(duplicate, dict):
        issues.append(f"{path}.duplicateContent must be an object")

    if (
        isinstance(video_id, str)
        and isinstance(relative_path, str)
        and isinstance(digest, str)
        and relative_path_valid
    ):
        return video_id, relative_path, digest
    return None


def _validate_skipped(
    value: object,
    *,
    issues: list[str],
) -> int:
    if not isinstance(value, list):
        issues.append("catalog.skipped must be a list")
        return 0
    processing_count = 0
    for index, skipped in enumerate(value):
        path = f"catalog.skipped[{index}]"
        if not isinstance(skipped, dict):
            issues.append(f"{path} must be an object")
            continue
        stage = skipped.get("stage")
        reason = skipped.get("reason")
        is_unsupported_path = (
            reason == "unsupported-path-encoding"
        )
        expected_fields = (
            {"stage", "reason", "pathToken"}
            if is_unsupported_path
            else {"relativePath", "stage", "reason"}
        )
        if stage == "probe" and not is_unsupported_path:
            expected_fields.add("probe")
        if set(skipped) != expected_fields:
            issues.append(f"{path} has invalid skipped fields")
        if is_unsupported_path:
            path_token = skipped.get("pathToken")
            if (
                stage != "discovery"
                or not isinstance(path_token, str)
                or _PATH_TOKEN_PATTERN.fullmatch(path_token) is None
            ):
                issues.append(
                    f"{path} must contain a valid discovery pathToken"
                )
        elif not _valid_relative_path(
            skipped.get("relativePath"),
            allow_dot=True,
        ):
            issues.append(
                f"{path}.relativePath must be a POSIX relative path"
            )
        if stage not in _SKIP_REASONS_BY_STAGE:
            issues.append(f"{path}.stage is invalid")
        else:
            if stage != "discovery":
                processing_count += 1
            if reason not in _SKIP_REASONS_BY_STAGE[stage]:
                issues.append(
                    f"{path} has an invalid stage/reason combination"
                )
        if not _is_non_empty_string(reason):
            issues.append(f"{path}.reason must be a non-empty string")

        if not is_unsupported_path:
            relative_path = skipped.get("relativePath")
            extension = (
                Path(relative_path).suffix.casefold()
                if isinstance(relative_path, str)
                else ""
            )
            extension_valid = True
            if stage in {"hashing", "probe"}:
                extension_valid = extension == ".mp4"
            elif stage == "discovery":
                if reason in {"changed-during-scan", "recently-modified"}:
                    extension_valid = extension == ".mp4"
                elif reason == "temporary-extension":
                    extension_valid = extension in TEMPORARY_EXTENSIONS
                elif reason == "unsupported-extension":
                    extension_valid = (
                        extension != ".mp4"
                        and extension not in TEMPORARY_EXTENSIONS
                    )
            if not extension_valid:
                issues.append(
                    f"{path} has an invalid "
                    "stage/reason/extension combination"
                )

        probe = skipped.get("probe")
        if stage == "probe":
            if not isinstance(probe, dict):
                issues.append(f"{path}.probe must be an object")
                continue
            _exact_keys(
                probe,
                {"status", "reason"},
                path=f"{path}.probe",
                issues=issues,
            )
            if probe.get("status") != "failed":
                issues.append(f"{path}.probe.status must equal 'failed'")
            if probe.get("reason") != reason:
                issues.append(
                    f"{path}.probe.reason must match {path}.reason"
                )
        elif "probe" in skipped:
            issues.append(f"{path}.probe is only valid for probe failures")
    return processing_count


def _validate_scan_projection(
    document: dict[str, object],
    skipped: list[object],
    *,
    issues: list[str],
) -> None:
    scan_status = document.get("scanStatus")
    scan_issues = document.get("scanIssues")
    if scan_status not in {"complete", "partial"}:
        issues.append("catalog.scanStatus is invalid")
    if not isinstance(scan_issues, list):
        issues.append("catalog.scanIssues must be a list")
        return
    expected = [
        {
            "relativePath": item.get("relativePath"),
            "reason": item.get("reason"),
        }
        for item in skipped
        if isinstance(item, dict)
        and item.get("stage") == "discovery"
        and item.get("reason") in _DIRECTORY_SCAN_REASONS
    ]
    if scan_issues != expected:
        issues.append(
            "catalog.scanIssues must exactly match directory scan failures"
        )
    expected_status = "partial" if expected else "complete"
    if scan_status != expected_status:
        issues.append(
            f"catalog.scanStatus must equal {expected_status!r}"
        )
    seen: set[str] = set()
    previous_key: tuple[str, str] | None = None
    for index, item in enumerate(scan_issues):
        path = f"catalog.scanIssues[{index}]"
        if not isinstance(item, dict):
            issues.append(f"{path} must be an object")
            continue
        _exact_keys(
            item,
            {"relativePath", "reason"},
            path=path,
            issues=issues,
        )
        relative_path = item.get("relativePath")
        if not _valid_relative_path(relative_path, allow_dot=True):
            issues.append(f"{path}.relativePath is invalid")
            continue
        key = _sort_key(relative_path)
        if key[0] in seen:
            issues.append(f"{path}.relativePath must be unique")
        seen.add(key[0])
        if previous_key is not None and key < previous_key:
            issues.append(
                "catalog.scanIssues must be deterministically sorted"
            )
        previous_key = key
        if item.get("reason") not in _DIRECTORY_SCAN_REASONS:
            issues.append(f"{path}.reason is invalid")


def _validate_duplicate_content(
    videos: list[object],
    groups_value: object,
    *,
    issues: list[str],
) -> int:
    digest_to_videos: dict[str, list[dict[str, object]]] = {}
    for video in videos:
        if not isinstance(video, dict):
            continue
        digest = video.get("contentSha256")
        if isinstance(digest, str):
            digest_to_videos.setdefault(digest, []).append(video)

    expected_groups: dict[str, tuple[str, list[object]]] = {}
    for digest, matching in digest_to_videos.items():
        if len(matching) == 1:
            duplicate = matching[0].get("duplicateContent")
            if duplicate != {"status": "unique-content"}:
                issues.append(
                    "catalog.videos duplicateContent must mark unique content"
                )
            continue
        group_id = f"duplicate-{digest.removeprefix('sha256:')[:16]}"
        video_ids = [video.get("videoId") for video in matching]
        expected_groups[group_id] = digest, video_ids
        for video in matching:
            if video.get("duplicateContent") != {
                "status": "duplicate-content",
                "groupId": group_id,
            }:
                issues.append(
                    "catalog.videos duplicateContent must match its group"
                )

    if not isinstance(groups_value, list):
        issues.append("catalog.duplicateContentGroups must be a list")
        return 0
    seen_group_ids: set[str] = set()
    for index, group in enumerate(groups_value):
        path = f"catalog.duplicateContentGroups[{index}]"
        if not isinstance(group, dict):
            issues.append(f"{path} must be an object")
            continue
        _exact_keys(
            group,
            {"groupId", "status", "contentSha256", "videoIds"},
            path=path,
            issues=issues,
        )
        group_id = group.get("groupId")
        if not _is_non_empty_string(group_id):
            issues.append(f"{path}.groupId must be a non-empty string")
            continue
        if group_id in seen_group_ids:
            issues.append(f"{path}.groupId must be unique")
        seen_group_ids.add(group_id)
        if group.get("status") != "duplicate-content":
            issues.append(f"{path}.status must equal 'duplicate-content'")
        expected = expected_groups.get(group_id)
        if expected is None:
            issues.append(
                f"{path} is not an expected duplicateContentGroups entry"
            )
            continue
        expected_digest, expected_video_ids = expected
        if group.get("contentSha256") != expected_digest:
            issues.append(f"{path}.contentSha256 must match grouped videos")
        if group.get("videoIds") != expected_video_ids:
            issues.append(f"{path}.videoIds must match grouped videos")
    if seen_group_ids != set(expected_groups):
        issues.append(
            "catalog.duplicateContentGroups must exactly cover duplicates"
        )
    return len(groups_value)


def validate_built_catalog(document: object) -> list[str]:
    """Validate Task2 catalog fields and cross-record consistency."""
    issues: list[str] = []
    if not isinstance(document, dict):
        return ["catalog must be an object"]
    _exact_keys(
        document,
        {
            "schemaVersion",
            "root",
            "scanStatus",
            "scanIssues",
            "videos",
            "skipped",
            "duplicateContentGroups",
            "totals",
        },
        path="catalog",
        issues=issues,
    )
    if type(document.get("schemaVersion")) is not int or document.get(
        "schemaVersion"
    ) != VIDEO_CATALOG_SCHEMA_VERSION:
        issues.append("catalog.schemaVersion is invalid")

    root = document.get("root")
    if not isinstance(root, dict):
        issues.append("catalog.root must be an object")
    else:
        _exact_keys(
            root,
            {"pathPolicy", "sourceAccess"},
            path="catalog.root",
            issues=issues,
        )
        if root.get("pathPolicy") != "video-root-relative-posix":
            issues.append("catalog.root.pathPolicy is invalid")
        if root.get("sourceAccess") != "read-only":
            issues.append("catalog.root.sourceAccess is invalid")

    videos_value = document.get("videos")
    videos = videos_value if isinstance(videos_value, list) else []
    if not isinstance(videos_value, list):
        issues.append("catalog.videos must be a list")
    seen_video_ids: set[str] = set()
    video_path_keys: set[str] = set()
    identity_states: dict[str, tuple[object, object, object]] = {}
    previous_sort_key: tuple[str, str] | None = None
    for index, video in enumerate(videos):
        identity = _validate_video_record(
            video,
            index=index,
            issues=issues,
        )
        if identity is None:
            continue
        video_id, relative_path, _ = identity
        if video_id in seen_video_ids:
            issues.append(
                f"catalog.videos[{index}].videoId must be unique"
            )
        seen_video_ids.add(video_id)
        sort_key = _sort_key(relative_path)
        if sort_key[0] in video_path_keys:
            issues.append(
                f"catalog.videos[{index}].relativePath must be unique"
            )
        video_path_keys.add(sort_key[0])
        if previous_sort_key is not None and sort_key < previous_sort_key:
            issues.append("catalog.videos must be deterministically sorted")
        previous_sort_key = sort_key
        if isinstance(video, dict):
            source_state = video.get("sourceState")
            if isinstance(source_state, dict):
                identity_token = source_state.get("identityToken")
                if isinstance(identity_token, str):
                    state = (
                        source_state.get("byteSize"),
                        source_state.get("mtimeNs"),
                        source_state.get("contentSha256"),
                    )
                    previous_state = identity_states.get(identity_token)
                    if (
                        previous_state is not None
                        and previous_state != state
                    ):
                        issues.append(
                            f"catalog.videos[{index}].sourceState."
                            "identityToken has inconsistent source state"
                        )
                    identity_states[identity_token] = state

    group_count = _validate_duplicate_content(
        videos,
        document.get("duplicateContentGroups"),
        issues=issues,
    )
    skipped_value = document.get("skipped")
    skipped = skipped_value if isinstance(skipped_value, list) else []
    processing_skips = _validate_skipped(
        skipped_value,
        issues=issues,
    )
    skipped_path_keys: set[str] = set()
    skipped_path_tokens: set[str] = set()
    previous_skipped_key: tuple[int, str, str] | None = None
    for index, skipped_item in enumerate(skipped):
        if not isinstance(skipped_item, dict):
            continue
        relative_path = skipped_item.get("relativePath")
        path_token = skipped_item.get("pathToken")
        if _valid_relative_path(relative_path, allow_dot=True):
            relative_key = _sort_key(relative_path)
            key = (0, relative_key[0], relative_key[1])
            if relative_key[0] in skipped_path_keys:
                issues.append(
                    f"catalog.skipped[{index}].relativePath "
                    "must be unique"
                )
            skipped_path_keys.add(relative_key[0])
        elif (
            isinstance(path_token, str)
            and _PATH_TOKEN_PATTERN.fullmatch(path_token) is not None
        ):
            key = (1, path_token, path_token)
            if path_token in skipped_path_tokens:
                issues.append(
                    f"catalog.skipped[{index}].pathToken must be unique"
                )
            skipped_path_tokens.add(path_token)
        else:
            continue
        if previous_skipped_key is not None and key < previous_skipped_key:
            issues.append(
                "catalog.skipped must be deterministically sorted"
            )
        previous_skipped_key = key
    if video_path_keys & skipped_path_keys:
        issues.append(
            "catalog videos and skipped paths must be mutually exclusive"
        )
    _validate_scan_projection(document, skipped, issues=issues)

    totals = document.get("totals")
    if not isinstance(totals, dict):
        issues.append("catalog.totals must be an object")
    else:
        _exact_keys(
            totals,
            {
                "discovered",
                "cataloged",
                "skipped",
                "duplicateContentGroups",
            },
            path="catalog.totals",
            issues=issues,
        )
        for field in (
            "discovered",
            "cataloged",
            "skipped",
            "duplicateContentGroups",
        ):
            if not _is_non_negative_integer(totals.get(field)):
                issues.append(
                    f"catalog.totals.{field} must be a non-negative integer"
                )
        skipped_count = (
            len(skipped_value) if isinstance(skipped_value, list) else 0
        )
        expected_totals = {
            "discovered": len(videos) + processing_skips,
            "cataloged": len(videos),
            "skipped": skipped_count,
            "duplicateContentGroups": group_count,
        }
        for field, expected in expected_totals.items():
            if totals.get(field) != expected:
                issues.append(
                    f"catalog.totals.{field} must equal {expected}"
                )
    return issues


def build_video_catalog(
    video_root: Path | str,
    tools: MediaTools,
    *,
    stable_age_seconds: int | float = 60,
    now: int | float | None = None,
    source_guard_factory=open_source_guard,
    lifecycle_hook=None,
) -> dict[str, object]:
    """Build a validated catalog without publishing its absolute root."""
    if not isinstance(tools, MediaTools):
        raise CatalogError("media tools are invalid")
    if not callable(source_guard_factory):
        raise CatalogError("source guard factory is invalid")
    if lifecycle_hook is not None and not callable(lifecycle_hook):
        raise CatalogError("catalog lifecycle hook is invalid")
    discovery = discover_videos(
        video_root,
        stable_age_seconds=stable_age_seconds,
        now=now,
    )
    skipped = [item.to_json() for item in discovery.skipped]
    videos: list[dict[str, object]] = []

    for item in discovery.completed:
        try:
            with source_guard_factory(item) as guard:
                guard.assert_stable()
                content_digest = guard.hash_sha256()
                if lifecycle_hook is not None:
                    lifecycle_hook("after-hash", item, guard)
                guard.assert_stable()
                if hasattr(guard, "probe_target"):
                    probe_path, pass_fds = guard.probe_target()
                else:
                    probe_path, pass_fds = item.path, ()
                probe_item = (
                    item
                    if probe_path == item.path
                    else replace(item, path=probe_path)
                )
                if pass_fds:
                    metadata = probe_video_metadata(
                        probe_item,
                        tools,
                        pass_fds=pass_fds,
                    )
                else:
                    metadata = probe_video_metadata(probe_item, tools)
                if lifecycle_hook is not None:
                    lifecycle_hook("after-probe", item, guard)
                guard.assert_stable()
                stable_identity = guard.identity
        except SourceChangedDuringScan:
            skipped.append(
                _processing_skip(
                    item,
                    stage="hashing",
                    reason="changed-during-scan",
                )
            )
            continue
        except SourceUnavailable:
            skipped.append(
                _processing_skip(
                    item,
                    stage="hashing",
                    reason="source-unavailable",
                )
            )
            continue
        except ProbeFailure as error:
            probe_reason = (
                error.reason
                if error.reason in _PROBE_FAILURE_DIAGNOSTICS
                else "invalid-video-metadata"
            )
            skipped.append(
                _processing_skip(
                    item,
                    stage="probe",
                    reason=probe_reason,
                )
            )
            continue
        if not isinstance(stable_identity, FileIdentity):
            raise CatalogError("source guard identity is invalid")

        if isinstance(metadata, Mapping):
            video = {
                field: metadata.get(field)
                for field in PUBLIC_METADATA_FIELDS
            }
        else:
            video = {field: None for field in PUBLIC_METADATA_FIELDS}
        video.update(
            {
            "videoId": video_id_for_relative_path(item.relative_path),
            "relativePath": item.relative_path,
            "contentSha256": content_digest,
            "byteSize": stable_identity.byte_size,
            "mtimeNs": stable_identity.mtime_ns,
            "sourceState": {
                "identityToken": _identity_token(stable_identity),
                "byteSize": stable_identity.byte_size,
                "mtimeNs": stable_identity.mtime_ns,
                "contentSha256": content_digest,
            },
            "probe": {"status": "complete"},
            }
        )
        videos.append(video)

    skipped.sort(key=_skipped_sort_key)
    duplicate_groups = _duplicate_content_metadata(videos)
    document: dict[str, object] = {
        "schemaVersion": VIDEO_CATALOG_SCHEMA_VERSION,
        "root": {
            "pathPolicy": "video-root-relative-posix",
            "sourceAccess": "read-only",
        },
        "scanStatus": discovery.scan_status,
        "scanIssues": [
            item.to_json() for item in discovery.scan_issues
        ],
        "videos": videos,
        "skipped": skipped,
        "duplicateContentGroups": duplicate_groups,
        "totals": {
            "discovered": len(discovery.completed),
            "cataloged": len(videos),
            "skipped": len(skipped),
            "duplicateContentGroups": len(duplicate_groups),
        },
    }
    issues = validate_catalog(document)
    if not issues:
        issues = validate_built_catalog(document)
    if issues:
        raise CatalogError(
            "generated video catalog failed validation"
        )
    try:
        json.dumps(document, ensure_ascii=False, allow_nan=False)
    except (OverflowError, TypeError, ValueError):
        raise CatalogError(
            "generated video catalog is not JSON serializable"
        ) from None
    return document


def discover_videos(
    video_root: Path | str,
    *,
    stable_age_seconds: int | float = 60,
    now: int | float | None = None,
    directory_guard_factory=open_directory_guard,
    directory_lifecycle_hook=None,
) -> DiscoveryResult:
    """Recursively discover stable MP4 files without following links."""
    stable_age = _validate_non_negative_finite(
        stable_age_seconds,
        name="stable_age_seconds",
    )
    current_time = _validate_non_negative_finite(
        time.time() if now is None else now,
        name="now",
    )
    if not callable(directory_guard_factory):
        raise CatalogError("directory guard factory is invalid")
    if (
        directory_lifecycle_hook is not None
        and not callable(directory_lifecycle_hook)
    ):
        raise CatalogError("directory lifecycle hook is invalid")
    try:
        root = Path(os.path.abspath(os.fspath(video_root)))
    except (OSError, RuntimeError, TypeError, ValueError):
        raise CatalogError(
            "video root must exist and be a directory"
        ) from None

    mp4_candidates: list[DiscoveredVideo] = []
    mp4_relative_paths: list[str] = []
    skipped: list[SkippedVideo] = []
    try:
        if os.name == "nt":
            root_context = open_directory_guard_chain(root)
        else:
            root_stat = root.lstat()
            if (
                stat.S_ISLNK(root_stat.st_mode)
                or not stat.S_ISDIR(root_stat.st_mode)
            ):
                raise CatalogError(
                    "video root must exist and be a directory"
                )
            observed_root_identity = _identity_from_stat(root_stat)
            root_context = directory_guard_factory(root)
        with root_context as root_owner:
            root_guard = (
                root_owner.root_guard
                if isinstance(root_owner, DirectoryGuardChain)
                else root_owner
            )
            if (
                not isinstance(root_guard.identity, FileIdentity)
                or (
                    os.name != "nt"
                    and not _same_file_object(
                        root_guard.identity,
                        observed_root_identity,
                    )
                )
            ):
                raise SourceChangedDuringScan(
                    "video root changed during catalog scan"
                )
            _scan_directory(
                root,
                root,
                "",
                directory_guard=root_guard,
                directory_guard_factory=directory_guard_factory,
                directory_lifecycle_hook=directory_lifecycle_hook,
                mp4_candidates=mp4_candidates,
                mp4_relative_paths=mp4_relative_paths,
                skipped=skipped,
            )
            root_guard.assert_stable()
            if isinstance(root_owner, DirectoryGuardChain):
                root_owner.assert_stable()
    except (
        CatalogError,
        OSError,
        SourceChangedDuringScan,
        SourceUnavailable,
    ):
        raise CatalogError(
            "video root changed during catalog scan"
        ) from None
    _reject_casefold_collisions(mp4_relative_paths)

    completed: list[DiscoveredVideo] = []
    now_ns = int(current_time * 1_000_000_000)
    stable_age_ns = int(stable_age * 1_000_000_000)
    for item in mp4_candidates:
        if now_ns - item.mtime_ns < stable_age_ns:
            skipped.append(
                SkippedVideo(
                    path=item.path,
                    relative_path=item.relative_path,
                    stage="discovery",
                    reason="recently-modified",
                )
            )
        else:
            completed.append(item)
    completed.sort(key=lambda item: _sort_key(item.relative_path))
    skipped.sort(key=_skipped_sort_key)
    scan_issues = tuple(
        ScanIssue(
            relative_path=item.relative_path,
            reason=item.reason,
        )
        for item in skipped
        if item.stage == "discovery"
        and item.reason in _DIRECTORY_SCAN_REASONS
        and item.relative_path is not None
    )
    return DiscoveryResult(
        root=root,
        completed=tuple(completed),
        skipped=tuple(skipped),
        scan_status="partial" if scan_issues else "complete",
        scan_issues=scan_issues,
    )


__all__ = [
    "CatalogError",
    "DirectoryGuard",
    "DirectoryGuardChain",
    "DiscoveredVideo",
    "DiscoveryResult",
    "FileIdentity",
    "ProbeFailure",
    "ScanIssue",
    "SourceGuard",
    "SourceChangedDuringScan",
    "SourceUnavailable",
    "SkippedVideo",
    "build_video_catalog",
    "discover_videos",
    "hash_discovered_video",
    "open_directory_guard",
    "open_directory_guard_chain",
    "open_source_guard",
    "parse_ffprobe_metadata",
    "probe_video_metadata",
    "validate_built_catalog",
    "video_id_for_relative_path",
]
