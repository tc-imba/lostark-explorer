from __future__ import annotations

import ctypes
import errno
import hashlib
import json
import os
import re
import secrets
import stat
import sys
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from tools.video_dataset.catalog import (
    DirectoryGuard,
)

if os.name == "nt":
    import msvcrt
    from ctypes import wintypes
else:
    import fcntl


JOURNAL_SCHEMA_VERSION = 2
TRANSACTION_LOG_SCHEMA_VERSION = 2
TARGET_NAME = "video-catalog.json"
JOURNAL_NAME = ".video-catalog.transaction.json"
LOCK_NAME = ".index.lock"
TRANSACTION_LOG_NAME = ".video-catalog.transaction.log"
TRANSACTION_LOG_BOOTSTRAP_TEMPLATE = (
    ".video-catalog.transaction.bootstrap.{nonce}.tmp"
)
TEMP_NAME_TEMPLATE = ".video-catalog.{nonce}.tmp"
BACKUP_NAME_TEMPLATE = ".video-catalog.{nonce}.backup"
COMPLETED_NAME_TEMPLATE = ".video-catalog.{nonce}.completed"
JOURNAL_TEMP_NAME_TEMPLATE = ".video-catalog.{nonce}.journal.tmp"
GARBAGE_NAME_TEMPLATE = ".video-catalog.garbage.{nonce}.{kind}"

_NONCE_PATTERN = re.compile(r"[0-9a-f]{32}")
_DIGEST_PATTERN = re.compile(r"sha256:[0-9a-f]{64}")
_COMPLETED_PATTERN = re.compile(
    r"\.video-catalog\.([0-9a-f]{32})\.completed"
)
_MOVEFILE_REPLACE_EXISTING = 0x1
_MOVEFILE_WRITE_THROUGH = 0x8
_LOCKFILE_FAIL_IMMEDIATELY = 0x1
_LOCKFILE_EXCLUSIVE_LOCK = 0x2
_GENERIC_READ = 0x80000000
_GENERIC_WRITE = 0x40000000
_DELETE_ACCESS = 0x00010000
_FILE_SHARE_READ = 0x1
_FILE_SHARE_WRITE = 0x2
_OPEN_EXISTING = 3
_OPEN_ALWAYS = 4
_FILE_ATTRIBUTE_NORMAL = 0x80
_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
_FILE_FLAG_WRITE_THROUGH = 0x80000000
_FILE_RENAME_INFO_CLASS = 3
_FILE_DISPOSITION_INFO_CLASS = 4


class PublicationError(RuntimeError):
    """A safe publication or recovery failure."""


class LockUnavailable(PublicationError):
    """The persistent index lock is already held."""


class PublicationCrash(BaseException):
    """Test hook used to model process death without in-process cleanup."""


class PublicationRollbackError(PublicationError):
    """A rollback failure with safe recovery-artifact metadata."""

    def __init__(
        self,
        *,
        backup_preserved: bool,
        new_catalog_may_remain: bool = False,
    ):
        super().__init__("catalog rollback failed")
        self.backup_preserved = backup_preserved
        self.new_catalog_may_remain = new_catalog_may_remain


@dataclass(frozen=True)
class ArtifactIdentity:
    device_id: int
    file_id: int

    def to_json(self) -> dict[str, int]:
        return {
            "deviceId": self.device_id,
            "fileId": self.file_id,
        }


@dataclass(frozen=True)
class ArtifactSnapshot:
    payload: bytes
    identity: ArtifactIdentity


@dataclass(frozen=True)
class Journal:
    nonce: str
    phase: str
    target_name: str
    temp_name: str
    backup_name: str
    garbage_names: dict[str, str]
    old_digest: str | None
    new_digest: str
    old_target_identity: ArtifactIdentity | None
    temp_identity: ArtifactIdentity | None
    backup_identity: ArtifactIdentity | None
    published_target_identity: ArtifactIdentity | None


if os.name == "nt":
    class _Overlapped(ctypes.Structure):
        _fields_ = [
            ("Internal", ctypes.c_size_t),
            ("InternalHigh", ctypes.c_size_t),
            ("Offset", wintypes.DWORD),
            ("OffsetHigh", wintypes.DWORD),
            ("hEvent", wintypes.HANDLE),
        ]

    class _FileRenameInfo(ctypes.Structure):
        _fields_ = [
            ("ReplaceIfExists", wintypes.BOOLEAN),
            ("RootDirectory", wintypes.HANDLE),
            ("FileNameLength", wintypes.DWORD),
            ("FileName", wintypes.WCHAR * 1),
        ]

    class _FileDispositionInfo(ctypes.Structure):
        _fields_ = [("DeleteFile", wintypes.BOOLEAN)]


def _sha256(payload: bytes) -> str:
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def _safe_name(value: object) -> bool:
    return (
        isinstance(value, str)
        and value
        and Path(value).name == value
        and "/" not in value
        and "\\" not in value
    )


def _parse_identity(value: object) -> ArtifactIdentity | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {
        "deviceId",
        "fileId",
    }:
        raise PublicationError("publication journal is invalid")
    device_id = value.get("deviceId")
    file_id = value.get("fileId")
    if (
        type(device_id) is not int
        or type(file_id) is not int
        or device_id < 0
        or file_id < 0
    ):
        raise PublicationError("publication journal is invalid")
    return ArtifactIdentity(device_id=device_id, file_id=file_id)


def _parse_journal(payload: bytes) -> Journal:
    try:
        document = json.loads(payload.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        raise PublicationError("publication journal is invalid") from None
    if not isinstance(document, dict) or set(document) != {
        "schemaVersion",
        "nonce",
        "phase",
        "targetName",
        "tempName",
        "backupName",
        "garbageNames",
        "oldDigest",
        "newDigest",
        "oldTargetIdentity",
        "tempIdentity",
        "backupIdentity",
        "publishedTargetIdentity",
    }:
        raise PublicationError("publication journal is invalid")
    nonce = document.get("nonce")
    phase = document.get("phase")
    target_name = document.get("targetName")
    temp_name = document.get("tempName")
    backup_name = document.get("backupName")
    garbage_names = document.get("garbageNames")
    old_digest = document.get("oldDigest")
    new_digest = document.get("newDigest")
    try:
        old_target_identity = _parse_identity(
            document.get("oldTargetIdentity")
        )
        temp_identity = _parse_identity(document.get("tempIdentity"))
        backup_identity = _parse_identity(
            document.get("backupIdentity")
        )
        published_target_identity = _parse_identity(
            document.get("publishedTargetIdentity")
        )
    except PublicationError:
        raise
    if (
        type(document.get("schemaVersion")) is not int
        or document.get("schemaVersion") != JOURNAL_SCHEMA_VERSION
        or not isinstance(nonce, str)
        or _NONCE_PATTERN.fullmatch(nonce) is None
        or phase not in {"intent", "prepared", "published"}
        or not _safe_name(target_name)
        or target_name != TARGET_NAME
        or not _safe_name(temp_name)
        or temp_name != TEMP_NAME_TEMPLATE.format(nonce=nonce)
        or not _safe_name(backup_name)
        or backup_name != BACKUP_NAME_TEMPLATE.format(nonce=nonce)
        or not isinstance(garbage_names, dict)
        or set(garbage_names) != {
            "temp",
            "backup",
            "journalTemp",
        }
        or any(
            not _safe_name(name)
            for name in garbage_names.values()
        )
        or garbage_names
        != {
            "temp": GARBAGE_NAME_TEMPLATE.format(
                nonce=nonce,
                kind="temp",
            ),
            "backup": GARBAGE_NAME_TEMPLATE.format(
                nonce=nonce,
                kind="backup",
            ),
            "journalTemp": GARBAGE_NAME_TEMPLATE.format(
                nonce=nonce,
                kind="journal-temp",
            ),
        }
        or (
            old_digest is not None
            and (
                not isinstance(old_digest, str)
                or _DIGEST_PATTERN.fullmatch(old_digest) is None
            )
        )
        or not isinstance(new_digest, str)
        or _DIGEST_PATTERN.fullmatch(new_digest) is None
        or (
            (old_digest is None)
            != (old_target_identity is None)
        )
        or (
            phase == "intent"
            and any(
                identity is not None
                for identity in (
                    temp_identity,
                    backup_identity,
                    published_target_identity,
                )
            )
        )
        or (
            phase in {"prepared", "published"}
            and temp_identity is None
        )
        or (
            phase in {"prepared", "published"}
            and (old_digest is None)
            != (backup_identity is None)
        )
        or (
            phase == "prepared"
            and published_target_identity is not None
        )
        or (
            phase == "published"
            and published_target_identity is None
        )
    ):
        raise PublicationError("publication journal is invalid")
    return Journal(
        nonce=nonce,
        phase=phase,
        target_name=target_name,
        temp_name=temp_name,
        backup_name=backup_name,
        garbage_names=dict(garbage_names),
        old_digest=old_digest,
        new_digest=new_digest,
        old_target_identity=old_target_identity,
        temp_identity=temp_identity,
        backup_identity=backup_identity,
        published_target_identity=published_target_identity,
    )


class OutputDirectory(AbstractContextManager["OutputDirectory"]):
    """A stable output directory handle used for all publication I/O."""

    def __init__(self, path: Path, *, create: bool = False):
        self.path = Path(os.path.abspath(os.fspath(path)))
        self.create = create
        self.file_descriptor: int | None = None
        self._windows_guards: list[DirectoryGuard] = []
        self._posix_descriptors: list[int] = []
        self._posix_names: list[str] = []

    def __enter__(self) -> "OutputDirectory":
        try:
            if os.name == "nt":
                self._enter_windows()
            else:
                self._enter_posix()
            self.assert_stable()
            return self
        except (KeyboardInterrupt, MemoryError, SystemExit):
            self.close()
            raise
        except Exception:
            self.close()
            raise PublicationError(
                "output directory could not be opened"
            ) from None

    def _enter_windows(self) -> None:
        components = _absolute_directory_components(self.path)
        for index, component in enumerate(components):
            try:
                component_stat = os.lstat(component)
            except FileNotFoundError:
                if not self.create or index == 0:
                    raise
                try:
                    os.mkdir(component)
                except FileExistsError:
                    pass
                component_stat = os.lstat(component)
            attributes = getattr(
                component_stat,
                "st_file_attributes",
                0,
            )
            reparse_flag = getattr(
                stat,
                "FILE_ATTRIBUTE_REPARSE_POINT",
                0x400,
            )
            if (
                stat.S_ISLNK(component_stat.st_mode)
                or bool(attributes & reparse_flag)
                or not stat.S_ISDIR(component_stat.st_mode)
            ):
                raise PublicationError(
                    "output ancestors must be ordinary directories"
                )
            observed_identity = (
                component_stat.st_dev,
                component_stat.st_ino,
            )
            guard = DirectoryGuard(component)
            guard.__enter__()
            self._windows_guards.append(guard)
            if (
                guard.identity is None
                or (
                    guard.identity.device_id,
                    guard.identity.file_id,
                )
                != observed_identity
            ):
                raise PublicationError(
                    "output ancestor changed during acquisition"
                )

    def _enter_posix(self) -> None:
        directory_flag = getattr(os, "O_DIRECTORY", 0)
        no_follow = getattr(os, "O_NOFOLLOW", 0)
        if not directory_flag or not no_follow:
            raise PublicationError(
                "safe output directory handles are unavailable"
            )
        flags = (
            os.O_RDONLY
            | directory_flag
            | no_follow
            | getattr(os, "O_CLOEXEC", 0)
        )
        components = _absolute_directory_components(self.path)
        anchor = components[0]
        descriptor = os.open(anchor, flags)
        self._posix_descriptors.append(descriptor)
        self._posix_names.append(os.fspath(anchor))
        for component in components[1:]:
            name = component.name
            parent_descriptor = self._posix_descriptors[-1]
            try:
                descriptor = os.open(
                    name,
                    flags,
                    dir_fd=parent_descriptor,
                )
            except FileNotFoundError:
                if not self.create:
                    raise
                try:
                    os.mkdir(
                        name,
                        mode=0o700,
                        dir_fd=parent_descriptor,
                    )
                except FileExistsError:
                    pass
                descriptor = os.open(
                    name,
                    flags,
                    dir_fd=parent_descriptor,
                )
            file_stat = os.fstat(descriptor)
            if not stat.S_ISDIR(file_stat.st_mode):
                os.close(descriptor)
                raise PublicationError(
                    "output ancestors must be ordinary directories"
                )
            self._posix_descriptors.append(descriptor)
            self._posix_names.append(name)
        self.file_descriptor = self._posix_descriptors[-1]

    def assert_stable(self) -> None:
        if self._windows_guards:
            for guard in self._windows_guards:
                guard.assert_stable()
            return
        if not self._posix_descriptors:
            raise PublicationError("output directory is unavailable")
        flags = (
            os.O_RDONLY
            | getattr(os, "O_DIRECTORY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_CLOEXEC", 0)
        )
        try:
            for descriptor in self._posix_descriptors:
                if not stat.S_ISDIR(os.fstat(descriptor).st_mode):
                    raise OSError("output ancestor type changed")
            for index in range(1, len(self._posix_descriptors)):
                observed = os.open(
                    self._posix_names[index],
                    flags,
                    dir_fd=self._posix_descriptors[index - 1],
                )
                try:
                    held_stat = os.fstat(
                        self._posix_descriptors[index]
                    )
                    observed_stat = os.fstat(observed)
                    if (
                        held_stat.st_dev,
                        held_stat.st_ino,
                    ) != (
                        observed_stat.st_dev,
                        observed_stat.st_ino,
                    ):
                        raise OSError("output ancestor changed")
                finally:
                    os.close(observed)
        except OSError:
            raise PublicationError(
                "output directory changed"
            ) from None

    def child(self, name: str) -> Path:
        if not _safe_name(name):
            raise PublicationError("publication filename is invalid")
        return self.path / name

    def _legacy_read_artifact_disabled(
        self,
        name: str,
    ) -> ArtifactSnapshot | None:
        if not _safe_name(name):
            raise PublicationError(
                "publication filename is invalid"
            )
        self.assert_stable()
        descriptor: int | None = None
        try:
            if os.name == "nt":
                descriptor = _windows_open_artifact_file(
                    self.child(name)
                )
            else:
                if self.file_descriptor is None:
                    raise PublicationError(
                        "output directory is unavailable"
                    )
                descriptor = os.open(
                    name,
                    _posix_artifact_open_flags(),
                    dir_fd=self.file_descriptor,
                )
            initial_identity = _artifact_identity_from_descriptor(
                descriptor
            )
            chunks: list[bytes] = []
            while True:
                chunk = os.read(descriptor, 1024 * 1024)
                if not chunk:
                    break
                chunks.append(chunk)
            final_identity = _artifact_identity_from_descriptor(
                descriptor
            )
            if final_identity != initial_identity:
                raise PublicationError(
                    "publication artifact changed while reading"
                )
            self.assert_stable()
            return ArtifactSnapshot(
                payload=b"".join(chunks),
                identity=initial_identity,
            )
        except FileNotFoundError:
            return None
        except PublicationError:
            raise
        except (KeyboardInterrupt, MemoryError, SystemExit):
            raise
        except OSError:
            raise PublicationError(
                "publication artifact cannot be read"
            ) from None
        finally:
            if descriptor is not None:
                try:
                    os.close(descriptor)
                except OSError:
                    pass

    @property
    def windows_directory_handle(self) -> int:
        if os.name != "nt" or not self._windows_guards:
            raise PublicationError(
                "Windows output directory handle is unavailable"
            )
        handle = self._windows_guards[-1]._handle
        if handle is None:
            raise PublicationError(
                "Windows output directory handle is unavailable"
            )
        return handle

    def open_artifact_handle(
        self,
        name: str,
        *,
        mutable: bool,
    ) -> "WindowsArtifactHandle":
        if os.name != "nt":
            raise PublicationError("publication requires Windows")
        if not _safe_name(name):
            raise PublicationError(
                "publication filename is invalid"
            )
        self.assert_stable()
        descriptor = _windows_open_artifact_handle(
            self.child(name),
            mutable=mutable,
        )
        return WindowsArtifactHandle(
            output=self,
            descriptor=descriptor,
            name=name,
            mutable=mutable,
            writable=False,
        )

    def create_artifact_handle(
        self,
        name: str,
    ) -> "WindowsArtifactHandle":
        if os.name != "nt":
            raise PublicationError("publication requires Windows")
        if not _safe_name(name):
            raise PublicationError(
                "publication filename is invalid"
            )
        self.assert_stable()
        descriptor = _windows_create_artifact_handle(
            self.child(name)
        )
        return WindowsArtifactHandle(
            output=self,
            descriptor=descriptor,
            name=name,
            mutable=True,
            writable=True,
        )

    def close(self) -> None:
        while self._windows_guards:
            self._windows_guards.pop().close()
        while self._posix_descriptors:
            try:
                os.close(self._posix_descriptors.pop())
            except OSError:
                pass
        self.file_descriptor = None

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        self.close()
        return False


def _absolute_directory_components(path: Path) -> tuple[Path, ...]:
    absolute = Path(os.path.abspath(os.fspath(path)))
    if not absolute.anchor:
        raise PublicationError(
            "output directory must be absolute"
        )
    current = Path(absolute.anchor)
    components = [current]
    for part in absolute.parts[1:]:
        current = current / part
        components.append(current)
    return tuple(components)


def open_output_directory(
    path: Path,
    *,
    create: bool = False,
) -> OutputDirectory:
    return OutputDirectory(path, create=create)


def _posix_lock_open_flags() -> int:
    return (
        os.O_RDWR
        | os.O_CREAT
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )


def _posix_artifact_open_flags() -> int:
    return (
        os.O_RDONLY
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )


def _windows_artifact_open_flags() -> int:
    return (
        _FILE_ATTRIBUTE_NORMAL
        | _FILE_FLAG_OPEN_REPARSE_POINT
        | _FILE_FLAG_WRITE_THROUGH
    )


def _windows_open_artifact_file(path: Path) -> int:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    handle = create_file(
        str(path),
        _GENERIC_READ,
        _FILE_SHARE_READ | _FILE_SHARE_WRITE,
        None,
        _OPEN_EXISTING,
        _windows_artifact_open_flags(),
        None,
    )
    invalid_handle = ctypes.c_void_p(-1).value
    if handle == invalid_handle:
        error = ctypes.get_last_error()
        if error in {2, 3}:
            raise FileNotFoundError
        raise PublicationError(
            "publication artifact could not be opened"
        )
    try:
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
        return msvcrt.open_osfhandle(handle, flags)
    except BaseException:
        kernel32.CloseHandle(handle)
        raise


def _artifact_identity_from_descriptor(
    descriptor: int,
) -> ArtifactIdentity:
    try:
        file_stat = os.fstat(descriptor)
    except OSError:
        raise PublicationError(
            "publication artifact cannot be inspected"
        ) from None
    attributes = getattr(file_stat, "st_file_attributes", 0)
    reparse_flag = getattr(
        stat,
        "FILE_ATTRIBUTE_REPARSE_POINT",
        0x400,
    )
    if (
        not stat.S_ISREG(file_stat.st_mode)
        or bool(attributes & reparse_flag)
    ):
        raise PublicationError("publication artifact is invalid")
    return ArtifactIdentity(
        device_id=file_stat.st_dev,
        file_id=file_stat.st_ino,
    )


def _windows_open_artifact_handle(
    path: Path,
    *,
    mutable: bool,
) -> int:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    desired_access = _GENERIC_READ
    if mutable:
        desired_access |= _GENERIC_WRITE | _DELETE_ACCESS
    handle = create_file(
        str(path),
        desired_access,
        _FILE_SHARE_READ,
        None,
        _OPEN_EXISTING,
        _windows_artifact_open_flags(),
        None,
    )
    invalid_handle = ctypes.c_void_p(-1).value
    if handle == invalid_handle:
        error = ctypes.get_last_error()
        if error in {2, 3}:
            raise FileNotFoundError
        raise PublicationError(
            "publication artifact could not be opened"
        )
    try:
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
        return msvcrt.open_osfhandle(handle, flags)
    except BaseException:
        kernel32.CloseHandle(handle)
        raise


def _windows_create_artifact_handle(path: Path) -> int:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    handle = create_file(
        str(path),
        _GENERIC_READ | _GENERIC_WRITE | _DELETE_ACCESS,
        _FILE_SHARE_READ,
        None,
        1,
        _windows_artifact_open_flags(),
        None,
    )
    invalid_handle = ctypes.c_void_p(-1).value
    if handle == invalid_handle:
        raise PublicationError(
            "publication artifact could not be created"
        )
    try:
        flags = os.O_RDWR | getattr(os, "O_BINARY", 0)
        return msvcrt.open_osfhandle(handle, flags)
    except BaseException:
        kernel32.CloseHandle(handle)
        raise


def _windows_rename_by_handle(
    file_handle: int,
    target_path: Path,
) -> None:
    target_name = target_path.name
    if not _safe_name(target_name):
        raise PublicationError("publication filename is invalid")
    encoded_name = str(target_path).encode("utf-16-le")
    size = (
        _FileRenameInfo.FileName.offset
        + len(encoded_name)
        + ctypes.sizeof(wintypes.WCHAR)
    )
    buffer = ctypes.create_string_buffer(size)
    information = _FileRenameInfo.from_buffer(buffer)
    information.ReplaceIfExists = False
    information.RootDirectory = None
    information.FileNameLength = len(encoded_name)
    ctypes.memmove(
        ctypes.addressof(buffer) + _FileRenameInfo.FileName.offset,
        encoded_name,
        len(encoded_name),
    )
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    set_information = kernel32.SetFileInformationByHandle
    set_information.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
    ]
    set_information.restype = wintypes.BOOL
    if not set_information(
        file_handle,
        _FILE_RENAME_INFO_CLASS,
        ctypes.byref(buffer),
        size,
    ):
        raise PublicationError(
            "publication handle rename failed"
        )


def _windows_delete_on_close(file_handle: int) -> None:
    information = _FileDispositionInfo()
    information.DeleteFile = True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    set_information = kernel32.SetFileInformationByHandle
    set_information.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
    ]
    set_information.restype = wintypes.BOOL
    if not set_information(
        file_handle,
        _FILE_DISPOSITION_INFO_CLASS,
        ctypes.byref(information),
        ctypes.sizeof(information),
    ):
        raise PublicationError(
            "publication handle deletion failed"
        )


class WindowsArtifactHandle(
    AbstractContextManager["WindowsArtifactHandle"]
):
    def __init__(
        self,
        *,
        output: OutputDirectory,
        descriptor: int,
        name: str,
        mutable: bool,
        writable: bool,
    ):
        self.output = output
        self.descriptor: int | None = descriptor
        self.name = name
        self.mutable = mutable
        self.writable = writable

    @property
    def windows_handle(self) -> int:
        if self.descriptor is None:
            raise PublicationError(
                "publication artifact handle is closed"
            )
        return msvcrt.get_osfhandle(self.descriptor)

    def snapshot(self) -> ArtifactSnapshot:
        if self.descriptor is None:
            raise PublicationError(
                "publication artifact handle is closed"
            )
        before = os.fstat(self.descriptor)
        identity = _artifact_identity_from_descriptor(
            self.descriptor
        )
        if before.st_nlink != 1:
            raise PublicationError(
                "publication artifact link count is invalid"
            )
        os.lseek(self.descriptor, 0, os.SEEK_SET)
        chunks: list[bytes] = []
        while True:
            chunk = os.read(self.descriptor, 1024 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
        after = os.fstat(self.descriptor)
        if (
            before.st_dev,
            before.st_ino,
            before.st_size,
            before.st_mtime_ns,
            before.st_nlink,
        ) != (
            after.st_dev,
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
            after.st_nlink,
        ) or after.st_nlink != 1:
            raise PublicationError(
                "publication artifact changed while reading"
            )
        payload = b"".join(chunks)
        if len(payload) != after.st_size:
            raise PublicationError(
                "publication artifact changed while reading"
            )
        return ArtifactSnapshot(payload=payload, identity=identity)

    def rename_no_replace(self, target_name: str) -> None:
        if not self.mutable:
            raise PublicationError(
                "publication artifact is read-only"
            )
        _windows_rename_by_handle(
            self.windows_handle,
            self.output.child(target_name),
        )
        self.name = target_name
        _windows_flush_handle(self.windows_handle)

    def write_durable(self, payload: bytes) -> ArtifactSnapshot:
        if not self.writable or self.descriptor is None:
            raise PublicationError(
                "publication artifact is not writable"
            )
        os.lseek(self.descriptor, 0, os.SEEK_SET)
        offset = 0
        while offset < len(payload):
            written = os.write(self.descriptor, payload[offset:])
            if written <= 0:
                raise PublicationError(
                    "publication artifact write failed"
                )
            offset += written
        _windows_flush_handle(self.windows_handle)
        snapshot = self.snapshot()
        if snapshot.payload != payload:
            raise PublicationError(
                "publication artifact verification failed"
            )
        return snapshot

    def delete_on_close(self) -> None:
        if not self.mutable:
            raise PublicationError(
                "publication artifact is read-only"
            )
        _windows_delete_on_close(self.windows_handle)

    def close(self) -> None:
        if self.descriptor is not None:
            try:
                os.close(self.descriptor)
            finally:
                self.descriptor = None

    def __enter__(self) -> "WindowsArtifactHandle":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        self.close()
        return False


def _windows_open_transaction_log(path: Path) -> int:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    handle = create_file(
        str(path),
        _GENERIC_READ | _GENERIC_WRITE | _DELETE_ACCESS,
        _FILE_SHARE_READ,
        None,
        _OPEN_EXISTING,
        _windows_artifact_open_flags(),
        None,
    )
    invalid_handle = ctypes.c_void_p(-1).value
    if handle == invalid_handle:
        error = ctypes.get_last_error()
        if error in {2, 3}:
            raise FileNotFoundError
        raise PublicationError(
            "transaction log could not be opened"
        )
    try:
        flags = os.O_RDWR | getattr(os, "O_BINARY", 0)
        return msvcrt.open_osfhandle(handle, flags)
    except BaseException:
        kernel32.CloseHandle(handle)
        raise


def _windows_flush_handle(handle: int) -> None:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    flush = kernel32.FlushFileBuffers
    flush.argtypes = [wintypes.HANDLE]
    flush.restype = wintypes.BOOL
    if not flush(handle):
        raise PublicationError(
            "transaction log could not be flushed"
        )


def _canonical_record_payload(record: dict[str, object]) -> bytes:
    return json.dumps(
        record,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _record_digest(record: dict[str, object]) -> str:
    without_digest = dict(record)
    without_digest.pop("recordDigest", None)
    return _sha256(_canonical_record_payload(without_digest))


def _transaction_log_header(
    identity: ArtifactIdentity,
    bootstrap_nonce: str,
) -> dict[str, object]:
    header: dict[str, object] = {
        "schemaVersion": TRANSACTION_LOG_SCHEMA_VERSION,
        "recordType": "transaction-log-header",
        "journalIdentity": identity.to_json(),
        "bootstrapNonce": bootstrap_nonce,
    }
    header["recordDigest"] = _record_digest(header)
    return header


def _validate_transaction_log_header(
    document: object,
    *,
    expected_identity: ArtifactIdentity,
) -> dict[str, object]:
    if not isinstance(document, dict) or set(document) != {
        "schemaVersion",
        "recordType",
        "journalIdentity",
        "bootstrapNonce",
        "recordDigest",
    }:
        raise PublicationError(
            "transaction log header is invalid"
        )
    if (
        type(document.get("schemaVersion")) is not int
        or document.get("schemaVersion")
        != TRANSACTION_LOG_SCHEMA_VERSION
        or document.get("recordType")
        != "transaction-log-header"
        or _validate_log_identity(
            document.get("journalIdentity")
        )
        != expected_identity.to_json()
        or not isinstance(document.get("bootstrapNonce"), str)
        or _NONCE_PATTERN.fullmatch(
            str(document.get("bootstrapNonce"))
        )
        is None
        or not isinstance(document.get("recordDigest"), str)
        or _DIGEST_PATTERN.fullmatch(
            str(document.get("recordDigest"))
        )
        is None
        or document.get("recordDigest")
        != _record_digest(document)
    ):
        raise PublicationError(
            "transaction log header is invalid"
        )
    return dict(document)


def _validate_log_identity(value: object) -> dict[str, int]:
    identity = _parse_identity(value)
    if identity is None:
        raise PublicationError("transaction log record is invalid")
    return identity.to_json()


def _validate_transaction_record(
    record: object,
    *,
    expected_journal_identity: ArtifactIdentity,
    expected_previous_digest: str | None,
    transaction_phases: dict[str, tuple[int, str]],
) -> dict[str, object]:
    expected_fields = {
        "schemaVersion",
        "journalIdentity",
        "nonce",
        "sequence",
        "phase",
        "names",
        "oldDigest",
        "newDigest",
        "prevRecordDigest",
        "identities",
        "recordDigest",
    }
    if not isinstance(record, dict) or set(record) != expected_fields:
        raise PublicationError("transaction log record is invalid")
    if (
        type(record.get("schemaVersion")) is not int
        or record.get("schemaVersion")
        != TRANSACTION_LOG_SCHEMA_VERSION
    ):
        raise PublicationError("transaction log record is invalid")
    journal_identity = _validate_log_identity(
        record.get("journalIdentity")
    )
    if journal_identity != expected_journal_identity.to_json():
        raise PublicationError("transaction log identity changed")
    nonce = record.get("nonce")
    sequence = record.get("sequence")
    phase = record.get("phase")
    names = record.get("names")
    old_digest = record.get("oldDigest")
    new_digest = record.get("newDigest")
    previous_digest = record.get("prevRecordDigest")
    identities = record.get("identities")
    record_digest = record.get("recordDigest")
    if (
        not isinstance(nonce, str)
        or _NONCE_PATTERN.fullmatch(nonce) is None
        or type(sequence) is not int
        or sequence < 0
        or phase
        not in {"intent", "prepared", "published", "completed"}
        or not isinstance(names, dict)
        or set(names)
        != {
            "target",
            "temp",
            "backup",
            "garbageTemp",
            "garbageBackup",
        }
        or any(not _safe_name(name) for name in names.values())
        or names
        != {
            "target": TARGET_NAME,
            "temp": TEMP_NAME_TEMPLATE.format(nonce=nonce),
            "backup": BACKUP_NAME_TEMPLATE.format(nonce=nonce),
            "garbageTemp": (
                f".video-catalog.garbage.{nonce}.temp"
            ),
            "garbageBackup": (
                f".video-catalog.garbage.{nonce}.backup"
            ),
        }
        or (
            old_digest is not None
            and (
                not isinstance(old_digest, str)
                or _DIGEST_PATTERN.fullmatch(old_digest) is None
            )
        )
        or not isinstance(new_digest, str)
        or _DIGEST_PATTERN.fullmatch(new_digest) is None
        or previous_digest != expected_previous_digest
        or not isinstance(record_digest, str)
        or _DIGEST_PATTERN.fullmatch(record_digest) is None
        or record_digest != _record_digest(record)
        or not isinstance(identities, dict)
        or set(identities)
        != {
            "oldTarget",
            "temp",
            "backup",
            "publishedTarget",
        }
    ):
        raise PublicationError("transaction log record is invalid")
    parsed_identities = {
        name: _parse_identity(value)
        for name, value in identities.items()
    }
    if (old_digest is None) != (
        parsed_identities["oldTarget"] is None
    ):
        raise PublicationError("transaction log record is invalid")
    expected_phase_order = {
        "intent": 0,
        "prepared": 1,
        "published": 2,
        "completed": 3,
    }
    previous_transaction = transaction_phases.get(nonce)
    if previous_transaction is None:
        if sequence != 0 or phase != "intent":
            raise PublicationError(
                "transaction log record sequence is invalid"
            )
    else:
        previous_sequence, previous_phase = previous_transaction
        if (
            sequence != previous_sequence + 1
            or expected_phase_order[phase]
            != expected_phase_order[previous_phase] + 1
        ):
            raise PublicationError(
                "transaction log record sequence is invalid"
            )
    if phase == "intent":
        if (
            parsed_identities["temp"] is None
            or (old_digest is None)
            != (parsed_identities["backup"] is None)
            or parsed_identities["publishedTarget"] is not None
        ):
            raise PublicationError("transaction log record is invalid")
    elif phase == "prepared":
        if (
            parsed_identities["temp"] is None
            or (old_digest is None)
            != (parsed_identities["backup"] is None)
            or parsed_identities["publishedTarget"] is not None
        ):
            raise PublicationError("transaction log record is invalid")
    else:
        if (
            parsed_identities["temp"] is None
            or (old_digest is None)
            != (parsed_identities["backup"] is None)
            or parsed_identities["publishedTarget"] is None
        ):
            raise PublicationError("transaction log record is invalid")
    transaction_phases[nonce] = (sequence, phase)
    return dict(record)


def _close_transaction_log_descriptor(descriptor: int) -> None:
    os.close(descriptor)


class PersistentTransactionLog(
    AbstractContextManager["PersistentTransactionLog"]
):
    def __init__(self, output: OutputDirectory):
        self.output = output
        self.descriptor: int | None = None
        self.identity: ArtifactIdentity | None = None
        self.header: dict[str, object] | None = None

    @property
    def windows_handle(self) -> int:
        if self.descriptor is None:
            raise PublicationError("transaction log is closed")
        return msvcrt.get_osfhandle(self.descriptor)

    def __enter__(self) -> "PersistentTransactionLog":
        try:
            if os.name != "nt":
                raise PublicationError("publication requires Windows")
            self.output.assert_stable()
            try:
                self.descriptor = _windows_open_transaction_log(
                    self.output.child(TRANSACTION_LOG_NAME)
                )
            except FileNotFoundError:
                self._create_durable_bootstrap()
            if self.descriptor is None:
                raise PublicationError(
                    "transaction log could not be opened"
                )
            self.identity = _artifact_identity_from_descriptor(
                self.descriptor
            )
            if os.fstat(self.descriptor).st_nlink != 1:
                raise PublicationError(
                    "transaction log link count is invalid"
                )
            header, _records, _complete_length, _partial = (
                self._read_state()
            )
            self.header = header
            return self
        except BaseException:
            self.close()
            raise

    def _create_durable_bootstrap(self) -> None:
        bootstrap_nonce = secrets.token_hex(16)
        bootstrap_name = TRANSACTION_LOG_BOOTSTRAP_TEMPLATE.format(
            nonce=bootstrap_nonce
        )
        bootstrap: WindowsArtifactHandle | None = None
        try:
            bootstrap = self.output.create_artifact_handle(
                bootstrap_name
            )
            identity = bootstrap.snapshot().identity
            header = _transaction_log_header(
                identity,
                bootstrap_nonce,
            )
            bootstrap.write_durable(
                _canonical_record_payload(header) + b"\n"
            )
            bootstrap.rename_no_replace(TRANSACTION_LOG_NAME)
            self.descriptor = bootstrap.descriptor
            bootstrap.descriptor = None
            self.identity = identity
            self.header = header
        except BaseException:
            if bootstrap is not None and bootstrap.descriptor is not None:
                try:
                    if bootstrap.name == bootstrap_name:
                        bootstrap.delete_on_close()
                except BaseException:
                    pass
                _close_artifact_handles((bootstrap,))
            try:
                self.descriptor = _windows_open_transaction_log(
                self.output.child(TRANSACTION_LOG_NAME)
                )
            except BaseException:
                raise

    def _read_payload(self) -> bytes:
        if self.descriptor is None:
            raise PublicationError("transaction log is closed")
        before = os.fstat(self.descriptor)
        os.lseek(self.descriptor, 0, os.SEEK_SET)
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(self.descriptor, 1024 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > 64 * 1024 * 1024:
                raise PublicationError(
                    "transaction log is too large"
                )
        after = os.fstat(self.descriptor)
        if (
            before.st_dev,
            before.st_ino,
            before.st_size,
            before.st_mtime_ns,
        ) != (
            after.st_dev,
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
        ):
            raise PublicationError(
                "transaction log changed while reading"
            )
        return b"".join(chunks)

    def _read_state(
        self,
    ) -> tuple[
        dict[str, object],
        list[dict[str, object]],
        int,
        bool,
    ]:
        if self.identity is None:
            raise PublicationError("transaction log is unavailable")
        payload = self._read_payload()
        if not payload or b"\n" not in payload:
            raise PublicationError(
                "transaction log ownership is unverified"
            )
        parts = payload.split(b"\n")
        complete_lines = parts[:-1]
        if not complete_lines or not complete_lines[0]:
            raise PublicationError(
                "transaction log header is invalid"
            )
        try:
            header_document = json.loads(
                complete_lines[0].decode("utf-8")
            )
        except (UnicodeError, json.JSONDecodeError):
            raise PublicationError(
                "transaction log header is invalid"
            ) from None
        header = _validate_transaction_log_header(
            header_document,
            expected_identity=self.identity,
        )
        records: list[dict[str, object]] = []
        previous_digest: str | None = str(header["recordDigest"])
        transaction_phases: dict[str, tuple[int, str]] = {}
        for line in complete_lines[1:]:
            if not line or len(line) > 1024 * 1024:
                raise PublicationError(
                    "transaction log record is invalid"
                )
            try:
                document = json.loads(line.decode("utf-8"))
            except (UnicodeError, json.JSONDecodeError):
                raise PublicationError(
                    "transaction log record is invalid"
                ) from None
            record = _validate_transaction_record(
                document,
                expected_journal_identity=self.identity,
                expected_previous_digest=previous_digest,
                transaction_phases=transaction_phases,
            )
            records.append(record)
            previous_digest = str(record["recordDigest"])
        complete_length = payload.rfind(b"\n") + 1
        return (
            header,
            records,
            complete_length,
            not payload.endswith(b"\n"),
        )

    def read_records(self) -> list[dict[str, object]]:
        header, records, _complete_length, _partial = (
            self._read_state()
        )
        self.header = header
        return records

    def append_phase(
        self,
        *,
        nonce: str,
        phase: str,
        names: dict[str, str],
        old_digest: str | None,
        new_digest: str,
        identities: dict[str, object],
    ) -> dict[str, object]:
        if self.descriptor is None or self.identity is None:
            raise PublicationError("transaction log is unavailable")
        header, records, complete_length, has_partial_tail = (
            self._read_state()
        )
        self.header = header
        if has_partial_tail:
            try:
                os.ftruncate(self.descriptor, complete_length)
                _windows_flush_handle(self.windows_handle)
            except (KeyboardInterrupt, MemoryError, SystemExit):
                raise
            except Exception:
                raise PublicationError(
                    "transaction log tail could not be recovered"
                ) from None
        nonce_records = [
            record for record in records if record["nonce"] == nonce
        ]
        sequence = len(nonce_records)
        previous_digest = (
            str(header["recordDigest"])
            if not records
            else str(records[-1]["recordDigest"])
        )
        record: dict[str, object] = {
            "schemaVersion": TRANSACTION_LOG_SCHEMA_VERSION,
            "journalIdentity": self.identity.to_json(),
            "nonce": nonce,
            "sequence": sequence,
            "phase": phase,
            "names": dict(names),
            "oldDigest": old_digest,
            "newDigest": new_digest,
            "prevRecordDigest": previous_digest,
            "identities": dict(identities),
        }
        record["recordDigest"] = _record_digest(record)
        phases = {
            str(existing["nonce"]): (
                int(existing["sequence"]),
                str(existing["phase"]),
            )
            for existing in records
        }
        _validate_transaction_record(
            record,
            expected_journal_identity=self.identity,
            expected_previous_digest=previous_digest,
            transaction_phases=phases,
        )
        line = _canonical_record_payload(record) + b"\n"
        os.lseek(self.descriptor, 0, os.SEEK_END)
        offset = 0
        while offset < len(line):
            written = os.write(self.descriptor, line[offset:])
            if written <= 0:
                raise PublicationError(
                    "transaction log append failed"
                )
            offset += written
        _windows_flush_handle(self.windows_handle)
        return record

    def close(self) -> None:
        descriptor = self.descriptor
        if descriptor is None:
            return
        active_error = sys.exception()
        try:
            _close_transaction_log_descriptor(descriptor)
        except BaseException:
            descriptor_retained = True
            try:
                os.fstat(descriptor)
            except OSError:
                descriptor_retained = False
                self.descriptor = None
            except BaseException:
                pass
            if active_error is not None:
                try:
                    note = "transaction log cleanup failed"
                    if descriptor_retained:
                        note += "; descriptor retained"
                    active_error.add_note(note)
                except BaseException:
                    pass
                return
            raise
        self.descriptor = None

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        self.close()
        return False


def open_transaction_log(
    output: OutputDirectory,
) -> PersistentTransactionLog:
    return PersistentTransactionLog(output)


def _windows_open_lock_file(path: Path) -> int:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    handle = create_file(
        str(path),
        _GENERIC_READ | _GENERIC_WRITE,
        _FILE_SHARE_READ | _FILE_SHARE_WRITE,
        None,
        _OPEN_ALWAYS,
        _FILE_ATTRIBUTE_NORMAL | _FILE_FLAG_OPEN_REPARSE_POINT,
        None,
    )
    invalid_handle = ctypes.c_void_p(-1).value
    if handle == invalid_handle:
        raise PublicationError("index lock could not be opened")
    try:
        flags = os.O_RDWR | getattr(os, "O_BINARY", 0)
        return msvcrt.open_osfhandle(handle, flags)
    except BaseException:
        kernel32.CloseHandle(handle)
        raise


def _open_lock_file(output: OutputDirectory) -> int:
    output.assert_stable()
    if os.name == "nt":
        return _windows_open_lock_file(output.child(LOCK_NAME))
    if output.file_descriptor is not None:
        return os.open(
            LOCK_NAME,
            _posix_lock_open_flags(),
            0o600,
            dir_fd=output.file_descriptor,
        )
    raise PublicationError("output directory is unavailable")


def _validate_lock_descriptor(descriptor: int) -> None:
    try:
        file_stat = os.fstat(descriptor)
    except OSError:
        raise PublicationError(
            "index lock could not be inspected"
        ) from None
    attributes = getattr(file_stat, "st_file_attributes", 0)
    reparse_flag = getattr(
        stat,
        "FILE_ATTRIBUTE_REPARSE_POINT",
        0x400,
    )
    if (
        not stat.S_ISREG(file_stat.st_mode)
        or bool(attributes & reparse_flag)
        or file_stat.st_nlink != 1
    ):
        raise PublicationError("index lock file is invalid")


def _windows_lock(descriptor: int) -> None:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    lock_file = kernel32.LockFileEx
    lock_file.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(_Overlapped),
    ]
    lock_file.restype = wintypes.BOOL
    overlapped = _Overlapped()
    if not lock_file(
        msvcrt.get_osfhandle(descriptor),
        _LOCKFILE_EXCLUSIVE_LOCK | _LOCKFILE_FAIL_IMMEDIATELY,
        0,
        1,
        0,
        ctypes.byref(overlapped),
    ):
        error = ctypes.get_last_error()
        if error in {32, 33, 158}:
            raise LockUnavailable("another index operation is active")
        raise PublicationError("index lock could not be acquired")


def _windows_unlock(descriptor: int) -> None:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    unlock_file = kernel32.UnlockFileEx
    unlock_file.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(_Overlapped),
    ]
    unlock_file.restype = wintypes.BOOL
    overlapped = _Overlapped()
    if not unlock_file(
        msvcrt.get_osfhandle(descriptor),
        0,
        1,
        0,
        ctypes.byref(overlapped),
    ):
        raise PublicationError("index lock could not be released")


def _acquire_os_lock(descriptor: int) -> None:
    if os.name == "nt":
        _windows_lock(descriptor)
        return
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise LockUnavailable("another index operation is active") from None
    except OSError:
        raise PublicationError("index lock could not be acquired") from None


def _release_os_lock(descriptor: int) -> None:
    if os.name == "nt":
        _windows_unlock(descriptor)
        return
    try:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
    except OSError:
        raise PublicationError("index lock could not be released") from None


@contextmanager
def exclusive_index_lock(
    output: OutputDirectory,
) -> Iterator[None]:
    descriptor: int | None = None
    locked = False
    body_error: BaseException | None = None
    try:
        descriptor = _open_lock_file(output)
        _validate_lock_descriptor(descriptor)
        _acquire_os_lock(descriptor)
        locked = True
        _validate_lock_descriptor(descriptor)
        diagnostic = (
            f"pid={os.getpid()} started={int(__import__('time').time())}\n"
        ).encode("ascii")
        os.lseek(descriptor, 0, os.SEEK_SET)
        os.ftruncate(descriptor, 0)
        os.write(descriptor, diagnostic)
        os.fsync(descriptor)
        try:
            yield
        except BaseException as error:
            body_error = error
            raise
    finally:
        release_error: BaseException | None = None
        if descriptor is not None and locked:
            try:
                _release_os_lock(descriptor)
            except BaseException as error:
                release_error = error
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                if body_error is None and release_error is None:
                    release_error = PublicationError(
                        "index lock could not be closed"
                    )
        if release_error is not None and body_error is None:
            raise release_error from None


def _read_optional(output: OutputDirectory, name: str) -> bytes | None:
    snapshot = output.read_artifact(name)
    return None if snapshot is None else snapshot.payload


def _unlink(output: OutputDirectory, name: str) -> None:
    try:
        if output.file_descriptor is not None:
            os.unlink(name, dir_fd=output.file_descriptor)
        else:
            output.child(name).unlink()
    except FileNotFoundError:
        return
    except OSError:
        raise PublicationError("publication artifact cannot be removed") from None


def _open_new(output: OutputDirectory, name: str) -> int:
    if not _safe_name(name):
        raise PublicationError("publication filename is invalid")
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    try:
        if output.file_descriptor is not None:
            return os.open(
                name,
                flags,
                0o600,
                dir_fd=output.file_descriptor,
            )
        return os.open(output.child(name), flags, 0o600)
    except OSError:
        raise PublicationError(
            "publication artifact could not be created"
        ) from None


def _write_durable(
    output: OutputDirectory,
    name: str,
    payload: bytes,
) -> ArtifactIdentity:
    descriptor: int | None = None
    owned_descriptor: int | None = None
    identity: ArtifactIdentity | None = None
    completed = False
    try:
        descriptor = _open_new(output, name)
        identity = _artifact_identity_from_descriptor(descriptor)
        owned_descriptor = descriptor
        descriptor = None
        _write_payload_to_descriptor(owned_descriptor, payload)
        owned_descriptor = None
        _fsync_directory(output)
        snapshot = output.read_artifact(name)
        if snapshot is None or snapshot.payload != payload:
            raise PublicationError(
                "publication artifact verification failed"
            )
        completed = True
        return snapshot.identity
    except PublicationError:
        raise
    except (KeyboardInterrupt, MemoryError, SystemExit):
        raise
    except OSError:
        raise PublicationError(
            "publication artifact could not be written"
        ) from None
    finally:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
        if owned_descriptor is not None:
            try:
                os.close(owned_descriptor)
            except OSError:
                pass
        if not completed and identity is not None:
            try:
                snapshot = output.read_artifact(name)
                if (
                    snapshot is not None
                    and snapshot.identity == identity
                ):
                    _unlink(output, name)
                    _fsync_directory(output)
            except BaseException:
                pass


def _write_payload_to_descriptor(
    descriptor: int,
    payload: bytes,
) -> None:
    with os.fdopen(descriptor, "wb", closefd=True) as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())


def _durable_replace(
    output: OutputDirectory,
    source_name: str,
    target_name: str,
) -> None:
    output.assert_stable()
    try:
        if os.name == "nt":
            _windows_durable_replace(
                output.child(source_name),
                output.child(target_name),
            )
        else:
            if output.file_descriptor is None:
                raise OSError("output directory handle is unavailable")
            os.replace(
                source_name,
                target_name,
                src_dir_fd=output.file_descriptor,
                dst_dir_fd=output.file_descriptor,
            )
            _fsync_directory(output)
    except (KeyboardInterrupt, MemoryError, SystemExit):
        raise
    except OSError:
        raise PublicationError(
            "publication artifact could not be replaced"
        ) from None
    output.assert_stable()


def _fsync_directory(output: OutputDirectory) -> None:
    if output.file_descriptor is not None:
        os.fsync(output.file_descriptor)


def _snapshot_matches(
    snapshot: ArtifactSnapshot | None,
    *,
    digest: str | None,
    identity: ArtifactIdentity | None,
) -> bool:
    if digest is None or identity is None:
        return snapshot is None and digest is None and identity is None
    return (
        snapshot is not None
        and snapshot.identity == identity
        and _sha256(snapshot.payload) == digest
    )


def _unlink_verified(
    output: OutputDirectory,
    name: str,
    *,
    digest: str | None = None,
    identity: ArtifactIdentity | None = None,
) -> None:
    snapshot = output.read_artifact(name)
    if snapshot is None:
        return
    if (
        identity is not None
        and snapshot.identity != identity
    ) or (
        digest is not None
        and _sha256(snapshot.payload) != digest
    ):
        raise PublicationError(
            "publication artifact ownership changed"
        )
    _unlink(output, name)
    _fsync_directory(output)


def _read_artifact_location(
    output: OutputDirectory,
    journal: Journal,
    original_name: str,
    garbage_key: str,
) -> tuple[str | None, ArtifactSnapshot | None]:
    original = output.read_artifact(original_name)
    garbage_name = journal.garbage_names[garbage_key]
    garbage = output.read_artifact(garbage_name)
    if original is not None and garbage is not None:
        raise PublicationError(
            "publication cleanup state is inconsistent"
        )
    if original is not None:
        return original_name, original
    if garbage is not None:
        return garbage_name, garbage
    return None, None


def _windows_cleanup_artifact(
    output: OutputDirectory,
    journal: Journal,
    *,
    original_name: str,
    garbage_key: str,
    digest: str | None = None,
    identity: ArtifactIdentity | None = None,
) -> None:
    location, snapshot = _read_artifact_location(
        output,
        journal,
        original_name,
        garbage_key,
    )
    if location is None or snapshot is None:
        return
    if (
        identity is not None
        and snapshot.identity != identity
    ) or (
        digest is not None
        and _sha256(snapshot.payload) != digest
    ):
        raise PublicationError(
            "publication artifact ownership changed"
        )
    garbage_name = journal.garbage_names[garbage_key]
    if location == original_name:
        _durable_replace(output, original_name, garbage_name)
        moved = output.read_artifact(garbage_name)
        if (
            moved is None
            or moved.identity != snapshot.identity
            or moved.payload != snapshot.payload
        ):
            raise PublicationError(
                "publication garbage identity changed"
            )
    _unlink_verified(
        output,
        garbage_name,
        digest=digest,
        identity=identity,
    )


def _cleanup_transaction(
    output: OutputDirectory,
    journal: Journal,
    *,
    marker_name: str = JOURNAL_NAME,
) -> None:
    journal_temp_name = JOURNAL_TEMP_NAME_TEMPLATE.format(
        nonce=journal.nonce
    )
    if os.name == "nt":
        _windows_cleanup_artifact(
            output,
            journal,
            original_name=journal.temp_name,
            garbage_key="temp",
            digest=journal.new_digest,
            identity=journal.temp_identity,
        )
        _windows_cleanup_artifact(
            output,
            journal,
            original_name=journal.backup_name,
            garbage_key="backup",
            digest=journal.old_digest,
            identity=journal.backup_identity,
        )
        _windows_cleanup_artifact(
            output,
            journal,
            original_name=journal_temp_name,
            garbage_key="journalTemp",
        )
    else:
        _unlink_verified(
            output,
            journal.temp_name,
            digest=journal.new_digest,
            identity=journal.temp_identity,
        )
        _unlink_verified(
            output,
            journal.backup_name,
            digest=journal.old_digest,
            identity=journal.backup_identity,
        )
        _unlink_verified(output, journal_temp_name)
    marker = output.read_artifact(marker_name)
    if marker is not None:
        try:
            marker_journal = _parse_journal(marker.payload)
        except PublicationError:
            raise PublicationError(
                "publication marker ownership changed"
            ) from None
        if marker_journal != journal:
            raise PublicationError(
                "publication marker ownership changed"
            )
        _unlink(output, marker_name)
        _fsync_directory(output)


def _backup_is_preserved(
    output: OutputDirectory,
    journal: Journal,
) -> bool:
    if journal.old_digest is None:
        return False
    try:
        snapshot = output.read_artifact(journal.backup_name)
    except BaseException:
        return False
    return _snapshot_matches(
        snapshot,
        digest=journal.old_digest,
        identity=journal.backup_identity,
    )


def _rollback_failure_note(error: BaseException) -> str:
    if isinstance(error, PublicationRollbackError):
        if error.backup_preserved:
            return "catalog rollback failed; backup preserved"
        if error.new_catalog_may_remain:
            return "catalog rollback failed; new catalog may remain"
    return "catalog rollback failed"


def _add_rollback_note(
    original: BaseException,
    rollback_error: BaseException,
) -> None:
    try:
        add_note = getattr(original, "add_note", None)
        if callable(add_note):
            add_note(_rollback_failure_note(rollback_error))
    except BaseException:
        pass


def _rollback_prepared_transaction(
    output: OutputDirectory,
    journal: Journal,
) -> None:
    target = output.read_artifact(journal.target_name)
    if _snapshot_matches(
        target,
        digest=journal.old_digest,
        identity=journal.old_target_identity,
    ):
        _cleanup_transaction(output, journal)
        return
    expected_published_identity = (
        journal.published_target_identity
        or journal.temp_identity
    )
    if not _snapshot_matches(
        target,
        digest=journal.new_digest,
        identity=expected_published_identity,
    ):
        raise PublicationRollbackError(
            backup_preserved=_backup_is_preserved(output, journal)
        )

    if journal.old_digest is None:
        try:
            _unlink(output, journal.target_name)
            _fsync_directory(output)
        except BaseException:
            remaining = output.read_artifact(journal.target_name)
            if remaining is not None:
                raise PublicationRollbackError(
                    backup_preserved=False,
                    new_catalog_may_remain=(
                        _sha256(remaining.payload)
                        == journal.new_digest
                        and remaining.identity
                        == expected_published_identity
                    ),
                ) from None
        if output.read_artifact(journal.target_name) is not None:
            raise PublicationRollbackError(
                backup_preserved=False,
                new_catalog_may_remain=True,
            )
    else:
        backup = output.read_artifact(journal.backup_name)
        if not _snapshot_matches(
            backup,
            digest=journal.old_digest,
            identity=journal.backup_identity,
        ):
            raise PublicationRollbackError(
                backup_preserved=False
            )
        try:
            _durable_replace(
                output,
                journal.backup_name,
                journal.target_name,
            )
        except BaseException:
            restored = output.read_artifact(journal.target_name)
            if not _snapshot_matches(
                restored,
                digest=journal.old_digest,
                identity=journal.backup_identity,
            ):
                raise PublicationRollbackError(
                    backup_preserved=_backup_is_preserved(
                        output,
                        journal,
                    )
                ) from None
        restored = output.read_artifact(journal.target_name)
        if not _snapshot_matches(
            restored,
            digest=journal.old_digest,
            identity=journal.backup_identity,
        ):
            raise PublicationRollbackError(
                backup_preserved=_backup_is_preserved(output, journal)
            )
    _cleanup_transaction(output, journal)


def _cleanup_unjournaled(
    output: OutputDirectory,
    journal: Journal,
) -> None:
    for name in (
        journal.temp_name,
        journal.backup_name,
        JOURNAL_TEMP_NAME_TEMPLATE.format(nonce=journal.nonce),
    ):
        _unlink(output, name)
        _fsync_directory(output)


def _list_names(output: OutputDirectory) -> list[str]:
    try:
        if output.file_descriptor is not None:
            return os.listdir(output.file_descriptor)
        return os.listdir(output.path)
    except OSError:
        raise PublicationError(
            "publication artifacts cannot be inspected"
        ) from None


def _recover_completed_publications(output: OutputDirectory) -> None:
    completed_names = sorted(
        name
        for name in _list_names(output)
        if _COMPLETED_PATTERN.fullmatch(name) is not None
    )
    for completed_name in completed_names:
        match = _COMPLETED_PATTERN.fullmatch(completed_name)
        if match is None:
            raise PublicationError(
                "publication completed marker is invalid"
            )
        payload = _read_optional(output, completed_name)
        if payload is None:
            continue
        journal = _parse_journal(payload)
        if journal.phase != "published" or journal.nonce != match.group(1):
            raise PublicationError(
                "publication completed marker is invalid"
            )
        target = output.read_artifact(journal.target_name)
        if not _snapshot_matches(
            target,
            digest=journal.new_digest,
            identity=journal.published_target_identity,
        ):
            raise PublicationError(
                "publication recovery state is inconsistent"
            )
        if not _recovery_artifacts_are_owned(output, journal):
            raise PublicationError(
                "publication recovery state is inconsistent"
            )
        _cleanup_transaction(
            output,
            journal,
            marker_name=completed_name,
        )


def _optional_artifact_is_owned(
    snapshot: ArtifactSnapshot | None,
    *,
    digest: str | None,
    identity: ArtifactIdentity | None,
) -> bool:
    if snapshot is None:
        return True
    if digest is None or _sha256(snapshot.payload) != digest:
        return False
    return identity is None or snapshot.identity == identity


def _recovery_artifacts_are_owned(
    output: OutputDirectory,
    journal: Journal,
) -> bool:
    _, temp = _read_artifact_location(
        output,
        journal,
        journal.temp_name,
        "temp",
    )
    _, backup = _read_artifact_location(
        output,
        journal,
        journal.backup_name,
        "backup",
    )
    return _optional_artifact_is_owned(
        temp,
        digest=journal.new_digest,
        identity=journal.temp_identity,
    ) and _optional_artifact_is_owned(
        backup,
        digest=journal.old_digest,
        identity=journal.backup_identity,
    )


def _legacy_recover_publication_disabled(
    output: OutputDirectory,
) -> None:
    output.assert_stable()
    journal_snapshot = output.read_artifact(JOURNAL_NAME)
    if journal_snapshot is None:
        _recover_completed_publications(output)
        return
    journal = _parse_journal(journal_snapshot.payload)
    target = output.read_artifact(journal.target_name)
    if not _recovery_artifacts_are_owned(output, journal):
        raise PublicationError(
            "publication recovery state is inconsistent"
        )
    target_is_old = _snapshot_matches(
        target,
        digest=journal.old_digest,
        identity=journal.old_target_identity,
    )
    target_is_new = _snapshot_matches(
        target,
        digest=journal.new_digest,
        identity=(
            journal.published_target_identity
            or journal.temp_identity
        ),
    )
    if journal.phase == "intent" and target_is_old:
        _cleanup_transaction(output, journal)
        return
    if journal.phase == "prepared" and (
        target_is_old or target_is_new
    ):
        _cleanup_transaction(output, journal)
        return
    if journal.phase == "published" and target_is_new:
        _cleanup_transaction(output, journal)
        return
    raise PublicationError("publication recovery state is inconsistent")


def _journal_payload(journal: Journal) -> bytes:
    document = {
        "schemaVersion": JOURNAL_SCHEMA_VERSION,
        "nonce": journal.nonce,
        "phase": journal.phase,
        "targetName": journal.target_name,
        "tempName": journal.temp_name,
        "backupName": journal.backup_name,
        "garbageNames": journal.garbage_names,
        "oldDigest": journal.old_digest,
        "newDigest": journal.new_digest,
        "oldTargetIdentity": (
            None
            if journal.old_target_identity is None
            else journal.old_target_identity.to_json()
        ),
        "tempIdentity": (
            None
            if journal.temp_identity is None
            else journal.temp_identity.to_json()
        ),
        "backupIdentity": (
            None
            if journal.backup_identity is None
            else journal.backup_identity.to_json()
        ),
        "publishedTargetIdentity": (
            None
            if journal.published_target_identity is None
            else journal.published_target_identity.to_json()
        ),
    }
    return (
        json.dumps(
            document,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            indent=2,
        )
        + "\n"
    ).encode("utf-8")


def _garbage_names(nonce: str) -> dict[str, str]:
    return {
        "temp": GARBAGE_NAME_TEMPLATE.format(
            nonce=nonce,
            kind="temp",
        ),
        "backup": GARBAGE_NAME_TEMPLATE.format(
            nonce=nonce,
            kind="backup",
        ),
        "journalTemp": GARBAGE_NAME_TEMPLATE.format(
            nonce=nonce,
            kind="journal-temp",
        ),
    }


def _write_initial_journal(
    output: OutputDirectory,
    journal: Journal,
) -> None:
    _write_durable(
        output,
        JOURNAL_NAME,
        _journal_payload(journal),
    )


def _journal_belongs_to_intent(
    candidate: Journal,
    intent: Journal,
) -> bool:
    return (
        candidate.nonce == intent.nonce
        and candidate.target_name == intent.target_name
        and candidate.temp_name == intent.temp_name
        and candidate.backup_name == intent.backup_name
        and candidate.garbage_names == intent.garbage_names
        and candidate.old_digest == intent.old_digest
        and candidate.new_digest == intent.new_digest
        and candidate.old_target_identity
        == intent.old_target_identity
    )


def _write_journal(
    output: OutputDirectory,
    journal: Journal,
) -> None:
    journal_temp_name = JOURNAL_TEMP_NAME_TEMPLATE.format(
        nonce=journal.nonce
    )
    _write_durable(
        output,
        journal_temp_name,
        _journal_payload(journal),
    )
    _durable_replace(output, journal_temp_name, JOURNAL_NAME)


def _legacy_publish_catalog_disabled(
    output: OutputDirectory,
    payload: bytes,
    *,
    lifecycle_hook=None,
    readback_validator=None,
) -> None:
    if not isinstance(payload, bytes):
        raise PublicationError("catalog payload is invalid")
    if lifecycle_hook is not None and not callable(lifecycle_hook):
        raise PublicationError("publication lifecycle hook is invalid")
    if (
        readback_validator is not None
        and not callable(readback_validator)
    ):
        raise PublicationError("publication readback validator is invalid")
    if _read_optional(output, JOURNAL_NAME) is not None:
        raise PublicationError("publication recovery is required")

    nonce = secrets.token_hex(16)
    temp_name = TEMP_NAME_TEMPLATE.format(nonce=nonce)
    backup_name = BACKUP_NAME_TEMPLATE.format(nonce=nonce)
    old_snapshot = output.read_artifact(TARGET_NAME)
    old_payload = (
        None if old_snapshot is None else old_snapshot.payload
    )
    old_digest = (
        None if old_snapshot is None else _sha256(old_snapshot.payload)
    )
    new_digest = _sha256(payload)
    intent = Journal(
        nonce=nonce,
        phase="intent",
        target_name=TARGET_NAME,
        temp_name=temp_name,
        backup_name=backup_name,
        garbage_names=_garbage_names(nonce),
        old_digest=old_digest,
        new_digest=new_digest,
        old_target_identity=(
            None if old_snapshot is None else old_snapshot.identity
        ),
        temp_identity=None,
        backup_identity=None,
        published_target_identity=None,
    )
    journal_state: Journal | None = None
    committed = False
    commit_started = False
    completed_name = COMPLETED_NAME_TEMPLATE.format(nonce=nonce)
    published: Journal | None = None
    try:
        _write_initial_journal(output, intent)
        journal_state = intent
        if lifecycle_hook is not None:
            lifecycle_hook("after-intent", intent)

        temp_identity = _write_durable(output, temp_name, payload)
        if lifecycle_hook is not None:
            lifecycle_hook("after-temp", intent)
        backup_identity = None
        if old_payload is not None:
            backup_identity = _write_durable(
                output,
                backup_name,
                old_payload,
            )
        if lifecycle_hook is not None:
            lifecycle_hook("after-backup", intent)
        prepared = Journal(
            nonce=nonce,
            phase="prepared",
            target_name=TARGET_NAME,
            temp_name=temp_name,
            backup_name=backup_name,
            garbage_names=_garbage_names(nonce),
            old_digest=old_digest,
            new_digest=new_digest,
            old_target_identity=(
                None
                if old_snapshot is None
                else old_snapshot.identity
            ),
            temp_identity=temp_identity,
            backup_identity=backup_identity,
            published_target_identity=None,
        )
        _write_journal(output, prepared)
        journal_state = prepared
        if lifecycle_hook is not None:
            lifecycle_hook("after-prepared", prepared)
            lifecycle_hook("before-publish", prepared)

        current = output.read_artifact(TARGET_NAME)
        if not _snapshot_matches(
            current,
            digest=old_digest,
            identity=intent.old_target_identity,
        ):
            raise PublicationError(
                "catalog target changed before publish"
            )

        _durable_replace(output, temp_name, TARGET_NAME)
        if lifecycle_hook is not None:
            lifecycle_hook("after-publish", prepared)

        published_snapshot = output.read_artifact(TARGET_NAME)
        if not _snapshot_matches(
            published_snapshot,
            digest=new_digest,
            identity=temp_identity,
        ):
            raise PublicationError(
                "catalog target changed after publish"
            )
        if published_snapshot is None:
            raise PublicationError(
                "catalog target changed after publish"
            )
        if readback_validator is not None:
            readback_validator(published_snapshot.payload)

        published = Journal(
            nonce=nonce,
            phase="published",
            target_name=TARGET_NAME,
            temp_name=temp_name,
            backup_name=backup_name,
            garbage_names=_garbage_names(nonce),
            old_digest=old_digest,
            new_digest=new_digest,
            old_target_identity=intent.old_target_identity,
            temp_identity=temp_identity,
            backup_identity=backup_identity,
            published_target_identity=published_snapshot.identity,
        )
        _write_journal(output, published)
        journal_state = published
        if lifecycle_hook is not None:
            lifecycle_hook("after-published", published)
        if os.name == "nt":
            commit_started = True
            _durable_replace(output, JOURNAL_NAME, completed_name)
            committed = True
            if lifecycle_hook is not None:
                lifecycle_hook("after-committed", published)
            _cleanup_transaction(
                output,
                published,
                marker_name=completed_name,
            )
        else:
            committed = True
            _cleanup_transaction(output, published)
    except PublicationCrash:
        raise
    except BaseException as original:
        active_journal = output.read_artifact(JOURNAL_NAME)
        if active_journal is not None:
            try:
                disk_journal = _parse_journal(
                    active_journal.payload
                )
            except PublicationError:
                disk_journal = None
            if (
                disk_journal is not None
                and _journal_belongs_to_intent(
                    disk_journal,
                    intent,
                )
            ):
                journal_state = disk_journal
        if commit_started and not committed:
            marker_payload = _read_optional(output, completed_name)
            if marker_payload is not None:
                try:
                    marker = _parse_journal(marker_payload)
                except PublicationError:
                    marker = None
                if (
                    marker is not None
                    and marker == published
                    and _read_optional(output, TARGET_NAME) == payload
                ):
                    committed = True
        if committed:
            if isinstance(
                original,
                (KeyboardInterrupt, MemoryError, SystemExit),
            ) or not isinstance(original, Exception):
                raise original from None
            if isinstance(original, PublicationError):
                raise original from None
            raise PublicationError(
                "catalog commit cleanup failed"
            ) from None

        rollback_error: BaseException | None = None
        try:
            if journal_state is not None:
                _rollback_prepared_transaction(
                    output,
                    journal_state,
                )
            else:
                _cleanup_unjournaled(output, intent)
        except BaseException as error:
            rollback_error = error

        if isinstance(
            original,
            (KeyboardInterrupt, MemoryError, SystemExit),
        ) or not isinstance(original, Exception):
            if rollback_error is not None:
                _add_rollback_note(original, rollback_error)
            raise original from None
        if rollback_error is not None:
            raise PublicationRollbackError(
                backup_preserved=(
                    isinstance(
                        rollback_error,
                        PublicationRollbackError,
                    )
                    and rollback_error.backup_preserved
                ),
                new_catalog_may_remain=(
                    isinstance(
                        rollback_error,
                        PublicationRollbackError,
                    )
                    and rollback_error.new_catalog_may_remain
                ),
            ) from None
        if isinstance(original, PublicationError):
            raise original from None
        raise PublicationError("catalog could not be published") from None


def _move_file_ex(
    source: Path,
    target: Path,
    *,
    replace_existing: bool,
    write_through: bool,
) -> None:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    move = kernel32.MoveFileExW
    move.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
    ]
    move.restype = wintypes.BOOL
    flags = 0
    if replace_existing:
        flags |= _MOVEFILE_REPLACE_EXISTING
    if write_through:
        flags |= _MOVEFILE_WRITE_THROUGH
    if not move(str(source), str(target), flags):
        raise ctypes.WinError(ctypes.get_last_error())


def _windows_durable_replace(source: Path, target: Path) -> None:
    _move_file_ex(
        source,
        target,
        replace_existing=True,
        write_through=True,
    )


def _handle_transaction_names(nonce: str) -> dict[str, str]:
    return {
        "target": TARGET_NAME,
        "temp": TEMP_NAME_TEMPLATE.format(nonce=nonce),
        "backup": BACKUP_NAME_TEMPLATE.format(nonce=nonce),
        "garbageTemp": (
            f".video-catalog.garbage.{nonce}.temp"
        ),
        "garbageBackup": (
            f".video-catalog.garbage.{nonce}.backup"
        ),
    }


def _identity_json(
    identity: ArtifactIdentity | None,
) -> dict[str, int] | None:
    return None if identity is None else identity.to_json()


def _identity_from_record(
    record: dict[str, object],
    name: str,
) -> ArtifactIdentity | None:
    identities = record["identities"]
    if not isinstance(identities, dict):
        raise PublicationError("transaction log record is invalid")
    return _parse_identity(identities.get(name))


def _open_optional_artifact_handle(
    output: OutputDirectory,
    name: str,
    *,
    mutable: bool,
) -> WindowsArtifactHandle | None:
    try:
        return output.open_artifact_handle(name, mutable=mutable)
    except FileNotFoundError:
        return None


def _handle_matches(
    handle: WindowsArtifactHandle | None,
    *,
    digest: str | None,
    identity: ArtifactIdentity | None,
) -> bool:
    if digest is None or identity is None:
        return handle is None and digest is None and identity is None
    if handle is None:
        return False
    snapshot = handle.snapshot()
    return (
        snapshot.identity == identity
        and _sha256(snapshot.payload) == digest
    )


def _handle_identity_matches(
    handle: WindowsArtifactHandle | None,
    identity: ArtifactIdentity | None,
) -> bool:
    if handle is None or identity is None:
        return False
    return handle.snapshot().identity == identity


def _dispose_owned_handle(
    handle: WindowsArtifactHandle,
    garbage_name: str,
) -> None:
    if handle.name != garbage_name:
        handle.rename_no_replace(garbage_name)
    try:
        handle.delete_on_close()
    except PublicationError:
        return


def _close_artifact_handles(
    handles: tuple[WindowsArtifactHandle | None, ...],
) -> None:
    active_error = sys.exception()
    first_close_error: BaseException | None = None
    for handle in handles:
        if handle is None:
            continue
        try:
            handle.close()
        except BaseException as error:
            if first_close_error is None:
                first_close_error = error
    if first_close_error is None:
        return
    if active_error is not None:
        try:
            active_error.add_note(
                "publication handle cleanup failed"
            )
        except BaseException:
            pass
        return
    raise first_close_error from None


def _records_for_last_transaction(
    transaction_log: PersistentTransactionLog,
) -> list[dict[str, object]]:
    records = transaction_log.read_records()
    if not records:
        return []
    nonce = records[-1]["nonce"]
    return [record for record in records if record["nonce"] == nonce]


def _append_recovered_commit(
    transaction_log: PersistentTransactionLog,
    record: dict[str, object],
    *,
    phase: str,
    published_identity: ArtifactIdentity,
) -> dict[str, object]:
    identities = dict(record["identities"])
    identities["publishedTarget"] = published_identity.to_json()
    return transaction_log.append_phase(
        nonce=str(record["nonce"]),
        phase=phase,
        names=dict(record["names"]),
        old_digest=record["oldDigest"],
        new_digest=str(record["newDigest"]),
        identities=identities,
    )


def _cleanup_completed_record(
    output: OutputDirectory,
    record: dict[str, object],
) -> None:
    names = record["names"]
    if not isinstance(names, dict):
        raise PublicationError("transaction log record is invalid")
    cleanup_specs = (
        (
            (
                str(names["temp"]),
                str(names["garbageTemp"]),
            ),
            str(record["newDigest"]),
            _identity_from_record(record, "publishedTarget")
            or _identity_from_record(record, "temp"),
        ),
        (
            (
                str(names["backup"]),
                str(names["garbageBackup"]),
            ),
            record["oldDigest"],
            _identity_from_record(record, "backup"),
        ),
    )
    opened: list[
        tuple[
            WindowsArtifactHandle,
            str,
            str | None,
            ArtifactIdentity | None,
            str,
        ]
    ] = []
    try:
        for (
            candidate_names,
            expected_digest,
            expected_identity,
        ) in cleanup_specs:
            garbage_name = (
                str(names["garbageTemp"])
                if candidate_names[0] == str(names["temp"])
                else str(names["garbageBackup"])
            )
            for name in candidate_names:
                handle = _open_optional_artifact_handle(
                    output,
                    name,
                    mutable=True,
                )
                if handle is not None:
                    opened.append(
                        (
                            handle,
                            name,
                            expected_digest,
                            expected_identity,
                            garbage_name,
                        )
                    )
        for (
            handle,
            _name,
            expected_digest,
            expected_identity,
            garbage_name,
        ) in opened:
            if not _handle_matches(
                handle,
                digest=expected_digest,
                identity=expected_identity,
            ):
                raise PublicationError(
                    "transaction garbage ownership changed"
                )
            _dispose_owned_handle(handle, garbage_name)
    finally:
        _close_artifact_handles(
            tuple(item[0] for item in opened)
        )


def _recover_with_transaction_log(
    output: OutputDirectory,
    transaction_log: PersistentTransactionLog,
) -> None:
    transaction_records = _records_for_last_transaction(
        transaction_log
    )
    if not transaction_records:
        return
    record = transaction_records[-1]
    phase = str(record["phase"])
    names = record["names"]
    if not isinstance(names, dict):
        raise PublicationError("transaction log record is invalid")
    if phase == "completed":
        target: WindowsArtifactHandle | None = None
        try:
            target = _open_optional_artifact_handle(
                output,
                str(names["target"]),
                mutable=False,
            )
            if not _handle_matches(
                target,
                digest=str(record["newDigest"]),
                identity=_identity_from_record(
                    record,
                    "publishedTarget",
                ),
            ):
                raise PublicationError(
                    "transaction recovery state is inconsistent"
                )
        finally:
            _close_artifact_handles((target,))
        _cleanup_completed_record(output, record)
        return

    target: WindowsArtifactHandle | None = None
    temp: WindowsArtifactHandle | None = None
    backup: WindowsArtifactHandle | None = None
    try:
        target = _open_optional_artifact_handle(
            output,
            str(names["target"]),
            mutable=True,
        )
        temp = _open_optional_artifact_handle(
            output,
            str(names["temp"]),
            mutable=True,
        )
        backup = _open_optional_artifact_handle(
            output,
            str(names["backup"]),
            mutable=True,
        )
        old_digest = record["oldDigest"]
        new_digest = str(record["newDigest"])
        old_identity = _identity_from_record(record, "oldTarget")
        temp_identity = _identity_from_record(record, "temp")
        backup_identity = _identity_from_record(record, "backup")
        published_identity = _identity_from_record(
            record,
            "publishedTarget",
        )
        target_is_old = _handle_matches(
            target,
            digest=old_digest,
            identity=old_identity,
        )
        target_is_new = _handle_matches(
            target,
            digest=new_digest,
            identity=published_identity or temp_identity,
        )

        if phase == "intent":
            if not target_is_old:
                raise PublicationError(
                    "transaction recovery state is inconsistent"
                )
            if backup is not None:
                raise PublicationError(
                    "transaction artifact ownership is unverified"
                )
            if temp is not None:
                if not _handle_identity_matches(
                    temp,
                    temp_identity,
                ):
                    raise PublicationError(
                        "transaction artifact ownership changed"
                    )
                _dispose_owned_handle(
                    temp,
                    str(names["garbageTemp"]),
                )
            return

        temp_matches = _handle_matches(
            temp,
            digest=new_digest,
            identity=temp_identity,
        )
        backup_matches = _handle_matches(
            backup,
            digest=old_digest,
            identity=backup_identity,
        )
        if phase == "prepared":
            garbage_temp: WindowsArtifactHandle | None = None
            garbage_backup: WindowsArtifactHandle | None = None
            try:
                garbage_temp = _open_optional_artifact_handle(
                    output,
                    str(names["garbageTemp"]),
                    mutable=True,
                )
                garbage_backup = _open_optional_artifact_handle(
                    output,
                    str(names["garbageBackup"]),
                    mutable=True,
                )
                if garbage_temp is not None:
                    if not _handle_matches(
                        garbage_temp,
                        digest=new_digest,
                        identity=temp_identity,
                    ):
                        raise PublicationError(
                            "transaction recovery state is inconsistent"
                        )
                    _dispose_owned_handle(
                        garbage_temp,
                        str(names["garbageTemp"]),
                    )
                if garbage_backup is not None:
                    if not _handle_matches(
                        garbage_backup,
                        digest=old_digest,
                        identity=backup_identity,
                    ):
                        raise PublicationError(
                            "transaction recovery state is inconsistent"
                        )
                    _dispose_owned_handle(
                        garbage_backup,
                        str(names["garbageBackup"]),
                    )
            finally:
                _close_artifact_handles(
                    (garbage_temp, garbage_backup)
                )
            if target_is_old and temp is None and backup is None:
                return
            if target_is_old and temp_matches and backup is None:
                _dispose_owned_handle(
                    temp,
                    str(names["garbageTemp"]),
                )
                return
            if (
                target is None
                and backup_matches
                and temp_matches
            ):
                backup.rename_no_replace(str(names["target"]))
                _dispose_owned_handle(
                    temp,
                    str(names["garbageTemp"]),
                )
                return
            if target_is_new and backup_matches and temp is None:
                published = _append_recovered_commit(
                    transaction_log,
                    record,
                    phase="published",
                    published_identity=(
                        published_identity or temp_identity
                    ),
                )
                completed = _append_recovered_commit(
                    transaction_log,
                    published,
                    phase="completed",
                    published_identity=(
                        published_identity or temp_identity
                    ),
                )
                if backup is not None:
                    _dispose_owned_handle(
                        backup,
                        str(names["garbageBackup"]),
                    )
                return
            raise PublicationError(
                "transaction recovery state is inconsistent"
            )

        if phase == "published" and target_is_new:
            completed = _append_recovered_commit(
                transaction_log,
                record,
                phase="completed",
                published_identity=published_identity,
            )
            if backup is not None:
                if not backup_matches:
                    raise PublicationError(
                        "transaction recovery state is inconsistent"
                    )
                _dispose_owned_handle(
                    backup,
                    str(names["garbageBackup"]),
                )
            return
        raise PublicationError(
            "transaction recovery state is inconsistent"
        )
    finally:
        _close_artifact_handles((target, temp, backup))


def recover_publication(
    output: OutputDirectory,
    *,
    transaction_log: PersistentTransactionLog | None = None,
) -> None:
    if os.name != "nt":
        raise PublicationError("publication requires Windows")
    if transaction_log is None:
        with open_transaction_log(output) as owned_log:
            _recover_with_transaction_log(output, owned_log)
        return
    _recover_with_transaction_log(output, transaction_log)


def _publish_with_transaction_log(
    output: OutputDirectory,
    payload: bytes,
    transaction_log: PersistentTransactionLog,
    *,
    lifecycle_hook=None,
    readback_validator=None,
) -> None:
    _recover_with_transaction_log(output, transaction_log)
    nonce = secrets.token_hex(16)
    names = _handle_transaction_names(nonce)
    old_handle = _open_optional_artifact_handle(
        output,
        TARGET_NAME,
        mutable=True,
    )
    temp_handle: WindowsArtifactHandle | None = None
    old_renamed = False
    new_renamed = False
    completed = False
    old_snapshot = (
        None if old_handle is None else old_handle.snapshot()
    )
    old_digest = (
        None
        if old_snapshot is None
        else _sha256(old_snapshot.payload)
    )
    new_digest = _sha256(payload)
    identities: dict[str, object] = {
        "oldTarget": (
            None
            if old_snapshot is None
            else old_snapshot.identity.to_json()
        ),
        "temp": None,
        "backup": (
            None
            if old_snapshot is None
            else old_snapshot.identity.to_json()
        ),
        "publishedTarget": None,
    }
    try:
        temp_handle = output.create_artifact_handle(
            str(names["temp"])
        )
        temp_creation_snapshot = temp_handle.snapshot()
        identities["temp"] = (
            temp_creation_snapshot.identity.to_json()
        )
        intent = transaction_log.append_phase(
            nonce=nonce,
            phase="intent",
            names=names,
            old_digest=old_digest,
            new_digest=new_digest,
            identities=identities,
        )
        if lifecycle_hook is not None:
            lifecycle_hook("after-intent", intent)

        temp_snapshot = temp_handle.write_durable(payload)
        if temp_snapshot.identity != temp_creation_snapshot.identity:
            raise PublicationError(
                "temporary catalog identity changed"
            )
        if lifecycle_hook is not None:
            lifecycle_hook("after-temp-durable", intent)
        prepared = transaction_log.append_phase(
            nonce=nonce,
            phase="prepared",
            names=names,
            old_digest=old_digest,
            new_digest=new_digest,
            identities=identities,
        )
        if lifecycle_hook is not None:
            lifecycle_hook("after-prepared", prepared)

        if old_handle is not None:
            old_handle.rename_no_replace(str(names["backup"]))
            old_renamed = True
        if lifecycle_hook is not None:
            lifecycle_hook("after-backup-renamed", prepared)

        temp_handle.rename_no_replace(TARGET_NAME)
        new_renamed = True
        if lifecycle_hook is not None:
            lifecycle_hook("after-target-renamed", prepared)
        published_snapshot = temp_handle.snapshot()
        if (
            published_snapshot.identity != temp_snapshot.identity
            or published_snapshot.payload != payload
        ):
            raise PublicationError(
                "published catalog identity changed"
            )
        if readback_validator is not None:
            readback_validator(published_snapshot.payload)
        identities["publishedTarget"] = (
            published_snapshot.identity.to_json()
        )
        published = transaction_log.append_phase(
            nonce=nonce,
            phase="published",
            names=names,
            old_digest=old_digest,
            new_digest=new_digest,
            identities=identities,
        )
        if lifecycle_hook is not None:
            lifecycle_hook("after-published", published)
        completed_record = transaction_log.append_phase(
            nonce=nonce,
            phase="completed",
            names=names,
            old_digest=old_digest,
            new_digest=new_digest,
            identities=identities,
        )
        completed = True
        if lifecycle_hook is not None:
            lifecycle_hook("after-completed", completed_record)

        if old_handle is not None:
            old_handle.rename_no_replace(
                str(names["garbageBackup"])
            )
            if lifecycle_hook is not None:
                lifecycle_hook(
                    "after-backup-garbage",
                    completed_record,
                )
            try:
                old_handle.delete_on_close()
            except PublicationError:
                pass
    except PublicationCrash:
        raise
    except BaseException as original:
        if temp_handle is not None:
            new_renamed = temp_handle.name == TARGET_NAME
        if old_handle is not None:
            old_renamed = old_handle.name == str(names["backup"])
        durable_phase: str | None = None
        inspection_error: BaseException | None = None
        try:
            records = _records_for_last_transaction(transaction_log)
            if records and records[-1]["nonce"] == nonce:
                durable_phase = str(records[-1]["phase"])
        except BaseException as error:
            inspection_error = error
        if inspection_error is not None:
            if isinstance(
                original,
                (KeyboardInterrupt, MemoryError, SystemExit),
            ):
                try:
                    original.add_note(
                        "catalog state unknown; artifacts preserved"
                    )
                except BaseException:
                    pass
                raise original from None
            if isinstance(
                inspection_error,
                (KeyboardInterrupt, MemoryError, SystemExit),
            ):
                raise inspection_error from None
            raise PublicationError(
                "catalog publication state could not be verified"
            ) from None
        if durable_phase in {"published", "completed"}:
            if isinstance(
                original,
                (KeyboardInterrupt, MemoryError, SystemExit),
            ):
                raise original from None
            if isinstance(original, PublicationError):
                raise original from None
            raise PublicationError(
                "catalog publication failed"
            ) from None
        if not completed:
            try:
                if new_renamed and temp_handle is not None:
                    temp_handle.rename_no_replace(
                        str(names["garbageTemp"])
                    )
                    new_renamed = False
                if (
                    lifecycle_hook is not None
                    and old_renamed
                    and old_handle is not None
                ):
                    lifecycle_hook(
                        "before-rollback-restore",
                        prepared,
                    )
                if old_renamed and old_handle is not None:
                    old_handle.rename_no_replace(TARGET_NAME)
                    old_renamed = False
                if (
                    not new_renamed
                    and temp_handle is not None
                    and temp_handle.name
                    == str(names["garbageTemp"])
                ):
                    try:
                        temp_handle.delete_on_close()
                    except PublicationError:
                        pass
                if (
                    not old_renamed
                    and not new_renamed
                    and temp_handle is not None
                    and temp_handle.name == str(names["temp"])
                ):
                    _dispose_owned_handle(
                        temp_handle,
                        str(names["garbageTemp"]),
                    )
            except BaseException as rollback_error:
                backup_preserved = False
                if (
                    old_renamed
                    and old_handle is not None
                    and old_snapshot is not None
                ):
                    try:
                        backup_preserved = (
                            old_handle.name == str(names["backup"])
                            and old_handle.snapshot() == old_snapshot
                        )
                    except BaseException:
                        backup_preserved = False
                classified_rollback = PublicationRollbackError(
                    backup_preserved=backup_preserved,
                    new_catalog_may_remain=(
                        new_renamed
                        or (
                            temp_handle is not None
                            and temp_handle.name == TARGET_NAME
                        )
                    ),
                )
                if isinstance(
                    original,
                    (KeyboardInterrupt, MemoryError, SystemExit),
                ):
                    _add_rollback_note(
                        original,
                        classified_rollback,
                    )
                    raise original from None
                raise classified_rollback from None
        if isinstance(
            original,
            (KeyboardInterrupt, MemoryError, SystemExit),
        ):
            raise original from None
        if isinstance(original, PublicationError):
            raise original from None
        raise PublicationError("catalog publication failed") from None
    finally:
        _close_artifact_handles((temp_handle, old_handle))


def publish_catalog(
    output: OutputDirectory,
    payload: bytes,
    *,
    transaction_log: PersistentTransactionLog | None = None,
    lifecycle_hook=None,
    readback_validator=None,
) -> None:
    if os.name != "nt":
        raise PublicationError("publication requires Windows")
    if not isinstance(payload, bytes):
        raise PublicationError("catalog payload is invalid")
    if transaction_log is None:
        with open_transaction_log(output) as owned_log:
            _publish_with_transaction_log(
                output,
                payload,
                owned_log,
                lifecycle_hook=lifecycle_hook,
                readback_validator=readback_validator,
            )
        return
    _publish_with_transaction_log(
        output,
        payload,
        transaction_log,
        lifecycle_hook=lifecycle_hook,
        readback_validator=readback_validator,
    )


# The earlier path-based JSON journal implementation is intentionally
# unreachable.  Publication is exclusively handle-bound and uses the
# persistent append-only transaction log above.
for _legacy_publication_name in (
    "JOURNAL_SCHEMA_VERSION",
    "JOURNAL_NAME",
    "COMPLETED_NAME_TEMPLATE",
    "JOURNAL_TEMP_NAME_TEMPLATE",
    "GARBAGE_NAME_TEMPLATE",
    "Journal",
    "_parse_journal",
    "_read_optional",
    "_unlink",
    "_open_new",
    "_write_durable",
    "_write_payload_to_descriptor",
    "_durable_replace",
    "_fsync_directory",
    "_snapshot_matches",
    "_unlink_verified",
    "_read_artifact_location",
    "_windows_cleanup_artifact",
    "_cleanup_transaction",
    "_backup_is_preserved",
    "_rollback_prepared_transaction",
    "_cleanup_unjournaled",
    "_list_names",
    "_recover_completed_publications",
    "_optional_artifact_is_owned",
    "_recovery_artifacts_are_owned",
    "_legacy_recover_publication_disabled",
    "_legacy_publish_catalog_disabled",
    "_journal_payload",
    "_garbage_names",
    "_write_initial_journal",
    "_journal_belongs_to_intent",
    "_write_journal",
    "_move_file_ex",
    "_windows_durable_replace",
):
    globals().pop(_legacy_publication_name, None)
del _legacy_publication_name
